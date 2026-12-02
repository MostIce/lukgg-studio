"""Studio 1.5: deleting saved body-shape presets in the editor.

The file rules live in ap_modding/preset_store.py (no bpy). The Blender operator is checked
structurally here and end to end by the 1.5 QA harness on an isolated edit copy (the
character's sliders, geometry, project and export stay unchanged)."""
import ast
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SOURCE = Path(os.environ["LUKGG_EDITOR_SOURCE"])
sys.path.insert(0, str(SOURCE))
from ap_modding import preset_store as ps  # noqa: E402
from ap_modding import selection  # noqa: E402

TOOLS = SOURCE / "blender" / "ap_mod_tools.py"
EDITOR = SOURCE / "blender" / "ap_editor.py"

LEGACY_13 = {"format": 1, "height": 1.7, "sliders": {"chest_size": 1.4, "hips": 1.1}, "zones": {}, "physics": {}}
ENGINE_3 = {"format": 1, "shape_engine": 3, "legacy": [], "sliders": {"chest_soft": 0.7}, "zones": {}, "physics": {}}


class Folder:
    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.realpath(self.tmp.name)
        return self

    def __exit__(self, *exc):
        for root, _dirs, files in os.walk(self.dir):
            for f in files:
                os.chmod(os.path.join(root, f), stat.S_IWRITE | stat.S_IREAD)
        self.tmp.cleanup()

    def write(self, name, data):
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(data if isinstance(data, str) else json.dumps(data))
        return path

    def bytes_of(self):
        return {p: Path(p).read_bytes() for p in ps.list_presets(self.dir)}


