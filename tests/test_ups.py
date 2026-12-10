import unittest

from app.ups import EnergyTracker, INA219


class Bus:
    def __init__(self):
        self.registers = {0x02: (3010 << 3) | 2, 0x04: 65536 - 3000}

    def write_i2c_block_data(self, address, register, data):
        self.registers[register] = data[0] << 8 | data[1]

    def read_i2c_block_data(self, address, register, count):
        value = self.registers[register]
        return [value >> 8, value & 255]


class UPSTest(unittest.TestCase):
    def test_signed_current_and_overflow(self):
        bus = Bus()
        sensor = INA219(bus)
        result = sensor.sample()
        self.assertAlmostEqual(result['voltage_v'], 12.04)
        self.assertAlmostEqual(result['current_a'], -0.4572)
        self.assertEqual(result['state'], 'discharging')
        bus.registers[4] = 500
        self.assertEqual(sensor.sample()['state'], 'charging')
        bus.registers[2] |= 1
        with self.assertRaisesRegex(ValueError, 'overflow'):
            sensor.sample()

    def test_reset_reconfigures_and_rejects_stale_sample(self):
        bus = Bus()
        sensor = INA219(bus)
        bus.registers[5] = 0
        with self.assertRaisesRegex(ValueError, 'reset'):
            sensor.sample()
        self.assertEqual(bus.registers[5], 26868)

    def test_energy_and_missing_data(self):
        tracker = EnergyTracker()
        tracker.update(0, -6)
        result = tracker.update(6, -6)
        self.assertAlmostEqual(result['session_discharged_wh'], 0.01)
        self.assertIsNone(result['remaining_minutes'])
        tracker.gap()
        tracker.update(100, -6)
        self.assertAlmostEqual(tracker.discharged_wh, 0.01)
        tracker.update(200, -6)
        self.assertAlmostEqual(tracker.discharged_wh, 0.01)

    def test_transition_splits_energy(self):
        tracker = EnergyTracker()
        tracker.update(0, -6)
        tracker.update(6, 6)
        self.assertAlmostEqual(tracker.charged_wh, 0.0025)
        self.assertAlmostEqual(tracker.discharged_wh, 0.0025)


class StatusTest(unittest.TestCase):
    def test_fresh_stale_corrupt_and_missing(self):
        import json
        from pathlib import Path
        import tempfile
        from app.ups import read_status, status_lines
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'status.json'
            self.assertIsNone(read_status(path, 100))
            value = dict(ok=True, updated=98, state='discharging', voltage_v=12,
                         current_a=-0.4, battery_power_w=-4.8,
                         session_charged_wh=0, session_discharged_wh=1)
            path.write_text(json.dumps(value))
            self.assertTrue(read_status(path, 100)['ok'])
            self.assertIn('DISCHARGING', status_lines(read_status(path, 100)))
            self.assertEqual(read_status(path, 120), dict(ok=False, state='unavailable'))
            value['current_a'] = float('nan')
            path.write_text(json.dumps(value))
            self.assertFalse(read_status(path, 100)['ok'])
            path.write_text('{')
            self.assertFalse(read_status(path, 100)['ok'])


class DisplayTest(unittest.TestCase):
    def test_optional_battery_page_and_error_rendering(self):
        import tempfile
        from app.model import Application
        from app.controller_inputs import ControllerInputs
        from app.mk2_surface import Mk2Surface
        from app.mk2_display import Mk2Renderer, snapshot
        from app.ni_display import frame
        from app.system_info import system_page_count
        from app.mk3_display import Mk3Renderer
        from app.mk3_surface import Mk3Surface
        from app.mk3_state import snapshot as color_snapshot
        with tempfile.TemporaryDirectory() as root:
            app = Application(root)
            app.page = 'SYSTEM'
            before = system_page_count(app.system_stats)
            app.system_stats['ups'] = dict(ok=True, state='discharging', voltage_v=12,
                                          current_a=-0.4, battery_power_w=-4.8,
                                          session_charged_wh=0, session_discharged_wh=1)
            self.assertEqual(system_page_count(app.system_stats), before + 1)
            renderer = Mk2Renderer()
            color = Mk3Renderer()
            try:
                app.system_index = system_page_count(app.system_stats)-1
                good = frame(app)
                app.system_index = system_page_count(app.system_stats, 'mk2')-1
                renderer(snapshot(Mk2Surface(app, ControllerInputs(app))))
                color.images(color_snapshot(Mk3Surface(app, ControllerInputs(app))))
                app.system_stats['ups'] = dict(ok=False, state='unavailable')
                app.system_index = system_page_count(app.system_stats)-1
                self.assertNotEqual(frame(app), good)
                app.system_index = system_page_count(app.system_stats, 'mk2')-1
                renderer(snapshot(Mk2Surface(app, ControllerInputs(app))))
                color.images(color_snapshot(Mk3Surface(app, ControllerInputs(app))))
            finally:
                renderer.close()
                color.close()


