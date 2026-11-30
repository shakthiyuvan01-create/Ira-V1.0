"""
core/safety.py — one place that decides what IRA may do on its own.

Every action that touches files, runs a command, opens an address or drives
another app can ask this module first. Each check returns a Verdict:

    SAFE   do it now, no question asked
    ASK    put it behind the HUD's confirmation gate (core/confirm.py)
    BLOCK  never do it, whatever the model or the user says in chat

The functions here are pure (no Qt, no network, no file writes) so every rule
is covered by core/tests/test_safety.py. When a check is unsure it answers ASK,
never SAFE.

Idea credit: the allow / ask / never split, the secret-folder list, the
read-only "raw notes" folder and the hands-off app list follow the design of
Jarvis by Eric Tech (github.com/EricTechPro/jarvis), itself based on Roamies by
Ken Kai. This file is an independent Python implementation for IRA; no code was
copied from those projects.
"""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass
from pathlib import PureWindowsPath, PurePosixPath
from typing import Iterable, Optional
from urllib.parse import urlsplit

SAFE, ASK, BLOCK = "safe", "ask", "block"


@dataclass(frozen=True)
class Verdict:
    level: str
    reason: str = ""

    @property
    def safe(self) -> bool:
        return self.level == SAFE

    @property
    def blocked(self) -> bool:
        return self.level == BLOCK


_OK = Verdict(SAFE)


def _worst(verdicts: Iterable[Verdict]) -> Verdict:
    rank = {SAFE: 0, ASK: 1, BLOCK: 2}
    out = _OK
    for v in verdicts:
        if rank[v.level] > rank[out.level]:
            out = v
    return out


# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------

def _norm(path: str | os.PathLike) -> str:
    """Lower-case, forward-slash form so Windows and POSIX paths meet the same rules."""
    text = os.path.expanduser(str(path or "")).strip().strip('"').strip("'")
    windows_style = bool(re.match(r"^[A-Za-z]:([\\/]|$)", text))
    try:
        if windows_style and os.name != "nt":
            raise ValueError("Windows path judged as written on a non-Windows machine")
        # realpath follows links, so a shortcut folder that points into .ssh
        # is judged where it really leads.
        text = os.path.realpath(text)
    except (OSError, ValueError):
        pass
    return text.replace("\\", "/").rstrip("/").lower()


def _parts(normalised: str) -> list[str]:
    return [p for p in normalised.split("/") if p]


# Folder names that hold keys, tokens or passwords anywhere in a path.
_SECRET_DIRS = {".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".gcloud",
                ".password-store", "keychains", ".gg"}
# File names (or name patterns) that are credentials on their own.
_SECRET_FILES = re.compile(
    r"^(id_(rsa|dsa|ecdsa|ed25519)(\.pub)?|known_hosts|authorized_keys|credentials(\.json)?|"
    r"api_keys\.json|firebase_config\.json|smart_home\.key|\.netrc|_netrc|\.pgpass|\.git-credentials|"
    r"login data( for account)?|cookies|web data|key[34]\.db|logins\.json|cert[89]\.db|"
    r"local state|.*\.(pem|key|p12|pfx|kdbx|keychain-db|ovpn))$"
)
# Windows' own secret stores, matched as path fragments.
_SECRET_FRAGMENTS = (
    "/appdata/roaming/microsoft/credentials",
    "/appdata/local/microsoft/credentials",
    "/appdata/roaming/microsoft/protect",
    "/appdata/roaming/microsoft/crypto",
    "/appdata/roaming/microsoft/systemcertificates",
    "/windows/system32/config",
)
# Writing here can make something run by itself later, or break Windows.
_NO_WRITE_FRAGMENTS = (
    "/windows",
    "/program files",
    "/program files (x86)",
    "/programdata/microsoft/windows/start menu/programs/startup",
    "/appdata/roaming/microsoft/windows/start menu/programs/startup",
    "/boot", "/system", "/usr", "/bin", "/sbin", "/etc", "/library", "/applications",
)
_SYSTEM_DRIVE_ROOT = re.compile(r"^[a-z]:$")


def is_secret_path(path: str | os.PathLike) -> bool:
    n = _norm(path)
    parts = _parts(n)
    if any(p in _SECRET_DIRS for p in parts):
        return True
    if parts and _SECRET_FILES.match(parts[-1]):
        return True
    if parts and (parts[-1] == ".env" or parts[-1].startswith(".env.")):
        return True
    return any(frag in n for frag in _SECRET_FRAGMENTS)


