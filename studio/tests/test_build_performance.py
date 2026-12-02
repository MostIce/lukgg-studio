"""Build-performance regressions: cache identity, process QoS and the animation index (1.0)."""
import importlib
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.environ["LUKGG_EDITOR_SOURCE"])
from ap_modding import selection  # noqa: E402

PACKAGE = Path(os.environ["LUKGG_EDITOR_SOURCE"]) / "ap_modding"
# Every module the builder can reach, as reviewed for 1.0. A module that newly enters the build
# closure fails this test until it is classified here (and, if it cannot change build output,
# added to selection.NOT_BUILD_INPUTS with a justification).
REVIEWED = {
    "anim", "animation_index", "assets", "body_repair", "catalog", "character_height", "characters",
    "english", "export_gltf", "indexer", "installation", "launcher_api", "library", "metadata",
    "mmap_container", "modbuild", "patchset", "proportions", "selection", "spatial_transfer",
    "studio_appearance_runtime", "studio_baseline", "studio_cache", "studio_outfits", "studio_packages",
    "studio_roster", "studio_source", "studio_tables", "unity_access", "unitycn", "version", "yoo_manifest",
    "process_qos", "clip_workers",
    "clip_cache",  # 1.2: reused adjusted clip bundles; part of the builder identity
    "preview_bindings",  # alpha.7: library.prepare writes the editor preview's game weights (never build output)
    "studio_slots",  # 1.5: per-slot replacement rules and artwork precedence in the alias pass
}


class BuilderIdentity(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ["STUDIO_TEST_ROOT"])
        self.addCleanup(temp.cleanup)
        self.copy = Path(temp.name) / "ap_modding"
        shutil.copytree(PACKAGE, self.copy, ignore=shutil.ignore_patterns("__pycache__"))
        selection._BUILDER_CODE.clear()
        self.addCleanup(selection._BUILDER_CODE.clear)

    def key(self):
        selection._BUILDER_CODE.clear()
        return selection._builder_code_digest(self.copy)

    def test_closure_is_reviewed_and_excludes_recovery_modules(self):
        modules = set(selection.builder_modules(PACKAGE))
        self.assertLessEqual(modules, REVIEWED, f"unreviewed builder modules: {sorted(modules - REVIEWED)}")
        for core in ("modbuild", "proportions", "character_height", "spatial_transfer", "assets", "patchset",
                     "unitycn", "body_repair", "animation_index", "selection"):
            self.assertIn(core, modules)
        for excluded in ("studio_installer", "studio_recovery", "workspace_lock", "installer",
                         "studio_previews", "cli"):
            self.assertNotIn(excluded, modules)

    def test_recovery_only_change_keeps_edit_caches(self):
        before = self.key()
        with (self.copy / "studio_recovery.py").open("a", encoding="utf-8") as f:
            f.write("\n# recovery-only change\n")
        with (self.copy / "studio_installer.py").open("a", encoding="utf-8") as f:
            f.write("\n# journal-only change\n")
        self.assertEqual(self.key(), before)

    def test_original_file_selection_is_part_of_the_identity(self):
        before = self.key()
        source = (self.copy / "studio_installer.py").read_text("utf-8")
        self.assertIn("def original_path(", source)
        changed = source.replace("def original_path(", "def original_path(  # selection rule changed\n    ", 1)
        (self.copy / "studio_installer.py").write_text(changed, "utf-8")
        self.assertNotEqual(self.key(), before)

    def test_builder_and_transitive_changes_invalidate(self):
        before = self.key()
        for name in ("modbuild.py", "proportions.py", "patchset.py", "selection.py"):
            with self.subTest(name):
                original = (self.copy / name).read_bytes()
                (self.copy / name).write_bytes(original + b"\n# changed\n")
                self.assertNotEqual(self.key(), before)
                (self.copy / name).write_bytes(original)
        self.assertEqual(self.key(), before)

    def test_new_module_imported_by_builder_enters_the_identity(self):
        before = self.key()
        (self.copy / "new_shape_helper.py").write_text("VALUE = 1\n", "utf-8")
        self.assertEqual(self.key(), before)  # not imported yet: not a build input
        with (self.copy / "proportions.py").open("a", encoding="utf-8") as f:
            f.write("\ndef _late():\n    from ap_modding import new_shape_helper\n")
        self.assertIn("new_shape_helper", selection.builder_modules(self.copy))
        self.assertNotEqual(self.key(), before)


