"""Tests for reading settings."""
import unittest
from pathlib import Path

import config


class TestPaths(unittest.TestCase):
    def test_relative_path_is_inside_the_project_folder(self):
        self.assertEqual(Path(config.project_path("data/app.db")), config.BASE_DIR / "data" / "app.db")

    def test_absolute_path_stays_as_it_is(self):
        absolute = str(Path("C:/somewhere/app.db").resolve())
        self.assertEqual(config.project_path(absolute), absolute)


if __name__ == "__main__":
    unittest.main()