def _strip_drive(n: str) -> str:
    return n[2:] if len(n) >= 2 and n[1] == ":" else n


def in_read_only(path: str | os.PathLike, read_only: Iterable[str | os.PathLike] = ()) -> bool:
    n = _norm(path)
    for root in read_only or ():
        r = _norm(root)
        if r and (n == r or n.startswith(r + "/")):
            return True
    return False


def check_read(path: str | os.PathLike) -> Verdict:
    if not str(path or "").strip():
        return Verdict(ASK, "No path was given.")
    if is_secret_path(path):
        return Verdict(BLOCK, "That file holds passwords or keys, so I never read it.")
    return _OK


def check_write(path: str | os.PathLike, read_only: Iterable[str | os.PathLike] = ()) -> Verdict:
    """Creating, changing, moving, renaming or deleting something at `path`."""
    if not str(path or "").strip():
        return Verdict(ASK, "No path was given.")
    if is_secret_path(path):
        return Verdict(BLOCK, "That file holds passwords or keys, so I never change it.")
    if in_read_only(path, read_only):
        return Verdict(BLOCK, "That folder is your raw notes, which stay read-only.")
    n = _norm(path)
    bare = _strip_drive(n)
    if _SYSTEM_DRIVE_ROOT.match(n) or n in ("", "/"):
        return Verdict(BLOCK, "That is the root of a drive, so I won't change it.")
    for frag in _NO_WRITE_FRAGMENTS:
        if bare == frag or bare.startswith(frag + "/") or ("/startup" in frag and frag in n):
            return Verdict(BLOCK, "That is a system or startup folder, so I won't change it.")
    return _OK


# --------------------------------------------------------------------------
# Shell commands
# --------------------------------------------------------------------------

def split_command(cmd: str) -> Optional[list[str]]:
    """Split a command line into simple commands on ; && || | & and newlines,
    ignoring separators inside quotes. None when the quotes don't balance."""
    pieces: list[str] = []
    buf: list[str] = []
    quote = ""
    i = 0
    text = str(cmd or "")
    while i < len(text):
        ch = text[i]
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch in ";|&\n\r" and not (ch == "&" and buf and buf[-1] == ">"):
            pieces.append("".join(buf))
            buf = []
            # swallow the second char of && and ||
            if i + 1 < len(text) and text[i + 1] == ch and ch in "|&":
                i += 1
        else:
            buf.append(ch)
        i += 1
    if quote:
        return None
    pieces.append("".join(buf))
    return [p.strip() for p in pieces if p.strip()]


def _words(simple: str) -> list[str]:
    out, buf, quote = [], [], ""
    for ch in simple:
        if quote:
            if ch == quote:
                quote = ""
            else:
                buf.append(ch)
        elif ch in ("'", '"'):
            quote = ch
        elif ch.isspace():
            if buf:
                out.append("".join(buf))
                buf = []
        else:
            buf.append(ch)
    if buf:
        out.append("".join(buf))
    return out


def _program(word: str) -> str:
    name = PureWindowsPath(word).name if ("\\" in word or ":" in word) else PurePosixPath(word).name
    name = name.lower()
    for ext in (".exe", ".cmd", ".bat", ".com"):
        if name.endswith(ext):
            name = name[: -len(ext)]
    return name


