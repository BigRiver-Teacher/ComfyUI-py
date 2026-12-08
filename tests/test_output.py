import os
import tempfile
import unittest

from comfy_batch.output import unique_path


class OutputNamingTests(unittest.TestCase):
    def test_duplicate_uses_fullwidth_parentheses(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = unique_path(tmp, 12345, "ComfyUI_00001.png")
            self.assertEqual(first, os.path.join(tmp, "12345.png"))
            with open(first, "wb") as f:
                f.write(b"x")
            second = unique_path(tmp, 12345, "ComfyUI_00002.png")
            self.assertEqual(second, os.path.join(tmp, "12345（1）.png"))
            with open(second, "wb") as f:
                f.write(b"x")
            third = unique_path(tmp, 12345, "ComfyUI_00003.png")
            self.assertEqual(third, os.path.join(tmp, "12345（2）.png"))

    def test_extension_preserved_and_respects_reserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            reserved = {os.path.abspath(os.path.join(tmp, "9.webp"))}
            path = unique_path(tmp, 9, "image.webp", reserved)
            self.assertEqual(path, os.path.join(tmp, "9（1）.webp"))


if __name__ == "__main__":
    unittest.main()
