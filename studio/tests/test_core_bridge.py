"""core-bridge.js against stub LUK.GG cores: current, legacy and mixed camera-mod layouts.

The stub core keeps the real core's contracts that matter here: fingerprintOf hashes the same
fields, isCurrent compares a saved build state, build writes that state (or fails), and
settings are read from and saved to data/settings.json. No game files are touched.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

BRIDGE = Path(__file__).resolve().parents[1] / "app/core-bridge.js"
NODE = os.environ.get("LUKGG_NODE") or shutil.which("node")

STUB_FOLDER = r"""'use strict';
const fs = require('fs');
const path = require('path');
const readJson = (f, d) => { try { return JSON.parse(fs.readFileSync(f, 'utf8')); } catch { return d; } };
const file = (h) => path.join(h, 'data', 'settings.json');
module.exports = { readJson, dataDir: (h) => path.join(h, 'data'),
  loadSettings: (h) => ({ mods: {}, ...readJson(file(h), {}) }),
  saveSettings: (h, s) => { fs.mkdirSync(path.dirname(file(h)), { recursive: true }); fs.writeFileSync(file(h), JSON.stringify(s)); } };
"""
STUB_BUILDER = r"""'use strict';
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const stateFile = (d) => path.join(d, 'state.json');
const loadState = (d) => { try { return JSON.parse(fs.readFileSync(stateFile(d), 'utf8')); } catch { return { files: {} }; } };
function fingerprintOf(coreVersion, mods) {
  const parts = mods.map((m) => ({ id: m.id, version: m.version, settings: m.settings, inputs: m.fingerprint || null }));
  return crypto.createHash('sha256').update(JSON.stringify({ coreVersion, mods: parts })).digest('hex');
}
const isCurrent = ({ gameDir, dataDir, fingerprint }) => {
  const s = loadState(dataDir); return !!fingerprint && s.fingerprint === fingerprint && s.gameDir === gameDir; };