# Never run, confirmed or not: these wipe disks, boot settings, backups or the
# machine's defences.
_NEVER_PROGRAMS = {
    "format": "formats a drive", "diskpart": "edits disk partitions", "mkfs": "formats a drive",
    "fdisk": "edits disk partitions", "bcdedit": "changes how Windows boots",
    "cipher": None,  # only with /w, see below
    "sdelete": "wipes files beyond recovery", "dd": "writes raw disk blocks",
    "vssadmin": None,  # only delete/resize
    "wbadmin": None,  # only delete
    "takeown": "takes ownership of system files",
}
_NEVER_PATTERNS = [
    (re.compile(r"\bcipher\b.*\s/w", re.I), "wipes free disk space"),
    (re.compile(r"\bvssadmin\b.*\b(delete|resize)\b", re.I), "deletes restore points"),
    (re.compile(r"\bwbadmin\b.*\bdelete\b", re.I), "deletes backups"),
    (re.compile(r"\bset-mppreference\b.*-disable", re.I), "turns off Windows Defender"),
    (re.compile(r"\badd-mppreference\b.*-exclusion", re.I), "hides files from Windows Defender"),
    (re.compile(r"\bnetsh\b.*firewall\b.*\b(off|disable)", re.I), "turns off the firewall"),
    (re.compile(r"\bset-netfirewallprofile\b.*-enabled\s+(false|\$false|0)", re.I), "turns off the firewall"),
    (re.compile(r"\breg(\.exe)?\s+(delete|add)\s+hklm", re.I), "edits machine-wide registry settings"),
    (re.compile(r"\b(iwr|irm|invoke-webrequest|invoke-restmethod|curl|wget)\b.*\|\s*(iex|invoke-expression|sh|bash|powershell|pwsh|python)\b", re.I),
     "downloads and runs code from the internet in one step"),
    (re.compile(r"\b(iex|invoke-expression)\b.*\b(downloadstring|iwr|irm|invoke-webrequest|net\.webclient)\b", re.I),
     "downloads and runs code from the internet in one step"),
    (re.compile(r"-e(nc|ncodedcommand)?\s+[A-Za-z0-9+/=]{24,}", re.I), "runs a hidden, encoded command"),
    (re.compile(r"\brm\s+(-[a-z]*r[a-z]*f|-[a-z]*f[a-z]*r)[a-z]*\s+(/|~|\$home|c:)(\s|$|/\*)", re.I), "deletes a whole drive or home folder"),
    (re.compile(r"\b(remove-item|rd|rmdir|del)\b.*\s(c:\\?|\$env:systemroot|\$home|~)\s*(\s-|/|$)", re.I), "deletes a whole drive or home folder"),
    (re.compile(r":\(\)\s*\{\s*:\|:&\s*\};:"), "is a fork bomb"),
]

# Programs that only look. Run without asking, as long as nothing in the
# command writes a file (> redirection) and any file they read is not a secret.
_READ_ONLY = {
    "dir", "ls", "pwd", "cd", "echo", "whoami", "hostname", "ipconfig", "systeminfo", "ver",
    "tasklist", "where", "which", "date", "time", "uptime", "ping", "nslookup", "tracert",
    "netstat", "getmac", "wmic", "type", "cat", "more", "head", "tail", "find", "findstr",
    "grep", "wc", "tree", "du", "df", "free", "uname", "env", "printenv", "nvidia-smi",
    "get-childitem", "gci", "get-content", "gc", "get-location", "gl", "get-process", "gps",
    "get-service", "gsv", "get-date", "get-item", "gi", "get-itemproperty", "gp", "test-path",
    "test-connection", "resolve-dnsname", "get-netipaddress", "get-netadapter",
    "get-computerinfo", "get-volume", "get-psdrive", "get-command", "gcm", "get-help",
    "select-string", "sls", "measure-object", "measure", "select-object", "select",
    "where-object", "where", "sort-object", "sort", "format-table", "ft", "format-list", "fl",
    "out-string", "write-output", "write-host", "get-hotfix", "get-wmiobject", "gwmi",
    "get-ciminstance", "get-disk", "get-physicaldisk", "get-uptime",
}
# Programs whose read-only-ness depends on the subcommand.
_READ_ONLY_SUB = {
    "git": {"status", "log", "diff", "show", "branch", "remote", "rev-parse", "describe",
            "blame", "shortlog", "tag", "ls-files", "config"},
    "pip": {"list", "show", "freeze", "--version", "-v"},
    "pip3": {"list", "show", "freeze", "--version"},
    "python": {"--version", "-v", "-V"},
    "py": {"--version", "-0", "--list"},
    "node": {"--version", "-v"},
    "npm": {"ls", "list", "view", "outdated", "--version", "-v"},
    "winget": {"list", "search", "show", "--version"},
    "choco": {"list", "search", "info"},
    "docker": {"ps", "images", "version", "info", "logs"},
    "ollama": {"list", "ps", "show", "--version"},
    "netsh": {"wlan", "interface"},  # further checked below: only "show"
    "powercfg": {"/list", "/l", "/query", "/q", "/batteryreport"},
}
# Things that, inside an otherwise read-only command, still change something.
_CHANGES = re.compile(
    r"(?<![<2&])>{1,2}(?!\s*(\$null|nul|/dev/null)\b)|"
    r"\b(set-content|add-content|out-file|new-item|remove-item|move-item|copy-item|"
    r"rename-item|set-item|start-process|invoke-item|invoke-expression|iex|stop-process|"
    r"stop-service|start-service|restart-service|set-service|-delete|-exec|--exec|"
    r"set-executionpolicy|config\s+--(global|system|unset|add|replace))\b", re.I)


