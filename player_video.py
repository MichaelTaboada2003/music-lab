"""
player_video.py
===============
Dibuja el Formato Reproductor del video: el mismo reproductor de la web, cuadro
a cuadro. Las medidas, colores y curvas salen de ``static/style.css`` (en px de
CSS, multiplicadas por ``scale``), la paleta de ``player.js`` y las luces de
``visualizer.js``; si el reproductor cambia de aspecto, se cambia aquí igual.

Todo es función del instante pedido: el mismo ``t`` da siempre el mismo cuadro,
venga de la exportación o de la vista previa del estudio.
"""

import colorsys
import math
import re
import subprocess
import threading
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

_FONTS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
_UI_FONT = _FONTS_DIR / "Manrope.ttf"
_DISPLAY_FONT = _FONTS_DIR / "SpaceGrotesk.ttf"

# ---- Tokens de style.css ----
TEXT = (244, 244, 246)
TEXT_DIM = (155, 155, 164)
TEXT_FAINT = (128, 128, 138)
ACCENT = (30, 215, 96)
ACCENT_2 = (23, 184, 80)
PLAY_ICON = (4, 20, 10)
WORD_IDLE = (90, 90, 90)
WORD_ACTIVE = (143, 143, 143)

# ---- Composición (px sobre 1920x1080) ----
BASE_SIZE = (1920, 1080)
CSS_SCALE = 1.86          # agranda la tarjeta de 290 px hasta llenar el alto
MARGIN = 40
CARD_CSS_WIDTH = 290
GAP_CSS = 20
CARD_RADIUS_CSS = 26

# ---- Letra ----
SCROLL_SECONDS = 0.5      # .k-scroll
LINE_SECONDS = 0.4        # .k-line
CUE_MIN_GAP = 4.0
CUE_SECONDS = 3.0
# (opacidad, desenfoque en px de CSS, escala)
LINE_FUTURE = (0.30, 2.4, 0.90)
LINE_PAST = (0.22, 2.4, 0.90)
LINE_NEXT = (0.72, 0.0, 0.96)
LINE_ACTIVE = (1.0, 0.0, 1.0)
LINE_HIDDEN = (0.0, 2.4, 0.90)
SINGLE_LINE_SIZES = (64, 60, 56, 52, 48, 44, 40, 36, 32)
SINGLE_LINE_ROWS = 3

# ---- Fondo ----
# Las luces son degradados enormes: se calculan en pequeño y se amplían.
_LOW = (240, 135)
BACKGROUND_FPS = 30
_ANALYSIS_RATE = 60
_ANALYSIS_SR = 44100


# ------------------------------------------------------------
# Curvas CSS
# ------------------------------------------------------------
def _bezier(x1, y1, x2, y2):
    def curve(t, a, b):
        inv = 1.0 - t
        return 3 * inv * inv * t * a + 3 * inv * t * t * b + t ** 3

    @lru_cache(maxsize=4096)
    def ease(progress):
        if progress <= 0.0:
            return 0.0
        if progress >= 1.0:
            return 1.0
        low, high = 0.0, 1.0
        for _ in range(24):
            mid = (low + high) / 2
            if curve(mid, x1, x2) < progress:
                low = mid
            else:
                high = mid
        return curve((low + high) / 2, y1, y2)

    return ease


ease_scroll = _bezier(0.22, 0.61, 0.36, 1.0)
ease_css = _bezier(0.25, 0.1, 0.25, 1.0)


class _Track:
    """Valor animado por transiciones CSS: cada cambio parte del valor que
    hubiera en pantalla, aunque la transición anterior no haya terminado."""

    def __init__(self, initial, events, seconds, ease):
        self.seconds, self.ease = seconds, ease
        self.times, self.origins, self.targets = [], [], []
        self.initial = np.asarray(initial, dtype=float)
        for moment, target in events:
            origin = self.at(moment)
            self.times.append(moment)
            self.origins.append(origin)
            self.targets.append(np.asarray(target, dtype=float))

    def at(self, t):
        index = bisect_right(self.times, t) - 1
        if index < 0:
            return self.initial
        progress = self.ease((t - self.times[index]) / self.seconds)
        if progress >= 1.0:
            return self.targets[index]
        origin = self.origins[index]
        return origin + (self.targets[index] - origin) * progress


# ------------------------------------------------------------
# Texto e iconos
# ------------------------------------------------------------
@lru_cache(maxsize=256)
def _font(path, size, weight):
    try:
        font = ImageFont.truetype(str(path), size)
        font.set_variation_by_axes([weight])
        return font
    except OSError:
        # Sin las fuentes del proyecto el video sigue saliendo, con las del sistema.
        from tiktok_generator import FONT_FAMILIES, _load_font

        return _load_font(FONT_FAMILIES["modern"]["bold" if weight >= 600 else "normal"], round(size))


def _advance(text, font, tracking=0.0):
    return font.getlength(text) + tracking * max(0, len(text) - 1)


def _draw_text(draw, x, top, line_height, text, font, fill, tracking=0.0):
    """Texto con la línea base donde la pone el navegador (interlineado repartido)."""
    ascent, descent = font.getmetrics()
    baseline = top + (line_height - (ascent + descent)) / 2 + ascent
    if not tracking:
        draw.text((x, baseline), text, font=font, fill=fill, anchor="ls")
        return
    for index, char in enumerate(text):
        offset = font.getlength(text[:index + 1]) - font.getlength(char)
        draw.text((x + offset + tracking * index, baseline), char, font=font, fill=fill, anchor="ls")


def _ellipsize(text, font, max_width, tracking=0.0):
    if _advance(text, font, tracking) <= max_width:
        return text
    while text and _advance(text.rstrip() + "…", font, tracking) > max_width:
        text = text[:-1]
    return text.rstrip() + "…"


_PATH_TOKEN = re.compile(r"[MmLlHhVvAaZz]|-?(?:\d+\.\d+|\.\d+|\d+)")


def _arc_points(x1, y1, radius, large, sweep, x2, y2):
    """Arco SVG circular entre dos puntos, como polilínea."""
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    half = math.hypot(dx, dy)
    if not half:
        return []
    radius = max(radius, half)
    factor = math.sqrt(max(0.0, radius ** 2 - half ** 2)) / half
    if large == sweep:
        factor = -factor
    cx = (x1 + x2) / 2 + factor * dy
    cy = (y1 + y2) / 2 - factor * dx
    begin, end = math.atan2(y1 - cy, x1 - cx), math.atan2(y2 - cy, x2 - cx)
    if sweep and end < begin:
        end += 2 * math.pi
    if not sweep and end > begin:
        end -= 2 * math.pi
    return [
        (cx + radius * math.cos(begin + (end - begin) * k / 16),
         cy + radius * math.sin(begin + (end - begin) * k / 16))
        for k in range(1, 17)
    ]


