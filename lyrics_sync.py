"""
lyrics_sync.py
==================
Módulo central que alinea la letra REAL de una canción (la que tú escribes
en un .txt) con las marcas de tiempo detectadas en el audio mediante
Whisper. El resultado es una estructura de estrofas/líneas/palabras con
tiempos (start/end) que tanto `lyrics.py` (vista de terminal) como
`tiktok_generator.py` (video) consumen. Esto garantiza que ambos
SIEMPRE muestren exactamente lo mismo en el mismo instante, sin tener que
ajustar delays a mano por canción.

Uso como script (genera/actualiza el cache de sincronización):
    python lyrics_sync.py cancion.txt -a cancion.mp3 -l es

Uso como librería:
    from lyrics_sync import align_lyrics_to_audio
    data = align_lyrics_to_audio("cancion.mp3", "cancion.txt", language="es")
"""

import argparse
import difflib
import gc
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import threading
import unicodedata
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

import numpy as np

# whisper-timestamped arrastra torch, scipy y numba (~1.5 s de import). Se carga
# la primera vez que hace falta transcribir para que el servidor arranque al
# instante; los tests pueden inyectar un doble asignando `lyrics_sync.whisper`.
whisper = None


def _whisper():
    global whisper
    if whisper is None:
        try:
            import whisper_timestamped
        except ImportError as error:
            raise RuntimeError(
                "whisper_timestamped no está instalado. "
                "Instálalo con: pip install whisper-timestamped"
            ) from error
        whisper = whisper_timestamped
    return whisper

WHISPER_SAMPLE_RATE = 16000
_WORD_RE = re.compile(r"[^\w'áéíóúñüàèìòùâêîôûäëïöü]+", re.UNICODE)
CACHE_VERSION = 4
MIN_WORD_DURATION = 0.06

# Puntuaciones del alineamiento global.  `SequenceMatcher` funciona bien para
# prosa, pero no para canciones: cuando un coro se repite puede asociar la
# primera aparición de la letra con la segunda aparición del audio y desplazar
# todo lo que queda entre ambas.  Un Needleman-Wunsch conserva el orden global
# y penaliza explícitamente las omisiones de Whisper y los ad-libs.
ALIGN_EXACT_SCORE = 4.0
ALIGN_FUZZY_SCORE = 1.75
ALIGN_MISMATCH_SCORE = -1.5
ALIGN_LYRIC_GAP_SCORE = -0.7
ALIGN_TRANSCRIPT_GAP_SCORE = -0.45
ALIGN_FUZZY_THRESHOLD = 0.82

# El modelo se conserva entre canciones para no recargarlo en cada una, pero
# `medium` ocupa varios GB (en Mac, memoria de GPU y RAM son la misma): tras un
# rato sin transcribir se suelta en vez de retenerlo hasta apagar el servidor.
MODEL_IDLE_SECONDS = 300
_MODEL_CACHE = {}
_model_lock = threading.Lock()
_model_users = 0
_model_timer = None


def normalize_word(word: str) -> str:
    """Normaliza una palabra para poder comparar letra vs. transcripción."""
    word = unicodedata.normalize("NFKD", word.lower().strip())
    word = "".join(char for char in word if not unicodedata.combining(char))
    word = word.replace("’", "'").replace("`", "'")
    # Letras publicadas por servicios musicales suelen escribir *losin'*,
    # *runnin'*, etc. Whisper normalmente devuelve *losing*, *running*.
    # Hacerlo antes de retirar apóstrofes evita convertir la preposición "in".
    if len(word) > 3 and word.endswith("in'"):
        word = word[:-3] + "ing"
    word = _WORD_RE.sub("", word)
    return word.replace("'", "")


# Alinear compara cada palabra cantada con cada palabra de la letra, y una canción
# repite las mismas decenas de palabras: recordar los pares evita recalcular
# cientos de miles de similitudes idénticas.
@lru_cache(maxsize=200_000)
def _token_similarity(left: str, right: str) -> float:
    """Similitud conservadora para errores fonéticos pequeños de Whisper."""
    if left == right:
        return 1.0
    aliases = {
        "cuz": "cause",
        "cos": "cause",
        "wanna": "wantto",
    }
    left = aliases.get(left, left)
    right = aliases.get(right, right)
    if left == right:
        return 1.0
    if min(len(left), len(right)) < 4:
        return 0.0
    matcher = difflib.SequenceMatcher(a=left, b=right, autojunk=False)
    # Cotas superiores baratas: si ni así llega al umbral, no es la misma palabra.
    if matcher.real_quick_ratio() < ALIGN_FUZZY_THRESHOLD or matcher.quick_ratio() < ALIGN_FUZZY_THRESHOLD:
        return 0.0
    return matcher.ratio()


