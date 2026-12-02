"""1.2: reuse of adjusted animation clips, the journal lookup cache and Prepare timing."""
import hashlib, json, os, shutil, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.environ["LUKGG_EDITOR_SOURCE"])
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from ap_modding import clip_cache, clip_workers, proportions, selection, studio_installer  # noqa: E402


class Ref(SimpleNamespace):
    """Stands in for catalog.BundleRef: hashable, with read()."""
    def __hash__(self):
        return hash((self.src, self.pack, self.offset, self.size))

    def __eq__(self, other):
        return (self.src, self.pack, self.offset, self.size) == (other.src, other.pack, other.offset, other.size)

    def read(self, install):
        return Path(self.file).read_bytes()


class Temp(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ["STUDIO_TEST_ROOT"])
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)


class ClipCacheTests(Temp):
    def setUp(self):
        super().setUp()
        self.metadata = self.root / "global-metadata.dat"
        self.metadata.write_bytes(b"metadata v1")
        self.bundle = self.root / "clip.bundle"
        self.bundle.write_bytes(b"original clip bundle")
        self.ref = Ref(src="cache", pack="ab12.r", offset=0, size=20, file=str(self.bundle))
        self.loader = SimpleNamespace(install=SimpleNamespace(metadata_path=self.metadata))
        self.factors = {111: 1.05, 222: 0.97}

    def cache(self, factors=None, builder="builder-1"):
        return clip_cache.ClipCache(self.loader, "104001", factors or self.factors, root=self.root / "cache", builder_identity=builder)

    def result(self, data=b"scaled bundle"):
        original = hashlib.sha256(self.bundle.read_bytes()).hexdigest()
        return ("Assets/a.anim", [111], self.ref, ("CAB-1", 42), data, (1234, 3.0, 300, True, original, ("ab12",), True))

    def test_hit_returns_the_worker_result_and_is_skipped_by_worker_statistics(self):
        first = self.cache()
        first.store(self.result())
        hit = self.cache().lookup("Assets/a.anim", self.ref)
        self.assertEqual(hit[:5], ("Assets/a.anim", [111], self.ref, ("CAB-1", 42), b"scaled bundle"))
        self.assertEqual(hit[5][4:], (self.result()[5][4], ("ab12",), True))
        self.assertEqual(clip_workers.summary([hit]), "Clip workers: no statistics")

    def test_any_changed_input_is_a_miss(self):
        self.cache().store(self.result())
        self.assertIsNone(self.cache(factors={111: 1.05, 222: 0.98}).lookup("Assets/a.anim", self.ref))  # proportions
        self.assertIsNone(self.cache(builder="builder-2").lookup("Assets/a.anim", self.ref))  # builder identity
        self.assertIsNone(self.cache().lookup("Assets/b.anim", self.ref))  # another clip
        moved = Ref(src="cache", pack="ab12.r", offset=64, size=20, file=str(self.bundle))
        self.assertIsNone(self.cache().lookup("Assets/a.anim", moved))  # another bundle location
        self.metadata.write_bytes(b"metadata v2")
        self.assertIsNone(self.cache().lookup("Assets/a.anim", self.ref))  # bundle key / client build
        self.metadata.write_bytes(b"metadata v1")
        self.bundle.write_bytes(b"updated clip bundle!")
        self.assertIsNone(self.cache().lookup("Assets/a.anim", self.ref))  # original resource bytes

    def test_tampered_or_incomplete_records_are_misses(self):
        cache = self.cache()
        cache.store(self.result())
        record_file = next(cache.folder.glob("*.json"))
        record = json.loads(record_file.read_text("utf-8"))
        for change in ({"packs": [[]]}, {"kind": "unchanged"}, {"data": None}, {"bindings": ["x"]}, {"external": None}):
            record_file.write_text(json.dumps({**record, **change}), "utf-8")
            self.assertIsNone(self.cache().lookup("Assets/a.anim", self.ref), change)
        damaged = {k: v for k, v in record.items() if k != "data"}
        record_file.write_text(json.dumps(damaged), "utf-8")
        self.assertIsNone(self.cache().lookup("Assets/a.anim", self.ref))

    def test_finished_pass_sweeps_entries_it_no_longer_needs(self):
        cache = self.cache()
        cache.store(self.result())
        (cache.folder / "stale.json").write_text("{}")
        (cache.folder / "abc.bin.1-2-3.tmp").write_bytes(b"interrupted write")
        cache.finish()
        self.assertEqual(sorted(p.suffix for p in cache.folder.iterdir()), ["", ".bin", ".json"])

    def test_corrupt_or_half_published_entries_are_misses(self):
        cache = self.cache()
        cache.store(self.result())
        payload = next(cache.folder.glob("*.bin"))
        payload.write_bytes(b"corrupted")
        self.assertIsNone(self.cache().lookup("Assets/a.anim", self.ref))
        next(cache.folder.glob("*.json")).unlink()  # interrupted before the record was published
        payload.write_bytes(b"scaled bundle")
        self.assertIsNone(self.cache().lookup("Assets/a.anim", self.ref))

    def test_only_recent_factor_sets_are_kept(self):
        for n in range(clip_cache.KEEP_FACTOR_SETS + 2):
            cache = self.cache(factors={111: 1.0 + n / 100})
            cache.store(self.result())
            cache.finish()
            os.utime(cache.folder / "used", (1000 + n, 1000 + n))
        self.assertEqual(len(list((self.root / "cache/104001").iterdir())), clip_cache.KEEP_FACTOR_SETS)

    def test_no_change_results_are_cached_without_a_payload(self):
        cache = self.cache()
        cache.store(self.result(data=None))
        self.assertEqual(list(cache.folder.glob("*.bin")), [])
        hit = self.cache().lookup("Assets/a.anim", self.ref)
        self.assertEqual(hit[:5], ("Assets/a.anim", [111], self.ref, ("CAB-1", 42), None))
        merged = proportions.merge_clip_results([hit], set(), changed_refs=set())
        self.assertEqual((merged["prebuilt"], merged["sequential"], len(merged["remembered"])), ({}, [], 1))

    def test_missing_clips_are_remembered_against_their_catalog_route(self):
        import sqlite3
        from ap_modding.animation_index import AnimationIndex
        db = sqlite3.connect(":memory:")
        db.executescript("CREATE TABLE pack(name,size,crc); CREATE TABLE bundle(id,src,pack,offset,size); CREATE TABLE path(path,bundle);"
                         "CREATE TABLE cab(cab,bundle);"
                         "INSERT INTO pack VALUES('ab12',100,7); INSERT INTO bundle VALUES(1,'cache','ab12.r',0,20);"
                         "INSERT INTO path VALUES('Assets/gone.anim',1);")
        loader = SimpleNamespace(catalog=SimpleNamespace(db=db))
        index = AnimationIndex(loader, "104001", [111], root=self.root / "index")
        self.assertIsNone(index.lookup("Assets/gone.anim"))
        index.remember_missing("Assets/gone.anim")
        index.save()
        again = AnimationIndex(loader, "104001", [111], root=self.root / "index")
        self.assertEqual(again.lookup("Assets/gone.anim"), set())
        db.execute("UPDATE pack SET crc=8")  # the bundle changed: look again
        self.assertIsNone(AnimationIndex(loader, "104001", [111], root=self.root / "index").lookup("Assets/gone.anim"))
        merged = proportions.merge_clip_results([("Assets/gone.anim", None, None, "unlisted", None, ()),
                                                 ("Assets/wrongtype.anim", None, None, None, None, ())], set(), set())
        self.assertEqual(merged["missing"], ["Assets/gone.anim"])  # a listed clip that failed to resolve is never indexed as missing

    def test_index_rows_are_trusted_only_while_their_cab_maps_to_the_same_bundle(self):
        import sqlite3
        from ap_modding.animation_index import AnimationIndex
        db = sqlite3.connect(":memory:")
        db.executescript("CREATE TABLE pack(name,size,crc); CREATE TABLE bundle(id,src,pack,offset,size); CREATE TABLE path(path,bundle);"
                         "CREATE TABLE cab(cab,bundle);"
                         "INSERT INTO pack VALUES('aa',100,7); INSERT INTO pack VALUES('bb',200,8);"
                         "INSERT INTO bundle VALUES(1,'cache','aa.r',0,20); INSERT INTO bundle VALUES(2,'cache','bb.r',0,30);"
                         "INSERT INTO path VALUES('Assets/a.anim',1); INSERT INTO cab VALUES('cab-x',1);")
        loader = SimpleNamespace(catalog=SimpleNamespace(db=db))
        ref = SimpleNamespace(src='cache', pack='aa.r', offset=0, size=20)
        index = AnimationIndex(loader, "104001", [111], root=self.root / "index")
        index.remember("Assets/a.anim", {111}, ref, "CAB-X", True)
        index.rows["Assets/legacy.anim"] = {**index.rows["Assets/a.anim"]}
        index.rows["Assets/legacy.anim"].pop("cab")
        index.save()
        again = lambda: AnimationIndex(loader, "104001", [111], root=self.root / "index")
        self.assertEqual(again().lookup("Assets/a.anim"), {111})
        self.assertIsNone(again().lookup("Assets/legacy.anim"))  # 1.0/1.1 rows carry no CAB proof: rescan
        db.execute("UPDATE cab SET bundle=2")  # catalog republication repoints the CAB
        self.assertIsNone(again().lookup("Assets/a.anim"))
        index = again()
        index.remember("Assets/a.anim", {111}, ref, "CAB-X", False)  # internal PPtr: the route bundle decides
        index.save()
        self.assertEqual(again().lookup("Assets/a.anim"), {111})
        self.assertTrue(again().same_resolution("Assets/a.anim", "CAB-X", False))
        self.assertFalse(again().same_resolution("Assets/a.anim", "CAB-X", True))

    def test_chosen_digest_comes_from_the_chosen_payload_and_conflicts_stop_the_build(self):
        payload = b"scaled"
        chosen = ("Assets/a.anim", [111], self.ref, ("CAB-1", 1), payload, (0, 0.0, None, None, "sha-A", ("ab12",)))
        other = ("Assets/b.anim", [111], self.ref, ("CAB-1", 2), None, (5, 1.0, None, True, "sha-A", ("ab12",)))
        digests, packs = proportions.prebuilt_inputs([chosen, other], {self.ref: payload})
        self.assertEqual((digests, packs), ({self.ref: "sha-A"}, {"ab12"}))
        changed = (*other[:5], (5, 1.0, None, True, "sha-B", ("ab12",)))
        with self.assertRaisesRegex(RuntimeError, "changed during the build"):
            proportions.prebuilt_inputs([chosen, changed], {self.ref: payload})

    def test_cached_bundle_touched_by_another_change_is_redone_in_process(self):
        hit = (*self.result()[:5], (0, 0.0, None, None, "sha", (), True))
        merged = proportions.merge_clip_results([hit], set(), changed_refs={self.ref})
        self.assertEqual((merged["prebuilt"], merged["sequential"]), ({}, ["Assets/a.anim"]))
        other = ("Assets/b.anim", [111], self.ref, ("CAB-1", 43), b"other", ())
        merged = proportions.merge_clip_results([hit, other], set(), changed_refs=set())
        self.assertEqual((merged["prebuilt"], sorted(merged["sequential"])), ({}, ["Assets/a.anim", "Assets/b.anim"]))

    def test_clip_cache_and_runtime_are_part_of_the_builder_identity(self):
        self.assertIn("clip_cache", selection.builder_modules())
        self.assertIn(sys.version, selection._runtime_identity())
        self.assertIn("UnityPy=", selection._runtime_identity())


