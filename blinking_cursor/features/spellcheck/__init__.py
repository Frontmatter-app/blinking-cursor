"""Pluggable Offline Spellcheck with automatic Story Bible @tag dictionary (F7)."""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QKeySequence, QShortcut, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import QMenu

from blinking_cursor.core.i18n import tr
from blinking_cursor.core.models import Book
from blinking_cursor.core.plugins import PluginManager
from blinking_cursor.core.settings import atomic_write_text, get_setting, set_setting

_RX_WORD = re.compile(r"\b[A-Za-z](?:[A-Za-z'\u2019-]*[A-Za-z])?\b")
_RX_URL = re.compile(r"https?://\S+")
_RX_SHORTCODE = re.compile(r"\[[^\]]+\]")

# Compact core English lexicon fallback when OS system dictionaries are absent
_CORE_ENGLISH: frozenset[str] = frozenset(  # noqa: E501
    [
        "a",
        "about",
        "above",
        "across",
        "after",
        "again",
        "against",
        "air",
        "all",
        "almost",
        "alone",
        "along",
        "already",
        "also",
        "although",
        "always",
        "am",
        "among",
        "an",
        "and",
        "another",
        "any",
        "anyone",
        "anything",
        "anywhere",
        "are",
        "around",
        "as",
        "ask",
        "asked",
        "at",
        "away",
        "back",
        "bad",
        "be",
        "became",
        "because",
        "become",
        "been",
        "before",
        "began",
        "begin",
        "behind",
        "being",
        "believe",
        "below",
        "beside",
        "best",
        "better",
        "between",
        "beyond",
        "big",
        "black",
        "blue",
        "boat",
        "body",
        "book",
        "both",
        "bottom",
        "box",
        "boy",
        "break",
        "bright",
        "bring",
        "broke",
        "broken",
        "brother",
        "brought",
        "brown",
        "build",
        "built",
        "burn",
        "business",
        "busy",
        "but",
        "buy",
        "by",
        "call",
        "called",
        "came",
        "can",
        "cannot",
        "car",
        "care",
        "carry",
        "case",
        "cat",
        "catch",
        "caught",
        "cause",
        "center",
        "certain",
        "chair",
        "chance",
        "change",
        "chapter",
        "character",
        "check",
        "child",
        "children",
        "church",
        "city",
        "class",
        "clean",
        "clear",
        "close",
        "closed",
        "cloud",
        "cold",
        "color",
        "come",
        "coming",
        "common",
        "company",
        "complete",
        "continue",
        "control",
        "copy",
        "corner",
        "could",
        "count",
        "country",
        "course",
        "cover",
        "create",
        "cross",
        "cry",
        "cup",
        "cut",
        "dark",
        "data",
        "date",
        "daughter",
        "day",
        "dead",
        "deal",
        "dear",
        "death",
        "decide",
        "deep",
        "desk",
        "did",
        "die",
        "different",
        "dinner",
        "direction",
        "do",
        "does",
        "dog",
        "done",
        "door",
        "doubt",
        "down",
        "draw",
        "dream",
        "dress",
        "drink",
        "drive",
        "drop",
        "dry",
        "during",
        "each",
        "ear",
        "early",
        "earth",
        "east",
        "easy",
        "eat",
        "edge",
        "edit",
        "effect",
        "eight",
        "either",
        "else",
        "empty",
        "end",
        "enough",
        "enter",
        "even",
        "evening",
        "ever",
        "every",
        "everyone",
        "everything",
        "example",
        "except",
        "eye",
        "eyes",
        "face",
        "fact",
        "fall",
        "family",
        "far",
        "farm",
        "fast",
        "father",
        "fear",
        "feel",
        "feet",
        "fell",
        "felt",
        "few",
        "field",
        "fight",
        "figure",
        "fill",
        "final",
        "find",
        "fine",
        "finger",
        "finish",
        "fire",
        "first",
        "fish",
        "five",
        "floor",
        "flower",
        "fly",
        "follow",
        "food",
        "foot",
        "for",
        "force",
        "forest",
        "forget",
        "form",
        "forward",
        "found",
        "four",
        "free",
        "fresh",
        "friend",
        "from",
        "front",
        "full",
        "game",
        "garden",
        "gate",
        "gave",
        "general",
        "get",
        "girl",
        "give",
        "given",
        "glass",
        "go",
        "god",
        "gold",
        "gone",
        "good",
        "got",
        "government",
        "great",
        "green",
        "ground",
        "group",
        "grow",
        "guess",
        "gun",
        "had",
        "hair",
        "half",
        "hall",
        "hand",
        "happen",
        "happy",
        "hard",
        "has",
        "hat",
        "have",
        "he",
        "head",
        "hear",
        "heard",
        "heart",
        "heat",
        "heavy",
        "held",
        "hello",
        "help",
        "her",
        "here",
        "herself",
        "high",
        "hill",
        "him",
        "himself",
        "his",
        "history",
        "hit",
        "hold",
        "hole",
        "home",
        "hope",
        "horse",
        "hospital",
        "hot",
        "hotel",
        "hour",
        "house",
        "how",
        "however",
        "huge",
        "human",
        "hundred",
        "hurt",
        "husband",
        "i",
        "ice",
        "idea",
        "if",
        "imagine",
        "important",
        "in",
        "include",
        "indeed",
        "inside",
        "instead",
        "interest",
        "into",
        "iron",
        "is",
        "island",
        "it",
        "its",
        "itself",
        "job",
        "join",
        "joy",
        "jump",
        "just",
        "keep",
        "kept",
        "key",
        "kill",
        "kind",
        "king",
        "kitchen",
        "knee",
        "knew",
        "knife",
        "know",
        "known",
        "lady",
        "lake",
        "land",
        "language",
        "lantern",
        "large",
        "last",
        "late",
        "later",
        "laugh",
        "law",
        "lay",
        "lead",
        "learn",
        "least",
        "leave",
        "led",
        "left",
        "leg",
        "less",
        "let",
        "letter",
        "lie",
        "life",
        "lift",
        "light",
        "like",
        "line",
        "lip",
        "list",
        "listen",
        "little",
        "live",
        "living",
        "local",
        "lock",
        "long",
        "look",
        "lost",
        "lot",
        "loud",
        "love",
        "low",
        "machine",
        "made",
        "main",
        "make",
        "man",
        "manage",
        "many",
        "map",
        "mark",
        "market",
        "marry",
        "master",
        "matter",
        "may",
        "maybe",
        "me",
        "mean",
        "meant",
        "measure",
        "meet",
        "meeting",
        "member",
        "memory",
        "men",
        "mention",
        "met",
        "metal",
        "middle",
        "might",
        "mile",
        "milk",
        "million",
        "mind",
        "mine",
        "minute",
        "mirror",
        "miss",
        "modern",
        "moment",
        "money",
        "month",
        "moon",
        "more",
        "morning",
        "most",
        "mother",
        "mountain",
        "mouth",
        "move",
        "movie",
        "much",
        "music",
        "must",
        "my",
        "myself",
        "name",
        "narrow",
        "nation",
        "natural",
        "nature",
        "near",
        "nearly",
        "necessary",
        "neck",
        "need",
        "neither",
        "never",
        "new",
        "news",
        "next",
        "nice",
        "night",
        "nine",
        "no",
        "nobody",
        "noise",
        "none",
        "nor",
        "north",
        "nose",
        "not",
        "note",
        "nothing",
        "notice",
        "novel",
        "now",
        "number",
        "object",
        "observe",
        "ocean",
        "odd",
        "of",
        "off",
        "offer",
        "office",
        "often",
        "oh",
        "oil",
        "ok",
        "old",
        "on",
        "once",
        "one",
        "only",
        "open",
        "or",
        "order",
        "ordinary",
        "other",
        "others",
        "our",
        "ours",
        "out",
        "outside",
        "over",
        "own",
        "page",
        "paid",
        "pain",
        "paint",
        "pair",
        "pale",
        "paper",
        "parent",
        "park",
        "part",
        "particular",
        "party",
        "pass",
        "past",
        "path",
        "pause",
        "pay",
        "peace",
        "pen",
        "people",
        "perhaps",
        "period",
        "person",
        "phone",
        "photo",
        "pick",
        "picture",
        "piece",
        "place",
        "plain",
        "plan",
        "plane",
        "plant",
        "plate",
        "play",
        "please",
        "pocket",
        "poem",
        "point",
        "police",
        "poor",
        "popular",
        "position",
        "possible",
        "post",
        "pound",
        "pour",
        "power",
        "practice",
        "prepare",
        "present",
        "press",
        "pretty",
        "prevent",
        "price",
        "pride",
        "print",
        "prison",
        "private",
        "probably",
        "problem",
        "produce",
        "product",
        "program",
        "promise",
        "proper",
        "protect",
        "prove",
        "provide",
        "public",
        "pull",
        "pure",
        "purple",
        "push",
        "put",
        "quarter",
        "queen",
        "question",
        "quick",
        "quickly",
        "quiet",
        "quite",
        "race",
        "radio",
        "rain",
        "raise",
        "ran",
        "range",
        "rapid",
        "rather",
        "reach",
        "read",
        "ready",
        "real",
        "realize",
        "really",
        "reason",
        "receive",
        "recent",
        "recognize",
        "record",
        "red",
        "reduce",
        "reflect",
        "refuse",
        "regard",
        "region",
        "regular",
        "relate",
        "release",
        "remain",
        "remember",
        "remind",
        "remove",
        "repeat",
        "replace",
        "reply",
        "report",
        "represent",
        "require",
        "rest",
        "result",
        "return",
        "reveal",
        "rich",
        "ride",
        "right",
        "ring",
        "rise",
        "river",
        "road",
        "rock",
        "role",
        "roll",
        "roof",
        "room",
        "root",
        "rope",
        "rose",
        "rough",
        "round",
        "route",
        "row",
        "rub",
        "rule",
        "run",
        "rush",
        "sad",
        "safe",
        "said",
        "sail",
        "salt",
        "same",
        "sand",
        "sat",
        "save",
        "saw",
        "say",
        "scene",
        "school",
        "science",
        "sea",
        "search",
        "season",
        "seat",
        "second",
        "secret",
        "section",
        "see",
        "seem",
        "seen",
        "sell",
        "send",
        "sense",
        "sent",
        "sentence",
        "separate",
        "series",
        "serious",
        "serve",
        "service",
        "set",
        "settle",
        "seven",
        "several",
        "shadow",
        "shake",
        "shall",
        "shape",
        "share",
        "sharp",
        "she",
        "sheet",
        "shelf",
        "shell",
        "shine",
        "ship",
        "shirt",
        "shock",
        "shoe",
        "shook",
        "shoot",
        "shop",
        "shore",
        "short",
        "shot",
        "should",
        "shoulder",
        "shout",
        "show",
        "shown",
        "shut",
        "sick",
        "side",
        "sight",
        "sign",
        "silence",
        "silent",
        "silk",
        "silver",
        "similar",
        "simple",
        "simply",
        "since",
        "sing",
        "single",
        "sir",
        "sister",
        "sit",
        "site",
        "situation",
        "six",
        "size",
        "skin",
        "sky",
        "sleep",
        "slept",
        "slide",
        "slight",
        "slip",
        "slow",
        "slowly",
        "small",
        "smell",
        "smile",
        "smoke",
        "smooth",
        "snow",
        "so",
        "social",
        "soft",
        "softly",
        "soil",
        "sold",
        "soldier",
        "solid",
        "solve",
        "some",
        "somebody",
        "someone",
        "something",
        "sometimes",
        "somewhat",
        "somewhere",
        "son",
        "song",
        "soon",
        "sorry",
        "sort",
        "soul",
        "sound",
        "soup",
        "source",
        "south",
        "space",
        "speak",
        "special",
        "speech",
        "speed",
        "spell",
        "spend",
        "spent",
        "spirit",
        "spite",
        "split",
        "spoke",
        "spot",
        "spread",
        "spring",
        "square",
        "stage",
        "stair",
        "stand",
        "standard",
        "star",
        "stare",
        "start",
        "state",
        "station",
        "stay",
        "steady",
        "steal",
        "steam",
        "steel",
        "steep",
        "step",
        "stick",
        "still",
        "stone",
        "stood",
        "stop",
        "store",
        "storm",
        "story",
        "straight",
        "strange",
        "stranger",
        "stream",
        "street",
        "strength",
        "stretch",
        "strike",
        "string",
        "strip",
        "strong",
        "struck",
        "structure",
        "struggle",
        "student",
        "study",
        "stuff",
        "style",
        "subject",
        "succeed",
        "success",
        "such",
        "sudden",
        "suddenly",
        "suffer",
        "sugar",
        "suggest",
        "suit",
        "summer",
        "sun",
        "Sunday",
        "supply",
        "support",
        "suppose",
        "sure",
        "surely",
        "surface",
        "surprise",
        "surround",
        "sweet",
        "swim",
        "swing",
        "sword",
        "symbol",
        "system",
        "table",
        "tail",
        "take",
        "taken",
        "tale",
        "talk",
        "tall",
        "tap",
        "taste",
        "tea",
        "teach",
        "teacher",
        "team",
        "tear",
        "tell",
        "ten",
        "tend",
        "tent",
        "term",
        "terrible",
        "test",
        "than",
        "thank",
        "that",
        "the",
        "their",
        "theirs",
        "them",
        "themselves",
        "then",
        "there",
        "therefore",
        "these",
        "they",
        "thick",
        "thin",
        "thing",
        "think",
        "third",
        "this",
        "those",
        "though",
        "thought",
        "thousand",
        "thread",
        "threat",
        "three",
        "threw",
        "throat",
        "through",
        "throw",
        "thumb",
        "thus",
        "tie",
        "tight",
        "till",
        "time",
        "tiny",
        "tip",
        "tire",
        "tired",
        "title",
        "to",
        "today",
        "together",
        "told",
        "tomorrow",
        "tone",
        "tongue",
        "tonight",
        "too",
        "took",
        "tool",
        "tooth",
        "top",
        "topic",
        "total",
        "touch",
        "tough",
        "toward",
        "towards",
        "tower",
        "town",
        "track",
        "trade",
        "tradition",
        "traffic",
        "train",
        "travel",
        "treat",
        "tree",
        "trial",
        "tribe",
        "trick",
        "tried",
        "trip",
        "trouble",
        "truck",
        "true",
        "truly",
        "trust",
        "truth",
        "try",
        "tube",
        "Tuesday",
        "turn",
        "twelve",
        "twenty",
        "twice",
        "two",
        "type",
        "typical",
        "ugly",
        "unable",
        "uncle",
        "under",
        "understand",
        "union",
        "unit",
        "unite",
        "universe",
        "university",
        "unless",
        "unlike",
        "unlikely",
        "until",
        "unusual",
        "up",
        "upon",
        "upper",
        "urban",
        "us",
        "use",
        "used",
        "useful",
        "usual",
        "usually",
        "valley",
        "value",
        "various",
        "vast",
        "vegetable",
        "vehicle",
        "very",
        "vessel",
        "victory",
        "view",
        "village",
        "violent",
        "visit",
        "visitor",
        "voice",
        "volume",
        "vote",
        "wait",
        "wake",
        "walk",
        "wall",
        "want",
        "war",
        "warm",
        "warn",
        "wash",
        "waste",
        "watch",
        "water",
        "wave",
        "way",
        "we",
        "weak",
        "wealth",
        "wear",
        "weather",
        "wedding",
        "week",
        "weigh",
        "weight",
        "welcome",
        "well",
        "went",
        "were",
        "west",
        "western",
        "wet",
        "what",
        "whatever",
        "wheel",
        "when",
        "whenever",
        "where",
        "whereas",
        "wherever",
        "whether",
        "which",
        "while",
        "whisper",
        "white",
        "who",
        "whoever",
        "whole",
        "whom",
        "whose",
        "why",
        "wide",
        "wife",
        "wild",
        "will",
        "win",
        "wind",
        "window",
        "wine",
        "wing",
        "winter",
        "wipe",
        "wire",
        "wise",
        "wish",
        "with",
        "within",
        "without",
        "witness",
        "woman",
        "women",
        "wonder",
        "wonderful",
        "wood",
        "wooden",
        "wool",
        "word",
        "wore",
        "work",
        "worker",
        "world",
        "worry",
        "worse",
        "worst",
        "worth",
        "would",
        "wound",
        "wrap",
        "write",
        "writer",
        "writing",
        "written",
        "wrong",
        "wrote",
        "yard",
        "yeah",
        "year",
        "yellow",
        "yes",
        "yesterday",
        "yet",
        "you",
        "young",
        "your",
        "yours",
        "yourself",
        "youth",
        "zero",
        "zone",
    ]
)

