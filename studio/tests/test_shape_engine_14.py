"""Studio 1.4 shape engine 3: slider migration, legacy parts, export stability and editor wiring.

The Blender side (geometry, saves, rigs) is validated headlessly by the 1.4 QA harness on
isolated copies; these tests pin the rules it relies on and the merged editor's structure."""
import ast
import os
import sys
import unittest
from pathlib import Path

SOURCE = Path(os.environ["LUKGG_EDITOR_SOURCE"])
sys.path.insert(0, str(SOURCE))
from ap_modding import shape_engine as se  # noqa: E402
from ap_modding import selection  # noqa: E402

TOOLS = SOURCE / "blender" / "ap_mod_tools.py"


def _constants(path=TOOLS, names=("SLIDERS", "LIMITS", "GROUPS", "BUTT_SLIDERS")):
    tree = ast.parse(path.read_text("utf-8"))
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id in names:
            out[node.targets[0].id] = ast.literal_eval(node.value)
    return out


C = _constants()
SLIDERS, LIMITS = C["SLIDERS"], C["LIMITS"]
F32 = lambda x: float(__import__("struct").unpack("f", __import__("struct").pack("f", x))[0])  # noqa: E731


class SliderMigration(unittest.TestCase):
    def test_renamed_keys_become_one_minus_value(self):
        values, notes = se.migrate_sliders({"chest_tight": 0.2, "belly_tight": 1.0}, SLIDERS, LIMITS)
        self.assertAlmostEqual(values["chest_soft"], 0.8)
        self.assertAlmostEqual(values["belly_soft"], 0.0)
        self.assertNotIn("chest_tight", values)
        self.assertEqual(len(notes), 2)

    def test_new_key_wins_over_renamed_and_the_drop_is_reported(self):
        values, notes = se.migrate_sliders({"chest_tight": 0.2, "chest_soft": 0.3}, SLIDERS, LIMITS)
        self.assertEqual(values["chest_soft"], 0.3)
        self.assertTrue(any("chest_tight ignored" in n for n in notes))

    def test_unusable_values_are_reported_not_silently_dropped(self):
        src = {"hips": "wide", "nope": 1.0, "belly": float("nan"), "waist": True}
        values, notes = se.migrate_sliders(src, SLIDERS, LIMITS)
        self.assertEqual(values, {})
        self.assertEqual(len(notes), 4)
        self.assertEqual(src, {"hips": "wide", "nope": 1.0, "belly": src["belly"], "waist": True})  # input kept

    def test_typed_limits_apply_and_report(self):
        values, notes = se.migrate_sliders({"chest_size": 5.0, "belly": 9.0, "butt_size": 0.1}, SLIDERS, LIMITS)
        self.assertEqual(values["chest_size"], 5.0)  # within upstream's typed limit (Larger sizes)
        self.assertEqual(values["belly"], 6.0)
        self.assertEqual(values["butt_size"], 0.5)
        self.assertEqual(len(notes), 2)

    def test_float32_values_at_a_limit_are_not_adjustments(self):
        values, notes = se.migrate_sliders({"butt_projection": F32(0.65), "butt_width": F32(0.65)}, SLIDERS, LIMITS)
        self.assertEqual(notes, [])
        self.assertEqual(values["butt_projection"], 0.65)

    def test_migration_is_idempotent(self):
        once, _ = se.migrate_sliders({"chest_tight": 0.3, "hips": 3.0, "belly": 1.4}, SLIDERS, LIMITS)
        twice, notes = se.migrate_sliders(once, SLIDERS, LIMITS)
        self.assertEqual(once, twice)
        self.assertEqual(notes, [])


