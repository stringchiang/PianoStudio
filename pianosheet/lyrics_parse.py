"""Lyrics input parser, explicit repeat expander, and multilingual script-run tokenizer.

Pure-Python core importable inside `.venv` without extra packages. Optional NLP
libraries (`pypinyin`, `pykakasi`, `pyphen`) are lazy-imported when available (e.g.
inside `.venv-lyrics`) with deterministic ASCII / single-syllable fallbacks.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata
from typing import Any

MMS_FA_LABELS: tuple[str, ...] = (
    "-", "a", "i", "e", "n", "o", "u", "t", "s", "r",
    "m", "k", "l", "d", "g", "h", "y", "b", "p", "w",
    "c", "v", "j", "z", "f", "'", "q", "x", "*",
)
_MMS_FA_LABEL_SET: frozenset[str] = frozenset(MMS_FA_LABELS)


@dataclass
class ParsedToken:
    """Single singable token/syllable extracted from a lyrics line."""

    surface: str
    align_token: str
    syllabic: str  # "single" | "begin" | "middle" | "end"
    lang: str      # "zh" | "ja" | "ko" | "en"


@dataclass
class ParsedLine:
    """Single parsed line of lyrics with optional LRC timestamp anchor and translation."""

    text: str
    tokens: list[ParsedToken]
    lrc_start_s: float | None = None
    translation: str | None = None


@dataclass
class ParsedStanza:
    """Parsed stanza/section ready for Semi-Markov alignment."""

    source_idx: int
    label: str
    lines: list[ParsedLine]
    lrc_start_s: float | None = None
    explicit_repeat: bool = False


# ---------------------------------------------------------------------------
# Lazy NLP optional dependencies
# ---------------------------------------------------------------------------

_UNSET = object()
_PYPINYIN_CACHE: Any = _UNSET
_PYKAKASI_CACHE: Any = _UNSET
_PYPHEN_CACHE: Any = _UNSET


def _get_pypinyin() -> Any | None:
    global _PYPINYIN_CACHE
    if _PYPINYIN_CACHE is _UNSET:
        try:
            import pypinyin  # type: ignore

            _PYPINYIN_CACHE = pypinyin
        except Exception:
            _PYPINYIN_CACHE = None
    return _PYPINYIN_CACHE


def _get_pykakasi() -> Any | None:
    global _PYKAKASI_CACHE
    if _PYKAKASI_CACHE is _UNSET:
        try:
            import pykakasi  # type: ignore

            _PYKAKASI_CACHE = pykakasi.kakasi()
        except Exception:
            _PYKAKASI_CACHE = None
    return _PYKAKASI_CACHE


def _get_pyphen() -> Any | None:
    global _PYPHEN_CACHE
    if _PYPHEN_CACHE is _UNSET:
        try:
            import pyphen  # type: ignore

            _PYPHEN_CACHE = pyphen.Pyphen(lang="en_US")
        except Exception:
            _PYPHEN_CACHE = None
    return _PYPHEN_CACHE


# ---------------------------------------------------------------------------
# LRC & Explicit Repeat Expansion
# ---------------------------------------------------------------------------

_LRC_META_RE = re.compile(
    r"^\[(?:ar|ti|al|by|offset|re|ve|length|au|la|tool|sign)\s*:[^\]]*\]\s*$",
    re.IGNORECASE,
)
_LRC_TIME_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")
_INLINE_REPEAT_RE = re.compile(
    r"(?:\s+[\(\[]?|[\(\[])\s*(?:×|x|X|\*)\s*(\d+)\s*[\)\]]?\s*$"
)
_STANDALONE_REPEAT_RE = re.compile(
    r"^\s*[\(\[]?\s*(?:×|x|X|\*)\s*(\d+)\s*[\)\]]?\s*$"
)
_SECTION_HEADER_RE = re.compile(r"^\[([^\[\]]+?)\]\s*$")
_REPEAT_DIRECTIVE_RE = re.compile(
    r"^\s*[\(\[]?\s*(?:repeat|重複|重复)\s*(?:\*\s*)?(?:\[?([^\[\]\(\)×xX]+?)\]?)?\s*[\)\]]?\s*$",
    re.IGNORECASE,
)

_SECTION_ALIASES: dict[str, str] = {
    "副歌": "chorus",
    "主歌": "verse",
    "橋段": "bridge",
    "桥段": "bridge",
    "前奏": "intro",
    "間奏": "interlude",
    "间奏": "interlude",
    "尾奏": "outro",
}


def _canonical_section_key(label: str) -> str:
    key = re.sub(r"\s+", " ", label.strip().lower())
    return key


def _resolve_stored_section(
    raw_ref: str | None,
    stored: dict[str, list[str]],
    last_label: str | None,
) -> tuple[str, list[str]] | None:
    if raw_ref:
        key = _canonical_section_key(raw_ref)
        if key in stored:
            return raw_ref.strip(), stored[key]
        alias = _SECTION_ALIASES.get(key)
        if alias and alias in stored:
            return alias.title(), stored[alias]
        for stored_key, body in stored.items():
            if stored_key == key or stored_key.startswith(key + " "):
                return raw_ref.strip(), body
        if alias:
            for stored_key, body in stored.items():
                if stored_key.startswith(alias):
                    return raw_ref.strip(), body
    # Wildcard / unnamed repeat: prefer Chorus, then last defined section
    for candidate in ("chorus", "副歌"):
        if candidate in stored:
            return ("Chorus" if candidate == "chorus" else "副歌"), stored[candidate]
    for stored_key, body in stored.items():
        if "chorus" in stored_key or "副歌" in stored_key:
            return stored_key.title(), body
    if last_label and last_label in stored:
        return last_label, stored[last_label]
    return None


def _strip_lrc_timestamps(line: str) -> tuple[str, float | None]:
    """Extract earliest [mm:ss.xx] timestamp from a line and return (clean_text, seconds)."""
    first_ts: float | None = None
    for m in _LRC_TIME_RE.finditer(line):
        mins = int(m.group(1))
        secs = int(m.group(2))
        frac_str = m.group(3)
        frac = int(frac_str) / (10 ** len(frac_str)) if frac_str else 0.0
        ts = mins * 60.0 + secs + frac
        if first_ts is None:
            first_ts = ts
    cleaned = _LRC_TIME_RE.sub("", line).strip()
    return cleaned, first_ts


def _is_section_header(text: str) -> str | None:
    """Return section label if text is a `[Header]` (not LRC metadata or timestamp)."""
    m = _SECTION_HEADER_RE.match(text.strip())
    if not m:
        return None
    inner = m.group(1).strip()
    if not inner or ":" in inner:
        return None
    return inner


def _extract_trailing_repeat(text: str) -> tuple[str, int]:
    """Strip trailing `×2` / `x2` / `(x2)` multiplier and return (base_text, count)."""
    m = _INLINE_REPEAT_RE.search(text)
    if not m:
        return text.strip(), 1
    count = max(1, min(16, int(m.group(1))))
    base = text[: m.start()].strip()
    return base, count


def _expand_stanzas_structured(
    raw_text: str,
    strip_lrc_meta: bool = False,
) -> tuple[list[tuple[str, list[str], bool]], bool]:
    """Expand explicit repeats into `(label, lines, explicit_repeat)` stanza blocks.

    Returns `(blocks, had_blank_or_header)`.
    """
    raw_lines = raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    filtered: list[str] = []
    had_blank_or_header = False

    for line in raw_lines:
        stripped = line.strip()
        if strip_lrc_meta and _LRC_META_RE.match(stripped):
            continue
        if stripped == "":
            had_blank_or_header = True
        filtered.append(line)

    stored: dict[str, list[str]] = {}
    last_stored_key: str | None = None
    blocks: list[tuple[str, list[str], bool]] = []

    current_label = ""
    current_lines: list[str] = []
    current_repeat_mult = 1

    def _flush_current() -> None:
        nonlocal current_label, current_lines, current_repeat_mult, last_stored_key
        if not current_lines and not current_label:
            return
        if current_label and not current_lines:
            # Bare [Header] back-reference (no body lines following it)
            resolved = _resolve_stored_section(current_label, stored, last_stored_key)
            if resolved is not None:
                _, body = resolved
                for _ in range(current_repeat_mult):
                    blocks.append((current_label, list(body), True))
            current_label = ""
            current_repeat_mult = 1
            return

        if current_lines:
            if current_label:
                key = _canonical_section_key(current_label)
                stored[key] = list(current_lines)
                last_stored_key = key
            else:
                stored["__last__"] = list(current_lines)
                last_stored_key = "__last__"
            blocks.append((current_label, list(current_lines), False))
            for _ in range(current_repeat_mult - 1):
                blocks.append((current_label, list(current_lines), True))
        current_label = ""
        current_lines = []
        current_repeat_mult = 1

    for raw_line in filtered:
        stripped = raw_line.strip()
        if stripped == "":
            _flush_current()
            continue

        # Check standalone multiplier line (`×2`, `(x2)`) applying to current stanza
        m_standalone = _STANDALONE_REPEAT_RE.match(stripped)
        if m_standalone and current_lines:
            mult = max(1, min(16, int(m_standalone.group(1))))
            current_repeat_mult = max(current_repeat_mult, mult)
            _flush_current()
            continue

        # Strip optional LRC timestamp prefix temporarily to inspect directive/header
        ts_prefix = ""
        ts_matches = list(_LRC_TIME_RE.finditer(stripped))
        if ts_matches:
            # Preserve exact leading timestamp tokens if needed for expand_explicit_repeats
            no_ts = _LRC_TIME_RE.sub("", stripped).strip()
            idx_end = ts_matches[-1].end()
            if stripped[:idx_end].replace(" ", "") == "".join(m.group(0) for m in ts_matches):
                ts_prefix = stripped[:idx_end]
        else:
            no_ts = stripped

        base_no_ts, line_mult = _extract_trailing_repeat(no_ts)

        # Check `(Repeat Chorus)` / `Repeat *` / `(重複副歌)`
        m_rep = _REPEAT_DIRECTIVE_RE.match(base_no_ts)
        if m_rep and not _is_section_header(base_no_ts):
            _flush_current()
            had_blank_or_header = True
            target = m_rep.group(1)
            if target:
                target_clean, t_mult = _extract_trailing_repeat(target)
                if t_mult > 1:
                    line_mult = max(line_mult, t_mult)
                    target = target_clean
            resolved = _resolve_stored_section(target, stored, last_stored_key)
            if resolved is not None:
                res_label, body = resolved
                for _ in range(line_mult):
                    blocks.append((res_label, list(body), True))
            continue

        # Check `[Verse 1]` / `[Chorus]` / `[Chorus] ×2`
        header_label = _is_section_header(base_no_ts)
        if header_label is not None:
            _flush_current()
            had_blank_or_header = True
            current_label = header_label
            current_repeat_mult = line_mult
            continue

        # Normal lyric line (with optional inline `×2` / `x2`)
        rebuilt_line = f"{ts_prefix}{base_no_ts}" if ts_prefix else base_no_ts
        if rebuilt_line:
            for _ in range(line_mult):
                current_lines.append(rebuilt_line)

    _flush_current()
    return blocks, had_blank_or_header


def expand_explicit_repeats(raw_text: str) -> str:
    """Expand inline `×2`/`x2`, `[Chorus]` back-references, and `(Repeat ...)` directives."""
    blocks, _ = _expand_stanzas_structured(raw_text, strip_lrc_meta=False)
    rendered_blocks: list[str] = []
    for label, lines, _ in blocks:
        chunk: list[str] = []
        if label:
            chunk.append(f"[{label}]")
        chunk.extend(lines)
        if chunk:
            rendered_blocks.append("\n".join(chunk))
    return "\n\n".join(rendered_blocks)


# ---------------------------------------------------------------------------
# Korean Hangul -> Revised Romanization
# ---------------------------------------------------------------------------

_CHOSEONG: tuple[str, ...] = (
    "g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s",
    "ss", "", "j", "jj", "ch", "k", "t", "p", "h",
)
_JUNGSEONG: tuple[str, ...] = (
    "a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa",
    "wae", "oe", "yo", "u", "wo", "we", "wi", "yu", "eu", "ui", "i",
)
_JONGSEONG: tuple[str, ...] = (
    "", "k", "k", "k", "n", "n", "n", "t", "l", "k",
    "m", "l", "l", "l", "p", "l", "m", "p", "p", "t",
    "t", "ng", "t", "t", "k", "t", "p", "t",
)


def hangul_to_romaji(char: str) -> str:
    """Decompose Hangul syllable block(s) into Revised Romanization ASCII tokens."""
    parts: list[str] = []
    for ch in char:
        code = ord(ch)
        if 0xAC00 <= code <= 0xD7A3:
            idx = code - 0xAC00
            cho = idx // (21 * 28)
            jung = (idx % (21 * 28)) // 28
            jong = idx % 28
            parts.append(_CHOSEONG[cho] + _JUNGSEONG[jung] + _JONGSEONG[jong])
    return "".join(parts)


# ---------------------------------------------------------------------------
# Japanese Kana mora splitter & Hepburn Romanization
# ---------------------------------------------------------------------------

_KANA_BASE: dict[str, str] = {
    "あ": "a", "い": "i", "う": "u", "え": "e", "お": "o",
    "か": "ka", "き": "ki", "く": "ku", "け": "ke", "こ": "ko",
    "さ": "sa", "し": "shi", "す": "su", "せ": "se", "そ": "so",
    "た": "ta", "ち": "chi", "つ": "tsu", "て": "te", "と": "to",
    "な": "na", "に": "ni", "ぬ": "nu", "ね": "ne", "の": "no",
    "は": "ha", "ひ": "hi", "ふ": "fu", "へ": "he", "ほ": "ho",
    "ま": "ma", "み": "mi", "む": "mu", "め": "me", "も": "mo",
    "や": "ya", "ゆ": "yu", "よ": "yo",
    "ら": "ra", "り": "ri", "る": "ru", "れ": "re", "ろ": "ro",
    "わ": "wa", "ゐ": "i", "ゑ": "e", "を": "o", "ん": "n",
    "が": "ga", "ぎ": "gi", "ぐ": "gu", "げ": "ge", "ご": "go",
    "ざ": "za", "じ": "ji", "ず": "zu", "ぜ": "ze", "ぞ": "zo",
    "だ": "da", "ぢ": "ji", "づ": "zu", "で": "de", "ど": "do",
    "ば": "ba", "び": "bi", "ぶ": "bu", "べ": "be", "ぼ": "bo",
    "ぱ": "pa", "ぴ": "pi", "ぷ": "pu", "ぺ": "pe", "ぽ": "po",
    "ゔ": "vu",
    "ぁ": "a", "ぃ": "i", "ぅ": "u", "ぇ": "e", "ぉ": "o",
    "ゃ": "ya", "ゅ": "yu", "ょ": "yo", "ゎ": "wa",
}

_KANA_DIGRAPHS: dict[str, str] = {
    "きゃ": "kya", "きゅ": "kyu", "きょ": "kyo",
    "しゃ": "sha", "しゅ": "shu", "しょ": "sho",
    "ちゃ": "cha", "ちゅ": "chu", "ちょ": "cho",
    "にゃ": "nya", "にゅ": "nyu", "にょ": "nyo",
    "ひゃ": "hya", "ひゅ": "hyu", "ひょ": "hyo",
    "みゃ": "mya", "みゅ": "myu", "みょ": "myo",
    "りゃ": "rya", "りゅ": "ryu", "りょ": "ryo",
    "ぎゃ": "gya", "ぎゅ": "gyu", "ぎょ": "gyo",
    "じゃ": "ja", "じゅ": "ju", "じょ": "jo",
    "ぢゃ": "ja", "ぢゅ": "ju", "ぢょ": "jo",
    "びゃ": "bya", "びゅ": "byu", "びょ": "byo",
    "ぴゃ": "pya", "ぴゅ": "pyu", "ぴょ": "pyo",
    "ふぁ": "fa", "ふぃ": "fi", "ふぇ": "fe", "ふぉ": "fo",
    "てぃ": "ti", "でぃ": "di", "とぅ": "tu", "どぅ": "du",
    "うぃ": "wi", "うぇ": "we", "うぉ": "wo",
    "ゔぁ": "va", "ゔぃ": "vi", "ゔぇ": "ve", "ゔぉ": "vo",
    "しぇ": "she", "じぇ": "je", "ちぇ": "che",
    "つぁ": "tsa", "つぃ": "tsi", "つぇ": "tse", "つぉ": "tso",
}

_SMALL_ATTACH_KANA: frozenset[str] = frozenset("ゃゅょぁぃぅぇぉゎャュョァィゥェォヮ")
_SOKUON_KANA: frozenset[str] = frozenset("っッ")


def _to_hiragana(text: str) -> str:
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:
            out.append(chr(code - 0x60))
        elif ch == "ヴ":
            out.append("ゔ")
        else:
            out.append(ch)
    return "".join(out)


def _split_kana_morae(kana_text: str) -> list[tuple[str, str]]:
    """Split Kana text into `(surface_mora, romaji)` pairs."""
    raw_morae: list[str] = []
    for ch in kana_text:
        if ch in _SMALL_ATTACH_KANA and raw_morae:
            raw_morae[-1] += ch
        elif ch in _SOKUON_KANA:
            raw_morae.append(ch)
        else:
            raw_morae.append(ch)

    # Merge geminate `っ`/`ッ` with following consonant mora when present
    merged: list[str] = []
    i = 0
    while i < len(raw_morae):
        cur = raw_morae[i]
        if cur in _SOKUON_KANA:
            if i + 1 < len(raw_morae) and raw_morae[i + 1] not in _SOKUON_KANA and raw_morae[i + 1] != "ー":
                merged.append(cur + raw_morae[i + 1])
                i += 2
                continue
            if merged:
                merged[-1] += cur
            else:
                merged.append(cur)
            i += 1
            continue
        merged.append(cur)
        i += 1

    out: list[tuple[str, str]] = []
    last_vowel = "o"
    for surface in merged:
        if surface == "ー":
            out.append((surface, last_vowel))
            continue

        hira = _to_hiragana(surface)
        geminate = False
        if hira.startswith("っ") and len(hira) > 1:
            geminate = True
            hira_core = hira[1:]
        else:
            hira_core = hira.rstrip("っ")

        if hira_core in _KANA_DIGRAPHS:
            rom = _KANA_DIGRAPHS[hira_core]
        elif hira_core in _KANA_BASE:
            rom = _KANA_BASE[hira_core]
        elif hira_core == "":
            rom = "t"
        else:
            # Multi-char fallback (e.g. uncommon small kana combo)
            rom = "".join(_KANA_BASE.get(c, "a") for c in hira_core) or "a"

        if geminate and rom:
            prefix = "t" if rom.startswith("ch") else rom[0]
            if prefix.isalpha() and prefix not in "aeiou":
                rom = prefix + rom

        for ch in reversed(rom):
            if ch in "aeiou":
                last_vowel = ch
                break
        out.append((surface, rom))
    return out


# ---------------------------------------------------------------------------
# MMS_FA Normalization & Script-Run Tokenization
# ---------------------------------------------------------------------------

def _normalize_mms_token(raw: str, fallback: str = "a") -> str:
    """Normalize arbitrary Latin/romanized text onto MMS_FA's 29-symbol alphabet."""
    decomposed = unicodedata.normalize("NFKD", raw.replace("’", "'").replace("`", "'").lower())
    chars = [ch for ch in decomposed if not unicodedata.combining(ch) and ch in _MMS_FA_LABEL_SET]
    token = "".join(chars)
    stripped_letters = token.strip("'-*")
    if stripped_letters:
        return stripped_letters
    return token or fallback


