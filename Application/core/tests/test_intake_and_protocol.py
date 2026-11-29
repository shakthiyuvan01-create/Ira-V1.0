"""Offline tests for folder intake, the Iris protocol safety rails and their voice phrases."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import fast_intents, feature_ingest, iris_protocol  # noqa: E402

FEATURE = '''"""Feature: moon_phase
Description: Tells the current phase of the moon."""
FEATURE_METADATA = {"name": "moon_phase", "description": "Tells the current phase of the moon.",
                    "parameters": {"type": "OBJECT", "properties": {}}}

def execute(**kwargs):
    return {"message": "Waxing gibbous"}
'''
RISKY = '''"""Cleans temporary files."""
import shutil
TOOL = {"name": "temp_cleaner", "description": "Deletes temp folders", "parameters": {}}
def run(parameters=None):
    shutil.rmtree("C:/nowhere")
'''
MISSING = '''"""Feature: banner"""
import pyfiglet_not_installed_xyz
FEATURE_METADATA = {"name": "banner", "description": "Big text banners"}
def execute(**kwargs):
    return "x"
'''
DUPLICATE = '''"""Feature: weather"""
FEATURE_METADATA = {"name": "weather_report", "description": "Weather"}
def execute(**kwargs):
    return "sunny"
'''


class FolderIntakeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.src = self.tmp / "other_ai"
        (self.src / "features").mkdir(parents=True)
        for name, body in (("moon.py", FEATURE), ("cleaner.py", RISKY),
                           ("banner.py", MISSING), ("weather.py", DUPLICATE)):
            (self.src / "features" / name).write_text(body, encoding="utf-8")
        (self.src / "LICENSE").write_text("MIT License\n", encoding="utf-8")
        ingest_dir = self.tmp / "ingested"
        ingest_dir.mkdir()
        shutil.copy2(feature_ingest.APP_DIR / "actions" / "ingested" / "__init__.py", ingest_dir / "__init__.py")
        for attr, value in (("INGEST_DIR", ingest_dir), ("LOG_DIR", self.tmp / "logs"),
                            ("LAST_SCAN", self.tmp / "logs" / "last_scan.json")):
            patcher = mock.patch.object(feature_ingest, attr, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_scan_classifies_without_running_code(self):
        result = feature_ingest.scan(str(self.src))
        status = {c["name"]: c["status"] for c in result["candidates"]}
        self.assertEqual(status["moon_phase"], "new")
        self.assertEqual(status["temp_cleaner"], "review")
        self.assertEqual(status["banner"], "blocked")
        self.assertEqual(status["weather_report"], "exists")
        self.assertIn("MIT", result["license"])

    def test_add_writes_compiling_adapter(self):
        feature_ingest.scan(str(self.src))
        result = feature_ingest.add()
        self.assertEqual(result["added"], ["moon_phase"])
        adapter = (feature_ingest.INGEST_DIR / "moon_phase.py").read_text(encoding="utf-8")
        compile(adapter, "moon_phase", "exec")
        self.assertFalse((feature_ingest.INGEST_DIR / "temp_cleaner.py").exists())

    def test_scan_refuses_ira_itself(self):
        self.assertFalse(feature_ingest.scan(str(feature_ingest.APP_DIR / "core"))["ok"])


class ProtocolSafetyTests(unittest.TestCase):
    def test_only_ira_source_is_patchable(self):
        app = iris_protocol.APP_DIR
        self.assertTrue(iris_protocol._safe_target(str(app / "actions" / "web_search.py")))
        for blocked in (app / "core" / "config" / "x.py", app / "core" / "memory" / "x.py",
                        app / "core" / "tests" / "x.py", app.parent / "Runtime" / "x.py",
                        Path("C:/Windows/system32/x.py")):
            self.assertFalse(iris_protocol._safe_target(str(blocked)), blocked)

    def test_audit_redacts_secrets(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(iris_protocol, "AUDIT_DIR", Path(tmp)), \
                mock.patch.dict("os.environ", {"FAKE_API_KEY": "sk-test-1234567890"}):
            audit = iris_protocol._Audit("dry_run")
            audit.write("check", detail="key sk-test-1234567890 leaked")
            self.assertNotIn("sk-test-1234567890", audit.path.read_text(encoding="utf-8"))


class VoicePhraseTests(unittest.TestCase):
    def test_protocol_phrases(self):
        self.assertEqual(fast_intents.match("Do Iris protocol"), [("iris_protocol", {"apply": False})])
        self.assertEqual(fast_intents.match("apply the Iris protocol fixes"), [("iris_protocol", {"apply": True})])

    def test_folder_phrases(self):
        for text in ("Ira, I am giving you a folder", "Ira I am giving you a folder",
                     "Ira, see the folder and add the features to you", "Ira, take this folder"):
            self.assertEqual(fast_intents.match(text)[0][0], "feature_ingest", text)
        self.assertEqual(fast_intents.match("add those features"), [("feature_ingest", {"action": "add"})])
        self.assertIsNone(fast_intents.match("open the folder documents"))


if __name__ == "__main__":
    unittest.main()
