import re
import unicodedata

from pipeline.normalise.models import NormalisationError

MAX_LENGTH = 4096
# Unicode control, format (bidi overrides, zero-width) and surrogate characters.
_REJECTED_CATEGORIES = frozenset({"Cc", "Cf", "Cs"})
_HXXP = re.compile(r"^hxxp(s?)://", re.IGNORECASE)
_DEFANG_MARKERS = (("[://]", "://"), ("[:]", ":"), ("[.]", "."), ("(.)", "."), ("[dot]", "."))


def prepare(raw: str) -> str:
    """Trim, reject text that cannot be a clean indicator, then undo common defanging."""
    text = raw.strip()
    if not text:
        raise NormalisationError("empty")
    if len(text) > MAX_LENGTH:
        raise NormalisationError("too_long")
    if any(ch.isspace() or unicodedata.category(ch) in _REJECTED_CATEGORIES for ch in text):
        raise NormalisationError("control_or_space")
    return refang(text)


def refang(text: str) -> str:
    """Undo common defanging (hxxp, [.], (.), [:], [://], [dot]). Input side only."""
    text = _HXXP.sub(lambda match: f"http{match.group(1).lower()}://", text)
    for marker, replacement in _DEFANG_MARKERS:
        text = text.replace(marker, replacement)
    return text