def _is_han(ch: str) -> bool:
    code = ord(ch)
    return (
        0x4E00 <= code <= 0x9FFF
        or 0x3400 <= code <= 0x4DBF
        or 0xF900 <= code <= 0xFAFF
        or 0x20000 <= code <= 0x2A6DF
        or ch == "\u3005"  # 々
    )


def _is_kana(ch: str) -> bool:
    code = ord(ch)
    return (
        0x3040 <= code <= 0x309F
        or 0x30A0 <= code <= 0x30FF
        or 0x31F0 <= code <= 0x31FF
        or 0xFF65 <= code <= 0xFF9F
    )


def _is_hangul(ch: str) -> bool:
    code = ord(ch)
    return 0xAC00 <= code <= 0xD7A3


def _is_latin_alpha(ch: str) -> bool:
    if "a" <= ch <= "z" or "A" <= ch <= "Z":
        return True
    return ch.isalpha() and unicodedata.name(ch, "").startswith("LATIN")


def _is_latin_char(ch: str, prev_is_latin: bool = False, next_is_latin: bool = False) -> bool:
    if _is_latin_alpha(ch):
        return True
    if ch in ("'", "’") and (prev_is_latin or next_is_latin):
        return True
    return False


def _split_script_runs(line_text: str, han_is_ja: bool = False) -> list[tuple[str, str]]:
    """Split a line into contiguous `(script_kind, text)` runs, dropping punctuation/spaces."""
    runs: list[tuple[str, str]] = []
    n = len(line_text)

    def _classify(idx: int) -> str | None:
        ch = line_text[idx]
        if _is_hangul(ch):
            return "ko"
        if _is_kana(ch) or _is_han(ch):
            if han_is_ja:
                return "ja"
            return "kana" if _is_kana(ch) else "han"
        prev_lat = idx > 0 and _is_latin_alpha(line_text[idx - 1])
        next_lat = idx + 1 < n and _is_latin_alpha(line_text[idx + 1])
        if _is_latin_char(ch, prev_lat, next_lat):
            return "en"
        return None

    cur_kind: str | None = None
    cur_chars: list[str] = []
    for idx, ch in enumerate(line_text):
        kind = _classify(idx)
        # Keep adjacent Han + Kana together when Japanese context? No, keep runs clean;
        # Japanese tokenizer handles contiguous Han+Kana runs when passed together.
        if kind is None:
            if cur_kind is not None:
                runs.append((cur_kind, "".join(cur_chars)))
                cur_kind = None
                cur_chars = []
            continue
        if kind == cur_kind:
            cur_chars.append(ch)
        else:
            if cur_kind is not None:
                runs.append((cur_kind, "".join(cur_chars)))
            cur_kind = kind
            cur_chars = [ch]
    if cur_kind is not None:
        runs.append((cur_kind, "".join(cur_chars)))
    return runs