def _align_word_sequences(whisper_words: list, lyrics_tokens: list) -> dict:
    """Alinea transcripción y letra sin confundir coros repetidos.

    Devuelve ``{indice_letra: indice_whisper}`` únicamente para coincidencias
    exactas o suficientemente parecidas. Los pasos de sustitución necesarios
    para mantener la ruta global no se publican como anclas de tiempo.
    """
    transcript = [word[0] if isinstance(word, (tuple, list)) else word for word in whisper_words]
    rows = len(transcript) + 1
    cols = len(lyrics_tokens) + 1
    scores = [[0.0] * cols for _ in range(rows)]
    moves = [[0] * cols for _ in range(rows)]  # 1 diagonal, 2 transcript, 3 letra

    for row in range(1, rows):
        scores[row][0] = row * ALIGN_TRANSCRIPT_GAP_SCORE
        moves[row][0] = 2
    for col in range(1, cols):
        scores[0][col] = col * ALIGN_LYRIC_GAP_SCORE
        moves[0][col] = 3

    for row in range(1, rows):
        transcript_token = transcript[row - 1]
        for col in range(1, cols):
            lyric_token = lyrics_tokens[col - 1]
            similarity = _token_similarity(transcript_token, lyric_token)
            if similarity == 1.0:
                pair_score = ALIGN_EXACT_SCORE
            elif similarity >= ALIGN_FUZZY_THRESHOLD:
                pair_score = ALIGN_FUZZY_SCORE * similarity
            else:
                pair_score = ALIGN_MISMATCH_SCORE

            diagonal = scores[row - 1][col - 1] + pair_score
            skip_transcript = scores[row - 1][col] + ALIGN_TRANSCRIPT_GAP_SCORE
            skip_lyric = scores[row][col - 1] + ALIGN_LYRIC_GAP_SCORE
            best = max(diagonal, skip_transcript, skip_lyric)
            scores[row][col] = best
            # En empates preferimos huecos antes que declarar una sustitución
            # dudosa como ancla temporal.
            if best == diagonal and similarity >= ALIGN_FUZZY_THRESHOLD:
                moves[row][col] = 1
            elif best == skip_transcript:
                moves[row][col] = 2
            elif best == skip_lyric:
                moves[row][col] = 3
            else:
                moves[row][col] = 1

    aligned = {}
    row, col = len(transcript), len(lyrics_tokens)
    while row > 0 or col > 0:
        move = moves[row][col]
        if move == 1:
            similarity = _token_similarity(transcript[row - 1], lyrics_tokens[col - 1])
            if similarity >= ALIGN_FUZZY_THRESHOLD:
                aligned[col - 1] = row - 1
            row -= 1
            col -= 1
        elif move == 2:
            row -= 1
        else:
            col -= 1
    return aligned


def parse_lyrics_file(path) -> list:
    """
    Parsea un .txt de letra en una lista de estrofas, cada estrofa es una
    lista de líneas (strings). Las líneas vacías separan estrofas.
    """
    path = Path(path)
    with open(path, "r", encoding="utf-8") as f:
        raw_lines = f.read().split("\n")

    stanzas = []
    current = []
    for raw in raw_lines:
        line = raw.strip()
        if line == "":
            if current:
                stanzas.append(current)
                current = []
        else:
            current.append(line)
    if current:
        stanzas.append(current)
    return stanzas


def _select_whisper_device() -> str:
    """Elige dónde ejecutar Whisper: la GPU de Apple Silicon si está presente.

    Ojo con la precisión: whisper-timestamped activa fp16 en cuanto el modelo
    deja la CPU (`fp16 = model.device != cpu`), y en media precisión la
    transcripción *cambia* —se pierden tildes y los tiempos se desplazan
    decenas de milisegundos—. Por eso `_transcribe` fuerza fp16=False: MPS en
    fp32 es la única combinación verificada como idéntica a la CPU, y sigue
    siendo bastante más rápida.

    `MUSIC_LAB_WHISPER_DEVICE` permite forzar el dispositivo a mano.
    """
    override = os.environ.get("MUSIC_LAB_WHISPER_DEVICE", "").strip().lower()
    if override:
        return override
    try:
        import torch

        if torch.backends.mps.is_available():
            return "mps"
    except Exception:
        # Sin torch utilizable no hay aceleración posible; la CPU siempre va.
        pass
    return "cpu"


def _get_model(model_name: str):
    device = _select_whisper_device()
    key = (model_name, device)
    if key not in _MODEL_CACHE:
        print(f"Cargando modelo Whisper '{model_name}' en {device} (puede tardar la primera vez)...")
        try:
            _MODEL_CACHE[key] = _whisper().load_model(model_name, device=device)
        except Exception as error:
            if device == "cpu":
                raise
            # Un backend caprichoso no debe impedir sincronizar: se reintenta
            # en CPU, que es el camino de referencia.
            print(f"No se pudo usar {device} ({error}); se continúa en CPU.")
            _MODEL_CACHE[key] = _whisper().load_model(model_name, device="cpu")
    return _MODEL_CACHE[key]


@contextmanager
def _borrow_model(model_name: str):
    """Presta el modelo y programa su liberación cuando nadie lo usa."""
    global _model_users, _model_timer
    with _model_lock:
        if _model_timer:
            _model_timer.cancel()
            _model_timer = None
        _model_users += 1
    try:
        yield _get_model(model_name)
    finally:
        _empty_gpu_cache()  # búferes temporales de esta canción, no el modelo
        with _model_lock:
            _model_users -= 1
            if not _model_users:
                _model_timer = threading.Timer(MODEL_IDLE_SECONDS, _release_models)
                _model_timer.daemon = True
                _model_timer.start()


def _release_models() -> None:
    with _model_lock:
        # Otra canción pudo empezar justo cuando vencía el temporizador.
        if _model_users or not _MODEL_CACHE:
            return
        _MODEL_CACHE.clear()
        gc.collect()
        _empty_gpu_cache()
    print("Modelo Whisper liberado de memoria por inactividad.")


def _empty_gpu_cache() -> None:
    """Devuelve al sistema la memoria de GPU que torch guarda para reutilizar."""
    torch = sys.modules.get("torch")
    if torch is not None and torch.backends.mps.is_available():
        torch.mps.empty_cache()


