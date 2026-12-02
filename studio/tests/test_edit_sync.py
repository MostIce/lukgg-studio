"""1.2.1: Studio never prepares, starts or unlocks while a Blender save is still being published."""
import os, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
sys.path.insert(0, os.environ['LUKGG_EDITOR_SOURCE'])
import service
from library_items import write
from ap_modding import studio_edits


class EditSyncTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['STUDIO_TEST_ROOT'])
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.editor = self.root / 'editor'
        self.edits = self.editor / 'workspace/edits'
        self.mods = self.editor / 'workspace/mods'
        for p in (self.edits, self.mods, self.root / 'data'):
            p.mkdir(parents=True)
        self.blender = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
        self.addCleanup(lambda: (self.blender.kill(), self.blender.wait()))
        patches = [patch.object(service, 'ROOT', self.root), patch.object(service, 'EDITOR', self.editor),
                   patch.object(service, 'DATA', self.root / 'data'), patch.object(service, 'log', lambda *_: None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def saving(self, name='shal_090', journal=False):
        """What Blender has written while a save is in flight."""
        studio_edits.acquire(self.edits, name, self.blender.pid, '109002:04_cloth_090')
        txn = studio_edits.transaction(self.edits, self.mods, name)
        Path(txn['folder']).mkdir(parents=True)
        if journal:
            write(Path(txn['folder']) / 'commit.json', {**txn, 'blend_sha': 'x', 'mod': None})
        return txn

    def test_save_in_flight_is_pending_until_its_staging_is_gone(self):
        self.assertEqual(studio_edits.pending_saves(self.edits), [])
        txn = self.saving()
        self.assertEqual(studio_edits.pending_saves(self.edits), ['shal_090'])
        studio_edits.discard(txn)  # published or failed: Blender removes its staging
        self.assertEqual(studio_edits.pending_saves(self.edits), [])

    def test_staging_left_by_a_crashed_editor_never_blocks(self):
        txn = self.saving()
        self.blender.kill(); self.blender.wait()
        self.assertEqual(studio_edits.pending_saves(self.edits), [])
        service.settle_edits(timeout=0)  # finishes interrupted work, then returns
        self.assertFalse(Path(txn['folder']).exists())

    def test_interrupted_publication_of_a_dead_editor_is_recovered_not_waited_for(self):
        txn = self.saving(journal=True)
        self.blender.kill(); self.blender.wait()
        self.assertEqual(studio_edits.pending_saves(self.edits), [])
        with patch.object(service, 'SAVE_WAIT', 0):
            service.settle_edits()  # completes (here: rolls back) the orphaned journal instead of timing out
        self.assertFalse((Path(txn['folder']) / 'commit.json').exists())

    def test_a_save_that_registers_after_settling_stops_the_snapshot(self):
        with service.library_change():
            service.require_no_save()  # nothing pending: fine
        self.saving()
        with self.assertRaisesRegex(RuntimeError, 'started saving'):
            with service.library_change():
                service.require_no_save()

    def test_prepare_and_start_refuse_while_a_save_is_still_pending(self):
        self.saving()
        with patch.object(service, 'SAVE_WAIT', 0), patch.object(service, 'require_idle', lambda: None):
            for action in (lambda: service.prepare({}), lambda: service.start({})):
                with self.assertRaisesRegex(RuntimeError, 'still being saved'):
                    action()

    def test_prepare_waits_for_a_save_that_finishes(self):
        txn = self.saving()
        threading.Timer(0.6, lambda: studio_edits.discard(txn)).start()
        started = time.monotonic()
        with patch.object(service, 'SAVE_WAIT', 10):
            service.settle_edits()
        self.assertGreaterEqual(time.monotonic() - started, 0.5)
        self.assertEqual(studio_edits.pending_saves(self.edits), [])

    def test_sync_reports_success_unchanged_and_failed_saves(self):
        since = time.time() - 1
        self.assertEqual(service.edit_sync({'since': since})['kept'], [])  # successful or unchanged save
        kept = studio_edits.keep_working_copy(self.edits, 'shal_090', self.root / 'missing.blend', 'Save failed: disk full')
        self.assertIsNone(kept)  # nothing to keep: nothing reported
        work = self.edits / '.unsaved/shal_090.blend'
        work.parent.mkdir(parents=True)
        work.write_bytes(b'unsaved work')
        studio_edits.keep_working_copy(self.edits, 'shal_090', work, 'Save failed: disk full')
        result = service.edit_sync({'since': since})
        self.assertEqual(len(result['kept']), 1)
        self.assertEqual(result['cursor'], result['kept'][0]['time'])  # the UI advances only past what it read
        self.assertIn('disk full', result['message'])
        self.assertEqual(Path(result['kept'][0]['file']).read_bytes(), b'unsaved work')
        self.assertEqual(service.edit_sync({'since': time.time() + 1})['kept'], [])  # already reported

    def test_wait_gives_up_after_its_timeout_without_holding_locks(self):
        self.saving()
        ticks = iter(range(100))
        pending = studio_edits.wait_for_saves(self.edits, 3, clock=lambda: next(ticks), sleep=lambda _: None)
        self.assertEqual(pending, ['shal_090'])
        with studio_edits.publishing(self.edits, timeout=0.5):  # nobody kept the publication lock
            pass


if __name__ == '__main__':
    unittest.main()
