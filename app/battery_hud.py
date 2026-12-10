"""Renderer-only battery chrome. No I/O, timers, or live Application mutations."""
from contextvars import ContextVar
from contextlib import contextmanager
from functools import wraps
import math

_active = ContextVar('battery_header_reserved', default=False)


@contextmanager
def reserve(value):
    token = _active.set(value is not None)
    try:
        yield
    finally:
        _active.reset(token)


def header_fit(x, y, width, limit, center=None):
    """Reflow header text into a smaller cell, keeping native-size glyphs."""
    if not _active.get() or not 14 <= y <= 22:
        return x, limit, center
    if limit is None:
        limit = width - 2 - x
    scale = (width - 18) / (width - 2)
    x = 1 + round((x - 1) * scale)
    limit = max(0, int(limit * scale))
    if center is not None:
        center = 1 + round((center - 1) * scale)
    return x, limit, center


def pin_offset():
    return 16 if _active.get() else 0


def snapshot(app):
    value = app.system_stats.get('ups')
    if value is None:
        return None
    # No energy totals or continuously varying current in render cache keys.
    good = bool(value.get('ok'))
    volts = value.get('voltage_v')
    level = None
    if good and isinstance(volts, (float, int)) and math.isfinite(volts):
        percent = value.get('battery_percent')
        if type(percent) in (int, float) and math.isfinite(percent) and 0 <= percent <= 100:
            level = max(0, min(4, round(percent / 25)))
        else:
            level = max(0, min(4, round((volts - 10.8) / (12.36 - 10.8) * 4)))
    return dict(level=level, state=value.get('state') if good else 'unknown',
                alert=value.get('battery_alert', 'normal') if good else 'unknown',
                notice=value.get('hud_notice', ''))


def state_with_battery(function):
    @wraps(function)
    def wrapped(app, *args, **kwargs):
        state = function(app, *args, **kwargs)
        state['battery_hud'] = snapshot(app)
        return state
    return wrapped


def mono(pixels, value, width=128):
    if value is None:
        return pixels
    p = bytearray(pixels)
    x = width - 15
    region = [p[y * width + xx] for y in range(14, 23) for xx in range(x, width - 1)]
    bg = int(sum(region) >= len(region) / 2)
    ink = 1 - bg
    def box(xx, yy, w, h, color, fill=True):
        for row in range(yy, yy + h):
            for col in range(xx, xx + w):
                if fill or row in (yy, yy + h - 1) or col in (xx, xx + w - 1):
                    p[row * width + col] = color
    box(x, 14, 14, 9, bg)
    box(x, 15, 11, 7, ink, False)
    box(x + 11, 17, 2, 3, ink)
    level = value.get('level')
    warning = value.get('alert') in ('low', 'critical') or bool(value.get('notice'))
    mark = '?' if level is None else '!' if warning else '+' if value.get('state') == 'charging' else ''
    if mark:
        from app.lcd_font import FONTS
        for yy, row in enumerate(FONTS['regular5'].get(mark, FONTS['regular5']['?'])):
            for xx, bit in enumerate(row):
                if bit == '1':
                    box(x + 3 + xx, 16 + yy, 1, 1, ink)
    elif level:
        box(x + 2, 17, min(7, level * 2), 3, ink)
    notice = value.get('notice', '')
    if notice:
        from app.lcd_font import FONTS
        glyphs = FONTS['regular5']
        box(2, 14, width - 19, 9, ink)
        cursor = 4
        for char in notice:
            rows = glyphs.get(char, glyphs[' '])
            if cursor + len(rows[0]) >= width - 18:
                break
            for yy, row in enumerate(rows):
                for xx, bit in enumerate(row):
                    if bit == '1':
                        box(cursor + xx, 16 + yy, 1, 1, bg)
            cursor += len(rows[0]) + 1
    return bytes(p)


def mikro_frame(function):
    @wraps(function)
    def wrapped(app, *args, **kwargs):
        value = snapshot(app)
        with reserve(value):
            pixels = function(app, *args, **kwargs)
        return mono(pixels, value)
    return wrapped


def mikro_state_frame(function):
    @wraps(function)
    def wrapped(state, *args, **kwargs):
        value = state.get('battery_hud')
        with reserve(value):
            pixels = function(state, *args, **kwargs)
        return mono(pixels, value)
    return wrapped


def color(images, value):
    if value is None:
        return images
    from PIL import ImageDraw
    from app.mk3_graphics import BG, INK, ACCENT, font
    from app.mk3_theme import resolve
    # Right-hand title row, below soft keys; never cover the encoder footer.
    right = images[1].copy()
    draw = ImageDraw.Draw(right)
    bg = resolve(BG)
    warning = value.get('alert') in ('low', 'critical') or bool(value.get('notice'))
    ink = '#ffb6a5' if warning else resolve(ACCENT)
    draw.rectangle((434, 33, 477, 57), fill=bg)
    draw.rectangle((439, 39, 468, 52), outline=ink, width=2)
    draw.rectangle((469, 43, 472, 48), fill=ink)
    level = value.get('level')
    mark = '?' if level is None else '!' if warning else ''
    if mark:
        draw.text((449, 37), mark, font=font(12, True), fill=ink)
    elif value.get('state') == 'charging':
        # Pixel-aligned bolt stays legible without relying on a font glyph.
        draw.polygon(((454, 41), (449, 46), (453, 46),
                      (451, 50), (459, 44), (455, 44), (457, 41)), fill=ink)
    elif level:
        draw.rectangle((443, 43, 442 + min(22, level * 6), 48), fill=ink)
    if value.get('notice'):
        draw.rectangle((16, 33, 385, 57), fill=bg)
        draw.text((21, 36), value['notice'], font=font(14, True), fill=resolve(INK))
    return images[0], right