class LegacyParts(unittest.TestCase):
    def test_studio_revision2_projects_keep_their_shape_without_recompute(self):
        self.assertEqual(se.legacy_on_open(2, ["chest_size", "hips"]), ({"chest", "belly", "layers"}, False))

    def test_pre_revision2_projects_recompute_as_13_did_with_legacy_shapes(self):
        self.assertEqual(se.legacy_on_open(0, ["chest_size"]), ({"chest", "belly", "layers"}, True))

    def test_upstream_0917_projects_use_the_new_shapes(self):
        # Batch D correction: except the belly, which is Studio's original (restored) shape
        self.assertEqual(se.legacy_on_open(0, ["chest_size", "chest_soft"]), ({"belly"}, True))

    def test_unshaped_scene_has_nothing_to_keep(self):  # a fresh character export
        # nothing to keep: the new shapes, with Studio's original belly (Batch D correction)
        self.assertEqual(se.legacy_on_open(0, [], shaped=False), ({"belly"}, True))
        self.assertEqual(se.legacy_on_open(2, ["hips"], shaped=False), ({"belly"}, False))

    def test_engine3_scene_is_not_migrated_again(self):
        with self.assertRaises(ValueError):
            se.legacy_on_open(3, [])

    def test_only_the_moved_part_upgrades_and_takes_the_layering_with_it(self):
        parts = {"chest": ("chest_size", "chest_soft"), "belly": ("belly", "belly_apron")}
        everything = {"chest", "belly", "layers"}
        self.assertEqual(se.legacy_after_change(everything, ["arm_thickness"], parts), everything)
        self.assertEqual(se.legacy_after_change(everything, ["chest_soft"], parts), {"belly"})
        # Batch D correction: a belly control keeps the restored belly, and switches a 0.9.17 belly to it
        self.assertEqual(se.legacy_after_change({"belly"}, ["belly"], parts), {"belly"})
        self.assertEqual(se.legacy_after_change(set(), ["belly_apron"], parts), {"belly"})
        self.assertEqual(se.legacy_after_change(set(), ["chest_soft", "hips"], parts), set())  # others leave it

    def test_stored_text_round_trips_and_ignores_damage(self):
        self.assertIsNone(se.parse_legacy(None))
        self.assertEqual(se.parse_legacy(""), set())
        self.assertEqual(se.parse_legacy(se.format_legacy({"belly", "chest", "layers"})), {"chest", "belly", "layers"})
        self.assertEqual(se.parse_legacy("chest,bogus,layers"), {"chest"})  # layers needs both

    def test_preset_engine(self):
        self.assertEqual(se.preset_legacy({"shape_engine": 3, "legacy": ["belly"]}), {"belly"})
        self.assertEqual(se.preset_legacy({"sliders": {"chest_size": 1.3}}), {"chest", "belly", "layers"})
        # Batch D correction: a preset's belly values always apply to the restored belly
        self.assertEqual(se.preset_legacy({"sliders": {"chest_size": 1.3, "belly_apron": 0.5}}), {"belly"})
        self.assertEqual(se.preset_legacy({"shape_engine": 3, "legacy": []}), {"belly"})


class ExportStability(unittest.TestCase):
    def test_engine3_defaults_are_not_exported_even_as_float32(self):
        values = {k: F32(spec[1]) for k, spec in SLIDERS.items()}
        exported = se.export_sliders(values, SLIDERS)
        self.assertFalse(set(exported) & set(se.ENGINE3_KEYS))
        # Batch D's neck and fullness controls follow the same rule (not exported at default)
        self.assertEqual(set(exported), set(SLIDERS) - set(se.ENGINE3_KEYS) - set(se.LATER_KEYS))

    def test_changed_engine3_values_are_exported(self):
        values = {k: spec[1] for k, spec in SLIDERS.items()}
        values["chest_spread"] = 0.4
        self.assertEqual(se.export_sliders(values, SLIDERS)["chest_spread"], 0.4)

    def test_shape_engine_is_not_a_builder_input(self):
        code = SOURCE / "ap_modding"
        self.assertNotIn("shape_engine", selection.builder_modules(code))


