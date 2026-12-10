# MK3 battery HUD previews

Actual native MK3 renderer output using an original illustrative project and
synthetic battery data. These are software previews, not physical hardware
screenshots or evidence of USB/audio/shutdown behavior. Each individual PNG
contains both 480×272 displays separated by a 16-pixel gutter. Summary sheets
add labels outside the display images. All states use the default Plus theme.

Regenerate from the repository root:

```sh
python3 -m tools.capture_battery_hud_mk3
```

These fixtures show the unreferenced voltage fallback, rather than the newer
energy-referenced percentage. Battery fill is a coarse voltage estimate over 10.8–12.36 V; no calibrated
state-of-charge percentage is implied. Warning/blocked scenarios are simulated.
No third-party audio, personal projects, telemetry logs or credentials are used.
The generated demonstration WAV is temporary and is not included in the output.