async function build({ gameDir, dataDir, fingerprint, mods }) {
  const home = path.dirname(dataDir);
  fs.appendFileSync(path.join(home, 'builds.log'), mods.map((m) => m.id + '=' + JSON.stringify(m.settings)).join(' ') + '\n');
  if (fs.existsSync(path.join(home, 'fail-build'))) throw new Error('stub build failed');
  fs.mkdirSync(dataDir, { recursive: true });
  fs.writeFileSync(stateFile(dataDir), JSON.stringify({ fingerprint, gameDir, files: {} }));
}
module.exports = { fingerprintOf, isCurrent, build, loadState };
"""
STUB_FINDER = "'use strict';\nmodule.exports = { findGameDir: () => 'D:\\\\YostarGames\\\\AZUPRO_JP' };\n"
GOOD_MOD = "'use strict';\nmodule.exports = { prepare: ({ settings }) => ({ fingerprint: settings.enabled ? 'on' : null }), edits: () => ({}) };\n"
CAMERA = [{"key": "enabled", "type": "toggle", "default": False}]
LANGUAGE = [{"key": "language", "type": "choice", "default": "ja"}]


def make_core(home, mods, saved=None, finder=True):
    for part in ("core/system", "core/game-files", "mods"):
        (home / part).mkdir(parents=True, exist_ok=True)
    (home / "core/config.json").write_text('{"version":"0.3.0"}', "utf-8")
    (home / "core/system/mod-folder.js").write_text(STUB_FOLDER, "utf-8")
    (home / "core/game-files/build-game-files.js").write_text(STUB_BUILDER, "utf-8")
    if finder:
        (home / "core/system/find-launcher-and-game.js").write_text(STUB_FINDER, "utf-8")
    for mod_id, spec in mods.items():
        folder = home / "mods" / mod_id
        folder.mkdir()
        if spec == "corrupt":
            (folder / "mod.json").write_text("{ not json", "utf-8")
            continue
        code, settings = spec
        meta = {"id": mod_id, "version": "0.1.0", "entry": "mod.js", "settings": settings}
        (folder / "mod.json").write_text(json.dumps(meta), "utf-8")
        (folder / "mod.js").write_text(code, "utf-8")
    if saved is not None:
        (home / "data").mkdir()
        (home / "data/settings.json").write_text(json.dumps(saved), "utf-8")


@unittest.skipUnless(NODE, "Node.js is required for the core bridge test")
class CoreBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("LUKGG_TEST_ROOT"))
        self.home = Path(self.tmp.name) / "home"

    def tearDown(self):
        self.tmp.cleanup()

    def core(self, mods, saved=None, finder=True):
        make_core(self.home, mods, saved, finder)

    def run_bridge(self, action="status", camera=None, language="en", game="C:\\game", check=True):
        request = {"action": action, "modDir": str(self.home), "checkCurrent": check}
        if game:
            request["gameDir"] = game
        if camera is not None:
            request["settings"] = {"mods": {"localization": {"language": language}, "no-fade": {"enabled": camera}}}
        path = Path(self.tmp.name) / "request.json"
        path.write_text(json.dumps(request), "utf-8")
        out = subprocess.run([NODE, str(BRIDGE), str(path)], capture_output=True, text=True, encoding="utf-8").stdout
        lines = [l for l in out.splitlines() if l.startswith(("RESULT ", "FAIL "))]
        self.assertTrue(lines, out)
        return (json.loads(lines[-1][7:]) if lines[-1].startswith("RESULT ") else lines[-1][5:]), out

    def ok(self, *args, **kw):
        result, out = self.run_bridge(*args, **kw)
        self.assertIsInstance(result, dict, result)
        return result, out

    def fails(self, *args, **kw):
        result, _ = self.run_bridge(*args, **kw)
        self.assertIsInstance(result, str, result)
        return result

    def mods_of(self, result):
        return {m["id"]: m["settings"] for m in result["mods"]}

    def saved(self):
        file = self.home / "data/settings.json"
        return json.loads(file.read_text("utf-8")) if file.exists() else None

    def builds(self):
        file = self.home / "builds.log"
        return file.read_text("utf-8").splitlines() if file.exists() else []

    # ------------------------------------------------------------ layouts

    def test_current_module_only(self):
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA)})
        result, _ = self.ok(camera=True)
        self.assertEqual(self.mods_of(result), {"camera-fade": {"enabled": True}, "localization": {"language": "en"}})
        self.assertEqual(result["camera"], {"id": "camera-fade", "enabled": True, "legacyIgnored": False})

    def test_legacy_module_only(self):
        # Also what a current core looks like if its camera-fade folder was removed: the folders
        # cannot tell these apart, so the legacy choice is always reported, never silent.
        self.core({"localization": (GOOD_MOD, LANGUAGE), "no-fade": (GOOD_MOD, CAMERA)})
        result, out = self.ok(camera=True)
        self.assertEqual(self.mods_of(result), {"localization": {"language": "en"}, "no-fade": {"enabled": True}})
        self.assertEqual(result["camera"], {"id": "no-fade", "enabled": True, "legacyIgnored": False})
        self.assertIn("Using the legacy no-fade camera module", out)

    def test_current_core_does_not_report_legacy(self):
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA), "no-fade": (GOOD_MOD, CAMERA)})
        _, out = self.ok(camera=True)
        self.assertNotIn("Using the legacy", out)

    def test_stale_enabled_legacy_is_reported_and_saved_off(self):
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA), "no-fade": (GOOD_MOD, CAMERA)},
                  saved={"mods": {"no-fade": {"enabled": True}}})
        _, out = self.ok("apply", camera=False)
        self.assertIn("enable the stale no-fade", out)
        self.assertEqual(self.saved()["mods"]["no-fade"], {"enabled": False})

    def test_meta_id_alias_is_used_like_the_launcher(self):
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA)})
        folder = self.home / "mods/extra-folder"
        folder.mkdir()
        (folder / "mod.json").write_text(json.dumps({"id": "alias", "entry": "mod.js", "settings": []}), "utf-8")
        (folder / "mod.js").write_text(GOOD_MOD, "utf-8")
        result, _ = self.ok(camera=False)
        self.assertIn("alias", self.mods_of(result))
        self.assertNotIn("extra-folder", self.mods_of(result))

    def test_both_modules_use_current_and_keep_stale_legacy_off(self):
        # The live 0.3.0 install: camera-fade plus a leftover no-fade saved as enabled.
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA), "no-fade": (GOOD_MOD, CAMERA)},
                  saved={"mods": {"no-fade": {"enabled": True}}})
        result, _ = self.ok(camera=True)
        self.assertEqual(self.mods_of(result)["camera-fade"], {"enabled": True})
        self.assertEqual(self.mods_of(result)["no-fade"], {"enabled": False})
        self.assertTrue(result["camera"]["legacyIgnored"])

    def test_status_without_selection_does_not_read_stale_legacy_setting(self):
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA), "no-fade": (GOOD_MOD, CAMERA)},
                  saved={"mods": {"no-fade": {"enabled": True}}})
        result, _ = self.ok()
        self.assertEqual(result["camera"], {"id": "camera-fade", "enabled": False, "legacyIgnored": True})

    def test_mod_list_matches_launcher_order(self):
        # The launcher loads every mods/<id> sorted by folder name; matching it keeps one fingerprint.
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA), "no-fade": (GOOD_MOD, CAMERA),
                   "zz-extra": (GOOD_MOD, [])})
        result, _ = self.ok(camera=False)
        self.assertEqual([m["id"] for m in result["mods"]], ["camera-fade", "localization", "no-fade", "zz-extra"])

    # ------------------------------------------------------------ missing / incompatible

    def test_missing_modules_fail(self):
        self.core({"localization": (GOOD_MOD, LANGUAGE)})
        self.assertIn("Missing compatible LUK.GG module: camera-fade", self.fails(camera=True))
        shutil.rmtree(self.home)
        self.core({"camera-fade": (GOOD_MOD, CAMERA)})
        self.assertIn("Missing compatible LUK.GG module: localization", self.fails(camera=True))

    def test_broken_current_module_never_falls_back_to_legacy(self):
        no_edits = "module.exports = { prepare: () => ({}) };\n"
        for broken in ("corrupt", ("throw new Error('bad');\n", CAMERA), ("module.exports = {};\n", CAMERA), (no_edits, CAMERA)):
            with self.subTest(broken=str(broken)[:20]):
                if self.home.exists():
                    shutil.rmtree(self.home)
                self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": broken, "no-fade": (GOOD_MOD, CAMERA)})
                self.assertIn("camera-fade is not compatible", self.fails(camera=True))
                self.assertEqual(self.builds(), [])

    def test_broken_optional_module_is_skipped_like_the_launcher(self):
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA),
                   "other": ("throw new Error('bad');\n", []), "unreadable": "corrupt"})
        result, out = self.ok(camera=False)
        self.assertNotIn("other", self.mods_of(result))
        self.assertIn("Skipped the mod other", out)
        self.assertIn("Skipped the mod unreadable: its mod.json could not be read", out)

    def test_throwing_options_does_not_fail_status(self):
        options = "'use strict';\nmodule.exports = { prepare: () => ({}), edits: () => ({}), options: () => { throw new Error('no list'); } };\n"
        self.core({"localization": (options, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA)})
        result, out = self.ok(camera=False)
        self.assertEqual([m["options"] for m in result["mods"] if m["id"] == "localization"], [[]])
        self.assertIn("localization.options failed", out)

    def test_failing_prepare_stops_status_and_apply_like_the_launcher(self):
        failing = "'use strict';\nmodule.exports = { prepare: async () => { throw new Error('download failed'); } };\n"
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA), "other": (failing, [])})
        self.assertIn("other could not prepare its settings: download failed", self.fails(camera=False))
        self.assertIn("could not prepare", self.fails("apply", camera=False))
        self.assertEqual(self.builds(), [])
        self.assertIsNone(self.saved())

    # ------------------------------------------------------------ status / apply

    def test_status_and_apply_agree(self):
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA), "no-fade": (GOOD_MOD, CAMERA)})
        before, _ = self.ok("status", camera=True)
        self.assertFalse(before["current"])
        applied, _ = self.ok("apply", camera=True)
        self.assertEqual(applied["fingerprint"], before["fingerprint"])
        self.assertTrue(applied["current"])
        after, _ = self.ok("status", camera=True)
        self.assertTrue(after["current"])
        self.assertEqual(after["fingerprint"], before["fingerprint"])
        self.assertEqual(len(self.builds()), 1)
        again, out = self.ok("apply", camera=True)
        self.assertEqual(len(self.builds()), 1, "an applied selection must not rebuild")
        self.assertIn("already applied", out)
        saved = self.saved()
        self.assertEqual(saved["mods"]["camera-fade"], {"enabled": True})
        self.assertNotIn("no-fade", saved["mods"], "a stale mod that was already off is left alone")
        self.assertEqual(saved["gameDir"], "C:\\game")
        # What the launcher sees: persisted settings only, no Studio selection resent.
        persisted, _ = self.ok("status", game=None)
        self.assertEqual(persisted["fingerprint"], before["fingerprint"])
        self.assertTrue(persisted["current"])

    def test_apply_leaves_unrelated_launcher_settings_alone(self):
        extra = [{"key": "level", "type": "choice", "default": "low"}]
        previous = {"mods": {"zz-extra": {"custom": 1}}, "autoUpdate": False, "gameDir": "C:\\game"}
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA), "zz-extra": (GOOD_MOD, extra)},
                  saved=previous)
        self.ok("apply", camera=True)
        saved = self.saved()
        self.assertEqual(saved["mods"]["zz-extra"], {"custom": 1}, "defaults must not be pinned into other mods")
        self.assertFalse(saved["autoUpdate"])
        self.assertEqual(saved["mods"]["localization"], {"language": "en"})

    def test_failed_build_keeps_previous_settings(self):
        previous = {"mods": {"camera-fade": {"enabled": False}}, "gameDir": "C:\\game"}
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA)}, saved=previous)
        (self.home / "fail-build").write_text("", "utf-8")
        self.assertIn("stub build failed", self.fails("apply", camera=True))
        self.assertEqual(self.saved(), previous)
        self.assertFalse((self.home / "data/state.json").exists())

    def test_unsaved_game_dir_uses_core_discovery(self):
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA)})
        result, _ = self.ok(camera=True, game=None)
        self.assertEqual(result["gameDir"], "D:\\YostarGames\\AZUPRO_JP")

    def test_apply_never_writes_to_a_discovered_game_folder(self):
        # Discovery is for first-run status only; apply needs a requested or saved folder.
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA)})
        self.assertIn("game folder was not found", self.fails("apply", camera=True, game=None))
        self.assertEqual(self.builds(), [])

    def test_required_module_alias_and_id_collisions_are_refused(self):
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA)})
        meta = self.home / "mods/localization/mod.json"
        data = json.loads(meta.read_text("utf-8")); data["id"] = "translations"; meta.write_text(json.dumps(data), "utf-8")
        self.assertIn("localization is not compatible: it declares the id translations", self.fails(camera=True))
        data["id"] = "localization"; meta.write_text(json.dumps(data), "utf-8")
        impostor = self.home / "mods/zz-impostor"; impostor.mkdir()
        (impostor / "mod.json").write_text(json.dumps({"id": "camera-fade", "entry": "mod.js", "settings": []}), "utf-8")
        (impostor / "mod.js").write_text(GOOD_MOD, "utf-8")
        result, out = self.ok("apply", camera=True)
        self.assertEqual([m["id"] for m in result["mods"]].count("camera-fade"), 1)
        self.assertIn("Skipped the mod zz-impostor: its id camera-fade is already used", out)
        self.assertEqual(self.saved()["mods"]["camera-fade"], {"enabled": True})

    def test_core_without_the_required_contract_is_reported_as_unsupported(self):
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA)})
        (self.home / "core/game-files/build-game-files.js").write_text("module.exports = { fingerprintOf: () => 'x' };\n", "utf-8")
        message = self.fails(camera=True)
        self.assertIn("Unsupported LUK.GG core layout", message)
        self.assertIn("build-game-files.build", message)

    def test_relative_or_missing_mod_folder_is_rejected(self):
        for mod_dir in ("", "relative/home", None):
            path = Path(self.tmp.name) / "request.json"
            request = {"action": "status", "modDir": mod_dir} if mod_dir is not None else {"action": "status"}
            path.write_text(json.dumps(request), "utf-8")
            out = subprocess.run([NODE, str(BRIDGE), str(path)], capture_output=True, text=True, encoding="utf-8").stdout
            self.assertIn("FAIL The LUK.GG mod folder must be an absolute path", out)

    def test_apply_without_any_game_dir_fails_cleanly(self):
        self.core({"localization": (GOOD_MOD, LANGUAGE), "camera-fade": (GOOD_MOD, CAMERA)}, finder=False)
        self.assertIn("game folder was not found", self.fails("apply", camera=True, game=None))
        self.assertEqual(self.builds(), [])
        self.assertIsNone(self.saved())


MATRIX = [{"key": "cells", "type": "matrix", "simple": [
    {"label": "Disable fading for players, mounts, and NPCs", "brief": "No-fade", "cols": ["noPlayerPitchFade", "noMountFade"]},
    {"label": "Let the camera look straight up", "cols": ["noPitchClamp"]}],
    "rows": [{"value": "world"}, {"value": "photo"}], "cols": [], "default": {}}]


@unittest.skipUnless(NODE, "Node.js is required for the core bridge test")
class Core05CameraTests(unittest.TestCase):
    """Core 0.5: camera-fade became the camera module (a matrix); the launcher skips a retired
    camera-fade beside it and mods that edit no game files (Batch D)."""

    def core05(self, saved=None):
        make_core(self.home, {"localization": (GOOD_MOD, LANGUAGE), "camera": (GOOD_MOD, MATRIX),
                              "camera-fade": (GOOD_MOD, CAMERA), "wiki": (GOOD_MOD, [])}, saved)
        wiki = self.home / "mods/wiki/mod.json"
        wiki.write_text(json.dumps({**json.loads(wiki.read_text("utf-8")), "edits": []}), "utf-8")

    def test_toggle_maps_to_the_no_fade_columns_and_keeps_other_options(self):
        self.core05({"mods": {"camera": {"cells": {"world": {"noPitchClamp": True}}}}})
        result, _ = self.ok(camera=True)
        cells = self.mods_of(result)["camera"]["cells"]
        self.assertEqual(cells["world"], {"noPitchClamp": True, "noPlayerPitchFade": True, "noMountFade": True})
        self.assertEqual(cells["photo"], {"noPlayerPitchFade": True, "noMountFade": True})
        # alpha.4: the enhanced-angles group is reported too (on for one camera row only: off)
        self.assertEqual(result["camera"], {"id": "camera", "enabled": True, "legacyIgnored": False, "angles": False})
        result, _ = self.ok(camera=False)
        self.assertEqual(self.mods_of(result)["camera"]["cells"], {"world": {"noPitchClamp": True}})
        self.assertFalse(result["camera"]["enabled"])

    def test_retired_camera_fade_and_window_only_mods_stay_out_like_the_launcher(self):
        self.core05()
        result, _ = self.ok()
        self.assertEqual(sorted(self.mods_of(result)), ["camera", "localization"])

    def test_a_partial_matrix_is_not_cleared_by_applying_off(self):
        self.core05({"mods": {"camera": {"cells": {"world": {"noPlayerPitchFade": True, "noMountFade": True}}}}})
        result, _ = self.ok(camera=False)
        self.assertEqual(self.mods_of(result)["camera"]["cells"], {"world": {"noPlayerPitchFade": True, "noMountFade": True}})

    def test_partial_no_fade_reads_as_off(self):
        self.core05({"mods": {"camera": {"cells": {"world": {"noPlayerPitchFade": True, "noMountFade": True}}}}})
        result, _ = self.ok()
        self.assertFalse(result["camera"]["enabled"])


# the harness only (not CoreBridgeTests' own tests)
for _name in ("setUp", "tearDown", "run_bridge", "ok", "mods_of", "saved"):
    setattr(Core05CameraTests, _name, getattr(CoreBridgeTests, _name))


if __name__ == "__main__":
    unittest.main()