def _transcribe(
    audio_path: str,
    language: str,
    model_name: str,
    vad="auditok",
    initial_prompt: str = None,
):
    print(f"Transcribiendo {audio_path} para obtener tiempos reales...")
    audio = _whisper().load_audio(audio_path)
    duration = len(audio) / WHISPER_SAMPLE_RATE
    # La alineación por atención de whisper-timestamped es más lenta que las
    # marcas nativas, pero en voces musicales tenues conserva muchos más versos
    # y evita segmentos comprimidos. El modelo sigue condicionado por su texto
    # anterior para mantener continuidad; el alineador global resuelve luego
    # las repeticiones de coros.
    # fp16=False siempre: en fp32 la salida de MPS es idéntica a la de CPU
    # (mismo texto, mismos tiempos). Ver `_select_whisper_device`.
    kwargs = {"beam_size": 5, "fp16": False}
    if vad:
        # VAD (detección de voz): descarta las zonas sin voz antes de
        # transcribir, evitando que Whisper "invente" letra sobre los
        # instrumentales. Acepta True, "silero" o "auditok".
        kwargs["vad"] = vad
    if initial_prompt:
        # La letra guía el vocabulario de Whisper, pero los tiempos siguen
        # viniendo del audio y nunca se inventan desde el texto.
        kwargs["initial_prompt"] = initial_prompt
    if vad in ("silero", True):
        _ensure_silero_trusted()
    transcription_language = None if language in (None, "", "auto") else language
    # Si la voz entra en seco (recortes que empiezan cantando), Whisper medium
    # se salta el primer verso entero y estira la siguiente palabra sobre él.
    # Un colchón de silencio al inicio lo evita; los tiempos se devuelven
    # luego al reloj original.
    padded = np.concatenate([np.zeros(int(LEADING_PAD_SECONDS * WHISPER_SAMPLE_RATE), dtype=audio.dtype), audio])
    with _borrow_model(model_name) as model:
        result = _whisper().transcribe(model, padded, language=transcription_language, **kwargs)
        _recover_uncovered_tail(model, padded, result, transcription_language, kwargs)
    _shift_result_times(result, -LEADING_PAD_SECONDS)
    return result, duration


# Silencio que se antepone al audio antes de transcribir (ver `_transcribe`).
LEADING_PAD_SECONDS = 1.0


def _shift_result_times(result, offset: float) -> None:
    """Desplaza segmentos y palabras sin dejar tiempos negativos."""
    for segment in result.get("segments", []):
        segment["start"] = max(0.0, segment["start"] + offset)
        segment["end"] = max(0.0, segment["end"] + offset)
        for word in segment.get("words", []):
            word["start"] = max(0.0, word["start"] + offset)
            word["end"] = max(0.0, word["end"] + offset)


def _ensure_silero_trusted() -> None:
    """Descarga silero-vad marcándolo como confiable.

    whisper-timestamped llama a ``torch.hub.load`` sin ``trust_repo``, así que
    la primera vez torch pregunta por consola y, en el servidor (sin stdin),
    revienta con EOFError. Cargarlo aquí una vez con ``trust_repo=True`` lo
    deja en la caché y en la lista de confianza de torch.hub.
    """
    import torch

    hub_dir = Path(torch.hub.get_dir())
    if (hub_dir / "snakers4_silero-vad_master").is_dir():
        return
    torch.hub.load("snakers4/silero-vad", "silero_vad", onnx=False, trust_repo=True)


# Whisper a veces se detiene tras un coro repetido y deja sin transcribir el
# resto del audio aunque siga habiendo voz. Si queda un tramo final así de
# largo, se vuelve a transcribir solo ese tramo y se une al resultado.
TAIL_RECOVERY_MIN_GAP = 4.0     # segundos sin transcribir para intentar recuperar
TAIL_RECOVERY_MIN_RMS = 0.03    # energía mínima para considerar que hay voz
TAIL_RECOVERY_MAX_PASSES = 3


def _last_word_end(result) -> float:
    ends = [
        word["end"]
        for segment in result.get("segments", [])
        for word in segment.get("words", [])
    ]
    return max(ends) if ends else 0.0


def _recover_uncovered_tail(model, audio, result, language, kwargs) -> None:
    sample_rate = WHISPER_SAMPLE_RATE
    duration = len(audio) / sample_rate
    for _ in range(TAIL_RECOVERY_MAX_PASSES):
        covered = _last_word_end(result)
        if duration - covered < TAIL_RECOVERY_MIN_GAP:
            return
        start = max(0.0, covered - 0.2)
        tail = audio[int(start * sample_rate):]
        if len(tail) == 0 or float(np.sqrt(np.mean(tail ** 2))) < TAIL_RECOVERY_MIN_RMS:
            return
        print(f"Recuperando tramo sin transcribir: {start:.1f}s - {duration:.1f}s")
        extra = _whisper().transcribe(model, tail, language=language, **kwargs)
        new_segments = []
        for segment in extra.get("segments", []):
            shifted = dict(segment)
            shifted["start"] = segment["start"] + start
            shifted["end"] = segment["end"] + start
            shifted["words"] = [
                {**word, "start": word["start"] + start, "end": word["end"] + start}
                for word in segment.get("words", [])
            ]
            new_segments.append(shifted)
        if not new_segments or _last_word_end({"segments": new_segments}) <= covered + 1.0:
            return
        result["segments"] = list(result.get("segments", [])) + new_segments


MAX_WORD_DURATION = 1.2   # segundos: nadie canta una sola palabra por más que esto
MAX_GAP_TO_STRETCH = 4.0  # segundos: huecos mayores a esto se tratan como instrumental,
                          # no se reparten entre las palabras sin match
ESTIMATED_MISSING_WORD_DURATION = 0.55


def _missing_durations(tokens, start, end):
    """Duraciones relativas para un tramo que Whisper no reconoció."""
    if not tokens:
        return [ESTIMATED_MISSING_WORD_DURATION] * (end - start)
    weights = [_word_weight(tokens[index]) for index in range(start, end)]
    average = sum(weights) / len(weights)
    return [
        min(MAX_WORD_DURATION, ESTIMATED_MISSING_WORD_DURATION * weight / average)
        for weight in weights
    ]


def _fit_durations(durations, available):
    """Escala un grupo para que nunca invada la siguiente ancla fiable."""
    total = sum(durations)
    if available is None or total <= available or total <= 0:
        return durations
    scale = max(0.0, available) / total
    return [duration * scale for duration in durations]