class AnimationIndexV2(unittest.TestCase):
    """Rows are keyed to the exact bundle bytes; only changed clips are rescanned."""

    def setUp(self):
        import sqlite3
        temp = tempfile.TemporaryDirectory(dir=os.environ["STUDIO_TEST_ROOT"])
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(
            "CREATE TABLE bundle (id INTEGER PRIMARY KEY, src TEXT, pack TEXT, offset INTEGER, size INTEGER);"
            "CREATE TABLE path (path TEXT, bundle INTEGER);"
            "CREATE TABLE pack (name TEXT PRIMARY KEY, size INTEGER, crc INTEGER);"
            "CREATE TABLE cab (cab TEXT, bundle INTEGER);"
            "INSERT INTO cab VALUES ('cab-packa', 1), ('cab-packb', 2), ('cab-packc', 3);"
            "INSERT INTO pack VALUES ('packa', 10, 1), ('packb', 20, 2), ('packc', 30, 3);"
            "INSERT INTO bundle VALUES (1, 'cache', 'packa.r', 0, 5), (2, 'cache', 'packb.r', 0, 7),"
            " (3, 'cache', 'packc.r', 0, 9);"
            "INSERT INTO path VALUES ('clip/a.anim', 1), ('clip/b.anim', 2);")
        self.loader = SimpleNamespace(catalog=SimpleNamespace(db=self.db))
        from ap_modding.catalog import BundleRef
        self.ref = {name: BundleRef("cache", f"{name}.r", 0, size) for name, size in (("packa", 5), ("packb", 7), ("packc", 9))}

    def index(self, anchors=(1, 2)):
        from ap_modding.animation_index import AnimationIndex
        return AnimationIndex(self.loader, "104001", anchors, root=self.root)

    def test_rows_survive_unrelated_catalog_changes_and_rescan_only_changed_packs(self):
        first = self.index()
        self.assertIsNone(first.lookup("clip/a.anim"))
        first.remember("clip/a.anim", {1}, self.ref["packa"], "CAB-packa", False)
        first.lookup("clip/b.anim"); first.remember("clip/b.anim", set(), self.ref["packb"], "CAB-packb", False)
        first.save()
        self.db.execute("UPDATE pack SET crc = 99 WHERE name = 'packb'")  # client update changed packb only
        second = self.index()
        self.assertEqual(second.lookup("clip/a.anim"), {1})
        self.assertIsNone(second.lookup("clip/b.anim"))
        self.assertEqual(second.packs(), {"packa", "packb"})

    def test_clip_resolved_through_another_bundle_is_rescanned_when_that_bundle_changes(self):
        # The path is listed only in packa, but its PPtr resolves into packc (external CAB).
        first = self.index()
        first.lookup("clip/a.anim"); first.remember("clip/a.anim", set(), self.ref["packc"], "CAB-packc", True); first.save()
        self.assertEqual(self.index().lookup("clip/a.anim"), set())  # unchanged: the empty row is reused
        self.db.execute("UPDATE pack SET crc = 77 WHERE name = 'packc'")  # only the resolved pack changed
        later = self.index()
        self.assertIsNone(later.lookup("clip/a.anim"))
        self.assertIn("packc", later.packs())

    def test_missing_pack_fingerprint_is_never_a_hit(self):
        first = self.index()
        first.lookup("clip/a.anim"); first.remember("clip/a.anim", {1}, self.ref["packa"], "CAB-packa", False); first.save()
        self.db.execute("DELETE FROM pack WHERE name = 'packa'")
        self.assertIsNone(self.index().lookup("clip/a.anim"))

    def test_anchor_change_and_older_index_files_are_not_reused(self):
        first = self.index()
        first.lookup("clip/a.anim"); first.remember("clip/a.anim", {1}, self.ref["packa"], "CAB-packa", False); first.save()
        self.assertIsNone(self.index(anchors=(1, 2, 3)).lookup("clip/a.anim"))
        (self.root / "104001.json").write_text('{"identity":{"version":2},"clips":{"clip/a.anim":{"bindings":[1]}}}', "utf-8")
        self.assertIsNone(self.index().lookup("clip/a.anim"))

    def test_save_drops_rows_for_clips_no_longer_listed(self):
        import json
        first = self.index()
        for path, pack in (("clip/a.anim", "packa"), ("clip/b.anim", "packb")):
            first.lookup(path); first.remember(path, set(), self.ref[pack], f"CAB-{pack}", False)
        first.save()
        self.db.execute("DELETE FROM path WHERE path = 'clip/b.anim'")
        second = self.index()
        second.lookup("clip/a.anim"); second.save()
        self.assertEqual(set(json.loads((self.root / "104001.json").read_text("utf-8"))["clips"]), {"clip/a.anim"})