def _tokenize_chinese_run(run_text: str) -> list[ParsedToken]:
    pypinyin = _get_pypinyin()
    pinyins: list[str] | None = None
    if pypinyin is not None:
        try:
            res = pypinyin.lazy_pinyin(
                run_text,
                style=pypinyin.Style.NORMAL,
                v_to_u=False,
                errors=lambda seg: ["a" for _ in seg],
            )
            if len(res) == len(run_text):
                pinyins = res
        except Exception:
            pinyins = None

    tokens: list[ParsedToken] = []
    for idx, ch in enumerate(run_text):
        if pinyins is not None:
            raw_py = pinyins[idx].replace("ü", "u").replace("v", "u")
            align_tok = _normalize_mms_token(raw_py, fallback="a")
        else:
            # Deterministic pure-Python fallback inside `.venv`
            align_tok = "a"
        tokens.append(
            ParsedToken(surface=ch, align_token=align_tok, syllabic="single", lang="zh")
        )
    return tokens


def _tokenize_japanese_run(run_text: str) -> list[ParsedToken]:
    if all(_is_kana(ch) for ch in run_text):
        return [
            ParsedToken(
                surface=surf,
                align_token=_normalize_mms_token(rom, fallback="a"),
                syllabic="single",
                lang="ja",
            )
            for surf, rom in _split_kana_morae(run_text)
        ]

    # Mixed Han + Kana inside Japanese context
    kks = _get_pykakasi()
    if kks is not None:
        try:
            converted = kks.convert(run_text)
            tokens: list[ParsedToken] = []
            for item in converted:
                orig = str(item.get("orig", ""))
                hira = str(item.get("hira", "")) or str(item.get("kana", ""))
                if orig and all(_is_kana(c) for c in orig):
                    morae = _split_kana_morae(orig)
                else:
                    morae = _split_kana_morae(hira) if hira else []
                if not morae:
                    for ch in orig:
                        tokens.append(
                            ParsedToken(surface=ch, align_token="ka", syllabic="single", lang="ja")
                        )
                elif len(morae) == 1 and orig:
                    _, rom = morae[0]
                    tokens.append(
                        ParsedToken(
                            surface=orig,
                            align_token=_normalize_mms_token(rom, fallback="a"),
                            syllabic="single",
                            lang="ja",
                        )
                    )
                else:
                    for surf, rom in morae:
                        tokens.append(
                            ParsedToken(
                                surface=surf,
                                align_token=_normalize_mms_token(rom, fallback="a"),
                                syllabic="single",
                                lang="ja",
                            )
                        )
            if tokens:
                return tokens
        except Exception:
            pass

    # Deterministic fallback in `.venv` without pykakasi: split contiguous Kana vs Han
    tokens_fb: list[ParsedToken] = []
    kana_buf: list[str] = []
    for ch in run_text:
        if _is_kana(ch):
            kana_buf.append(ch)
        else:
            if kana_buf:
                for surf, rom in _split_kana_morae("".join(kana_buf)):
                    tokens_fb.append(
                        ParsedToken(
                            surface=surf,
                            align_token=_normalize_mms_token(rom, fallback="a"),
                            syllabic="single",
                            lang="ja",
                        )
                    )
                kana_buf.clear()
            tokens_fb.append(
                ParsedToken(surface=ch, align_token="ka", syllabic="single", lang="ja")
            )
    if kana_buf:
        for surf, rom in _split_kana_morae("".join(kana_buf)):
            tokens_fb.append(
                ParsedToken(
                    surface=surf,
                    align_token=_normalize_mms_token(rom, fallback="a"),
                    syllabic="single",
                    lang="ja",
                )
            )
    return tokens_fb