class MergedEditor(unittest.TestCase):
    def test_slider_table(self):
        self.assertTrue(all(len(spec) == 6 for spec in SLIDERS.values()))
        groups = set(C["GROUPS"])
        self.assertEqual({spec[4] for spec in SLIDERS.values()} - groups, set())
        for key in se.ENGINE3_KEYS:
            self.assertIn(key, SLIDERS)
        for old, new in se.RENAMED.items():
            self.assertIn(new, SLIDERS)
            self.assertNotIn(old, SLIDERS)
        for key, (lo, hi) in LIMITS.items():
            self.assertLessEqual(lo, SLIDERS[key][2])
            self.assertGreaterEqual(hi, SLIDERS[key][3])
        self.assertIn("butt_upper", C["BUTT_SLIDERS"])

    def test_upstream_controls_and_studio_controls_are_both_present(self):
        for key in ("chest_soft", "chest_round", "chest_fullness", "chest_spread", "belly_apron", "belly_crease",
                    "belly_navel", "belly_hipline", "butt_upper", "ribcage_width", "thigh_outer_fullness",
                    "arm_thickness", "butt_projection", "skirt_length"):
            self.assertIn(key, SLIDERS)
        self.assertEqual(SLIDERS["chest_size"][3], 2.2)   # Larger sizes goes beyond
        self.assertEqual(SLIDERS["butt_size"][3], 2.0)    # Studio's butt keeps its range
        self.assertEqual(SLIDERS["belly"][3], 2.0)        # Batch D correction: Studio's original belly range
        self.assertEqual(LIMITS["belly"], (0.5, 6.0))     # typed/saved larger values still load

    def test_neutral_defaults_of_new_controls_match_upstream(self):
        self.assertEqual({k: SLIDERS[k][1] for k in ("chest_soft", "belly_soft", "belly_apron", "belly_crease")},
                         {"chest_soft": 0.5, "belly_soft": 0.4, "belly_apron": 0.3, "belly_crease": 0.5})

    def test_editor_open_never_recomputes_a_revision2_edit_with_new_shapes(self):
        editor = (SOURCE / "blender" / "ap_editor.py").read_text("utf-8")
        self.assertIn("if tools.migrate_engine(scene):", editor)
        self.assertNotIn('!= tools.SHAPE_ENGINE_REVISION:\n        # Rebuild', editor.replace("\r\n", "\n"))
        tools = TOOLS.read_text("utf-8")
        self.assertIn("legacy_parts(scene)  # an older scene is migrated", tools)
        self.assertIn('context.scene["ap_shape_engine_revision"] = SHAPE_ENGINE_REVISION', tools)

    def test_revision2_helpers_are_the_13_code(self):
        """grow_mound_r2/grow_belly_r2/keep_midline_r2 are upstream 0.9.16's functions (Studio 1.3)."""
        tree = ast.parse(TOOLS.read_text("utf-8"))
        names = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
        self.assertLessEqual({"grow_mound_r2", "grow_belly_r2", "keep_midline_r2", "legacy_parts", "migrate_engine",
                              "chest_shared", "soft_tissue", "expanded_butt"}, names)

    def test_torso_morphs_keep_the_revision2_midline(self):
        torso = (SOURCE / "blender" / "ap_shal_torso.py").read_text("utf-8")
        self.assertIn("TOOLS.keep_midline_r2(P, delta)", torso)
        self.assertNotIn("TOOLS.keep_midline(P", torso)

    def test_cleavage_never_moves_hair_or_head_meshes(self):
        """Upstream's _cleavage pulled long hair lying over the chest (16 mm on Abby 001)."""
        tree = ast.parse(TOOLS.read_text("utf-8"))
        cleavage = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_cleavage")
        self.assertIn("if '_cloth_' not in data['part']:", ast.unparse(cleavage))

    def test_validators_register_the_addon_module(self):
        for name in ("validate_character.py", "apply_preset.py", "prepare_character.py"):
            self.assertIn("sys.modules[spec.name] = mod", (SOURCE / "blender" / name).read_text("utf-8"), name)

    def test_body_reset_keeps_clothes_and_offers_per_slider_reset(self):
        tools = TOOLS.read_text("utf-8")
        self.assertIn('if spec[4] != "Clothes"})', tools)
        self.assertIn('bl_idname = "ap.reset_slider"', tools)
        self.assertIn('bl_idname = "ap.shape_engine_upgrade"', tools)
        editor = (SOURCE / "blender" / "ap_editor.py").read_text("utf-8")
        self.assertIn('text="Reset body shape"', editor)

    def test_bust_jiggle_zone_and_physics_part(self):
        tools = TOOLS.read_text("utf-8")
        self.assertIn('"bust": ("Bust", ("L", "R"), "Spine1")', tools)
        self.assertIn('PHYSICS_PARTS = ("chest", "bust", "butt", "belly", "thighs")', tools)


