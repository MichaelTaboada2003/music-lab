"""El Formato Reproductor: que se mueva como la web y que un mismo instante dé
siempre el mismo cuadro, venga de la exportación o de la vista previa."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import numpy as np
from PIL import Image

import player_video
from player_video import LINE_ACTIVE, LINE_FUTURE, LINE_NEXT, LINE_PAST, Motion, PlayerScene, _Lyrics


def _line(text, start, duration=3.0):
    words = text.split()
    step = duration / len(words)
    return {
        "text": text, "start": start, "end": start + duration,
        "words": [
            {"text": word, "start": start + i * step, "end": start + (i + 1) * step}
            for i, word in enumerate(words)
        ],
    }


STANZAS = [
    [_line("Ya no me llegan tus cartas", 0.0), _line("y yo sigo aquí esperando", 3.0),
     _line("todas las noches de rodillas", 6.0)],
    [_line("si me das tu dirección", 9.0), _line("yo te mando mil cartas", 20.0)],
]


def _lyrics(flow="block", start=None, end=None):
    return _Lyrics(STANZAS, flow, start, end, 1.86, (1100.0, 890.0))


class LyricsTests(unittest.TestCase):
    def test_el_verso_activo_queda_centrado_y_el_cambio_es_continuo(self):
        lyrics = _lyrics()
        for index, line in enumerate(lyrics.lines):
            settled = line.start + player_video.SCROLL_SECONDS
            self.assertAlmostEqual(float(lyrics.scroll.at(settled)[0]), lyrics.centers[index], places=6)
        positions = [float(lyrics.scroll.at(i / 60)[0]) for i in range(60 * 22)]
        steps = np.diff(positions)
        self.assertGreaterEqual(steps.min(), 0)          # nunca retrocede
        self.assertLess(steps.max(), 0.12 * 300)         # ni salta de golpe

    def test_estados_de_cada_verso(self):
        lyrics = _lyrics()
        first, second = lyrics.styles[0], lyrics.styles[1]
        self.assertEqual(tuple(first.at(-1.0)), LINE_NEXT)
        self.assertEqual(tuple(first.at(2.0)), LINE_ACTIVE)
        self.assertEqual(tuple(first.at(5.0)), LINE_PAST)
        self.assertEqual(tuple(second.at(2.9)), LINE_FUTURE)
        self.assertEqual(tuple(second.at(4.0)), LINE_ACTIVE)

    def test_solo_entra_la_letra_del_fragmento(self):
        self.assertEqual([line.start for line in _lyrics(start=6.0, end=9.5).lines], [6.0, 9.0])
        self.assertEqual(_lyrics(start=100.0, end=110.0).lines, [])

    def test_una_linea_por_pantalla_oculta_las_demas(self):
        lyrics = _lyrics("line")
        self.assertEqual([float(style.at(4.0)[0]) for style in lyrics.styles], [0, 1, 0, 0, 0])

    def test_la_cuenta_de_entrada_solo_sale_tras_un_silencio(self):
        lyrics = _lyrics()
        self.assertIsNone(lyrics.cue(5.0))    # versos seguidos
        self.assertIsNone(lyrics.cue(15.0))   # aún falta mucho
        three, two, one = (lyrics.cue(20.0 - wait) for wait in (2.5, 1.5, 0.5))
        self.assertEqual([sum(dot > 0.9 for dot in dots) for dots in (three, two, one)], [3, 2, 1])

    def test_filas_parejas_sin_perder_palabras(self):
        rows = player_video._balanced_rows([100, 100, 100, 100, 100], 10, 450)
        self.assertEqual([len(row) for row in rows], [3, 2])
        self.assertEqual([i for row in rows for i in row], [0, 1, 2, 3, 4])


class SceneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(1)
        t = np.arange(44100 * 22) / 44100
        beat = np.exp(-((t * 2) % 1) * 9) * np.sin(2 * np.pi * 70 * t)
        cls.motion = Motion((0.7 * beat + 0.03 * rng.standard_normal(len(t))).astype(np.float32))

    def _scene(self, **options):
        return PlayerScene("Yonaguni", "Bad Bunny", motion=self.motion, **options)

    def test_un_instante_da_siempre_el_mismo_cuadro(self):
        times = (0.0, 0.21, 3.05, 6.1, 9.2, 18.5, 20.3)
        for flow in ("block", "line"):
            warm_scene = self._scene()
            warm = [np.array(warm_scene.frame(STANZAS, t, 22.0, lyric_flow=flow)) for t in times]
            for t, expected in reversed(list(zip(times, warm))):
                with self.subTest(flow=flow, t=t):
                    cold = np.array(self._scene().frame(STANZAS, t, 22.0, lyric_flow=flow))
                    self.assertTrue(np.array_equal(cold, expected))

    def test_avanzar_en_orden_da_los_mismos_cuadros_que_saltar(self):
        ordered = self._scene()
        for i in range(12):
            last = np.array(ordered.frame(STANZAS, 9.0 + i / 60, 22.0))
        self.assertTrue(np.array_equal(last, np.array(self._scene().frame(STANZAS, 9.0 + 11 / 60, 22.0))))

    def test_el_relleno_avanza_con_la_voz(self):
        scene = self._scene()

        def green(t):
            stage = np.array(scene.frame(STANZAS, t, 22.0))[480:600, 620:1880].astype(int)
            return int(((stage[..., 1] > 150) & (stage[..., 0] < 90)).sum())

        amounts = [green(t) for t in (10.0, 10.8, 11.5, 12.0)]
        self.assertEqual(amounts, sorted(amounts))
        self.assertGreater(amounts[-1], amounts[0] * 2)

    def test_las_luces_se_mueven_con_la_musica(self):
        scene = self._scene()
        strip = np.s_[0:36, :]
        self.assertFalse(np.array_equal(np.array(scene._backdrop(2.0))[strip], np.array(scene._backdrop(8.0))[strip]))

    def test_el_fondo_toma_el_color_de_la_portada(self):
        with TemporaryDirectory() as folder:
            tints = {}
            for name, color in (("rojo", (200, 30, 40)), ("azul", (20, 60, 210))):
                path = Path(folder) / f"{name}.png"
                Image.new("RGB", (300, 300), color).save(path)
                frame = np.array(self._scene(cover_path=path).frame(STANZAS, 2.0, 22.0))
                tints[name] = frame[0:36].reshape(-1, 3).mean(axis=0)
        self.assertGreater(tints["rojo"][0], tints["rojo"][2])
        self.assertGreater(tints["azul"][2], tints["azul"][0])

    def test_portada_ilegible_o_sin_letra_no_rompe_el_cuadro(self):
        with TemporaryDirectory() as folder:
            broken = Path(folder) / "rota.jpg"
            broken.write_bytes(b"no es una imagen")
            frame = self._scene(cover_path=broken).frame([], 1.0)
        self.assertEqual(frame.size, player_video.BASE_SIZE)

    def test_sin_las_fuentes_del_proyecto_usa_las_del_sistema(self):
        missing = Path("no-existe.ttf")
        with mock.patch.multiple(player_video, _UI_FONT=missing, _DISPLAY_FONT=missing):
            frame = self._scene().frame(STANZAS, 2.0, 22.0)
        self.assertEqual(frame.size, player_video.BASE_SIZE)


if __name__ == "__main__":
    unittest.main()