class ParallelClipMerge(unittest.TestCase):
    def merge(self, results, changed=()):
        from ap_modding.proportions import merge_clip_results
        seen = set()
        return merge_clip_results(results, seen, set(changed)), seen

    def test_independent_bundles_are_used(self):
        merged, seen = self.merge([("a", [1], "ref1", ("f", 1), b"A"), ("b", [2], "ref2", ("f", 2), b"B"),
                                   ("c", [], "ref3", ("f", 3), None), ("gone", None, None, None, None)])
        self.assertEqual(merged["prebuilt"], {"ref1": b"A", "ref2": b"B"})
        self.assertEqual((merged["sequential"], merged["unavailable"]), ([], 1))
        self.assertEqual({p: r for p, _, r, *_rest in merged["remembered"]}, {"a": "ref1", "b": "ref2", "c": "ref3"})

    def test_two_scaled_clips_in_one_bundle_are_both_redone_in_process(self):
        merged, seen = self.merge([("a", [1], "ref1", ("f", 1), b"A1"), ("b", [1], "ref1", ("f", 2), b"A2")])
        self.assertEqual(merged["prebuilt"], {})
        self.assertEqual(sorted(merged["sequential"]), ["a", "b"])
        self.assertEqual(seen, set())  # the in-process pass handles them again

    def test_bundle_changed_by_another_step_is_redone_in_process(self):
        merged, _ = self.merge([("a", [1], "ref1", ("f", 1), b"A")], changed={"ref1"})
        self.assertEqual((merged["prebuilt"], merged["sequential"]), ({}, ["a"]))

    def test_duplicate_paths_to_one_asset_count_once(self):
        merged, _ = self.merge([("a", [1], "ref1", ("f", 1), b"A"), ("alias", [1], "ref1", ("f", 1), b"A")])
        self.assertEqual((merged["prebuilt"], merged["sequential"]), ({"ref1": b"A"}, []))

    def test_alias_plus_second_clip_in_the_same_bundle_falls_back_for_all_scaled_clips(self):
        merged, _ = self.merge([("a", [1], "ref1", ("f", 1), b"A"), ("alias", [1], "ref1", ("f", 1), b"A"),
                                ("b", [1], "ref1", ("f", 2), b"B")])
        self.assertEqual(merged["prebuilt"], {})
        self.assertEqual(sorted(merged["sequential"]), ["a", "b"])

    def test_worker_statistics_are_ignored_by_the_merge(self):
        merged, _ = self.merge([("a", [1], "ref1", ("f", 1), b"A", (1, 2.0, 100, True, "sha", ("packa",)))])
        self.assertEqual(merged["prebuilt"], {"ref1": b"A"})
        from ap_modding import clip_workers
        self.assertIn("1 processes", clip_workers.summary([("a", [1], "ref1", ("f", 1), b"A", (1, 2.0, 100, True, "s", ()))]))


class ParallelScope(unittest.TestCase):
    """The parallel clip pass is only used for one animation ID in an independent build."""

    def test_multi_id_height_builds_stay_sequential(self):
        import inspect
        from ap_modding import character_height, proportions
        height = inspect.getsource(character_height.apply_height)
        self.assertIn("builder.single_animation_pass=len(ids)==1", height)
        animations = inspect.getsource(proportions.apply_animations)
        self.assertIn('getattr(builder, "single_animation_pass", False)', animations)
        self.assertIn('not getattr(builder, "prebuilt_bundles", None)', animations)

    def test_broken_pool_falls_back_to_the_in_process_pass(self):
        import inspect
        from ap_modding import proportions
        source = inspect.getsource(proportions.apply_animations)
        self.assertIn("except BrokenProcessPool", source)