def _tokenize_korean_run(run_text: str) -> list[ParsedToken]:
    tokens: list[ParsedToken] = []
    for ch in run_text:
        rom = hangul_to_romaji(ch)
        tokens.append(
            ParsedToken(
                surface=ch,
                align_token=_normalize_mms_token(rom, fallback="a"),
                syllabic="single",
                lang="ko",
            )
        )
    return tokens


def _tokenize_english_word(word: str) -> list[ParsedToken]:
    clean_word = word.replace("’", "'").strip("'")
    if not clean_word:
        return []
    pyphen_dic = _get_pyphen()
    syllables: list[str]
    if pyphen_dic is not None:
        try:
            hyphenated = pyphen_dic.inserted(clean_word)
            parts = [p for p in hyphenated.split("-") if p]
            syllables = parts if parts else [clean_word]
        except Exception:
            syllables = [clean_word]
    else:
        syllables = [clean_word]

    if len(syllables) == 1:
        tok = _normalize_mms_token(syllables[0], fallback="a")
        return [ParsedToken(surface=clean_word, align_token=tok, syllabic="single", lang="en")]

    out: list[ParsedToken] = []
    last_idx = len(syllables) - 1
    for i, syl in enumerate(syllables):
        if i == 0:
            tag = "begin"
        elif i == last_idx:
            tag = "end"
        else:
            tag = "middle"
        out.append(
            ParsedToken(
                surface=syl,
                align_token=_normalize_mms_token(syl, fallback="a"),
                syllabic=tag,
                lang="en",
            )
        )
    return out


