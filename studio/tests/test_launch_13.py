"""1.3: the game starts without LUK.GG.NativeHost.exe; native mod loading is disabled."""
import contextlib, json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
sys.path.insert(0, os.environ['LUKGG_EDITOR_SOURCE'])
import game_launch
import service
from library_items import read, write


class LaunchTests(unittest.TestCase):
    def test_standard_launch_returns_a_live_process_id(self):
        pid = game_launch.launch(Path(sys.executable), ['-c', 'import time; time.sleep(20)'], Path(tempfile.gettempdir()))
        try:
            self.assertTrue(service.process_alive(pid))
        finally:
            subprocess.run(['taskkill', '/F', '/PID', str(pid)], capture_output=True)

    def test_missing_game_executable_is_a_clear_failure(self):
        with self.assertRaisesRegex(game_launch.LaunchError, 'not found'):
            game_launch.launch(Path(tempfile.gettempdir()) / 'no-such-game.exe', [], Path(tempfile.gettempdir()))

    def test_arguments_are_the_official_launcher_parameters_only(self):
        self.assertEqual(game_launch.launch_arguments(['-start=azurpromilia_launcher']), ['-start=azurpromilia_launcher'])
        self.assertEqual(game_launch.launch_arguments(['-popupwindow']), ['-popupwindow', '-start=azurpromilia_launcher'])
        self.assertNotIn('-force-d3d11', game_launch.launch_arguments([]))
        self.assertFalse(hasattr(game_launch, 'NATIVE_LOADING'))  # Batch D: no native loader at all


class SessionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['STUDIO_TEST_ROOT'])
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.game_root = self.root / 'game'
        self.game_root.mkdir()
        (self.game_root / 'AzurPromiliaJP.exe').write_bytes(b'')
        write(self.game_root / 'game-launcher-config.json', {'params': ['-start=azurpromilia_launcher']})
        (self.root / 'data').mkdir()
        write(self.root / 'data/settings.json', {'gameDir': str(self.game_root), 'asset': ['a'], 'native': ['Old native pack'],
                                                  'nativeLoader': True, 'language': 'en', 'noFade': True, 'closeOnStart': False, 'capture': False})
        self.game = SimpleNamespace(root=self.game_root)
        self.calls = []
        self.job = self.root / 'data/sessions/job'
        self.job.mkdir(parents=True)
        from ap_modding import installer, studio_recovery
        patches = [patch.object(service, 'ROOT', self.root), patch.object(service, 'DATA', self.root / 'data'),
                   patch.object(service, 'log', lambda *_: None), patch.object(service, 'install', return_value=self.game),
                   patch.object(service, 'foreground_access', contextlib.nullcontext),
                   patch.object(service.time, 'sleep', lambda *_: None),
                   patch.object(service.os, 'startfile', side_effect=AssertionError('NativeHost must not be started')),
                   patch.object(installer, 'install_mod', lambda *a, **k: self.calls.append('applied')),
                   patch.object(installer, 'restore_mod', lambda *a, **k: self.calls.append('restored-after-failure')),
                   patch.object(installer, 'backup_dir', lambda g: self.root / 'backups'),
                   patch.object(studio_recovery, 'restore_or_retire', lambda *a, **k: self.calls.append('restored') or {'retired': None})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.assertFalse((self.root / 'LUK.GG.NativeHost.exe').exists())  # quarantined or absent: not needed

    def request(self):
        return {'selection': {**read(self.root / 'data/settings.json'), 'nativeLoader': False},
                'prepared': {'stage': str(self.root / 'stage')}, 'folder': str(self.job)}

    def phases(self):
        return read(self.root / 'data/session.json')

    def test_launch_tracks_the_game_and_restores_after_exit(self):
        from ap_modding import installer
        running = iter([True, True] + [False] * 10)
        with patch.object(game_launch, 'launch', return_value=4242) as launch, \
             patch.object(installer, 'game_running', lambda: next(running)):
            service.watch_session(self.request())
        exe, args, cwd = launch.call_args.args
        self.assertEqual((exe.name, args, cwd), ('AzurPromiliaJP.exe', ['-start=azurpromilia_launcher'], self.game_root))
        self.assertEqual(self.calls, ['applied', 'restored'])
        self.assertEqual(read(self.job / 'launch-result.json')['pid'], 4242)
        self.assertEqual(self.phases()['phase'], 'finished')

    def test_launch_failure_restores_the_applied_files(self):
        from ap_modding import installer
        with patch.object(game_launch, 'launch', side_effect=game_launch.LaunchError('cancelled at the Windows permission prompt')), \
             patch.object(installer, 'game_running', lambda: False):
            service.watch_session(self.request())
        self.assertEqual(self.calls, ['applied', 'restored-after-failure'])
        self.assertEqual(self.phases()['phase'], 'failed')
        self.assertIn('permission prompt', self.phases()['error'])

    def test_interrupted_recovery_keeps_the_journal_and_reports_it(self):
        from ap_modding import installer, studio_recovery
        def blocked(*a, **k):
            raise RuntimeError('journal entry changed')
        running = iter([True] + [False] * 20)
        with patch.object(game_launch, 'launch', return_value=7), patch.object(installer, 'game_running', lambda: next(running)), \
             patch.object(studio_recovery, 'restore_or_retire', blocked), patch.object(installer, 'process_running', lambda name: False):
            service.watch_session(self.request())
        self.assertEqual(self.calls, ['applied'])  # no second, unchecked restore
        self.assertEqual(self.phases()['phase'], 'failed')
        self.assertIn('backups', self.phases()['recovery_backup'])

    def test_a_native_session_request_is_refused_before_anything_is_applied(self):
        request = self.request()
        request['selection']['nativeLoader'] = True
        with patch.object(game_launch, 'launch') as launch:
            service.watch_session(request)
        launch.assert_not_called()
        self.assertEqual(self.calls, [])  # nothing applied to the game
        self.assertEqual(self.phases()['phase'], 'failed')

    def test_launch_without_a_process_id_is_confirmed_by_the_game_process(self):
        from ap_modding import installer
        running = iter([False, False, True] + [False] * 10)
        with patch.object(game_launch, 'launch', return_value=None), patch.object(installer, 'game_running', lambda: next(running)):
            service.watch_session(self.request())
        self.assertEqual(self.calls, ['applied', 'restored'])
        self.assertEqual(self.phases()['phase'], 'finished')

    def test_a_game_that_never_appears_is_a_failure_and_the_files_are_restored(self):
        from ap_modding import installer
        with patch.object(game_launch, 'launch', return_value=None), patch.object(installer, 'game_running', lambda: False), \
             patch.object(service, 'LAUNCH_CONFIRM', 3):
            service.watch_session(self.request())
        self.assertEqual(self.calls, ['applied', 'restored-after-failure'])
        self.assertIn('did not appear', self.phases()['error'])

    def test_files_still_held_after_exit_are_retried_then_restored(self):
        from ap_modding import installer, studio_recovery
        attempts = []
        def held(*a, **k):
            attempts.append(1)
            if len(attempts) < 3:
                raise PermissionError(32, 'The process cannot access the file because it is being used by another process')
            return {'retired': None}
        running = iter([True] + [False] * 20)
        with patch.object(game_launch, 'launch', return_value=9), patch.object(installer, 'game_running', lambda: next(running)), \
             patch.object(studio_recovery, 'restore_or_retire', held):
            service.watch_session(self.request())
        self.assertEqual((len(attempts), self.phases()['phase']), (3, 'finished'))

    def test_empty_prepare_with_saved_native_settings_never_prepares_native_files(self):
        seen = {}
        class Stop(Exception):
            pass
        def capture(value=None):
            seen.update(value or {})
            raise Stop()
        with patch.object(service, 'require_idle', lambda: None), patch.object(service, 'settle_edits', lambda: None), \
             patch.object(service, 'install', capture):
            with self.assertRaises(Stop):
                service.prepare({})
        self.assertFalse(seen['nativeLoader'])

    def test_selection_never_enables_native_loading_and_keeps_stored_choices(self):
        value = service.request_selection({'nativeLoader': True, 'native': ['Old native pack']})
        self.assertFalse(value['nativeLoader'])
        self.assertEqual(value['native'], ['Old native pack'])  # the stored list is kept, never loaded
        with patch.object(service, 'install', return_value=None), self.assertRaisesRegex(ValueError, 'Unknown LUK.GG action'):
            service.execute_action('capture-prepare', {})


if __name__ == '__main__':
    unittest.main()
