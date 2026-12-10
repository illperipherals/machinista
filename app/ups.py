"""Optional Waveshare UPS Module 3S telemetry, independent of audio and power control."""
import math
from collections import deque
from statistics import median


class CurrentState:
    """Stable UI state; raw current and energy integration remain independent."""
    def __init__(self):
        self.gap()

    def gap(self):
        self.samples = deque(maxlen=5)
        self.last = self.since = self.pending = None
        self.fast_target = None
        self.fast_count = 0
        self.state = 'idle'

    def update(self, now, amps):
        if not math.isfinite(now) or not math.isfinite(amps):
            self.gap()
            raise ValueError('Invalid current-state reading')
        if self.last is not None and not 0 < now - self.last <= 10:
            self.gap()
        self.last = now
        self.samples.append(amps)
        fast = ('charging' if amps >= .06 else
                'discharging' if amps <= -.15 else
                'idle' if self.state == 'discharging' and amps >= -.02 else None)
        self.fast_count = self.fast_count + 1 if fast == self.fast_target else 1
        self.fast_target = fast
        if fast is not None and fast != self.state and self.fast_count >= 2:
            self.state = fast
            self.pending = self.since = None
            self.samples.clear()
            self.samples.append(amps)
            return self.state
        filtered = median(self.samples)
        if len(self.samples) < 5:
            return self.state
        target = ('charging' if filtered >= .06 else
                  'discharging' if filtered <= -.06 else
                  self.state if ((self.state == 'charging' and filtered > .02) or
                                 (self.state == 'discharging' and filtered < -.02)) else 'idle')
        if target == self.state:
            self.pending = self.since = None
        else:
            if target != self.pending:
                self.pending, self.since = target, now
            if now - self.since >= 10:
                self.state = target
                self.pending = self.since = None
        return self.state


class BatteryPolicy:
    """Conservative starting thresholds; monotonic timers never bridge data gaps."""
    def __init__(self, warning_v=11.1, shutdown_v=10.8, recovery_v=11.4,
                 warning_seconds=15, shutdown_seconds=30, startup_seconds=30):
        values = (warning_v, shutdown_v, recovery_v, warning_seconds,
                  shutdown_seconds, startup_seconds)
        if not all(math.isfinite(v) for v in values):
            raise ValueError('Battery thresholds must be finite')
        if not 9 < shutdown_v < warning_v < recovery_v < 12.6:
            raise ValueError('Require 9 < shutdown < warning < recovery < 12.6 V')
        if min(warning_seconds, shutdown_seconds) <= 0 or startup_seconds < 0:
            raise ValueError('Invalid battery policy timing')
        self.warning_v, self.shutdown_v, self.recovery_v = warning_v, shutdown_v, recovery_v
        self.warning_seconds, self.shutdown_seconds = warning_seconds, shutdown_seconds
        self.startup_seconds = startup_seconds
        self.started = self.last = self.low_since = self.critical_since = None
        self.samples = deque(maxlen=5)
        self.alert = 'normal'

    def gap(self):
        self.samples.clear()
        self.last = self.low_since = self.critical_since = None
        self.alert = 'unknown'

    def update(self, now, voltage):
        if not math.isfinite(now) or not math.isfinite(voltage) or not 0 < voltage <= 16:
            self.gap()
            raise ValueError('Invalid battery policy reading')
        if self.started is None:
            self.started = now
        if self.last is not None and not 0 < now - self.last <= 10:
            self.gap()
        self.last = now
        self.samples.append(voltage)
        filtered = median(self.samples)
        if now - self.started < self.startup_seconds or len(self.samples) < 5:
            self.low_since = self.critical_since = None
            self.alert = 'warming'
        else:
            if filtered >= self.recovery_v:
                self.low_since = self.critical_since = None
                self.alert = 'normal'
            else:
                if filtered <= self.warning_v:
                    if self.low_since is None:
                        self.low_since = now
                    if now - self.low_since >= self.warning_seconds:
                        self.alert = 'low'
                else:
                    self.low_since = None
                if filtered <= self.shutdown_v:
                    if self.critical_since is None:
                        self.critical_since = now
                else:
                    self.critical_since = None
                if self.alert in ('warming', 'unknown'):
                    self.alert = 'normal'
        due = self.critical_since is not None and now - self.critical_since >= self.shutdown_seconds
        if due:
            self.alert = 'critical'
        elif self.alert == 'critical':
            self.alert = 'low'
        return dict(battery_alert=self.alert, filtered_voltage_v=filtered, shutdown_due=due)


