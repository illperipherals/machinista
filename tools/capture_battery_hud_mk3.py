"""Capture actual MK3 renderer output with original illustrative battery/project data."""
import argparse
import json
import math
from pathlib import Path
import struct
import tempfile
import wave
import zipfile

from PIL import Image, ImageDraw, ImageFont
from app.model import Application
from app.controller_inputs import ControllerInputs
from app.mk3_display import Mk3Renderer
from app.mk3_state import snapshot
from app.mk3_surface import Mk3Surface

ROOT = Path(__file__).resolve().parents[1]


def battery(voltage=12.08, current=-0.44, alert='normal', notice='', shutdown='armed', ok=True):
    return dict(ok=ok, voltage_v=voltage, current_a=current,
                battery_power_w=voltage*current, state='charging' if current > .03 else 'discharging',
                battery_alert=alert, hud_notice=notice, shutdown_state=shutdown,
                session_charged_wh=.12, session_discharged_wh=2.4)


def example(root):
    sample = root / 'samples/Library/Original demo.wav'
    sample.parent.mkdir(parents=True)
    with wave.open(str(sample), 'wb') as stream:
        stream.setparams((1, 2, 22050, 0, 'NONE', 'not compressed'))
        stream.writeframes(b''.join(struct.pack('<h', round(14000*math.exp(-8*(i % 11025)/22050)*math.sin(2*math.pi*110*i/22050))) for i in range(44100)))
    app = Application(root)
    app.controller_source = 'mk3'
    app.project['name'] = 'BATTERY HUD REVIEW'
    app.project['tempo'] = 124
    app.project['groups'][0]['name'] = 'Original demo kit'
    for pad, name in enumerate(('Kick', 'Snare', 'Closed hat', 'Open hat')):
        app.project['groups'][0]['pads'][pad].update(name=name, sample=str(sample), start=0, end=44100)
    for pad, ticks in ((0, (0,96,192,288)), (1, (96,288)), (2, tuple(range(0,384,48)))):
        for tick in ticks:
            app.put_note(pad, tick, dict(note=36+pad,velocity=104,length=24,probability=100))
    app.project['arrangement'] = dict(mode='CLIPS', clips=[
        dict(id=f'{i+1:032x}',group=0,pattern=0,start=i*384,length=384,offset=0) for i in range(4)])
    app.arranger_id = app.project['arrangement']['clips'][0]['id']
    app.playing = True
    app.clock_phase = 96
    app.control_level = 2
    app.page = 'PAD'
    app.system_stats.update(cpu=24, cpu_cores=[dict(id=i,percent=v) for i,v in enumerate((28,20,24,24))],
                            ram=dict(percent=18,used=720000000,total=4000000000),
                            storage=[dict(name='SD CARD',percent=16,used=5120000000,total=32000000000)])
    return app


def pair(renderer, surface):
    state = snapshot(surface)
    renderer.images(state)
    if renderer.waveforms.future is not None:
        renderer.waveforms.future.result(timeout=5)
    screens = renderer.images(state)
    result = Image.new('RGB', (976,272), '#29231e')
    for side, screen in enumerate(screens):
        result.paste(screen, (side*496,0))
    return result


def sheet(out, rows, filename, title):
    face_path = ROOT/'assets/fonts/DejaVuSans.ttf'
    title_font = ImageFont.truetype(str(face_path),22)
    label_font = ImageFont.truetype(str(face_path),17)
    small_font = ImageFont.truetype(str(face_path),13)
    image = Image.new('RGB', (2000,98+340*((len(rows)+1)//2)), '#24201d')
    draw = ImageDraw.Draw(image)
    draw.text((24,16),title,font=title_font,fill='#f4f0ec')
    draw.text((24,50),'Actual MK3 software renderer · illustrative data · native-size display pairs · no hardware capture',font=small_font,fill='#b7aaa0')
    for i,row in enumerate(rows):
        x=16+(i%2)*992; y=98+(i//2)*340
        draw.text((x,y),row['label'],font=label_font,fill='#f4f0ec')
        draw.text((x,y+24),row['detail'],font=small_font,fill='#b7aaa0')
        with Image.open(out/row['file']) as pair_image:
            image.paste(pair_image,(x,y+49))
    image.save(out/filename)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=ROOT/'assets/screens/battery-hud-mk3')
    out=parser.parse_args().out;out.mkdir(parents=True,exist_ok=True)
    states = [
        ('normal','Normal / playing','Coarse voltage estimate; transport stays on the left.',battery()),
        ('charging','Charging','Lightning bolt in the battery icon.',battery(12.32,.08)),
        ('low','Low battery / entry notice','Five-second title notice; editing controls remain visible.',battery(11.05,-.48,'low','LOW BATTERY')),
        ('low-settled','Low battery / notice cleared','Warning icon remains after the title notice clears.',battery(11.05,-.48,'low')),
        ('critical','Critical battery','Persistent title warning.',battery(10.78,-.52,'critical','CRITICAL BATTERY')),
        ('blocked','Shutdown blocked','Persistent blocker notice; no claim that shutdown succeeded.',battery(10.78,-.52,'critical','SHUTDOWN BLOCKED','blocked')),
        ('shutting-down','Shutdown requested','Save-and-shutdown request has been accepted.',battery(10.78,-.52,'critical','SHUTTING DOWN','requested')),
        ('unavailable','Telemetry unavailable','Question mark replaces the estimated fill.',battery(ok=False)),
    ]
    state_rows=[];layout_rows=[]
    with tempfile.TemporaryDirectory() as directory:
        app=example(Path(directory));surface=Mk3Surface(app,ControllerInputs(app));renderer=Mk3Renderer()
        try:
            for slug,label,detail,status in states:
                app.system_stats['ups']=status
                filename=f'mk3-battery-{slug}.png';pair(renderer,surface).save(out/filename)
                state_rows.append(dict(file=filename,label=label,detail=detail))
            app.system_stats['ups']=battery()
            for slug,page,label in [('pad','PAD','Sound controls'),('sampling','SAMPLING','Sampling'),('browser','BROWSE','Browser'),('events','PATTERN GRID','Pattern editor'),('arranger','CLIP ARRANGER','Clip arranger'),('system','SYSTEM','System')]:
                app.page=page
                filename=f'mk3-layout-{slug}.png';pair(renderer,surface).save(out/filename)
                layout_rows.append(dict(file=filename,label=label,detail='Same normal battery status across working screens.'))
        finally:
            renderer.close()
    sheet(out,state_rows,'mk3-battery-states.png','MK3 battery HUD / state comparison')
    sheet(out,layout_rows,'mk3-battery-layouts.png','MK3 battery HUD / working screens')
    (out/'manifest.json').write_text(json.dumps(dict(renderer='app.mk3_display.Mk3Renderer',hardware_capture=False,illustrative_data=True,states=state_rows,layouts=layout_rows),indent=2)+'\n')
    (out/'README.md').write_text('''# MK3 battery HUD previews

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
''')
    archive=out/'mk3-battery-screenshots.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as bundle:
        for file in sorted(out.iterdir()):
            if file.suffix in ('.png','.json','.md'):
                bundle.write(file,file.name)
    print(f'Generated {len(state_rows)+len(layout_rows)} display pairs, two comparison sheets, and ZIP: {out}')


if __name__=='__main__':
    main()
