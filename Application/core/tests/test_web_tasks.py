"""Offline tests for browser tasks ("open Chrome and search for Reddit").

No browser opens and no web search runs: both are passed in as fakes.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import web_tasks  # noqa: E402


class FakeBrowser:
    def __init__(self):
        self.opened = []

    def __call__(self, url, browser):
        self.opened.append((url, browser))
        return f"Opened in {browser or 'default'}: {url}"


def fake_search(results):
    return lambda query: [{"title": u, "url": u} for u in results]


class ParsingTests(unittest.TestCase):
    def test_open_browser_and_search(self):
        cases = {
            "Open Chrome and search for Reddit.":
                {"action": "search", "query": "Reddit", "browser": "chrome", "open_result": True},
            "Ira, open Google Chrome, and search for the best laptops":
                {"action": "search", "query": "the best laptops", "browser": "chrome", "open_result": True},
            "open edge and search for pizza near me":
                {"action": "search", "query": "pizza near me", "browser": "edge", "open_result": True},
            "open chrome and just search for cats":
                {"action": "search", "query": "cats", "browser": "chrome", "open_result": False},
            "search google for python tutorials and open the first result":
                {"action": "search", "query": "python tutorials", "browser": None, "open_result": True},
            "google reddit and open it":
                {"action": "search", "query": "reddit", "browser": None, "open_result": True},
            "search for lofi music on YouTube":
                {"action": "search", "query": "lofi music", "browser": None, "open_result": False,
                 "site": "youtube"},
            "open chrome and go to reddit": {"action": "go_to", "site": "reddit", "browser": "chrome"},
            "open github.com in chrome": {"action": "go_to", "site": "github.com", "browser": "chrome"},
        }
        for text, expected in cases.items():
            self.assertEqual(web_tasks.match(text), expected, text)

    def test_left_for_other_handlers(self):
        # Plain questions go to IRA's answer; "open chrome"/"open youtube" keep their old route.
        for text in ("search for cats", "what is the weather", "open chrome", "open youtube",
                     "open chrome and youtube", "open notepad and type hi", ""):
            self.assertIsNone(web_tasks.match(text), text)

    def test_two_tasks_in_one_sentence(self):
        tasks = web_tasks.match_all("Open Chrome and search for YouTube, open Chrome and search for Reddit")
        self.assertEqual([t["query"] for t in tasks], ["YouTube", "Reddit"])


class RunTests(unittest.TestCase):
    def test_search_then_open_site_home_page(self):
        browser = FakeBrowser()
        reply = web_tasks.handle(
            web_tasks.match("open chrome and search for reddit"), opener=browser,
            search=fake_search(["https://www.reddit.com/r/all/", "https://en.wikipedia.org/wiki/Reddit"]),
            pause=0)
        self.assertEqual(browser.opened, [
            ("https://www.google.com/search?q=reddit", "chrome"),
            ("https://www.reddit.com/", "chrome"),
        ])
        self.assertEqual(reply, "Searched Google for reddit in Chrome and opened reddit.com.")

    def test_search_opens_top_result_and_skips_search_pages(self):
        browser = FakeBrowser()
        web_tasks.handle(
            {"action": "search", "query": "best laptops", "browser": "edge", "open_result": True},
            opener=browser, pause=0,
            search=fake_search(["https://duckduckgo.com/y.js?ad", "https://www.rtings.com/laptop"]))
        self.assertEqual(browser.opened[-1], ("https://www.rtings.com/laptop", "edge"))

    def test_site_name_falls_back_when_web_search_fails(self):
        def broken(_query):
            raise OSError("offline")
        browser = FakeBrowser()
        reply = web_tasks.handle(web_tasks.match("open chrome and search for youtube"),
                                 opener=browser, search=broken, pause=0)
        self.assertEqual(browser.opened[-1], ("https://www.youtube.com/", "chrome"))
        self.assertIn("opened youtube.com", reply)

    def test_just_search_opens_only_results(self):
        browser = FakeBrowser()
        web_tasks.handle(web_tasks.match("search youtube for lofi beats"), opener=browser,
                         search=fake_search(["https://x.example"]), pause=0)
        self.assertEqual(browser.opened, [("https://www.youtube.com/results?search_query=lofi+beats", None)])

    def test_go_to(self):
        browser = FakeBrowser()
        reply = web_tasks.handle(web_tasks.match("open github.com in chrome"), opener=browser)
        self.assertEqual(browser.opened, [("https://github.com", "chrome")])
        self.assertEqual(reply, "Opened github.com in Chrome.")


if __name__ == "__main__":
    unittest.main()
