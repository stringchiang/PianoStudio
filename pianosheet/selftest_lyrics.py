"""Self-tests for PianoSheet multilingual lyrics alignment pipeline."""
from __future__ import annotations

import importlib.util
import sys

import numpy as np

from pianosheet.common import MeasureInfo, ScoreNote
from pianosheet.lyrics_dp import (
    align_syllables_to_notes_dp,
    build_cue_phrases,
    discover_stanzas_semi_markov,
    stitch_chunk_emissions,
)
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


def _test_3_chunk_stitching_continuity() -> str:
    # 50 Hz emissions, 30 s = 1500 frames per chunk, 5 s = 250 frames overlap (125 per inner edge)
    overlap = 250
    step = 1500 - overlap  # 1250
    chunks = []
    specs = [(0, 1500), (step, step + 1500), (2 * step, 2 * step + 1000)]
    for start_f, end_f in specs:
        arr = np.zeros((end_f - start_f, 29), dtype=np.float32)
        arr[:, 0] = np.arange(start_f, end_f, dtype=np.float32)
        arr[:, 1] = np.arange(start_f, end_f, dtype=np.float32) * 0.5
        chunks.append(arr)

    stitched = stitch_chunk_emissions(chunks, overlap_frames=overlap)
    expected_total = 2 * step + 1000  # 3500 frames
    assert stitched.shape == (expected_total, 29), f"Expected ({expected_total}, 29), got {stitched.shape}"
    expected_seq = np.arange(expected_total, dtype=np.float32)
    assert np.array_equal(stitched[:, 0], expected_seq), "Boundary gap or duplicate frame detected"
    assert np.array_equal(stitched[:, 1], expected_seq * 0.5), "Channel mismatch after stitch"

    single = stitch_chunk_emissions([chunks[0]], overlap_frames=overlap)
    assert single.shape == chunks[0].shape and np.array_equal(single, chunks[0])
    return f"3-chunk stitch shape={stitched.shape}, exact contiguous frames 0..{expected_total - 1}"


def _test_4_semi_markov_repeat_and_glued_segments() -> str:
    # Input stanzas: 0=Verse, 1=Pre-Chorus, 2=Chorus (listed once), 3=Bridge
    # Audio segments (10):
    #  0: Verse (glued directly before Pre-Chorus)
    #  1: Pre-Chorus
    #  2: Chorus part 1 (>2s breath pause splits Chorus)
    #  3: Chorus part 2
    #  4: Verse (repeat)
    #  5: Chorus (2nd, omitted in input)
    #  6: Bridge
    #  7: Chorus (3rd, omitted in input)
    #  8..9: Ad-lib tail ("oh yeah...")
    scores = np.array(
        [
            [0.88, 0.12, 0.08, 0.05],  # 0: Verse
            [0.10, 0.86, 0.12, 0.06],  # 1: Pre-Chorus (glued after Verse)
            [0.08, 0.10, 0.72, 0.06],  # 2: Chorus part 1
            [0.09, 0.11, 0.75, 0.05],  # 3: Chorus part 2
            [0.87, 0.09, 0.10, 0.07],  # 4: Verse repeat
            [0.06, 0.10, 0.90, 0.08],  # 5: Chorus 2nd
            [0.07, 0.08, 0.09, 0.89],  # 6: Bridge
            [0.05, 0.09, 0.91, 0.07],  # 7: Chorus 3rd
            [0.10, 0.11, 0.12, 0.09],  # 8: Ad-lib 1
            [0.08, 0.09, 0.10, 0.11],  # 9: Ad-lib 2
        ],
        dtype=np.float32,
    )
    spans = discover_stanzas_semi_markov(scores, n_stanzas=4)
    expected = [
        (0, 0, 1, False, False),   # Verse
        (1, 1, 2, False, False),   # Pre-Chorus (glued)
        (2, 2, 4, False, False),   # Chorus 1st (merged 2 segments)
        (0, 4, 5, True, False),    # Verse repeat
        (2, 5, 6, True, False),    # Chorus 2nd (auto repeat)
        (3, 6, 7, False, False),   # Bridge
        (2, 7, 8, True, False),    # Chorus 3rd (auto repeat)
        (None, 8, 10, False, True),  # Ad-lib tail (unmatched)
    ]
    got = [
        (sp["stanza_idx"], sp["seg_start"], sp["seg_end"], sp["is_auto_repeat"], sp["is_unmatched"])
        for sp in spans
    ]
    assert got == expected, f"Expected {expected}, got {got}"

    # Verify locked_spans pins exact (seg_start, seg_end, stanza_idx) assignments
    locked = [(2, 4, 2), (4, 5, 1)]
    locked_out = discover_stanzas_semi_markov(scores, n_stanzas=4, locked_spans=locked)
    locked_pairs = {(sp["seg_start"], sp["seg_end"], sp["stanza_idx"]) for sp in locked_out}
    for req in locked:
        assert req in locked_pairs, f"Locked span {req} not honored in {locked_out}"

    return "glued V+PC, split Chorus [2,4), 3x Chorus repeats, ad-lib UNMATCHED, locked_spans PASS"


