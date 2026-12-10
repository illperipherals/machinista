#!/usr/bin/env python3
"""UPS telemetry, low-battery warnings, and opt-in brokered graceful shutdown."""
import argparse
import json
import os
import stat
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.ups import EnergyTracker, INA219, BatteryPolicy, ShutdownControl, CurrentState


def publish(value, path):
    line = json.dumps(value, allow_nan=False)
    if path:
        temporary = path.with_suffix('.tmp')
        temporary.write_text(line + '\n')
        os.replace(temporary, path)
    print(line, flush=True)


def consume_full_reference(path, now):
    """Consume a fresh empty operator marker; never read or follow its contents."""
    if path is None:
        return False
    try:
        info = path.lstat()
        valid = stat.S_ISREG(info.st_mode) and info.st_size == 0 and 0 <= now-info.st_mtime <= 30
        path.unlink()
        return valid
    except FileNotFoundError:
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bus', type=int, default=1)
    parser.add_argument('--address', type=lambda v: int(v, 0), default=0x41)
    parser.add_argument('--status-file', type=Path)
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--usable-wh', type=float, default=18.2,
                        help='Provisional usable energy to the shutdown threshold (Wh)')
    parser.add_argument('--shutdown', action='store_true',
                        default=os.environ.get('MACHINISTA_UPS_SHUTDOWN') == '1',
                        help='Enable graceful shutdown through the Machinista power broker')
    parser.add_argument('--warning-voltage', type=float, default=11.1)
    parser.add_argument('--shutdown-voltage', type=float, default=10.8)
    parser.add_argument('--recovery-voltage', type=float, default=11.4)
    args = parser.parse_args()
    try:
        policy = BatteryPolicy(args.warning_voltage, args.shutdown_voltage, args.recovery_voltage)
        tracker = EnergyTracker(usable_wh=args.usable_wh)
    except ValueError as error:
        parser.error(str(error))
    shutdown = ShutdownControl(enabled=args.shutdown and not args.once)
    current_state = CurrentState()
    import smbus
    reference = args.status_file.with_name('full-reference') if args.status_file and not args.once else None
    bus = sensor = None
    try:
        while True:
            failed = False
            try:
                if sensor is None:
                    bus = smbus.SMBus(args.bus)
                    sensor = INA219(bus, args.address)
                    time.sleep(0.2)
                sample = sensor.sample()
                if consume_full_reference(reference, time.time()):
                    tracker.mark_full()
                now = time.monotonic()
                if not args.once:
                    sample['state'] = current_state.update(now, sample['current_a'])
                protection = policy.update(now, sample['voltage_v'])
                value = dict(ok=True, updated=time.time(), **sample,
                             **tracker.update(now, sample['battery_power_w']), **protection,
                             shutdown_state=shutdown.update(now, protection['shutdown_due']))
            except (OSError, ValueError) as error:
                failed = True
                tracker.gap()
                current_state.gap()
                policy.gap()
                value = dict(ok=False, updated=time.time(), state='unknown', error=str(error),
                             battery_alert='unknown', shutdown_state=shutdown.update(time.monotonic(), False))
                if bus is not None:
                    bus.close()
                bus = sensor = None
            publish(value, args.status_file)
            if args.once:
                return int(failed)
            time.sleep(2)
    except KeyboardInterrupt:
        return 0
    finally:
        if bus is not None:
            bus.close()


if __name__ == '__main__':
    raise SystemExit(main())
