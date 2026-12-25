"""Self-tests for PianoSheet multilingual lyrics alignment pipeline."""
from __future__ import annotations

import importlib.util
import sys

from pianosheet.lyrics_parse import (
    MMS_FA_LABELS,
    expand_explicit_repeats,
    hangul_to_romaji,
    parse_lyrics_input,
    tokenize_line_runs,
)


def _has_pkg(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def _test_1_parser_lrc_and_repeats() -> str:
    # 1. LRC metadata stripping + timestamp parsing + 4-line fallback on blank-line-free LRC
    lrc_text = "\n".join(
        [
            "[ar:Test Artist]",
            "[ti:Test Song]",
            "[al:Test Album]",
            "[by:Tester]",
            "[offset:0]",
            "[00:05.25]First line",
            "[00:10.00]Second line",
            "[00:15.50]Third line",
            "[00:20.00]Fourth line",
            "[01:12.50]Fifth line ×2",
        ]
    )
    lrc_stanzas = parse_lyrics_input(lrc_text, source_format="lrc")
    assert len(lrc_stanzas) == 2, f"Expected 2 chunks (4+2 lines), got {len(lrc_stanzas)}: {lrc_stanzas}"
    all_lines = [ln for st in lrc_stanzas for ln in st.lines]
    # Metadata tags must be stripped, and Fifth line x2 duplicated -> 4 + 2 = 6 lines
    assert len(all_lines) == 6, f"Expected 6 lines after x2, got {len(all_lines)}: {[l.text for l in all_lines]}"
    for ln in all_lines:
        assert "[ar:" not in ln.text and "[ti:" not in ln.text, ln.text
    assert all_lines[0].lrc_start_s == 5.25, all_lines[0]
    assert lrc_stanzas[0].lrc_start_s == 5.25, lrc_stanzas[0]
    assert abs(all_lines[4].lrc_start_s - 72.5) < 1e-6, all_lines[4]
    assert all_lines[4].text == "Fifth line" and all_lines[5].text == "Fifth line", all_lines[4:6]

    # 2. Trailing x2 / ×2 line & stanza duplication + [Chorus] back-reference & (Repeat Chorus)
    paste_text = "\n".join(
        [
            "[Verse 1]",
            "Line A",
            "Line B x2",
            "",
            "[Chorus]",
            "Hold me close",
            "Never let go",
            "",
            "[B]",
            "Bridge line",
            "",
            "[Chorus]",
            "",
            "(Repeat Chorus)",
            "",
            "[副歌]",
            "副歌第一句",
            "",
            "(重複副歌)",
        ]
    )
    expanded = expand_explicit_repeats(paste_text)
    assert expanded.count("Line B") == 2, expanded
    assert expanded.count("Hold me close") == 3, expanded
    assert expanded.count("副歌第一句") == 2, expanded

    stanzas = parse_lyrics_input(paste_text, source_format="paste")
    # Verse 1, Chorus (orig), B, Chorus (back-ref), Chorus (Repeat Chorus), 副歌 (orig), 副歌 (重複副歌)
    assert len(stanzas) == 7, [(s.label, len(s.lines), s.explicit_repeat) for s in stanzas]
    assert stanzas[0].label == "Verse 1" and len(stanzas[0].lines) == 3
    assert [ln.text for ln in stanzas[0].lines] == ["Line A", "Line B", "Line B"]
    assert stanzas[0].explicit_repeat is False

    assert stanzas[1].label == "Chorus" and stanzas[1].explicit_repeat is False
    assert [ln.text for ln in stanzas[1].lines] == ["Hold me close", "Never let go"]

    assert stanzas[2].label == "B" and stanzas[2].explicit_repeat is False

    assert stanzas[3].label == "Chorus" and stanzas[3].explicit_repeat is True
    assert [ln.text for ln in stanzas[3].lines] == ["Hold me close", "Never let go"]

    assert stanzas[4].label == "Chorus" and stanzas[4].explicit_repeat is True
    assert [ln.text for ln in stanzas[4].lines] == ["Hold me close", "Never let go"]

    assert stanzas[5].label == "副歌" and stanzas[5].explicit_repeat is False
    assert stanzas[6].label == "副歌" and stanzas[6].explicit_repeat is True
    assert [ln.text for ln in stanzas[6].lines] == ["副歌第一句"]

    # 3. Stanza-level x2 on header & standalone marker + blank-line-free 10-line fallback
    stanza_rep = "[A]\nAlpha\nBeta\n×2"
    st_rep_parsed = parse_lyrics_input(stanza_rep)
    assert len(st_rep_parsed) == 2, st_rep_parsed
    assert st_rep_parsed[0].explicit_repeat is False and st_rep_parsed[1].explicit_repeat is True
    assert [ln.text for ln in st_rep_parsed[1].lines] == ["Alpha", "Beta"]

    plain_10 = "\n".join(f"Plain line {i}" for i in range(10))
    chunks = parse_lyrics_input(plain_10)
    assert [len(c.lines) for c in chunks] == [4, 4, 2], [len(c.lines) for c in chunks]
    assert [c.source_idx for c in chunks] == [0, 1, 2]

    # Guard: word ending in 'x2' without delimiter (e.g. "fox2") is NOT treated as repeat
    assert expand_explicit_repeats("fox2") == "fox2"
    return "LRC metadata/timestamps, ×2/x2, [Chorus]/(Repeat Chorus)/[副歌], 4-line fallback PASS"


def _test_2_multilingual_script_runs() -> str:
    expected_labels = (
        "-", "a", "i", "e", "n", "o", "u", "t", "s", "r",
        "m", "k", "l", "d", "g", "h", "y", "b", "p", "w",
        "c", "v", "j", "z", "f", "'", "q", "x", "*",
    )
    assert MMS_FA_LABELS == expected_labels and len(MMS_FA_LABELS) == 29
    label_set = set(MMS_FA_LABELS)
    valid_syllabic = {"single", "begin", "middle", "end"}

    mixed_line = "I'll be waiting 等你回來 世界 사랑해 baby"
    tokens = tokenize_line_runs(mixed_line, language_hint="auto")
    assert len(tokens) >= 13, tokens
    for tok in tokens:
        assert tok.surface.strip() != "", tok
        assert tok.align_token != "", tok
        assert set(tok.align_token).issubset(label_set), f"Invalid chars in {tok}"
        assert tok.syllabic in valid_syllabic, tok
        assert tok.lang in {"zh", "ja", "ko", "en"}, tok

    en_tokens = [t for t in tokens if t.lang == "en"]
    zh_tokens = [t for t in tokens if t.lang == "zh"]
    ko_tokens = [t for t in tokens if t.lang == "ko"]
    assert "".join(t.surface for t in zh_tokens) == "等你回來世界", zh_tokens
    assert [t.surface for t in ko_tokens] == ["사", "랑", "해"], ko_tokens
    assert [hangul_to_romaji(c) for c in "사랑해"] == ["sa", "rang", "hae"]
    assert [t.align_token for t in ko_tokens] == ["sa", "rang", "hae"], ko_tokens
    assert en_tokens[0].surface == "I'll" and en_tokens[0].syllabic == "single"
    assert en_tokens[-1].lang == "en"

    # Simplified Chinese check
    zh_simp = tokenize_line_runs("等你回来", language_hint="zh")
    assert [t.surface for t in zh_simp] == ["等", "你", "回", "来"]
    assert all(t.lang == "zh" and t.align_token and set(t.align_token).issubset(label_set) for t in zh_simp)

    # Japanese Kanji + Kana (explicit hint and auto-detected via Kana)
    for hint in ("ja", "auto"):
        ja_tokens = tokenize_line_runs("世界を見る", language_hint=hint)
        assert ja_tokens and all(t.lang == "ja" for t in ja_tokens), ja_tokens
        for tok in ja_tokens:
            assert tok.align_token and set(tok.align_token).issubset(label_set), tok
        if _has_pkg("pykakasi"):
            assert [t.surface for t in ja_tokens[:3]] == ["せ", "か", "い"], ja_tokens
            assert [t.align_token for t in ja_tokens[:3]] == ["se", "ka", "i"], ja_tokens
        assert ja_tokens[-1].surface == "る" and ja_tokens[-1].align_token == "ru"

    # Kana mora edge cases: small ょ stays attached; っ and ー handled cleanly
    kana_edge = tokenize_line_runs("きょう やって コーヒー", language_hint="ja")
    assert [t.surface for t in kana_edge[:2]] == ["きょ", "う"], kana_edge
    assert [t.align_token for t in kana_edge[:2]] == ["kyo", "u"], kana_edge
    assert [t.surface for t in kana_edge[2:4]] == ["や", "って"], kana_edge
    assert [t.align_token for t in kana_edge[2:4]] == ["ya", "tte"], kana_edge
    assert [t.surface for t in kana_edge[4:]] == ["コ", "ー", "ヒ", "ー"], kana_edge
    assert [t.align_token for t in kana_edge[4:]] == ["ko", "o", "hi", "i"], kana_edge
    assert all(t.align_token and set(t.align_token).issubset(label_set) for t in kana_edge), kana_edge

    # Hangul double consonants / batchim + Latin diacritics
    assert [hangul_to_romaji(c) for c in "꽃안녕"] == ["kkot", "an", "nyeong"]
    cafe = tokenize_line_runs("café", language_hint="en")
    assert len(cafe) == 1 and cafe[0].align_token == "cafe", cafe

    # Punctuation-only / empty safety
    assert tokenize_line_runs("  ... ，。！？ ♪  ") == []

    # Pyphen English multi-syllable check when available
    if _has_pkg("pyphen"):
        wait_toks = tokenize_line_runs("waiting", language_hint="en")
        assert len(wait_toks) >= 2
        assert wait_toks[0].syllabic == "begin" and wait_toks[-1].syllabic == "end"

    return (
        f"MMS_FA 29 labels + mixed line ({len(tokens)} tokens) + JA/KO/ZH/EN "
        f"(pypinyin={_has_pkg('pypinyin')}, pykakasi={_has_pkg('pykakasi')}, pyphen={_has_pkg('pyphen')})"
    )


def run_self_test() -> int:
    tests = [
        ("1 Parser LRC & explicit repeats", _test_1_parser_lrc_and_repeats),
        ("2 Multilingual script-run tokenizer", _test_2_multilingual_script_runs),
    ]
    passed = 0
    for name, fn in tests:
        try:
            detail = fn()
            passed += 1
            print(f"  [PASS] {name}: {detail}")
        except Exception as exc:
            print(f"  [FAIL] {name}: {type(exc).__name__}: {exc}")
    print(f"\nself-test: {passed}/{len(tests)} passed")
    return 0 if passed == len(tests) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(run_self_test())
