"""1.1: one persistent saved character edit per character outfit, and its migration."""
import json, os, shutil, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
sys.path.insert(0, os.environ['LUKGG_EDITOR_SOURCE'])
import service
from edit_migration import Migration
from library_items import Library, read, write
from ap_modding import launcher_api, selection, studio_editor, studio_edits, studio_packages

CHIYO, SHALLE = ('104001', '06_cloth_012'), ('109002', '04_cloth_090')
CHARACTERS = [{'id': '104001', 'skin': '06_cloth_012', 'name': 'Chiyo', 'outfit_name': 'Special'},
              {'id': '104001', 'skin': '06_cloth_009', 'name': 'Chiyo', 'outfit_name': 'Pajamas'},
              {'id': '109002', 'skin': '04_cloth_090', 'name': 'Shalle', 'outfit_name': 'Special'}]
SKINS = studio_edits.skin_map(CHARACTERS)
PART = 'Assets/ResourcesAssets/Character/Part/ast_1_{}_lod0.asset'


def npz(path, payload, stamp):
    """A numpy-style .npz whose member timestamps differ between saves."""
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo('new.npy', date_time=stamp), payload)


def sleeper():
    """A live process that stands in for Blender."""
    return subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])


class Workspace(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=os.environ['STUDIO_TEST_ROOT'])
        self.root = Path(self.temp.name)
        self.editor = self.root / 'editor'
        self.edits = self.editor / 'workspace/edits'
        self.mods = self.editor / 'workspace/mods'
        for p in (self.edits, self.mods, self.root / 'data/profiles'):
            p.mkdir(parents=True)
        self.cwd = os.getcwd()
        os.chdir(self.editor)
        self.processes = []

    def tearDown(self):
        for p in self.processes:
            p.kill()
            p.wait()
        os.chdir(self.cwd)
        self.temp.cleanup()

    def blender(self):
        process = sleeper()
        self.processes.append(process)
        return process

    def saved(self, name, skin='06_cloth_012', body=b'shape-a', stamp=(2026, 11, 30, 1, 0, 0), blend=b'project', created='2026-11-30T01:00:00', kind=None):
        folder = self.mods / name
        folder.mkdir()
        mod = {'format': 4, 'name': name, 'created': created, 'source_blend': str(self.edits / f'{name}.blend'),
               'parts': [PART.format(skin)], 'sliders': {'hips': 0.5}, 'edits': [{'action': 'shape', 'file': 'body.npz'}]}
        if kind:
            mod = {'format': 4, 'kind': kind, 'name': name, 'parts': mod['parts'], 'edits': [], 'outfit_swaps': [{'id': '107003'}]}
        else:
            npz(folder / 'body.npz', body, stamp)
        write(folder / 'mod.json', mod)
        if blend is not None and not kind:
            (self.edits / f'{name}.blend').write_bytes(blend)
        return folder

    def stage(self, name, body=b'shape-a', stamp=(2026, 11, 30, 2, 0, 0), blend=b'project v2', created='2026-11-30T02:00:00', sliders=None):
        """What Blender's save writes before commit: a fresh transaction."""
        txn = studio_edits.transaction(self.edits, self.mods, name)
        Path(txn['folder']).mkdir(parents=True)
        Path(txn['blend']).write_bytes(blend)
        Path(txn['mod']).mkdir()
        npz(Path(txn['mod']) / 'body.npz', body, stamp)
        write(Path(txn['mod']) / 'mod.json', {'format': 4, 'name': name, 'created': created, 'source_blend': str(self.edits / f'{name}.blend'),
                                              'parts': [PART.format('06_cloth_012')], 'sliders': sliders or {'hips': 0.5},
                                              'edits': [{'action': 'shape', 'file': 'body.npz'}]})
        return txn

    def rev(self, name='minamoto_chiyo_012'):
        return studio_edits.revision(self.edits, self.mods, name)

    def tree(self, folder):
        return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(Path(folder).rglob('*')) if p.is_file()}


