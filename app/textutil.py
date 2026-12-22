"""Small text helpers shared by chunking, retrieval, answering and the eval."""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

import snowballstemmer

STOPWORDS = frozenset(
    """a about above after again against all am an and any are as at be because been before being below
    between both but by can could did do does doing down during each few for from further had has have having
    he her here hers him his how i if in into is it its itself just me more most my myself no nor not now of
    off on once only or other our ours out over own same she should so some such than that the their theirs
    them then there these they this those through to too under until up very was we were what when where
    which while who whom why will with would you your yours yourself hi hello hey thanks thank please ok okay
    get got getting im ive id dont doesnt cant wont isnt didnt also still really just like want wanted need
    needed know let us lets one way much many will would should could may might must anything something
    someone tell say said go going ill ive youre whats theres yes""".split()
)
# Conversational filler that carries no information about *which* policy is being asked about.
# Added after iteration 0 (see DEVLOG.md); deliberately generic, not taken from specific questions.
CHAT_FILLER = frozenset(
    """actually really honestly basically probably maybe just already yet still even ever though since
    today yesterday tomorrow week weeks month last ago now soon later earlier recently long much many often
    roughly approximately around sure guys guy stuff thing things kind sort lot bit couple little mine
    else instead wondering wonder question help think thought time times got gotten took take make made
    come came saw see look looking went put able""".split()
)
STOPWORDS = STOPWORDS | CHAT_FILLER

_ZERO_WIDTH = re.compile("[​‌‍⁠﻿]")
_TOKEN = re.compile(r"[a-z0-9]+(?:[.'][a-z0-9]+)*")


def normalize(text: str) -> str:
    """Unicode-normalize, drop zero-width characters and collapse whitespace."""
    text = unicodedata.normalize("NFKC", text)
    text = _ZERO_WIDTH.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


def tokenize(text: str) -> list[str]:
    text = normalize(text).lower().replace("–", " ").replace("—", " ")
    toks = []
    for t in _TOKEN.findall(text):
        t = t.replace("'", "")
        toks.append(t)
    return toks


_STEMMER = snowballstemmer.stemmer("english")


@lru_cache(maxsize=50_000)
def stem(tok: str) -> str:
    """Snowball (Porter2) stemming; numbers and short tokens are left alone."""
    if len(tok) <= 3 or any(ch.isdigit() for ch in tok):
        return tok
    return _STEMMER.stemWord(tok)


# Everyday phrasings mapped to the vocabulary the help center uses. Applied to the *query* side of
# BM25 only (the dense model already handles paraphrase). Generic e-commerce vocabulary.
QUERY_SYNONYMS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(send|ship|bring|give|take|mail) (it|them|this|that|.{0,20}) back\b", re.I), "return"),
    (re.compile(r"\bmoney back\b|\breimburse", re.I), "refund"),
    (re.compile(r"\b(swap|switch)\b", re.I), "exchange"),
    (re.compile(r"\b(broken|doesn'?t work|does not work|dead|faulty|stopped working)\b", re.I), "defective"),
    (re.compile(r"\b(customs|import fees?|import tax)\b", re.I), "duties"),
    (re.compile(r"\b(billed|charged)\b", re.I), "charge"),
    (re.compile(r"\b(cheaper|lower price|better price)\b", re.I), "price match"),
    (re.compile(r"\b(isn'?t there|wasn'?t (in|there)|didn'?t come|never arrived)\b", re.I), "missing"),
]


def expand_query(text: str) -> str:
    extra = [canon for pat, canon in QUERY_SYNONYMS if pat.search(text)]
    return text + (" " + " ".join(extra) if extra else "")


def content_terms(text: str) -> list[str]:
    return [stem(t) for t in tokenize(text) if t not in STOPWORDS]


_ABBREV = re.compile(r"\b(e\.g|i\.e|etc|vs|approx|no|U\.S|Mon|Tue|Wed|Thu|Fri|Sat|Sun|a\.m|p\.m)\.", re.I)


def split_sentences(text: str) -> list[str]:
    """Split prose into sentences. Newlines (list items, table rows) are hard breaks."""
    out: list[str] = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        protected = _ABBREV.sub(lambda m: m.group(0).replace(".", "\x00"), line)
        parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"(\[])", protected)
        for p in parts:
            p = p.replace("\x00", ".").strip()
            if len(p) > 1:
                out.append(p)
    return out


NUMBER = re.compile(r"\$?\d+(?:[.,]\d+)*\s?(?:%|w\b|gb\b|hz\b|wh\b)?", re.I)


def numbers_in(text: str) -> set[str]:
    """Numeric facts (amounts, percentages, wattages) used by grounding checks."""
    found = set()
    for m in NUMBER.findall(text.lower()):
        v = m.replace(",", "").replace(" ", "")
        found.add(v.lstrip("$"))
    return found


_ELLIPSIS = re.compile(r"\.\.\.|\u2026|\[\.\.\.\]")


def quote_in_text(quote: str, text: str, min_tokens: int = 3) -> bool:
    """True if `quote` occurs in `text` verbatim, up to case, punctuation and whitespace.

    Compared as token sequences, so markdown, curly quotes and dash styles do not matter. A quote
    may skip text with an ellipsis; every fragment must then occur in order. Fragments shorter than
    `min_tokens` tokens are not evidence on their own, so a quote must have at least one fragment
    that long.
    """
    hay = " " + " ".join(tokenize(text)) + " "
    pos, long_enough = 0, False
    for frag in _ELLIPSIS.split(quote):
        toks = tokenize(frag)
        if not toks:
            continue
        needle = " " + " ".join(toks) + " "
        i = hay.find(needle, pos)
        if i < 0:
            return False
        pos = i + len(needle) - 1
        long_enough |= len(toks) >= min_tokens
    return long_enough
