"""Batch D corrections (0.1.0-alpha.2): selection persistence and donor dependencies.

* The switch-reset regression: ``selection-save`` ran from the program folder, where the editor
  modules' relative ``workspace/mods`` does not exist, so every name looked removed and the UI
  switched everything off about a second after each change.
* Donor edits are dependencies of replacements (``donorUse``), separate from direct
  customizations of the donor character; Prepare builds them, Play does not list the donor.

The WPF side (stale refreshes, rapid toggling, master switches, restart) is checked by
``--verify-ui-state`` on the built EXE."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import service  # noqa: E402
import selection_model as model  # noqa: E402

STUDIO = Path(__file__).resolve().parents[1]
CHIYO = "Assets/ResourcesAssets/Character/Part/ast_1_06_cloth_012_lod0.asset"
SHAL90 = "Assets/ResourcesAssets/Character/Part/ast_1_04_cloth_090_lod0.asset"


def swap(name, cid, source, target_skin, target_id=None):
    return {"name": name, "kind": "character-swap" if target_id else "outfit-swap",
            "parts": [f"Assets/ResourcesAssets/Character/Part/ast_1_{source}_lod0.asset"],
            "outfit_swaps": [{"id": cid, "target_id": target_id or cid, "source_skin": source, "target_skin": target_skin,
                              "source_prefab": f"P/{cid}_{source}.prefab", "target_prefab": f"P/{target_skin}.prefab", "name": name.split("_")[0]}]}


# The user's library: Abby 004 -> Chiyo 012, Shalle 018 -> 090, edits of Chiyo 012, Shalle 018 and 090.
LIBRARY = {
    "Abby_as_Minamoto_Chiyo_004_to_012": swap("Abby_as_Minamoto_Chiyo_004_to_012", "107003", "02_cloth_004", "06_cloth_012", "104001"),
    "Shalle_outfit_018_to_090": swap("Shalle_outfit_018_to_090", "109002", "04_cloth_018", "04_cloth_090"),
    "minamoto_chiyo_012": {"name": "minamoto_chiyo_012", "parts": [CHIYO], "edits": [{"part": CHIYO}]},
    "shal_018": {"name": "shal_018", "parts": ["Assets/ResourcesAssets/Character/Part/ast_1_04_cloth_018_lod0.asset"]},
    "shal_090": {"name": "shal_090", "parts": [SHAL90], "edits": [{"part": SHAL90}]},
}
ABBY, SHALLE = "Abby_as_Minamoto_Chiyo_004_to_012", "Shalle_outfit_018_to_090"


def write_library(mods: Path, library=LIBRARY):
    for name, mod in library.items():
        (mods / name).mkdir(parents=True, exist_ok=True)
        (mods / name / "mod.json").write_text(json.dumps(mod), "utf-8")


class SwitchResetRegressionTests(unittest.TestCase):
    """The exact Shalle 018 -> 090 sequence through the real save path (no list_mods mock)."""

    def setUp(self):
        self.work = tempfile.TemporaryDirectory(dir=os.environ.get("LUKGG_TEST_ROOT"))
        root = Path(self.work.name)
        self.data, self.mods, self.program = root / "data", root / "editor/workspace/mods", root / "program"
        for folder in (self.data, self.program):
            folder.mkdir(parents=True)
        write_library(self.mods)
        self.stored = {"gameDir": "C:/game", "asset": [], "assetOff": [], "charactersOff": [], "native": [], "nativeLoader": False,
                       "language": "en", "noFade": True, "closeOnStart": False, "capture": False}
        self.cwd = os.getcwd()
        os.chdir(self.program)  # the UI starts the service in the program folder

    def tearDown(self):
        os.chdir(self.cwd)
        self.work.cleanup()

    def save(self, **choice):
        settings = self.stored
        if (self.data / "settings.json").exists():
            settings = json.loads((self.data / "settings.json").read_text("utf-8"))
        with patch.object(service, "DATA", self.data), patch.object(service, "mods_dir", return_value=self.mods), \
                patch.object(service, "settings", return_value=settings):
            # the UI always sends the whole selection (Studio.Selection())
            full = {"asset": [], "assetOff": [], "charactersOff": [], "donorUse": {}, **choice}
            return service.execute_action("selection-save", {**full, "language": "en", "noFade": True, "closeOnStart": False})

    def test_relative_default_sees_no_library_from_the_program_folder(self):
        from ap_modding import selection
        self.assertEqual(selection.list_mods(), [])  # what 0.1.0-alpha.1 used: the cause of the reset
        self.assertTrue(service.mods_dir().is_absolute())
        self.assertEqual(service.mods_dir(), service.EDITOR / "workspace/mods")

    def test_shalle_018_to_090_sequence_keeps_every_switch(self):
        # 1. initial switches  2. replace 018 with 090 (the replacement on, the 018 edit off)
        # 3. switch other configurations on  4. master off/on  5. "restart" (read back)
        steps = [
            {"asset": ["shal_018", "shal_090", "minamoto_chiyo_012", ABBY]},
            {"asset": ["shal_090", "minamoto_chiyo_012", ABBY, SHALLE]},
            {"asset": ["shal_090", ABBY, SHALLE], "donorUse": {ABBY: "edited", SHALLE: "edited"}},
            {"asset": [ABBY], "assetOff": ["shal_090", SHALLE], "charactersOff": ["109002"], "donorUse": {ABBY: "edited", SHALLE: "edited"}},
            {"asset": ["shal_090", ABBY, SHALLE], "donorUse": {ABBY: "edited", SHALLE: "edited"}},
        ]
        for step in steps:
            answer = self.save(**step)
            self.assertEqual(answer["dropped"], [], step)
            self.assertEqual(answer["asset"], sorted(step["asset"]), step)
            self.assertEqual(answer["assetOff"], sorted(step.get("assetOff", [])), step)
        saved = json.loads((self.data / "settings.json").read_text("utf-8"))
        self.assertEqual(saved["asset"], sorted(steps[-1]["asset"]))
        self.assertEqual(saved["donorUse"], {ABBY: "edited", SHALLE: "edited"})
        self.assertEqual(saved["charactersOff"], [])

    def test_really_removed_entries_are_reported_not_silently_dropped(self):
        answer = self.save(asset=["shal_090", "gone"], assetOff=["also_gone"])
        self.assertEqual(answer["dropped"], ["also_gone", "gone"])
        self.assertEqual(answer["asset"], ["shal_090"])

    def test_missing_library_folder_never_empties_the_saved_choices(self):
        (self.data / "settings.json").write_text(json.dumps({**self.stored, "asset": ["shal_090"]}), "utf-8")
        with patch.object(service, "DATA", self.data), patch.object(service, "mods_dir", return_value=self.mods.parent / "missing"), \
                patch.object(service, "settings", return_value={**self.stored, "asset": ["shal_090"]}):
            with self.assertRaisesRegex(RuntimeError, "library folder is missing"):
                service.execute_action("selection-save", {"asset": [], "language": "en", "noFade": True, "closeOnStart": False})
        self.assertEqual(json.loads((self.data / "settings.json").read_text("utf-8"))["asset"], ["shal_090"])

    def test_invalid_donor_choice_is_refused(self):
        with self.assertRaisesRegex(ValueError, "donor appearance"):
            self.save(asset=[ABBY], donorUse={ABBY: "maybe"})

    def test_service_main_resolves_editor_relative_paths(self):
        source = (STUDIO / "app/service.py").read_text("utf-8")
        main = source[source.index("def main():"):]
        self.assertIn("os.chdir(EDITOR)", main.split("value=execute")[0])
        self.assertNotIn("selection.DEFAULT_MODS", source)
        self.assertNotIn("selection.list_mods()", source)


class DonorModelTests(unittest.TestCase):
    def test_donor_only_edit_is_a_dependency_not_a_direct_customization(self):
        value = {"asset": [ABBY], "donorUse": {ABBY: "edited"}}
        self.assertEqual(model.dependencies(LIBRARY, value), {ABBY: "minamoto_chiyo_012"})
        self.assertEqual(model.build_list(LIBRARY, value), [ABBY, "minamoto_chiyo_012"])
        self.assertEqual(model.donor_edits(LIBRARY, value), ["minamoto_chiyo_012"])
        self.assertEqual(model.ambiguous(LIBRARY, value), [])
        self.assertEqual(model.conflicts(LIBRARY, value), [])

    def test_original_donor_look_builds_no_donor_edit(self):
        value = {"asset": [ABBY], "donorUse": {ABBY: "original"}}
        self.assertEqual(model.build_list(LIBRARY, value), [ABBY])

    def test_independent_direct_customization_of_the_donor(self):
        both = {"asset": [ABBY, "minamoto_chiyo_012"], "donorUse": {ABBY: "edited"}}
        self.assertEqual(model.build_list(LIBRARY, both), [ABBY, "minamoto_chiyo_012"])
        self.assertEqual(model.donor_edits(LIBRARY, both), [])  # built as Chiyo's own edit
        self.assertEqual(model.ambiguous(LIBRARY, both), ["minamoto_chiyo_012"])
        direct_only = {"asset": ["minamoto_chiyo_012"], "donorUse": {ABBY: "edited"}}  # Abby's replacement off
        self.assertEqual(model.build_list(LIBRARY, direct_only), ["minamoto_chiyo_012"])

    def test_shared_donor_is_built_once_and_mixed_looks_are_explained(self):
        library = {**LIBRARY, "Abby_as_Minamoto_Chiyo_001_to_012": swap("Abby_as_Minamoto_Chiyo_001_to_012", "107003", "02_cloth_001", "06_cloth_012", "104001")}
        second = "Abby_as_Minamoto_Chiyo_001_to_012"
        value = {"asset": [ABBY, second], "donorUse": {ABBY: "edited", second: "edited"}}
        self.assertEqual(model.build_list(library, value), sorted([ABBY, second, "minamoto_chiyo_012"]))
        mixed = {**value, "donorUse": {ABBY: "edited", second: "original"}}
        problems = model.conflicts(library, mixed)
        self.assertEqual(len(problems), 1)
        self.assertIn("same game files", problems[0])
        with patch.object(service, "library_mods", return_value=library), self.assertRaisesRegex(ValueError, "same game files"):
            service.build_plan(mixed)

    def test_original_look_with_the_donor_edit_switched_on_is_a_conflict(self):
        value = {"asset": [ABBY, "minamoto_chiyo_012"], "donorUse": {ABBY: "original"}}
        self.assertIn("switched on for its own character", model.conflicts(LIBRARY, value)[0])

    def test_master_switch_parks_the_dependency(self):
        value = {"asset": [], "assetOff": [ABBY], "charactersOff": ["107003"], "donorUse": {ABBY: "edited"}}
        self.assertEqual(model.build_list(LIBRARY, value), [])

    def test_legacy_selections_keep_their_meaning(self):
        # Before donorUse, a donor's edit was built exactly when it was switched on; a parked one was
        # not built, so it stays "original" (Codex review: no new edit on the first alpha.2 Prepare).
        on = model.normalize(LIBRARY, {"asset": [ABBY, "minamoto_chiyo_012"], "assetOff": [SHALLE, "shal_090"]})
        self.assertEqual(on["donorUse"], {ABBY: "edited", SHALLE: "original"})
        self.assertEqual(on["asset"], [ABBY, "minamoto_chiyo_012"])  # nothing removed
        off = model.normalize(LIBRARY, {"asset": [ABBY]})
        self.assertEqual(off["donorUse"], {ABBY: "original", SHALLE: "original"})
        kept = model.normalize(LIBRARY, {"asset": [ABBY], "donorUse": {ABBY: "edited", "Removed_swap": "edited"}})
        self.assertEqual(kept["donorUse"][ABBY], "edited")
        self.assertIn("Removed_swap", kept["donorUse"])  # kept, never used

    def test_removing_a_replacement_leaves_the_donor_project(self):
        library = {k: v for k, v in LIBRARY.items() if k != ABBY}
        value = {"asset": [], "donorUse": {ABBY: "edited"}}
        self.assertEqual(model.build_list(library, value), [])
        self.assertIn("minamoto_chiyo_012", library)


class PrepareTests(unittest.TestCase):
    def test_signature_is_unchanged_without_donor_dependencies(self):
        value = {"gameDir": "C:/game", "asset": ["a"], "native": [], "language": "en", "noFade": True, "nativeLoader": False, "capture": False}
        self.assertNotIn("donorEdits", service.signature(value))
        self.assertEqual(service.signature(value, ["minamoto_chiyo_012"])["donorEdits"], ["minamoto_chiyo_012"])

    def test_prepare_builds_the_effective_selection_with_donor_edits(self):
        value = {"gameDir": "C:/game", "asset": [ABBY, SHALLE], "assetOff": [], "charactersOff": [], "native": [],
                 "donorUse": {ABBY: "edited", SHALLE: "edited"}, "language": "en", "noFade": True, "closeOnStart": False,
                 "nativeLoader": False, "capture": False}
        with patch.object(service, "library_mods", return_value=LIBRARY):
            build, donors = service.build_plan(value)
        self.assertEqual(build, sorted([ABBY, SHALLE, "minamoto_chiyo_012", "shal_090"]))
        self.assertEqual(donors, ["minamoto_chiyo_012", "shal_090"])

    def test_a_shared_donor_change_invalidates_every_dependent_build(self):
        from ap_modding import studio_cache
        with tempfile.TemporaryDirectory(dir=os.environ.get("LUKGG_TEST_ROOT")) as work:
            mods = Path(work) / "mods"
            write_library(mods)
            folders = sorted(p for p in mods.iterdir())

            def keys():
                with patch.object(studio_cache.selection, "list_mods", return_value=folders), \
                        patch.object(studio_cache, "validate_mod", return_value=(None, ["mod.json"])), \
                        patch.object(studio_cache, "baseline", return_value={}), \
                        patch.object(studio_cache.selection, "appearance_inputs", return_value={}):
                    out = []
                    for build in ([ABBY, "minamoto_chiyo_012"], [ABBY, SHALLE, "minamoto_chiyo_012", "shal_090"]):
                        desc, _ = studio_cache.description(None, {"mods": build})
                        out.append(json.dumps(desc, sort_keys=True))
                    return out

            before = keys()
            mod = mods / "minamoto_chiyo_012" / "mod.json"
            mod.write_text(json.dumps({**LIBRARY["minamoto_chiyo_012"], "sliders": {"hip": 1.1}}), "utf-8")
            after = keys()
            self.assertTrue(all(a != b for a, b in zip(before, after)))


class CrossCharacterReplaceTests(unittest.TestCase):
    def test_status_puts_compatible_donors_on_the_character_rows(self):
        source = (STUDIO / "app/service.py").read_text("utf-8")
        self.assertIn("for c in characters:c['replacement_targets']=targets.get(c.get('variant'),[])", source)


class EditorCorrectionTests(unittest.TestCase):
    """Overall fullness (one spatial field for every layer) and the restored belly controls."""
    tools = (STUDIO / "editor-overlay/blender/ap_mod_tools.py").read_text("utf-8")

    def functions(self, *names):
        import ast
        import numpy as np
        tree = ast.parse(self.tools)
        space = {"np": np}
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in names:
                exec(compile(ast.Module(body=[node], type_ignores=[]), "ap_mod_tools", "exec"), space)
        return space

    def landmarks(self):
        import numpy as np
        a = lambda *v: np.array(v, dtype=float)
        return {"hips": a(0, 0, 0.95), "lowback": a(0, 0.01, 1.02), "spine": a(0, 0.01, 1.12), "upper_spine": a(0, 0.01, 1.22),
                "neck": a(0, 0, 1.40), "upleg": a(0.09, 0, 0.92), "knee": a(0.10, 0, 0.50), "ankle": a(0.10, 0.02, 0.09),
                "shoulder": a(0.17, 0, 1.36), "elbow": a(0.42, 0, 1.36), "wrist": a(0.66, 0, 1.36), "k": 1.0}

    def test_layers_at_one_spot_move_together_and_keep_their_order(self):
        import numpy as np
        f = self.functions("smoothstep", "fullness_segments", "fullness_displacement")["fullness_displacement"]
        lm = self.landmarks()
        angles = np.linspace(0, 2 * np.pi, 64, endpoint=False)
        ring = lambda r, z: np.stack([r * np.cos(angles), 0.01 + r * np.sin(angles), np.full_like(angles, z)], axis=1)
        skin, cloth = ring(0.120, 1.10), ring(0.124, 1.10)
        rng = np.random.default_rng(3)
        normals = rng.normal(size=skin.shape)  # each layer's own (here: arbitrary) surface direction
        s = {"body_fullness": 1.0}
        d_skin = f(skin, {"part": "ast_1_04_cloth_090_lod0.asset", "nrm": normals}, s, lm)
        d_cloth = f(cloth, {"part": "ast_1_04_cloth_090_lod0.asset", "nrm": -normals}, s, lm)
        self.assertLess(np.abs(d_skin - d_cloth).max(), 0.0005)  # same field, independent of normals
        self.assertAlmostEqual(float(np.linalg.norm(d_skin, axis=1).mean()), 0.010, places=3)
        r = lambda P: np.linalg.norm((P - [0, 0.01, 0])[:, :2], axis=1)
        self.assertTrue((r(cloth + d_cloth) > r(skin + d_skin)).all())  # no crossing
        shrink = f(skin, {"part": "x_cloth_y", "nrm": normals}, {"body_fullness": -1.0}, lm)
        self.assertLess(float(np.abs(shrink + d_skin).max()), 1e-9)  # symmetric

    def test_head_hands_feet_and_non_outfit_parts_stay(self):
        import numpy as np
        f = self.functions("smoothstep", "fullness_segments", "fullness_displacement")["fullness_displacement"]
        lm = self.landmarks()
        points = np.array([[0, 0.05, 1.55], [0.75, 0, 1.36], [0.10, 0.08, 0.03]])  # head, hand, foot
        d = f(points, {"part": "x_cloth_y", "nrm": np.zeros_like(points)}, {"body_fullness": 1.0}, lm)
        self.assertLess(float(np.abs(d).max()), 1e-6)
        hair = f(np.array([[0, 0.12, 1.1]]), {"part": "ast_1_04_hair_001.asset", "nrm": np.zeros((1, 3))}, {"body_fullness": 1.0}, lm)
        self.assertEqual(float(np.abs(hair).max()), 0.0)

    def test_restored_belly_controls(self):
        self.assertIn('"belly": ("Size", 1.0, 0.7, 2.0, "Belly", "Belly roundness")', self.tools)
        self.assertIn('"belly_fold": ("Fat fold"', self.tools)
        self.assertIn("HIDDEN_SLIDERS = shape_engine.RETIRED_KEYS", self.tools)
        editor = (STUDIO / "editor-overlay/blender/ap_editor.py").read_text("utf-8")
        self.assertIn("key not in tools.HIDDEN_SLIDERS", editor)
        self.assertIn("key not in HIDDEN_SLIDERS", self.tools)  # the full panel too
        from ap_modding import shape_engine as se
        self.assertEqual(set(se.RETIRED_KEYS), {"belly_soft", "belly_apron", "belly_crease", "belly_navel", "belly_hipline"})
        self.assertEqual(se.with_restored(()), {"belly"})


class CodexReviewCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory(dir=os.environ.get("LUKGG_TEST_ROOT"))
        self.root = Path(self.work.name)

    def tearDown(self):
        self.work.cleanup()

    def test_stale_save_follows_migration_and_replacement_remaps(self):
        data = self.root / "data"
        (data / "removed/r1").mkdir(parents=True)
        (data / "edit-migration.json").write_text(json.dumps({"remap": {"shal_090_2": "shal_090"}}), "utf-8")
        (data / "removed/r1/record.json").write_text(json.dumps({"state": "done", "name": "Old_swap", "replacement": ABBY}), "utf-8")
        with patch.object(service, "DATA", data):
            value = {"asset": ["shal_090_2", "Old_swap"], "assetOff": [], "donorUse": {"Old_swap": "edited"}}
            used = service.apply_remaps(value, set(LIBRARY))
        self.assertEqual(value["asset"], sorted([ABBY, "shal_090"]))
        self.assertEqual(value["donorUse"], {ABBY: "edited"})
        self.assertEqual(used, {"shal_090_2": "shal_090", "Old_swap": ABBY})

    def test_remaps_never_touch_existing_names_and_stop_on_cycles(self):
        data = self.root / "data"
        data.mkdir()
        (data / "edit-migration.json").write_text(json.dumps({"remap": {"a": "b", "b": "a", "shal_090": "x"}}), "utf-8")
        with patch.object(service, "DATA", data):
            self.assertEqual(service.name_remaps({"shal_090"}), {})

    def test_removing_an_edit_with_a_project_through_a_junction(self):
        import subprocess
        import library_items
        real = self.root / "real-workspace"
        (real / "mods/shal_090").mkdir(parents=True)
        (real / "mods/shal_090/mod.json").write_text(json.dumps(LIBRARY["shal_090"]), "utf-8")
        (real / "edits").mkdir()
        (real / "edits/shal_090.blend").write_bytes(b"project")
        editor = self.root / "EditorVersions/rc17"
        editor.mkdir(parents=True)
        subprocess.run(["cmd", "/c", "mklink", "/J", str(editor / "workspace"), str(real)], check=True, capture_output=True)
        (self.root / "data").mkdir()
        (self.root / "data/settings.json").write_text(json.dumps({"asset": ["shal_090"], "assetOff": []}), "utf-8")
        library_items.Library(self.root, editor).remove("asset", "shal_090")
        self.assertFalse((real / "edits/shal_090.blend").exists())
        record = next((self.root / "data/removed").glob("*/record.json"))
        self.assertEqual(json.loads(record.read_text("utf-8"))["projects"], ["shal_090.blend"])

    def test_prepare_plans_again_under_the_lock_and_status_sends_swap_owners(self):
        source = (STUDIO / "app/service.py").read_text("utf-8")
        prepare = source[source.index("def prepare(request):"):source.index("def verify_prepared")]
        lock = prepare.index("with library_change(),BuildMonitor()")
        self.assertLess(lock, prepare.index("locked_build,locked_donors=build_plan(value)"))
        self.assertIn('"owner":str(swap.get("id","")) if kind=="outfit" else ""', source)
        self.assertIn("uses[result['name']]=look", source)


if __name__ == "__main__":
    unittest.main()
