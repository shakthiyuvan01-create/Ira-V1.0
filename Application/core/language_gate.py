"""English-only listening gate for voice input.

IRA should only act on speech in English. The Gemini Developer API does not
let us pin the live transcriber to one language, so every transcript is
checked here before it reaches the chat path. Anything that looks like
another language (Telugu script, Hindi script, or romanized Telugu/Hindi
such as "ela unnavu") is dropped silently and logged.

The check is deliberately biased towards *keeping* English: a transcript is
only dropped when there is positive evidence it is not English, so short
commands full of app names ("open spotify") still go through.

The setting lives in core/persona/persona_config.json as
``english_only_listening`` (default: on) and is re-read when the file changes,
so the Settings toggle takes effect without restarting IRA.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

CONFIG_KEY = "english_only_listening"
_CONFIG_PATH = Path(__file__).resolve().parent / "persona" / "persona_config.json"

# Common English words: if a transcript has at least as many of these as
# romanized-Indic words, it is treated as English.
_ENGLISH_WORDS = frozenset("""
a about above after again all also am an and any are as ask at away back be
because been before being below best between both but by call can cancel can't
check close come could day did do does doing don't done down each email even
every file find first for from get give go going good got had has have he hello
help her here hey hi him his how i i'm if in into is it it's its just know last
let like list look make me message more morning most much my need new next night
no not now of off ok okay on once one only open or other our out over play
please put read remind reminder right run say search see send set she should
show shut so some song start stop take tell than thank thanks that that's the
their them then there these they thing this those time to today tomorrow too
turn two up us use very volume want was watch we weather well were what what's
when where which while who why will with would write yes yesterday you your
you're mute unmute minimize maximize screenshot type click scroll copy paste save
delete create youtube google chrome music video news price timer alarm translate
explain summarize good bye goodbye sorry great nice cool sure fine
""".split())

# Frequent romanized Telugu and Hindi words. Words that are also common
# English ("main", "to", "me", "a"), and names people call
# ("amma", "anna"), are left out on purpose.
_ROMANIZED_INDIC = frozenset("""
ela elaa unnavu unnav unnaru unnara unnava bagunnava baagunnava bagunnara
baagunnara bagunna baagunna bagundi baagundi enti emiti emi entra endi enduku
endhuku ekkada eppudu evaru evadu evaro ela cheppu cheppandi cheppara cheppu
chey cheyyi cheyi chesthava chestava chesava chesanu chestunnav chestunnava
chestunnanu cheyandi nenu nuvvu nuvu meeru memu manam vaadu aame avunu ledu
leru kaadu kadu raa randi ra po poyi vellu vellandi vachav vachava vacchav
vacchava ochav ochava chala chaala konchem koncham inka ippudu appudu tinnava
tinnara tinnav annam
ayindi aindi ayyindi undi unnadi untadi kavali kaavali vaddu sare saare
pani ikkada akkada antav antunnav antunnava ante cheppav telusu teliyadu
teledu emaindi emaiindi emaindhi
kya kyaa hai hain kaise kaisa kaisi ho nahi nahin haan han kyun kyon kahan
kaha mera meri tera teri tum tumhara aap aapka hamara karo kar raha rahe
rahi chalo accha acha achha theek thik bhai yaar kuch kuchh bahut bohot
bolo batao dekho suno abhi kal aaj jaldi kaun kab kitna
""".split())

_TOKEN_RE = re.compile(r"[a-z']+")


@dataclass(frozen=True)
class Verdict:
    english: bool
    reason: str


def _script_counts(text: str) -> tuple[int, int]:
    """Return (latin_letters, other_letters) for the letters in ``text``."""
    latin = other = 0
    for ch in text:
        if not ch.isalpha():
            continue
        if ch.isascii():
            latin += 1
            continue
        name = unicodedata.name(ch, "")
        if name.startswith("LATIN"):
            latin += 1     # accented Latin letters, e.g. café
        else:
            other += 1
    return latin, other


def _langdetect_english_prob(text: str) -> float | None:
    """English probability from langdetect, or None if it isn't installed."""
    try:
        from langdetect import DetectorFactory, detect_langs
    except Exception:
        return None
    try:
        DetectorFactory.seed = 0
        for guess in detect_langs(text):
            if guess.lang == "en":
                return float(guess.prob)
        return 0.0
    except Exception:
        return None


def check(text: str) -> Verdict:
    """Decide whether a transcript is English."""
    text = (text or "").strip()
    if not text:
        return Verdict(False, "empty")

    latin, other = _script_counts(text)
    if latin + other == 0:
        return Verdict(True, "no letters")        # digits / punctuation only
    if other / (latin + other) > 0.3:
        return Verdict(False, f"non-Latin script ({other} of {latin + other} letters)")

    tokens = _TOKEN_RE.findall(text.lower())
    if not tokens:
        return Verdict(True, "no words")
    english = sum(1 for t in tokens if t in _ENGLISH_WORDS)
    indic = sum(1 for t in tokens if t in _ROMANIZED_INDIC)

    if indic and indic >= english:
        return Verdict(False, f"romanized Telugu/Hindi ({indic} of {len(tokens)} words)")

    # Longer sentences with no common English words at all: ask langdetect.
    if english == 0 and len(tokens) >= 4:
        prob = _langdetect_english_prob(text)
        if prob is not None and prob < 0.5:
            return Verdict(False, f"langdetect English probability {prob:.2f}")

    return Verdict(True, f"{english} English words of {len(tokens)}")


# ── setting ──────────────────────────────────────────────────────────────────

_cache: dict = {"mtime": None, "value": True}


def english_only_enabled(config_path: Path | None = None) -> bool:
    """True unless the user switched English-only listening off in Settings."""
    path = config_path or _CONFIG_PATH
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return True
    if config_path is None and _cache["mtime"] == mtime:
        return _cache["value"]
    try:
        value = bool(json.loads(path.read_text(encoding="utf-8")).get(CONFIG_KEY, True))
    except Exception:
        value = True
    if config_path is None:
        _cache.update(mtime=mtime, value=value)
    return value


def should_accept(text: str) -> Verdict:
    """Gate a voice transcript: accepted when English or when the gate is off."""
    if not english_only_enabled():
        return Verdict(True, "English-only listening is off")
    return check(text)
