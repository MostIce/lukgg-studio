"""RC2 catalog and game-journal regressions."""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.environ["LUKGG_EDITOR_SOURCE"])
import preview_jobs
import service
from ap_modding import catalog, installer, launcher_api, studio_previews, studio_outfits

PACKS = {"pack": (4, 3)}
ENTRY = {"pack": "pack.r", "src": "cache", "offset": 0, "size": 4, "pack_size": 4,
         "pack_crc": 3, "container": ["model"], "cabs": ["cab"]}
BUILD_CHILD = """
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
from ap_modding import catalog
with patch.object(catalog,'current_manifest'), patch.object(catalog,'original_path'), patch.object(catalog.Manifest,'load') as m:
    m.return_value.pack_fingerprints.return_value = {'pack':(4,3)}
    catalog.build(Path(sys.argv[2]),None,Path(sys.argv[3]))
"""


class Corrections(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ["STUDIO_TEST_ROOT"])
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "catalog.sqlite"
        self.index = self.root / "index.jsonl"
        self.index.write_text(json.dumps(ENTRY), "utf-8")

    def build(self, **kwargs):
        with patch.object(catalog,"current_manifest"), patch.object(catalog,"original_path"), \
             patch.object(catalog.Manifest,"load") as manifest:
            manifest.return_value.pack_fingerprints.return_value = PACKS
            return catalog.build(self.index,None,self.db,**kwargs)

    def test_recovers_garbage_and_a_truncated_sqlite_catalog(self):
        self.build()
        truncated = self.db.read_bytes()[:650]
        for bad in (b"not a database", truncated):
            with self.subTest(header=bad[:8]):
                self.db.write_bytes(bad)
                self.assertFalse(catalog.catalog_intact(self.db))
                self.assertEqual(self.build()["bundles"],1)
                self.assertTrue(catalog.catalog_intact(self.db))
                with catalog.Catalog(self.db) as reader:
                    self.assertEqual(reader.by_path("model").size,4)
        damages = {p.read_bytes() for p in self.root.glob("catalog.sqlite.damaged-*")}
        self.assertEqual(damages,{b"not a database",truncated})

    def test_recovery_interrupted_before_publish_preserves_original_and_retries(self):
        self.db.write_bytes(b"not a database")
        with patch.object(Path,"replace",side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.build()
        self.assertEqual(self.db.read_bytes(),b"not a database")
        self.assertEqual(list(self.root.glob(".catalog-recovery-*")),[])
        self.assertEqual(self.build()["bundles"],1)

    def test_sqlite_busy_does_not_trigger_replacement(self):
        self.build()
        with closing(sqlite3.connect(self.db, isolation_level=None)) as writer:
            writer.execute("BEGIN EXCLUSIVE")
            try:
                with self.assertRaises(sqlite3.OperationalError) as error:
                    self.build()
                self.assertEqual(error.exception.sqlite_errorcode,sqlite3.SQLITE_BUSY)
            finally:
                writer.execute("ROLLBACK")
        self.assertEqual(list(self.root.glob("catalog.sqlite.damaged-*")),[])
        self.assertTrue(catalog.catalog_intact(self.db))

    def test_windows_handle_blocks_repair_without_losing_catalog_bytes(self):
        bad = b"not a database"
        self.db.write_bytes(bad)
        code = "import sys; f=open(sys.argv[1],'rb'); print('held',flush=True); sys.stdin.readline(); f.close()"
        with subprocess.Popen([sys.executable,"-c",code,str(self.db)],
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as child:
            try:
                self.assertEqual(child.stdout.readline().strip(),"held")
                with self.assertRaisesRegex(catalog.DamagedCatalog,"Windows blocked catalog replacement"):
                    self.build()
                self.assertEqual(self.db.read_bytes(),bad)
            finally:
                child.communicate("\n",timeout=15)
        self.assertTrue(any(p.read_bytes()==bad for p in self.root.glob("catalog.sqlite.damaged-*")))

    def test_cross_process_writers_preserve_only_one_damaged_original(self):
        self.db.write_bytes(b"not a database")
        command = [sys.executable,"-B","-c",BUILD_CHILD,os.environ["LUKGG_EDITOR_SOURCE"],
                   str(self.index),str(self.db)]
        with subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as first, \
             subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as second:
            for child in (first, second):
                output, errors = child.communicate(timeout=20)
                self.assertEqual(child.returncode,0,(output,errors))
        self.assertEqual(len(list(self.root.glob("catalog.sqlite.damaged-*"))),1)
        self.assertTrue(catalog.catalog_intact(self.db))

    def test_lost_watcher_pauses_until_explicit_restore_completes(self):
        workspace = self.root/"editor/workspace"
        game = SimpleNamespace(root=self.root/"game")
        relative = "AzurPromiliaJP_Data/.res/default_package/BundleFiles/example.r"
        target = game.root/relative
        target.parent.mkdir(parents=True)
        target.write_bytes(b"studio")
        waits = []
        with patch.dict(os.environ,{"AP_STUDIO_WORKSPACE":str(workspace)}), \
             patch.object(service,"EDITOR",workspace.parent), patch.object(service,"DATA",self.root/"data"), \
             patch.object(service,"install",return_value=game), \
             patch.object(service,"process_alive",return_value=False), \
             patch.object(installer,"game_running",return_value=False), \
             patch.object(installer,"process_running",return_value=False):
            backup = installer.backup_dir(game)
            (backup/"files").mkdir(parents=True)
            (backup/"files/0").write_bytes(b"original")
            sha = lambda value: hashlib.sha256(value).hexdigest()
            service.write(backup/"index.json", {"game_root":os.path.normcase(str(game.root.resolve())),
                "files":[{"path":relative,"sha256_original":sha(b"original"),"sha256_new":sha(b"studio")}]})
            service.write(service.DATA/"session.json", {"phase":"running","watcher_pid":99999})
            self.assertEqual(service.session_state()["phase"],"recovery-needed")
            def restore(_):
                self.assertEqual(target.read_bytes(),b"studio")
                self.assertEqual(waits,["recovery"])
                service.execute("restore",{})
            with patch.object(service.time,"sleep",side_effect=restore):
                with service.reference_access(game,lambda: waits.append("recovery")):
                    self.assertEqual(target.read_bytes(),b"original")
                    self.assertFalse(installer.recovery_pending(game))
                    self.assertEqual(service.session_state()["phase"],"finished")

    def test_unreadable_recovery_records_block_reference_without_being_modified(self):
        workspace = self.root/"workspace"
        game=SimpleNamespace(root=self.root/"game")
        with patch.dict(os.environ,{"AP_STUDIO_WORKSPACE":str(workspace)}), \
             patch.object(service,"EDITOR",self.root), patch.object(service,"DATA",self.root/"data"), \
             patch.object(installer,"game_running",return_value=False), \
             patch.object(installer,"process_running",return_value=False), \
             patch.object(service.time,"sleep",side_effect=RuntimeError("still waiting")):
            backup=installer.backup_dir(game)
            backup.mkdir(parents=True)
            journal=backup/"index.json"
            journal.write_text("damaged","utf-8")
            with self.assertRaisesRegex(RuntimeError,"still waiting"):
                with service.reference_access(game):
                    self.fail("Read access granted while journal is present")
            self.assertEqual(journal.read_text("utf-8"),"damaged")

    def test_status_reuses_verified_preview_without_live_catalog_when_recovery_pending(self):
        workspace=self.root/"workspace"
        game=SimpleNamespace(root=self.root/"game")
        launcher=workspace/"launcher"
        launcher.mkdir(parents=True)
        entry={"variant":"variant","id":"1"}
        for view in ("front","back"):
            file=launcher/f"{view}.png"
            file.write_bytes(view.encode())
            entry[view]=file.relative_to(workspace).as_posix()
            entry[view+"_sha256"]=hashlib.sha256(view.encode()).hexdigest()
        root=os.path.normcase(str(game.root.resolve()))
        studio_previews.atomic(launcher/"preview-gallery.json",{"identity":{"game":{"root":root}},
                                                                  "entries":{"variant":entry}})
        with patch.object(service,"ROOT",self.root), patch.object(service,"EDITOR",self.root), \
             patch.object(service,"DATA",self.root/"data"), patch.object(service,"settings",return_value={}), \
             patch.object(service,"install",return_value=game), patch.object(service,"core",return_value={"mods":[]}), \
             patch.object(installer,"game_running",return_value=False), \
             patch.object(installer,"recovery_pending",return_value=True), \
             patch.object(launcher_api,"characters",side_effect=AssertionError("live catalog read")), \
             patch.object(studio_outfits,"discover",side_effect=AssertionError("live wardrobe read")), \
             patch.object(studio_previews,"identity",side_effect=AssertionError("live manifest read")):
            result=service.status()
        self.assertEqual(result["references"]["completed"],1)
        self.assertIn("recovery is outstanding",result["message"])

    def test_watcher_retries_restore_under_lock_after_timeout(self):
        job=self.root/"job"
        job.mkdir()
        service.write(job/"native-result.json",{"phase":"running","pid":10})
        game=SimpleNamespace(root=self.root/"game")
        attempts=[]
        in_lock=False

        @contextmanager
        def foreground():
            nonlocal in_lock
            attempts.append("lock")
            if len(attempts)==1:
                raise TimeoutError("busy index")
            in_lock=True
            try:
                yield
            finally:
                in_lock=False

        def restore(_):
            self.assertTrue(in_lock)
            return [Path("resource")], []

        with patch.object(service,"DATA",self.root/"data"), patch.object(service,"install",return_value=game), \
             patch.object(service,"foreground_access",foreground), patch.object(service.os,"startfile"), \
             patch.object(service.time,"sleep"), patch.object(installer,"game_running",side_effect=[True]+[False]*50), \
             patch("game_launch.launch",return_value=10), \
             patch.object(installer,"install_mod"), patch.object(installer,"restore_mod",side_effect=restore):
            service.watch_session({"selection":{"nativeLoader":False},"folder":str(job),"prepared":{"stage":"stage"}})
            self.assertEqual(service.session_state()["phase"],"finished")
        self.assertEqual(attempts,["lock","lock"])

    def test_private_ownership_blocks_switch_to_reinstalled_official_core(self):
        local = self.root/"local"
        official = local/"luk-mods/azur-promilia-jp"
        private = self.root/"Components/LukCore"
        for folder in (official,private):
            for name in ("core/config.json","core/system/mod-folder.js","core/game-files/build-game-files.js",
                         "mods/localization/mod.json","mods/camera-fade/mod.json"):
                path=folder/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.touch()
        state=private/"data/state.json"
        service.write(state,{"files":{"live":{}}})
        with patch.object(service,"ROOT",self.root),patch.dict(os.environ,{"LOCALAPPDATA":str(local)}):
            with self.assertRaisesRegex(RuntimeError,"private LUK.GG core still records"):
                service.core_home()
            service.write(state,{"files":{}})
            self.assertEqual(service.core_home(),official)


if __name__ == "__main__":
    unittest.main()

