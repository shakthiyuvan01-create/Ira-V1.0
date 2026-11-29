"""Multi-step browser commands: search, then open the site.

  "open Chrome and search for Reddit"          -> Google results in Chrome, then reddit.com
  "open Edge and search for pizza near me"     -> results in Edge, then the top result
  "search Google for python tutorials and open the first result"
  "search for lofi music on YouTube"           -> YouTube's own search page
  "open Chrome and go to reddit" / "open github.com in Chrome"
  "open Chrome and just search for cats"       -> results only, nothing else opened

The search page opens first so you see what IRA searched; the top result then
opens in the same browser. The top result comes from a web search (DuckDuckGo,
the same one IRA's web_search tool uses), so no pixel-guessing or clicking is
needed and it works whatever the screen layout. No mouse or keyboard is used,
so this works with COMPUTER CONTROL off, like "open YouTube" always has.
"""
from __future__ import annotations

import re
import time
from typing import Callable
from urllib.parse import quote_plus, urlparse

_BROWSERS = {
    "google chrome": "chrome", "chrome": "chrome", "microsoft edge": "edge", "edge": "edge",
    "mozilla firefox": "firefox", "firefox": "firefox", "brave": "brave", "opera gx": "operagx",
    "opera": "opera", "browser": None, "web browser": None, "internet": None,
}
_BROWSER = r"(?P<browser>" + "|".join(sorted(map(re.escape, _BROWSERS), key=len, reverse=True)) + r")"
_BROWSER2 = _BROWSER.replace("<browser>", "<browser2>")

_SITE_SEARCH = {
    "youtube": "https://www.youtube.com/results?search_query=",
    "amazon": "https://www.amazon.com/s?k=",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search=",
    "reddit": "https://www.reddit.com/search/?q=",
    "github": "https://github.com/search?q=",
    "google": "https://www.google.com/search?q=",
    "bing": "https://www.bing.com/search?q=",
}
_SITE = r"(?P<site>" + "|".join(_SITE_SEARCH) + r")"

_OPEN_TAIL = (r"(?:\s*,?\s+(?:and|then|and\s+then)\s+(?P<open>open|click(?:\s+on)?|go\s+to|visit|show\s+me)"
              r"(?:\s+.*)?)?")
_ONLY = r"(?P<only>just\s+|only\s+)?"
_SEARCH_VERB = r"(?:search|google|look\s+up|find|look\s+for)"

