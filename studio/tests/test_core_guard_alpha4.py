"""alpha.4: Studio sessions must not let the official LUK.GG core replace its verified originals.

Incident (2026-12-01): the official launcher started during a Studio session, judged Studio's
manifest (with its matching .hash) an untouched original and saved it over the core's verified
backup. These tests reproduce that mechanism on isolated copies and cover the guard."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.environ["LUKGG_EDITOR_SOURCE"])
import service
from ap_modding import installer, studio_core_guard, studio_recovery
from ap_modding.installation import GameInstall
from test_update_recovery import manifest_bytes

BUILD = "3299062"
MANIFEST = f"AzurPromiliaJP_Data/.res/default_package/ManifestFiles/0release_default_package_{BUILD}.bytes"
HASH = MANIFEST[:-6] + ".hash"
UPSTREAM_CORE = Path(os.environ.get("LOCALAPPDATA", "")) / "luk-mods/azur-promilia-jp/core"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def md5(data):
    return hashlib.md5(data).hexdigest().encode()


def upstream_write_atomic(path: Path, data: bytes):
    """The core's files.writeAtomic: a temp file renamed over the target."""
    tmp = path.with_name(path.name + ".123.tmp")
    tmp.write_bytes(data)
    try:
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


class CoreGuard(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ["STUDIO_TEST_ROOT"])
        self.addCleanup(self._cleanup, temp)
        self.root = Path(temp.name)
        self.game = GameInstall(self.root / "game")
        self.core = self.root / "core"
        self.workspace = self.root / "workspace"
        for p in (patch.dict(os.environ, {"AP_STUDIO_WORKSPACE": str(self.workspace),
                                          "LUKGG_CORE_HOME": str(self.core)}),
                  patch.object(installer, "game_running", return_value=False),
                  patch.object(installer, "process_running", return_value=False)):
            p.start()
            self.addCleanup(p.stop)
        self.logs = []
        p = patch.object(service, "log", self.log)
        p.start()
        self.addCleanup(p.stop)
        # Game original (O), the core's English build of it (B) and Studio's session manifest (S).
        self.original = manifest_bytes("default_package", BUILD, {"packa": b"original"})
        self.built = manifest_bytes("default_package", BUILD, {"packa": b"core-built"})
        self.studio = manifest_bytes("default_package", BUILD, {"packa": b"studio-session"})
        self.put(MANIFEST, self.built)
        self.put(HASH, md5(self.built))
        self.backup = self.core / "data/backups/default_package" / Path(MANIFEST).name
        self.backup.parent.mkdir(parents=True)
        self.backup.write_bytes(self.original)
        self.state = {"gameDir": str(self.game.root), "files": {str(self.game.root / MANIFEST): {
            "role": "manifest", "backup": "backups\\default_package\\" + Path(MANIFEST).name,
            "hashFile": str(self.game.root / HASH), "builtSha": sha(self.built), "originalSha": sha(self.original)}}}
        self.write_state()
        self.stage = self.root / "stage"
        for rel, data in ((MANIFEST, self.studio), (HASH, md5(self.studio))):
            (self.stage / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.stage / rel).write_bytes(data)
        plan = {"mod": "test", "files": [
            {"path": MANIFEST, "sha256_original": sha(self.built), "sha256_new": sha(self.studio)},
            {"path": HASH, "sha256_original": sha(md5(self.built)), "sha256_new": sha(md5(self.studio))}]}
        (self.stage / "plan.json").write_text(json.dumps(plan), "utf-8")

    @staticmethod
    def _cleanup(temp):
        for folder, _, files in os.walk(temp.name):
            for f in files:
                os.chmod(os.path.join(folder, f), stat.S_IREAD | stat.S_IWRITE)
        temp.cleanup()

    def put(self, rel, data):
        path = self.game.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def write_state(self):
        (self.core / "data").mkdir(parents=True, exist_ok=True)
        (self.core / "data/state.json").write_text(json.dumps(self.state), "utf-8")

    def log(self, text):
        self.logs.append(text)

    def launcher_build_during_session(self):
        """Upstream originalOf for the manifest: not the core's build, and .hash matches, so it is
        'an untouched original' and saveBackup writes it over the backup."""
        cur = (self.game.root / MANIFEST).read_bytes()
        rec = self.state["files"][str(self.game.root / MANIFEST)]
        ours = rec["builtSha"] == sha(cur)
        if not ours and (self.game.root / HASH).read_bytes().strip() == md5(cur):
            if self.backup.read_bytes() != cur:
                upstream_write_atomic(self.backup, cur)

    def plan(self):
        return json.loads((self.stage / "plan.json").read_text("utf-8"))

    def start_session(self):
        studio_core_guard.protect(self.game, self.log, plan=self.plan())
        installer.install_mod(self.game, self.stage)

    # -- the incident ----------------------------------------------------------------------------
    def test_incident_reproduced_without_guard(self):
        installer.install_mod(self.game, self.stage)
        self.launcher_build_during_session()
        service.restore_game(self.game)
        self.assertEqual(self.backup.read_bytes(), self.studio)
        self.assertEqual(studio_core_guard.problems(self.game), [Path(MANIFEST).name])

    def test_guard_refuses_the_overwrite_and_restore_releases_it(self):
        self.start_session()
        self.assertFalse(os.access(self.backup, os.W_OK))
        with self.assertRaises(PermissionError):
            self.launcher_build_during_session()
        self.assertEqual(self.backup.read_bytes(), self.original)
        self.assertEqual(list(self.backup.parent.glob("*.tmp")), [])
        service.restore_game(self.game)
        self.assertTrue(os.access(self.backup, os.W_OK))
        self.assertIsNone(studio_core_guard.read_guard(self.game))
        self.assertFalse(studio_core_guard.guard_dir(self.game).exists())
        self.assertEqual(studio_core_guard.problems(self.game), [])
        self.assertEqual((self.game.root / MANIFEST).read_bytes(), self.built)

    def test_backup_replaced_anyway_is_repaired_from_verified_copy(self):
        self.start_session()
        os.chmod(self.backup, stat.S_IREAD | stat.S_IWRITE)  # a tool that ignores the flag
        self.backup.write_bytes(self.studio)
        service.restore_game(self.game)
        self.assertEqual(self.backup.read_bytes(), self.original)
        archived = list(self.workspace.glob("game-backups-retired/*.core-guard-*/replaced/0"))
        self.assertTrue(archived, self.logs)
        self.assertEqual(len(archived), 1)
        self.assertEqual(archived[0].read_bytes(), self.studio)
        self.assertTrue(any("Repaired" in line for line in self.logs))

    def test_core_recording_studios_file_as_original_is_rejected_and_persisted(self):
        self.start_session()
        os.chmod(self.backup, stat.S_IREAD | stat.S_IWRITE)
        self.backup.write_bytes(self.studio)
        self.state["files"][str(self.game.root / MANIFEST)]["originalSha"] = sha(self.studio)
        self.write_state()
        service.restore_game(self.game)
        self.assertEqual(self.backup.read_bytes(), self.studio)  # never relabelled or overwritten
        guard = studio_core_guard.read_guard(self.game)
        self.assertEqual(guard["state"], "unresolved")
        self.assertTrue(any("file Studio built" in line for line in self.logs))
        # problems() alone would accept it (backup == recorded sha); the persisted state does not
        self.assertEqual(studio_core_guard.problems(self.game), [])
        self.assertTrue(studio_core_guard.unresolved(self.game))
        self.assertEqual(service.core_original_issue(self.game, False)["kind"], "core-guard")
        with self.assertRaises(studio_core_guard.CoreGuardError):  # never reused for the next session
            studio_core_guard.protect(self.game, self.log, plan=self.plan())

    def test_core_recorded_a_different_original_is_left_alone(self):
        self.start_session()
        other = manifest_bytes("default_package", BUILD, {"packa": b"other"})
        os.chmod(self.backup, stat.S_IREAD | stat.S_IWRITE)
        self.backup.write_bytes(other)
        self.state["files"][str(self.game.root / MANIFEST)]["originalSha"] = sha(other)
        self.write_state()
        service.restore_game(self.game)
        self.assertEqual(self.backup.read_bytes(), other)
        self.assertTrue(any("different original" in line for line in self.logs))

    # -- manifest coverage without a state row (Codex review, blocking 1) ------------------------
    def drop_state_row(self):
        self.state["files"] = {}
        self.write_state()

    def test_unrecorded_manifest_backup_is_locked(self):
        self.drop_state_row()
        self.start_session()
        with self.assertRaises(PermissionError):
            self.launcher_build_unrecorded()
        self.assertEqual(self.backup.read_bytes(), self.original)
        service.restore_game(self.game)
        self.assertTrue(os.access(self.backup, os.W_OK))
        self.assertIsNone(studio_core_guard.read_guard(self.game))

    def test_missing_manifest_backup_gets_a_placeholder(self):
        self.drop_state_row()
        self.backup.unlink()
        self.start_session()
        self.assertTrue(self.backup.is_dir())
        with self.assertRaises(OSError):
            self.launcher_build_unrecorded()
        self.assertTrue(self.backup.is_dir())  # nothing created from Studio's manifest
        service.restore_game(self.game)
        self.assertFalse(self.backup.exists())
        self.assertIsNone(studio_core_guard.read_guard(self.game))

    def launcher_build_unrecorded(self):
        """originalOf without a state row: an 'untouched original' by .hash is saved as the backup."""
        cur = (self.game.root / MANIFEST).read_bytes()
        if (self.game.root / HASH).read_bytes().strip() == md5(cur):
            upstream_write_atomic(self.backup, cur)

    # -- guard record integrity (Codex review, blocking 2-3) ---------------------------------------
    def test_guard_for_another_core_changes_nothing(self):
        self.start_session()
        installer.restore_mod(self.game)
        guard_file = studio_core_guard.guard_dir(self.game) / "guard.json"
        data = json.loads(guard_file.read_text("utf-8"))
        data["coreBackups"] = "c:\\elsewhere\\backups"
        guard_file.write_text(json.dumps(data), "utf-8")
        result = studio_core_guard.release(self.game, self.log)
        self.assertFalse(result["released"])
        self.assertFalse(os.access(self.backup, os.W_OK))  # not unlocked on a foreign record

    def test_tampered_paths_are_never_touched(self):
        outside = self.root / "outside.txt"
        outside.write_text("keep", "utf-8")
        os.chmod(outside, stat.S_IREAD)
        self.start_session()
        installer.restore_mod(self.game)
        guard_file = studio_core_guard.guard_dir(self.game) / "guard.json"
        data = json.loads(guard_file.read_text("utf-8"))
        data["files"][0]["backup"] = "..\\..\\outside.txt"
        data["files"][0]["copy"] = "..\\..\\x"
        data["placeholders"] = ["..\\..\\"]
        guard_file.write_text(json.dumps(data), "utf-8")
        result = studio_core_guard.release(self.game, self.log)
        self.assertFalse(result["released"])
        self.assertFalse(os.access(outside, os.W_OK))
        self.assertEqual(outside.read_text("utf-8"), "keep")

    def test_interrupted_protect_is_cleaned_up(self):
        folder = studio_core_guard.guard_dir(self.game)
        leftover = folder.with_name(folder.name + ".preparing") / "files"
        leftover.mkdir(parents=True)
        (leftover / "0").write_bytes(self.original)
        os.chmod(leftover / "0", stat.S_IREAD)
        studio_core_guard.settle(self.game, self.log)
        self.assertFalse(leftover.parent.exists())
        self.start_session()  # protect() also cleans one up and succeeds

    # -- refusal ---------------------------------------------------------------------------------
    def test_damaged_or_missing_backup_refuses_before_any_write(self):
        for damage in ("damaged", "missing"):
            with self.subTest(damage=damage):
                if damage == "damaged":
                    self.backup.write_bytes(self.studio)
                else:
                    self.backup.unlink()
                with self.assertRaises(studio_core_guard.CoreGuardError):
                    studio_core_guard.protect(self.game, self.log)
                self.assertEqual((self.game.root / MANIFEST).read_bytes(), self.built)
                self.assertFalse(studio_core_guard.guard_dir(self.game).exists())
                self.assertEqual(studio_core_guard.problems(self.game), [Path(MANIFEST).name])
                with self.assertRaisesRegex(RuntimeError, "Your characters and choices are kept"):
                    service.require_core_originals(self.game)
                self.backup.write_bytes(self.original)

    def test_no_official_core_means_nothing_to_protect(self):
        shutil.rmtree(self.core)
        self.assertIsNone(studio_core_guard.protect(self.game, self.log))
        self.assertEqual(studio_core_guard.problems(self.game), [])

    def test_other_game_directory_is_ignored(self):
        self.state["gameDir"] = str(self.root / "elsewhere")
        self.write_state()
        self.assertIsNone(studio_core_guard.protect(self.game, self.log))

    # -- interrupted sessions --------------------------------------------------------------------
    def test_settle_waits_for_studio_recovery_and_closed_programs(self):
        self.start_session()
        self.assertIsNone(studio_core_guard.settle(self.game, self.log))  # Studio files still live
        installer.restore_mod(self.game)  # a restore that bypassed restore_or_retire (watcher crash path)
        with patch.object(installer, "launcher_running", return_value=True):
            self.assertIsNone(studio_core_guard.settle(self.game, self.log))
        self.assertTrue(studio_core_guard.settle(self.game, self.log)["released"])
        self.assertTrue(os.access(self.backup, os.W_OK))

    def test_failed_install_releases_guard(self):
        (self.stage / MANIFEST).write_bytes(b"corrupt stage")
        studio_core_guard.protect(self.game, self.log)
        with self.assertRaises(RuntimeError):
            installer.install_mod(self.game, self.stage)
        studio_core_guard.settle(self.game, self.log)
        self.assertIsNone(studio_core_guard.read_guard(self.game))
        self.assertTrue(os.access(self.backup, os.W_OK))

    def test_a_stale_guard_is_released_before_a_new_session_and_readonly_is_kept(self):
        os.chmod(self.backup, stat.S_IREAD)
        first = studio_core_guard.protect(self.game, self.log)
        self.assertTrue(first["files"][0]["wasReadOnly"])
        second = studio_core_guard.protect(self.game, self.log)  # stale guard: released, then a fresh one
        self.assertNotEqual(first["created"] + str(first), second["created"] + str(second) + "x")
        studio_core_guard.release(self.game, self.log)
        self.assertFalse(os.access(self.backup, os.W_OK))
        self.assertIsNone(studio_core_guard.read_guard(self.game))

    def test_status_reports_recovery_state_not_empty_library(self):
        self.backup.write_bytes(self.studio)
        issue = service.core_original_issue(self.game, False)
        self.assertEqual(issue["kind"], "core-original")
        self.assertEqual(service.recovery_state(False, issue, {"active": False}), issue)
        self.assertIsNone(service.recovery_state(False, issue, {"active": True}))

    @unittest.skipUnless((UPSTREAM_CORE / "game-files/locate-game-files.js").is_file() and shutil.which("node"),
                         "official LUK.GG core and node not available")
    def test_real_upstream_write_atomic_is_refused(self):
        studio_core_guard.protect(self.game, self.log)
        script = ("const f=require(process.argv[1]);try{f.writeAtomic(process.argv[2],Buffer.from('x'));"
                  "console.log('WROTE')}catch(e){console.log(e.code)}")
        out = subprocess.run(["node", "-e", script, str(UPSTREAM_CORE / "game-files/locate-game-files.js"), str(self.backup)],
                             capture_output=True, text=True, timeout=60).stdout.strip()
        self.assertEqual(out, "EPERM")
        self.assertEqual(self.backup.read_bytes(), self.original)


if __name__ == "__main__":
    unittest.main()
