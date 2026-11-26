"""Regression tests for Java armor texture conversion."""

import unittest
from pathlib import Path

from PIL import Image

from stage_armor import armor_element, model_parts, restore_planar_face, square_armor_sprite


SOURCE = Path(__file__).resolve().parent.parent / "src/main"


def face_texels(face, alpha):
    u0, v0, u1, v1 = face["uv"]
    width, height = alpha.size
    columns = [round(u * width / 16) for u in (u0, u1)]
    rows = [round(v * height / 16) for v in (v0, v1)]
    horizontal = range(min(columns), max(columns))
    vertical = range(min(rows), max(rows))
    if columns[0] > columns[1]:
        horizontal = reversed(horizontal)
    if rows[0] > rows[1]:
        vertical = reversed(vertical)
    horizontal = tuple(horizontal)
    return [tuple(alpha.getpixel((x, y)) for x in horizontal) for y in vertical]


class ArmorConversionTest(unittest.TestCase):
    def test_square_atlas_preserves_texture_and_uvs(self):
        textures = SOURCE / "resources/assets/sgjourney/textures/models/armor"
        for helmet in ("falcon", "jackal"):
            with self.subTest(helmet=helmet), Image.open(textures / f"{helmet}_helmet.png") as texture:
                original = texture.convert("RGBA")
                sprite = square_armor_sprite(texture)
                self.assertEqual(sprite.size, (64, 64))
                self.assertEqual(sprite.crop((0, 0, 64, 32)).tobytes(), original.tobytes())
                self.assertIsNone(sprite.crop((0, 32, 64, 64)).getbbox())
                original_face = armor_element((0, 0), (-4, -8, -4, 8, 8, 8), 1, original.size)
                converted_face = armor_element((0, 0), (-4, -8, -4, 8, 8, 8), 1, sprite.size)
                for direction in original_face["faces"]:
                    self.assertEqual(
                        face_texels(original_face["faces"][direction], original),
                        face_texels(converted_face["faces"][direction], sprite),
                    )

    def test_source_flaps_are_visible_from_both_sides(self):
        models = SOURCE / "java/net/povstalec/sgjourney/client/models/entity"
        textures = SOURCE / "resources/assets/sgjourney/textures/models/armor"
        for helmet in ("falcon", "jackal"):
            size, parts = model_parts(models / f"{helmet.capitalize()}ArmorModel.java")
            with Image.open(textures / f"{helmet}_helmet.png") as texture:
                alpha = texture.convert("RGBA").getchannel("A")
            restored = []
            for name, (_, _, boxes) in parts.items():
                for uv, box, deform in boxes:
                    element = armor_element(uv, box, deform, size)
                    if not restore_planar_face(element, alpha):
                        continue
                    with self.subTest(helmet=helmet, part=name):
                        restored.append(name)
                        north = face_texels(element["faces"]["north"], alpha)
                        south = face_texels(element["faces"]["south"], alpha)
                        self.assertEqual(north, [tuple(reversed(row)) for row in south])
                        values = {texel for row in north for texel in row}
                        self.assertIn(0, values)
                        self.assertIn(255, values)
            self.assertCountEqual(restored, [f"{helmet}_flap_left", f"{helmet}_flap_right"])


if __name__ == "__main__":
    unittest.main()