# "open chrome and search (google) for X (and open it)"
OPEN_AND_SEARCH_RE = re.compile(
    r"^(?:open|launch|start|use|fire\s+up)\s+(?:up\s+)?(?:the\s+|my\s+)?" + _BROWSER
    + r"\s*,?\s+(?:and\s+|then\s+|and\s+then\s+)" + _ONLY + _SEARCH_VERB
    + r"(?:\s+(?:on\s+)?" + _SITE + r"(?=\s+for\s))?(?:\s+for)?\s+(?P<q>.+?)" + _OPEN_TAIL + r"$",
    re.IGNORECASE,
)
# "search (google) for X on/in chrome|youtube (and open the first result)"
SEARCH_RE = re.compile(
    r"^" + _ONLY + _SEARCH_VERB + r"(?:\s+(?:on\s+)?" + _SITE + r"(?=\s+for\s))?(?:\s+for)?\s+(?P<q>.+?)"
    r"(?:\s+(?:on|in|using|with)\s+(?:the\s+|my\s+)?(?:" + _BROWSER2 + r"|"
    + _SITE.replace("<site>", "<site2>") + r"))?" + _OPEN_TAIL + r"$",
    re.IGNORECASE,
)
# "open chrome and go to reddit" / "open reddit.com in chrome" / "go to github.com"
GO_TO_RE = re.compile(
    r"^(?:open|launch|start)\s+(?:up\s+)?(?:the\s+|my\s+)?" + _BROWSER
    + r"\s*,?\s+(?:and\s+|then\s+|and\s+then\s+)(?:go\s+to|open|visit|navigate\s+to)\s+(?P<site>.+)$"
    r"|^(?:open|go\s+to|visit)\s+(?P<site2>.+?)\s+(?:in|on|using|with)\s+(?:the\s+|my\s+)?" + _BROWSER2 + r"$"
    r"|^(?:go\s+to|visit|navigate\s+to)\s+(?P<site3>[\w.-]+\.[a-z]{2,}(?:/\S*)?)$",
    re.IGNORECASE,
)


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    text = re.sub(r"^(?:(?:hey|hi|ok|okay)\s+)?ira\s*[,:;]?\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^(?:please|can you|could you|would you)\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"[.!?]+$", "", text).strip()
    return re.sub(r"\s+(?:please|for me)$", "", text, flags=re.IGNORECASE).strip()


def _query(raw: str) -> str:
    q = raw.strip().strip("\"'")
    q = re.sub(r"^(?:the\s+)?(?:website|site|page)\s+(?:for\s+|of\s+)?", "", q, flags=re.IGNORECASE)
    q = re.sub(r"\s+(?:website|site|web\s*site|page|on\s+google)$", "", q, flags=re.IGNORECASE)
    return q.strip()


def _browser(name: str | None) -> str | None:
    if not name:
        return None
    return _BROWSERS.get(" ".join(name.lower().split()))


def match(text: str) -> dict | None:
    """Parameters for a browser task, or None if the text is not one."""
    t = _clean(text)
    if not t:
        return None

    m = GO_TO_RE.match(t)
    if m:
        site = (m.group("site") or m.group("site2") or m.group("site3") or "").strip()
        # "open chrome and open youtube" style is still a site, not a search.
        if site and not re.match(r"^(?:search|google|look\s+up)\b", site, re.IGNORECASE):
            return {"action": "go_to", "site": _query(site),
                    "browser": _browser(m.group("browser") or m.group("browser2"))}

    m = OPEN_AND_SEARCH_RE.match(t)
    from_open = bool(m)
    if not m:
        m = SEARCH_RE.match(t)
        if m:
            named = m.group("browser2") or m.group("site") or m.group("site2") or m.group("open")
            # Plain "search for X" is a question for IRA to answer, not a browser task.
            if not named:
                return None
    if not m:
        return None
    query = _query(m.group("q"))
    if not query:
        return None
    site = (m.group("site") or (m.groupdict().get("site2")) or "").lower() or None
    browser = _browser(m.group("browser") if from_open else m.group("browser2"))
    # Opening the top result is the point of "open chrome and search for reddit";
    # "just search" or a site's own search page ("on YouTube") shows results only.
    open_result = bool(m.group("open")) or (not m.group("only") and site in (None, "google", "bing"))
    params = {"action": "search", "query": query, "browser": browser, "open_result": open_result}
    if site and site not in ("google",):
        params["site"] = site
    return params


_SPLIT_RE = re.compile(r"\s*(?:[,;]|\bthen\b|\band\s+then\b)\s*(?:and\s+)?(?:then\s+)?"
                       r"(?=(?:open|launch|start|search|google|look\s+up|go\s+to)\b)", re.IGNORECASE)


def match_all(text: str) -> list[dict]:
    """Every browser task in the text, in order ("open Chrome and search for X, then
    open Chrome and search for Y"). Empty if any part is not a browser task."""
    parts = [p for p in _SPLIT_RE.split(_clean(text)) if p.strip()]
    if len(parts) > 1:
        tasks = [match(p) for p in parts]
        if all(tasks):
            return tasks
    task = match(text)
    return [task] if task else []


# ── Running ─────────────────────────────────────────────────────────────────

def _native_open(url: str, browser: str | None) -> str:
    from actions.browser_control import _open_native
    return _open_native(url, browser)


def _web_results(query: str) -> list[dict]:
    from actions.web_search import _ddg_search
    return _ddg_search(query, max_results=6)


_SKIP_HOSTS = ("duckduckgo.com", "google.com/search", "bing.com/search", "bing.com/aclick")


def top_result(query: str, search: Callable[[str], list[dict]] | None = None) -> str | None:
    """URL of the best web result for `query`, or None."""
    try:
        results = (search or _web_results)(query)
    except Exception as exc:
        print(f"[WebTasks] web search failed: {exc}")
        results = []
    urls = [r.get("url", "") for r in results if str(r.get("url", "")).startswith("http")]
    urls = [u for u in urls if not any(s in u for s in _SKIP_HOSTS)]
    if not urls:
        return None
    # A site name ("reddit", "bbc news") should land on that site's home page.
    words = re.sub(r"[^a-z0-9]", "", query.lower())
    for url in urls:
        host = urlparse(url).netloc.lower().removeprefix("www.")
        if words and host.split(".")[0] == words:
            return f"{urlparse(url).scheme}://{urlparse(url).netloc}/"
    return urls[0]


def _guess_site(name: str) -> str | None:
    """"reddit" -> https://www.reddit.com/ when web search is unavailable."""
    word = re.sub(r"[^a-z0-9-]", "", name.lower())
    if word and len(name.split()) == 1 and len(word) <= 30:
        return f"https://www.{word}.com/"
    return None


def _site_url(site: str, search=None) -> str:
    site = site.strip()
    if re.match(r"^https?://", site, re.IGNORECASE):
        return site
    if re.match(r"^[\w-]+(\.[\w-]+)+(/\S*)?$", site):
        return "https://" + site
    return top_result(site, search) or _guess_site(site) or "https://www.google.com/search?q=" + quote_plus(site)


def _host(url: str) -> str:
    return urlparse(url).netloc.removeprefix("www.") or url


def _where(browser: str | None) -> str:
    return {"chrome": "Chrome", "edge": "Edge", "firefox": "Firefox", "brave": "Brave",
            "opera": "Opera", "operagx": "Opera GX"}.get(browser or "", "your browser")


def handle(params: dict, opener: Callable[[str, str | None], str] | None = None,
           search: Callable[[str], list[dict]] | None = None, pause: float = 1.5) -> str:
    """Run a parsed browser task and return what to say back."""
    opener = opener or _native_open
    browser = params.get("browser")
    where = _where(browser)
    try:
        if params.get("action") == "go_to":
            url = _site_url(params.get("site", ""), search)
            result = opener(url, browser)
            if not result.startswith("Opened"):
                return result
            return f"Opened {_host(url)} in {where}."

        query = params.get("query", "")
        site = params.get("site")
        base = _SITE_SEARCH.get(site or "google", _SITE_SEARCH["google"])
        result = opener(base + quote_plus(query), browser)
        if not result.startswith("Opened"):
            return result
        engine = (site or "google").capitalize().replace("Youtube", "YouTube").replace("Github", "GitHub")
        said = f"Searched {engine} for {query} in {where}"
        if not params.get("open_result"):
            return said + "."
        url = top_result(query, search) or _guess_site(query)
        if not url:
            return said + ", but I couldn't find a result to open."
        time.sleep(pause)  # let the results page show before the site opens
        opened = opener(url, browser)
        if not opened.startswith("Opened"):
            return said + f", but I couldn't open {_host(url)}: {opened}"
        return said + f" and opened {_host(url)}."
    except Exception as exc:
        return f"I couldn't finish that in the browser: {exc}"
