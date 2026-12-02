"""Batch D: Head width/depth proportions, optional exports, cache identities and editor rules.

No Blender and no game files: the builder-side proportion logic and static checks of the editor."""
import ast
import os
import struct
import unittest
from pathlib import Path

import numpy as np

SOURCE = Path(os.environ.get("LUKGG_EDITOR_SOURCE", Path(__file__).resolve().parents[1] / "editor-overlay"))
from ap_modding import proportions as pr, shape_engine as se, clip_cache  # noqa: E402

PARENTS = {"Hips": None, "Spine": "Hips", "Neck": "Spine", "Head": "Neck", "Hair": "Head"}


def rot_z(deg):
    a = np.radians(deg)
    m = np.eye(4)
    m[:2, :2] = [[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]]
    return m


def worlds(head=None):
    out = {name: np.eye(4) for name in PARENTS}
    for i, name in enumerate(PARENTS):
        out[name][1, 3] = 0.3 * i  # up the chain (game convention: y up)
    if head is not None:
        out["Head"][:3, :3] = head[:3, :3]
    return out


class HeadProportions(unittest.TestCase):
    def test_neutral_values_keep_uniform_float_factors(self):
        values = {"head_size": 1.1, "neck_size": 0.95}
        factors = pr.relative_scales(PARENTS, values, worlds())
        self.assertIsInstance(factors["Head"], float)
        self.assertEqual(factors, pr.relative_scales(PARENTS, values))  # identical without worlds

    def test_width_and_depth_follow_the_head_axes_and_compose_with_size(self):
        f = pr.relative_scales(PARENTS, {"head_size": 1.1, "head_width": 1.1, "head_depth": 0.9}, worlds())
        self.assertEqual(len(f["Head"]), 3)
        np.testing.assert_allclose(f["Head"], (1.1 * 1.1, 1.1, 1.1 * 0.9))  # x across, z forward (game)
        g = pr.relative_scales(PARENTS, {"head_width": 1.1}, worlds(), "blender")
        np.testing.assert_allclose(g["Head"], (1.1, 1.0, 1.0))
        h = pr.relative_scales(PARENTS, {"head_depth": 0.9}, worlds(), "blender")
        np.testing.assert_allclose(h["Head"], (1.0, 0.9, 1.0))  # blender: y forward

    def test_rotated_head_bone_uses_its_matching_axis(self):
        f = pr.relative_scales(PARENTS, {"head_width": 1.12}, worlds(rot_z(90)))
        np.testing.assert_allclose(f["Head"], (1.0, 1.12, 1.0))  # the bone's y now runs across

    def test_skewed_head_axes_are_refused(self):
        with self.assertRaisesRegex(ValueError, "not aligned"):
            pr.relative_scales(PARENTS, {"head_width": 1.1}, worlds(rot_z(45)))
        with self.assertRaisesRegex(ValueError, "rest pose"):
            pr.relative_scales(PARENTS, {"head_width": 1.1})

    def test_children_follow_the_scaled_head(self):
        w = worlds()
        f = pr.relative_scales(PARENTS, {"head_width": 1.12}, w)
        out = pr.scaled_worlds(w, PARENTS, f)
        np.testing.assert_allclose(np.linalg.norm(out["Head"][:3, :3], axis=0), (1.12, 1, 1))
        np.testing.assert_allclose(np.linalg.norm(out["Hair"][:3, :3], axis=0), (1.12, 1, 1))

    def test_exports_carry_the_new_controls_only_when_used(self):
        self.assertNotIn("head_width", pr.exported_proportions({}))
        self.assertNotIn("head_depth", pr.exported_proportions({"head_size": 1.1}))
        self.assertEqual(pr.exported_proportions({"head_width": 1.05})["head_width"], 1.05)
        self.assertEqual(set(pr.exported_proportions({})), set(pr.PROPORTIONS) - set(pr.OPTIONAL))

    def test_older_manifests_and_presets_normalize(self):
        old = {k: 1.0 for k in pr.PROPORTIONS if k not in pr.OPTIONAL}
        self.assertTrue(pr.neutral_proportions(pr.normalized_proportions(old)))
        with self.assertRaises(ValueError):
            pr.normalized_proportions({"head_width": 1.5})  # outside the range