class ProtectionTest(unittest.TestCase):
    def test_grace_filter_sustained_voltage_and_recovery(self):
        from app.ups import BatteryPolicy
        policy = BatteryPolicy()
        for now in range(0, 48, 2):
            result = policy.update(now, 10.7)
            self.assertFalse(result['shutdown_due'])
        self.assertEqual(result['battery_alert'], 'low')
        for now in range(48, 62, 2):
            result = policy.update(now, 10.7)
        self.assertTrue(result['shutdown_due'])
        self.assertEqual(result['battery_alert'], 'critical')
        # Recovery needs enough readings to move the median.
        for now in (62, 64, 66):
            result = policy.update(now, 11.5)
        self.assertEqual(result['battery_alert'], 'normal')
        self.assertFalse(result['shutdown_due'])

    def test_spike_gap_and_voltage_hysteresis(self):
        from app.ups import BatteryPolicy
        policy = BatteryPolicy(startup_seconds=0)
        for now in range(0, 20, 2):
            policy.update(now, 12)
        self.assertEqual(policy.update(20, 9.8)['battery_alert'], 'normal')
        for now in range(22, 48, 2):
            result = policy.update(now, 11)
        self.assertEqual(result['battery_alert'], 'low')
        for now in range(48, 60, 2):
            result = policy.update(now, 11.2)
        self.assertEqual(result['battery_alert'], 'low')
        policy.gap()
        result = policy.update(100, 10.5)
        self.assertFalse(result['shutdown_due'])
        self.assertEqual(result['battery_alert'], 'warming')
        for now in (102, 104, 106, 108):
            policy.update(now, 10.5)
        self.assertFalse(policy.update(200, 10.5)['shutdown_due'])

    def test_invalid_policy_and_nan_reading(self):
        from app.ups import BatteryPolicy
        with self.assertRaises(ValueError):
            BatteryPolicy(shutdown_v=11.5)
        policy = BatteryPolicy()
        with self.assertRaises(ValueError):
            policy.update(0, float('nan'))
        self.assertIsNone(policy.critical_since)

    def test_shutdown_disabled_blocked_retry_and_accepted(self):
        from app.ups import ShutdownControl
        calls = []
        state = dict(ready=True, busy=True, pending=None)
        def request(action):
            calls.append(action)
            return state if action == 'status' else dict(ok=True)
        disabled = ShutdownControl(request=request)
        self.assertEqual(disabled.update(0, True), 'disabled')
        self.assertEqual(calls, [])
        control = ShutdownControl(enabled=True, request=request)
        self.assertEqual(control.update(0, True), 'blocked')
        self.assertEqual(calls, ['status'])
        state['busy'] = False
        control.update(2, True)
        self.assertEqual(calls, ['status'])
        self.assertEqual(control.update(16, True), 'requested')
        self.assertEqual(calls, ['status', 'status', 'shutdown'])
        state['pending'] = 'shutdown'
        control.update(32, True)
        self.assertEqual(calls[-1], 'status')
        self.assertEqual(calls.count('shutdown'), 1)
        # A broker-side failed operation clears pending and is retried.
        state['pending'] = None
        control.update(48, True)
        self.assertEqual(calls.count('shutdown'), 2)

    def test_unavailable_broker_and_recovery_cancel_retry(self):
        from app.ups import ShutdownControl
        def request(action):
            raise OSError('No socket')
        control = ShutdownControl(enabled=True, request=request)
        self.assertEqual(control.update(0, True), 'blocked')
        self.assertEqual(control.update(2, False), 'armed')
        self.assertEqual(control.update(16, True), 'blocked')