class OriginalPathCacheTests(Temp):
    def setUp(self):
        super().setUp()
        self.game = self.root / "game"
        (self.game / "AzurPromiliaJP_Data/.res/default_package").mkdir(parents=True)
        self.install = SimpleNamespace(root=self.game)
        self.workspace = self.root / "workspace"
        patcher = patch.dict(os.environ, {"AP_STUDIO_WORKSPACE": str(self.workspace)})
        patcher.start()
        self.addCleanup(patcher.stop)
        studio_installer._ORIGINAL_MAPS.clear()
        self.target = self.game / "AzurPromiliaJP_Data/.res/default_package/aa.r"

    def journal(self, names):
        files = [{"path": f"AzurPromiliaJP_Data/.res/default_package/{n}.r", "sha256_original": "0" * 64, "sha256_new": "1" * 64} for n in names]
        index = studio_installer.backup_dir(self.install) / "index.json"
        index.parent.mkdir(parents=True, exist_ok=True)
        stat = index.stat() if index.exists() else None
        index.write_text(json.dumps({"game_root": os.path.normcase(str(self.game.resolve())), "files": files}), "utf-8")
        if stat is not None:  # same size and timestamps: only the content tells them apart
            os.utime(index, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        return studio_installer.backup_dir(self.install) / "files"

    def test_follows_journal_creation_change_and_removal_by_content(self):
        self.assertEqual(studio_installer.original_path(self.install, self.target), self.target)
        files = self.journal(["aa", "bb"])
        self.assertEqual(studio_installer.original_path(self.install, self.target), files / "0")
        self.journal(["bb", "aa"])  # same size, same mtime, different content
        self.assertEqual(studio_installer.original_path(self.install, self.target), files / "1")
        (files.parent / "index.json").unlink()  # restored or retired
        self.assertEqual(studio_installer.original_path(self.install, self.target), self.target)

    def test_invalid_journal_still_fails_every_time(self):
        index = studio_installer.backup_dir(self.install) / "index.json"
        index.parent.mkdir(parents=True)
        index.write_text(json.dumps({"game_root": "elsewhere", "files": []}), "utf-8")
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                studio_installer.original_path(self.install, self.target)

    def test_lookup_helper_is_part_of_the_builder_identity(self):
        self.assertIn("_original_map", selection.ORIGINAL_SELECTION)


class PrepareTimingTests(unittest.TestCase):
    def test_timing_line_lists_steps(self):
        import service
        timer = service.PhaseTimer()
        timer.steps = [("core", 1.25), ("tiny", 0.01)]
        line = timer.line("Prepare timing")
        self.assertIn("core 1.2s", line)
        self.assertNotIn("tiny", line)
        self.assertIn("service start-up", line)


if __name__ == "__main__":
    unittest.main()
