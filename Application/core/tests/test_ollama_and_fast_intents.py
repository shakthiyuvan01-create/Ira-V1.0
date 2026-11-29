"""Offline tests for the Ollama provider helpers, provider order and fast intents."""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import fast_intents  # noqa: E402
from core.providers import manager  # noqa: E402
from core.providers.ollama import OllamaProvider  # noqa: E402


def _tool(name, description=""):
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": {"type": "object", "properties": {}}}}


class FastIntentTests(unittest.TestCase):
    def test_youtube_play_keeps_query_case(self):
        self.assertEqual(fast_intents.match("Play Lo-Fi Beats on YouTube"),
                         [("youtube_video", {"action": "play", "query": "Lo-Fi Beats"})])

    def test_volume_commands(self):
        self.assertEqual(fast_intents.match("set volume to 40"),
                         [("computer_settings", {"action": "volume_set", "value": "40"})])
        self.assertEqual(fast_intents.match("please turn the volume up"),
                         [("computer_settings", {"action": "volume_up"})])
        self.assertEqual(fast_intents.match("mute"),
                         [("computer_settings", {"action": "toggle_mute"})])

    def test_notepad_two_steps(self):
        steps = fast_intents.match("open notepad and type Hello World")
        self.assertEqual([s[0] for s in steps], ["open_app", "computer_settings"])
        self.assertEqual(steps[1][1]["value"], "Hello World")

    def test_nasa_wallpaper(self):
        self.assertEqual(fast_intents.match("set the NASA picture as my wallpaper")[0][0],
                         "nasa_wallpaper")

    def test_ordinary_questions_fall_through(self):
        for text in ("what is the volume of a sphere",
                     "tell me about today's NASA picture, don't change my wallpaper", "open my project called ira",
                     "tell me about youtube's history and why people play videos on youtube a lot"):
            self.assertIsNone(fast_intents.match(text), text)


class OllamaHelperTests(unittest.TestCase):
    def test_select_tools_limits_and_ranks(self):
        tools = [_tool(f"tool_{i}", "unrelated thing") for i in range(30)]
        tools.append(_tool("weather_report", "Gets the weather forecast for a city. " + "x " * 300))
        tools.append(_tool("open_app", "Opens an application"))
        with mock.patch.dict(os.environ, {"OLLAMA_MAX_TOOLS": "5"}):
            chosen = OllamaProvider.select_tools(
                [{"role": "user", "content": "what's the weather in Chennai"}], tools)
        names = [t["function"]["name"] for t in chosen]
        self.assertEqual(names, ["open_app", "weather_report"])  # fixed core order; unrelated dropped
        self.assertLess(len(chosen[0]["function"]["description"]), 260)

    def test_to_ollama_converts_tool_history(self):
        history = [
            {"role": "user", "content": "weather?"},
            {"role": "assistant", "content": "", "tool_calls": [{
                "id": "c1", "type": "function",
                "function": {"name": "weather_report", "arguments": json.dumps({"city": "Chennai"})}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "Sunny"},
        ]
        out = OllamaProvider._to_ollama(history)
        self.assertEqual(out[1]["tool_calls"][0]["function"]["arguments"], {"city": "Chennai"})
        self.assertEqual(out[2]["tool_name"], "weather_report")

    def test_chat_with_tools_returns_openai_shape(self):
        provider = OllamaProvider()
        reply = {"role": "assistant", "content": "<think>x</think>",
                 "tool_calls": [{"function": {"name": "open_app", "arguments": {"app_name": "notepad"}}}]}
        with mock.patch.object(provider, "_chat_request", return_value=reply):
            message = provider.chat_with_tools([{"role": "user", "content": "open notepad"}],
                                               [_tool("open_app")])
        call = message["tool_calls"][0]
        self.assertEqual(call["function"]["name"], "open_app")
        self.assertEqual(json.loads(call["function"]["arguments"]), {"app_name": "notepad"})
        self.assertEqual(message["content"], "")


class ProviderOrderTests(unittest.TestCase):
    def test_order_follows_env_and_skips_unknown(self):
        with mock.patch.dict(os.environ, {"AI_PROVIDER_ORDER": "ollama, bogus ,gemini"}):
            self.assertEqual(manager.provider_order(), ["ollama", "gemini"])
        self.assertIsInstance(manager.get_provider("ollama"), OllamaProvider)


if __name__ == "__main__":
    unittest.main()
