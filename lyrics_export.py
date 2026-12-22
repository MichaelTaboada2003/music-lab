"""Exporta la letra sincronizada a formatos que entienden otros programas.

- ``lrc``  reproductores de música (un tiempo por verso)
- ``elrc`` LRC ampliado, con el tiempo de cada palabra
- ``srt``  subtítulos para CapCut, Premiere, YouTube…
- ``vtt``  subtítulos para la web
"""

FORMATS = ("lrc", "elrc", "srt", "vtt")
# Un subtítulo aguanta en pantalla hasta el siguiente verso, sin eternizarse
# en los puentes instrumentales.
_MAX_HOLD = 1.5
_MIN_SHOW = 0.4


def _lines(stanzas: list) -> list[dict]:
    lines = [line for stanza in stanzas for line in stanza
             if line.get("words") and str(line.get("text", "")).strip()]
    return sorted(lines, key=lambda line: line["start"])


def _lrc_time(seconds: float) -> str:
    centis = max(0, round(seconds * 100))
    return f"{centis // 6000:02d}:{centis % 6000 // 100:02d}.{centis % 100:02d}"


def _subtitle_time(seconds: float, separator: str) -> str:
    millis = max(0, round(seconds * 1000))
    hours, rest = divmod(millis, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    return f"{hours:02d}:{minutes:02d}:{rest // 1000:02d}{separator}{rest % 1000:03d}"


def _lrc(lines: list[dict], title: str, artist: str, by_word: bool) -> str:
    output = [f"[ti:{title}]"] if title else []
    if artist:
        output.append(f"[ar:{artist}]")
    for line in lines:
        text = line["text"].strip()
        if by_word:
            text = " ".join(f"<{_lrc_time(word['start'])}> {word['text']}" for word in line["words"])
        output.append(f"[{_lrc_time(line['start'])}]{text}")
    return "\n".join(output) + "\n"


def _subtitles(lines: list[dict], separator: str) -> list[str]:
    cues = []
    for index, line in enumerate(lines):
        following = lines[index + 1]["start"] if index + 1 < len(lines) else float("inf")
        end = min(max(line["end"], line["start"] + _MIN_SHOW) + _MAX_HOLD, following)
        end = max(end, line["start"] + 0.05)
        cues.append(
            f"{_subtitle_time(line['start'], separator)} --> {_subtitle_time(end, separator)}\n"
            f"{line['text'].strip()}"
        )
    return cues


def export_lyrics(stanzas: list, fmt: str, title: str = "", artist: str = "") -> str:
    lines = _lines(stanzas)
    if not lines:
        raise ValueError("La sincronización no tiene versos que exportar.")
    if fmt in ("lrc", "elrc"):
        return _lrc(lines, title, artist, by_word=fmt == "elrc")
    if fmt == "srt":
        cues = _subtitles(lines, ",")
        return "\n\n".join(f"{number}\n{cue}" for number, cue in enumerate(cues, 1)) + "\n"
    if fmt == "vtt":
        return "WEBVTT\n\n" + "\n\n".join(_subtitles(lines, ".")) + "\n"
    raise ValueError(f"Formato no compatible: {fmt}.")