def _fill_missing_times(times, total_duration, tokens=None):
    """Asigna tiempos a las palabras de la letra que Whisper no pudo
    emparejar (ad-libs, coros repetidos que no transcribió, errores, etc.).

    Regla clave para no romper la sincronía en los instrumentales:

    - Hueco pequeño (<= MAX_GAP_TO_STRETCH): se reparte linealmente entre
      la palabra anterior y la siguiente. Es una pausa corta cantada.

    - Hueco grande (instrumental, pausa larga) con palabra reconocida
      DESPUÉS: se empaquetan las palabras sin match HACIA ATRÁS, pegadas a
      esa siguiente palabra. El canto es contiguo y se reanuda justo antes
      de la palabra reconocida; durante el instrumental previo no debe
      avanzar nada en pantalla. (Antes se marchaban hacia adelante desde la
      palabra anterior, que es justo lo que hacía que la letra "siguiera"
      sobre la melodía instrumental.)

    - Cola final sin palabra siguiente: se empaquetan hacia adelante desde
      la última palabra conocida, con duración corta."""
    n = len(times)
    i = 0
    while i < n:
        if times[i] is not None:
            i += 1
            continue
        j = i
        while j < n and times[j] is None:
            j += 1
        gap = j - i
        prev_end = times[i - 1][1] if i > 0 else None
        next_start = times[j][0] if j < n else None
        durations = _missing_durations(tokens, i, j)

        if prev_end is None and next_start is None:
            # Ninguna palabra reconocida en toda la canción: repartir desde 0.
            durations = _fit_durations(durations, total_duration)
            cursor = 0.0
            for k, duration in enumerate(durations):
                times[i + k] = (cursor, cursor + duration)
                cursor += duration
            i = j
            continue

        available = (next_start - prev_end) if (prev_end is not None and next_start is not None) else None

        if available is not None and available <= MAX_GAP_TO_STRETCH:
            # Hueco pequeño: interpolación ponderada, dejando una unidad de
            # respiración antes de la siguiente ancla.
            padding = sum(durations) / max(len(durations), 1)
            durations = _fit_durations(durations, max(0.0, available - padding))
            cursor = prev_end
            for k, duration in enumerate(durations):
                times[i + k] = (cursor, cursor + duration)
                cursor += duration
        elif next_start is not None:
            # Hueco grande (o palabras al inicio): empaquetar HACIA ATRÁS
            # desde la siguiente palabra reconocida.
            lower = prev_end if prev_end is not None else 0.0
            durations = _fit_durations(durations, next_start - lower)
            cursor = next_start
            for k in reversed(range(gap)):
                e = cursor
                s = max(e - durations[k], lower)
                times[i + k] = (s, e)
                cursor = s
        else:
            # Cola final: empaquetar hacia adelante desde la última conocida.
            cursor = prev_end
            durations = _fit_durations(durations, total_duration - cursor)
            for k, duration in enumerate(durations):
                e = min(cursor + duration, total_duration)
                times[i + k] = (cursor, e)
                cursor = e
        i = j
    return times


def _default_cache_path(lyrics_path) -> Path:
    return Path(lyrics_path).with_suffix("").with_name(Path(lyrics_path).stem + ".sync.json")


def _audio_signature(audio_path: str) -> dict:
    path = Path(audio_path).resolve()
    stat = path.stat()
    return {
        "path": str(path),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }


def _lyrics_signature(lyrics_path: str) -> dict:
    path = Path(lyrics_path).resolve()
    raw = path.read_bytes()
    stat = path.stat()
    return {
        "path": str(path),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def _same_file(stored, current: dict, fields: tuple[str, ...]) -> bool:
    """Compara firmas por nombre de archivo y contenido, no por ruta absoluta:
    mover o renombrar la carpeta del proyecto invalidaba todo el karaoke."""
    return (
        isinstance(stored, dict)
        and Path(stored.get("path") or "").name == Path(current["path"]).name
        and all(stored.get(field) == current[field] for field in fields)
    )


def sync_cache_is_current(data: dict, audio_path: str, lyrics_path: str) -> bool:
    """Comprueba que una cache pertenezca exactamente a los archivos actuales."""
    try:
        return (
            data.get("cache_version") == CACHE_VERSION
            and _same_file(data.get("audio_signature"), _audio_signature(audio_path), ("size", "mtime_ns"))
            # De la letra importa el contenido: guardarla sin cambios no obliga
            # a volver a sincronizar.
            and _same_file(data.get("lyrics_signature"), _lyrics_signature(lyrics_path), ("sha256",))
        )
    except (OSError, TypeError):
        return False


def _line_words(line: str) -> list[str]:
    return [word for word in line.split() if normalize_word(word)]


def retext_sync(data: dict, stanzas_raw: list) -> list | None:
    """Traslada los tiempos existentes a una letra corregida.

    Arreglar una errata, una tilde o los saltos de línea no mueve la voz de sitio.
    Si la letra nueva tiene las mismas palabras (salvo unas pocas corregidas una a
    una) devuelve sus estrofas con los tiempos de siempre; si cambió de verdad,
    devuelve None y hay que volver a sincronizar."""
    old_words = [word for stanza in data.get("stanzas", []) for line in stanza
                 for word in line.get("words") or []]
    new_texts = [word for stanza in stanzas_raw for line in stanza for word in _line_words(line)]
    if not old_words or len(old_words) != len(new_texts):
        return None
    changed = sum(
        1 for old, new in zip(old_words, new_texts)
        if normalize_word(old.get("text", "")) != normalize_word(new)
    )
    if changed > max(3, len(new_texts) // 20):
        return None

    words = iter(old_words)
    stanzas = []
    for stanza in stanzas_raw:
        lines = []
        for line in stanza:
            entries = [{**next(words), "text": text} for text in _line_words(line)]
            lines.append({
                "text": line,
                "start": entries[0]["start"] if entries else 0.0,
                "end": entries[-1]["end"] if entries else 0.0,
                "words": entries,
            })
        stanzas.append(lines)
    return stanzas


def _atomic_json_write(path: Path, data: dict) -> None:
    """Evita que el reproductor lea una cache a medio escribir."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent, text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def _sanitize_word_times(times, matched_flags, total_duration):
    """Hace que el karaoke sea temporalmente seguro y marca correcciones.

    Whisper puede producir micro-solapes y la interpolación puede invertir
    palabras. Para un wipe secuencial preferimos una marca aproximada antes
    que mostrar un progreso que retrocede o divide por cero en el navegador.
    """
    cleaned = []
    repaired = [False] * len(times)
    cursor = 0.0

    for index, item in enumerate(times):
        repair = item is None
        if item is None:
            start, end = cursor, cursor + MIN_WORD_DURATION
        else:
            start, end = item
            if not (math.isfinite(start) and math.isfinite(end)):
                start, end = cursor, cursor + MIN_WORD_DURATION
                repair = True

        if start < cursor:
            start = cursor
            repair = True
        if end <= start:
            end = start + MIN_WORD_DURATION
            repair = True
        if end > total_duration:
            end = total_duration
            repair = True
        if end <= start:
            raise ValueError(
                "La letra contiene más palabras de las que caben en el audio. "
                "Revisa la letra o vuelve a sincronizar con otra configuración."
            )

        cleaned.append((start, end))
        cursor = end
        if repair:
            repaired[index] = True
            matched_flags[index] = False

    return cleaned, repaired


def _drop_unreliable_anchors(times, matched_flags, confidences, source_segments=None):
    """Descarta marcas de Whisper que claramente abarcan silencios largos.

    En voces tenues Whisper puede emitir una palabra al inicio de un segmento
    y la siguiente 15-20 segundos después. Conservar esa primera marca hace
    que una línea de dos segundos dure todo el instrumental. La palabra vuelve
    a ser aproximada y se reconstruye entre anclas vecinas más sanas.
    """
    matched_indices = [index for index, item in enumerate(times) if item is not None]
    for position, index in enumerate(matched_indices):
        start, end = times[index]
        confidence = confidences[index]
        # Una vocal sostenida puede durar más de MAX_WORD_DURATION y seguir
        # siendo una ancla válida (por ejemplo "love" antes de un solo).
        # Solo una marca individual de duración extrema es sospechosa por sí
        # sola; los saltos internos se evalúan abajo junto con la confianza.
        unreliable = end - start > MAX_GAP_TO_STRETCH

        if position + 1 < len(matched_indices):
            next_index = matched_indices[position + 1]
            next_start = times[next_index][0]
            adjacent_in_lyrics = next_index == index + 1
            same_source_segment = (
                source_segments is not None
                and source_segments[index] is not None
                and source_segments[index] == source_segments[next_index]
            )
            low_confidence = confidence is None or confidence < 0.35
            if (
                adjacent_in_lyrics
                and same_source_segment
                and next_start - end > MAX_GAP_TO_STRETCH
                and low_confidence
            ):
                unreliable = True

        if confidence is not None and confidence < 0.005:
            unreliable = True

        if unreliable:
            times[index] = None
            matched_flags[index] = False
            confidences[index] = None


# Tiempos por verso del catálogo (``.lrc``) como control de Whisper.
LRC_LINE_TOLERANCE = 0.5       # segundos: desvío normal entre catálogo y Whisper
LRC_MIN_CHECKED_LINES = 5      # versos comparables para poder juzgar el .lrc
LRC_MIN_AGREEMENT = 0.6        # parte de ellos que debe coincidir para fiarse
LRC_MIN_SHIFT = 0.3            # desfase constante a partir del cual se corrige
LRC_KEEP_CONFIDENCE = 0.3      # en un verso descolocado, solo valen anclas claras


def _load_line_guides(lyrics_path, stanzas_raw: list) -> list:
    """``(inicio, fin)`` de cada verso según el .lrc vecino, o None sin dato."""
    lines = [line for stanza in stanzas_raw for line in stanza]
    lrc_path = Path(lyrics_path).with_name(Path(lyrics_path).stem + ".lrc")
    if not lrc_path.is_file():
        return [None] * len(lines)
    from lyrics_catalog import parse_lrc

    try:
        entries = parse_lrc(lrc_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return [None] * len(lines)

    def key(text):
        return " ".join(filter(None, map(normalize_word, text.split())))

    # Una entrada vacía no es un verso, pero sí marca dónde acaba el anterior.
    timed = [
        (key(text), start, entries[index + 1][0] if index + 1 < len(entries) else None)
        for index, (start, text) in enumerate(entries) if key(text)
    ]
    guides = [None] * len(lines)
    matcher = difflib.SequenceMatcher(
        a=[key(line) for line in lines], b=[item[0] for item in timed], autojunk=False)
    for block in matcher.get_matching_blocks():
        for step in range(block.size):
            guides[block.a + step] = timed[block.b + step][1:]
    return guides


def _apply_line_guides(times, matched_flags, confidences, tokens, line_sizes, guides, total_duration) -> int:
    """Recoloca los versos que Whisper situó lejos de donde dice el catálogo.

    A veces la atención de Whisper se descoloca durante una ventana entera:
    reconoce el texto, pero lo sitúa varios segundos tarde, y como las palabras
    coinciden la calidad sale "buena". El .lrc solo se usa si la mayoría de los
    versos fiables concuerda con él (salvo un desfase constante); si no, describe
    otra grabación y se ignora. Devuelve cuántos versos se recolocaron."""
    spans, first = [], 0
    for size in line_sizes:
        spans.append((first, first + size))
        first += size

    deltas = [
        times[begin][0] - guide[0]
        for (begin, stop), guide in zip(spans, guides)
        if guide and stop > begin and times[begin] is not None
        and (confidences[begin] or 0.0) >= LRC_KEEP_CONFIDENCE
    ]
    if len(deltas) < LRC_MIN_CHECKED_LINES:
        return 0
    offset = float(np.median(deltas))
    agreeing = sum(abs(delta - offset) <= LRC_LINE_TOLERANCE for delta in deltas)
    if agreeing / len(deltas) < LRC_MIN_AGREEMENT:
        return 0

    # Un desfase pequeño es el retardo propio de Whisper, no otro reloj: ahí el
    # catálogo cae más cerca de la entrada real de la voz.
    shift = offset if abs(offset) > LRC_MIN_SHIFT else 0.0

    moved = 0
    for (begin, stop), guide in zip(spans, guides):
        if not guide or stop <= begin:
            continue
        line_start = max(0.0, guide[0] + shift)
        line_end = min(total_duration, guide[1] + shift) if guide[1] is not None else total_duration
        if line_end <= line_start:
            continue

        def misplaced(index):
            start = times[index][0]
            if index == begin:
                return abs(start - line_start) > LRC_LINE_TOLERANCE
            return not line_start - LRC_LINE_TOLERANCE <= start <= line_end + LRC_LINE_TOLERANCE

        anchors = [index for index in range(begin, stop) if times[index] is not None]
        wrong = [index for index in anchors if misplaced(index)]
        if times[begin] is not None and not wrong:
            continue
        if wrong:
            sound = [index for index in anchors if index not in wrong]
            if begin in wrong or times[begin] is None:
                sound = [
                    index for index in sound
                    if (confidences[index] or 0.0) >= LRC_KEEP_CONFIDENCE
                    and line_start < times[index][0] < line_end
                ]
                # Un par de aciertos sueltos en un verso descolocado son casualidad.
                if len(sound) * 2 < stop - begin:
                    sound = []
            for index in set(anchors) - set(sound):
                times[index] = None
                matched_flags[index] = False
                confidences[index] = None

        if times[begin] is None:
            # El inicio del verso pasa a ser el ancla; el resto se reparte.
            following, position = next(
                ((times[i][0], i) for i in range(begin + 1, stop) if times[i] is not None), (line_end, stop))
            start = max(0.0, min(line_start, following - MIN_WORD_DURATION * (position - begin)))
            room = max(MIN_WORD_DURATION, (following - start) / (position - begin))
            times[begin] = (start, start + min(ESTIMATED_MISSING_WORD_DURATION, room))
            matched_flags[begin] = True
            # La última palabra del verso anterior cede ante el inicio de este.
            if begin and times[begin - 1] is not None:
                previous_start, previous_end = times[begin - 1]
                if previous_start + MIN_WORD_DURATION <= start < previous_end:
                    times[begin - 1] = (previous_start, start)
        # Se rellena dentro del propio verso: el relleno global pegaría las
        # palabras sueltas al verso siguiente, aunque haya un instrumental.
        times[begin:stop] = _fill_missing_times(times[begin:stop], line_end, tokens[begin:stop])
        moved += 1
    return moved


def _word_weight(text: str) -> float:
    """Aproxima duración hablada sin depender de ajustar milisegundos a mano."""
    normalized = normalize_word(text)
    vowels = sum(char in "aeiou" for char in normalized)
    return max(1.0, len(normalized) * 0.62 + vowels * 0.38)


def _auto_refine_stanzas(stanzas: list) -> None:
    """Redistribuye grupos aproximados entre anclas reconocidas por Whisper.

    Solo se promueven palabras dentro de una línea con al menos un ancla real.
    Así ganamos una línea de karaoke estable sin declarar fiable una estrofa que
    Whisper no logró relacionar con la voz en absoluto.
    """
    for stanza in stanzas:
        for line in stanza:
            words = line.get("words", [])
            direct_indices = [index for index, word in enumerate(words) if word.get("synced")]
            if not direct_indices:
                continue

            index = 0
            while index < len(words):
                if words[index].get("synced"):
                    index += 1
                    continue

                start_index = index
                while index < len(words) and not words[index].get("synced"):
                    index += 1
                end_index = index
                group = words[start_index:end_index]

                previous = words[start_index - 1] if start_index else None
                following = words[end_index] if end_index < len(words) else None
                left = previous["end"] if previous else group[0]["start"]
                right = following["start"] if following else group[-1]["end"]
                minimum_span = MIN_WORD_DURATION * len(group)
                if right - left < minimum_span:
                    left = group[0]["start"]
                    right = max(group[-1]["end"], left + minimum_span)

                total_weight = sum(_word_weight(word["text"]) for word in group)
                cursor = left
                for group_index, word in enumerate(group):
                    if group_index == len(group) - 1:
                        end = right
                    else:
                        end = cursor + (right - left) * _word_weight(word["text"]) / total_weight
                    word["start"] = round(cursor, 3)
                    word["end"] = round(end, 3)
                    word["synced"] = True
                    word["auto_refined"] = True
                    cursor = end

            line["start"] = words[0]["start"]
            line["end"] = words[-1]["end"]


def _quality_report(direct_flags, repaired_flags, confidences, auto_flags=None):
    total = len(direct_flags)
    auto_flags = auto_flags or [False] * total
    direct = sum(1 for matched in direct_flags if matched)
    automatic = sum(1 for refined in auto_flags if refined)
    repairs = sum(1 for repaired in repaired_flags if repaired)
    coverage = (direct + automatic) / total if total else 0.0
    direct_coverage = direct / total if total else 0.0
    valid_confidences = [
        value
        for value, matched in zip(confidences, direct_flags)
        if matched and value is not None
    ]
    avg_confidence = (
        sum(valid_confidences) / len(valid_confidences)
        if valid_confidences
        else None
    )
    confidence_bonus = max(0.0, (avg_confidence or 0.5) - 0.5) * 10
    auto_penalty = (automatic / max(total, 1)) * 18
    score = max(0.0, min(100.0, coverage * 100 - auto_penalty - (repairs / max(total, 1)) * 25 + confidence_bonus))

    if direct_coverage < 0.35:
        label = "baja"
    elif score >= 90 and direct_coverage >= 0.85 and repairs <= 2:
        label = "alta"
    elif score >= 72 and coverage >= 0.82 and direct_coverage >= 0.50:
        label = "buena"
    elif score >= 55 and coverage >= 0.70:
        label = "revisar"
    else:
        label = "baja"

    return {
        "score": round(score, 1),
        "label": label,
        # "revisar" significa que todavía hay demasiadas aproximaciones para
        # exportar sin inspección. Antes se publicaba como reproducible y la
        # interfaz daba una falsa sensación de éxito.
        "playable": label in {"alta", "buena"},
        "direct_words": direct,
        "auto_refined_words": automatic,
        "total_words": total,
        "coverage": round(coverage, 4),
        "direct_coverage": round(direct_coverage, 4),
        "timing_repairs": repairs,
        "avg_confidence": round(avg_confidence, 4) if avg_confidence is not None else None,
    }


def quality_from_stanzas(stanzas: list) -> dict:
    """Reconstruye la calidad tras una corrección manual de tiempos.

    Las palabras ajustadas por la persona pasan a ser anclas fiables para
    karaoke y video, pero las que siguen aproximadas continúan visibles en el
    informe para que no se confundan con una sincronía completamente automática.
    """
    words = [
        word
        for stanza in stanzas
        for line in stanza
        for word in line.get("words", [])
    ]
    automatic = [bool(word.get("auto_refined")) for word in words]
    matched = [bool(word.get("synced")) and not auto for word, auto in zip(words, automatic)]
    repaired = [bool(word.get("timing_repaired")) for word in words]
    confidences = [word.get("confidence") for word in words]
    quality = _quality_report(matched, repaired, confidences, automatic)
    quality["unresolved_words"] = sum(
        1 for direct, auto in zip(matched, automatic) if not direct and not auto
    )
    quality["manual_words"] = sum(1 for word in words if word.get("manual"))
    return quality


def align_lyrics_to_audio(
    audio_path: str,
    lyrics_path: str,
    language: str = "auto",
    model_name: str = "medium",
    cache_path: str = None,
    force: bool = False,
    vad="auditok",
    separate_vocals: bool = True,
    progress_cb=None,
) -> dict:
    """
    Alinea la letra real (lyrics_path) con el audio (audio_path) y devuelve:
    {
      "stanzas": [
        [
          {"text": line, "start": t0, "end": t1, "words": [{"text": w, "start": t, "end": t, "synced": bool}, ...]},
          ...
        ],
        ...
      ]
    }

    Para lograr una sincronía casi perfecta en cualquier canción:
      - separate_vocals=True aísla la voz con Demucs antes de transcribir,
        así Whisper no se confunde con la música de fondo.
      - vad="auditok" (o "silero") descarta las zonas sin voz, evitando que
        Whisper alucine letra sobre los instrumentales.
      - model_name="medium" por defecto para evitar perder versos tenues.

    Usa un archivo cache (.sync.json) para no re-procesar cada vez.
    """
    # Rutas absolutas para no depender del directorio de trabajo (Demucs y
    # otras librerías pueden cambiarlo por debajo).
    audio_path = str(Path(audio_path).resolve())
    lyrics_path = str(Path(lyrics_path).resolve())

    cache_path = Path(cache_path) if cache_path else _default_cache_path(lyrics_path)

    # La firma de configuración: si cambia, el cache se invalida.
    config_sig = {
        "model": model_name,
        "language": language,
        "vad": vad if isinstance(vad, (str, bool)) else None,
        "separate_vocals": bool(separate_vocals),
    }

    # Helper que reporta fases si hay callback, ignorando cualquier fallo.
    def _pc(phase, pct=None):
        if progress_cb:
            try:
                progress_cb(phase, pct)
            except Exception:
                pass

    if cache_path.is_file() and not force:
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if sync_cache_is_current(cached, audio_path, lyrics_path) and cached.get("config") == config_sig:
                print(f"Usando sincronización cacheada: {cache_path}")
                _pc("Usando sincronización cacheada", 100)
                return cached
        except (OSError, json.JSONDecodeError):
            pass

    _pc("Preparando letra", 5)
    stanzas_raw = parse_lyrics_file(lyrics_path)

    lyrics_tokens = []
    for stanza in stanzas_raw:
        for line in stanza:
            for word in line.split():
                norm = normalize_word(word)
                if norm:
                    lyrics_tokens.append(norm)

    # Audio que se usará para transcribir: por defecto, la voz aislada.
    transcribe_audio = audio_path
    if separate_vocals:
        _pc("Aislando voz (Demucs)", 20)
        try:
            from vocal_separator import separate_vocals as _separate
            transcribe_audio = str(_separate(
                audio_path,
                # Demucs ocupa del 20 al 55 % del trabajo total.
                progress_cb=lambda _, pct: _pc(
                    "Aislando voz (Demucs)", 20 + (pct or 0) * 0.35),
            ))
        except Exception as e:
            print(f"Aviso: no se pudo aislar la voz ({e}). Se usará el audio completo.")
            transcribe_audio = audio_path

    _pc("Transcribiendo audio (Whisper)", 55)
    transcription, duration = _transcribe(
        transcribe_audio,
        language,
        model_name,
        vad=vad,
        # Pasar la letra como prompt hacía que Whisper inventara el comienzo
        # sobre el instrumental y, al truncarse en 480 caracteres, perdiera
        # guía exactamente a mitad de la canción. La letra se usa solo para
        # el alineamiento posterior, no para sesgar la transcripción.
        initial_prompt=None,
    )

    whisper_words = []
    for segment_index, seg in enumerate(transcription.get("segments", [])):
        for w in seg.get("words", []):
            norm = normalize_word(w.get("text", ""))
            if norm:
                confidence = w.get("confidence")
                try:
                    confidence = float(confidence) if confidence is not None else None
                except (TypeError, ValueError):
                    confidence = None
                whisper_words.append((norm, w["start"], w["end"], confidence, segment_index))
    _pc("Alineando letra con audio", 90)
    lyric_word_times = [None] * len(lyrics_tokens)
    matched_confidences = [None] * len(lyrics_tokens)
    matched_segments = [None] * len(lyrics_tokens)
    aligned_words = _align_word_sequences(whisper_words, lyrics_tokens)
    for lyric_index, whisper_index in aligned_words.items():
        lyric_word_times[lyric_index] = (
            whisper_words[whisper_index][1],
            whisper_words[whisper_index][2],
        )
        matched_confidences[lyric_index] = whisper_words[whisper_index][3]
        matched_segments[lyric_index] = whisper_words[whisper_index][4]

    # Guardamos qué palabras reconoció Whisper (tiempos fiables) vs. cuáles
    # se rellenaron por interpolación (tiempos aproximados).
    matched_flags = [t is not None for t in lyric_word_times]
    _drop_unreliable_anchors(
        lyric_word_times,
        matched_flags,
        matched_confidences,
        matched_segments,
    )
    line_sizes = [len(_line_words(line)) for stanza in stanzas_raw for line in stanza]
    moved_lines = _apply_line_guides(
        lyric_word_times, matched_flags, matched_confidences, lyrics_tokens,
        line_sizes, _load_line_guides(lyrics_path, stanzas_raw), duration,
    )
    if moved_lines:
        print(f"Versos recolocados con los tiempos del catálogo: {moved_lines}")

    # Resolver todas las omisiones en una sola pasada global. Rellenar primero
    # por línea hacía que una ancla errónea invadiera la siguiente estrofa y
    # que el saneador descartara en cascada tiempos fiables posteriores.
    _fill_missing_times(lyric_word_times, duration, lyrics_tokens)
    lyric_word_times, repaired_flags = _sanitize_word_times(
        lyric_word_times, matched_flags, duration
    )
    # Reconstruir estrofas/líneas con tiempos
    idx = 0
    result_stanzas = []
    for stanza in stanzas_raw:
        result_lines = []
        for line in stanza:
            word_entries = []
            for word in line.split():
                norm = normalize_word(word)
                if not norm:
                    continue
                start, end = lyric_word_times[idx]
                word_entries.append({
                    "text": word,
                    "start": round(start, 3),
                    "end": round(end, 3),
                    "synced": matched_flags[idx],
                    "manual": False,
                    "auto_refined": False,
                    "timing_repaired": repaired_flags[idx],
                    "confidence": (
                        round(matched_confidences[idx], 4)
                        if matched_confidences[idx] is not None
                        else None
                    ),
                })
                idx += 1
            if word_entries:
                line_start = word_entries[0]["start"]
                line_end = word_entries[-1]["end"]
            else:
                line_start = line_end = 0.0
            result_lines.append(
                {"text": line, "start": line_start, "end": line_end, "words": word_entries}
            )
        result_stanzas.append(result_lines)

    _auto_refine_stanzas(result_stanzas)

    data = {
        "cache_version": CACHE_VERSION,
        "audio": str(audio_path),
        "lyrics": str(lyrics_path),
        "lyrics_mtime": Path(lyrics_path).stat().st_mtime,
        "audio_signature": _audio_signature(audio_path),
        "lyrics_signature": _lyrics_signature(lyrics_path),
        "language": transcription.get("language") or language,
        "duration": duration,
        "config": config_sig,
        "stanzas": result_stanzas,
    }
    # Se calcula desde los datos publicados para conservar exactamente el mismo
    # criterio cuando después se corrigen algunas palabras a mano.
    data["quality"] = quality_from_stanzas(result_stanzas)

    _atomic_json_write(cache_path, data)
    print(f"Sincronización guardada en: {cache_path}")

    return data


def flatten_lines(data: dict) -> list:
    """Devuelve todas las líneas de todas las estrofas en una sola lista plana,
    útil para recorrer secuencialmente por tiempo (ej. en el video)."""
    lines = []
    for stanza in data["stanzas"]:
        for line in stanza:
            lines.append(line)
    return lines


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Alinea una letra (.txt) con un audio y genera un cache de sincronización."
    )
    parser.add_argument("letra", help="Ruta al archivo .txt con la letra de la canción.")
    parser.add_argument("-a", "--audio", required=True, help="Ruta al archivo de audio (mp3, wav, etc).")
    parser.add_argument("-l", "--language", default="auto", help="Idioma de la canción (auto, es, en, etc.).")
    parser.add_argument("-m", "--model", default="medium", help="Modelo Whisper a usar (tiny, base, small, medium...).")
    parser.add_argument("-c", "--cache", default=None, help="Ruta del archivo de cache de salida.")
    parser.add_argument("--force", action="store_true", help="Fuerza re-transcripción aunque exista cache.")
    parser.add_argument("--vad", default="auditok", help="VAD a usar: auditok, silero, o 'none' para desactivar.")
    parser.add_argument("--no-separacion", action="store_true", help="No aislar la voz con Demucs (usa el audio completo).")

    args = parser.parse_args()
    vad_arg = None if str(args.vad).lower() in ("none", "no", "off", "") else args.vad
    result = align_lyrics_to_audio(
        args.audio, args.letra, language=args.language, model_name=args.model,
        cache_path=args.cache, force=args.force,
        vad=vad_arg, separate_vocals=not args.no_separacion,
    )
    total_lines = sum(len(s) for s in result["stanzas"])
    print(f"Listo. {len(result['stanzas'])} estrofas, {total_lines} líneas, duración {result['duration']:.1f}s.")