class ShutdownControl:
    """Use the existing authenticated power broker, never force a busy app off."""
    def __init__(self, enabled=False, request=None):
        self.enabled = enabled
        if request is None:
            from app.power_client import request
        self.request = request
        self.next_attempt = 0
        self.state = 'armed' if enabled else 'disabled'

    def update(self, now, due):
        if not self.enabled:
            return 'disabled'
        if not due:
            # Accepted shutdowns cannot be cancelled by a subsequent voltage recovery.
            if self.state != 'requested':
                self.state = 'armed'
            return self.state
        if now < self.next_attempt:
            return self.state
        self.next_attempt = now + 15
        try:
            state = self.request('status')
            if state.get('pending') == 'shutdown':
                self.state = 'requested'
            elif state.get('pending') or not state.get('ready') or state.get('busy'):
                self.state = 'blocked'
            elif self.request('shutdown').get('ok'):
                self.state = 'requested'
            else:
                self.state = 'blocked'
        except (OSError, ValueError, KeyError, TypeError):
            self.state = 'blocked'
        return self.state


class INA219:
    """Waveshare 3S V2 calibration; current is positive into the battery."""
    def __init__(self, bus, address=0x41):
        self.bus = bus
        self.address = address
        self.configure()

    def write(self, register, value):
        self.bus.write_i2c_block_data(self.address, register, [value >> 8, value & 255])

    def read(self, register):
        data = self.bus.read_i2c_block_data(self.address, register, 2)
        return (data[0] << 8) | data[1]

    def configure(self):
        self.write(0x05, 26868)
        self.write(0x00, 0x0E67)

    def sample(self):
        # Detect resets rather than silently reporting zero current after one.
        if self.read(0x05) != 26868 or self.read(0x00) != 0x0E67:
            self.configure()
            raise ValueError('Monitor reset; waiting for fresh conversions')
        voltage = self.read(0x02)
        if voltage & 1:
            raise ValueError('INA219 measurement overflow')
        if not voltage & 2:
            raise ValueError('INA219 conversion not ready')
        current = self.read(0x04)
        if current & 0x8000:
            current -= 65536
        volts = (voltage >> 3) * 0.004
        if not 0 < volts <= 16:
            raise ValueError('Invalid pack voltage')
        amps = current * 0.0001524
        return dict(voltage_v=volts, current_a=amps, battery_power_w=volts * amps,
                    state='charging' if amps > 0.03 else 'discharging' if amps < -0.03 else 'idle')


class EnergyTracker:
    """Session integration with an explicitly anchored, provisional usable budget."""
    def __init__(self, nominal_wh=28.86, usable_wh=18.2):
        if not math.isfinite(nominal_wh) or nominal_wh <= 0:
            raise ValueError('Nominal energy must be positive and finite')
        self.nominal_wh = nominal_wh
        if not math.isfinite(usable_wh) or usable_wh <= 0:
            raise ValueError('Usable energy must be positive and finite')
        self.usable_wh = usable_wh
        self.remaining_wh = None
        self.previous = None
        self.charged_wh = self.discharged_wh = 0.0

    def gap(self):
        self.previous = None
        self.remaining_wh = None

    def mark_full(self):
        # Explicit operator reference, never inferred from low current or voltage.
        self.remaining_wh = self.usable_wh
        self.previous = None

    def update(self, now, power):
        if self.previous is not None:
            before, watts = self.previous
            elapsed = now - before
            if 0 < elapsed <= 10:
                # Split at zero to preserve charge/discharge totals on transitions.
                if watts * power < 0:
                    fraction = abs(watts) / (abs(watts) + abs(power))
                    parts = [(watts / 2, elapsed * fraction),
                             (power / 2, elapsed * (1 - fraction))]
                else:
                    parts = [((watts + power) / 2, elapsed)]
                for mean, duration in parts:
                    energy = mean * duration / 3600
                    self.charged_wh += max(0, energy)
                    self.discharged_wh += max(0, -energy)
                    if self.remaining_wh is not None:
                        self.remaining_wh = max(0, min(self.usable_wh, self.remaining_wh + energy))
            else:
                self.remaining_wh = None
        self.previous = (now, power)
        return dict(nominal_energy_wh=self.nominal_wh,
                    session_charged_wh=self.charged_wh,
                    session_discharged_wh=self.discharged_wh,
                    usable_energy_wh=self.usable_wh,
                    remaining_wh=self.remaining_wh, remaining_minutes=None,
                    battery_percent=100*self.remaining_wh/self.usable_wh if self.remaining_wh is not None else None,
                    percentage_source='energy_estimate' if self.remaining_wh is not None else 'unreferenced')