def _test_5_monotonic_note_dp_melisma_and_overflow() -> str:
    # 4 measures of 4/4 at 120 BPM (2.0 s/measure, 16 slots/measure)
    measures = [
        MeasureInfo(
            index=i,
            start_s=i * 2.0,
            end_s=(i + 1) * 2.0,
            slot_start=i * 16,
            slot_end=(i + 1) * 16,
            leading_rest_slots=0,
            trailing_rest_slots=0,
            meter_num=4,
            meter_den=4,
        )
        for i in range(4)
    ]
    vocal_notes = [
        # Measure 0: 1-to-1, 2-note melisma, 1-to-1
        ScoreNote(slot_on=0, slot_off=4, midi=60, staff="Vocal"),
        ScoreNote(slot_on=4, slot_off=8, midi=62, staff="Vocal"),
        ScoreNote(slot_on=8, slot_off=12, midi=64, staff="Vocal"),
        ScoreNote(slot_on=12, slot_off=16, midi=62, staff="Vocal"),
        # Measure 1: 2 notes for 3 syllables (overflow)
        ScoreNote(slot_on=16, slot_off=24, midi=65, staff="Vocal"),
        ScoreNote(slot_on=24, slot_off=32, midi=64, staff="Vocal"),
        # Measure 2: subsequent 2-note phrase (must remain clean & unshifted)
        ScoreNote(slot_on=32, slot_off=40, midi=67, staff="Vocal"),
        ScoreNote(slot_on=40, slot_off=48, midi=69, staff="Vocal"),
    ]
    syllables = [
        {"id": "sy_0", "line_id": "ln_0", "text": "La", "syllabic": "single", "lang": "en", "start_s": 0.02, "end_s": 0.48, "confidence": 0.95},
        {"id": "sy_1", "line_id": "ln_0", "text": "ah", "syllabic": "single", "lang": "en", "start_s": 0.50, "end_s": 1.48, "confidence": 0.94},
        {"id": "sy_2", "line_id": "ln_0", "text": "now", "syllabic": "single", "lang": "en", "start_s": 1.50, "end_s": 1.95, "confidence": 0.96},
        # Phrase 1 (overflow: 3 syllables for 2 notes)
        {"id": "sy_3", "line_id": "ln_1", "text": "one", "syllabic": "single", "lang": "en", "start_s": 2.00, "end_s": 2.30, "confidence": 0.95},
        {"id": "sy_4", "line_id": "ln_1", "text": "two", "syllabic": "single", "lang": "en", "start_s": 2.32, "end_s": 2.65, "confidence": 0.95},
        {"id": "sy_5", "line_id": "ln_1", "text": "three", "syllabic": "single", "lang": "en", "start_s": 2.68, "end_s": 3.95, "confidence": 0.95},
        # Phrase 2 (subsequent phrase)
        {"id": "sy_6", "line_id": "ln_2", "text": "stay", "syllabic": "single", "lang": "en", "start_s": 4.00, "end_s": 4.95, "confidence": 0.96},
        {"id": "sy_7", "line_id": "ln_2", "text": "here", "syllabic": "single", "lang": "en", "start_s": 5.00, "end_s": 5.95, "confidence": 0.97},
    ]

    aligned = align_syllables_to_notes_dp(syllables, vocal_notes, measures)
    assert len(aligned) == len(syllables)
    for item in aligned:
        for forbidden in ("extend_to_slot", "beat_slot", "note_index"):
            assert forbidden not in item, f"Forbidden field {forbidden} in {item}"
        for req_key in ("measure_index", "slot_on", "wn_start", "wn_end", "extend", "confidence"):
            assert req_key in item, f"Missing {req_key} in {item}"
        assert isinstance(item["extend"], bool), item

    # Measure 0: sy_0 -> 0, sy_1 -> 4 with extend=True (melisma across notes 1 & 2), sy_2 -> 12
    assert aligned[0]["measure_index"] == 0 and aligned[0]["slot_on"] == 0 and aligned[0]["extend"] is False, aligned[0]
    assert aligned[1]["measure_index"] == 0 and aligned[1]["slot_on"] == 4 and aligned[1]["extend"] is True, aligned[1]
    assert abs(aligned[1]["wn_start"] - 0.25) < 1e-6 and abs(aligned[1]["wn_end"] - 0.75) < 1e-6, aligned[1]
    assert aligned[2]["measure_index"] == 0 and aligned[2]["slot_on"] == 12 and aligned[2]["extend"] is False, aligned[2]

    # Measure 1: overflow flagged with reduced confidence (< 0.70)
    overflow_confs = [aligned[k]["confidence"] for k in (3, 4, 5)]
    assert any(c < 0.70 for c in overflow_confs), f"Expected overflow confidence < 0.70, got {overflow_confs}"

    # Measure 2: subsequent phrase unaffected (no cascading shift)
    assert aligned[6]["measure_index"] == 2 and aligned[6]["slot_on"] == 32 and aligned[6]["confidence"] >= 0.90, aligned[6]
    assert aligned[7]["measure_index"] == 2 and aligned[7]["slot_on"] == 40 and aligned[7]["confidence"] >= 0.90, aligned[7]

    # Cue phrases check
    lines = [
        {"id": "ln_0", "text": "La ah now", "syllable_ids": ["sy_0", "sy_1", "sy_2"]},
        {"id": "ln_1", "text": "one two three", "syllable_ids": ["sy_3", "sy_4", "sy_5"]},
        {"id": "ln_2", "text": "stay here", "syllable_ids": ["sy_6", "sy_7"]},
    ]
    cues = build_cue_phrases(lines, aligned)
    assert len(cues) == 3, cues
    assert cues[0] == {
        "line_id": "ln_0",
        "measure_index": 0,
        "slot_on": 0,
        "start_s": 0.02,
        "end_s": 1.95,
        "text": "La ah now",
    }, cues[0]
    assert cues[2]["measure_index"] == 2 and cues[2]["slot_on"] == 32, cues[2]

    # Edge cases: empty syllables, empty vocal_notes (Track-A fallback), final-syllable melisma
    assert align_syllables_to_notes_dp([], vocal_notes, measures) == []
    no_notes = align_syllables_to_notes_dp(syllables[:1], [], measures)
    assert no_notes[0]["measure_index"] == 0 and no_notes[0]["slot_on"] == 0 and no_notes[0]["extend"] is False

    tail_notes = [
        ScoreNote(slot_on=0, slot_off=4, midi=60, staff="Vocal"),
        ScoreNote(slot_on=4, slot_off=8, midi=62, staff="Vocal"),
    ]
    tail_syl = [{"id": "sy_tail", "line_id": "ln_t", "text": "oh", "start_s": 0.0, "end_s": 0.98, "confidence": 0.9}]
    tail_aligned = align_syllables_to_notes_dp(tail_syl, tail_notes, measures[:1])
    assert tail_aligned[0]["extend"] is True and abs(tail_aligned[0]["wn_end"] - 0.5) < 1e-6, tail_aligned[0]

    assert stitch_chunk_emissions([], overlap_frames=250).shape == (0, 0)
    assert discover_stanzas_semi_markov(np.zeros((0, 2)), n_stanzas=2) == []

    return "1-to-1 onset, melisma extend=True, 3-for-2 overflow isolation, cue_phrases PASS"


def run_self_test() -> int:
    tests = [
        ("1 Parser LRC & explicit repeats", _test_1_parser_lrc_and_repeats),
        ("2 Multilingual script-run tokenizer", _test_2_multilingual_script_runs),
        ("3 Chunk stitching continuity", _test_3_chunk_stitching_continuity),
        ("4 Semi-Markov repeat & glued segments", _test_4_semi_markov_repeat_and_glued_segments),
        ("5 Monotonic note DP melisma & overflow", _test_5_monotonic_note_dp_melisma_and_overflow),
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