class PresetDeletion(unittest.TestCase):
    def test_delete_moves_one_preset_and_keeps_the_rest(self):
        with Folder() as f:
            a = f.write("YESSIR.json", LEGACY_13)
            b = f.write("new3.json", ENGINE_3)
            c = f.write("YUPPERS.json", LEGACY_13)
            keep = {p: Path(p).read_bytes() for p in (a, c)}
            original = Path(b).read_bytes()
            moved = ps.delete_preset(f.dir, b, now=0)
            self.assertFalse(os.path.exists(b))
            self.assertEqual(os.path.dirname(moved), os.path.join(f.dir, ps.TRASH))
            self.assertEqual(Path(moved).read_bytes(), original)  # recoverable, unchanged
            self.assertEqual(f.bytes_of(), keep)  # unrelated presets byte-identical
            self.assertEqual(ps.list_presets(f.dir), sorted([a, c]))  # .deleted not listed

    def test_legacy_and_engine3_presets_are_deletable(self):
        with Folder() as f:
            for name, data in (("old.json", LEGACY_13), ("e3.json", ENGINE_3)):
                path = f.write(name, data)
                self.assertEqual(ps.protection(f.dir, path), "")
                ps.delete_preset(f.dir, path)
            self.assertEqual(ps.list_presets(f.dir), [])

    def test_malformed_preset_can_be_deleted(self):
        with Folder() as f:
            path = f.write("broken.json", "{not json")
            self.assertEqual(ps.protection(f.dir, path), "")
            ps.delete_preset(f.dir, path)
            self.assertEqual(ps.list_presets(f.dir), [])

    def test_protected_presets_are_refused(self):
        with Folder() as f:
            builtin = f.write("default.json", {**LEGACY_13, "builtin": True})
            marked = f.write("house.json", {**LEGACY_13, "protected": True})
            readonly = f.write("ro.json", LEGACY_13)
            os.chmod(readonly, stat.S_IREAD)
            for path in (builtin, marked, readonly):
                self.assertIn("protected", ps.protection(f.dir, path))
                with self.assertRaises(PermissionError):
                    ps.delete_preset(f.dir, path)
                self.assertTrue(os.path.exists(path))
            not_true = f.write("loose.json", {**LEGACY_13, "builtin": "yes"})
            self.assertEqual(ps.protection(f.dir, not_true), "")

    def test_nothing_selected_missing_or_outside_is_refused(self):
        with Folder() as f, Folder() as other:
            outside = other.write("x.json", LEGACY_13)
            self.assertTrue(ps.protection(f.dir, ""))
            self.assertTrue(ps.protection(f.dir, os.path.join(f.dir, "gone.json")))
            self.assertTrue(ps.protection(f.dir, outside))
            with self.assertRaises(PermissionError):
                ps.delete_preset(f.dir, outside)
            self.assertTrue(os.path.exists(outside))
            sub = os.path.join(f.dir, ps.TRASH)
            os.makedirs(sub)
            trashed = os.path.join(sub, "old.json")
            Path(trashed).write_text("{}")
            self.assertTrue(ps.protection(f.dir, trashed))  # already deleted ones stay put

    def test_failed_move_leaves_the_preset_in_place(self):
        with Folder() as f:
            path = f.write("keep.json", LEGACY_13)
            before = f.bytes_of()
            with mock.patch.object(ps.os, "rename", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    ps.delete_preset(f.dir, path)
            self.assertEqual(f.bytes_of(), before)

    def test_confirmed_file_must_still_be_the_same(self):
        # Codex 1.5: the dialog names one file; another editor may delete or rewrite it meanwhile
        with Folder() as f:
            path = f.write("B.json", {"v": 1})
            seen = ps.identity(path)
            Path(path).write_text(json.dumps({"v": 2, "pad": "x" * 50}), "utf-8")
            with self.assertRaisesRegex(OSError, "changed or was removed"):
                ps.delete_preset(f.dir, path, expect=seen)
            self.assertTrue(os.path.exists(path))
            ps.delete_preset(f.dir, path, expect=ps.identity(path))
            self.assertFalse(os.path.exists(path))
            self.assertEqual(ps.identity(path), "")

    def test_same_name_deleted_twice_keeps_both_copies(self):
        with Folder() as f:
            first = ps.delete_preset(f.dir, f.write("p.json", {"v": 1}), now=0)
            second = ps.delete_preset(f.dir, f.write("p.json", {"v": 2}), now=0)
            self.assertNotEqual(first, second)
            self.assertEqual(json.loads(Path(first).read_text())["v"], 1)
            self.assertEqual(json.loads(Path(second).read_text())["v"], 2)

    def test_deletion_persists_across_restarts(self):
        with Folder() as f:
            path = f.write("gone.json", LEGACY_13)
            f.write("stay.json", LEGACY_13)
            ps.delete_preset(f.dir, path)
            # a new editor session lists the folder from scratch
            self.assertEqual([ps.preset_name(p) for p in ps.list_presets(f.dir)], ["stay"])

    def test_selection_stays_valid(self):
        a, b, c = "A.json", "B.json", "C.json"
        self.assertEqual(ps.selection_after([a, b, c], b, [a, c]), c)  # the next one
        self.assertEqual(ps.selection_after([a, b, c], c, [a, b]), b)  # the last: previous
        self.assertEqual(ps.selection_after([a], a, []), "")  # the final preset
        self.assertEqual(ps.selection_after([a, b], "X.json", [a, b]), b)
        self.assertEqual(ps.selection_after([], a, [b]), b)

    def test_missing_folder_lists_nothing(self):
        self.assertEqual(ps.list_presets(os.path.join(tempfile.gettempdir(), "no-such-lukgg-presets")), [])

    def test_preset_store_is_not_a_builder_input(self):
        self.assertNotIn("preset_store", selection.builder_modules(SOURCE))


class EditorWiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = TOOLS.read_text("utf-8")
        tree = ast.parse(cls.tools)
        cls.op = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "AP_OT_preset_delete")
        cls.op_src = ast.get_source_segment(cls.tools, cls.op)

    def test_registered_with_a_confirmation_naming_the_preset(self):
        self.assertIn("    AP_OT_preset_delete,", self.tools)
        self.assertIn('bl_idname = "ap.preset_delete"', self.op_src)
        self.assertIn("invoke_confirm", self.op_src)
        self.assertIn('Delete the preset "{name}"?', self.op_src)
        self.assertIn("def poll(cls, context)", self.op_src)  # disabled without a deletable preset

    def test_operator_only_touches_the_preset_selection(self):
        # no slider, recompute, legacy, zone or save call: the character never changes
        for forbidden in ("recompute", "set_slider", "set_legacy", "apply_zone", "remove_zone",
                          "save_preset", "wm.save", "note_slider_change", "ap_ready"):
            self.assertNotIn(forbidden, self.op_src)
        assigned = {t.attr for n in ast.walk(self.op) if isinstance(n, ast.Assign)
                    for t in n.targets if isinstance(t, ast.Attribute)}
        self.assertEqual(assigned, {"ap_preset", "path", "identity"})
        self.assertIn("expect=self.identity or None", self.op_src)  # the confirmed file only
        self.assertNotIn("bl_options", self.op_src)  # no undo step: the file move is not undoable
        # deleting the final preset: Blender cannot select the empty placeholder (QA 1.5 finding)
        self.assertIn("if target:\n            scene.ap_preset = target", self.op_src.replace("\r\n", "\n"))

    def test_delete_buttons_beside_apply(self):
        self.assertIn('row.operator("ap.preset_delete", text="", icon="TRASH")', self.tools)
        self.assertIn('row.operator("ap.preset_delete", text="Delete", icon="TRASH")', EDITOR.read_text("utf-8"))

    def test_list_uses_the_store(self):
        self.assertIn("preset_store.list_presets(folder)", self.tools)


if __name__ == "__main__":
    unittest.main()