def read_status(path=None, now=None):
    """Bounded status-file read; never expose stale or invalid numeric telemetry."""
    import json
    import time
    from pathlib import Path
    path = Path(path) if path is not None else Path('/run/machinista-ups/status.json')
    try:
        with path.open() as stream:
            raw = stream.read(8193)
        if len(raw) > 8192:
            raise ValueError('Oversized UPS status')
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError('Invalid UPS status')
        stamp = value['updated']
        if isinstance(stamp, bool) or not isinstance(stamp, (int, float)) or not math.isfinite(stamp):
            raise ValueError('Invalid timestamp')
        if not 0 <= (time.time() if now is None else now) - stamp <= 10:
            return dict(ok=False, state='unavailable')
        if value.get('ok') is not True:
            return dict(ok=False, state='unavailable')
        result = dict(ok=True, state=value['state'])
        if result['state'] not in ('charging', 'discharging', 'idle'):
            raise ValueError('Invalid state')
        for key in ('voltage_v', 'current_a', 'battery_power_w', 'session_charged_wh', 'session_discharged_wh'):
            number = value[key]
            if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number):
                raise ValueError('Invalid measurement')
            result[key] = number
        if not 0 < result['voltage_v'] <= 16 or abs(result['current_a']) > 5.1:
            raise ValueError('Out of range')
        result.update(battery_percent=None, remaining_wh=None, usable_energy_wh=None)
        percent = value.get('battery_percent')
        if percent is not None:
            remaining, usable = value.get('remaining_wh'), value.get('usable_energy_wh')
            numbers = (percent, remaining, usable)
            if (not all(type(v) in (int, float) and math.isfinite(v) for v in numbers)
                    or not 0 <= percent <= 100 or not 0 <= remaining <= usable or usable <= 0
                    or value.get('percentage_source') != 'energy_estimate'
                    or abs(percent - 100*remaining/usable) > 0.01):
                raise ValueError('Invalid capacity estimate')
            result.update(battery_percent=percent, remaining_wh=remaining, usable_energy_wh=usable)
        result['battery_alert'] = value.get('battery_alert', 'normal')
        result['shutdown_state'] = value.get('shutdown_state', 'disabled')
        if result['battery_alert'] not in ('normal', 'warming', 'unknown', 'low', 'critical'):
            raise ValueError('Invalid battery alert')
        if result['shutdown_state'] not in ('disabled', 'armed', 'blocked', 'requested'):
            raise ValueError('Invalid shutdown state')
        return result
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        return dict(ok=False, state='unavailable')


def status_lines(value):
    if not value or not value.get('ok'):
        return ('UPS UNAVAILABLE', 'CHECK MONITOR', '')
    heading = {'low': 'LOW BATTERY', 'critical': 'CRITICAL BATTERY'}.get(
        value.get('battery_alert'), value['state'].upper())
    if value.get('battery_percent') is not None:
        heading += f" ~{round(value['battery_percent'])}%"
    detail = {'blocked': 'SHUTDOWN BLOCKED', 'requested': 'SHUTTING DOWN'}.get(
        value.get('shutdown_state'), f"{value['battery_power_w']:+.2f}W BATTERY")
    return (heading,
            f"{value['voltage_v']:.2f}V {value['current_a']:+.3f}A",
            detail)