@lru_cache(maxsize=64)
def _svg_polylines(path):
    tokens = _PATH_TOKEN.findall(path)
    lines, current, x, y, command, i = [], [], 0.0, 0.0, "", 0
    while i < len(tokens):
        if tokens[i].isalpha():
            command = tokens[i]
            i += 1
        if command in "Zz":
            current.append(current[0])
            continue
        relative, kind = command.islower(), command.upper()
        count = {"M": 2, "L": 2, "H": 1, "V": 1, "A": 7}[kind]
        args = [float(token) for token in tokens[i:i + count]]
        i += count
        ox, oy = (x, y) if relative else (0.0, 0.0)
        if kind == "A":
            nx, ny = ox + args[5], oy + args[6]
            current.extend(_arc_points(x, y, args[0], bool(args[3]), bool(args[4]), nx, ny))
        else:
            nx = ox + args[0] if kind != "V" else x
            ny = oy + args[-1] if kind != "H" else y
            if kind == "M":
                current = []
                lines.append(current)
                command = "l" if relative else "L"
            current.append((nx, ny))
        x, y = nx, ny
    return lines


ICONS = {
    "shuffle": ("M16 3h5v5", "M4 20L21 3", "M21 16v5h-5", "M15 15l6 6", "M4 4l5 5"),
    "previous": ("M7 6v12", "M18 6l-6 6l6 6"),
    "next": ("M6 6l6 6l-6 6", "M17 5v13"),
    "repeat": ("M17 2l4 4l-4 4", "M3 11v-1a4 4 0 0 1 4 -4h14", "M7 22l-4 -4l4 -4", "M21 13v1a4 4 0 0 1 -4 4h-14"),
    "volume": (
        "M6 15h-2a1 1 0 0 1 -1 -1v-4a1 1 0 0 1 1 -1h2l3.5 -4.5a.8 .8 0 0 1 1.5 .5v14a.8 .8 0 0 1 -1.5 .5l-3.5 -4.5",
        "M15 8a5 5 0 0 1 0 8",
    ),
    "muted": (
        "M6 15h-2a1 1 0 0 1 -1 -1v-4a1 1 0 0 1 1 -1h2l3.5 -4.5a.8 .8 0 0 1 1.5 .5v14a.8 .8 0 0 1 -1.5 .5l-3.5 -4.5",
        "M16 9l5 6", "M21 9l-5 6",
    ),
}


