"""Data boundary, cache invalidation, and transactional recovery checks (no live game)."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,os.environ.get("LUKGG_EDITOR_SOURCE",str(Path(__file__).resolve().parents[2]/"Components/Editor/src")))
import numpy as np
from ap_modding import studio_packages as pkg, studio_installer as ins, studio_cache as cache
from ap_modding.installation import GameInstall

PART = "Assets/ResourcesAssets/Character/Part/ast_1_04_cloth_018_lod0.asset"
REL = "AzurPromiliaJP_Data/.res/default_package/BundleFiles/test.r"


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="studio-test-", dir=os.environ["STUDIO_TEST_ROOT"])
        self.root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {"AP_STUDIO_WORKSPACE": str(self.root / "workspace")})
        self.env.start()
        self.closed = patch.object(ins, "require_closed")
        self.closed.start()
        self.game = GameInstall(self.root / "game")
        self.target = self.game.root / REL
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"working English and camera baseline")
        self.stage = self.root / "stage"

    def tearDown(self):
        self.closed.stop()
        self.env.stop()
        self.temp.cleanup()

    def mod(self, name="Shal"):
        folder = self.root / "mods" / name
        folder.mkdir(parents=True)
        orig = np.array([[0., 0., 0.], [1., 1., 1.]])
        np.savez_compressed(folder / "body.npz", orig=orig, new=orig + 0.1)
        manifest = {"format": 4, "parts": [PART], "source_blend": "C:/private/shal.blend",
                    "edits": [{"part": PART, "mesh": "mesh_body", "action": "shape", "file": "body.npz"}]}
        (folder / "mod.json").write_text(json.dumps(manifest), "utf-8")
        return folder

    def plan(self, stage=None, wanted=None):
        stage = stage or self.stage
        dst = stage / REL
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"edited character resources")
        plan = {"mod": "Shal", "selection": wanted or {"mods": ["Shal"], "english": False, "remove": [], "builder": cache.selection.BUILDER},
                "files": [{"path": REL, "sha256_original": ins.sha256_file(self.target),
                           "sha256_new": ins.sha256_file(dst), "bytes": dst.stat().st_size}]}
        (stage / "plan.json").write_text(json.dumps(plan), "utf-8")
        return plan

    def test_package_roundtrip_removes_private_source_and_renames_collisions(self):
        folder = self.mod()
        archive = self.root / "Shal.azmod"
        pkg.export_package(folder, archive)
        target = self.root / "imports"
        first = pkg.import_package(archive, target)
        second = pkg.import_package(archive, target)
        self.assertEqual(first["name"], "Shal")
        self.assertNotEqual(first["name"], second["name"])
        self.assertNotIn("source_blend", json.loads((target / "Shal/mod.json").read_text()))
        self.assertEqual(pkg.digest(folder / "body.npz"), pkg.digest(target / "Shal/body.npz"))

    def test_reject_path_traversal_and_script_payload(self):
        for filename in ("../escape.npz", "C:/escape.npz", "evil.py", "foo\\bar.npz", "CON.npz"):
            archive = self.root / "bad.azmod"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("mod.json", "{}")
                z.writestr("studio-package.json", "{}")
                z.writestr(filename, b"bad")
            with self.assertRaises(ValueError):
                pkg.import_package(archive, self.root / "imports")
        self.assertFalse((self.root / "escape.npz").exists())

    def test_reject_duplicate_or_link_archive(self):
        archive = self.root / "bad.azmod"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("studio-package.json", "{}")
            z.writestr("mod.json", "{}")
            z.writestr("MOD.JSON", "{}")
        with self.assertRaises(ValueError):
            pkg.import_package(archive, self.root / "imports")
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("studio-package.json", "{}")
            z.writestr("mod.json", "{}")
            info = zipfile.ZipInfo("body.npz")
            info.external_attr = (0o120777 << 16)
            z.writestr(info, "../elsewhere")
        with self.assertRaises(ValueError):
            pkg.import_package(archive, self.root / "imports")

    def test_tampered_package_rejected(self):
        folder = self.mod()
        archive = self.root / "mod.azmod"
        pkg.export_package(folder, archive)
        with zipfile.ZipFile(archive) as z:
            payload = {i.filename: z.read(i) for i in z.infolist()}
        payload["body.npz"] = b"tampered"
        with zipfile.ZipFile(archive, "w") as z:
            for k, v in payload.items():
                z.writestr(k, v)
        with self.assertRaisesRegex(ValueError, "Checksum"):
            pkg.import_package(archive, self.root / "imports")

    def test_invalid_arrays_and_unsupported_body_rejected(self):
        folder = self.mod()
        np.savez_compressed(folder / "body.npz", orig=np.array([[float("nan"), 0., 0.]]), new=np.zeros((1,3)))
        with self.assertRaises(ValueError):
            pkg.validate_mod(folder)
        m = json.loads((folder / "mod.json").read_text())
        m["parts"] = [PART.replace("_04_", "_01_")]
        (folder / "mod.json").write_text(json.dumps(m))
        with self.assertRaisesRegex(ValueError, "body profile"):
            pkg.validate_mod(folder)

    def test_array_header_cannot_claim_unbounded_allocation(self):
        import io
        folder = self.mod()
        header = io.BytesIO()
        np.lib.format.write_array_header_1_0(header, {"descr": "<f8", "fortran_order": False, "shape": (10**12, 3)})
        with zipfile.ZipFile(folder / "body.npz", "w") as z:
            z.writestr("orig.npy", header.getvalue())
            z.writestr("new.npy", header.getvalue())
        with self.assertRaisesRegex(ValueError, "array size"):
            pkg.validate_mod(folder)

    def test_missing_manifest_rejected_as_invalid_package(self):
        archive = self.root / "empty.azmod"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("body.npz", b"")
        with self.assertRaisesRegex(ValueError, "manifests"):
            pkg.import_package(archive, self.root / "imports")

    def test_apply_restore_preserves_existing_translation_baseline(self):
        original = self.target.read_bytes()
        self.plan()
        ins.install_mod(self.game, self.stage)
        self.assertEqual(self.target.read_bytes(), b"edited character resources")
        self.assertTrue(ins.backup_dir(self.game).is_relative_to(self.root / "workspace"))
        self.assertFalse((self.game.root / ins.BACKUP_DIR).exists())
        self.assertEqual(ins.original_path(self.game, self.target).read_bytes(), original)
        restored, skipped = ins.restore_mod(self.game)
        self.assertFalse(skipped)
        self.assertEqual(self.target.read_bytes(), original)
        self.assertFalse(ins.backup_dir(self.game).exists())

    def test_restore_keeps_the_official_core_build_current(self):
        # The LUK.GG core treats its build as current only while each file it wrote keeps its
        # size and mtime (isCurrent in build-game-files.js); a restore must bring both back.
        os.utime(self.target, ns=(1_700_000_000_123_456_700, 1_700_000_000_123_456_700))
        before = self.target.stat()
        self.plan()
        ins.install_mod(self.game, self.stage)
        restored, skipped = ins.restore_mod(self.game)
        self.assertFalse(skipped)
        after = self.target.stat()
        self.assertEqual((after.st_size, after.st_mtime_ns), (before.st_size, before.st_mtime_ns))

    def test_failed_install_rollback_keeps_original_mtime(self):
        os.utime(self.target, ns=(1_700_000_000_000_000_000, 1_700_000_000_000_000_000))
        before = self.target.stat().st_mtime_ns
        self.plan()
        second = REL.replace("test.r", "second.r")
        (self.game.root / second).write_bytes(b"second original")
        plan = json.loads((self.stage / "plan.json").read_text())
        (self.stage / second).write_bytes(b"second edited")
        plan["files"].append({"path": second, "sha256_original": ins.sha256_file(self.game.root / second),
                              "sha256_new": ins.sha256_file(self.stage / second), "bytes": 13})
        (self.stage / "plan.json").write_text(json.dumps(plan), "utf-8")
        real, calls = ins._swap_in, []

        def second_swap_fails(source, target, sha):
            calls.append(target)
            if len(calls) == 2:
                raise OSError("disk full")
            real(source, target, sha)

        with patch.object(ins, "_swap_in", side_effect=second_swap_fails), self.assertRaises(OSError):
            ins.install_mod(self.game, self.stage)
        self.assertEqual(len(calls), 3, "the first file was installed and then rolled back")
        self.assertEqual(self.target.read_bytes(), b"working English and camera baseline")
        self.assertEqual(self.target.stat().st_mtime_ns, before)

    def test_failed_install_does_not_overwrite_a_file_changed_meanwhile(self):
        self.plan()
        second = REL.replace("test.r", "second.r")
        (self.game.root / second).write_bytes(b"second original")
        plan = json.loads((self.stage / "plan.json").read_text())
        (self.stage / second).write_bytes(b"second edited")
        plan["files"].append({"path": second, "sha256_original": ins.sha256_file(self.game.root / second),
                              "sha256_new": ins.sha256_file(self.stage / second), "bytes": 13})
        (self.stage / "plan.json").write_text(json.dumps(plan), "utf-8")
        real, calls = ins._swap_in, []

        def foreign_write_then_fail(source, target, sha):
            calls.append(target)
            if len(calls) == 2:
                self.target.write_bytes(b"updated by the official launcher")
                raise OSError("disk full")
            real(source, target, sha)

        with patch.object(ins, "_swap_in", side_effect=foreign_write_then_fail), \
                self.assertRaisesRegex(RuntimeError, "changed meanwhile"):
            ins.install_mod(self.game, self.stage)
        self.assertEqual(self.target.read_bytes(), b"updated by the official launcher")
        self.assertTrue((ins.backup_dir(self.game) / "index.json").exists())

    def test_install_copy_failure_rolls_back_all_changes(self):
        self.plan()
        plan = json.loads((self.stage / "plan.json").read_text())
        second = REL.replace("test.r", "second.r")
        (self.game.root / second).write_bytes(b"second original")
        (self.stage / second).write_bytes(b"second edited")
        plan["files"].append({"path": second, "sha256_original": ins.sha256_file(self.game.root / second),
                              "sha256_new": ins.sha256_file(self.stage / second), "bytes": 13})
        (self.stage / "plan.json").write_text(json.dumps(plan))
        real = ins._swap_in
        calls = []
        def fail_second(source, target, sha):
            calls.append(target)
            if len(calls) == 2:
                raise OSError("injected disk failure")
            real(source, target, sha)
        with patch.object(ins, "_swap_in", side_effect=fail_second):
            with self.assertRaisesRegex(OSError, "injected"):
                ins.install_mod(self.game, self.stage)
        self.assertEqual(self.target.read_bytes(), b"working English and camera baseline")
        self.assertEqual((self.game.root / second).read_bytes(), b"second original")
        self.assertIsNone(ins.read_index(self.game))

    def test_changed_game_or_corrupt_stage_is_never_overwritten(self):
        self.plan()
        self.target.write_bytes(b"new game update")
        with self.assertRaisesRegex(RuntimeError, "changed after"):
            ins.install_mod(self.game, self.stage)
        self.assertEqual(self.target.read_bytes(), b"new game update")
        self.plan()
        (self.stage / REL).write_bytes(b"corrupt")
        with self.assertRaisesRegex(RuntimeError, "damaged"):
            ins.install_mod(self.game, self.stage)
        self.assertEqual(self.target.read_bytes(), b"new game update")

    def test_update_during_play_preserves_new_files_and_recovery_backup(self):
        self.plan()
        ins.install_mod(self.game, self.stage)
        self.target.write_bytes(b"in-game hotfix")
        _, skipped = ins.restore_mod(self.game)
        self.assertEqual(skipped, [REL])
        self.assertEqual(self.target.read_bytes(), b"in-game hotfix")
        self.assertIsNotNone(ins.read_index(self.game))

    def test_plan_escape_rejected(self):
        plan = self.plan()
        plan["files"][0]["path"] = "../outside.r"
        (self.stage / "plan.json").write_text(json.dumps(plan))
        with self.assertRaises(ValueError):
            ins.install_mod(self.game, self.stage)

    def test_running_game_or_official_launcher_blocks_resource_changes(self):
        self.plan()
        self.closed.stop()
        try:
            for live in ("AzurPromiliaJP.exe", "AZUPRO_JP_Gamelauncher.exe"):
                with patch.object(ins, "process_running", side_effect=lambda name: name == live), \
                        patch.object(ins, "_command_lines", return_value=['"C:/L/AZUPRO_JP_Gamelauncher.exe"']):  # the launcher itself
                    with self.assertRaises(RuntimeError):
                        ins.install_mod(self.game, self.stage)
                self.assertEqual(self.target.read_bytes(), b"working English and camera baseline")
        finally:
            self.closed.start()

    def test_cache_reuse_edit_invalidation_game_invalidation_and_corruption(self):
        folder = self.mod()
        game_stamp = {"revision": 1}
        calls = []
        def build(install, folders, english, staging, log):
            calls.append(True)
            return self.plan(staging)
        with patch.object(cache, "WORKSPACE", self.root / "workspace"), \
             patch.object(cache.selection, "list_mods", return_value=[folder]), \
             patch.object(cache, "baseline", side_effect=lambda _: dict(game_stamp)), \
             patch.object(cache.selection, "build_selection", side_effect=build):
            want = {"mods": ["Shal"]}
            first, info = cache.ensure_build(self.game, want, lambda _: None)
            self.assertFalse(info["cached"])
            _, info = cache.ensure_build(self.game, want, lambda _: None)
            self.assertTrue(info["cached"])
            self.assertEqual(len(calls), 1)
            # A content change is detected even when a mod's timestamp is set back.
            stamp = (folder / "mod.json").stat().st_mtime
            m = json.loads((folder / "mod.json").read_text()); m["name"] = "new shape"
            (folder / "mod.json").write_text(json.dumps(m)); os.utime(folder / "mod.json", (stamp, stamp))
            second, info = cache.ensure_build(self.game, want, lambda _: None)
            self.assertNotEqual(first, second)
            game_stamp["revision"] = 2
            third, info = cache.ensure_build(self.game, want, lambda _: None)
            self.assertNotEqual(second, third)
            (third / REL).write_bytes(b"damage")
            _, info = cache.ensure_build(self.game, want, lambda _: None)
            self.assertFalse(info["cached"])
            self.assertEqual(len(calls), 4)

    def test_edit_saved_during_build_is_not_published_as_ready(self):
        folder=self.mod()
        def build(install,folders,english,staging,log):
            result=self.plan(staging)
            mod=json.loads((folder/'mod.json').read_text());mod['name']='changed while building'
            (folder/'mod.json').write_text(json.dumps(mod),'utf-8')
            return result
        with patch.object(cache,'WORKSPACE',self.root/'workspace'), \
             patch.object(cache.selection,'list_mods',return_value=[folder]), \
             patch.object(cache,'baseline',return_value={'revision':1}), \
             patch.object(cache.selection,'build_selection',side_effect=build):
            with self.assertRaisesRegex(RuntimeError,'changed during the build'):
                cache.ensure_build(self.game,{'mods':['Shal']},lambda _:None)
            self.assertFalse(any((self.root/'workspace/build-cache').glob('*/studio-cache.json')))


if __name__ == "__main__":
    unittest.main(verbosity=2)
