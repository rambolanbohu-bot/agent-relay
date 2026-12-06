"""RC15 evidence redaction. Stdlib only; no relay imports.

Policy: diagnostic evidence may contain counts, fixed status identifiers,
origin classes and short hashes. It never contains URLs with paths or
queries, page titles, message text, headers, cookies, tokens or e-mail
addresses. ``find_leaks`` is a last-line scanner: evidence that trips it
must not be written anywhere.

Measured upstream behaviour (chrome-devtools-mcp 1.15.0, cloud Linux
headless): list_network_requests returns full URLs including query
strings (a ``?token=`` value came back verbatim) and console messages
carry page text. So redaction here is required, not optional.
"""
import hashlib
import re
from urllib.parse import urlsplit

URL_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9+.\-]*://[^\s\"'<>)]+")
EMAIL_RE = re.compile(r"[\w.+\-]+@[\w\-]+\.[\w.\-]+")
BEARER_RE = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=\-]{8,}")
SECRET_PAIR_RE = re.compile(
    r"(?i)\b(token|secret|password|passwd|pin|cookie|set-cookie|authorization|"
    r"api[_-]?key|session)\b\s*[:=]\s*\S+")
SECRET_KEY_RE = re.compile(
    r"(?i)(?:token|secret|password|passwd|pin|cookie|set[-_]cookie|authorization|"
    r"api[_-]?key|session)")
LONG_TOKEN_RE = re.compile(r"\b[A-Za-z0-9_\-+/=]{32,}\b")

MAX_STRING = 80
ALLOWED_ORIGIN_CLASSES = frozenset((
    "chatgpt", "muse", "extension_own", "extension_other",
    "browser_internal", "local_fixture", "other"))


def origin_class(url, own_extension_id=None):
    """Map a URL to a fixed origin class. Never returns host/path text for
    unknown origins."""
    try:
        parts = urlsplit(str(url))
    except ValueError:
        return "other"
    scheme = (parts.scheme or "").lower()
    host = (parts.hostname or "").lower()
    if scheme == "chrome-extension":
        if own_extension_id and host == own_extension_id.lower():
            return "extension_own"
        return "extension_other"
    if scheme in ("about", "chrome", "data", "blob", "devtools", "chrome-untrusted"):
        return "browser_internal"
    if host == "chatgpt.com" or host.endswith(".chatgpt.com"):
        return "chatgpt"
    if host == "muse.ai" or host.endswith(".muse.ai"):
        return "muse"
    if host in ("127.0.0.1", "localhost", "::1"):
        return "local_fixture"
    return "other"


def fingerprint(text):
    """Short stable hash so repeated messages can be correlated without
    storing their text."""
    return hashlib.sha256(str(text).encode("utf-8", "replace")).hexdigest()[:12]


def redact_text(text, limit=MAX_STRING):
    """Best-effort scrub for a free-text snippet. Used only when a caller
    explicitly opts into snippets; default evidence has no snippets."""
    out = str(text)
    out = URL_RE.sub(lambda m: "<url:" + origin_class(m.group(0)) + ">", out)
    out = EMAIL_RE.sub("<email>", out)
    out = BEARER_RE.sub("<credential>", out)
    out = SECRET_PAIR_RE.sub("<credential>", out)
    out = LONG_TOKEN_RE.sub("<token>", out)
    out = " ".join(out.split())
    return out[:limit]


def find_leaks(obj, _path="$"):
    """Return a list of leak descriptors (path + kind, never the value)."""
    leaks = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            if not isinstance(key, str) or len(key) > 60:
                leaks.append((_path, "bad_key"))
                continue
            leaks.extend(find_leaks(key, _path + ".<key>"))
            if SECRET_KEY_RE.fullmatch(key):
                leaks.append((_path + ".<key>", "credential"))
            leaks.extend(find_leaks(value, _path + ".<value>"))
    elif isinstance(obj, (list, tuple)):
        for index, value in enumerate(obj):
            leaks.extend(find_leaks(value, "%s[%d]" % (_path, index)))
    elif isinstance(obj, str):
        if len(obj) > MAX_STRING:
            leaks.append((_path, "string_too_long"))
        if URL_RE.search(obj):
            leaks.append((_path, "url"))
        if EMAIL_RE.search(obj):
            leaks.append((_path, "email"))
        if BEARER_RE.search(obj) or SECRET_PAIR_RE.search(obj):
            leaks.append((_path, "credential"))
        if LONG_TOKEN_RE.search(obj):
            leaks.append((_path, "token"))
    elif obj is None or isinstance(obj, (bool, int, float)):
        pass
    else:
        leaks.append((_path, "unsupported_type"))
    return leaks
