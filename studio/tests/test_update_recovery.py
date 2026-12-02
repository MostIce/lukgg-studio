"""Client update during a Studio session: build-aware journal retirement (0.9)."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.environ["LUKGG_EDITOR_SOURCE"])
import service
from ap_modding import installer, studio_recovery
from ap_modding.installation import GameInstall
from ap_modding.yoo_manifest import MANIFEST_SIGN, _ALPHABET

OLD, NEW = "3283940", "3299062"
SA = "AzurPromiliaJP_Data/StreamingAssets/.res/default_package/packa.r"
CACHE = "AzurPromiliaJP_Data/.res/default_package/BundleFiles/packb.r"
GONE = "AzurPromiliaJP_Data/.res/raw_streaming_package/BundleFiles/gone.r"
QUIET = {"log": lambda _: None}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def manifest_bytes(package, version, packs):
    def text(value):
        raw = value.encode()
        return struct.pack("<H", len(raw)) + raw
    out = struct.pack("<I", MANIFEST_SIGN) + text("2.3.1") + bytes(11) + text("pipeline")
    out += text(package) + text(version) + text("")
    out += struct.pack("<i", 0) * 5
    out += struct.pack("<i", len(packs))
    for name, data in packs.items():
        value = 0
        for char in name:
            value = value * 38 + _ALPHABET.index(char.encode())
        record = bytearray(48)
        record[16:32] = struct.pack("<QQ", value, 0)
        struct.pack_into("<q", record, 32, len(data))
        struct.pack_into("<I", record, 44, zlib.crc32(data))
        out += bytes(record)
    return out


def manifest_path(package, version, suffix):
    return f"AzurPromiliaJP_Data/.res/{package}/ManifestFiles/0release_{package}_{version}.{suffix}"


class UpdateRecovery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ["STUDIO_TEST_ROOT"])
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.game = GameInstall(self.root / "game")
        self.workspace = self.root / "workspace"
        for p in (patch.dict(os.environ, {"AP_STUDIO_WORKSPACE": str(self.workspace),
                                          "LUKGG_CORE_HOME": str(self.root / "core")}),
                  patch.object(installer, "game_running", return_value=False),
                  patch.object(installer, "process_running", return_value=False)):
            p.start()
            self.addCleanup(p.stop)

    # -- fixture helpers -------------------------------------------------
    def reset(self):
        for folder in (self.game.root, self.workspace, self.root / "core"):
            if folder.exists():
                shutil.rmtree(folder)

    def put(self, rel, data):
        path = self.game.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def live(self, rel):
        return (self.game.root / rel).read_bytes()

    def manifest(self, package, version, packs, *, hash_value=None, data=None):
        data = manifest_bytes(package, version, packs) if data is None else data
        self.put(manifest_path(package, version, "bytes"), data)
        self.put(manifest_path(package, version, "hash"), (hash_value or hashlib.md5(data).hexdigest()).encode())

    def drop_manifest(self, package, version):
        for suffix in ("bytes", "hash"):
            (self.game.root / manifest_path(package, version, suffix)).unlink()

    def journal(self, entries, **extra):
        """entries: [(path, original bytes, studio bytes)]; writes backups and index like install_mod."""
        backup = installer.backup_dir(self.game)
        (backup / "files").mkdir(parents=True)
        files = []
        for i, (rel, original, new) in enumerate(entries):
            (backup / "files" / str(i)).write_bytes(original)
            files.append({"path": rel, "sha256_original": sha(original), "sha256_new": sha(new), "bytes": len(new)})
        index = {"mod": "fixture", "selection": {}, "files": files,
                 "game_root": os.path.normcase(str(self.game.root.resolve())), "installed": "2026-11-30T02:01:32", **extra}
        (backup / "index.json").write_text(json.dumps(index, indent=2), "utf-8")
        return backup

    def incident(self, *, packa=b"A-studio", packb=b"B-new", new_default=None, new_raw=None):
        """The 2026-11-30 incident after the official launcher refreshed the client.

        packa's content is identical in both builds and still holds Studio content (restorable);
        packb was refreshed to the new build; 'gone' and the old manifests were deleted.
        """
        old_default = manifest_bytes("default_package", OLD, {"packa": b"A-old", "packb": b"B-old"})
        old_raw = manifest_bytes("raw_streaming_package", OLD, {"gone": b"G-old"})
        self.put(SA, packa)
        self.put(CACHE, packb)
        self.manifest("default_package", NEW, new_default or {"packa": b"A-old", "packb": b"B-new"})
        self.manifest("raw_streaming_package", NEW, new_raw or {"other": b"O-new"})
        return self.journal([
            (SA, b"A-old", b"A-studio"),
            (CACHE, b"B-old", b"B-studio"),
            (GONE, b"G-old", b"G-studio"),
            (manifest_path("default_package", OLD, "bytes"), old_default, b"studio-manifest"),
            (manifest_path("default_package", OLD, "hash"), hashlib.md5(old_default).hexdigest().encode(), b"studio-hash"),
            (manifest_path("raw_streaming_package", OLD, "bytes"), old_raw, b"studio-raw"),
            (manifest_path("raw_streaming_package", OLD, "hash"), hashlib.md5(old_raw).hexdigest().encode(), b"studio-raw-hash"),
        ])

    def tree(self, folder):
        return {p.relative_to(folder).as_posix(): sha(p.read_bytes()) for p in folder.rglob("*") if p.is_file()}

    def assertBlocked(self, pattern, backup, call=None):
        before, live = self.tree(backup), self.tree(self.game.root)
        with self.assertRaisesRegex(studio_recovery.RecoveryBlocked, pattern):
            (call or (lambda: studio_recovery.restore_or_retire(self.game, **QUIET)))()
        self.assertEqual(self.tree(backup), before)  # journal and backups untouched
        self.assertEqual(self.tree(self.game.root), live)  # no game resource written
        self.assertTrue(installer.recovery_pending(self.game))
        retired = self.workspace / "game-backups-retired"
        self.assertFalse(retired.exists() and any(p.name.startswith(backup.name) for p in retired.iterdir()))

    def retire(self):
        return studio_recovery.restore_or_retire(self.game, **QUIET)["retired"]

    # -- the incident ----------------------------------------------------
    def test_incident_through_restore_action_archives_verified_journal(self):
        backup = self.incident()
        journal = self.tree(backup)
        data = self.root / "data"
        with patch.object(service, "install", return_value=self.game), patch.object(service, "DATA", data), \
             patch.object(service, "EDITOR", self.root / "editor"), \
             patch.object(service, "process_alive", return_value=False):
            service.write(data / "session.json", {"phase": "failed", "error": "resources changed"})
            result = service.execute("restore", {})
            self.assertEqual(service.session_state()["phase"], "finished")
        self.assertIn("client updated", result["message"])
        self.assertEqual(self.live(SA), b"A-old")  # backup valid for the new build: restored
        self.assertEqual(self.live(CACHE), b"B-new")  # newer client content never overwritten
        self.assertFalse(installer.recovery_pending(self.game))
        archives = list((self.workspace / "game-backups-retired").iterdir())
        self.assertEqual(len(archives), 1)
        archived = self.tree(archives[0])
        record = json.loads((archives[0] / "retirement.json").read_text("utf-8"))
        del archived["retirement.json"]
        self.assertEqual(archived, journal)  # index.json and every backup preserved byte for byte
        self.assertEqual(record["from"], {"default_package": OLD, "raw_streaming_package": OLD})
        states = {row["path"]: row["state"] for row in record["files"]}
        self.assertEqual((states[SA], states[CACHE], states[GONE]), ("restore", "current-build", "retired-bundle"))
        self.assertEqual(states[manifest_path("default_package", OLD, "hash")], "retired-manifest")

    def test_studio_content_where_new_build_needs_newer_file_blocks_without_writes(self):
        backup = self.incident(packb=b"B-studio")
        self.assertBlocked("needs a newer file", backup)
        self.assertEqual(self.live(CACHE), b"B-studio")

    def test_stale_old_original_where_new_build_needs_newer_file_blocks(self):
        backup = self.incident(packb=b"B-old")
        self.assertBlocked("old-build content", backup)

    def test_new_journal_records_client_and_update_uses_it(self):
        self.manifest("default_package", OLD, {"packb": b"B-old"})
        self.put(CACHE, b"B-old")
        stage = self.stage(b"B-old")
        installer.install_mod(self.game, stage)
        index = installer.read_index(self.game)
        self.assertEqual((index["client"]["default_package"]["version"], index["client_problems"]), (OLD, []))
        self.drop_manifest("default_package", OLD)  # in-game update replaces manifest and bundle
        self.manifest("default_package", NEW, {"packb": b"B-new"})
        self.put(CACHE, b"B-new")
        retired = self.retire()
        self.assertEqual(retired["files"][0]["state"], "current-build")
        self.assertEqual(self.live(CACHE), b"B-new")
        self.assertFalse(installer.recovery_pending(self.game))

    def test_ambiguous_install_time_snapshot_is_not_treated_as_legacy_evidence(self):
        self.manifest("default_package", OLD, {"packb": b"B-old"})
        self.manifest("default_package", NEW, {"packb": b"B-old"})  # both present when the session starts
        self.put(CACHE, b"B-old")
        installer.install_mod(self.game, self.stage(b"B-old"))
        self.assertTrue(installer.read_index(self.game)["client_problems"])
        self.drop_manifest("default_package", OLD)
        (self.game.root / CACHE).unlink()
        self.assertBlocked("ambiguous when this session started", installer.backup_dir(self.game))

    def stage(self, original):
        stage = self.root / "stage"
        (stage / CACHE).parent.mkdir(parents=True, exist_ok=True)
        (stage / CACHE).write_bytes(b"B-studio")
        (stage / "plan.json").write_text(json.dumps({"mod": "edit", "files": [
            {"path": CACHE, "sha256_original": sha(original), "sha256_new": sha(b"B-studio")}]}), "utf-8")
        return stage

    # -- must stay blocked -----------------------------------------------
    def test_same_build_unexpected_missing_file_stays_blocked(self):
        self.manifest("default_package", OLD, {"packb": b"B-old"})
        backup = self.journal([(CACHE, b"B-old", b"B-studio")], client={"default_package": {"version": OLD}},
                              client_problems=[])
        self.assertBlocked("did not change", backup)

    def test_same_build_normal_restore_is_unchanged(self):
        self.manifest("default_package", OLD, {"packb": b"B-old"})
        self.put(CACHE, b"B-studio")
        self.journal([(CACHE, b"B-old", b"B-studio")], client={"default_package": {"version": OLD}}, client_problems=[])
        outcome = studio_recovery.restore_or_retire(self.game, **QUIET)
        self.assertEqual((outcome["retired"], self.live(CACHE)), (None, b"B-old"))
        self.assertFalse(installer.recovery_pending(self.game))
        self.assertFalse((self.workspace / "game-backups-retired").exists())

    def test_unknown_or_modified_resource_after_update_stays_blocked(self):
        backup = self.incident(packb=b"edited by another tool")
        self.assertBlocked("unknown content", backup)

    def test_missing_resource_still_required_by_current_manifest_stays_blocked(self):
        backup = self.incident(new_raw={"gone": b"G-new"})
        self.assertBlocked("still requires", backup)

    def test_missing_malformed_or_inconsistent_current_manifest_prevents_retirement(self):
        cases = {
            "hash": lambda: self.manifest("default_package", NEW, {"packa": b"A"}, hash_value="0" * 32),
            "truncated": lambda: self.manifest("default_package", NEW, {},
                                               data=manifest_bytes("default_package", NEW, {"packa": b"A"})[:-7]),
            "renamed": lambda: self.manifest("default_package", NEW, {}, data=manifest_bytes("default_package", "3300000", {})),
            "absent": lambda: self.drop_manifest("default_package", NEW),
        }
        for name, damage in cases.items():
            with self.subTest(name):
                self.reset()
                backup = self.incident()
                damage()
                self.assertBlocked("incomplete or unreadable|no current client manifest", backup)

    def test_interrupted_or_backwards_client_update_prevents_retirement(self):
        with self.subTest("old and new manifests side by side"):
            backup = self.incident()
            self.manifest("default_package", OLD, {"packa": b"A-old"})
            self.assertBlocked("expected one client manifest", backup)
        self.reset()
        with self.subTest("downgrade"):
            backup = self.incident()
            self.drop_manifest("default_package", NEW)
            self.manifest("default_package", "3200000", {"packa": b"A"})
            self.assertBlocked("went backwards", backup)

    def test_journal_without_build_record_stays_blocked(self):
        self.manifest("raw_streaming_package", NEW, {})
        self.manifest("default_package", NEW, {})
        backup = self.journal([(GONE, b"G-old", b"G-studio")])
        self.assertBlocked("does not record", backup)

    def test_official_core_ownership_requires_a_verified_current_original(self):
        core = self.root / "core/data"

        def core_state(built, original_backup):
            (core / "backups").mkdir(parents=True, exist_ok=True)
            if original_backup is not None:
                (core / "backups/b").write_bytes(original_backup)
            (core / "state.json").write_text(json.dumps({"gameDir": str(self.game.root), "files": {
                str((self.game.root / CACHE).resolve()): {"role": "bundle", "originalSha": sha(b"B-new"),
                                                          "builtSha": sha(built), "backup": "backups/b"}}}), "utf-8")
        with self.subTest("verified core build over a current-build original"):
            self.incident(packb=b"B-core-built")
            core_state(b"B-core-built", b"B-new")
            states = {r["path"]: r["state"] for r in self.retire()["files"]}
            self.assertEqual(states[CACHE], "official-core")
        for name, built, backup_bytes, pattern in (
                ("missing core backup", b"B-core-built", None, "backup is missing"),
                ("damaged core backup", b"B-core-built", b"B-damaged", "backup is damaged"),
                ("conflict", b"something else", b"B-new", "ownership conflict")):
            with self.subTest(name):
                self.reset()
                backup = self.incident(packb=b"B-core-built")
                core_state(built, backup_bytes)
                self.assertBlocked(pattern, backup)
        with self.subTest("stale core original from the old build"):
            self.reset()
            backup = self.incident(packb=b"B-core-built")
            core_state(b"B-core-built", b"B-old")
            record = json.loads((core / "state.json").read_text("utf-8"))
            next(iter(record["files"].values()))["originalSha"] = sha(b"B-old")
            (core / "state.json").write_text(json.dumps(record), "utf-8")
            self.assertBlocked("does not match the current client", backup)

    # -- races at the mutation boundary ----------------------------------
    def test_manifest_replaced_after_verification_blocks_at_commit(self):
        backup = self.incident()
        real, calls = studio_recovery._client, []

        def client(install):
            result = real(install)
            calls.append(1)
            if len(calls) == 1:  # the launcher republishes a manifest that requires 'gone'
                self.manifest("raw_streaming_package", NEW, {"other": b"O-new", "gone": b"G-new"})
            return result
        journal = self.tree(backup)
        with patch.object(studio_recovery, "_client", side_effect=client):
            with self.assertRaisesRegex(studio_recovery.RecoveryBlocked, "changed while Studio was checking"):
                studio_recovery.restore_or_retire(self.game, **QUIET)
        self.assertEqual(self.tree(backup), journal)
        self.assertEqual(self.live(SA), b"A-studio")  # nothing was written before the recheck failed

    def test_launcher_start_before_archive_keeps_journal(self):
        backup = self.incident()
        closed = [None, None, RuntimeError("Close the official launcher before applying or restoring edits")]
        with patch.object(installer, "require_closed", side_effect=closed):
            with self.assertRaisesRegex(RuntimeError, "official launcher"):
                studio_recovery.restore_or_retire(self.game, **QUIET)
        self.assertTrue((backup / "index.json").is_file())
        self.assertTrue(installer.recovery_pending(self.game))

    def test_target_replaced_between_check_and_swap_keeps_newer_file(self):
        backup = self.incident()
        with patch.object(studio_recovery, "_before_swap", side_effect=lambda t: t.write_bytes(b"A-newer")):
            with self.assertRaisesRegex(studio_recovery.RecoveryBlocked, "changed during recovery"):
                studio_recovery.restore_or_retire(self.game, **QUIET)
        self.assertEqual(self.live(SA), b"A-newer")
        self.assertTrue((backup / "index.json").is_file())

    # -- archival safety -------------------------------------------------
    def test_interrupted_archival_resumes_and_never_overwrites_archives(self):
        backup = self.incident()
        journal = self.tree(backup)
        with patch.object(studio_recovery.os, "rename", side_effect=OSError("power lost")):
            with self.assertRaisesRegex(studio_recovery.RecoveryBlocked, "could not be archived"):
                studio_recovery.restore_or_retire(self.game, **QUIET)
        self.assertTrue(installer.recovery_pending(self.game))
        self.assertTrue((backup / "retirement.json").is_file())
        # Force the first generated destination to collide with an existing archive.
        fixed = SimpleNamespace(hex="c011151000000000000000000000000")
        root = self.workspace / "game-backups-retired"
        real_rename = os.rename

        def colliding(src, dst):
            if Path(dst).name.endswith("c0111510"):
                Path(dst).mkdir(parents=True)
                (Path(dst) / "index.json").write_text("earlier", "utf-8")
            return real_rename(src, dst)
        # uuid4 order: retirement.json temp name, colliding destination, second destination.
        ids = iter([SimpleNamespace(hex="1" * 32), fixed, SimpleNamespace(hex="0ae000000000000000000000000000")]
                   + [SimpleNamespace(hex="f" * 32)] * 9)
        with patch.object(studio_recovery.uuid, "uuid4", side_effect=lambda: next(ids)), \
             patch.object(studio_recovery.os, "rename", side_effect=colliding):
            retired = self.retire()
        collision = next(p for p in root.iterdir() if p.name.endswith("c0111510"))
        self.assertEqual((collision / "index.json").read_text("utf-8"), "earlier")
        archived = self.tree(Path(retired["archive"]))
        self.assertNotEqual(Path(retired["archive"]), collision)
        del archived["retirement.json"]
        self.assertEqual(archived, {k: v for k, v in journal.items() if k != "retirement.json"})
        self.assertFalse(backup.exists())

    def test_transient_sharing_failure_is_retried_and_logging_failure_after_commit_is_ignored(self):
        backup = self.incident()
        real_rename, attempts = os.rename, []

        def sharing(src, dst):
            attempts.append(dst)
            if len(attempts) == 1:
                raise PermissionError(13, "in use")
            return real_rename(src, dst)
        with patch.object(studio_recovery.os, "rename", side_effect=sharing), \
             patch.object(studio_recovery.time, "sleep"):
            outcome = studio_recovery.restore_or_retire(self.game, log=lambda _: (_ for _ in ()).throw(OSError("log")))
        self.assertEqual(len(attempts), 2)
        self.assertTrue(Path(outcome["retired"]["archive"]).is_dir())
        self.assertFalse(backup.exists())

    def test_cross_volume_archive_failure_and_malformed_journal_block_with_path(self):
        backup = self.incident()
        with patch.object(studio_recovery.os, "rename", side_effect=OSError(18, "cross-device")):
            with self.assertRaisesRegex(studio_recovery.RecoveryBlocked, "another volume"):
                studio_recovery.restore_or_retire(self.game, **QUIET)
        self.assertTrue((backup / "index.json").is_file())
        (backup / "index.json").write_text("{not json", "utf-8")
        with self.assertRaisesRegex(studio_recovery.RecoveryBlocked, "unreadable or invalid"):
            studio_recovery.restore_or_retire(self.game, **QUIET)
        self.assertEqual((backup / "index.json").read_text("utf-8"), "{not json")

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "release" / "switch-0.9.py").is_file(),
                         "maintainer-only switch scripts (studio/release) are not part of the public source")
    def test_rollback_quiescence_passes_after_retirement_for_both_switch_scripts(self):
        program = self.root / "program"
        (program / "data").mkdir(parents=True)
        probe = SimpleNamespace(program=program, workspace=self.workspace)
        self.incident()
        modules = []
        for name in ("switch-0.8.py", "switch-0.9.py"):
            spec = importlib.util.spec_from_file_location(name[:-3].replace("-", "_").replace(".", "_"),
                                                          Path(__file__).resolve().parents[1] / "release" / name)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            modules.append(module)
            with self.assertRaisesRegex(RuntimeError, "recovery files"):
                module.Switch.quiescent(probe)
        self.retire()
        for module in modules:
            module.Switch.quiescent(probe)

    def test_stale_prepared_package_cannot_apply_to_updated_client(self):
        self.manifest("default_package", NEW, {"packb": b"B-new"})
        self.put(CACHE, b"B-new")
        with self.assertRaisesRegex(RuntimeError, "changed after this build"):
            installer.install_mod(self.game, self.stage(b"B-old"))
        self.assertEqual(self.live(CACHE), b"B-new")
        self.assertFalse(installer.recovery_pending(self.game))


if __name__ == "__main__":
    unittest.main()