class PersistentEditTests(Workspace):
    def test_outfit_without_edit_opens_new_and_existing_edit_is_reopened(self):
        new = studio_edits.plan(self.edits, self.mods, *CHIYO, 'minamoto_chiyo_012', SKINS)
        self.assertEqual((new['state'], new['name']), ('new', 'minamoto_chiyo_012'))
        self.saved('minamoto_chiyo_012_2')  # a legacy name is still the outfit's one edit
        again = studio_edits.plan(self.edits, self.mods, *CHIYO, 'minamoto_chiyo_012', SKINS)
        self.assertEqual((again['state'], again['name']), ('saved', 'minamoto_chiyo_012_2'))
        self.assertEqual(Path(again['blend']), self.edits / 'minamoto_chiyo_012_2.blend')

    def test_different_outfits_of_one_character_stay_independent(self):
        self.saved('minamoto_chiyo_012')
        other = studio_edits.plan(self.edits, self.mods, '104001', '06_cloth_009', 'minamoto_chiyo_009', SKINS)
        self.assertEqual((other['state'], other['name']), ('new', 'minamoto_chiyo_009'))
        self.assertEqual(studio_edits.inventory(self.edits, self.mods, SKINS), {'104001:06_cloth_012': ['minamoto_chiyo_012']})

    def test_outfit_swaps_and_unknown_parts_are_not_character_edits(self):
        self.saved('Abby_as_Chiyo', kind='character-swap')
        self.assertEqual(studio_edits.inventory(self.edits, self.mods, SKINS), {})
        self.assertIsNone(studio_edits.mod_identity({'parts': ['x_99_cloth_999_lod0']}, SKINS))
        self.assertIsNone(studio_edits.skin_map([{'id': '1', 'skin': 's'}, {'id': '2', 'skin': 's'}])['s'])

    def open(self, process):
        base = self.editor / 'workspace/characters/Chiyo (104001)/minamoto_chiyo_06_cloth_012.blend'
        if not base.exists():
            base.parent.mkdir(parents=True)
            base.write_bytes(b'original game model')
        listed = {**CHARACTERS[0], 'file': str(base), 'editable': True, 'model_id': '104001', 'variant': 'pre_1_06_104001_p1'}
        launched = []
        with patch.object(launcher_api, 'characters', return_value={'characters': [listed, *CHARACTERS[1:]]}), \
             patch('ap_modding.library.find_blender', return_value=Path('blender.exe')), \
             patch.object(studio_editor.subprocess, 'Popen', side_effect=lambda cmd, **kw: launched.append(cmd) or process):
            result = studio_editor.open_outfit(None, *CHIYO, log=lambda *_: None)
        return result, launched

    def test_editor_launch_reopens_saved_project_with_revision_and_reservation(self):
        self.saved('minamoto_chiyo_012', blend=b'saved geometry and sliders')
        first = self.blender()
        result, launched = self.open(first)
        self.assertEqual(result['state'], 'saved')
        self.assertEqual((self.edits / '.unsaved/minamoto_chiyo_012.blend').read_bytes(), b'saved geometry and sliders')
        command = launched[0]
        self.assertEqual(command[command.index('--name') + 1], 'minamoto_chiyo_012')
        self.assertEqual(command[command.index('--base-revision') + 1], self.rev())
        self.assertEqual(studio_edits.lock_holder(self.edits, 'minamoto_chiyo_012'), first.pid)
        self.assertEqual(studio_edits.identity_holder(self.edits, '104001:06_cloth_012'), 'minamoto_chiyo_012')
        with self.assertRaises(studio_edits.EditLocked):  # a second window is refused
            self.open(self.blender())
        self.assertEqual(sorted(p.name for p in self.edits.glob('*.blend')), ['minamoto_chiyo_012.blend'])

    def test_new_outfit_is_reserved_before_its_first_save_and_divergent_working_copy_is_kept(self):
        work = self.edits / '.unsaved/minamoto_chiyo_012.blend'
        work.parent.mkdir(parents=True)
        work.write_bytes(b'work from a crashed session')
        blender = self.blender()
        result, _ = self.open(blender)
        self.assertEqual(result['state'], 'new')
        kept = list((self.edits / '.unsaved-kept').glob('minamoto_chiyo_012-*.blend'))
        self.assertEqual([k.read_bytes() for k in kept], [b'work from a crashed session'])
        # Migration must not archive the live working copy of an outfit that has no saved edit yet.
        Migration(self.root, self.editor).run(SKINS, log=lambda *_: None)
        self.assertTrue(work.is_file())
        self.assertEqual(studio_edits.identity_holder(self.edits, '104001:06_cloth_012'), 'minamoto_chiyo_012')

    def test_save_round_trip_keeps_one_identity_and_repeated_saves_do_not_duplicate(self):
        self.saved('minamoto_chiyo_012')
        blender = self.blender()
        studio_edits.acquire(self.edits, 'minamoto_chiyo_012', blender.pid, '104001:06_cloth_012')
        rev = self.rev()
        for n, body in enumerate((b'shape-b', b'shape-c')):
            txn = self.stage('minamoto_chiyo_012', body=body, blend=b'project %d' % n, sliders={'hips': 0.7 + n})
            result = studio_edits.commit(self.edits, self.mods, txn, rev, pid=blender.pid)
            self.assertTrue(result['build_changed'])
            rev = result['revision']
        self.assertEqual(read(self.mods / 'minamoto_chiyo_012/mod.json')['sliders'], {'hips': 1.7})
        self.assertEqual((self.edits / 'minamoto_chiyo_012.blend').read_bytes(), b'project 1')
        self.assertEqual([p.name for p in selection.list_mods(self.mods)], ['minamoto_chiyo_012'])
        self.assertEqual(sorted(p.name for p in self.edits.glob('*.blend')), ['minamoto_chiyo_012.blend'])
        self.assertEqual([p.name for p in (self.edits / '.saving').iterdir()], ['publish.lock'])
        self.assertEqual([p.name for p in self.mods.iterdir()], ['minamoto_chiyo_012'])

    def test_unchanged_save_keeps_export_bytes_so_build_caches_stay_valid(self):
        folder = self.saved('minamoto_chiyo_012')
        before = self.tree(folder)
        txn = self.stage('minamoto_chiyo_012', body=b'shape-a', stamp=(2026, 12, 1, 9, 9, 9), created='2026-12-01T09:09:09')
        result = studio_edits.commit(self.edits, self.mods, txn, self.rev())
        self.assertFalse(result['build_changed'])
        self.assertEqual(self.tree(folder), before)
        self.assertEqual((self.edits / 'minamoto_chiyo_012.blend').read_bytes(), b'project v2')  # the project is still saved

    def test_tiny_real_geometry_changes_are_never_treated_as_unchanged(self):
        import io, numpy as np
        def arrays(folder, value):
            buf = io.BytesIO()
            np.savez_compressed(buf, orig=np.zeros((4, 3), np.float32), new=np.full((4, 3), value, np.float32))
            (folder / 'body.npz').write_bytes(buf.getvalue())
        folder = self.saved('minamoto_chiyo_012')
        arrays(folder, 2.0e-6)
        for value, changed in ((2.0e-6, False), (2.5e-6, True)):
            txn = self.stage('minamoto_chiyo_012')
            arrays(Path(txn['mod']), value)
            self.assertEqual(studio_edits.commit(self.edits, self.mods, txn, self.rev())['build_changed'], changed)

    def test_conflicting_or_foreign_saves_keep_the_previous_edit(self):
        folder = self.saved('minamoto_chiyo_012')
        before, blend = self.tree(folder), (self.edits / 'minamoto_chiyo_012.blend').read_bytes()
        with self.assertRaises(studio_edits.EditConflict):
            studio_edits.commit(self.edits, self.mods, self.stage('minamoto_chiyo_012', body=b'other'), 'revision-from-before-an-import')
        with self.assertRaises(studio_edits.EditConflict):  # an editor opened outside Studio has no base revision
            studio_edits.commit(self.edits, self.mods, self.stage('minamoto_chiyo_012', body=b'other'), '')
        holder = self.blender()
        studio_edits.acquire(self.edits, 'minamoto_chiyo_012', holder.pid)
        with self.assertRaises(studio_edits.EditLocked):
            studio_edits.commit(self.edits, self.mods, self.stage('minamoto_chiyo_012', body=b'other'), self.rev(), pid=holder.pid + 1)
        self.assertEqual(self.tree(folder), before)
        self.assertEqual((self.edits / 'minamoto_chiyo_012.blend').read_bytes(), blend)
        self.assertEqual([p.name for p in self.mods.iterdir()], ['minamoto_chiyo_012'])

    def test_save_waits_for_prepare_and_reports_instead_of_publishing(self):
        folder = self.saved('minamoto_chiyo_012')
        before = self.tree(folder)
        txn = self.stage('minamoto_chiyo_012', body=b'during prepare')
        locker = subprocess.Popen([sys.executable, '-c', 'import sys,time;sys.path.insert(0,sys.argv[1]);'
                                   'from ap_modding.workspace_lock import locked\n'
                                   'with locked(__import__("pathlib").Path(sys.argv[2])):\n print("held",flush=True);time.sleep(30)',
                                   os.environ['LUKGG_EDITOR_SOURCE'], str(self.edits / '.saving/publish.lock')], stdout=subprocess.PIPE, text=True)
        self.processes.append(locker)
        self.assertEqual(locker.stdout.readline().strip(), 'held')
        with self.assertRaisesRegex(studio_edits.EditError, 'preparing'):
            studio_edits.commit(self.edits, self.mods, txn, self.rev(), timeout=0.5)
        self.assertEqual(self.tree(folder), before)
        self.assertFalse(Path(txn['mod']).exists())

    def test_stale_reservation_of_an_exited_editor_does_not_block(self):
        write(self.edits / '.locks/minamoto_chiyo_012.json', {'pid': 2 ** 31 - 7, 'started': 1, 'identity': '104001:06_cloth_012'})
        self.assertIsNone(studio_edits.lock_holder(self.edits, 'minamoto_chiyo_012'))
        self.assertIsNone(studio_edits.identity_holder(self.edits, '104001:06_cloth_012'))
        studio_edits.require_unlocked(self.edits, 'minamoto_chiyo_012')

    def interrupt(self, txn, journal_only=False):
        """Journal a commit by hand, as if Blender stopped right after writing it."""
        journal = {**txn, 'blend_sha': studio_edits._sha(txn['blend']), 'mod_sha': studio_edits._sha(Path(txn['mod']) / 'mod.json'),
                   'keep_previous_export': False}
        write(Path(txn['folder']) / 'commit.json', journal)
        return journal

    def test_interrupted_save_is_completed_with_project_and_export_together(self):
        folder = self.saved('minamoto_chiyo_012')
        txn = self.stage('minamoto_chiyo_012', body=b'shape-new', blend=b'project new')
        self.interrupt(txn)
        os.replace(folder, self.mods / f"minamoto_chiyo_012.{txn['tx']}.old")  # stopped after moving the old export aside
        self.assertEqual([p.name for p in selection.list_mods(self.mods)], [])  # half-states are never listed
        self.assertEqual(studio_edits.finish_pending(self.edits, self.mods), ['minamoto_chiyo_012: published'])
        self.assertEqual(read(folder / 'mod.json')['created'], '2026-11-30T02:00:00')
        self.assertEqual((self.edits / 'minamoto_chiyo_012.blend').read_bytes(), b'project new')
        self.assertEqual([p.name for p in self.mods.iterdir()], ['minamoto_chiyo_012'])

    def test_interrupted_save_with_a_lost_staged_file_restores_both_previous_files(self):
        folder = self.saved('minamoto_chiyo_012')
        before, blend = self.tree(folder), (self.edits / 'minamoto_chiyo_012.blend').read_bytes()
        txn = self.stage('minamoto_chiyo_012', body=b'shape-new', blend=b'project new')
        self.interrupt(txn)
        os.replace(folder, self.mods / f"minamoto_chiyo_012.{txn['tx']}.old")
        os.replace(txn['mod'], folder)  # the new export was published ...
        Path(txn['blend']).unlink()  # ... but the staged project is gone
        self.assertEqual(studio_edits.finish_pending(self.edits, self.mods), ['minamoto_chiyo_012: rolled-back'])
        self.assertEqual(self.tree(folder), before)
        self.assertEqual((self.edits / 'minamoto_chiyo_012.blend').read_bytes(), blend)

    def test_retry_after_a_failed_save_never_reuses_the_earlier_staging(self):
        self.saved('minamoto_chiyo_012')
        first, second = self.stage('minamoto_chiyo_012', body=b'one'), self.stage('minamoto_chiyo_012', body=b'two')
        self.assertNotEqual(first['mod'], second['mod'])
        studio_edits.discard(first)
        studio_edits.commit(self.edits, self.mods, second, self.rev())
        with zipfile.ZipFile(self.mods / 'minamoto_chiyo_012/body.npz') as z:
            self.assertEqual(z.read('new.npy'), b'two')
        self.assertFalse(Path(first['mod']).exists())

    def test_replacing_an_imported_edit_keeps_its_export(self):
        folder = self.saved('minamoto_chiyo_012', blend=None)  # imported: no project
        imported = self.tree(folder)
        txn = self.stage('minamoto_chiyo_012', body=b'made in blender')
        studio_edits.commit(self.edits, self.mods, txn, self.rev())
        kept = list((self.edits / '.replaced').iterdir())
        self.assertEqual([self.tree(k) for k in kept], [imported])