class AnimationScale(unittest.TestCase):
    def clip(self, factor_path=7):
        bindings = [{"typeID": 4, "attribute": 3, "path": factor_path}]  # one scale binding: 3 channels
        raw = struct.pack("<fi", 0.0, 3) + b"".join(struct.pack("<i4f", c, 1.0, 1.0, 1.0, 1.0) for c in range(3))
        data = {"m_StreamedClip": {"curveCount": 3, "data": list(np.frombuffer(raw, dtype=np.uint32))},
                "m_DenseClip": {"m_CurveCount": 0, "m_FrameCount": 0, "m_SampleArray": []},
                "m_ConstantClip": {"data": []}}
        return {"m_ClipBindingConstant": {"genericBindings": bindings}, "m_MuscleClip": {"m_Clip": {"data": data}}}

    def channels(self, tree):
        raw = np.asarray(tree["m_MuscleClip"]["m_Clip"]["data"]["m_StreamedClip"]["data"], dtype=np.uint32).tobytes()
        return [struct.unpack_from("<i4f", raw, 8 + 20 * k)[1] for k in range(3)]

    def test_per_axis_factors_scale_each_channel(self):
        tree = self.clip()
        self.assertEqual(pr.scale_animation(tree, {7: (1.2, 1.0, 0.9)}), 1)
        np.testing.assert_allclose(self.channels(tree), (1.2, 1.0, 0.9), rtol=1e-6)

    def test_uniform_factors_are_unchanged(self):
        a, b = self.clip(), self.clip()
        pr.scale_animation(a, {7: 1.1})
        pr.scale_animation(b, {7: (1.1, 1.1, 1.1)})
        self.assertEqual(a, b)

    def test_clip_cache_identity_of_uniform_factors_is_stable(self):
        # the 1.2 identity format (repr of each float) is kept for uniform factors
        self.assertEqual(clip_cache.factor_key({5: 1.25}), clip_cache._digest("factors", '[[5, "1.25"]]'))
        self.assertNotEqual(clip_cache.factor_key({5: (1.25, 1.0, 1.0)}), clip_cache.factor_key({5: 1.25}))


class EditorRules(unittest.TestCase):
    tools = (SOURCE / "blender/ap_mod_tools.py").read_text("utf-8")
    editor = (SOURCE / "blender/ap_editor.py").read_text("utf-8")

    def function(self, name):
        node = next(n for n in ast.parse(self.tools).body if isinstance(n, ast.FunctionDef) and n.name == name)
        return ast.unparse(node)

    def test_later_sliders_are_not_exported_at_default(self):
        values = {k: 1.0 for k in ("neck_thickness", "neck_width")}
        values.update(body_fullness=0.0, hips=1.0)
        specs = {"neck_thickness": (0, 1.0), "neck_width": (0, 1.0), "body_fullness": (0, 0.0), "hips": (0, 1.0)}
        self.assertEqual(se.export_sliders(values, specs), {"hips": 1.0})
        self.assertEqual(se.export_sliders({**values, "neck_width": 1.1}, specs), {"hips": 1.0, "neck_width": 1.1})

    def test_region_sliders_stay_out_of_soft_tissue(self):
        recompute = self.function("recompute")
        self.assertIn("regions=True", recompute)
        self.assertLess(recompute.index("smooth_field(region - butt, data)"), recompute.index("soft_tissue("))
        self.assertIn("return (growth, d, kept)", self.function("displacement"))

    def test_conditional_belly_and_chest_controls_are_explained(self):
        active = self.function("slider_active")
        for key in ("belly_soft", "belly_apron", "belly_crease", "belly_navel", "belly_hipline"):
            self.assertIn(key, self.tools[self.tools.index("BELLY_GROWN ="):self.tools.index("BELLY_SIZED =")])
        self.assertIn("chest_shape", active)
        self.assertIn("draw_belly_hint", self.editor)

    def test_resets_and_removed_preview_toggle(self):
        for op in ("ap.reset_proportion", "ap.reset_height", "ap.reset_rig", "ap.reset_slider"):
            self.assertIn(f'"{op}"', self.tools)
        self.assertNotIn('"ap_hide_skirt"', self.editor.split("prepare_scene")[0])  # not drawn any more
        self.assertIn("Clothes & accessories", self.editor)
        self.assertNotIn("AP_PT_editor_parts", self.editor)


if __name__ == "__main__":
    unittest.main()