def _icon_mask(name, size, stroke):
    """Icono de trazo redondeado (viewBox 24x24) a partir de los SVG de la web."""
    over = 4
    pixels = max(1, round(size)) * over
    unit = pixels / 24
    mask = Image.new("L", (pixels, pixels), 0)
    draw = ImageDraw.Draw(mask)
    radius = stroke * unit / 2
    for path in ICONS[name]:
        for line in _svg_polylines(path):
            points = [(px * unit, py * unit) for px, py in line]
            draw.line(points, fill=255, width=max(1, round(radius * 2)))
            for px, py in points:
                draw.ellipse((px - radius, py - radius, px + radius, py + radius), fill=255)
    return mask.resize((pixels // over, pixels // over), Image.Resampling.LANCZOS)


def _rounded_mask(size, radius, over=4):
    mask = Image.new("L", (size[0] * over, size[1] * over), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, size[0] * over - 1, size[1] * over - 1), radius=radius * over, fill=255)
    return mask.resize(size, Image.Resampling.LANCZOS)


def _vertical_ramp(size, top, bottom):
    ramp = np.linspace(0.0, 1.0, size[1])[:, None, None]
    pixels = np.asarray(top) + (np.asarray(bottom) - np.asarray(top)) * ramp
    return Image.fromarray(np.broadcast_to(np.rint(pixels).astype(np.uint8), (size[1], size[0], 3)).copy())


# ------------------------------------------------------------
# Paleta (player.js: _sampleArtworkPalette, visualizer.js: _paletteFromArtwork)
# ------------------------------------------------------------
def _js_round(value):
    return math.floor(value + 0.5)


def _hsl(hue, saturation, lightness):
    rgb = colorsys.hls_to_rgb((hue % 360) / 360, min(100, lightness) / 100, min(100, saturation) / 100)
    return tuple(_js_round(channel * 255) for channel in rgb)


def _to_hsl(rgb):
    hue, light, saturation = colorsys.rgb_to_hls(*(channel / 255 for channel in rgb))
    return hue * 360, saturation * 100, light * 100


def _vivid(rgb, min_saturation, target_light):
    hue, saturation, light = _to_hsl(rgb)
    return _hsl(hue, max(saturation * 1.15, min_saturation), min(68, max(36, light, target_light)))


def _artwork_colors(cover):
    pixels = np.asarray(cover.convert("RGB").resize((28, 28), Image.Resampling.BILINEAR), dtype=float).reshape(-1, 3)
    buckets = {}
    for color in pixels:
        chroma = color.max() - color.min()
        luminance = float(color @ (0.2126, 0.7152, 0.0722))
        if luminance < 28 or luminance > 238 or chroma < 22:
            continue
        weight = 1 + chroma / 80
        bucket = buckets.setdefault(tuple(_js_round(channel / 40) for channel in color), [np.zeros(3), 0.0])
        bucket[0] += color * weight
        bucket[1] += weight
    ranked = [total / weight for total, weight in sorted(buckets.values(), key=lambda item: -item[1])]
    if not ranked:
        return None
    colors = ranked[:1]
    for candidate in ranked[1:]:
        if len(colors) == 3:
            break
        if all(np.linalg.norm(color - candidate) > 78 for color in colors):
            colors.append(candidate)
    while len(colors) < 3:
        offset = (36, -24, 58) if len(colors) == 1 else (-28, 48, 20)
        colors.append(np.clip(colors[0] + offset, 24, 238))
    return colors


def _palette(cover, title, artist):
    colors = _artwork_colors(cover) if cover is not None else None
    if colors:
        primary = _vivid(colors[0], 78, 56)
        chosen = (
            primary, _vivid(colors[1], 75, 58), _vivid(colors[2], 70, 52),
            _hsl(_to_hsl(primary)[0] + 160, 90, 66),
        )
    else:
        # Mismo hash que la web, para que una canción sin portada conserve su tono.
        seed = 0
        for char in "::".join(filter(None, (title or "Music Lab Ambient", artist))):
            seed = (seed * 31 + ord(char)) & 0xFFFFFFFF
        seed = abs(seed - 0x100000000 if seed & 0x80000000 else seed)
        hue = seed % 360
        chosen = (_hsl(hue, 92, 58), _hsl(hue + 40 + seed % 35, 88, 60),
                  _hsl(hue + 110 + seed % 50, 84, 56), _hsl(hue + 180, 94, 68))
    return np.array(chosen, dtype=np.float32) / 255


# ------------------------------------------------------------
# Reacción a la música (visualizer.js)
# ------------------------------------------------------------
# color, x, y, ax, ay, fx, fy, tamaño, estirado, alfa, banda, graves
_BLOBS = (
    (0, 0.12, 0.16, 0.10, 0.08, 0.07, 0.05, 0.95, 0.78, 0.34, 1, 0.9),
    (1, 0.90, 0.86, 0.09, 0.09, 0.06, 0.08, 1.00, 0.72, 0.32, 3, 0.7),
    (2, 0.62, 0.30, 0.20, 0.16, 0.13, 0.10, 0.62, 0.55, 0.42, 5, 1.0),
    (0, 0.30, 0.72, 0.22, 0.14, 0.11, 0.15, 0.58, 0.50, 0.40, 2, 1.1),
    (1, 0.50, 0.50, 0.26, 0.20, 0.09, 0.12, 0.50, 0.62, 0.36, 7, 0.6),
    (3, 0.72, 0.62, 0.18, 0.20, 0.19, 0.16, 0.30, 0.85, 0.38, 11, 0.2),
    (3, 0.20, 0.40, 0.16, 0.18, 0.17, 0.21, 0.26, 0.80, 0.34, 13, 0.2),
)


class Motion:
    """Estado de las luces en cada instante. Sin audio, respiran solas."""

    def __init__(self, samples=None):
        self.rings = []
        if samples is None or len(samples) < 1024:
            self.count = 0
            return
        self._analyse(samples)

    def _analyse(self, samples):
        # AnalyserNode con fftSize 512, ventana Blackman, suavizado 0.76 y rango
        # de -100 a -30 dB, leído a 60 Hz.
        hop = _ANALYSIS_SR // _ANALYSIS_RATE
        padded = np.concatenate([np.zeros(512, np.float32), samples])
        count = len(samples) // hop + 1
        starts = np.minimum(np.arange(count) * hop, len(padded) - 512)
        n = np.arange(512)
        window = (0.42 - 0.5 * np.cos(2 * np.pi * n / 512) + 0.08 * np.cos(4 * np.pi * n / 512)).astype(np.float32)
        spectrum = np.empty((count, 256), np.float32)
        rms = np.empty(count, np.float32)
        for begin in range(0, count, 2048):
            chunk = padded[starts[begin:begin + 2048, None] + n]
            rms[begin:begin + 2048] = np.sqrt(np.mean(chunk[:, 256:] ** 2, axis=1))
            spectrum[begin:begin + 2048] = np.abs(np.fft.rfft(chunk * window, axis=1))[:, :256] / 512
        previous = np.zeros(256, np.float32)
        for index in range(count):
            previous = previous * 0.76 + spectrum[index] * 0.24
            spectrum[index] = previous
        level = np.clip((20 * np.log10(np.maximum(spectrum, 1e-9)) + 100) / 70, 0, 1)
        flux = np.maximum(0, np.diff(level, axis=0, prepend=np.zeros((1, 256), np.float32))).sum(axis=1)
        flux = np.clip(flux / (256 * 0.15), 0, 1)
        raw = {
            "bass": level[:, :14].mean(axis=1), "low": level[:, 14:52].mean(axis=1),
            "high": level[:, 52:118].mean(axis=1), "air": level[:, 118:].mean(axis=1),
            "rms": rms, "flux": flux,
        }
        bands = level.reshape(count, 16, 16).mean(axis=2)
        self._integrate(count, {name: values.tolist() for name, values in raw.items()}, bands)

    def _integrate(self, count, raw, bands):
        dt = 1 / _ANALYSIS_RATE

        def rates(attack, release):
            return 1 - math.exp(-attack * dt), 1 - math.exp(-release * dt)

        def smooth(value, target, pair):
            return value + (target - value) * pair[0 if target > value else 1]

        speeds = {"bass": rates(20, 5), "low": rates(16, 4), "high": rates(14, 3.5),
                  "air": rates(12, 3), "rms": rates(18, 4.2), "flux": rates(22, 10)}
        energy_rate, kick_rate = rates(14, 3.5), rates(38, 6.5)
        floor_rate, band_rate, blob_rate = rates(1.5, 0.9), rates(22, 6.5), rates(16, 3.8)
        value = dict.fromkeys(speeds, 0.0)
        energy = kick = clock = cooldown = 0.0
        floor = 0.05
        band = np.zeros(16)
        level = np.zeros(len(_BLOBS))
        picks = [spec[10] for spec in _BLOBS]
        bass_gain = np.array([spec[11] for spec in _BLOBS])
        spin = np.array([(1 if i % 2 == 0 else -1) * (0.035 + i * 0.012) for i in range(len(_BLOBS))])
        rotation = np.arange(len(_BLOBS)) * 0.9
        rng = np.random.default_rng(7)
        self.count = count
        self.scalars = np.empty((count, 4), np.float32)   # energía, golpe, reloj, cambio
        self.levels = np.empty((count, len(_BLOBS)), np.float32)
        self.rotations = np.empty((count, len(_BLOBS)), np.float32)
        for i in range(count):
            for name, pair in speeds.items():
                value[name] = smooth(value[name], raw[name][i], pair)
            band += (bands[i] - band) * np.where(bands[i] > band, band_rate[0], band_rate[1])
            target = min(1.0, (value["bass"] * 1.9 + value["low"] * 1.3 + value["high"] * 1.1
                               + value["air"] * 0.8 + value["rms"] * 1.5) / 6)
            energy = smooth(energy, target, energy_rate)
            punch = min(1.2, max(0.0, (raw["bass"][i] - floor) * 5 + raw["flux"][i] * 1.2))
            before, kick = kick, smooth(kick, punch, kick_rate)
            floor = smooth(floor, value["bass"], floor_rate)
            clock += dt * (0.90 + energy * 1.70 + kick * 1.40)
            goal = np.clip(band[picks] * 1.15 + value["bass"] * bass_gain * 0.8, 0, 1.3)
            level = level + (goal - level) * np.where(goal > level, blob_rate[0], blob_rate[1])
            rotation = rotation + spin * dt * (0.8 + energy * 1.6 + kick)
            cooldown = max(0.0, cooldown - dt)
            if cooldown == 0 and kick > 0.55 and kick > before:
                lead = _BLOBS[2 + int(rng.integers(len(_BLOBS) - 3))]
                self.rings.append((i * dt, lead[1], lead[2], 0.18 + min(1.0, kick) * 0.18))
                cooldown = 0.20
            self.scalars[i] = energy, kick, clock, value["flux"]
            self.levels[i] = level
            self.rotations[i] = rotation

    def at(self, t):
        if not self.count:
            breath = 0.36 + 0.05 * math.sin(t * 0.9)
            index = np.arange(len(_BLOBS))
            spin = np.where(index % 2 == 0, 1, -1) * (0.035 + index * 0.012)
            return (breath, 0.0, t * 1.5, 0.0), np.full(len(_BLOBS), 0.45), index * 0.9 + spin * t * 1.4, []
        i = min(self.count - 1, max(0, round(t * _ANALYSIS_RATE)))
        now = i / _ANALYSIS_RATE
        active = [ring for ring in self.rings if 0 <= now - ring[0] < 1.4][-4:]
        return (tuple(float(v) for v in self.scalars[i]), self.levels[i], self.rotations[i],
                [(now - moment, x, y, alpha) for moment, x, y, alpha in active])


@lru_cache(maxsize=2)
def _motion_for(path, mtime_ns):
    command = ["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-vn", "-ac", "1",
               "-ar", str(_ANALYSIS_SR), "-f", "f32le", "-"]
    try:
        raw = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=120, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return Motion()
    return Motion(np.frombuffer(raw[: len(raw) // 4 * 4], dtype=np.float32))


def motion_for(audio_path):
    """Análisis de la canción (se guarda el de las dos últimas)."""
    if not audio_path:
        return Motion()
    path = Path(audio_path)
    try:
        return _motion_for(str(path), path.stat().st_mtime_ns)
    except OSError:
        return Motion()


# ------------------------------------------------------------
# Letra
# ------------------------------------------------------------
class _Line:
    """Un verso ya maquetado: máscara del texto y posición de cada palabra."""

    def __init__(self, line, font, line_height, max_width):
        words = line.get("words") or [{"text": line.get("text"), "start": line.get("start"), "end": line.get("end")}]
        self.start = float(line.get("start") or 0)
        self.end = float(line.get("end") or self.start)
        self.words = []
        texts = [str(word.get("text") or "") for word in words]
        widths = [font.getlength(text) for text in texts]
        space = font.getlength(" ")
        rows = _balanced_rows(widths, space, max_width)
        row_widths = [sum(widths[i] for i in row) + space * (len(row) - 1) for row in rows]
        self.pad = round(line_height * 0.25)
        self.width = math.ceil(max(row_widths, default=1)) + 2 * self.pad
        self.height = round(len(rows) * line_height) + 2 * self.pad
        self.text_height = len(rows) * line_height
        self.mask = Image.new("L", (self.width, self.height), 0)
        draw = ImageDraw.Draw(self.mask)
        self.row_edges = [self.pad + index * line_height for index in range(len(rows))] + [self.height]
        self.row_edges[0] = 0
        for row_index, row in enumerate(rows):
            x = (self.width - row_widths[row_index]) / 2
            for i in row:
                _draw_text(draw, x, self.pad + row_index * line_height, line_height, texts[i], font, 255)
                start = float(words[i].get("start") or self.start)
                end = float(words[i].get("end") or start)
                self.words.append((row_index, x, x + widths[i], start, end))
                x += widths[i] + space
        self.settled = {}

    def shaped(self, blur, scale):
        """Máscara escalada y desenfocada; solo se guardan los estados de reposo."""
        key = (round(blur, 3), round(scale, 4))
        if key in self.settled:
            return self.settled[key]
        mask = self.mask
        margin = math.ceil(blur * 3)
        if scale != 1.0:
            mask = mask.resize((max(1, round(self.width * scale)), max(1, round(self.height * scale))),
                               Image.Resampling.BICUBIC)
        if margin:
            mask = ImageOps.expand(mask, margin).filter(ImageFilter.GaussianBlur(blur))
        return mask

    def keep(self, blur, scale):
        self.settled[(round(blur, 3), round(scale, 4))] = self.shaped(blur, scale)

    def paint(self, size, scale, t, idle):
        """Color de la línea: verde hasta donde va la voz, gris después."""
        if t >= self.words[-1][4]:
            return Image.new("RGB", size, ACCENT)
        layer = Image.new("RGB", size, idle)
        if t <= self.words[0][3]:
            return layer
        draw = ImageDraw.Draw(layer)
        margin_x = (size[0] - self.width * scale) / 2
        margin_y = (size[1] - self.height * scale) / 2
        for row, left, right, start, end in self.words:
            if t <= start:
                continue
            progress = 1.0 if t >= end else (t - start) / max(0.001, end - start)
            # El primer y último trazo de la palabra pueden sobresalir un pelo.
            x0 = margin_x + (left - 2) * scale
            x1 = margin_x + (left + (right - left) * progress + (2 if progress >= 1 else 0)) * scale
            y0 = margin_y + self.row_edges[row] * scale
            y1 = margin_y + self.row_edges[row + 1] * scale
            if x1 > x0:
                draw.rectangle((round(x0), round(y0), round(x1) - 1, round(y1)), fill=ACCENT)
        return layer


def _greedy_rows(widths, space, limit):
    rows, current, used = [], [], 0.0
    for index, width in enumerate(widths):
        extra = width if not current else width + space
        if current and used + extra > limit:
            rows.append(current)
            current, used, extra = [], 0.0, width
        current.append(index)
        used += extra
    if current:
        rows.append(current)
    return rows


def _balanced_rows(widths, space, max_width):
    """``text-wrap: balance``: las mismas filas, con el ancho más parejo posible."""
    rows = _greedy_rows(widths, space, max_width)
    if len(rows) < 2:
        return rows
    low, high = max(widths), max_width
    for _ in range(18):
        middle = (low + high) / 2
        if len(_greedy_rows(widths, space, middle)) <= len(rows):
            high = middle
        else:
            low = middle
    return _greedy_rows(widths, space, high)


class _Lyrics:
    """La columna de letra completa: maquetación, desplazamiento y estados."""

    def __init__(self, stanzas, flow, start, end, scale, view):
        self.scale = scale
        self.view_w, self.view_h = view
        self.lines, self.centers = [], []
        self.opening = start or 0.0
        text_width = self.view_w - 16 * scale
        cursor = 0.0
        for stanza in stanzas:
            kept = [line for line in stanza if line and self._inside(line, start, end)]
            for line in kept:
                item = self._layout(line, flow, text_width)
                box = item.text_height + 18 * scale
                self.lines.append(item)
                self.centers.append(cursor + box / 2)
                cursor += box if flow != "line" else self.view_h * 0.62
            if kept and flow != "line":
                cursor += 26 * scale
        future, past = (LINE_FUTURE, LINE_PAST) if flow != "line" else (LINE_HIDDEN, LINE_HIDDEN)
        self.starts = [line.start for line in self.lines]
        self.styles = []
        for index, line in enumerate(self.lines):
            events = [(line.start, LINE_ACTIVE)]
            if index + 1 < len(self.lines):
                events.append((max(line.start, self.lines[index + 1].start), past))
            self.styles.append(_Track(LINE_NEXT if index == 0 else future, events, LINE_SECONDS, ease_css))
            for style in {future, past}:
                if style[0]:
                    line.keep(style[1] * scale, style[2])
        self.scroll = _Track(
            [self.centers[0] if self.centers else 0.0],
            [(line.start, [center]) for line, center in zip(self.lines, self.centers)][1:],
            SCROLL_SECONDS, ease_scroll,
        )
        fade = np.interp(np.linspace(0, 1, round(self.view_h)), (0, 0.24, 0.76, 1), (0, 255, 255, 0))
        self.fade = Image.fromarray(np.broadcast_to(
            np.rint(fade).astype(np.uint8)[:, None], (len(fade), 2600)).copy())

    @staticmethod
    def _inside(line, start, end):
        return not (start is not None and float(line.get("end") or 0) <= start) and not (
            end is not None and float(line.get("start") or 0) >= end)

    def _layout(self, line, flow, text_width):
        if flow != "line":
            size = min(34.4, max(19.2, 0.046 * (self.view_w / self.scale + 88)))
            return _Line(line, _font(_UI_FONT, size * self.scale, 700), size * 1.4 * self.scale, text_width)
        words = [str(word.get("text") or "") for word in line.get("words") or [{"text": line.get("text")}]]
        for size in SINGLE_LINE_SIZES:
            font = _font(_UI_FONT, size * self.scale, 700)
            widths = [font.getlength(word) for word in words]
            if max(widths) <= text_width and len(
                    _greedy_rows(widths, font.getlength(" "), text_width)) <= SINGLE_LINE_ROWS:
                break
        return _Line(line, font, size * 1.24 * self.scale, text_width)

    def draw(self, image, left, top, t):
        if not self.lines:
            return
        offset = self.view_h / 2 - float(self.scroll.at(t)[0])
        current = bisect_right(self.starts, t) - 1
        for index, line in enumerate(self.lines):
            center = self.centers[index] + offset
            reach = line.height / 2 + 8 * self.scale
            if center + reach < 0 or center - reach > self.view_h:
                continue
            opacity, blur, scale = (float(value) for value in self.styles[index].at(t))
            if opacity < 0.004:
                continue
            mask = line.shaped(blur * self.scale, scale)
            x = round(self.view_w / 2 - mask.width / 2)
            y = round(center - mask.height / 2)
            clip = (max(0, y), min(round(self.view_h), y + mask.height))
            if clip[1] <= clip[0]:
                continue
            color = line.paint(mask.size, scale, t, WORD_ACTIVE if index == current else WORD_IDLE)
            if clip != (y, y + mask.height):
                box = (0, clip[0] - y, mask.width, clip[1] - y)
                mask, color = mask.crop(box), color.crop(box)
            if clip[0] < 0.24 * self.view_h or clip[1] > 0.76 * self.view_h:
                mask = ImageChops.multiply(mask, self.fade.crop((0, clip[0], mask.width, clip[1])))
            if opacity < 0.999:
                mask = mask.point([round(value * opacity) for value in range(256)])
            image.paste(color, (round(left) + x, round(top) + clip[0]), mask)

    def cue(self, t):
        """Opacidad de cada punto de la cuenta 3-2-1, o None fuera de ella."""
        index = bisect_right(self.starts, t - 0.2)
        if index >= len(self.lines):
            return None
        begin = self.lines[index].start
        silence = begin - (self.lines[index - 1].end if index else self.opening)
        wait = begin - t
        if silence < CUE_MIN_GAP or wait > CUE_SECONDS:
            return None
        shown = min(1.0, (CUE_SECONDS - wait) / 0.2) * min(1.0, (wait + 0.2) / 0.2)
        # Los puntos se apagan de derecha a izquierda: 3, 2, 1.
        return [shown * (1 - 0.8 * ease_css(min(1.0, max(0.0, (dot - wait) / 0.2)))) for dot in (0, 1, 2)]


# ------------------------------------------------------------
# Escena
# ------------------------------------------------------------
def _format_clock(seconds):
    seconds = max(0, int(seconds or 0))
    return f"{seconds // 60}:{seconds % 60:02d}"


class PlayerScene:
    def __init__(self, title=None, artist=None, cover_path=None, audio_volume=1.0,
                 video_size=BASE_SIZE, motion=None):
        self.width, self.height = video_size
        self.k = self.width / BASE_SIZE[0]
        self.s = CSS_SCALE * self.k
        self.motion = motion or Motion()
        self.volume = max(0.0, min(1.0, float(audio_volume)))
        self._lock = threading.Lock()
        self._lyrics = {}
        self._last = (None, None)
        self._ahead = None
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fondo-reproductor")
        try:
            self.cover = Image.open(cover_path).convert("RGB") if cover_path else None
        except (OSError, ValueError):
            self.cover = None
        self.palette = _palette(self.cover, title, artist)

        margin = round(MARGIN * self.k)
        card_w = round(CARD_CSS_WIDTH * self.s)
        self.card = (margin, margin, margin + card_w, self.height - margin)
        self.stage = (margin + card_w + round(GAP_CSS * self.s), margin, self.width - margin, self.height - margin)
        curve = margin + math.ceil(CARD_RADIUS_CSS * self.s)
        self.open_areas = (
            (0, 0, self.width, curve), (0, self.height - curve, self.width, self.height),
            *((left, curve, right, self.height - curve) for left, right in (
                (0, margin + 1), (self.card[2] - 1, self.stage[0] + 1), (self.stage[2] - 1, self.width))),
        )
        self._prepare_background()
        self._prepare_card(title or "Sin título", artist or "")
        self._prepare_stage()

    # ---- Fondo ----
    def _low_box(self, box):
        fx, fy = _LOW[0] / self.width, _LOW[1] / self.height
        return box[0] * fx, box[1] * fy, box[2] * fx, box[3] * fy

    def _prepare_background(self):
        w, h = _LOW
        self.gx, self.gy = np.meshgrid((np.arange(w) + 0.5) / w, (np.arange(h) + 0.5) / h)
        gx, gy = self.gx.astype(np.float32), self.gy.astype(np.float32)
        self.gx, self.gy = gx, gy
        primary, secondary, tertiary, accent = self.palette
        unit = w / 1440  # px de CSS del reproductor a px de la rejilla

        def radial(cx, cy, rx, ry, stops, values):
            distance = np.hypot((gx - cx) / rx, (gy - cy) / ry)
            return np.interp(distance, stops, values).astype(np.float32)[..., None]

        def over(base, color, alpha):
            return base * (1 - alpha) + np.asarray(color, np.float32) * alpha

        ramp = gy[..., None]
        base = np.array((9, 10, 13), np.float32) / 255 * (1 - ramp) + np.array((12, 12, 14), np.float32) / 255 * ramp
        base = over(base, secondary, radial(0.85, -0.05, 1000 / 1440, 550 / 810, (0, 0.55), (0.06, 0)))
        base = over(base, primary, radial(0.15, -0.10, 1200 / 1440, 650 / 810, (0, 0.60), (0.08, 0)))
        self.base = base

        self.art = None
        if self.cover is not None:
            # La portada se extiende 12vmax fuera de la pantalla y se amplía.
            grown = (round(w * 1.24 * 1.142), round((h + w * 0.24) * 1.142))
            art = ImageOps.fit(self.cover, grown, Image.Resampling.LANCZOS)
            art = art.filter(ImageFilter.GaussianBlur(64 * unit * 1.142))
            left, top = (grown[0] - w) // 2, (grown[1] - h) // 2
            art = np.asarray(art.crop((left, top, left + w, top + h)), np.float32) / 255
            gray = (art @ np.array((0.213, 0.715, 0.072), np.float32))[..., None]
            self.art = np.clip(gray + (art - gray) * 1.18, 0, 1)

        # Capas fijas que solo oscurecen: se funden en un único "over" negro azulado.
        shade = np.array((6, 8, 12), np.float32) / 255
        clear = 1 - radial(0.5, 0.5, 1.2, 1.0, (0.4, 0.8, 1.0), (0, 0.55, 0.88))
        clear_after = 1 - radial(0.5, 0.45, 0.95, 0.85, (0, 0.6, 0.92, 1.0), (0, 0.18, 0.50, 0.66))
        clear_after = clear_after * (1 - (0.06 + 0.28 * ramp))
        self.vignette = (clear, shade * (1 - clear))
        self.vignette_after = (clear_after, shade * (1 - clear_after))
        self.halo = (
            (accent, radial(0.80, 0.20, 0.66, 0.54, (0, 0.55), (0.10, 0))),
            (primary, radial(0.5, 0.5, 0.78, 0.66, (0, 0.60), (0.14, 0))),
        )
        self.glow = (
            (secondary, radial(0.76, 0.40, 0.50, 0.50, (0, 0.4, 0.9), (0.24, 0.12, 0))),
            (primary, radial(0.24, 0.40, 0.52, 0.52, (0, 0.4, 0.9), (0.28, 0.14, 0))),
        )

        # Sombra que proyectan las tarjetas.
        shadow = np.zeros((h, w), np.float32)
        for box, sigma, alpha in ((self.card, 32, 0.28), (self.stage, 28, 0.32)):
            x0, y0, x1, y1 = self._low_box(box)
            layer = Image.new("L", _LOW, 0)
            drop = 18 * unit
            ImageDraw.Draw(layer).rectangle((x0, y0 + drop, x1, y1 + drop), fill=255)
            layer = layer.filter(ImageFilter.GaussianBlur(sigma * unit))
            shadow = 1 - (1 - shadow) * (1 - np.asarray(layer, np.float32) / 255 * alpha)
        self.lit = (1 - shadow)[..., None]

        # Cristal de la tarjeta y del escenario de letra.
        x0, y0, x1, y1 = self._low_box(self.card)
        local = np.clip((gy - y0 / h) / ((y1 - y0) / h), 0, 1)[..., None]
        self.card_alpha = 0.68 - 0.24 * local
        self.card_fill = np.array((11, 12, 16), np.float32) / 255 * self.card_alpha
        sx0, sy0, sx1, sy1 = self.stage
        px, py = gx * self.width, gy * self.height
        origin = ((sx0 + sx1) / 2, sy0 - 0.10 * (sy1 - sy0))
        distance = np.hypot(px - origin[0], py - origin[1])
        distance = distance / math.hypot((sx1 - sx0) / 2, sy1 - origin[1])
        stops = (0, 0.55, 1)
        rgb = [np.interp(distance, stops, values) for values in ((24, 18, 13), (30, 19, 14), (27, 22, 18))]
        alpha = np.interp(distance, stops, (0.92, 0.94, 0.96)).astype(np.float32)[..., None]
        self.stage_alpha = alpha
        self.stage_fill = np.stack(rgb, axis=-1).astype(np.float32) / 255 * alpha

    def _lights(self, t):
        """El canvas del visualizador: manchas y ondas en modo ``screen``."""
        (energy, kick, clock, _), levels, rotations, rings = self.motion.at(t)
        w, h = _LOW
        short = min(w, h)
        x_px, y_px = self.gx * w, self.gy * h
        intensity = min(1.0, max(0.30, 0.30 + energy * 0.70 + kick * 0.15))
        reach = 1.35 + energy * 0.65
        dark = np.ones((h, w, 3), np.float32)  # producto de (1 - luz): eso es "screen"
        for i, (color, x, y, ax, ay, fx, fy, size, stretch, alpha, _, bass) in enumerate(_BLOBS):
            level = float(levels[i])
            phase_x, phase_y = i * 1.618 + 0.4, i * 2.414 + 1.1
            cx = (x + ax * reach * math.sin(clock * fx * 6.28 + phase_x)
                  + math.sin(clock * 38 + phase_x * 5) * level * 0.016) * w
            cy = (y + ay * reach * math.cos(clock * fy * 6.28 + phase_y)
                  + math.cos(clock * 33 + phase_y * 5) * level * 0.020) * h
            radius = short * size * (0.86 + level * 0.55 + kick * 0.16 * bass)
            strength = min(0.80, max(0.02, alpha * (0.42 + intensity * 0.72) * (0.78 + level * 0.50 + kick * 0.20)))
            cos, sin = math.cos(rotations[i]), math.sin(rotations[i])
            dx, dy = x_px - cx, y_px - cy
            distance = np.hypot(dx * cos + dy * sin, (dy * cos - dx * sin) / stretch) / radius
            light = np.interp(distance, (0, 0.25, 0.5, 0.75, 1), (1, 0.72, 0.34, 0.10, 0)).astype(np.float32)
            dark *= 1 - (light * strength)[..., None] * self.palette[color]
        band = short * 0.10
        for age, x, y, alpha in rings:
            distance = np.abs(np.hypot(x_px - x * w, y_px - y * h) - short * 1.05 * age) / band
            light = np.maximum(0, 1 - distance).astype(np.float32) * (alpha * math.exp(-2.3 * age))
            dark *= 1 - light[..., None] * self.palette[3]
        return 1 - dark

    def _low_background(self, t):
        (energy, kick, _, flux), *_ = self.motion.at(t)
        intensity = min(1.0, max(0.20, 0.28 + energy * 0.62 + flux * 0.14 + kick * 0.22))
        scene = self.base
        if self.art is not None:
            opacity = 0.22 + intensity * 0.16
            scene = scene * (1 - opacity) + self.art * opacity
        scene = 1 - (1 - scene) * (1 - 0.95 * self._lights(t))
        scene = scene * self.vignette[0] + self.vignette[1]
        for color, alpha in self.halo:
            alpha = alpha * (0.30 + intensity * 0.30)
            scene = scene * (1 - alpha) + color * alpha
        scene = scene * self.vignette_after[0] + self.vignette_after[1]
        for color, alpha in self.glow:
            alpha = alpha * (0.40 + intensity * 0.25)
            scene = scene * (1 - alpha) + color * alpha
        return scene

    @staticmethod
    def _to_image(pixels):
        return Image.fromarray(np.rint(np.clip(pixels, 0, 1) * 255).astype(np.uint8))

    def _enlarge(self, low, box):
        """El trozo ``box`` del lienzo final, a partir de la rejilla pequeña."""
        return low.resize((box[2] - box[0], box[3] - box[1]), Image.Resampling.BILINEAR, box=self._low_box(box))

    def _backdrop(self, t):
        """Fondo, cristales y partes fijas; cambia a BACKGROUND_FPS."""
        tick = math.floor(t * BACKGROUND_FPS + 1e-6)
        previous = self._last[0]
        if previous == tick:
            return self._last[1]
        ahead, self._ahead = self._ahead, None
        image = ahead[1].result() if ahead and ahead[0] == tick else self._render_backdrop(tick)
        if previous == tick - 1:
            # Se avanza en orden: el siguiente se prepara mientras se dibuja este.
            self._ahead = (tick + 1, self._worker.submit(self._render_backdrop, tick + 1))
        self._last = (tick, image)
        return image

    def _render_backdrop(self, tick):
        low = self._low_background(tick / BACKGROUND_FPS)
        shaded = self._to_image(low * self.lit)
        image = Image.new("RGB", (self.width, self.height))
        # Las tarjetas tapan casi todo el fondo: solo se amplía la parte visible.
        for box in self.open_areas:
            image.paste(self._enlarge(shaded, box), box[:2])

        blurred = self._to_image(low).filter(ImageFilter.GaussianBlur(28 * CSS_SCALE * _LOW[0] / BASE_SIZE[0]))
        glass = np.asarray(blurred, np.float32) / 255
        gray = (glass @ np.array((0.213, 0.715, 0.072), np.float32))[..., None]
        glass = gray + (glass - gray) * 1.2
        for box, mask, pixels in (
            (self.card, self.card_mask, glass * (1 - self.card_alpha) + self.card_fill),
            (self.stage, self.stage_mask, low * (1 - self.stage_alpha) + self.stage_fill),
        ):
            image.paste(self._enlarge(self._to_image(pixels), box), box[:2], mask)
        image.paste(self.card_layer, self.card[:2], self.card_layer)
        image.paste(self.stage_layer, self.stage[:2], self.stage_layer)
        return image

    # ---- Tarjeta izquierda ----
    def _border(self, mask):
        """Borde de 1 px de CSS, blanco al 10 %."""
        inset = max(1, round(self.s))
        inner = Image.new("L", mask.size, 0)
        size = (mask.width - 2 * inset, mask.height - 2 * inset)
        inner.paste(_rounded_mask(size, CARD_RADIUS_CSS * self.s - inset), (inset, inset))
        ring = ImageChops.subtract(mask, inner).point([round(value * 0.10) for value in range(256)])
        layer = Image.new("RGBA", mask.size, (255, 255, 255, 0))
        layer.putalpha(ring)
        return layer

    def _shadow(self, layer, mask, position, offset_y, sigma, color, alpha):
        canvas = Image.new("L", layer.size, 0)
        canvas.paste(mask, (round(position[0]), round(position[1] + offset_y)))
        canvas = canvas.filter(ImageFilter.GaussianBlur(sigma)).point([round(v * alpha) for v in range(256)])
        glow = Image.new("RGBA", layer.size, (*color, 0))
        glow.putalpha(canvas)
        layer.alpha_composite(glow)

    def _artwork(self, size, title):
        if self.cover is not None:
            return ImageOps.fit(self.cover, (size, size), Image.Resampling.LANCZOS)
        box = _vertical_ramp((size, size), (27, 27, 31), (38, 38, 44))
        draw = ImageDraw.Draw(box)
        initials = "".join(word[0] for word in title.split()[:2]).upper() or "ML"
        font = _font(_DISPLAY_FONT, 75 * self.s, 700)
        tracking = -0.09 * 75 * self.s
        _draw_text(draw, (size - _advance(initials, font, tracking)) / 2, 0, size, initials, font, (255, 255, 255), tracking)
        return box

    def _icon(self, layer, name, x, y, size, stroke, color):
        mask = _icon_mask(name, size * self.s, stroke)
        layer.paste(Image.new("RGBA", mask.size, (*color, 255)), (round(x), round(y)), mask)

    def _prepare_card(self, title, artist):
        s = self.s
        width, height = self.card[2] - self.card[0], self.card[3] - self.card[1]
        self.card_mask = _rounded_mask((width, height), CARD_RADIUS_CSS * s)
        layer = self._border(self.card_mask)
        left = 21 * s
        inner = 248 * s
        top = (height - 495.1 * s) / 2   # los bloques suman 495 px y van centrados

        art = round(inner)
        art_mask = _rounded_mask((art, art), 20 * s)
        self._shadow(layer, art_mask, (left, top), 20 * s, 30 * s, ACCENT, 0.25)
        layer.paste(self._artwork(art, title), (round(left), round(top)), art_mask)
        ring = Image.new("L", (art, art), 0)
        edge = max(1, round(s))
        ring.paste(_rounded_mask((art - 2 * edge, art - 2 * edge), 20 * s - edge), (edge, edge))
        ring = ImageChops.subtract(art_mask, ring).point([round(value * 0.09) for value in range(256)])
        layer.paste(Image.new("RGBA", (art, art), (255, 255, 255, 255)), (round(left), round(top)), ring)

        draw = ImageDraw.Draw(layer)
        kicker = _font(_UI_FONT, 12 * s, 700)
        y = top + 270 * s
        _draw_text(draw, left, y, 18 * s, "AHORA SUENA", kicker, TEXT_FAINT, 1.44 * s)
        status = "REPRODUCIENDO"
        status_x = left + inner - _advance(status, kicker, 0.72 * s) - 0.72 * s
        _draw_text(draw, status_x, y, 18 * s, status, kicker, TEXT_DIM, 0.72 * s)
        dot = _rounded_mask((round(6 * s), round(6 * s)), 3 * s)
        dot_at = (status_x - 12 * s, y + 6 * s)
        self._shadow(layer, dot, dot_at, 0, 5 * s, ACCENT, 0.25)
        layer.paste(Image.new("RGBA", dot.size, (*ACCENT, 255)), tuple(map(round, dot_at)), dot)

        draw = ImageDraw.Draw(layer)
        heading = _font(_DISPLAY_FONT, 22.88 * s, 700)
        tracking = -0.02 * 22.88 * s
        y = top + 295 * s
        _draw_text(draw, left, y, 25.6 * s, _ellipsize(title, heading, inner, tracking), heading, TEXT, tracking)
        body = _font(_UI_FONT, 14 * s, 400)
        _draw_text(draw, left, y + 29.6 * s, 21 * s, _ellipsize(artist, body, inner), body, TEXT_DIM)

        # Progreso: aquí va el riel; el relleno y los tiempos cambian por cuadro.
        self.bar = (left + 46 * s, top + 368.8 * s, 156 * s, 5 * s)
        self.clock_top = top + 361.6 * s
        self.clock_font = _font(_UI_FONT, 13 * s, 400)
        self._pill(layer, self.bar, (255, 255, 255, 31))

        # Transporte.
        y = top + 401.1 * s
        self._icon(layer, "shuffle", left + 11 * s, y + 20 * s, 18, 2, TEXT_FAINT)
        self._icon(layer, "previous", left + 55 * s, y + 18 * s, 22, 2.5, TEXT_DIM)
        self._icon(layer, "next", left + 171 * s, y + 18 * s, 22, 2.5, TEXT_DIM)
        self._icon(layer, "repeat", left + 219 * s, y + 20 * s, 18, 2, ACCENT)
        self._pill(layer, (left + 226 * s, y + 40 * s, 4 * s, 4 * s), (*ACCENT, 255))
        button = _rounded_mask((round(58 * s), round(58 * s)), 29 * s)
        button_at = (left + 95 * s, y)
        self._shadow(layer, button, button_at, 6 * s, 10 * s, ACCENT, 0.25)
        layer.paste(_vertical_ramp(button.size, ACCENT, ACCENT_2), tuple(map(round, button_at)), button)
        unit = 24 * s / 24
        for bar_x in (6, 13.8):
            self._pill(layer, (left + 112 * s + bar_x * unit, y + 17 * s + 5 * unit, 4.2 * unit, 14 * unit),
                       (*PLAY_ICON, 255), radius=1.2 * unit)

        # Volumen real de la exportación.
        y = top + 477.1 * s
        self._icon(layer, "volume" if self.volume > 0.005 else "muted", left, y, 18, 2, TEXT_FAINT)
        rail = (left + 28 * s, y + 7 * s, 220 * s, 4 * s)
        self._pill(layer, rail, (255, 255, 255, 36))
        thumb = rail[0] + (rail[2] - 12 * s) * self.volume
        self._pill(layer, (rail[0], rail[1], max(rail[3], thumb + 6 * s - rail[0]), rail[3]), (*TEXT_DIM, 255))
        self._pill(layer, (thumb, y + 3 * s, 12 * s, 12 * s), (255, 255, 255, 255))
        self.card_layer = layer

    @staticmethod
    def _pill(image, box, color, radius=None):
        """Rectángulo redondeado con bordes suaves y posición fraccionaria."""
        x, y, w, h = box
        over = 4
        ox, oy = math.floor(x), math.floor(y)
        size = (math.ceil(x + w) - ox + 1, math.ceil(y + h) - oy + 1)
        mask = Image.new("L", (size[0] * over, size[1] * over), 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            ((x - ox) * over, (y - oy) * over, (x - ox + w) * over - 1, (y - oy + h) * over - 1),
            radius=(min(w, h) / 2 if radius is None else radius) * over, fill=color[3] if len(color) > 3 else 255)
        mask = mask.resize(size, Image.Resampling.BOX)
        fill = Image.new(image.mode, size, color if image.mode == "RGBA" else color[:3])
        if image.mode == "RGBA":
            fill.putalpha(mask)
            image.alpha_composite(fill, (ox, oy))
        else:
            image.paste(fill, (ox, oy), mask)

    def _prepare_stage(self):
        s = self.s
        size = (self.stage[2] - self.stage[0], self.stage[3] - self.stage[1])
        self.stage_mask = _rounded_mask(size, CARD_RADIUS_CSS * s)
        self.stage_layer = self._border(self.stage_mask)
        self.view = (self.stage[0] + 45 * s, self.stage[1] + 29 * s)
        self.view_size = (size[0] - 90 * s, size[1] - 58 * s)

    # ---- Cuadro ----
    def _lyrics_for(self, stanzas, flow, start, end):
        key = (id(stanzas), flow, start, end)
        cached = self._lyrics.get(key)
        # Se guarda también la referencia: así el id no puede reutilizarse.
        if cached is None or cached[0] is not stanzas:
            if len(self._lyrics) > 3:
                self._lyrics.clear()
            cached = (stanzas, _Lyrics(stanzas, flow, start, end, self.s, self.view_size))
            self._lyrics[key] = cached
        return cached[1]

    def _draw_progress(self, image, clock, duration):
        x, y, w, h = self.bar
        x, y = x + self.card[0], y + self.card[1]
        ratio = max(0.0, min(1.0, clock / max(0.001, duration)))
        if ratio > 0:
            self._pill(image, (x, y, max(h, w * ratio), h), ACCENT)
        draw = ImageDraw.Draw(image)
        left, top = self.card[0] + 21 * self.s, self.card[1] + self.clock_top
        line = 19.5 * self.s
        _draw_text(draw, left, top, line, _format_clock(clock), self.clock_font, TEXT_FAINT)
        _draw_text(draw, x + w + 10 * self.s, top, line, _format_clock(duration), self.clock_font, TEXT_FAINT)

    def _draw_cue(self, image, dots):
        size, step = 11 * self.s, 20 * self.s
        x = (self.stage[0] + self.stage[2]) / 2 - (size + 2 * step) / 2
        for index, opacity in enumerate(dots):
            if opacity > 0.01:
                self._pill(image, (x + index * step, self.stage[1] + 24 * self.s, size, size),
                           (*ACCENT, round(255 * opacity)))

    def frame(self, stanzas, t, duration=None, clock_offset=0.0, lyric_flow="block",
              fragment_start=None, fragment_end=None):
        """Imagen RGB del reproductor en el segundo ``t`` del audio."""
        with self._lock:
            lyrics = self._lyrics_for(stanzas, lyric_flow, fragment_start, fragment_end)
            image = self._backdrop(t).copy()
            total = duration or max((line.end for line in lyrics.lines), default=max(1.0, t))
            self._draw_progress(image, t + (clock_offset if duration else 0.0), total)
            lyrics.draw(image, *self.view, t)
            dots = lyrics.cue(t)
            if dots:
                self._draw_cue(image, dots)
            return image