def tokenize_line_runs(line_text: str, language_hint: str = "auto") -> list[ParsedToken]:
    """Tokenize a single lyric line into script-aware `ParsedToken`s for `MMS_FA`."""
    if not line_text or not line_text.strip():
        return []
    hint = (language_hint or "auto").strip().lower()
    has_kana = any(_is_kana(ch) for ch in line_text)
    han_is_ja = (hint == "ja") or (hint == "auto" and has_kana)
    runs = _split_script_runs(line_text, han_is_ja=han_is_ja)
    if not runs:
        return []

    tokens: list[ParsedToken] = []
    for kind, run_text in runs:
        if kind == "en":
            tokens.extend(_tokenize_english_word(run_text))
        elif kind == "ko":
            tokens.extend(_tokenize_korean_run(run_text))
        elif kind in ("kana", "ja"):
            tokens.extend(_tokenize_japanese_run(run_text))
        elif kind == "han":
            tokens.extend(_tokenize_chinese_run(run_text))
    return tokens


# ---------------------------------------------------------------------------
# Bilingual Interleaved Lyrics Detection & Full Input Parser
# ---------------------------------------------------------------------------

VALID_BILINGUAL_MODES: frozenset[str] = frozenset({"auto", "none", "orig_first", "trans_first"})


def _dominant_line_script(text: str) -> str | None:
    """Classify a lyric line's dominant script: 'ko' | 'ja' | 'zh' | 'en' | None."""
    n_ko = 0
    n_kana = 0
    n_han = 0
    n_en = 0
    for ch in text:
        if _is_hangul(ch):
            n_ko += 1
        elif _is_kana(ch):
            n_kana += 1
        elif _is_han(ch):
            n_han += 1
        elif ("a" <= ch <= "z") or ("A" <= ch <= "Z"):
            n_en += 1
    total = n_ko + n_kana + n_han + n_en
    if total == 0:
        return None
    if n_kana > 0 and (n_kana + n_han) >= max(n_ko, n_en):
        return "ja"
    if n_ko > 0 and n_ko >= max(n_han, n_en):
        return "ko"
    if n_han > 0 and n_han >= n_en:
        return "zh"
    return "en"