class EditCacheInputs(unittest.TestCase):
    """An edit cache is reused only if every pack the build read still has its catalog fingerprint."""

    def setUp(self):
        from unittest.mock import patch
        temp = tempfile.TemporaryDirectory(dir=os.environ["STUDIO_TEST_ROOT"])
        self.addCleanup(temp.cleanup)
        self.slot = Path(temp.name) / "slot"
        self.slot.mkdir()
        self.current = {"packa": [1, 2], "packb": [3, 4]}
        for p in (patch.object(selection, "_model_source_key", return_value="key"),
                  patch.object(selection, "_cache_slot", return_value=self.slot),
                  patch.object(selection, "_load_model_cache", return_value={"ref": b"cached"}),
                  patch.object(selection, "_pack_fingerprints",
                               side_effect=lambda catalog, packs: {n: self.current.get(n) for n in sorted(packs)})):
            p.start()
            self.addCleanup(p.stop)

    def reuse(self, inputs):
        import json
        (self.slot / "cache.json").write_text(json.dumps({"schema": 1, "source": "key", "bundles": [],
                                                           **({"extra": {"inputs": inputs}} if inputs is not None else {})}), "utf-8")
        from unittest.mock import patch
        with patch.object(selection, "AssetLoader", side_effect=RuntimeError("rebuild")):
            try:
                return selection._build_one_cached(None, Path("catalog"), SimpleNamespace(), "edit", lambda _: None)
            except RuntimeError as error:
                return str(error)

    def test_reused_when_read_packs_are_unchanged(self):
        self.assertEqual(self.reuse({"packa": [1, 2], "packb": [3, 4]}), {"ref": b"cached"})

    def test_rebuilt_when_a_read_only_dependency_pack_changed(self):
        self.current["packb"] = [3, 99]
        self.assertEqual(self.reuse({"packa": [1, 2], "packb": [3, 4]}), "rebuild")

    def test_rebuilt_without_recorded_inputs_or_with_unknown_packs(self):
        self.assertEqual(self.reuse(None), "rebuild")
        self.assertEqual(self.reuse({"packa": None}), "rebuild")


class SpatialTransfer(unittest.TestCase):
    def test_parallel_brute_force_is_bit_identical_to_the_sequential_reference(self):
        import numpy as np
        from ap_modding import spatial_transfer

        def reference(src_pos, src_val, dst_pos, k=4):
            out = np.zeros((len(dst_pos), src_val.shape[1]))
            src = src_pos.astype(np.float32)
            for start in range(0, len(dst_pos), 512):
                chunk = dst_pos[start:start + 512].astype(np.float32)
                d2 = ((chunk[:, None, :] - src[None, :, :]) ** 2).sum(-1)
                kk = min(k, len(src))
                near = np.argpartition(d2, kk - 1, axis=1)[:, :kk]
                dist = np.take_along_axis(d2, near, axis=1)
                w = 1.0 / (dist + 1e-10); w /= w.sum(axis=1, keepdims=True)
                out[start:start + 512] = np.einsum('nk,nkc->nc', w, src_val[near])
            return out
        rng = np.random.default_rng(3)
        base = rng.random((1500, 3))
        src = np.concatenate([base, base[:600]])  # duplicated seam vertices create ties
        val = rng.random((len(src), 3))
        dst = np.concatenate([base[::2], base[:400] + 1e-5])
        for k in (1, 4):
            self.assertTrue(np.array_equal(spatial_transfer.legacy_transfer(src, val, dst, k), reference(src, val, dst, k)))
        # A tiny scratch budget forces one thread; the result must not change.
        from unittest.mock import patch
        with patch.object(spatial_transfer, "SCRATCH_BUDGET", 1):
            self.assertEqual(spatial_transfer._legacy_workers(len(src), budget=1), 1)
            self.assertTrue(np.array_equal(spatial_transfer.legacy_transfer(src, val, dst, 4), reference(src, val, dst, 4)))

    def test_thread_count_is_bounded_by_scratch_memory(self):
        from ap_modding import spatial_transfer
        self.assertEqual(spatial_transfer._legacy_workers(200_000), 1)  # ~2.4 GB per chunk: one at a time
        self.assertGreater(spatial_transfer._legacy_workers(5_000), 1)


