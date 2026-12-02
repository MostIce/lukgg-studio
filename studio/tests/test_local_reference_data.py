"""Game-derived reference data is generated from the user's game instead of being distributed:
the Blender proportion preview's original skin weights (ap_modding.preview_bindings) and the
optional Anais 016 waist fill (unavailable without its measured profile)."""
import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from ap_modding import preview_bindings as pb

STUDIO = Path(__file__).resolve().parents[1]
OVERLAY = STUDIO / "editor-overlay"
ALLOWED = sorted(pb.allowed())
PART, MESH = ALLOWED[0].split("|")


def glb(path, meshes):
    """A minimal binary glTF whose JSON chunk lists mesh nodes: (part, mesh, skinned)."""
    doc = {"asset": {"version": "2.0"}, "nodes": [], "meshes": []}
    for i, (part, mesh, skinned) in enumerate(meshes):
        doc["meshes"].append({"extras": {"ap_part": part, "ap_mesh_name": mesh}})
        node = {"mesh": i}
        if skinned:
            node["skin"] = 0
        doc["nodes"].append(node)
    data = json.dumps(doc).encode()
    data += b" " * (-len(data) % 4)
    Path(path).write_bytes(b"glTF" + struct.pack("<II", 2, 20 + len(data)) + struct.pack("<I", len(data)) + b"JSON" + data)


def record(seed):
    return {"names": np.asarray(["Hips", "Head"]), "slots": np.full((4, 1), seed % 2, np.uint16),
            "weights": np.full((4, 1), 1.0, np.float32), "parents": {"Head": "Hips", "Hips": None}}


