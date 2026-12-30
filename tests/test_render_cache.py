"""Las caches del render existen solo para ganar velocidad: estas pruebas
fijan que no cambien ni un solo píxel del frame resultante."""

import unittest

from PIL import Image, ImageDraw

import tiktok_generator as generator


class RenderCacheTests(unittest.TestCase):
    def test_el_ancho_cacheado_coincide_con_una_medicion_nueva(self):
        font = generator._load_font(
            generator.FONT_FAMILIES["modern"]["bold"], 54
        )
        draw = ImageDraw.Draw(Image.new("RGBA", (4, 4)))

        for text in ("Yonaguni", "ya no me llegan", " ", "Nagú, ni le he llegado"):
            with self.subTest(text=text):
                bbox = draw.textbbox((0, 0), text, font=font)
                self.assertEqual(
                    generator._measure_text_width(text, font), bbox[2] - bbox[0]
                )


if __name__ == "__main__":
    unittest.main()