class ServiceEditTests(Workspace):
    def run_service(self, action, request):
        with patch.object(service, 'ROOT', self.root), patch.object(service, 'EDITOR', self.editor), \
             patch.object(service, 'DATA', self.root / 'data'), patch.object(service, 'edit_skins', return_value=SKINS), \
             patch.object(service, 'install', return_value=None), patch.object(service, 'log', lambda *_: None):
            return service.execute_action(action, request)

    def package(self, name='imported'):
        source = self.root / 'src'
        source.mkdir()
        npz(source / 'body.npz', b'imported shape', (2026, 1, 1, 0, 0, 0))
        write(source / 'mod.json', {'format': 4, 'name': name, 'parts': [PART.format('06_cloth_012')],
                                    'sliders': {}, 'edits': [{'action': 'shape', 'file': 'body.npz', 'part': 'p', 'mesh': 'm'}]})
        out = self.root / 'edit.azmod'
        with patch.object(studio_packages, 'validate_mod', return_value=(read(source / 'mod.json'), ['mod.json', 'body.npz'])):
            studio_packages.export_package(source, out)
        return out

    def validating(self):
        return patch.object(studio_packages, 'validate_mod', side_effect=lambda f: (read(Path(f) / 'mod.json'), ['mod.json', 'body.npz']))

    def test_reset_requires_confirmation_and_archives_project(self):
        self.saved('minamoto_chiyo_012')
        write(self.root / 'data/settings.json', {'asset': ['minamoto_chiyo_012', 'Other'], 'native': []})
        self.assertIn('confirm', self.run_service('edit-reset', {'id': CHIYO[0], 'skin': CHIYO[1]}))
        self.assertTrue((self.mods / 'minamoto_chiyo_012').is_dir())
        self.run_service('edit-reset', {'id': CHIYO[0], 'skin': CHIYO[1], 'confirmed': True})
        self.assertEqual(studio_edits.plan(self.edits, self.mods, *CHIYO, 'minamoto_chiyo_012', SKINS)['state'], 'new')
        self.assertEqual(read(self.root / 'data/settings.json')['asset'], ['Other'])

    def test_interrupted_removal_finishes_its_selection_update(self):
        self.saved('minamoto_chiyo_012')
        write(self.root / 'data/settings.json', {'asset': ['minamoto_chiyo_012'], 'native': []})
        write(self.root / 'data/profiles/p.json', {'asset': ['minamoto_chiyo_012', 'Other'], 'native': []})
        library = Library(self.root, self.editor)
        with patch.object(Library, '_move_file', side_effect=OSError('simulated power loss')):
            with self.assertRaises(OSError):
                library.remove('asset', 'minamoto_chiyo_012')
        self.assertEqual(library.recover(), ['minamoto_chiyo_012'])
        self.assertEqual(read(self.root / 'data/settings.json')['asset'], [])
        self.assertEqual(read(self.root / 'data/profiles/p.json')['asset'], ['Other'])
        self.assertFalse((self.edits / 'minamoto_chiyo_012.blend').exists())

    def test_removed_entries_endpoints_are_gone_and_removal_needs_confirmation(self):
        for action in ('library-removed', 'library-restore'):
            with self.assertRaisesRegex(ValueError, 'Unknown'):
                self.run_service(action, {'id': 'x'})
        self.saved('Swap', kind='outfit-swap')
        self.assertIn('outfit replacement', self.run_service('library-remove', {'kind': 'asset', 'name': 'Swap'})['confirm'])
        self.assertTrue((self.mods / 'Swap').is_dir())

    def test_package_import_export_and_native_checks_are_removed(self):
        # Batch D: no user-facing .azmod import/export or native shape export any more
        for action in ('asset-import', 'asset-export', 'native-shape-check', 'native-shape-export'):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, 'Unknown'):
                self.run_service(action, {'name': 'x', 'file': str(self.root / 'x.azmod')})

    def test_disabling_in_play_does_not_delete_the_edit(self):
        self.saved('minamoto_chiyo_012')
        write(self.root / 'data/settings.json', {'asset': [], 'native': []})
        Migration(self.root, self.editor).run(SKINS, log=lambda *_: None)
        self.assertEqual(studio_edits.plan(self.edits, self.mods, *CHIYO, 'minamoto_chiyo_012', SKINS)['state'], 'saved')


