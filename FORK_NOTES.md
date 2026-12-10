# Machinista: battery-powered Raspberry Pi development fork

This development fork, [illperipherals/machinista](https://github.com/illperipherals/machinista),
extends [photogeen/machinista](https://github.com/photogeen/machinista)
with optional UPS monitoring, battery status in the WebUI and controller displays,
and an opt-in request for graceful shutdown at low battery voltage.

The goal is to make a battery-powered Machinista setup easier to operate: see
whether the pack is charging or discharging, keep battery information visible
while making music, and provide an opportunity to save and stop before power is
lost.

Machinista's groovebox, audio engine, controller support, and existing power
management are upstream work. This extension builds on those components. It is
an independent development effort; upstream acceptance has not been requested
or established.

Development started from upstream `beta`, commit `f510212` (December 7, 2026),
following the 0.1.0-beta.23 release. The UPS changes live on the
`codex/ups-integration` development branch. There is no published fork release
or replacement Raspberry Pi image.

## What changes

### Optional UPS telemetry

A separate, unprivileged service reads the INA219 monitor on a Waveshare UPS
Module 3S over I²C. It reports:

- Battery-side voltage, signed current, and calculated battery power.
- Charging, discharging, or idle status, with a small current deadband.
- Approximate energy charged and discharged during the current monitoring session.
- Low-battery policy state and whether a shutdown request is enabled, blocked,
  or accepted.

The service publishes an atomic local status file. The application consumes that
file in a background worker; renderers do not access I²C. Full CPU/storage probes
remain limited to the System page, while battery telemetry refreshes on every
page. Missing, stale, or invalid measurements become unavailable rather than
remaining on screen as current readings.

The service is optional and is not automatically installed by the image builder.
Systems without a detected UPS retain their existing controller layouts.

### WebUI battery panel

The System sidebar gains a battery section matching the existing typography,
dividers, and label/value rows. It includes voltage, current, battery power,
session energy totals, and automatic-shutdown status.

A small gauge labeled **Estimated level** shows an approximate energy-based
percentage after an explicit full-charge reference. It uses the provisional
18.2 Wh usable budget observed in the first discharge test. Without a reference,
it falls back to a voltage-based estimate over 10.8–12.36 V (the observed full-voltage reference for this pack). Its appearance changes for low battery, and unavailable readings hide
the gauge. Warning and shutdown-blocked messages appear separately from the
measurements.

### Controller status and heads-up display

Detailed readings are available in the controller System view. A compact battery
indicator also appears in a reserved title-row slot across working screens:

| Display family | Indicator placement |
| --- | --- |
| Maschine MK3 / Maschine+ controller mode | Right display, beside the title/page counter |
| Maschine MK1 / MK2 | Title row on each monochrome LCD |
| Mikro MK1 / MK2 | Title row on the single monochrome LCD |

Soft keys, editing values, and encoder footers keep their positions. Header text
fits into slightly narrower cells with native-size glyphs. Startup splashes are
left unchanged.

| State | Behavior |
| --- | --- |
| Normal | Four-step energy estimate when referenced; voltage fallback otherwise |
| Charging | Plus sign inside the battery outline |
| Low battery | Warning icon; brief five-second title notice on entry |
| Critical battery | Persistent critical title notice |
| Shutdown blocked | Persistent blocker notice |
| Shutdown accepted | “SHUTTING DOWN” title notice |
| Telemetry unavailable | Question mark replaces the estimated fill |

The left MK3 transport display remains unchanged by the HUD. Automated image
comparisons check that soft keys and the lower editing area remain intact on
representative pages.

### Opt-in low-battery shutdown requests

Automatic shutdown is **disabled by default**. When explicitly enabled, the
monitor requests shutdown through Machinista's existing power broker. That
broker follows the application's normal save-and-stop path before powering off.

Initial policy values are provisional starting points for the tested 3S pack:

| Filtered pack voltage | Sustained time | Action |
| --- | --- | --- |
| At or below 11.1 V | 15 seconds | Low-battery warning |
| At or below 10.8 V | 30 seconds | Critical warning; request shutdown if enabled |
| At or above 11.4 V | Median reaches threshold | Clear the latched low warning |

There is a 30-second startup grace period and a five-reading median filter.
Communication gaps reset low-voltage timers. Thresholds can be adjusted through
monitor command-line options.

The existing broker can refuse a request while recording, processing, updating,
or when the application is unavailable. The monitor reports a blocker and retries
every 15 seconds while the critical condition persists. It does not force a busy
application off. Once the broker accepts shutdown, reconnecting the charger does
not cancel that request.

## Hardware and validation status

The physical development setup is a Raspberry Pi 5 running the Machinista image,
a Waveshare UPS Module 3S, and three series-connected 2600 mAh 18650 cells.
Maschine MK3 is the selected controller for physical HUD evaluation.

| Area | Status as of December 10, 2026 |
| --- | --- |
| I²C access and voltage telemetry | Verified on the Pi 5 at address `0x41` |
| Signed current direction | Verified with charger connected and disconnected |
| Playback on battery | Observed on the physical setup |
| Background service and WebUI telemetry | Running and checked on the Pi |
| Controller HUD | Operator confirmed the HUD looks good on the physical MK3; individual warning states still need hardware checks |
| Other controller models | Shared rendering support and software checks; physical checks pending |
| Low-battery shutdown on the Pi | Critical threshold and accepted request observed; SSH disconnected; clean-stop/project-recovery check pending |
| Usable-energy percentage | Provisional 18.2 Wh usable budget from one apparently near-full run; repeatability pending |

The [discharge-test report](docs/UPS_VALIDATION.md) records the measured interval,
warning lead time, shutdown evidence, and remaining checks. Percentage requires
an explicit full-charge reference; no remaining-runtime estimate is implemented.

Automated checks cover signed readings, overflow/reset handling, session-energy
integration, fresh/stale status, warning timing, recovery, blocked/retried
shutdown requests, and controller rendering. The original focused run of 31 tests passed; the subsequent capacity/HUD/power
focused run of 45 tests also passed.

Broader Python discovery ran 1,594 tests: 1,479 passed, 106 were skipped, and nine
errored in the local macOS environment. Two OpenSSL-related cases passed when
rerun with OpenSSL 3; seven cases remain blocked by local Unix-socket permissions.
This is not a clean full-suite pass or evidence of Linux/ARM hardware coverage.
The repository's public-source audit also passed.

## Screenshots

These images come from the actual MK3 renderer with an original illustrative
project and simulated battery states. They are software previews, not photographs
or proof of physical USB, audio, or shutdown behavior.

![MK3 battery HUD on working screens](assets/screens/battery-hud-mk3/mk3-battery-layouts.png)

- [Battery-state comparison](assets/screens/battery-hud-mk3/mk3-battery-states.png)
- [Individual screenshots and capture notes](assets/screens/battery-hud-mk3/README.md)
- [Screenshot ZIP](assets/screens/battery-hud-mk3/mk3-battery-screenshots.zip)

Regenerate the MK3 previews from the repository root:

```sh
python3 -m tools.capture_battery_hud_mk3
```

## Measurement and operational limits

- **The gauge is approximate.** Its referenced percentage integrates battery
  power against a provisional 18.2 Wh usable budget. Missing data or a monitor
  restart invalidates the reference. The fallback gauge is a linear voltage
  display, affected by charging and load. No remaining-runtime calculation is
  implemented.
- **Idle does not mean full.** Small current, charger presence, and charge
  completion are different observations. No verified full-charge indicator is
  implemented.
- **Power is measured on the battery side.** It is not Pi 5 V output current or
  total charger input power.
- **Session totals reset when the monitor restarts.** They are approximate and
  exclude missing-data intervals. Small current fluctuations can accumulate in
  both charge and discharge counters.
- **28.86 Wh is nominal metadata for this test pack.** It is not measured usable
  capacity, and the current monitor defaults are specific to this setup.
- **Automatic shutdown can be blocked.** The software cannot guarantee completion
  before battery protection cuts power if a broker prerequisite remains unmet.
- **OS shutdown does not disconnect the UPS output.** Physical cutoff and
  automatic restart after external power returns are not implemented.
- **Deployment is manual.** Upstream application updates may replace locally
  overlaid files. There is no published fork image, OTA channel, or automated
  installer for these additions.

Installation, configuration, and removal are documented in
[UPS_MODULE_3S.md](docs/UPS_MODULE_3S.md). Hardware readers require `python3-smbus`
and enabled I²C; render previews use the project's Pillow-based display stack.

## Relationship to upstream and next steps

The intent is to keep the extension optional and make useful pieces suitable for
upstream discussion. A telemetry/UI contribution and a separate shutdown-policy
contribution would let each be reviewed independently.

Before opening a substantial upstream PR:

1. Discuss the proposed scope and status interface with the maintainer, including
   whether a generic UPS-provider boundary would be preferred.
2. Keep the development branch focused and review its changes against `beta`.
3. Complete physical MK3 display checks, verify clean shutdown and project
   recovery on the next boot, and repeat the discharge measurement.
4. Finish the dependency and source-notice review. The monitor's register settings
   reference Waveshare's published 3S V2 demo; identify that reference and verify
   applicable notices alongside the `python3-smbus` dependency.
5. Supply screenshots, repeatable tests, platform skips, and explicit hardware
   coverage according to [CONTRIBUTING.md](CONTRIBUTING.md).

Machinista is licensed under GPL-3.0-or-later. Contributions to this extension are
intended for submission under the same terms, with upstream attribution and
third-party notices preserved. See [LICENSE.md](LICENSE.md),
[LICENSING.md](LICENSING.md), and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