class ReviewCorrections(unittest.TestCase):
    """Codex review of 1.4 RC1 (one correction pass)."""

    def setUp(self):
        self.tools = TOOLS.read_text("utf-8")

    def _function(self, name):
        tree = ast.parse(self.tools)
        return ast.unparse(next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name))

    def test_damaged_preset_engine_record_is_refused_before_any_change(self):
        with self.assertRaises(ValueError):
            se.preset_legacy({"shape_engine": 3, "legacy": None})
        with self.assertRaises(ValueError):
            se.preset_legacy({"shape_engine": 3, "legacy": [1]})
        apply = self._function("apply_preset_data")
        self.assertLess(apply.index("preset_legacy(data)"), apply.index("set_proportion_values"))

    def test_kept_parts_bypass_the_engine3_passes(self):
        recompute = self._function("recompute")
        self.assertIn("displacement(P, data, s, frames, legacy, split=True, regions=True)", recompute)
        # Batch D: Studio's region sliders stay out of the soft-tissue passes (added back, smoothed)
        self.assertIn("smooth_field(region - butt, data)", recompute)
        self.assertLess(recompute.index("soft_tissue("), recompute.index("d = Q - P + butt + kept"))
        self.assertIn("keep_midline_r2(P, d) if legacy else keep_midline(P, d, squeeze=False)", recompute)

    def test_revision_stamp_is_2_while_every_part_is_kept(self):
        self.assertIn("2 if legacy >= set(LEGACY_PARTS) else SHAPE_ENGINE_REVISION", self._function("recompute"))
        self.assertIn("2 if legacy >= set(LEGACY_PARTS) else SHAPE_ENGINE_REVISION", self._function("migrate_engine"))
        self.assertIn("normalize_opened(scene)", self._function("migrate_engine"))
        self.assertNotIn("set_legacy(scene, LEGACY_PARTS)", self._function("legacy_parts"))  # open-only

    def test_new_belly_and_resting_only_touch_outfit_meshes(self):
        self.assertIn("'belly' not in legacy and '_cloth_' in data['part']", self._function("recompute"))
        self.assertIn("float('_cloth_' in data['part'])", self._function("soft_tissue"))

    def test_shaping_reads_the_original_breast_weights(self):
        self.assertIn("weights = breast_weights(obj, n)", self._function("mesh_data"))
        self.assertIn("ap_w0_g", self._function("breast_weights"))

    def test_geometry_caches_follow_mesh_identity(self):
        self.assertIn("session_uid", self._function("mesh_identity"))
        for name in ("chest_shared", "_physics_setup", "_layer_grid"):
            self.assertIn("mesh_identity(", self._function(name), name)
        self.assertIn("_phys.get('complete')", self._function("_physics_setup"))

    def test_physics_tab_keeps_13_enum_numbers(self):
        numbers = ast.literal_eval(next(
            n.value for n in ast.parse(self.tools).body
            if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "PHYSICS_PART_NUMBERS"))
        self.assertEqual(numbers, {"chest": 0, "butt": 1, "belly": 2, "thighs": 3, "bust": 4})

    def test_batch_preset_reports_notes(self):
        self.assertIn('print("AP note " + note)', (SOURCE / "blender" / "apply_preset.py").read_text("utf-8"))


@unittest.skipUnless((Path(__file__).resolve().parents[1] / "release" / "switch-1.4.py").is_file(),
                     "maintainer-only switch scripts (studio/release) are not part of the public source")
class RollbackProtection(unittest.TestCase):
    def setUp(self):
        import importlib.util
        import tempfile
        path = SOURCE.parent / "release" / "switch-1.4.py"
        spec = importlib.util.spec_from_file_location("switch14", path)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.root = Path(tempfile.mkdtemp(dir=os.environ.get("STUDIO_TEST_ROOT")))
        self.switch = self.module.Switch.__new__(self.module.Switch)
        self.switch.workspace = self.root / "workspace"
        mods, edits = self.switch.workspace / "mods", self.switch.workspace / "edits"
        for name, engine in (("old_edit", None), ("new_edit", 3)):
            (mods / name).mkdir(parents=True)
            manifest = {"format": 4, "name": name, **({"shape_engine": engine} if engine else {})}
            (mods / name / "mod.json").write_text(json.dumps(manifest), "utf-8")
            (mods / name / "mesh.npz").write_bytes(name.encode())
        edits.mkdir()
        (edits / "new_edit.blend").write_bytes(b"blend")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def test_only_engine3_edits_are_found(self):
        self.assertEqual(self.switch.engine3_edits(), ["new_edit"])

    def test_engine3_edits_are_copied_verified_and_left_in_place(self):
        backup = self.root / "backup"
        kept = self.switch.keep_engine3(backup, ["new_edit"])
        self.assertEqual(set(kept), {"edits/new_edit.blend", "mods/new_edit/mod.json", "mods/new_edit/mesh.npz"})
        self.assertEqual((backup / "engine3-edits/edits/new_edit.blend").read_bytes(), b"blend")
        self.assertTrue((self.switch.workspace / "edits/new_edit.blend").is_file())

    def test_rollback_refuses_without_the_flag(self):
        source = (SOURCE.parent / "release" / "switch-1.4.py").read_text("utf-8")
        self.assertIn("if engine3 and not keep_engine3:", source)
        self.assertLess(source.index("if engine3 and not keep_engine3:"), source.index("if check:\n            print(f\"Rollback preflight"))


import json  # noqa: E402

if __name__ == "__main__":
    unittest.main()
