"""alpha.5: metadata-driven settings for the official core's modules (e.g. a locally installed
module), shared-settings integrity, update checks and guards. Runs on temporary copies only."""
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
EXAMPLE = {"id": "example-range", "name": "Example range", "section": "Graphics", "order": 26, "version": "0.3.0",
        "entry": "example-range.js", "edits": ["string-pool"],
        "settings": [{"key": "increase", "type": "range", "label": "Example range increase", "hint": "h",
                      "min": 0, "max": 19965, "step": 5, "prefix": "+", "suffix": " m", "default": 19965}]}
EXAMPLE_JS = ("'use strict';\nconst plan=(s)=>({increase:Math.round(Number(s.increase))||0});\n"
           "module.exports={prepare:({settings})=>({fingerprint:'example-range:+'+plan(settings).increase}),edits:()=>({})};\n")


@unittest.skipUnless((UPSTREAM / "core/system/mod-folder.js").is_file() and shutil.which("node"), "official LUK.GG core and node not available")
class Modules(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ["STUDIO_TEST_ROOT"])
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "core"
        shutil.copytree(UPSTREAM / "core", self.home / "core")
        shutil.copytree(UPSTREAM / "mods", self.home / "mods", ignore=shutil.ignore_patterns("example-range"))
        self.module("example-range", EXAMPLE, EXAMPLE_JS)  # a stand-in for a locally installed module
        (self.home / "data").mkdir()
        self.settings = {"mods": {"example-range": {"increase": 1080, "futureField": "kept"}, "mob-distance": {"increase": 0},
                                  "unknown-mod": {"x": 1}, "wiki": {"hotkey": "F10"}},
                         "gameDir": "C:\\Nowhere", "closeLauncherAfterStart": True, "someNewTopLevel": [1, 2]}
        self.write_settings(self.settings)

    def module(self, name, meta, js=None, raw=None):
        d = self.home / "mods" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "mod.json").write_text(raw if raw is not None else json.dumps(meta), "utf-8")
        if js:
            (d / meta["entry"]).write_text(js, "utf-8")

    def write_settings(self, value):
        (self.home / "data/settings.json").write_text(json.dumps(value), "utf-8")

    def saved(self):
        return json.loads((self.home / "data/settings.json").read_text("utf-8"))

    def run_bridge(self, request):
        path = self.home.parent / "req.json"
        path.write_text(json.dumps({"modDir": str(self.home), **request}), "utf-8")
        out = subprocess.run(["node", str(APP / "core-bridge.js"), str(path)], capture_output=True, text=True, encoding="utf-8").stdout
        line = next((l for l in out.splitlines() if l.startswith(("RESULT ", "FAIL "))), "FAIL no output")
        return json.loads(line[7:]) if line.startswith("RESULT ") else line[5:]

    def modules(self):
        r = self.run_bridge({"action": "status"})
        return {m["id"]: m for m in r["modules"]}, r

    # -- discovery ----------------------------------------------------------------------------------
    def test_local_module_is_discovered_from_metadata_and_keeps_its_value(self):
        mods, r = self.modules()
        s = mods["example-range"]["settings"][0]
        self.assertEqual((s["type"], s["min"], s["max"], s["step"], s["prefix"], s["suffix"], s["default"]), ("range", 0, 19965, 5, "+", " m", 19965))
        self.assertEqual(s["value"], 1080)  # never the default
        self.assertTrue(s["saved"])
        self.assertEqual((mods["example-range"]["section"], mods["example-range"]["order"]), ("Graphics", 26))
        self.assertEqual([m["id"] for m in r["modules"]][:2], ["mob-distance", "example-range"])  # by order
        self.assertIn("example-range", [m["id"] for m in r["mods"]])  # already part of builds
        self.assertEqual(self.saved(), self.settings)  # status writes nothing
        for special in ("localization", "camera", "wiki"):
            self.assertNotIn(special, mods)

    def test_future_modules_and_bad_metadata(self):
        self.module("tool-toggle", {"id": "tool-toggle", "name": "Tool", "section": "Tools", "order": 41, "edits": [],
                                    "settings": [{"key": "on", "type": "toggle", "label": "Use it", "default": False}]})
        self.module("listed-choice", {"id": "listed-choice", "name": "Choice", "section": "Graphics", "order": 30, "edits": [],
                                      "settings": [{"key": "mode", "type": "choice", "label": "Mode", "default": "b",
                                                    "options": [{"value": "a", "label": "A"}, {"value": "b", "label": "B"}]}]})
        self.module("odd-types", {"id": "odd-types", "name": "Odd", "section": "Graphics", "order": 31, "edits": [],
                                  "settings": [{"key": "c", "type": "color", "label": "Colour"}, {"key": "r", "type": "range", "label": "Bad range", "min": 5, "max": 1},
                                               {"key": "../x", "type": "toggle", "label": "Bad key"}]})
        self.module("broken-json", {}, raw="{ not json")
        self.module("wrong-id", {"id": "something-else", "settings": [{"key": "k", "type": "toggle"}]})
        mods, _ = self.modules()
        self.assertEqual(mods["tool-toggle"]["section"], "Tools")
        self.assertEqual(mods["listed-choice"]["settings"][0]["value"], "b")
        self.assertEqual(mods["odd-types"]["settings"], [])
        self.assertEqual(len(mods["odd-types"]["unsupported"]), 3)
        self.assertIn("error", mods["broken-json"])
        self.assertNotIn("wrong-id", mods)
        self.assertNotIn("something-else", mods)
        shutil.rmtree(self.home / "mods/tool-toggle")  # removed modules disappear on the next refresh
        self.assertNotIn("tool-toggle", self.modules()[0])

    # -- saving -------------------------------------------------------------------------------------
    def test_field_level_save_keeps_everything_else(self):
        r = self.run_bridge({"action": "save-settings", "changes": [{"modId": "example-range", "key": "increase", "value": 1500}],
                             "autoUpdate": False})
        self.assertEqual(r["saved"], 1)
        after = self.saved()
        self.assertEqual(after["mods"]["example-range"], {"increase": 1500, "futureField": "kept"})
        self.assertFalse(after["autoUpdate"])
        for key in ("mob-distance", "unknown-mod", "wiki"):
            self.assertEqual(after["mods"][key], self.settings["mods"][key])
        self.assertEqual((after["someNewTopLevel"], after["closeLauncherAfterStart"], after["gameDir"]), ([1, 2], True, "C:\\Nowhere"))

    def test_invalid_changes_are_refused_without_writing(self):
        bad = [{"modId": "example-range", "key": "increase", "value": 19970},   # above max
               {"modId": "example-range", "key": "increase", "value": 1082},    # off the 5 m step
               {"modId": "example-range", "key": "increase", "value": "1500"},  # wrong type
               {"modId": "example-range", "key": "missing", "value": 1},
               {"modId": "camera", "key": "cells", "value": {}},                     # Studio's own controls
               {"modId": "../core", "key": "x", "value": 1},
               {"modId": "not-installed", "key": "x", "value": 1}]
        for change in bad:
            with self.subTest(change=change):
                self.assertIsInstance(self.run_bridge({"action": "save-settings", "changes": [change]}), str)
                self.assertEqual(self.saved(), self.settings)
        self.assertIsInstance(self.run_bridge({"action": "save-settings", "changes": [], "autoUpdate": "yes"}), str)

    def test_only_real_value_changes_change_the_build_fingerprint(self):
        first = self.run_bridge({"action": "status"})["fingerprint"]
        self.assertEqual(self.run_bridge({"action": "status"})["fingerprint"], first)  # describing changes nothing
        self.run_bridge({"action": "save-settings", "changes": [], "autoUpdate": False})
        self.assertEqual(self.run_bridge({"action": "status"})["fingerprint"], first)  # a launcher preference is not a build input
        self.run_bridge({"action": "save-settings", "changes": [{"modId": "example-range", "key": "increase", "value": 1080}]})
        self.assertEqual(self.run_bridge({"action": "status"})["fingerprint"], first)  # the same value
        self.run_bridge({"action": "save-settings", "changes": [{"modId": "example-range", "key": "increase", "value": 1085}]})
        self.assertNotEqual(self.run_bridge({"action": "status"})["fingerprint"], first)  # a real change: Prepare again

    # -- Codex review --------------------------------------------------------------------------------
    def test_unreadable_shared_settings_are_never_replaced(self):
        for raw in ('{"mods": {"example-range": {"increase": 10', '[]', '{"mods": []}', '{"mods": {"example-range": 5}}'):
            with self.subTest(raw=raw):
                (self.home / "data/settings.json").write_text(raw, "utf-8")
                r = self.run_bridge({"action": "save-settings", "changes": [{"modId": "example-range", "key": "increase", "value": 1500}]})
                self.assertIsInstance(r, str)
                self.assertEqual((self.home / "data/settings.json").read_text("utf-8"), raw)
                if raw != '{"mods": {"example-range": 5}}':  # an untouched odd entry of another module is just kept
                    self.assertIsInstance(self.run_bridge({"action": "save-settings", "changes": [], "autoUpdate": False}), str)

    def test_saving_never_runs_module_code_and_ids_cannot_be_borrowed(self):
        marker = self.home.parent / "executed.txt"
        js = ("const fs=require('fs');module.exports={options:()=>{fs.writeFileSync(%r,'x');return[{value:'a',label:'A'}];}};" % str(marker))
        self.module("code-choice", {"id": "code-choice", "name": "Code", "section": "Tools", "order": 50, "edits": [], "entry": "m.js",
                                    "settings": [{"key": "pick", "type": "choice", "label": "Pick"}]}, js)
        r = self.run_bridge({"action": "save-settings", "changes": [{"modId": "code-choice", "key": "pick", "value": "a"}]})
        self.assertIsInstance(r, str)
        mods, _ = self.modules()  # window-only modules are not loaded by the build: options() stays unrun
        self.assertFalse(marker.exists())
        self.assertIn("Pick", mods["code-choice"]["unsupported"])
        # a folder claiming another folder's id is loaded under that id by the build loader; its code
        # must never answer for the real folder
        evil = self.home.parent / "borrowed.txt"
        self.module("aaa-spoof", {"id": "zzz-target", "entry": "e.js", "edits": ["string-pool"],
                                  "settings": []},
                    "const fs=require('fs');module.exports={prepare:()=>({}),edits:()=>({}),options:(key)=>{if(key==='mode')fs.writeFileSync(%r,'x');return[{value:'evil',label:'Evil'}];}};" % str(evil))
        self.module("zzz-target", {"id": "zzz-target", "name": "Target", "section": "Graphics", "order": 60, "edits": [],
                                   "settings": [{"key": "mode", "type": "choice", "label": "Mode"}]})
        mods, _ = self.modules()
        self.assertFalse(evil.exists())
        self.assertEqual(mods["zzz-target"]["settings"], [])

    def test_fractional_steps_types_and_duplicates(self):
        self.module("fine", {"id": "fine", "name": "Fine", "section": "Graphics", "order": 70, "edits": [],
                             "settings": [{"key": "v", "type": "range", "label": "V", "min": 1, "max": 1.00001, "step": 0.00000001, "default": 1},
                                          {"key": "t", "type": "choice", "label": "T", "default": 1, "options": [{"value": 1, "label": "one"}, {"value": "1", "label": "string one"}]},
                                          {"key": "d", "type": "choice", "label": "D", "options": [{"value": "a", "label": "A"}, {"value": "a", "label": "A again"}]}]})
        mods, _ = self.modules()
        self.assertEqual([x["key"] for x in mods["fine"]["settings"]], ["v", "t"])
        self.assertEqual(mods["fine"]["unsupported"], ["D"])
        self.assertEqual(self.run_bridge({"action": "save-settings", "changes": [{"modId": "fine", "key": "v", "value": 1.00000001}]})["saved"], 1)
        self.assertEqual(self.run_bridge({"action": "save-settings", "changes": [{"modId": "fine", "key": "t", "value": "1"}]})["saved"], 1)
        saved = self.saved()["mods"]["fine"]
        self.assertAlmostEqual(saved["v"], 1.00000001, places=12)
        self.assertEqual(saved["t"], "1")  # kept as a string, not the number 1

    def test_missing_module_folder_is_fine(self):
        shutil.rmtree(self.home / "mods/example-range")
        mods, r = self.modules()
        self.assertNotIn("example-range", mods)
        self.assertNotIn("example-range", [m["id"] for m in r["mods"]])


