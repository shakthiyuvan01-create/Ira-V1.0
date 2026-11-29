"""Offline tests for the folder organizer (temp folder only) and new tool declarations."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from actions.folder_organizer import TOOL as ORGANIZER, folder_organizer  # noqa: E402
from actions.food_nutrition import TOOL as FOOD  # noqa: E402


class OrganizerTests(unittest.TestCase):
    def test_preview_changes_nothing_and_apply_is_undoable(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ("a.jpg", "b.pdf", "keep.lnk", "mystery.xyz"):
                (folder / name).write_text("x")
            self.assertIn("would move 2 files", folder_organizer({"path": tmp}))
            self.assertTrue((folder / "a.jpg").exists())
            folder_organizer({"action": "apply", "path": tmp})
            self.assertTrue((folder / "Images" / "a.jpg").exists())
            self.assertTrue((folder / "keep.lnk").exists())
            from core.undo import undo_last
            undo_last()
            self.assertTrue((folder / "a.jpg").exists())
            self.assertFalse((folder / "Images").exists())

    def test_declarations(self):
        for tool in (ORGANIZER, FOOD):
            self.assertEqual(tool["parameters"]["type"], "OBJECT")
            self.assertTrue(callable(tool["handler"]))


if __name__ == "__main__":
    unittest.main()
