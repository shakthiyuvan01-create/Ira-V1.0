"""Offline tests for Instagram / YouTube: voice matching, write planning and the Graph calls."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from actions import social_instagram as ig  # noqa: E402
from actions import social_youtube as yt  # noqa: E402
from core import social_intents  # noqa: E402


class IntentTests(unittest.TestCase):
    def setUp(self):
        social_intents._last_platform = ""

    def test_reads(self):
        cases = {
            "read my YouTube comments": ("youtube_account", "comments"),
            "IRA, read my latest youtube comments please": ("youtube_account", "comments"),
            "how many subscribers do I have": ("youtube_account", "stats"),
            "show my latest YouTube videos": ("youtube_account", "videos"),
            "connect youtube": ("youtube_account", "connect"),
            "read my Instagram DMs": ("instagram_account", "dms"),
            "check my insta messages": ("instagram_account", "dms"),
            "instagram insights": ("instagram_account", "profile"),
            "my instagram posts": ("instagram_account", "posts"),
            "read comments on my instagram": ("instagram_account", "comments"),
        }
        for text, (tool, action) in cases.items():
            got = social_intents.match(text)
            self.assertIsNotNone(got, text)
            self.assertEqual((got[0], got[1]["action"]), (tool, action), text)

    def test_writes(self):
        self.assertEqual(social_intents.match("upload this video to YouTube as unlisted titled My Vlog"),
                         ("youtube_account", {"action": "upload", "privacy": "unlisted", "title": "My Vlog"}))
        self.assertEqual(social_intents.match(r"upload C:\Videos\trip.mp4 to youtube")[1]["path"],
                         r"C:\Videos\trip.mp4")
        tool, args = social_intents.match("post https://x.com/a.jpg to instagram with caption sunset vibes")
        self.assertEqual(args, {"action": "post", "path": "https://x.com/a.jpg", "caption": "sunset vibes"})
        self.assertEqual(social_intents.match("post this reel to instagram")[1]["kind"], "reel")

    def test_reply_follows_last_platform(self):
        self.assertIsNone(social_intents.match("reply to comment 2 with thanks"))
        social_intents.match("read my instagram comments")
        self.assertEqual(social_intents.match("reply to comment two with thanks!"),
                         ("instagram_account", {"action": "reply", "comment": "2", "text": "thanks"}))
        self.assertEqual(social_intents.match("reply to youtube comment 1 saying glad you liked it")[0],
                         "youtube_account")

    def test_not_social(self):
        for text in ("play lofi on youtube", "open youtube", "what is instagram",
                     "search for cats on youtube", "post a message to slack"):
            self.assertIsNone(social_intents.match(text), text)


class FakeResponse:
    def __init__(self, data, status=200):
        self._data, self.status_code, self.ok, self.text = data, status, status < 400, json.dumps(data)

    def json(self):
        return self._data


class InstagramTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name) / "api_keys.json"
        self.cfg.write_text(json.dumps({"instagram_access_token": "IGAAtest",
                                        "instagram_user_id": "1784"}))
        self.patch = mock.patch.object(ig, "CONFIG_PATH", self.cfg)
        self.patch.start()
        ig._last_comments = []

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_host_by_token(self):
        self.assertEqual(ig._host("IGAAx"), "https://graph.instagram.com")
        self.assertEqual(ig._host("EAAx"), "https://graph.facebook.com")

    def test_not_configured(self):
        self.cfg.write_text("{}")
        self.assertIn("Settings → Social", ig.instagram_account({"action": "profile"}))

    def test_comments_then_reply_plan(self):
        calls = []

        def fake(method, url, params=None, data=None, timeout=None):
            calls.append((method, url, params or data))
            if url.endswith("/1784/media"):
                return FakeResponse({"data": [{"id": "m1", "caption": "Beach day", "comments_count": 1}]})
            if url.endswith("/m1/comments"):
                return FakeResponse({"data": [{"id": "c9", "text": "Love it", "username": "ana",
                                               "timestamp": "2026-11-30T10:00:00+0000"}]})
            if url.endswith("/c9/replies"):
                return FakeResponse({"id": "r1"})
            return FakeResponse({"error": {"message": "unexpected", "code": 1}}, 400)

        with mock.patch.object(ig._session, "request", side_effect=fake):
            out = ig.latest_comments()
            self.assertIn("@ana", out)
            title, detail = ig.describe_write({"action": "reply", "comment": "1", "text": "Thanks!"})
            self.assertIn("Love it", detail)
            self.assertEqual(ig.run_write({"action": "reply", "comment": "1", "text": "Thanks!"}),
                             "Reply posted on Instagram.")
        self.assertEqual(calls[-1][0], "POST")
        self.assertEqual(calls[-1][2]["message"], "Thanks!")

    def test_expired_token_is_explained(self):
        with mock.patch.object(ig._session, "request",
                               return_value=FakeResponse({"error": {"code": 190, "message": "x"}}, 400)):
            self.assertIn("expired", ig.instagram_account({"action": "posts"}))

    def test_local_photo_needs_public_link(self):
        with tempfile.NamedTemporaryFile(suffix=".jpg") as f:
            with self.assertRaises(ValueError) as e:
                ig.plan_post({"path": f.name})
            self.assertIn("public", str(e.exception))
        with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
            self.assertEqual(ig.plan_post({"path": f.name, "caption": "hi"})["kind"], "reel")
        self.assertEqual(ig.plan_post({"path": "https://cdn.x/p.png"})["kind"], "photo")

    def test_publish_photo(self):
        def fake(method, url, params=None, data=None, timeout=None):
            if url.endswith("/1784/media"):
                return FakeResponse({"id": "cont1"})
            if url.endswith("/1784/media_publish"):
                self.assertEqual(data["creation_id"], "cont1")
                return FakeResponse({"id": "post1"})
            if url.endswith("/post1"):
                return FakeResponse({"permalink": "https://instagram.com/p/abc"})
            return FakeResponse({"error": {"message": url}}, 400)

        with mock.patch.object(ig._session, "request", side_effect=fake):
            out = ig.run_write({"action": "post", "path": "https://cdn.x/p.jpg", "caption": "hi"})
        self.assertEqual(out, "Photo posted on Instagram: https://instagram.com/p/abc.")


class YouTubeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.patches = [mock.patch.object(yt, "CONFIG_DIR", d),
                        mock.patch.object(yt, "CLIENT_SECRET_PATH", d / "client.json"),
                        mock.patch.object(yt, "TOKEN_PATH", d / "token.json")]
        for p in self.patches:
            p.start()
        yt._last_comments = []

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_setup_flow_messages(self):
        self.assertIn("isn't set up", yt.youtube_account({"action": "stats"}))
        with self.assertRaises(ValueError):
            yt.save_client_secret('{"foo": 1}')
        msg = yt.save_client_secret(json.dumps({"installed": {"client_id": "abc"}}))
        self.assertEqual(msg, "YouTube client saved.")
        self.assertIn("CONNECT YOUTUBE", yt.youtube_account({"action": "stats"}))

    def test_reply_needs_a_read_first(self):
        with self.assertRaises(ValueError):
            yt.describe_write({"action": "reply", "comment": "2", "text": "hi"})
        yt._last_comments = [{"id": "Ug1", "author": "Bo", "text": "Nice", "video": "V"}]
        title, detail = yt.describe_write({"action": "reply", "comment": "1", "text": "Thanks"})
        self.assertIn("Bo", detail)

    def test_upload_plan_shows_file(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
            f.write(b"0" * 1024)
            f.flush()
            title, detail = yt.describe_write({"action": "upload", "path": f.name})
        self.assertIn("Visibility: private", detail)
        self.assertIn(f.name, detail)


if __name__ == "__main__":
    unittest.main()