class OutfitCacheRemaps(unittest.TestCase):
    def test_cached_outfits_skip_the_alias_pass_and_return_saved_remaps(self):
        from unittest.mock import patch
        temp = tempfile.TemporaryDirectory(dir=os.environ["STUDIO_TEST_ROOT"])
        self.addCleanup(temp.cleanup)
        slot = Path(temp.name) / "slot"
        store = {}

        def save(install, where, key, bundles, extra=None):
            where.mkdir(parents=True, exist_ok=True)
            (where / "cache.json").write_text(__import__("json").dumps({"schema": 1, "source": key, "bundles": [],
                                                                        "extra": extra}), "utf-8")
            store[key] = bundles
        calls = []

        def contribute(loader, choices, log=None):
            calls.append(1)
            return {"ref"}, [(10, 20), (30, 40)]
        from ap_modding import studio_outfits, studio_cache
        with patch.object(selection, "AssetLoader"), patch.object(selection, "ModBuilder"), \
             patch.object(studio_cache, "baseline", return_value={}), \
             patch.object(selection, "_model_source_key", return_value="key"), \
             patch.object(selection, "_cache_slot", return_value=slot), \
             patch.object(selection, "_load_model_cache", side_effect=lambda i, s, k: store.get(k)), \
             patch.object(selection, "_save_model_cache", side_effect=save), \
             patch.object(selection, "rebuild_bundles", return_value={"ref": b"bundle"}), \
             patch.object(selection, "appearance_inputs", return_value={"tables": ["t", "a", "a"]}), \
             patch.object(studio_outfits, "contribute", side_effect=contribute):
            first = selection._build_outfits_cached(None, None, [{"source_skin": "x"}], lambda _: None)
            second = selection._build_outfits_cached(None, None, [{"source_skin": "x"}], lambda _: None)
            self.assertEqual(len(calls), 1)
            self.assertEqual(first[1], second[1])
            self.assertEqual(second[0], {"ref": b"bundle"})
            # Malformed stored remaps: the bundles and remaps are rebuilt together.
            meta = __import__("json").loads((slot / "cache.json").read_text("utf-8"))
            meta["extra"]["remaps"] = [[1, "x"]]
            (slot / "cache.json").write_text(__import__("json").dumps(meta), "utf-8")
            selection._build_outfits_cached(None, None, [{"source_skin": "x"}], lambda _: None)
            self.assertEqual(len(calls), 2)

    def test_outfit_key_includes_the_client_tables(self):
        from unittest.mock import patch
        from ap_modding import studio_cache
        keys = []
        with patch.object(selection, "AssetLoader"), \
             patch.object(selection, "ModBuilder", side_effect=lambda loader, d, mod: SimpleNamespace(mod=mod)), \
             patch.object(studio_cache, "baseline", return_value={"manifest": "same"}), \
             patch.object(selection, "_model_source_key", side_effect=lambda b: keys.append(dict(b.mod)) or "k"), \
             patch.object(selection, "_load_model_cache", return_value=None), \
             patch.object(selection, "_save_model_cache"), \
             patch.object(selection, "rebuild_bundles", return_value={}), \
             patch("ap_modding.studio_outfits.contribute", return_value=(set(), [])):
            for table in ("t1", "t2"):
                with patch.object(selection, "appearance_inputs", return_value={"tables": [table]}):
                    selection._build_outfits_cached(None, None, [{"source_skin": "x"}], lambda _: None)
        self.assertNotEqual(keys[0]["appearance"], keys[1]["appearance"])


class ProcessQos(unittest.TestCase):
    def test_full_speed_request_and_diagnostics_do_not_fail(self):
        from ap_modding import process_qos
        self.assertIsInstance(process_qos.prefer_full_speed(), bool)
        self.assertIn("CPU", process_qos.summary())


if __name__ == "__main__":
    unittest.main()
