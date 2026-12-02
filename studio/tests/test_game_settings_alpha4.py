"""alpha.4 Game settings: camera angles, render distance, Wiki shortcut and window lifecycle."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.environ["LUKGG_EDITOR_SOURCE"])
import official_core
import service

APP = Path(__file__).resolve().parents[1] / "app"
UPSTREAM = Path(os.environ.get("LOCALAPPDATA", "")) / "luk-mods/azur-promilia-jp"
BASE = {"gameDir": "C:\\Game", "asset": [], "assetOff": [], "charactersOff": [], "donorUse": {}, "native": [],
        "language": "en", "noFade": True, "closeOnStart": False}


class Selection(unittest.TestCase):
    def setUp(self):
        p = patch.object(service, "settings", return_value=dict(BASE))
        p.start()
        self.addCleanup(p.stop)

    def test_new_settings_validate(self):
        ok = service.request_selection({"enhancedAngles": False, "renderDistance": 250})
        self.assertEqual((ok["enhancedAngles"], ok["renderDistance"]), (False, 250))
        for bad in ({"renderDistance": 255}, {"renderDistance": -10}, {"renderDistance": 300}, {"renderDistance": True},
                    {"renderDistance": "50"}, {"enhancedAngles": "yes"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                service.request_selection(bad)

    def test_unchosen_values_keep_the_launcher_settings_and_the_signature(self):
        value = service.request_selection({})
        self.assertNotIn("enhancedAngles", service.signature(value))
        self.assertNotIn("renderDistance", service.signature(value))
        chosen = service.request_selection({"enhancedAngles": True, "renderDistance": 0})
        self.assertEqual(service.signature(chosen)["renderDistance"], 0)
        self.assertIs(service.signature(chosen)["enhancedAngles"], True)

    def test_core_request_sends_only_chosen_values(self):
        sent = []

        class Fake:
            returncode = 0

            def __init__(self, args, **kw):
                sent.append(json.loads(Path(args[2]).read_text("utf-8")))

            def communicate(self):
                return 'RESULT {"ok": true}\n', ""
        with patch.object(service.subprocess, "Popen", Fake), patch.object(service, "core_home", return_value=Path("C:/core")):
            service.core("status", dict(BASE))
            service.core("status", {**BASE, "enhancedAngles": False, "renderDistance": 120})
        self.assertEqual(set(sent[0]["settings"]["mods"]), {"localization", "no-fade"})
        self.assertEqual(sent[1]["settings"]["mods"]["camera-angles"], {"enabled": False})
        self.assertEqual(sent[1]["settings"]["mods"]["mob-distance"], {"increase": 120})


class Launcher(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ["STUDIO_TEST_ROOT"])
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.core = self.root / "core-home"
        (self.core / "core/launcher").mkdir(parents=True)
        (self.core / "core/launcher/mod-window.js").write_text("", "utf-8")
        (self.core / "mods/wiki").mkdir(parents=True)
        for name in official_core.WIKI_FILES:
            (self.core / "mods/wiki" / name).write_text("{}", "utf-8")
        self.exe = self.root / "Launcher" / official_core.LAUNCHER_EXE
        (self.exe.parent / "resources/app").mkdir(parents=True)
        self.exe.write_bytes(b"MZ")
        (self.exe.parent / "resources/launcher.asar").write_bytes(b"")
        (self.exe.parent / "resources/app/main.js").write_text("", "utf-8")
        self.link(self.core)
        self.trusted = {str(self.exe.resolve())}
        verify = lambda path: str(path) in self.trusted  # Authenticode stand-in
        for p in (patch.dict(os.environ, {"LUKMODS_LAUNCHER": str(self.exe)}),
                  patch.object(official_core, "_registry_launchers", return_value=[]),
                  patch.object(official_core, "signed_by_publisher", verify),
                  patch.object(official_core.integration, "__defaults__", (verify,)),
                  patch.object(official_core.wiki_window, "__defaults__", (verify,))):
            p.start()
            self.addCleanup(p.stop)

    def link(self, mod_dir):
        (self.exe.parent / "resources/app/luk-mods.json").write_text(json.dumps({"modDir": str(mod_dir), "launcherVersion": "1.8.1"}), "utf-8")

    def test_integration_requires_the_entry_point_and_the_same_core(self):
        info = official_core.integration(None, self.core)
        self.assertTrue(info["integrated"] and info["sameCore"])
        self.assertEqual(info["launcherVersion"], "1.8.1")
        self.link(self.root / "other")
        self.assertFalse(official_core.integration(None, self.core)["sameCore"])
        self.link(self.core)
        (self.exe.parent / "resources/app.asar").write_bytes(b"")  # a launcher update restored it: app\ is inactive
        self.assertFalse(official_core.integration(None, self.core)["integrated"])
        (self.exe.parent / "resources/app.asar").unlink()
        (self.exe.parent / "resources/app/main.js").unlink()  # an official launcher update removed it
        info = official_core.integration(None, self.core)
        self.assertFalse(info["integrated"])
        self.assertIn("installer", info["problem"])

    def test_unsigned_candidates_are_skipped_for_a_verified_one(self):
        self.trusted.clear()
        info = official_core.integration(None, self.core)
        self.assertFalse(info["integrated"])
        self.assertIn("signed", info["problem"])
        real = self.root / "Real" / official_core.LAUNCHER_EXE
        shutil.copytree(self.exe.parent, real.parent)
        self.trusted.add(str(real.resolve()))
        with patch.object(official_core, "candidates", return_value=[self.exe, real]):
            self.assertEqual(official_core.integration(None, self.core)["launcher"], str(real.resolve()))

    def test_missing_launcher_and_custom_location(self):
        with patch.dict(os.environ, {"LUKMODS_LAUNCHER": str(self.root / "nowhere.exe")}):
            with patch.object(official_core, "candidates", return_value=[self.root / "nowhere.exe"]):
                self.assertFalse(official_core.integration(None, self.core)["integrated"])
        game = self.root / "D" / "AZUPRO_JP"
        beside = game.parent / "AZUPRO_JP_Gamelauncher" / official_core.LAUNCHER_EXE
        beside.parent.mkdir(parents=True)
        beside.write_bytes(b"MZ")
        with patch.dict(os.environ, {"LUKMODS_LAUNCHER": ""}):
            self.assertEqual(official_core.find_launcher(game), beside.resolve())

    def test_wiki_window_runs_only_the_verified_launcher_with_fixed_arguments(self):
        calls = []
        with patch.object(official_core.subprocess, "Popen", lambda args, **kw: calls.append((args, kw))):
            official_core.wiki_window(None, self.core, "reload")
            official_core.wiki_window(None, self.core, "quit")
            for bad in ("start", "--inspect"):
                with self.assertRaises(ValueError):
                    official_core.wiki_window(None, self.core, bad)
            (self.core / "mods/wiki/build-index.js").unlink()  # only the shell is installed
            with self.assertRaisesRegex(RuntimeError, "not downloaded"):
                official_core.wiki_window(None, self.core, "reload")
            (self.core / "mods/wiki/build-index.js").write_text("", "utf-8")
            self.link(self.root / "other")
            with self.assertRaises(RuntimeError):
                official_core.wiki_window(None, self.core, "reload")
        self.assertEqual(calls[0][0], [str(self.exe.resolve()), "--luk-mod-window", "wiki", "--reload", "--luk-launcher-pid", "0"])
        self.assertEqual(calls[1][0][3], "--quit")
        self.assertNotIn("shell", calls[0][1])
        self.assertEqual(len(calls), 2)

    def test_wiki_log_lines(self):
        (self.core / "log.txt").write_text("a [launcher] x\nb [window:wiki] The hotkey F10 is taken by another program\n", "utf-8")
        self.assertEqual(official_core.wiki_log(self.core), ["b [window:wiki] The hotkey F10 is taken by another program"])


@unittest.skipUnless((UPSTREAM / "core/system/mod-folder.js").is_file() and (UPSTREAM / "mods/camera/mod.json").is_file()
                     and shutil.which("node"), "official LUK.GG core 0.5 and node not available")
class Bridge(unittest.TestCase):
    """The real installed core, copied: the live core and its settings are never written."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ["STUDIO_TEST_ROOT"])
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "core"
        shutil.copytree(UPSTREAM / "core", self.home / "core")
        shutil.copytree(UPSTREAM / "mods", self.home / "mods")
        (self.home / "data").mkdir()
        self.settings = {"mods": {"camera": {"cells": {"pre_worldVirtualCamera.prefab": {"noPitchClamp": True}}},
                                  "wiki": {"hotkey": "F10"}, "other": {"x": 1}}, "gameDir": "C:\\Nowhere", "closeLauncherAfterStart": True}
        (self.home / "data/settings.json").write_text(json.dumps(self.settings), "utf-8")

    def run_bridge(self, request):
        path = self.home.parent / "req.json"
        path.write_text(json.dumps({"modDir": str(self.home), **request}), "utf-8")
        out = subprocess.run(["node", str(APP / "core-bridge.js"), str(path)], capture_output=True, text=True, encoding="utf-8").stdout
        line = next((l for l in out.splitlines() if l.startswith(("RESULT ", "FAIL "))), "FAIL no output")
        return json.loads(line[7:]) if line.startswith("RESULT ") else line[5:]

    def test_status_reports_angles_distance_and_wiki(self):
        r = self.run_bridge({"action": "status"})
        self.assertFalse(r["camera"]["angles"])  # only the world camera row is set: not the whole group
        self.assertEqual((r["distance"]["min"], r["distance"]["max"], r["distance"]["step"]), (0, 250, 10))
        self.assertIn("map marker", r["distance"]["hint"])
        self.assertEqual(r["wiki"]["hotkey"], "F10")
        self.assertEqual([o["value"] for o in r["wiki"]["options"]], list(official_core.WIKI_HOTKEYS))

    def test_angles_and_distance_requests_change_only_their_own_values(self):
        r = self.run_bridge({"action": "status", "settings": {"mods": {"camera-angles": {"enabled": True}, "mob-distance": {"increase": 120}}}})
        mods = {m["id"]: m["settings"] for m in r["mods"]}
        cells = mods["camera"]["cells"]
        self.assertTrue(all(row.get("noPitchClamp") for row in cells.values()))
        self.assertFalse(any(row.get("noPlayerPitchFade") for row in cells.values()))  # fading untouched
        self.assertEqual(mods["mob-distance"]["increase"], 120)
        self.assertTrue(r["camera"]["angles"])
        off = self.run_bridge({"action": "status", "settings": {"mods": {"camera-angles": {"enabled": False}}}})
        # the saved matrix sets the clamp on one camera only: it reads as off, and "off" leaves it alone
        self.assertEqual({m["id"]: m["settings"] for m in off["mods"]}["camera"]["cells"], self.settings["mods"]["camera"]["cells"])
        saved = json.loads((self.home / "data/settings.json").read_text("utf-8"))
        self.assertEqual(saved, self.settings)  # status never writes the shared settings

    def test_save_wiki_changes_only_the_shortcut(self):
        self.assertEqual(self.run_bridge({"action": "save-wiki", "hotkey": "Alt+W"})["wiki"]["hotkey"], "Alt+W")
        saved = json.loads((self.home / "data/settings.json").read_text("utf-8"))
        self.assertEqual(saved["mods"]["wiki"], {"hotkey": "Alt+W"})
        for key in ("camera", "other"):
            self.assertEqual(saved["mods"][key], self.settings["mods"][key])
        self.assertTrue(saved["closeLauncherAfterStart"])
        self.assertIn("not offered", self.run_bridge({"action": "save-wiki", "hotkey": "Ctrl+Alt+Del"}))
        self.assertEqual(json.loads((self.home / "data/settings.json").read_text("utf-8"))["mods"]["wiki"], {"hotkey": "Alt+W"})


if __name__ == "__main__":
    unittest.main()