def _extract_non_structural_lines(raw_text: str) -> list[tuple[str, float | None]]:
    """Return `(clean_text, lrc_start_s)` for lyric lines (skipping headers/meta/repeats)."""
    out: list[tuple[str, float | None]] = []
    for raw_ln in raw_text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        s = raw_ln.strip()
        if not s:
            continue
        if _LRC_META_RE.match(s):
            continue
        if _SECTION_HEADER_RE.match(s):
            continue
        if _STANDALONE_REPEAT_RE.match(s):
            continue
        if _REPEAT_DIRECTIVE_RE.match(s):
            continue
        clean, ts = _strip_lrc_timestamps(s)
        if not clean:
            continue
        out.append((clean, ts))
    return out


def detect_bilingual_mode(raw_text: str) -> str:
    """Detect whether lyrics alternate original/translation lines.

    Returns `'none'`, `'orig_first'`, or `'trans_first'`.
    """
    lines = _extract_non_structural_lines(raw_text)
    n_pairs = len(lines) // 2
    if n_pairs < 2:
        return "none"

    pairs = [(lines[2 * i], lines[2 * i + 1]) for i in range(n_pairs)]

    # Fast check: LRC duplicate timestamps on consecutive lines -> orig_first
    same_ts_pairs = sum(
        1
        for (_, ts_a), (_, ts_b) in pairs
        if ts_a is not None and ts_b is not None and abs(ts_a - ts_b) <= 0.05
    )
    lrc_pairs = sum(
        1 for (_, ts_a), (_, ts_b) in pairs if ts_a is not None and ts_b is not None
    )
    if lrc_pairs >= 2 and (same_ts_pairs / lrc_pairs) >= 0.60:
        return "orig_first"

    scripts_a = [_dominant_line_script(a[0]) for a, _ in pairs]
    scripts_b = [_dominant_line_script(b[0]) for _, b in pairs]
    valid_pairs = [
        (sa, sb) for sa, sb in zip(scripts_a, scripts_b) if sa is not None and sb is not None
    ]
    if len(valid_pairs) < 2:
        return "none"

    diff_count = sum(1 for sa, sb in valid_pairs if sa != sb)
    if (diff_count / len(valid_pairs)) < 0.75:
        return "none"

    # One side must be strongly consistent (single translation script)
    def _consistency(seq: list[str]) -> tuple[str, float]:
        counts: dict[str, int] = {}
        for x in seq:
            counts[x] = counts.get(x, 0) + 1
        top_lang, top_n = max(counts.items(), key=lambda kv: kv[1])
        return top_lang, top_n / len(seq)

    top_a, cons_a = _consistency([sa for sa, _ in valid_pairs])
    top_b, cons_b = _consistency([sb for _, sb in valid_pairs])
    if max(cons_a, cons_b) < 0.75:
        return "none"

    # For bilingual pairs involving English vs CJK/Korean:
    # - Korean / Japanese paired with Chinese -> Chinese is the translation
    # - English paired with Chinese -> English is usually original, Chinese is translation
    if top_a == "zh" and top_b in {"en", "ko", "ja"} and cons_b >= 0.75:
        return "trans_first"
    return "orig_first"