class MigrationTests(Workspace):
    def migrate(self, choices=None):
        return Migration(self.root, self.editor).run(SKINS, choices, log=lambda *_: None)

    def live_like(self):
        """The shape of this PC's 1.0 data: duplicates, orphan projects, swaps and removed entries."""
        self.saved('minamoto_chiyo_012', body=b'old chiyo')
        self.saved('minamoto_chiyo_012_2', body=b'new chiyo')
        self.saved('shal_090_2', skin='04_cloth_090')
        (self.edits / 'shal_090.blend').write_bytes(b'removed shalle project')
        (self.edits / '.unsaved').mkdir()
        (self.edits / '.unsaved/shal_090.blend').write_bytes(b'scratch')
        self.saved('Shalle_outfit_018_to_090', kind='outfit-swap')
        legacy = self.root / 'data/removed/20261129T233836Z-2d8b408f48'
        (legacy / 'item').mkdir(parents=True)
        write(legacy / 'record.json', {'id': legacy.name, 'name': 'shal_090', 'kind': 'asset'})
        (legacy / 'item/mod.json').write_text('{}')
        (self.root / 'data/native-mods/N').mkdir(parents=True)
        write(self.root / 'data/settings.json', {'asset': ['Shalle_outfit_018_to_090', 'minamoto_chiyo_012_2', 'shal_090_2'], 'native': ['N']})
        write(self.root / 'data/profiles/test1.json', {'asset': ['Shalle_outfit_018_to_090'], 'native': []})
        return legacy

    def test_unambiguous_duplicates_and_orphans_are_archived_once(self):
        legacy = self.live_like()
        legacy_before = self.tree(legacy)
        settings = (self.root / 'data/settings.json').read_bytes()
        state = self.migrate()
        self.assertTrue(state['complete'])
        self.assertEqual(sorted(p.name for p in selection.list_mods(self.mods)), sorted(['Shalle_outfit_018_to_090', 'minamoto_chiyo_012_2', 'shal_090_2']))
        self.assertEqual(sorted(p.name for p in self.edits.glob('*.blend')), ['minamoto_chiyo_012_2.blend', 'shal_090_2.blend'])
        self.assertEqual((self.root / 'data/settings.json').read_bytes(), settings)  # nothing needed remapping
        self.assertEqual(self.tree(legacy), legacy_before)  # earlier removed entries stay as recovery evidence
        self.assertTrue((self.root / 'data/native-mods/N').is_dir())
        records = sorted((read(p)['name'], p.parent) for p in (self.root / 'data/removed').glob('*/record.json') if p.parent != legacy)
        self.assertEqual([r[0] for r in records], ['minamoto_chiyo_012', 'shal_090', 'shal_090'])
        chiyo = records[0][1]
        self.assertEqual((chiyo / 'projects/minamoto_chiyo_012.blend').read_bytes(), b'project')
        self.assertTrue((chiyo / 'item/body.npz').is_file())
        snapshot = {p: p.stat().st_mtime_ns for p in self.root.rglob('*') if p.is_file() and 'edit-migration.json' not in p.name and 'publish.lock' not in p.name}
        self.assertTrue(self.migrate()['complete'])  # idempotent
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.root.rglob('*') if p.is_file() and 'edit-migration.json' not in p.name and 'publish.lock' not in p.name}, snapshot)

    def test_parked_choice_counts_and_is_remapped(self):
        # Batch D (Codex review): a duplicate parked under a switched-off character is a selection too
        self.saved('minamoto_chiyo_012', body=b'a')
        self.saved('minamoto_chiyo_012_2', body=b'b')
        write(self.root / 'data/settings.json', {'asset': [], 'assetOff': ['minamoto_chiyo_012_2'], 'charactersOff': ['104001'], 'native': []})
        write(self.root / 'data/profiles/old.json', {'asset': ['minamoto_chiyo_012'], 'native': []})
        state = self.migrate()
        self.assertFalse(state['complete'])  # two different selected duplicates: the user decides
        state = self.migrate({'104001:06_cloth_012': 'minamoto_chiyo_012'})
        self.assertTrue(state['complete'])
        saved = read(self.root / 'data/settings.json')
        self.assertEqual((saved['asset'], saved['assetOff']), ([], ['minamoto_chiyo_012']))

    def test_ambiguous_duplicates_wait_for_the_users_choice_then_remap_profiles(self):
        self.saved('minamoto_chiyo_012', body=b'a')
        self.saved('minamoto_chiyo_012_2', body=b'b')
        write(self.root / 'data/settings.json', {'asset': ['minamoto_chiyo_012_2'], 'native': []})
        write(self.root / 'data/profiles/test2.json', {'asset': ['minamoto_chiyo_012', 'Other'], 'native': []})
        state = self.migrate()
        self.assertFalse(state['complete'])
        self.assertEqual([o['name'] for o in state['pending'][0]['options']], ['minamoto_chiyo_012', 'minamoto_chiyo_012_2'])
        self.assertEqual(len(selection.list_mods(self.mods)), 2)  # nothing chosen by suffix, time or order
        with self.assertRaises(studio_edits.EditError):
            studio_edits.plan(self.edits, self.mods, *CHIYO, 'minamoto_chiyo_012', SKINS)
        state = self.migrate({'104001:06_cloth_012': 'minamoto_chiyo_012'})
        self.assertTrue(state['complete'])
        self.assertEqual(state['remap'], {'minamoto_chiyo_012_2': 'minamoto_chiyo_012'})
        self.assertEqual([p.name for p in selection.list_mods(self.mods)], ['minamoto_chiyo_012'])
        self.assertEqual(read(self.root / 'data/settings.json')['asset'], ['minamoto_chiyo_012'])
        self.assertEqual(read(self.root / 'data/profiles/test2.json')['asset'], ['minamoto_chiyo_012', 'Other'])

    def test_unselected_duplicates_and_unreadable_profiles_are_ambiguous(self):
        self.saved('shal_090', skin='04_cloth_090')
        self.saved('shal_090_2', skin='04_cloth_090')
        write(self.root / 'data/settings.json', {'asset': [], 'native': []})
        self.assertEqual(self.migrate()['pending'][0]['identity'], '109002:04_cloth_090')
        write(self.root / 'data/settings.json', {'asset': ['shal_090_2'], 'native': []})
        (self.root / 'data/profiles/broken.json').write_text('{not json')
        state = self.migrate()
        self.assertEqual(state['pending'][0]['identity'], '109002:04_cloth_090')
        self.assertEqual((self.root / 'data/profiles/broken.json').read_text(), '{not json')

    def test_interrupted_migration_resumes_and_revert_restores_pre_migration_layout(self):
        self.live_like()
        write(self.root / 'data/settings.json', {'asset': ['minamoto_chiyo_012'], 'native': []})
        before = {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        original = Library._move_file

        def crash_once(library, source, target):
            if 'shal_090.blend' in str(source) and not getattr(crash_once, 'done', False):
                crash_once.done = True
                raise OSError('simulated power loss')
            return original(library, source, target)

        with patch.object(Library, '_move_file', crash_once):
            with self.assertRaises(OSError):
                self.migrate()
            state = self.migrate()
        self.assertTrue(state['complete'])
        self.assertEqual(sorted(p.name for p in selection.list_mods(self.mods)), sorted(['Shalle_outfit_018_to_090', 'minamoto_chiyo_012', 'shal_090_2']))
        self.assertEqual(len(list((self.root / 'data/edit-migration').glob('*/done'))), 1)
        result = Migration(self.root, self.editor).revert(log=lambda *_: None)
        self.assertEqual(result['kept'], [])
        after = {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        restored = {k: v for k, v in after.items() if k in before or not k.startswith(('data/edit-migration', 'data/removed/', 'editor/workspace/edits/.saving'))}
        self.assertEqual(restored, before)

    def test_revert_keeps_archived_pairs_whose_names_were_reused(self):
        self.saved('minamoto_chiyo_012', body=b'a')
        self.saved('minamoto_chiyo_012_2', body=b'b')
        write(self.root / 'data/settings.json', {'asset': ['minamoto_chiyo_012_2'], 'native': []})
        self.migrate()
        (self.edits / 'minamoto_chiyo_012.blend').write_bytes(b'a new project reusing the name')
        result = Migration(self.root, self.editor).revert(log=lambda *_: None)
        self.assertEqual(len(result['kept']), 1)
        self.assertEqual((self.edits / 'minamoto_chiyo_012.blend').read_bytes(), b'a new project reusing the name')
        self.assertFalse((self.mods / 'minamoto_chiyo_012').exists())  # the export stays with its project in the archive


if __name__ == '__main__':
    unittest.main()