class PreviewBindings(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ.get("STUDIO_TEST_ROOT"))
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.target = self.root / "workspace/launcher/preview-bindings.npz"
        self.blend = self.root / "char_04_cloth_001.blend"
        glb(self.blend.with_suffix(".glb"), [(PART, MESH, False), ("Assets/x.asset", "mesh_other", False),
                                            (PART, "mesh_skinned", True)])
        self.blend.with_suffix(".source.json").write_text(json.dumps([PART + "|pack:0:1", "Assets/y.asset|pack:1:2"]), "utf-8")
        self.game = {"manifest": "a"}

    def test_only_listed_unskinned_meshes_are_wanted(self):
        self.assertEqual(pb.unskinned_meshes(self.blend.with_suffix(".glb")), {(PART, MESH), ("Assets/x.asset", "mesh_other")})
        self.assertEqual(pb.wanted_meshes(self.blend.with_suffix(".glb")), {(PART, MESH)})

    def test_generation_writes_the_shipped_format_and_backfills_once(self):
        calls = []
        def fake(loader, parts, wanted):
            calls.append((list(parts), set(wanted)))
            return {"|".join(w): record(1) for w in wanted}
        with patch.object(pb, "records", side_effect=fake):
            self.assertTrue(pb.needs(self.blend, self.game, self.target))
            self.assertEqual(pb.ensure_for_outfit(object(), self.blend, self.game, self.target), 1)
            self.assertFalse(pb.needs(self.blend, self.game, self.target))
            self.assertEqual(pb.ensure_for_outfit(object(), self.blend, self.game, self.target), 0)
        self.assertEqual(calls, [([PART, "Assets/y.asset"], {(PART, MESH)})])  # parts from the source record
        with np.load(self.target, allow_pickle=False) as archive:
            manifest = json.loads(str(archive["manifest"]))
            self.assertEqual(json.loads(str(archive["game"])), self.game)
            self.assertEqual(manifest, {ALLOWED[0]: {"prefix": "mesh_0", "parents": {"Head": "Hips", "Hips": None}}})
            self.assertEqual((archive["mesh_0_slots"].dtype, archive["mesh_0_weights"].dtype), (np.uint16, np.float32))
        self.assertEqual(sorted(p.name for p in self.target.parent.iterdir()),
                         sorted([self.target.name, self.target.name + ".lock"]))  # no temp file left

    def test_a_client_update_discards_older_records(self):
        with patch.object(pb, "records", side_effect=lambda l, p, w: {"|".join(x): record(1) for x in w}):
            pb.ensure_for_outfit(object(), self.blend, self.game, self.target)
            self.assertTrue(pb.needs(self.blend, {"manifest": "b"}, self.target))
            pb.ensure_for_outfit(object(), self.blend, {"manifest": "b"}, self.target)
        with np.load(self.target, allow_pickle=False) as archive:
            self.assertEqual(json.loads(str(archive["game"])), {"manifest": "b"})
            self.assertEqual(len(json.loads(str(archive["manifest"]))), 1)

    def test_load_merges_files_and_tolerates_missing_ones(self):
        self.assertEqual(pb.load(paths=(self.root / "missing.npz",)), {"index": {}})
        with patch.object(pb, "records", side_effect=lambda l, p, w: {"|".join(x): record(1) for x in w}):
            pb.ensure_for_outfit(object(), self.blend, self.game, self.target)
        other = self.root / "other.npz"
        np.savez_compressed(other, manifest=np.asarray(json.dumps({ALLOWED[0]: {"prefix": "mesh_0", "parents": {}},
                                                                   ALLOWED[1]: {"prefix": "mesh_1", "parents": {}}})),
                            mesh_0_names=np.asarray(["X"]), mesh_0_slots=np.zeros((4, 1), np.uint16),
                            mesh_0_weights=np.zeros((4, 1), np.float32), mesh_1_names=np.asarray(["Y"]),
                            mesh_1_slots=np.zeros((2, 1), np.uint16), mesh_1_weights=np.zeros((2, 1), np.float32))
        merged = pb.load(paths=(self.target, other))
        self.assertEqual(sorted(merged["index"]), sorted(ALLOWED[:2]))
        first = merged["index"][ALLOWED[0]]["prefix"]
        self.assertEqual([str(n) for n in merged[first + "_names"]], ["Hips", "Head"])  # the earlier file wins
        self.assertEqual(len(merged[merged["index"][ALLOWED[1]]["prefix"] + "_slots"]), 2)

    def test_damaged_files_read_as_empty_and_are_repaired(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"PK\x03\x04 truncated")  # a cut-off ZIP (BadZipFile)
        self.assertEqual(pb.load(paths=(self.target,)), {"index": {}})
        self.assertTrue(pb.needs(self.blend, self.game, self.target))
        # a readable file whose manifest lists a record without arrays, and one gap in the numbering
        np.savez_compressed(self.target, manifest=np.asarray(json.dumps({
            ALLOWED[1]: {"prefix": "mesh_1", "parents": {}}, ALLOWED[2]: {"prefix": "mesh_7", "parents": {}}})),
            game=np.asarray(json.dumps(self.game)), mesh_1_names=np.asarray(["A"]),
            mesh_1_slots=np.zeros((3, 1), np.uint16), mesh_1_weights=np.ones((3, 1), np.float32))
        with patch.object(pb, "records", side_effect=lambda l, p, w: {"|".join(x): record(1) for x in w}):
            self.assertEqual(pb.ensure_for_outfit(object(), self.blend, self.game, self.target), 1)
        merged = pb.load(paths=(self.target,))
        self.assertEqual(sorted(merged["index"]), sorted([ALLOWED[0], ALLOWED[1]]))  # incomplete record dropped
        self.assertEqual(len(merged[merged["index"][ALLOWED[1]]["prefix"] + "_slots"]), 3)  # kept, not overwritten
        self.assertEqual(len(merged[merged["index"][ALLOWED[0]]["prefix"] + "_slots"]), 4)

    def test_load_ignores_records_of_another_client(self):
        with patch.object(pb, "records", side_effect=lambda l, p, w: {"|".join(x): record(1) for x in w}):
            pb.ensure_for_outfit(object(), self.blend, self.game, self.target)
        self.assertEqual(len(pb.load(paths=(self.target,), game=self.game)["index"]), 1)
        self.assertEqual(pb.load(paths=(self.target,), game={"manifest": "new"}), {"index": {}})
        self.assertEqual(len(pb.load(paths=(self.target,), game=None)["index"]), 1)

    def test_replace_is_retried_while_a_reader_holds_the_file(self):
        real, calls = os.replace, []
        def flaky(src, dst):
            calls.append(dst)
            if len(calls) == 1:
                raise PermissionError(32, "in use")
            return real(src, dst)
        with patch.object(pb, "records", side_effect=lambda l, p, w: {"|".join(x): record(1) for x in w}), \
             patch.object(pb.os, "replace", side_effect=flaky), patch.object(pb.time, "sleep"):
            self.assertEqual(pb.ensure_for_outfit(object(), self.blend, self.game, self.target), 1)
        self.assertEqual(len(calls), 2)
        self.assertEqual(sorted(p.name for p in self.target.parent.iterdir()),
                         sorted([self.target.name, self.target.name + ".lock"]))  # no temporary file left

    def test_concurrent_writers_are_serialized(self):
        import threading
        lock = self.target.with_name(self.target.name + ".lock")
        order = []
        with pb._locked(lock):
            def other():
                with pb._locked(lock):
                    order.append("other")
            thread = threading.Thread(target=other)
            thread.start()
            thread.join(0.5)
            order.append("first")
        thread.join(5)
        self.assertEqual(order, ["first", "other"])

    def test_a_failed_read_of_an_outfit_adds_nothing(self):
        with patch.object(pb, "records", return_value={}):
            self.assertEqual(pb.ensure_for_outfit(object(), self.blend, self.game, self.target), 0)
        self.assertFalse(self.target.exists())


class SourceBoundaries(unittest.TestCase):
    def test_no_game_derived_binaries_in_the_source(self):
        self.assertEqual(sorted(p.name for p in (OVERLAY / "ap_modding/data").rglob("*.npz")), [])
        self.assertEqual(len(ALLOWED), 68)
        self.assertTrue(all(i.count("|") == 1 and i.startswith("Assets/") for i in ALLOWED))

    def test_editor_reads_generated_weights_and_the_fill_is_optional(self):
        tools = (OVERLAY / "blender/ap_mod_tools.py").read_text("utf-8")
        self.assertNotIn("proportion_preview_bindings.npz", tools)
        self.assertIn("preview_bindings.load(game=_preview_game)", tools)
        self.assertNotIn("vertex count changed; preview skin repair needs inspection", tools)
        repair = (OVERLAY / "blender/ap_body_repair.py").read_text("utf-8")
        # review: only *creating* the fill needs the profile; a fill saved in an edit keeps exporting
        self.assertIn("obj is None and can_create()", repair)
        supported = repair[repair.index("def supported("):repair.index("def enabled(")]
        export = repair[repair.index("def export_patch("):]
        self.assertNotIn("profile_path", supported + export.split("\ndef ", 1)[0])
        self.assertIn("if available(scene):", repair)
        library = (OVERLAY / "ap_modding/library.py").read_text("utf-8")
        self.assertLess(library.index("preview_bindings.update("), library.index("'prepare_character.py'"))


if __name__ == "__main__":
    unittest.main()
