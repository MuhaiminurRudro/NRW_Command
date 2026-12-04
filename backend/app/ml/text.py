"""Text normalisation shared by the intent model and R3 (Bangla, English, Banglish)."""
from __future__ import annotations

import re
import unicodedata

BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_BN_RANGE = (0x0980, 0x09FF)
_BN_DIGIT_RANGE = (0x09E6, 0x09EF)
_NON_WORD = re.compile(r"[^0-9a-zঀ-৿]+")

# Romanised Bangla words that do not occur in ordinary English text.
BANGLISH_LEXICON = {
    "pani", "panir", "kom", "nai", "nei", "chap", "ashe", "ase", "ashche", "ashtese", "matro", "futa", "fete",
    "moyla", "raat", "rat", "ekdom", "khub", "theke", "lagbe", "hocche", "hoche", "gese", "geche", "rastay",
    "basay", "jome", "bondho", "beshi", "gola", "gondho", "kintu", "aste", "upore", "brishti", "brishtir",
    "elaka", "elakay", "shob", "shokal", "sokal", "kal", "ajke", "bhore", "uthe", "porche", "dube",
}

# Negated mentions ("জলাবদ্ধতা না", "not waterlogging") must not drive the intent (trap T19).
_NEGATABLE = ("জলাবদ্ধ", "jolabaddh", "waterlog", "flood", "ময়লা", "moyla", "dirty", "লিক", "leak", "drain")
_NEG_AFTER = {"না", "নয়", "নয়", "na", "noy", "nay"}
_NEG_BEFORE = {"not", "no", "na", "non"}


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text or "")


# Bangla য় / ড় are composition exclusions: NFC decomposes them, so constants get the same treatment.
_NEGATABLE = tuple(nfc(t) for t in _NEGATABLE)
_NEG_AFTER = {nfc(t) for t in _NEG_AFTER}


def normalize(text: str) -> str:
    """NFC, Bangla digits -> ASCII, lowercase Latin, collapse whitespace (keeps punctuation)."""
    return " ".join(nfc(text).translate(BN_DIGITS).lower().split())


def normalize_place(text: str) -> str:
    """Like normalize, but punctuation becomes a space ("Mirpur-10" -> "mirpur 10")."""
    return " ".join(_NON_WORD.sub(" ", normalize(text)).split())


def tokens(text: str) -> list[str]:
    return normalize_place(text).split()


def script_ratio(text: str) -> float | None:
    """Share of Bangla letters among Bangla + Latin letters (digits and punctuation ignored)."""
    bn = latin = 0
    for ch in nfc(text):
        code = ord(ch)
        if _BN_RANGE[0] <= code <= _BN_RANGE[1] and not (_BN_DIGIT_RANGE[0] <= code <= _BN_DIGIT_RANGE[1]):
            bn += 1
        elif ("a" <= ch <= "z") or ("A" <= ch <= "Z"):
            latin += 1
    total = bn + latin
    return None if total == 0 else bn / total


def banglish_hits(text: str) -> list[str]:
    return sorted({t for t in tokens(text) if t in BANGLISH_LEXICON})


def detect_language(text: str) -> str:
    """bn | en | mixed, from the script ratio plus Banglish lexicon hits."""
    ratio = script_ratio(text)
    if ratio is None:
        return "en"
    if ratio > 0.6:
        return "bn"
    if ratio < 0.1:
        return "mixed" if banglish_hits(text) else "en"
    return "mixed"


def strip_negated(text: str) -> str:
    """Drop negated mentions of other intents so they cannot drive the classifier."""
    toks = normalize_place(text).split()
    keep: list[str] = []
    i = 0
    while i < len(toks):
        tok = toks[i]
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if tok.startswith(_NEGATABLE) and nxt in _NEG_AFTER:
            i += 2
            continue
        if tok in _NEG_BEFORE and nxt.startswith(_NEGATABLE):
            i += 2
            continue
        keep.append(tok)
        i += 1
    return " ".join(keep)


def intent_text(text: str) -> str:
    """The exact text the intent model sees, at training and at inference."""
    return strip_negated(text)
