"""alpha.6: the Wiki shortcut save runs end to end (service.wiki_setting -> service.bridge ->
core-bridge.js save-wiki) on a temporary copy of the official core. alpha.5 failed every save with
UnboundLocalError ('folder') because an alpha.4 edit had left the request-folder assignment behind
a raise; the earlier tests mocked around this function, so nothing executed it."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.environ["LUKGG_EDITOR_SOURCE"])
import official_core
import service
from ap_modding import installer

APP = Path(__file__).resolve().parents[1] / "app"
UPSTREAM = Path(os.environ.get("LOCALAPPDATA", "")) / "luk-mods/azur-promilia-jp"
# Studio's pinned Node runtime: LUKGG_TEST_NODE, else node on PATH (no machine-specific default).
NODE = Path(os.environ.get("LUKGG_TEST_NODE") or shutil.which("node") or "node.exe")


@unittest.skipUnless((UPSTREAM / "mods/wiki/wiki.js").is_file() and NODE.is_file(), "official LUK.GG core with its Wiki, and Studio's Node runtime, not available")
class WikiSetting(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ["STUDIO_TEST_ROOT"])
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        # a Studio root with the bridge under test and the pinned Node runtime (hard link when possible)
        self.root = base / "studio"
        (self.root / "app").mkdir(parents=True)
        shutil.copy2(APP / "core-bridge.js", self.root / "app/core-bridge.js")
        (self.root / "Components/Node").mkdir(parents=True)
        try:
            os.link(NODE, self.root / "Components/Node/node.exe")
        except OSError:
            shutil.copy2(NODE, self.root / "Components/Node/node.exe")
        self.data = self.root / "data"
        self.data.mkdir()
        # a copy of the official core: the real save-wiki contract and the real Wiki options
        self.home = base / "core"
        shutil.copytree(UPSTREAM / "core", self.home / "core")
        shutil.copytree(UPSTREAM / "mods", self.home / "mods")
        (self.home / "data").mkdir()
        self.settings = {"mods": {"wiki": {"hotkey": "F10", "futureWikiField": 7}, "example-range": {"increase": 1080},
                                  "camera": {"cells": {"pre_worldVirtualCamera.prefab": {"noPitchClamp": True}}}},
                         "gameDir": "C:\\Games\\AZUPRO_JP", "autoUpdate": False, "closeLauncherAfterStart": True, "unknownTop": {"a": 1}}
        self.write(self.settings)
        self.windows = []
        for p in (patch.object(service, "ROOT", self.root), patch.object(service, "DATA", self.data),
                  patch.object(service, "core_home", return_value=self.home),
                  patch.object(service, "log", lambda *_: None),
                  patch.object(service, "game_is_running", return_value=False),
                  patch.object(installer, "process_running", return_value=False),
                  patch.object(official_core, "wiki_window", lambda root, home, mode: self.windows.append(mode))):
            p.start()
            self.addCleanup(p.stop)

    def write(self, value):
        (self.home / "data/settings.json").write_text(json.dumps(value), "utf-8")

    def saved(self):
        return json.loads((self.home / "data/settings.json").read_text("utf-8"))

    def requests_left(self):
        folder = self.data / "requests"
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []

    def status_hotkey(self):
        """What a restarted Studio (and the official launcher's settings) read back."""
        request = self.data / "status.json"
        request.write_text(json.dumps({"action": "status", "modDir": str(self.home)}), "utf-8")
        import subprocess
        out = subprocess.run([str(NODE), str(APP / "core-bridge.js"), str(request)], capture_output=True, text=True, encoding="utf-8").stdout
        result = json.loads(next(l for l in out.splitlines() if l.startswith("RESULT "))[7:])
        return result["wiki"]["hotkey"]

    def test_change_disable_reenable_and_persist(self):
        for hotkey, expect in (("CommandOrControl+Shift+F", "Ctrl+Shift+F"), ("Alt+W", "Alt+W"), ("F10", "F10"),
                               ("none", "turned off"), ("F10", "F10")):
            with self.subTest(hotkey=hotkey):
                message = service.wiki_setting({"hotkey": hotkey})["message"]
                self.assertIn(expect, message)
                after = self.saved()
                self.assertEqual(after["mods"]["wiki"], {"hotkey": hotkey, "futureWikiField": 7})
                for key in ("example-range", "camera"):
                    self.assertEqual(after["mods"][key], self.settings["mods"][key])
                for key in ("gameDir", "autoUpdate", "closeLauncherAfterStart", "unknownTop"):
                    self.assertEqual(after[key], self.settings[key])
                self.assertEqual(self.status_hotkey(), hotkey)  # what Studio and the launcher read after a restart
                self.assertEqual(self.requests_left(), [])     # the request file is always removed
        self.assertEqual(self.windows, [])  # the game is not running: no window to update

    def test_running_game_updates_the_wiki_window(self):
        with patch.object(service, "game_is_running", return_value=True), patch.object(service, "settings", return_value={}), \
                patch.object(service, "install", return_value=type("G", (), {"root": Path("C:/Game")})()):
            service.wiki_setting({"hotkey": "CommandOrControl+Shift+F"})
            service.wiki_setting({"hotkey": "none"})
        self.assertEqual(self.windows, ["reload", "quit"])

    def test_a_running_wiki_window_is_not_the_launcher(self):
        """Codex review (alpha.6): the Wiki window runs the launcher program; it must not block changes."""
        wiki = '"C:/L/AZUPRO_JP_Gamelauncher.exe" --luk-mod-window wiki --reload --luk-launcher-pid 0'
        helpers = ['"C:/L/AZUPRO_JP_Gamelauncher.exe" --type=renderer --user-data-dir=x', '"C:/L/AZUPRO_JP_Gamelauncher.exe" --type=gpu-process']
        with patch.object(installer, "process_running", return_value=True), \
                patch.object(installer, "_command_lines", return_value=[wiki] + helpers), \
                patch.object(service, "game_is_running", return_value=True), patch.object(service, "settings", return_value={}), \
                patch.object(service, "install", return_value=type("G", (), {"root": Path("C:/Game")})()):
            self.assertFalse(installer.launcher_running())
            service.wiki_setting({"hotkey": "Alt+W"})
            service.wiki_setting({"hotkey": "none"})
            service.wiki_setting({"hotkey": "F10"})
        self.assertEqual(self.saved()["mods"]["wiki"]["hotkey"], "F10")
        self.assertEqual(self.windows, ["reload", "quit", "reload"])

    def test_launcher_detection_is_conservative(self):
        with patch.object(installer, "process_running", return_value=True):
            for lines, expect in (([], False), ([""], True), (None, True),
                                  (['"C:/L/AZUPRO_JP_Gamelauncher.exe"'], True),
                                  (['"C:/L/AZUPRO_JP_Gamelauncher.exe" --type=utility'], False)):
                with self.subTest(lines=lines), patch.object(installer, "_command_lines", return_value=lines):
                    self.assertEqual(installer.launcher_running(), expect)
            with patch.object(installer, "_command_lines", side_effect=OSError("no powershell")):
                self.assertTrue(installer.launcher_running())
        with patch.object(installer, "process_running", return_value=False), patch.object(installer, "_command_lines") as lines:
            self.assertFalse(installer.launcher_running())
            lines.assert_not_called()  # the cheap check first

    def test_window_update_failure_never_fails_a_completed_save(self):
        with patch.object(service, "game_is_running", side_effect=RuntimeError("tasklist failed")):
            result = service.wiki_setting({"hotkey": "Alt+W"})
        self.assertIn("saved", result["message"])
        self.assertEqual(self.saved()["mods"]["wiki"]["hotkey"], "Alt+W")

    def test_unreadable_settings_file_is_not_treated_as_missing(self):
        target = self.home / "data/settings.json"
        target.unlink()
        target.mkdir()  # reading fails with something other than "missing"
        with self.assertRaisesRegex(RuntimeError, "could not be read"):
            service.wiki_setting({"hotkey": "Alt+W"})
        self.assertTrue(target.is_dir())
        target.rmdir()
        self.assertIn("Alt+W", service.wiki_setting({"hotkey": "Alt+W"})["message"])  # truly missing: a fresh file
        self.assertEqual(self.saved(), {"mods": {"wiki": {"hotkey": "Alt+W"}}})

    def test_request_is_cleaned_up_when_writing_it_fails(self):
        real = service.write
        def failing(path, value):
            if str(path).endswith(".core.json"):
                Path(str(path) + ".x.writing").write_text("partial", "utf-8")
                raise OSError("disk full")
            return real(path, value)
        with patch.object(service, "write", failing):
            with self.assertRaises(OSError):
                service.wiki_setting({"hotkey": "Alt+W"})
        self.assertEqual([n for n in self.requests_left() if n.endswith(".core.json")], [])
        self.assertEqual(self.saved(), self.settings)

    def test_invalid_shortcut_changes_nothing(self):
        for bad in ("F9", "Ctrl+Alt+Del", "", None, "f10"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                service.wiki_setting({"hotkey": bad})
        self.assertEqual(self.saved(), self.settings)
        self.assertEqual(self.requests_left(), [])

    def test_failed_saves_change_nothing_and_leave_no_request(self):
        damaged = '{"mods": {"wiki": {"hotkey": "F10"'
        (self.home / "data/settings.json").write_text(damaged, "utf-8")
        with self.assertRaisesRegex(RuntimeError, "could not be read"):
            service.wiki_setting({"hotkey": "Alt+W"})
        self.assertEqual((self.home / "data/settings.json").read_text("utf-8"), damaged)  # never replaced by defaults
        self.assertEqual(self.requests_left(), [])
        self.write({"mods": {"wiki": "F10"}})
        with self.assertRaisesRegex(RuntimeError, "unexpected shape"):
            service.wiki_setting({"hotkey": "Alt+W"})
        self.assertEqual(self.saved(), {"mods": {"wiki": "F10"}})

    def test_official_launcher_open_or_wiki_missing_refuses(self):
        launcher = '"C:/L/AZUPRO_JP_Gamelauncher.exe"'
        with patch.object(installer, "process_running", return_value=True), \
                patch.object(installer, "_command_lines", return_value=[launcher, launcher + " --luk-mod-window wiki --reload --luk-launcher-pid 0"]):
            with self.assertRaisesRegex(RuntimeError, "Close the official launcher"):  # the launcher plus its Wiki
                service.wiki_setting({"hotkey": "Alt+W"})
        (self.home / "mods/wiki/build-index.js").unlink()  # only the shell of the Wiki is installed
        with self.assertRaisesRegex(RuntimeError, "not downloaded"):
            service.wiki_setting({"hotkey": "Alt+W"})
        self.assertEqual(self.saved(), self.settings)
        self.assertIn("turned off", service.wiki_setting({"hotkey": "none"})["message"])  # turning it off still works
        self.assertEqual(self.saved()["mods"]["wiki"]["hotkey"], "none")
        self.assertEqual(self.requests_left(), [])


if __name__ == "__main__":
    unittest.main()