def _segment_verdict(simple: str) -> Verdict:
    words = _words(simple)
    if not words:
        return _OK
    # Skip leading "&" call operator and env assignments (FOO=bar cmd).
    while words and (words[0] in ("&", ".") or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0])):
        words = words[1:]
    if not words:
        return Verdict(ASK, "It sets variables for another program.")
    prog = _program(words[0])
    args = words[1:]

    reason = _NEVER_PROGRAMS.get(prog)
    if reason:
        return Verdict(BLOCK, f"That command {reason}, so I never run it.")

    if _CHANGES.search(simple):
        return Verdict(ASK, "It changes files or settings.")

    if prog in _READ_ONLY:
        for a in args:
            if not a.startswith("-") and not a.startswith("/") and is_secret_path(a):
                return Verdict(BLOCK, "It reads a file that holds passwords or keys.")
        if prog in ("wmic",) and any(a.lower() in ("delete", "call", "set", "create") for a in args):
            return Verdict(ASK, "That wmic call changes something.")
        if prog == "find" and any(a.lower() in ("-delete", "-exec", "-execdir", "-ok") for a in args):
            return Verdict(ASK, "That find also changes files.")
        if prog in ("env", "printenv"):
            return Verdict(ASK, "It prints environment variables, which can hold keys.")
        return _OK

    subs = _READ_ONLY_SUB.get(prog)
    if subs and args:
        first = args[0].lower()
        if first in subs:
            if prog == "netsh" and "show" not in [a.lower() for a in args]:
                return Verdict(ASK, "That netsh call can change network settings.")
            if prog == "git" and first == "config" and not any(a in ("--get", "--list", "-l") for a in args):
                return Verdict(ASK, "That git config call changes settings.")
            if prog == "git" and first in ("branch", "tag", "remote") and len(args) > 1 and not args[1].startswith("-"):
                return Verdict(ASK, "That git call creates or changes something.")
            if prog == "git" and first in ("branch", "tag") and any(a in ("-d", "-D", "--delete", "-m", "-M") for a in args):
                return Verdict(ASK, "That git call deletes or renames something.")
            return _OK
    return Verdict(ASK, "It may change something on the computer.")


def classify_command(cmd: str) -> Verdict:
    """SAFE for clearly read-only commands, BLOCK for the never-list, ASK otherwise."""
    text = str(cmd or "").strip()
    if not text:
        return Verdict(ASK, "The command is empty.")
    for pattern, why in _NEVER_PATTERNS:
        if pattern.search(text):
            return Verdict(BLOCK, f"That command {why}, so I never run it.")
    # Command substitution and script blocks can hide anything.
    if "$(" in text or "`" in text or "{" in text:
        inner = _worst(_segment_verdict(s) for s in (split_command(text) or []))
        return inner if inner.blocked else Verdict(ASK, "It runs code inside the command.")
    segments = split_command(text)
    if segments is None:
        return Verdict(ASK, "The quotes in the command don't match up.")
    return _worst(_segment_verdict(s) for s in segments)


# --------------------------------------------------------------------------
# Addresses
# --------------------------------------------------------------------------

_OPENABLE_SCHEMES = {"http", "https", "mailto"}
_NEVER_SCHEMES = {"javascript", "vbscript", "data", "file", "ms-msdt", "search-ms",
                  "ms-officecmd", "ms-cxh", "ms-cxh-full"}


def _private_host(host: str) -> bool:
    h = (host or "").strip("[]").lower()
    if not h:
        return True
    if h == "localhost" or h.endswith(".local") or h.endswith(".internal") or h.endswith(".lan"):
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified


def check_url(url: str, *, fetch: bool = False) -> Verdict:
    """Opening a link in the browser (fetch=False) or fetching it from IRA
    itself (fetch=True, where a private address could reach the router or
    other machines on the home network)."""
    text = str(url or "").strip()
    if not text:
        return Verdict(ASK, "No address was given.")
    parts = urlsplit(text if "://" in text or text.split(":", 1)[0].lower() in _NEVER_SCHEMES | {"mailto"} else "https://" + text)
    scheme = (parts.scheme or "").lower()
    if scheme in _NEVER_SCHEMES:
        return Verdict(BLOCK, "That kind of link can run code, so I won't open it.")
    if scheme not in _OPENABLE_SCHEMES:
        return Verdict(ASK, f"It opens a '{scheme}:' link in another app.")
    if parts.username or parts.password:
        return Verdict(ASK, "The link hides a sign-in name in it, a common phishing trick.")
    if fetch and scheme != "mailto" and _private_host(parts.hostname or ""):
        return Verdict(ASK, "It points at a device on your own network.")
    return _OK


# --------------------------------------------------------------------------
# Driving other apps
# --------------------------------------------------------------------------

# IRA never types or clicks in these: password managers, the OS's own
# credential and security screens.
HANDS_OFF = {
    "keepass", "keepassxc", "1password", "bitwarden", "lastpass", "dashlane", "keeper",
    "enpass", "nordpass", "roboform", "proton pass", "credwiz", "credentialuibroker",
    "consent", "sechealthui", "securityhealthsystray", "windowsdefender", "lsass", "logonui",
    "useraccountcontrolsettings", "secpol", "gpedit", "regedit", "netplwiz", "lusrmgr",
}
_HANDS_OFF_TITLES = re.compile(
    r"\b(keepass|1password|bitwarden|lastpass|dashlane|credential manager|windows security|"
    r"user account control|registry editor)\b", re.I)


def check_app(process: str = "", title: str = "") -> Verdict:
    """May IRA type or click in this window?"""
    name = _program(process or "")
    if name and name in HANDS_OFF:
        return Verdict(BLOCK, "That window is a password or security app, so I keep my hands off it.")
    if title and _HANDS_OFF_TITLES.search(title):
        return Verdict(BLOCK, "That window is a password or security app, so I keep my hands off it.")
    return _OK


# Buttons whose click can't be taken back. Clicking one needs the user's yes
# on the HUD, even when the request was only "show me".
_RISKY_CLICK = re.compile(
    r"(?<![\w])(delete|remove|erase|destroy|wipe|reset|deactivate|close (my |your )?account|"
    r"cancel (my |your |the )?(subscription|plan|membership|account|order)|unsubscribe|"
    r"pay( now)?|purchase|buy( now)?|place (the |your )?order|checkout|check out|"
    r"confirm (payment|order|purchase|transfer)|transfer|withdraw|uninstall|empty (the )?(trash|recycle bin)|"
    r"discard|sign out|log ?out|format|revoke|publish|"
    r"हटाएं|मिटाएं|भुगतान|खरीदें|நீக்கு|அழி|பணம் செலுத்து|வாங்கு)(?![\w])",
    re.I)


def is_risky_click(label: str) -> bool:
    return bool(_RISKY_CLICK.search(str(label or "")))


# --------------------------------------------------------------------------
# Redaction (for logs and diagnostics)
# --------------------------------------------------------------------------

_REDACT = [
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),                        # Google / Gemini
    re.compile(r"\bsk-(ant-|proj-|or-)?[A-Za-z0-9_\-]{16,}"),       # Anthropic / OpenAI / OpenRouter
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),                    # GitHub
    re.compile(r"\bxox[abposr]-[A-Za-z0-9\-]{10,}"),                # Slack
    re.compile(r"\b\d{8,12}:[A-Za-z0-9_\-]{30,}\b"),                # Telegram bot
    re.compile(r"\b[MN][A-Za-z\d]{23,}\.[\w-]{6}\.[\w-]{27,}\b"),   # Discord bot
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{12,}"),
    re.compile(r"(?i)(\"?(?:api[_-]?key|token|secret|password|passwd|pwd|auth|client_secret|access_key)\"?\s*[:=]\s*\"?)([^\s\",}]{4,})"),
    re.compile(r"\b[0-9a-f]{32,64}\b", re.I),                       # long hex keys
]


def redact(text: str) -> str:
    out = str(text or "")
    for pattern in _REDACT:
        if pattern.groups >= 2:
            out = pattern.sub(lambda m: m.group(1) + "[hidden]", out)
        else:
            out = pattern.sub("[hidden]", out)
    return out
