import os
import time
import unittest
from unittest.mock import patch

import numpy as np

import lyrics_sync
from lyrics_sync import (
    _align_word_sequences,
    _drop_unreliable_anchors,
    _fill_missing_times,
    _quality_report,
    normalize_word,
)


class LyricsSyncAlignmentTests(unittest.TestCase):
    def test_sung_ing_normalization_matches_whisper_spelling(self):
        self.assertEqual(normalize_word("runnin'"), "running")
        self.assertEqual(normalize_word("losin’"), "losing")
        self.assertEqual(normalize_word("in"), "in")

    def test_global_alignment_keeps_repeated_choruses_in_order(self):
        lyrics = "intro starts hook one two three quiet missing words fix song hook one two three end".split()
        transcript = "intro starts hook one two three fix song hook one two three end".split()
        whisper_words = [(word, index, index + 0.4, 0.9) for index, word in enumerate(transcript)]

        aligned = _align_word_sequences(whisper_words, lyrics)

        first_hook = lyrics.index("hook")
        second_hook = lyrics.index("hook", first_hook + 1)
        self.assertEqual(aligned[first_hook], transcript.index("hook"))
        self.assertEqual(aligned[second_hook], transcript.index("hook", transcript.index("hook") + 1))
        self.assertEqual(aligned[lyrics.index("fix")], transcript.index("fix"))

    def test_long_gap_is_packed_near_next_anchor_without_destroying_it(self):
        times = [(0.0, 0.5), None, None, None, None, (8.0, 8.4)]
        tokens = ["before", "i", "hate", "to", "cry", "after"]

        _fill_missing_times(times, 10.0, tokens)

        self.assertGreater(times[1][0], 5.0)
        self.assertEqual(times[4][1], 8.0)
        self.assertEqual(times[5], (8.0, 8.4))
        self.assertTrue(all(times[index][1] <= times[index + 1][0] for index in range(len(times) - 1)))

    def test_low_confidence_anchor_before_long_silence_is_discarded(self):
        times = [(169.7, 170.75), (187.69, 188.07), (188.07, 188.35)]
        matched = [True, True, True]
        confidences = [0.1, 0.03, 0.8]

        _drop_unreliable_anchors(times, matched, confidences, [4, 4, 4])

        self.assertIsNone(times[0])
        self.assertFalse(matched[0])
        self.assertEqual(times[1], (187.69, 188.07))

    def test_sustained_word_before_real_segment_break_is_preserved(self):
        times = [(77.6, 78.04), (96.77, 97.19)]
        matched = [True, True]
        confidences = [0.09, 0.33]

        _drop_unreliable_anchors(times, matched, confidences, [8, 9])

        self.assertEqual(times[0], (77.6, 78.04))
        self.assertTrue(matched[0])

    def test_review_quality_requires_review_before_export(self):
        report = _quality_report(
            [True] * 6 + [False] * 4,
            [False] * 10,
            [0.7] * 6 + [None] * 4,
            [False] * 6 + [True] * 2 + [False] * 2,
        )

        self.assertEqual(report["label"], "revisar")
        self.assertFalse(report["playable"])


class WhisperPrecisionTests(unittest.TestCase):
    """Whisper en media precisión transcribe distinto —pierde tildes y mueve
    los tiempos hasta 20 ms—, así que la precisión completa forma parte del
    contrato de sincronía, no es un detalle de rendimiento."""

    def test_la_transcripcion_nunca_pide_media_precision(self):
        captured = {}

        class _FakeWhisper:
            @staticmethod
            def load_model(name, device="cpu"):
                return object()

            @staticmethod
            def load_audio(path):
                return np.zeros(lyrics_sync.WHISPER_SAMPLE_RATE * 2, dtype=np.float32)

            @staticmethod
            def transcribe(model, audio, **kwargs):
                captured.update(kwargs)
                return {"segments": [], "text": ""}

        original_whisper = lyrics_sync.whisper
        original_cache = dict(lyrics_sync._MODEL_CACHE)
        lyrics_sync.whisper = _FakeWhisper
        lyrics_sync._MODEL_CACHE.clear()
        try:
            lyrics_sync._transcribe("audio.flac", "es", "medium")
        finally:
            lyrics_sync.whisper = original_whisper
            lyrics_sync._MODEL_CACHE.clear()
            lyrics_sync._MODEL_CACHE.update(original_cache)

        self.assertIs(captured.get("fp16"), False)