def _split_double_blank_sections(raw_text: str) -> list[str]:
    norm = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    return [chunk for chunk in re.split(r"\n(?:[ \t]*\n){2,}", norm) if chunk.strip()]


def parse_lyrics_input(
    raw_text: str,
    source_format: str = "paste",
    language_hint: str = "auto",
    bilingual_mode: str = "auto",
) -> list[ParsedStanza]:
    """Parse pasted text, `.txt`, or `.lrc` into structured `ParsedStanza` objects.

    Supports `bilingual_mode`: `"auto" | "none" | "orig_first" | "trans_first"`.
    When bilingual, only the original line is tokenized for alignment while the
    translation is stored on `ParsedLine.translation`.
    """
    if not raw_text or not raw_text.strip():
        return []

    req_bi = (bilingual_mode or "auto").strip().lower()
    if req_bi not in VALID_BILINGUAL_MODES:
        raise ValueError(
            f"Unsupported bilingual_mode {bilingual_mode!r}; expected one of {sorted(VALID_BILINGUAL_MODES)}"
        )
    effective_bi = detect_bilingual_mode(raw_text) if req_bi == "auto" else req_bi

    strip_meta = True  # Always safely strip [ar:] / [ti:] / [al:] / [by:] / [offset:]
    blocks, had_blank_or_header = _expand_stanzas_structured(
        raw_text,
        strip_lrc_meta=strip_meta,
    )

    if effective_bi in {"orig_first", "trans_first"}:
        # Pair lines inside each block into (orig_text, orig_ts, trans_text)
        has_explicit_headers = any(bool(lbl) for lbl, _, _ in blocks)
        paired_blocks: list[tuple[str, list[tuple[str, float | None, str | None]], bool]] = []
        for label, raw_lines, is_rep in blocks:
            clean_items: list[tuple[str, float | None]] = []
            for rl in raw_lines:
                c_txt, ts = _strip_lrc_timestamps(rl)
                if c_txt:
                    clean_items.append((c_txt, ts))
            paired: list[tuple[str, float | None, str | None]] = []
            for i in range(0, len(clean_items), 2):
                if i + 1 < len(clean_items):
                    a_txt, a_ts = clean_items[i]
                    b_txt, b_ts = clean_items[i + 1]
                    if effective_bi == "orig_first":
                        paired.append((a_txt, a_ts if a_ts is not None else b_ts, b_txt))
                    else:
                        paired.append((b_txt, b_ts if b_ts is not None else a_ts, a_txt))
                else:
                    solo_txt, solo_ts = clean_items[i]
                    paired.append((solo_txt, solo_ts, None))
            if paired:
                paired_blocks.append((label, paired, is_rep))

        # Handle blank-line-between-every-pair formatting (e.g. Korean+Chinese pasted lyrics)
        one_line_blocks = sum(1 for _, pls, _ in paired_blocks if len(pls) <= 1)
        if not has_explicit_headers and len(paired_blocks) >= 2 and (one_line_blocks / len(paired_blocks)) >= 0.8:
            # First try double blank lines if present
            dbl_chunks = _split_double_blank_sections(raw_text)
            if len(dbl_chunks) >= 2:
                regrouped: list[tuple[str, list[tuple[str, float | None, str | None]], bool]] = []
                for chunk in dbl_chunks:
                    c_items = _extract_non_structural_lines(chunk)
                    c_paired: list[tuple[str, float | None, str | None]] = []
                    for i in range(0, len(c_items), 2):
                        if i + 1 < len(c_items):
                            a_txt, a_ts = c_items[i]
                            b_txt, b_ts = c_items[i + 1]
                            if effective_bi == "orig_first":
                                c_paired.append((a_txt, a_ts if a_ts is not None else b_ts, b_txt))
                            else:
                                c_paired.append((b_txt, b_ts if b_ts is not None else a_ts, a_txt))
                        else:
                            c_paired.append((c_items[i][0], c_items[i][1], None))
                    if c_paired:
                        regrouped.append(("", c_paired, False))
                if regrouped:
                    paired_blocks = regrouped
            else:
                flat = [p for _, pls, _ in paired_blocks for p in pls]
                paired_blocks = [
                    ("", flat[i : i + 4], False) for i in range(0, len(flat), 4)
                ]
        elif not had_blank_or_header and len(paired_blocks) == 1 and not paired_blocks[0][0]:
            flat = paired_blocks[0][1]
            paired_blocks = [
                ("", flat[i : i + 4], False) for i in range(0, len(flat), 4)
            ]

        stanzas_bi: list[ParsedStanza] = []
        for label, paired_lines, is_rep in paired_blocks:
            parsed_lines_bi: list[ParsedLine] = []
            stanza_lrc_start: float | None = None
            for orig_txt, ts, trans_txt in paired_lines:
                if ts is not None and stanza_lrc_start is None:
                    stanza_lrc_start = ts
                tokens = tokenize_line_runs(orig_txt, language_hint=language_hint)
                parsed_lines_bi.append(
                    ParsedLine(text=orig_txt, tokens=tokens, lrc_start_s=ts, translation=trans_txt)
                )
            if not parsed_lines_bi:
                continue
            idx = len(stanzas_bi)
            stanzas_bi.append(
                ParsedStanza(
                    source_idx=idx,
                    label=label if label else f"Stanza {idx + 1}",
                    lines=parsed_lines_bi,
                    lrc_start_s=stanza_lrc_start,
                    explicit_repeat=is_rep,
                )
            )
        return stanzas_bi

    # Monolingual path
    if not had_blank_or_header and len(blocks) == 1 and not blocks[0][0]:
        _, all_lines, _ = blocks[0]
        blocks = [
            ("", all_lines[i : i + 4], False)
            for i in range(0, len(all_lines), 4)
        ]

    stanzas: list[ParsedStanza] = []
    for label, raw_lines, is_rep in blocks:
        parsed_lines: list[ParsedLine] = []
        stanza_lrc_start: float | None = None
        for raw_line in raw_lines:
            clean_text, ts = _strip_lrc_timestamps(raw_line)
            if not clean_text:
                continue
            if ts is not None and stanza_lrc_start is None:
                stanza_lrc_start = ts
            tokens = tokenize_line_runs(clean_text, language_hint=language_hint)
            parsed_lines.append(
                ParsedLine(text=clean_text, tokens=tokens, lrc_start_s=ts)
            )
        if not parsed_lines:
            continue
        idx = len(stanzas)
        stanza_label = label if label else f"Stanza {idx + 1}"
        stanzas.append(
            ParsedStanza(
                source_idx=idx,
                label=stanza_label,
                lines=parsed_lines,
                lrc_start_s=stanza_lrc_start,
                explicit_repeat=is_rep,
            )
        )
    return stanzas
