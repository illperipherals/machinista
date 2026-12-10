# Optional Waveshare UPS Module 3S monitor

The optional telemetry service publishes battery status for the controller System
page and WebUI. It is not installed by default. Low-battery warnings are enabled by the monitor;
automatic shutdown is opt-in.
Requires I2C enabled, python3-smbus, and the UPS wired to bus 1 at 0x41 with
3.3 V logic. Do not run a second monitor that changes INA219 configuration.

Calibration follows the [Waveshare 3S V2 demo](https://files.waveshare.com/wiki/UPS%20Module%203S/UPS_Module_3S_V2%20%281%29.zip):
register 0x05 = 26868, configuration = 0x0E67, current LSB = 0.1524 mA.
The demo comments contain inconsistent historical values; these are its actual
active settings. Signed conversion uses subtraction of 65536 for negative values.
Power is calculated as bus voltage times signed current, avoiding assumptions
about a signed hardware power register.

On the tested board negative current means battery discharge and positive current
means net charging. These are battery-side measurements, not 5 V output current
or total charger input power. Near-zero current cannot establish charger presence.
The initial state deadband is +/-30 mA and is not a calibrated full-charge detector.

Three series 2600 mAh cells give 2.6 Ah at 11.1 V nominal, or 28.86 Wh. This
nominal energy is metadata, not measured usable energy. Nominal energy alone does not establish charge percentage or runtime. Session energy resets when the
monitor restarts and excludes communication gaps or intervals over ten seconds.
Sequential I2C readings and trapezoidal integration provide approximate telemetry.

## Try it on the Pi

Copy app/ups.py and tools/ups_monitor.py into the corresponding folders of the
installed application. Find its actual location first:

```sh
systemctl show machinista.service --property=WorkingDirectory --value
```

From that directory:

```sh
sudo python3 tools/ups_monitor.py --once
sudo python3 tools/ups_monitor.py
```

Ctrl-C stops the foreground monitor. Test with charger disconnected and connected.
Errors produce ok=false and state=unknown, without stale numeric readings. A sensor
reset is reconfigured and rejected until fresh conversions are available.

## Optional background service

The example assumes /home/machinista/Machinista. Change both WorkingDirectory and
ExecStart in deploy/machinista-ups.service if the actual installation differs.
Ensure the i2c group exists and /dev/i2c-1 is accessible to it, then:

```sh
sudo install -m 644 deploy/machinista-ups.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now machinista-ups.service
cat /run/machinista-ups/status.json
sudo journalctl -u machinista-ups.service -n 20 --no-pager
```

The service writes its status file atomically every two seconds. Consumers must
check ok and updated, and treat readings older than ten seconds as unavailable.
Automatic shutdown is disabled by default. Physical power cutoff and automatic
restart are not implemented.
Source overlays may be replaced by application updates; retain a copy of this change.

To stop and disable:

```sh
sudo systemctl disable --now machinista-ups.service
```

## Controller and WebUI status

With the UI changes installed, the System resources reader consumes the status
file in its existing background worker, without I2C access in renderers. Mikro
and MK1/MK2 gain a final battery page. MK3/Maschine+ show battery readings below
CPU/RAM. The WebUI System panel displays readings and session energy totals.
An approximate percentage is displayed after an explicit full-charge reference; runtime remains unavailable. An absent status file hides the
optional panel/page; stale (over ten seconds), corrupt, or failed status displays
UPS unavailable without reusing numeric readings. Idle means within the current
deadband, not charger disconnected or fully charged.

Copy app/ups.py, app/system_info.py, app/ni_display.py, app/fokus_mk2.py,
app/mk2_display.py, app/mk3_display.py, web/app.js and web/index.html to the
corresponding installed paths. Save the project and stop recording before
restarting machinista.service and machinista-web.service. Refresh the browser.

## Low-battery protection

These provisional thresholds are deliberately conservative starting values for
this 3S pack, not a measured state-of-charge curve or a cell safety guarantee:

| Condition (five-reading median) | Sustained time | Behavior |
| --- | --- | --- |
| At or below 11.1 V | 15 seconds | LOW BATTERY on System battery pages and WebUI |
| At or below 10.8 V | 30 seconds | CRITICAL BATTERY; request shutdown when enabled |
| At or above 11.4 V | Median reaches threshold | Clear latched warning |

There is a 30-second startup grace period. Filtering adds several seconds to
response time. Communication failures, overflow and gaps over ten seconds reset
low-voltage timers, rather than treating missing data as an empty battery. A
brief return above 10.8 V resets the critical timer. The low warning stays latched
until recovery. Current direction does not suppress a sustained low-voltage event.
Use --warning-voltage, --shutdown-voltage and --recovery-voltage to adjust thresholds
in a customized service ExecStart after actual load validation.

The monitor asks the existing power broker to save/stop the application and
power off; it never runs a separate forced shutdown. A busy, unavailable, or
failed broker produces shutdown_state=blocked and retries every 15 seconds while
critical voltage persists. Stop recording/processing and check the power service.
This policy cannot guarantee a shutdown before battery protection cuts power if
recording, processing, an update, or a save failure keeps blocking the broker.
Detailed warnings appear in System and the WebUI; with the HUD changes installed,
brief low-battery and persistent critical/blocker notices also use the title row
on working controller pages.
Once the broker accepts shutdown, reconnecting the charger does not cancel it.

Install the updated service and warning-only configuration (preserve an existing
configuration if already installed):

```sh
sudo install -m 644 deploy/machinista-ups.service /etc/systemd/system/
# First installation only; do not overwrite a customized config:
sudo install -m 644 deploy/machinista-ups.conf /etc/machinista-ups.conf
sudo systemctl daemon-reload
sudo systemctl restart machinista-ups.service
```

To opt into automatic shutdown after validating warnings, set
MACHINISTA_UPS_SHUTDOWN=1 in /etc/machinista-ups.conf and restart the service.
Setting it back to 0 disables automatic requests. --once always disables requests,
even when the environment enables them. Existing installations without the config
remain warning-only. Monitor restarts reset session energy totals and policy timers.

## Controller heads-up indicator

The optional HUD reserves a small slot in the title row. Soft keys, encoder
footers and editing values keep their positions and native font sizes. Header
text fits into slightly narrower cells. Mikro shows one icon; MK1/MK2 show one
on each LCD; MK3/Maschine+ show one on the right LCD. Startup splashes are left
unchanged. No UPS detected means the original layouts are retained.

The four-step fill uses estimated usable-energy percentage when a valid full
reference exists. Otherwise it falls back to a coarse voltage estimate over
10.8–12.36 V. Neither is a calibrated state-of-charge measurement. A lightning bolt on MK3/Maschine+ (a plus sign on monochrome displays)
indicates measured charging current; a question
mark indicates unavailable telemetry. Low/critical states show an exclamation
mark (and a warning color on color LCDs). LOW BATTERY briefly replaces the title
for five seconds on entry; CRITICAL BATTERY, SHUTDOWN BLOCKED and SHUTTING DOWN
remain in the title area while applicable. These notices preserve body controls.

UPS file reads now run in the background on every page, while full CPU/storage
resource probes remain limited to System. Render snapshots carry only the coarse
HUD state rather than high-frequency energy totals. Stalled or missing telemetry
after a detected UPS changes to unknown, without retaining the old fill. Sensor
access and shutdown policy remain in the independent UPS service.

For the HUD, update app/battery_hud.py, app/system_info.py, app/ni_display.py,
app/fokus.py, app/live_display.py, app/mk2_display.py and app/mk3_display.py.
Save your project before restarting machinista.service. During a discharge test,
wait until the test is complete before restarting or changing the workload.
Renderer tests and generated previews do not establish physical device behavior.

## Provisional energy-based percentage

The first observed discharge delivered approximately 18.20 Wh from its recorded
baseline to the 10.8 V shutdown request, with about 3 h 19 min of playback. The
starting charge was apparently near full but was not independently verified.
Use 18.2 Wh as a provisional usable budget for this particular pack and shutdown
threshold, not its absolute electrochemical capacity or a guarantee for other packs.
The `--usable-wh` option changes that budget (default 18.2 Wh). See the
[discharge-test report](UPS_VALIDATION.md) for measurements and evidence limits.

After the pack has been charged to the operator's chosen full reference, run on
the Pi while the background monitor is already running:

```sh
sudo touch /run/machinista-ups/full-reference
```

The monitor consumes the fresh empty marker on its next successful reading and
sets its remaining usable energy to 18.2 Wh. It then integrates signed battery
power: discharge subtracts energy and charging adds it, bounded to 0–18.2 Wh.
The displayed estimate is 100 × remaining Wh / 18.2 Wh. For example, 9.1 Wh
remaining produces approximately 50%. This includes the monitoring interval
rather than guessing charge level from instantaneous voltage.

The WebUI shows ~N% and estimated usable Wh; controller System headings show
~N%, and the HUD fill uses the energy estimate when available. Without a valid
reference the percentage is unknown and the gauge/HUD retain their coarse voltage
estimate. Low-voltage warnings and shutdown remain voltage-based and independent
of the estimated percentage.

The reference is deliberately not persisted: a monitor restart, invalid sensor
reading or gap over ten seconds makes percentage unknown. Energy consumed or
charged while unobserved cannot be reconstructed reliably. Set a new reference
only after charging; do not mark a partially discharged pack full to restore a
number. The command does not detect charging completion or alter battery hardware.

Charging losses, sensor offset, the unverified initial full point, temperature,
cell aging and workload can cause drift. Repeat discharge measurements should
refine the budget. Zero percent means the estimated usable window to our software
shutdown threshold is exhausted, not that the cells have no remaining energy.
The estimate does not change or cancel the existing shutdown policy.

To install this addition, update app/ups.py, tools/ups_monitor.py,
app/battery_hud.py, web/app.js and web/index.html. Restarting the UPS monitor resets
session counters and invalidates the old reference; keep discharge logs before
doing so. Restart machinista.service and machinista-web.service after saving the
project, then refresh the browser. Reference only after the next charge.

## Stable charging indicator

The continuous monitor filters current with a five-reading median (samples about
2 seconds apart). Entering charging or discharging requires at least +60 mA or
−60 mA respectively; an established state is retained until current falls back
inside +20 mA or −20 mA respectively. Small state changes must persist for
10 seconds. Clear changes bypass the median/dwell after two consecutive raw
readings: at least +60 mA enters charging, at most −150 mA enters discharging,
and at least −20 mA leaves discharging for idle when charging is not established.
This gives roughly 2–4 second monitor response to unplugging or restoring power,
including restoring power to an already charged pack. UI refresh adds its own
delay. Current alone does not prove charger presence. Startup and recovery
from a sensor error or gap over 10 seconds begin at idle while samples collect.
Raw current, signed power, energy integration and voltage protection are unchanged.
`--once` reports the instantaneous state because it cannot establish a history.
Idle still does not establish full charge or external-power presence.

Install updated `app/ups.py` and `tools/ups_monitor.py`, then restart
`machinista-ups.service`. This resets session counters and invalidates any
full-charge reference. No application restart is needed for this change.

## Observed full-voltage reference

For this development pack, the voltage fallback fill uses **12.36 V as full**
and 10.8 V as empty, based on the observed settled charging voltage. This replaces
the earlier theoretical 12.6 V upper endpoint in the HUD and WebUI. It is a
pack-specific display reference, not a charger setting or proof of cell balance.
Load sag can reduce the voltage-based fill after unplugging. A valid integrated
energy percentage takes priority and is not reset by reaching this voltage.

To establish the current charged pack as 100% of the provisional usable-energy
budget as well, use the explicit `full-reference` marker described above.
