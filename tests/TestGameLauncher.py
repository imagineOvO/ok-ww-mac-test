import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import psutil

from src import game_launcher


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeTask:
    def __init__(self, hwnds, *, error=None, clock=None, step_s=1.0):
        self.hwnds = list(hwnds)
        self.clock = clock or FakeClock()
        self.executor = Mock()
        self.executor.exit_event.wait.side_effect = lambda s: self.clock.advance(step_s)
        self.executor.device_manager.get_preferred_device.return_value = {
            'device': 'windows',
            'full_path': '/Applications/WutheringWaves.app',
            'connected': False,
        }
        self.executor.device_manager.get_exe_path.return_value = '/Applications/WutheringWaves.app'
        win = Mock()
        win.capture_target_signature = (self.hwnds[0],) if self.hwnds else (0,)

        def update_size():
            hwnd = self.hwnds.pop(0) if len(self.hwnds) > 1 else self.hwnds[0]
            win.capture_target_signature = (hwnd,)

        win.do_update_window_size.side_effect = update_size
        self.executor.device_manager.hwnd_window = win
        self._app = SimpleNamespace(start_controller=Mock())
        self._app.start_controller.check_device_error.return_value = error
        self._app.start_controller.start_device.return_value = True

    def exit_is_set(self):
        return False


class TestGameLauncherMacOS(unittest.TestCase):

    def test_game_pids_matches_app_bundle_exact_exe_and_access_denied(self):
        p_bundle = Mock(pid=101, info={'name': 'Client-Mac-Shipping'})
        p_bundle.exe.return_value = '/Applications/WutheringWaves.app/Contents/MacOS/Client-Mac-Shipping'

        p_other = Mock(pid=102, info={'name': 'Safari'})
        p_other.exe.return_value = '/Applications/Safari.app/Contents/MacOS/Safari'

        p_denied = Mock(pid=103, info={'name': 'Client-Mac-Shipping'})
        p_denied.exe.side_effect = psutil.AccessDenied(103)

        p_gone = Mock(pid=104, info={'name': 'Client-Mac-Shipping'})
        p_gone.exe.side_effect = psutil.NoSuchProcess(104)

        with patch('src.game_launcher.psutil.process_iter', return_value=[p_bundle, p_other, p_denied, p_gone]):
            pids = game_launcher._game_pids(
                ['/Applications/WutheringWaves.app', '/Applications/WutheringWaves.app/Contents/MacOS/Client-Mac-Shipping']
            )
        self.assertEqual(pids, {101, 103})

    def test_wait_for_update_restart_reuses_new_hwnd(self):
        task = FakeTask([42, 0, 99])
        with patch('src.game_launcher._game_pids', return_value=set()):
            self.assertTrue(game_launcher.wait_for_update_restart(task, 42))
        task._app.start_controller.start_device.assert_not_called()
        task._app.start_controller.resize_to_requested_size.assert_called_once()

    def test_wait_for_update_restart_waits_while_process_alive(self):
        clock = FakeClock()
        task = FakeTask([0, 0, 77], clock=clock, step_s=game_launcher.RESTART_GRACE + 10)
        with patch('src.game_launcher.time.monotonic', side_effect=clock.monotonic), \
                patch('src.game_launcher._game_pids', side_effect=[{555}, {555}, set()]):
            self.assertTrue(game_launcher.wait_for_update_restart(task, 42))
        task._app.start_controller.start_device.assert_not_called()

    def test_wait_for_update_restart_launches_once_after_grace_when_absent(self):
        clock = FakeClock()
        task = FakeTask([0], clock=clock, step_s=game_launcher.RESTART_GRACE + 5)
        with patch('src.game_launcher.time.monotonic', side_effect=clock.monotonic), \
                patch('src.game_launcher._game_pids', return_value=set()):
            self.assertTrue(game_launcher.wait_for_update_restart(task, 42))
        task._app.start_controller.start_device.assert_called_once()

    def test_wait_for_update_restart_cancels_cleanly_on_disabled_executor(self):
        task = FakeTask([0])
        task.executor.check_enabled.side_effect = RuntimeError('stopped')
        with patch('src.game_launcher._game_pids', return_value=set()):
            with self.assertRaisesRegex(RuntimeError, 'stopped'):
                game_launcher.wait_for_update_restart(task, 42)
        task._app.start_controller.start_device.assert_not_called()


if __name__ == '__main__':
    unittest.main()
