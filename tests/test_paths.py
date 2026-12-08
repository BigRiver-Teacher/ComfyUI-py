import os
import tempfile
import unittest

from comfy_batch.paths import clean_path, normalize_path


class PathTests(unittest.TestCase):
    def test_clean_removes_whitespace_and_invisible_chars(self):
        self.assertEqual(clean_path("  \u200bD:\\work\\out\u200d  "), "D:\\work\\out")
        self.assertEqual(clean_path("\ufeffD:\\x"), "D:\\x")
        self.assertEqual(clean_path(""), "")

    def test_normalize_absolute_path_with_dirty_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            dirty = " \u200b" + tmp + " "
            self.assertEqual(normalize_path(dirty), os.path.abspath(tmp))

    @unittest.skipUnless(os.name == "nt", "Windows drive path normalization")
    def test_normalize_leading_slash_drive(self):
        with tempfile.TemporaryDirectory() as tmp:
            drive_path = os.path.abspath(tmp)
            slash_path = "/" + drive_path
            self.assertEqual(normalize_path(slash_path), drive_path)


if __name__ == "__main__":
    unittest.main()
