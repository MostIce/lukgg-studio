"""Windows catalog publication, reference reuse and core recovery."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
sys.path.insert(0, os.environ['LUKGG_EDITOR_SOURCE'])
import preview_jobs
import service
from ap_modding import catalog, studio_previews as previews, studio_roster, studio_source
from ap_modding.workspace_lock import locked


class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=os.environ['STUDIO_TEST_ROOT'])
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_windows_reader_blocks_rename_but_allows_transactional_publication(self):
        database = self.root / 'catalog.sqlite'
        index = self.root / 'index.jsonl'
        record = {'pack':'pack.r','src':'cache','offset':0,'size':2,
                  'container':['old'],'cabs':['cab']}
        def build(rows):
            index.write_text('\n'.join(rows), 'utf-8')
            with patch.object(catalog,'current_manifest',return_value=self.root/'manifest'), \
                 patch.object(catalog,'original_path',side_effect=lambda _install, path:path), \
                 patch.object(catalog.Manifest,'load') as manifest:
                manifest.return_value.pack_fingerprints.return_value = {'pack': (2, 3)}
                return catalog.build(index, None, database)
        build([json.dumps(record)])
        script = (
            "import sqlite3,sys;"
            "db=sqlite3.connect(sys.argv[1]);"
            "print(db.execute('SELECT path FROM path').fetchone()[0],flush=True);"
            "sys.stdin.readline();"
            "print(db.execute('SELECT path FROM path').fetchone()[0],flush=True);db.close()"
        )
        with subprocess.Popen([sys.executable,'-c',script,str(database)], text=True,
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE) as reader:
            try:
                self.assertEqual(reader.stdout.readline().strip(),'old')
                temporary = database.with_suffix('.tmp')
                temporary.write_bytes(database.read_bytes())
                with self.assertRaises(PermissionError) as failure:
                    temporary.replace(database)
                self.assertEqual(failure.exception.winerror, 5)
                record['container'] = ['new']
                self.assertEqual(build([json.dumps(record)])['bundles'], 1)
                with self.assertRaises(json.JSONDecodeError):
                    build([json.dumps({**record, 'container':['invalid']}), 'corrupt'])
                reader.stdin.write('check\n')
                reader.stdin.flush()
                self.assertEqual(reader.stdout.readline().strip(),'new')
            finally:
                if reader.poll() is None:
                    reader.kill()
        with catalog.Catalog(database) as reader:
            self.assertEqual(reader.by_path('new').size,2)
        with self.assertRaises(sqlite3.ProgrammingError):
            reader.search('%')

    def test_legacy_core_manifest_and_missing_or_corrupt_images(self):
        manifest = self.root/'manifest'
        game = {'root':'client','manifest':'manifest','manifest_sha256':'original','metadata_sha256':'metadata'}
        source = {'game':game,'recipe':{'renderer':'v1'}}
        old = {'game':{**game,'manifest_sha256':'patched'},'recipe':source['recipe']}
        entry = {'id':'1','variant':'look','skin':'shirt'}
        for view in ('front','back'):
            f = self.root/f'{view}.png'
            f.write_bytes(view.encode())
            entry[view] = f.name
            entry[view+'_sha256'] = hashlib.sha256(view.encode()).hexdigest()
        previews.atomic(self.root/'launcher/preview-gallery.json', {'identity':old,'entries':{'look':entry}})
        with patch.object(previews,'core_record',return_value={'role':'manifest','builtSha':'patched','originalSha':'original'}), \
             patch.object(previews,'current_manifest',return_value=manifest):
            self.assertEqual(list(previews.cached_entries(None,source,[entry],self.root)),['look'])
            (self.root/'front.png').write_bytes(b'wrong')
            self.assertEqual(previews.cached_entries(None,source,[entry],self.root),{})
            (self.root/'back.png').unlink()
            self.assertEqual(previews.image_entries({'look':entry}, self.root),[])

    def test_genuine_pack_change_invalidates_only_dependent_reference(self):
        game = {'root':'client','manifest':'old','manifest_sha256':'one','metadata_sha256':'metadata'}
        source = {'game':{**game,'manifest':'new','manifest_sha256':'two'},'recipe':{'renderer':'v1'}}
        old = {'game':game,'recipe':source['recipe']}
        entries = {}
        for variant in ('changed','unchanged'):
            item = {'id':'1','skin':'shirt','variant':variant,'parts':['body'],'part_assets':{'body':'body'},
                    'packs':{variant:[1,2]}}
            for view in ('front','back'):
                f = self.root/f'{variant}-{view}.png'
                f.write_bytes(view.encode())
                item[view] = f.name
                item[view+'_sha256'] = hashlib.sha256(view.encode()).hexdigest()
            entries[variant] = item
        previews.atomic(self.root/'launcher/preview-gallery.json', {'identity':old,'entries':entries})
        with patch.object(previews,'pack_fingerprints',return_value={'changed':(1,3),'unchanged':(1,2)}):
            self.assertEqual(list(previews.cached_entries(None,source,list(entries.values()),self.root)),['unchanged'])

    def test_private_core_fallback_and_localized_names_leave_ids_unchanged(self):
        private = self.root/'Components/LukCore'
        for name in ('core/config.json','core/system/mod-folder.js','core/game-files/build-game-files.js',
                     'mods/localization/mod.json','mods/no-fade/mod.json'):
            target = private/name
            target.parent.mkdir(parents=True,exist_ok=True)
            target.touch()
        translation = private/'mods/localization/translations/en.csv'
        translation.parent.mkdir(parents=True)
        translation.write_text('jp,translation\nOriginal,English\n', 'utf-8')
        roster = {'names':{'1':'Original'}, 'models':[{'id':'1','skin':'018','variant':'variant',
                  'name':'Original','outfit_name':'Untranslated','display_name':'old'}], 'unavailable':[]}
        with patch.object(service,'ROOT',self.root),patch.dict(os.environ,{'LOCALAPPDATA':str(self.root/'local')}):
            self.assertEqual(service.core_home(),private)
            with patch.dict(os.environ, {'LUKGG_CORE_HOME':str(private)}):
                row = studio_roster.localized(roster)['models'][0]
                self.assertEqual(row['display_name'],'English · Untranslated · 018')
                self.assertEqual((row['id'],row['variant']),('1','variant'))
                self.assertEqual(roster['models'][0]['name'],'Original')
            translation.parent.joinpath('../mod.json').unlink()
            with self.assertRaisesRegex(RuntimeError,'official windows-install-azuprojp-mods.bat'):  # private alpha: no private core is provisioned
                service.core_home()

    def test_library_original_is_stable_across_patch_and_restore(self):
        path = self.root/'manifest'
        path.write_bytes(b'pristine')
        core = self.root/'core'
        backup = core/'data/backups/default/manifest'
        backup.parent.mkdir(parents=True)
        backup.write_bytes(b'pristine')
        def sha(data):
            return hashlib.sha256(data).hexdigest()
        (core/'data/state.json').write_text(json.dumps({
            'gameDir':str(self.root),'files':{str(path):{'backup':'backups/default/manifest',
                'originalSha':sha(b'pristine'),'builtSha':sha(b'official')}}}), 'utf-8')
        client = SimpleNamespace(root=self.root)
        with patch.object(studio_source,'core_path',return_value=core), \
             patch.object(studio_source,'original_path',return_value=path):
            self.assertEqual(studio_source.library_original(client,path),path)
            path.write_bytes(b'official')
            self.assertEqual(studio_source.library_original(client,path),backup)
            path.write_bytes(b'pristine')
            self.assertEqual(studio_source.library_original(client,path),path)

    def test_reference_start_preserves_visible_progress_while_waiting(self):
        with patch.object(preview_jobs.subprocess,'Popen',return_value=SimpleNamespace(pid=42)):
            update = preview_jobs.start(self.root,self.root,lambda pid:False)
        self.assertEqual(update['phase'],'starting')
        self.assertNotIn('entries',update)
        self.assertNotIn('completed',update)

    def test_snapshot_recounts_missing_images(self):
        folder = self.root/'workspace/launcher'
        front, back = self.root/'front.png', self.root/'back.png'
        front.touch()
        previews.atomic(folder/'preview-job.json', {'phase':'complete','catalogReady':True,'total':1,
            'completed':1,'entries':[{'front':str(front),'back':str(back)}]})
        self.assertEqual(preview_jobs.snapshot(self.root,lambda _:True)['completed'],0)
        back.touch()
        self.assertEqual(preview_jobs.snapshot(self.root,lambda _:True)['completed'],1)

    def test_foreground_intent_interrupts_background_index_checkpoint(self):
        with patch.object(service,'EDITOR',self.root), service.foreground_access():
            with self.assertRaises(previews.ReferenceDeferred):
                service.reference_checkpoint()
        with patch.object(service,'EDITOR',self.root):
            service.reference_checkpoint()

    def test_prepare_enters_foreground_when_background_blender_is_running(self):
        workspace = self.root/'workspace'
        with patch.object(service,'EDITOR',self.root), \
             patch.object(service,'execute_action',return_value={'prepared':True}) as action, \
             preview_jobs.worker_lock(workspace) as rendering:
            self.assertTrue(rendering)
            self.assertEqual(service.execute('prepare',{}),{'prepared':True})
            action.assert_called_once_with('prepare',{})
            with service.foreground_access(), locked(workspace/'launcher/reference-resource.lock',wait=False) as free:
                self.assertFalse(free)