_SYSTEM_DICT_CACHE: frozenset[str] | None = None


def load_system_dictionary() -> frozenset[str]:
    """Load the OS word list once (fast cached frozenset) merged with core English."""
    global _SYSTEM_DICT_CACHE
    if _SYSTEM_DICT_CACHE is not None:
        return _SYSTEM_DICT_CACHE

    words: set[str] = set(_CORE_ENGLISH)
    for candidate in (
        Path("/usr/share/dict/words"),
        Path("/usr/share/dict/american-english"),
        Path("/usr/share/dict/british-english"),
    ):
        if candidate.is_file():
            try:
                for line in candidate.read_text(encoding="utf-8", errors="ignore").splitlines():
                    w = line.strip().lower()
                    if w and w.isalpha():
                        words.add(w)
                break
            except OSError:
                continue

    _SYSTEM_DICT_CACHE = frozenset(words)
    return _SYSTEM_DICT_CACHE


def _edit_distance_1(word: str) -> set[str]:
    letters = "abcdefghijklmnopqrstuvwxyz"
    splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    deletes = [L + R[1:] for L, R in splits if R]
    transposes = [L + R[1] + R[0] + R[2:] for L, R in splits if len(R) > 1]
    replaces = [L + c + R[1:] for L, R in splits if R for c in letters]
    inserts = [L + c + R for L, R in splits for c in letters]
    return set(deletes + transposes + replaces + inserts)