class ModelReleaseTests(unittest.TestCase):
    """El modelo ocupa varios GB: no debe quedarse cargado sin uso."""

    def setUp(self):
        self.loads = []

        class _FakeWhisper:
            @staticmethod
            def load_model(name, device="cpu"):
                self.loads.append(name)
                return object()

        for patcher in (
            patch.object(lyrics_sync, "whisper", _FakeWhisper),
            patch.dict(lyrics_sync._MODEL_CACHE, clear=True),
            patch.object(lyrics_sync, "_empty_gpu_cache"),
            patch.object(lyrics_sync, "MODEL_IDLE_SECONDS", 0.05),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _wait_released(self):
        deadline = time.monotonic() + 3
        while lyrics_sync._MODEL_CACHE and time.monotonic() < deadline:
            time.sleep(0.01)
        return not lyrics_sync._MODEL_CACHE

    def test_se_libera_tras_la_inactividad_y_se_recarga_al_volver(self):
        with lyrics_sync._borrow_model("tiny"):
            pass
        self.assertTrue(self._wait_released())
        with lyrics_sync._borrow_model("tiny"):
            pass
        self.assertEqual(self.loads, ["tiny", "tiny"])
        self.assertTrue(self._wait_released())

    def test_no_se_libera_mientras_se_usa(self):
        with lyrics_sync._borrow_model("tiny"):
            pass
        with lyrics_sync._borrow_model("tiny"):
            time.sleep(0.15)  # vence el plazo del primer uso
            lyrics_sync._release_models()
            self.assertTrue(lyrics_sync._MODEL_CACHE)
        self.assertEqual(self.loads, ["tiny"])
        self.assertTrue(self._wait_released())

    def test_un_fallo_tambien_programa_la_liberacion(self):
        with self.assertRaises(RuntimeError), lyrics_sync._borrow_model("tiny"):
            raise RuntimeError("audio dañado")
        self.assertTrue(self._wait_released())


class LeadingPadTests(unittest.TestCase):
    """Whisper medium se salta el primer verso si la voz entra en seco, así
    que se transcribe con silencio delante y se devuelve el reloj original."""

    def test_antepone_silencio_y_devuelve_los_tiempos_originales(self):
        sr = lyrics_sync.WHISPER_SAMPLE_RATE
        pad = lyrics_sync.LEADING_PAD_SECONDS
        seen = {}

        class _FakeWhisper:
            @staticmethod
            def load_model(name, device="cpu"):
                return object()

            @staticmethod
            def load_audio(path):
                return np.full(sr * 2, 0.1, dtype=np.float32)

            @staticmethod
            def transcribe(model, audio, **kwargs):
                seen["samples"] = len(audio)
                seen["head"] = float(np.abs(audio[: int(pad * sr)]).max())
                return {"segments": [{"start": pad + 0.1, "end": pad + 1.5, "words": [
                    {"text": "supuestamente", "start": pad + 0.1, "end": pad + 0.9},
                    {"text": "ya", "start": pad - 0.2, "end": pad + 1.5},
                ]}]}

        original_whisper = lyrics_sync.whisper
        original_cache = dict(lyrics_sync._MODEL_CACHE)
        lyrics_sync.whisper = _FakeWhisper
        lyrics_sync._MODEL_CACHE.clear()
        try:
            result, duration = lyrics_sync._transcribe("audio.flac", "es", "medium", vad=None)
        finally:
            lyrics_sync.whisper = original_whisper
            lyrics_sync._MODEL_CACHE.clear()
            lyrics_sync._MODEL_CACHE.update(original_cache)

        self.assertEqual(seen["samples"], int(sr * (2 + pad)))
        self.assertEqual(seen["head"], 0.0)
        self.assertAlmostEqual(duration, 2.0)
        segment = result["segments"][0]
        self.assertAlmostEqual(segment["start"], 0.1, places=6)
        self.assertAlmostEqual(segment["words"][0]["end"], 0.9, places=6)
        # Nada puede quedar antes del inicio real del audio.
        self.assertEqual(segment["words"][1]["start"], 0.0)

    def test_el_dispositivo_se_puede_forzar_por_entorno(self):
        previo = os.environ.get("MUSIC_LAB_WHISPER_DEVICE")
        os.environ["MUSIC_LAB_WHISPER_DEVICE"] = "cpu"
        try:
            self.assertEqual(lyrics_sync._select_whisper_device(), "cpu")
        finally:
            if previo is None:
                os.environ.pop("MUSIC_LAB_WHISPER_DEVICE", None)
            else:
                os.environ["MUSIC_LAB_WHISPER_DEVICE"] = previo


class TailRecoveryTests(unittest.TestCase):
    SR = lyrics_sync.WHISPER_SAMPLE_RATE

    def _segment(self, start, end):
        return {"start": start, "end": end, "words": [{"text": "hola", "start": start, "end": end}]}

    def _recover(self, audio, first_end, fake):
        result = {"segments": [self._segment(0.1, first_end)]}
        original = lyrics_sync.whisper
        lyrics_sync.whisper = fake
        try:
            lyrics_sync._recover_uncovered_tail(object(), audio, result, "es", {})
        finally:
            lyrics_sync.whisper = original
        return result

    def test_transcribe_el_tramo_final_y_desplaza_los_tiempos(self):
        calls = []

        class Fake:
            @staticmethod
            def transcribe(model, tail, language=None, **kwargs):
                calls.append(len(tail) / lyrics_sync.WHISPER_SAMPLE_RATE)
                return {"segments": [{"start": 0.4, "end": 5.0, "words": [
                    {"text": "otra", "start": 0.4, "end": 8.0}]}]}

        audio = np.full(self.SR * 20, 0.1, dtype=np.float32)
        result = self._recover(audio, 11.7, Fake)
        self.assertEqual(len(calls), 1)
        recovered = result["segments"][-1]
        self.assertAlmostEqual(recovered["words"][0]["start"], 11.5 + 0.4, places=3)
        self.assertAlmostEqual(lyrics_sync._last_word_end(result), 11.5 + 8.0, places=3)

    def test_no_reintenta_si_el_final_no_tiene_voz(self):
        class Fake:
            @staticmethod
            def transcribe(*args, **kwargs):
                raise AssertionError("no debía transcribir silencio")

        audio = np.zeros(self.SR * 25, dtype=np.float32)
        result = self._recover(audio, 11.7, Fake)
        self.assertEqual(len(result["segments"]), 1)

    def test_no_reintenta_si_el_hueco_es_corto(self):
        class Fake:
            @staticmethod
            def transcribe(*args, **kwargs):
                raise AssertionError("el hueco es menor al mínimo")

        audio = np.full(self.SR * 14, 0.1, dtype=np.float32)
        result = self._recover(audio, 11.7, Fake)
        self.assertEqual(len(result["segments"]), 1)


class LineGuideTests(unittest.TestCase):
    """El .lrc del catálogo corrige versos que Whisper situó en otro momento."""

    TOKENS = ["hola", "que", "tal", "va"] * 8
    SIZES = [4] * 8

    def _case(self, late=(), clock=0.0):
        guides = [(line * 4.0, line * 4.0 + 4.0) for line in range(8)]
        times, confidences = [], []
        for line in range(8):
            base = line * 4.0 + clock + (3.0 if line in late else 0.0)
            times += [(base + k * 0.5, base + k * 0.5 + 0.4) for k in range(4)]
            confidences += [0.01 if line in late else 0.9] * 4
        return times, [True] * 32, confidences, guides

    def _apply(self, times, flags, confidences, guides):
        return lyrics_sync._apply_line_guides(
            times, flags, confidences, self.TOKENS, self.SIZES, guides, 60.0)

    def test_recoloca_solo_los_versos_atrasados(self):
        times, flags, confidences, guides = self._case(late=(1, 2))
        healthy = times[12:]
        self.assertEqual(self._apply(times, flags, confidences, guides), 2)
        self.assertAlmostEqual(times[4][0], 4.0)
        self.assertAlmostEqual(times[8][0], 8.0)
        self.assertEqual(times[12:], healthy)
        self.assertTrue(all(a[1] <= b[0] + 1e-9 for a, b in zip(times, times[1:])))

    def test_respeta_un_desfase_constante_del_catalogo(self):
        times, flags, confidences, guides = self._case(late=(3,), clock=1.0)
        self.assertEqual(self._apply(times, flags, confidences, guides), 1)
        self.assertAlmostEqual(times[12][0], 13.0)

    def test_ignora_un_lrc_de_otra_grabacion(self):
        times, flags, confidences, guides = self._case()
        guides = [(start * 1.6, end * 1.6) for start, end in guides]
        before = list(times)
        self.assertEqual(self._apply(times, flags, confidences, guides), 0)
        self.assertEqual(times, before)

    def test_ancla_el_inicio_no_reconocido_sin_tocar_el_resto(self):
        times, flags, confidences, guides = self._case()
        times[8], flags[8], confidences[8] = None, False, None
        rest = times[9:12]
        self._apply(times, flags, confidences, guides)
        self.assertAlmostEqual(times[8][0], 8.0)
        self.assertEqual(times[9:12], rest)


if __name__ == "__main__":
    unittest.main()
