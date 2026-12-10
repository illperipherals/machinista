import copy
from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.battery_hud import snapshot, reserve, header_fit, mono
from app.model import Application


def reading(**extra):
    return dict(ok=True, voltage_v=12.0, current_a=-0.4, battery_power_w=-4.8,
                state='discharging', battery_alert='normal', shutdown_state='armed',
                session_discharged_wh=1, session_charged_wh=0, **extra)


class HUDTests(unittest.TestCase):
    def test_header_reservation_is_scoped_and_no_files_in_render(self):
        self.assertEqual(header_fit(4, 16, 128, None), (4, None, None))
        with reserve({}):
            x, width, _ = header_fit(4, 16, 128, 120)
            self.assertLessEqual(x + width, 113)
            self.assertEqual(header_fit(4, 48, 128, 120), (4, 120, None))
        self.assertEqual(header_fit(4, 16, 128, None), (4, None, None))
        with patch.object(Path, 'open', side_effect=AssertionError('render I/O')):
            result = mono(bytes([1]) * 8192, dict(level=2, state='discharging'))
        self.assertEqual(len(result), 8192)
        self.assertEqual(result[:14*128], bytes([1])*(14*128))
        self.assertEqual(result[23*128:], bytes([1])*(41*128))

    def test_unknown_and_four_segment_voltage_estimate(self):
        app = SimpleNamespace(system_stats={})
        self.assertIsNone(snapshot(app))
        for volts, expected in ((10, 0), (11.58, 2), (12.36, 4), (13, 4)):
            app.system_stats['ups'] = reading()
            app.system_stats['ups']['voltage_v'] = volts
            self.assertEqual(snapshot(app)['level'], expected)
        app.system_stats['ups'] = dict(ok=False)
        self.assertIsNone(snapshot(app)['level'])
        pixels = bytes([1]) * 8192
        unknown = mono(pixels, snapshot(app))
        self.assertNotEqual(unknown, mono(pixels, dict(level=0, state='idle')))

    def test_representative_controller_pages_and_unchanged_controls(self):
        from app.ni_display import frame
        from app.live_display import live_state, live_frame
        from app.mk2_display import Mk2Renderer, snapshot as mk2_snapshot
        from app.mk2_surface import Mk2Surface
        from app.mk3_display import Mk3Renderer
        from app.mk3_state import snapshot as mk3_snapshot
        from app.mk3_surface import Mk3Surface
        from app.controller_inputs import ControllerInputs
        pages = ('PAD', 'SAMPLING', 'BROWSE', 'PATTERN GRID', 'CLIP ARRANGER', 'SYSTEM')
        with TemporaryDirectory() as root:
            app = Application(root)
            app.capture_options()  # Existing lazy sampling defaults, unrelated to HUD.
            project = copy.deepcopy(app.project)
            inputs = ControllerInputs(app)
            mk2 = Mk2Renderer(); mk3 = Mk3Renderer()
            try:
                for page in pages:
                    app.page = page
                    app.system_stats.pop('ups', None)
                    plain = bytes(frame(app))
                    app.system_stats['ups'] = reading()
                    with_hud = bytes(frame(app))
                    self.assertNotEqual(plain, with_hud, page)
                    self.assertEqual(plain[:12*128], with_hud[:12*128], page)
                    self.assertEqual(plain[30*128:], with_hud[30*128:], page)
                    if page in ('PAD', 'PATTERN GRID', 'CLIP ARRANGER'):
                        state = live_state(app)
                        self.assertIsNotNone(state['battery_hud'])
                        self.assertEqual(len(live_frame(state)), 8192)
                    state = mk2_snapshot(Mk2Surface(app, inputs))
                    plain_state = dict(state, battery_hud=None)
                    plain_pair = mk2(plain_state)
                    pair = mk2(state)
                    self.assertEqual(tuple(map(len, pair)), (16384, 16384))
                    for original, shown in zip(plain_pair, pair):
                        self.assertEqual(original[:12*256], shown[:12*256], page)
                        self.assertEqual(original[30*256:], shown[30*256:], page)
                    state = mk3_snapshot(Mk3Surface(app, inputs))
                    original = tuple(image.copy() for image in mk3.images(dict(state, battery_hud=None)))
                    images = mk3.images(state)
                    self.assertEqual(images[1].size, (480, 272))
                    self.assertEqual(original[0].tobytes(), images[0].tobytes(), page)
                    self.assertEqual(original[1].crop((0,58,480,272)).tobytes(), images[1].crop((0,58,480,272)).tobytes(), page)
                self.assertEqual(app.project, project)
            finally:
                mk2.close(); mk3.close()

    def test_every_page_refresh_and_stalled_reader_is_unknown(self):
        from app.system_info import SystemMonitor
        with TemporaryDirectory() as root:
            monitor = SystemMonitor(root)
            app = Application(root); app.page = 'PAD'
            future = Future(); future.set_result((None, None, reading()))
            monitor.future = future; monitor.next_read = 1000
            try:
                monitor.update(app, 10)
                self.assertEqual(snapshot(app)['level'], 3)
                monitor.future = Future()
                monitor.update(app, 21)
                self.assertIsNone(snapshot(app)['level'])
                with patch('app.system_info.read_status', return_value=reading()), patch('app.system_info.read_resources', side_effect=AssertionError('resource scan outside System')):
                    stats, _, status = monitor._read(False, (), None)
                    self.assertIsNone(stats)
                    self.assertTrue(status['ok'])
            finally:
                monitor.close()

    def test_low_notice_expires_critical_and_blocked_persist(self):
        from app.system_info import SystemMonitor
        with TemporaryDirectory() as root:
            monitor = SystemMonitor(root)
            app = Application(root)
            monitor.next_read = 1000
            def complete(now, alert, shutdown='armed'):
                u = reading(); u['battery_alert'] = alert; u['shutdown_state'] = shutdown
                monitor.future = Future(); monitor.future.set_result((None, None, u))
                monitor.update(app, now)
                return snapshot(app)['notice']
            try:
                self.assertEqual(complete(0, 'low'), 'LOW BATTERY')
                self.assertEqual(complete(6, 'low'), '')
                self.assertEqual(complete(7, 'critical'), 'CRITICAL BATTERY')
                self.assertEqual(complete(20, 'critical', 'blocked'), 'SHUTDOWN BLOCKED')
                self.assertEqual(complete(22, 'critical', 'requested'), 'SHUTTING DOWN')
            finally:
                monitor.close()