class BookSpellChecker:
    """Offline spellchecker combining system lexicon + per-book dictionary + Story Bible tags."""

    def __init__(self, base_words: frozenset[str] | None = None) -> None:
        self._base = base_words if base_words is not None else load_system_dictionary()
        self._book_words: dict[str, set[str]] = {}
        self._bible_words: dict[str, set[str]] = {}

    def set_bible_words(self, book_id: str, words: set[str]) -> None:
        self._bible_words[book_id] = {w.lower() for w in words if w}

    def set_custom_words(self, book_id: str, words: set[str]) -> None:
        self._book_words[book_id] = {w.lower() for w in words if w}

    def add_custom_word(self, book_id: str, word: str) -> None:
        cleaned = word.strip().lower()
        if cleaned:
            self._book_words.setdefault(book_id, set()).add(cleaned)

    def _in_lexicon(self, token: str, book_id: str) -> bool:
        if token in self._base:
            return True
        if token in self._book_words.get(book_id, ()):
            return True
        return token in self._bible_words.get(book_id, ())

    def is_correct(self, word: str, book_id: str = "") -> bool:
        if len(word) <= 1 or word.isupper():
            return True
        norm = word.replace("\u2019", "'").lower().strip("'-")
        if not norm:
            return True
        if self._in_lexicon(norm, book_id):
            return True

        # Handle possessives / contractions (e.g. Clara's, don't, we're)
        if "'" in norm:
            stem, _, tail = norm.partition("'")
            if tail in ("s", "d", "ll", "re", "ve", "m", "t") and (
                self._in_lexicon(stem, book_id)
                or stem
                in (
                    "don",
                    "doesn",
                    "didn",
                    "won",
                    "can",
                    "couldn",
                    "wouldn",
                    "shouldn",
                    "isn",
                    "aren",
                    "wasn",
                    "weren",
                    "hasn",
                    "haven",
                    "hadn",
                    "ain",
                )
            ):
                return True

        # Handle hyphenated compounds ("well-known")
        if "-" in norm:
            parts = [p for p in norm.split("-") if p]
            if parts and all(self.is_correct(p, book_id) for p in parts):
                return True

        # Simple regular English inflections when system dict doesn't include them
        for suffix in ("s", "es", "ed", "d", "ing", "ly", "er", "est"):
            if norm.endswith(suffix) and len(norm) > len(suffix) + 2:
                stem = norm[: -len(suffix)]
                if self._in_lexicon(stem, book_id) or self._in_lexicon(stem + "e", book_id):
                    return True
                if (
                    suffix in ("ed", "ing", "er", "est")
                    and len(stem) >= 3
                    and stem[-1] == stem[-2]
                    and self._in_lexicon(stem[:-1], book_id)
                ):
                    return True
                if suffix == "ies" and self._in_lexicon(norm[:-3] + "y", book_id):
                    return True
                if suffix == "ied" and self._in_lexicon(norm[:-3] + "y", book_id):
                    return True
        return False

    def suggest(self, word: str, book_id: str = "", *, limit: int = 5) -> list[str]:
        norm = word.replace("\u2019", "'").lower().strip("'-")
        if not norm:
            return []
        known_extra = self._book_words.get(book_id, set()) | self._bible_words.get(book_id, set())
        d1 = _edit_distance_1(norm)
        hits = [w for w in d1 if w in self._base or w in known_extra]
        if len(hits) < limit and len(norm) <= 9:
            seen = set(hits)
            for e1 in list(d1)[:80]:
                for e2 in _edit_distance_1(e1):
                    if e2 not in seen and (e2 in self._base or e2 in known_extra):
                        hits.append(e2)
                        seen.add(e2)
                        if len(hits) >= limit * 2:
                            break
                if len(hits) >= limit * 2:
                    break
        hits.sort(key=lambda w: (abs(len(w) - len(norm)), w))
        if word[0].isupper():
            return [h[0].upper() + h[1:] for h in hits[:limit]]
        return hits[:limit]


