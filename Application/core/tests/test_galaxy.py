"""Offline tests for the Knowledge Galaxy: note scanning, ranking, captures and voice commands."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import galaxy_intents, knowledge_notes  # noqa: E402

NOTES = {
    "business/Pricing Strategy.md": "# Pricing Strategy\nThree tiers. See [[Supplier Contracts]]. Maria Lopez suggested a loyalty card.",
    "business/Supplier Contracts.md": "Beans from Highland Roasters, renewed every March. See [[Pricing Strategy]].",
    "people/Maria Lopez.md": "Maria Lopez is the shift manager and runs the loyalty card pilot.",
    "projects/Loyalty Card Pilot.md": "Started in October. 10 stamps = free coffee. [[Pricing Strategy]]",
    "projects/Website Redesign.md": "Online ordering on a static site, launching in spring.",
}


class GalaxyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name) / "notes"
        for rel, text in NOTES.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        knowledge_notes.DATA_DIR = Path(self.tmp.name) / "data"
        knowledge_notes.SETTINGS_PATH = knowledge_notes.DATA_DIR / "settings.json"
        self.index = knowledge_notes.NotesIndex(root)
        self.graph = self.index.scan()

    def tearDown(self):
        self.tmp.cleanup()

    def label(self, i):
        return self.graph["nodes"][i]["label"]

    def test_graph_shape(self):
        nodes = self.graph["nodes"]
        self.assertEqual(len(nodes), 5)
        self.assertEqual([n["id"] for n in nodes], list(range(5)))
        self.assertEqual(set(self.graph["groups"]), {"business", "people", "projects"})
        pairs = {frozenset((self.label(l["source"]), self.label(l["target"]))) for l in self.graph["links"]}
        self.assertIn(frozenset(("Pricing Strategy", "Supplier Contracts")), pairs)       # wikilink
        self.assertIn(frozenset(("Maria Lopez", "Pricing Strategy")), pairs)              # title mention
        self.assertNotIn(frozenset(("Website Redesign", "Maria Lopez")), pairs)

    def test_ask_uses_top_notes_and_history(self):
        seen = {}

        def fake_chat(messages):
            seen["messages"] = messages
            return '{"answer": "Maria runs it.", "used": [1], "about_notes": true}'

        result = self.index.ask("who runs the loyalty card pilot?", butler=False, chat=fake_chat)
        self.assertEqual(result["answer"], "Maria runs it.")
        self.assertTrue(result["about_notes"])
        self.assertIn(self.label(result["nodes"][0]), ("Maria Lopez", "Loyalty Card Pilot"))
        self.assertIn("ONLY", seen["messages"][0]["content"])
        small = self.index.ask("tell me a joke", butler=True,
                               chat=lambda m: '{"answer": "Certainly not, sir.", "used": [], "about_notes": false}')
        self.assertEqual(small["nodes"], [])
        self.assertEqual(len(self.index.history), 4)

    def test_remember_creates_note_and_node(self):
        made = self.index.remember("remember that prompt packs make excellent free gifts")
        path = Path(made["path"])
        self.assertTrue(path.is_file())
        self.assertEqual(path.parent.name, "captures")
        self.assertEqual(made["node"]["id"], 5)
        self.assertEqual(made["title"], "Prompt packs make excellent free gifts")

    def test_voice_commands(self):
        m = galaxy_intents.match
        self.assertEqual(m("Ira, open knowledge galaxy"), {"action": "open"})
        self.assertEqual(m("ask my notes who is Maria?"), {"action": "ask", "question": "who is Maria?"})
        self.assertEqual(m("Ira, butler mode on"), {"action": "butler", "on": True})
        self.assertEqual(m("turn off butler mode"), {"action": "butler", "on": False})
        self.assertIsNone(m("remember that milk is low"))                    # IRA's own memory keeps this
        self.assertEqual(m("remember that milk is low", galaxy_open=True), {"action": "remember", "text": "milk is low"})
        self.assertEqual(m("who supplies beans", focused=True), {"action": "ask", "question": "who supplies beans"})
        for text in ("open chrome", "what's the weather", "open 3D studio"):
            self.assertIsNone(m(text, galaxy_open=True), text)


if __name__ == "__main__":
    unittest.main()