class CapacityTests(unittest.TestCase):
    def test_no_reference_no_percentage_and_half_measured_budget(self):
        tracker = EnergyTracker()
        self.assertIsNone(tracker.update(0, -5.5)['battery_percent'])
        tracker.mark_full()
        tracker.update(1, -5.5)
        # 9.1 Wh = half of the provisional 18.2 Wh usable window.
        for now in range(3, 5959, 2):
            result = tracker.update(now, -5.5)
        self.assertAlmostEqual(result['battery_percent'], 50, delta=.02)
        self.assertEqual(result['percentage_source'], 'energy_estimate')
        self.assertIsNone(EnergyTracker().update(6000, -5.5)['battery_percent'])

    def test_charge_clamp_and_gaps_invalidate_reference(self):
        tracker = EnergyTracker(usable_wh=1)
        tracker.mark_full(); tracker.update(0, -360)
        self.assertEqual(tracker.update(5, -360)['battery_percent'], 50)
        tracker.update(6, 360)
        self.assertEqual(tracker.update(16, 360)['battery_percent'], 100)
        self.assertIsNone(tracker.update(30, -5)['battery_percent'])
        tracker.mark_full();tracker.gap()
        self.assertIsNone(tracker.update(32, -5)['battery_percent'])
        with self.assertRaises(ValueError):
            EnergyTracker(usable_wh=float('nan'))

    def test_marker_freshness_and_one_time_consumption(self):
        import os
        import tempfile
        from pathlib import Path
        from tools.ups_monitor import consume_full_reference
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'full-reference'
            path.touch();os.utime(path, (100,100))
            self.assertTrue(consume_full_reference(path, 102))
            self.assertFalse(consume_full_reference(path, 104))
            path.touch();os.utime(path,(100,100))
            self.assertFalse(consume_full_reference(path, 200))
            path.write_text('not an empty marker')
            self.assertFalse(consume_full_reference(path, 200))

    def test_validated_percentage_and_hud_use_energy_over_voltage(self):
        import json
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from app.ups import read_status
        from app.battery_hud import snapshot
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'status.json'
            value = dict(ok=True, updated=100, state='discharging', voltage_v=12,
                         current_a=-.4, battery_power_w=-4.8, session_charged_wh=0,
                         session_discharged_wh=1, usable_energy_wh=18.2, remaining_wh=4.55,
                         battery_percent=25, percentage_source='energy_estimate')
            path.write_text(json.dumps(value))
            parsed = read_status(path, 101)
            self.assertEqual(parsed['battery_percent'], 25)
            self.assertEqual(snapshot(SimpleNamespace(system_stats=dict(ups=parsed)))['level'], 1)
            value['battery_percent'] = 90
            path.write_text(json.dumps(value))
            self.assertFalse(read_status(path,101)['ok'])


class CurrentStateTests(unittest.TestCase):
    def test_near_zero_noise_stays_idle(self):
        from app.ups import CurrentState
        state = CurrentState()
        for now in range(0, 120, 2):
            self.assertEqual(state.update(now, (.045, -.04, .01)[now // 2 % 3]), 'idle')

    def test_hysteresis_dwell_unplug_and_gap(self):
        from app.ups import CurrentState
        state = CurrentState()
        for now in range(0, 20, 2):
            result = state.update(now, .08)
        self.assertEqual(result, 'charging')
        for now in range(20, 40, 2):
            self.assertEqual(state.update(now, .035), 'charging')
        for now in range(40, 62, 2):
            result = state.update(now, 0)
        self.assertEqual(result, 'idle')
        self.assertEqual(state.update(62, -.45), 'idle')
        self.assertEqual(state.update(64, -.45), 'discharging')
        self.assertEqual(state.update(66, -.45), 'discharging')
        self.assertEqual(state.update(90, .01), 'idle')

    def test_brief_spike_does_not_change_state(self):
        from app.ups import CurrentState
        state = CurrentState()
        for now in range(0, 20, 2):
            state.update(now, 0)
        self.assertEqual(state.update(20, -.5), 'idle')
        self.assertEqual(state.update(22, .5), 'idle')
        state.gap()
        self.assertEqual(state.update(24, 0), 'idle')


    def test_quick_plug_and_unplug_even_when_pack_is_full(self):
        from app.ups import CurrentState
        state = CurrentState()
        self.assertEqual(state.update(0, -.45), 'idle')
        self.assertEqual(state.update(2, -.45), 'discharging')
        self.assertEqual(state.update(4, .01), 'discharging')
        self.assertEqual(state.update(6, .01), 'idle')
        self.assertEqual(state.update(8, .08), 'idle')
        self.assertEqual(state.update(10, .08), 'charging')
        self.assertEqual(state.update(12, -.45), 'charging')
        self.assertEqual(state.update(14, -.45), 'discharging')