class SpellcheckPlugin:
    """Offline wavy-underline spellcheck with Story Bible & per-book custom dictionary."""

    name = "spellcheck"

    def __init__(self) -> None:
        self.enabled: bool = True
        self.checker = BookSpellChecker()
        self._manager: PluginManager | None = None
        self._active_book_id: str = ""
        self._editors: set[Any] = set()
        self._wave_fmt: QTextCharFormat | None = None
        self._syncing: bool = False

    def _format(self) -> QTextCharFormat:
        if self._wave_fmt is None:
            fmt = QTextCharFormat()
            fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
            fmt.setUnderlineColor(QColor("#c94a38"))
            self._wave_fmt = fmt
        return self._wave_fmt

    def load_saved_preferences(self) -> None:
        saved = get_setting("spellcheck_enabled")
        if isinstance(saved, bool):
            self.enabled = saved

    def set_enabled(self, enabled: bool, *, persist: bool = True) -> bool:
        self.enabled = bool(enabled)
        if persist:
            set_setting("spellcheck_enabled", self.enabled)
        self._rehighlight_all()
        return self.enabled

    def toggle(self, *, persist: bool = True) -> bool:
        return self.set_enabled(not self.enabled, persist=persist)

    def _dict_path(self, book_id: str) -> Path | None:
        if self._manager is None or not book_id:
            return None
        return self._manager.repository.root / book_id / "dictionary.txt"

    def sync_book_dictionary(self, book: Book) -> None:
        """Load per-book dictionary.txt and auto-whitelist all Story Bible / @tag words."""
        self._active_book_id = book.id
        custom: set[str] = set()
        dpath = self._dict_path(book.id)
        if dpath is not None and dpath.is_file():
            for line in dpath.read_text(encoding="utf-8", errors="ignore").splitlines():
                w = line.strip()
                if w:
                    custom.add(w.lower())
        self.checker.set_custom_words(book.id, custom)

        # Auto-whitelist Story Bible card titles, @tags, and manuscript @tag values
        bible_words: set[str] = set()
        if self._manager is not None:
            bible = self._manager.state.services.get("story_bible")
            if bible is not None and hasattr(bible, "list_cards"):
                for card in bible.list_cards(book):
                    for part in _RX_WORD.findall(f"{card.title} {card.tag_key}"):
                        bible_words.add(part.lower())
            tag_index = self._manager.state.services.get("nw_tags")
            if tag_index is not None and hasattr(tag_index, "known_values"):
                for val in tag_index.known_values(book.id):
                    for part in _RX_WORD.findall(val):
                        bible_words.add(part.lower())
        self.checker.set_bible_words(book.id, bible_words)

    def add_word_to_book(self, book: Book, word: str) -> None:
        cleaned = word.strip()
        if not cleaned:
            return
        self.checker.add_custom_word(book.id, cleaned)
        dpath = self._dict_path(book.id)
        if dpath is not None:
            existing: set[str] = set()
            if dpath.is_file():
                existing = {
                    ln.strip()
                    for ln in dpath.read_text(encoding="utf-8").splitlines()
                    if ln.strip()
                }
            existing.add(cleaned)
            atomic_write_text(dpath, "\n".join(sorted(existing, key=str.lower)) + "\n")
        self._rehighlight_all()

    def highlight_block(
        self,
        text: str,
        set_format: Callable[[int, int, QTextCharFormat], None],
    ) -> None:
        if not self.enabled or not text:
            return
        stripped = text.lstrip()
        if stripped.startswith(("@", "%")):
            return

        skip_spans = [m.span() for m in _RX_URL.finditer(text)] + [
            m.span() for m in _RX_SHORTCODE.finditer(text)
        ]
        fmt = self._format()
        for m in _RX_WORD.finditer(text):
            s, e = m.start(), m.end()
            if any(a <= s and e <= b for a, b in skip_spans):
                continue
            word = m.group(0)
            if not self.checker.is_correct(word, self._active_book_id):
                set_format(s, e - s, fmt)

    def _rehighlight_all(self) -> None:
        for ed in list(self._editors):
            try:
                if hasattr(ed, "rehighlight"):
                    ed.rehighlight()
                elif hasattr(ed, "_highlighter"):
                    ed._highlighter.rehighlight()
            except RuntimeError:
                self._editors.discard(ed)

    def _attach_editor(self, editor: Any, book: Book) -> Callable[[], None]:
        self._editors.add(editor)
        self.sync_book_dictionary(book)

        sc = QShortcut(QKeySequence("F7"), editor)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(self.toggle)

        def _add_context_menu(menu: QMenu) -> None:
            if not self.enabled:
                return
            cursor = editor.textCursor()
            cursor.select(QTextCursor.SelectionType.WordUnderCursor)
            word = cursor.selectedText().strip()
            if not word or not _RX_WORD.fullmatch(word):
                return
            if self.checker.is_correct(word, book.id):
                return

            suggestions = self.checker.suggest(word, book.id, limit=5)
            sp_menu = menu.addMenu(tr("spell.menu_word", word=word))
            if sp_menu is None:
                return
            if suggestions:
                saved_cursor = QTextCursor(cursor)
                for cand in suggestions:
                    act = sp_menu.addAction(cand)
                    act.triggered.connect(
                        lambda _c=False, rep=cand, cur=saved_cursor: self._replace_word(
                            editor, cur, rep
                        )
                    )
                sp_menu.addSeparator()
            add_act = sp_menu.addAction(tr("spell.add_to_dict", word=word))
            add_act.triggered.connect(lambda _c=False, w=word: self.add_word_to_book(book, w))

        remove_menu = (
            editor.add_context_menu_provider(_add_context_menu)
            if hasattr(editor, "add_context_menu_provider")
            else None
        )

        def _cleanup() -> None:
            self._editors.discard(editor)
            sc.setEnabled(False)
            sc.deleteLater()
            if remove_menu is not None:
                remove_menu()

        return _cleanup

    @staticmethod
    def _replace_word(editor: Any, cursor: QTextCursor, replacement: str) -> None:
        with contextlib.suppress(RuntimeError):
            cursor.insertText(replacement)
            editor.setTextCursor(cursor)

    def _on_book_or_bible_changed(self, book: Book, **_: Any) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self.sync_book_dictionary(book)
            self._rehighlight_all()
        finally:
            self._syncing = False

    def register(self, manager: PluginManager) -> None:
        self._manager = manager
        manager.state.services[self.name] = self
        manager.add_highlight_rules(self.name, [self.highlight_block])
        manager.add_editor_enhancer(self.name, self._attach_editor)
        manager.subscribe_for(self.name, "book.opened", self._on_book_or_bible_changed)
        manager.subscribe_for(self.name, "bible.changed", self._on_book_or_bible_changed)

    def unregister(self, manager: PluginManager) -> None:
        self._editors.clear()
        manager.state.highlight_rules.pop(self.name, None)
        manager.state.editor_enhancers.pop(self.name, None)
        manager.state.services.pop(self.name, None)
        self._manager = None


def create_plugin() -> SpellcheckPlugin:
    return SpellcheckPlugin()
