# UPS discharge validation — December 10, 2026

One supervised playback run supports a **provisional 18.2 Wh usable-energy
budget** for this particular pack and the configured 10.8 V software shutdown
threshold. It does not establish full pack capacity, repeatability, or clean
shutdown and recovery. This report summarizes operator-provided telemetry;
private raw logs are not included.

## Setup and measurement window

- Raspberry Pi 5 running Machinista, with Maschine MK3 attached.
- Waveshare UPS Module 3S; three series-connected 2600 mAh 18650 cells.
- INA219 battery-side measurements on I²C bus 1, address `0x41`.
- Playback continued while external power was disconnected.
- The pack had charged overnight and appeared near full. Charge completion was
  not independently verified; low current alone is not proof of full charge.

The recorded baseline came **after unplugging**, with the session discharge
counter already at 1.15691 Wh. Subtracting that counter from the final counter
isolates the observed interval; the session total is not this run's capacity.
Neither the entire unplug-to-shutdown duration nor its energy was captured here.

Times below are UTC on December 10, 2026; subtract six hours for CST.
The baseline status timestamp is used for elapsed-time calculations.

| Observation | UTC | Battery voltage | Session discharge | Policy evidence |
| --- | --- | --- | --- | --- |
| Recorded baseline | 11:51:01.655 | 12.076 V | 1.15691 Wh | Normal; armed |
| Low warning observed | 14:30:09.582 | 11.092 V; filtered 11.1 V | 15.68159 Wh | Low; shutdown not due |
| Critical request observed | 15:10:18.568 | 10.788 V; filtered 10.8 V | 19.35102 Wh | Critical; due; requested |
| Final logged sample | 15:10:20.572 | 10.796 V; filtered 10.8 V | 19.35400 Wh | Critical; due; requested |

SSH then disconnected with “closed by remote host.” The request was accepted by
the power broker, and the disconnect is consistent with shutdown. These
observations do not independently prove clean application shutdown, successful
project saving, or recovery on the next boot.

## Results and interpretation

| Quantity | Result |
| --- | --- |
| Baseline to final logged sample | 3 h 19 min 19 s |
| Integrated discharge in that interval | 19.353999 − 1.156911 = **18.197089 Wh** |
| Average battery-side power in that interval | Approximately 5.48 W |
| Observed low warning to accepted shutdown request | Approximately 40 min 9 s |
| Final battery-side load | Approximately 5.36 W |
| Nominal pack energy | 11.1 V × 2.6 Ah = 28.86 Wh; specification metadata |

18.2 Wh is a conservative starting budget derived from the observed interval,
not a measured electrochemical maximum. The unverified starting charge, omitted
initial interval, current-sensor offset, workload, cell condition and temperature
limit the conclusion. The warning lead time is an observation from this run,
not a promised remaining runtime.

The configured policy uses a five-reading voltage median, a 30-second startup
grace, a warning at or below 11.1 V sustained for 15 seconds, and a shutdown
request at or below 10.8 V sustained for 30 seconds. Shutdown requests are opt-in
and may be blocked by the application's power broker. The observed voltage
policy remains independent of the percentage estimate.

## How the percentage uses this result

The monitor defaults to `--usable-wh 18.2`. Percentage starts unknown. After
charging the pack to the operator's chosen full reference, an explicit marker
sets the usable-energy estimate to 100%. Signed battery power then subtracts
discharged energy and adds charged energy, bounded to the configured budget.
The marker does not detect charge completion.

The WebUI and controller System page label this as an estimate; the HUD uses
its level when available. Without a reference, the gauge and HUD show their
coarse voltage fallback. A monitor restart, invalid reading, or measurement gap
over ten seconds invalidates the reference. No reference persistence or
remaining-runtime estimate is implemented. Charging losses are not calibrated,
so repeated charging and discharging can cause drift.

See [installation and reference instructions](UPS_MODULE_3S.md#provisional-energy-based-percentage).
Zero percent means the estimated usable window to the software threshold is
exhausted, not that the cells contain no energy.

## Checks still needed

1. On the next boot, check available prior-boot logs for the UPS, power broker
   and application; verify saved-project and playback recovery. If journaling
   was not persistent, report that evidence as unavailable.
2. Check individual warning states on the physical MK3. The operator confirmed
   the HUD looks good on the controller; existing screenshots remain
   software-rendered previews with simulated telemetry.
3. Repeat the run from a documented full-charge reference with continuous
   logging from before unplugging. Keep the same workload and thresholds for
   comparison, then evaluate other loads separately.
4. Refine the configurable usable-energy budget from repeated measurements.

OS shutdown does not disconnect the UPS output. Physical power cutoff and
automatic restart on charger return are not implemented; switch off the UPS
output after shutdown to avoid continued drain.

For software-check results and upstream contribution readiness, see
[the fork notes](../FORK_NOTES.md#hardware-and-validation-status).