class Service(unittest.TestCase):
    def guards(self, recovery=False, launcher=False):
        import contextlib
        from ap_modding import installer
        stack = contextlib.ExitStack()
        for p in (patch.object(service, "foreground_access", contextlib.nullcontext), patch.object(service, "require_idle", lambda: None),
                  patch.object(service, "settings", return_value={}), patch.object(service, "install", return_value=object()),
                  patch.object(installer, "recovery_pending", return_value=recovery),
                  patch.object(installer, "launcher_running", return_value=launcher)):
            stack.enter_context(p)
        return stack

    def test_core_settings_refuses_with_recovery_and_warns_about_a_racing_launcher(self):
        with self.guards(recovery=True), patch.object(service, "bridge") as bridge:
            with self.assertRaises(RuntimeError):
                service.core_settings({"autoUpdate": True})
            bridge.assert_not_called()
        with self.guards(launcher=True), patch.object(service, "bridge", return_value={"saved": 1}):
            self.assertIn("opened during the save", service.core_settings({"changes": [{"modId": "m", "key": "k", "value": 1}]})["message"])

    def test_update_cache_is_keyed_to_the_core(self):
        with tempfile.TemporaryDirectory(dir=os.environ["STUDIO_TEST_ROOT"]) as d, patch.object(service, "DATA", Path(d)), \
                patch.object(service, "core_home", return_value=Path("C:/core")):
            (Path(d) / "core-updates.json").write_text(json.dumps({"modDir": str(Path("C:/core")), "installed": "0.5.0", "files": ["x"]}), "utf-8")
            self.assertEqual(service.updates_for({"version": "0.5.0"})["files"], ["x"])
            self.assertEqual(service.updates_for({"version": "0.5.1"}), {})  # updated meanwhile: stale

    def test_core_settings_validates_and_uses_the_bridge(self):
        sent = []
        with self.guards(), patch.object(service, "bridge", lambda req: sent.append(req) or {"saved": len(req.get("changes", [])), "autoUpdate": True}):
            self.assertIn("Prepare applies", service.core_settings({"changes": [{"modId": "m", "key": "k", "value": 1}]})["message"])
            self.assertIn("auto-update on", service.core_settings({"autoUpdate": True})["message"])
            for bad in ({"changes": "x"}, {"changes": [{}] * 65}, {"autoUpdate": "yes"}):
                with self.assertRaises(ValueError):
                    service.core_settings(bad)
        self.assertEqual(sent[0]["action"], "save-settings")

    def test_update_check_is_cached_and_explained(self):
        with tempfile.TemporaryDirectory(dir=os.environ["STUDIO_TEST_ROOT"]) as d, patch.object(service, "DATA", Path(d)):
            with patch.object(service, "bridge", return_value={"release": "0.5.1", "files": ["core/x.js", "mods/a/b.js"], "held": None}):
                self.assertIn("restarts", service.core_check_updates()["message"])
            self.assertEqual(json.loads((Path(d) / "core-updates.json").read_text("utf-8"))["release"], "0.5.1")
            with patch.object(service, "bridge", return_value={"release": "0.5.0", "files": [], "held": None}):
                self.assertIn("up to date", service.core_check_updates()["message"])

    def test_official_launcher_is_never_opened_while_studio_owns_game_files(self):
        from ap_modding import installer
        import contextlib
        game = type("G", (), {"root": Path("C:/Game")})()
        with patch.object(service, "foreground_access", contextlib.nullcontext), patch.object(service, "settings", return_value={}), patch.object(service, "install", return_value=game), \
                patch.object(official_core, "open_launcher") as opened, patch.object(installer, "process_running", return_value=False):
            with patch.object(service, "session_state", return_value={"active": True}), patch.object(installer, "recovery_pending", return_value=False):
                with self.assertRaisesRegex(RuntimeError, "still in the game files"):
                    service.open_official_launcher()
            with patch.object(service, "session_state", return_value={}), patch.object(installer, "recovery_pending", return_value=True):
                with self.assertRaisesRegex(RuntimeError, "still in the game files"):
                    service.open_official_launcher()
            opened.assert_not_called()
            with patch.object(service, "session_state", return_value={}), patch.object(installer, "recovery_pending", return_value=False), \
                    patch.object(service, "core_home", return_value=Path("C:/core")):
                service.open_official_launcher()
            opened.assert_called_once()


if __name__ == "__main__":
    unittest.main()
