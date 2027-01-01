"""Self-tests for PianoSheet multilingual lyrics alignment pipeline."""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

from pianosheet.common import MeasureInfo, PianoSheetError, ScoreNote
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


def _test_6_orchestrator_mock_worker_and_lock_merge() -> str:
    from pianosheet.lyrics_align import (
        align_song_lyrics,
        load_lyrics,
        lyrics_path,
        recompute_cue_phrases,
        save_lyrics_atomic,
    )

    with tempfile.TemporaryDirectory(prefix="ps_lyrics_test_") as tmp_str:
        results_root = Path(tmp_str)

        # --- Track B fixture ---
        tb_id = "song_tb"
        ss2_dir = results_root / "v2-track-b" / tb_id / "ss2"
        ss2_dir.mkdir(parents=True, exist_ok=True)
        tb_stems = results_root / "v2-track-b" / tb_id / "stems"
        tb_stems.mkdir(parents=True, exist_ok=True)
        (tb_stems / "vocals.mp3").write_bytes(b"ID3DUMMY")

        events = {
            "events": [
                {
                    "time": 0.0,
                    "values": {
                        "meter": "4/4",
                        "key": "C major",
                        "melody": [
                            {"end_time": 0.5, "pitch": 60, "track": 0},
                            {"end_time": 1.0, "pitch": 62, "track": 0},
                        ],
                    },
                },
                {
                    "time": 0.5,
                    "values": {
                        "melody": [
                            {"end_time": 1.0, "pitch": 62, "track": 0},
                        ]
                    },
                },
                {
                    "time": 2.0,
                    "values": {
                        "melody": [
                            {"end_time": 2.5, "pitch": 64, "track": 0},
                        ]
                    },
                },
                {
                    "time": 2.5,
                    "values": {
                        "melody": [
                            {"end_time": 3.0, "pitch": 65, "track": 0},
                        ]
                    },
                },
            ]
        }
        playback = {
            "measures": [
                {"index": 0, "start": 0.0, "end": 2.0, "score_start": 0.0, "score_end": 1.0},
                {"index": 1, "start": 2.0, "end": 4.0, "score_start": 1.0, "score_end": 2.0},
            ]
        }
        (ss2_dir / "events.json").write_text(json.dumps(events), encoding="utf-8")
        (ss2_dir / "playback.json").write_text(json.dumps(playback), encoding="utf-8")

        raw_lyrics = "[Verse]\nHello world\n\n[Chorus]\nStay here"

        def _make_mock_worker(shift_s: float = 0.0):
            def _worker(request_payload: dict) -> dict:
                assert Path(request_payload["vocals_path"]).is_file()
                stanzas_req = request_payload["stanzas"]
                spans = []
                aligned_syls = []
                t = 0.05 + shift_s
                for st_idx, st in enumerate(stanzas_req):
                    st_start = t
                    for ln in st["lines"]:
                        for tok in ln["tokens"]:
                            aligned_syls.append(
                                {
                                    "stanza_idx": st_idx,
                                    "line_id": ln["id"],
                                    "text": tok["surface"],
                                    "align_token": tok["align_token"],
                                    "syllabic": tok["syllabic"],
                                    "lang": tok["lang"],
                                    "start_s": round(t, 4),
                                    "end_s": round(t + 0.4, 4),
                                    "confidence": 0.92,
                                }
                            )
                            t += 0.5
                    spans.append(
                        {
                            "stanza_idx": st_idx,
                            "seg_start": st_idx,
                            "seg_end": st_idx + 1,
                            "start_s": round(st_start, 4),
                            "end_s": round(t - 0.1, 4),
                            "score": 0.9,
                            "is_auto_repeat": False,
                            "is_unmatched": False,
                        }
                    )
                    t += 1.0
                return {
                    "device_used": "cpu",
                    "spans": spans,
                    "syllables": aligned_syls,
                }

            return _worker

        # 1. Missing .venv-lyrics raises actionable PianoSheetError
        import pianosheet.lyrics_align as la_mod
        orig_venv = la_mod.LYRICS_VENV_PYTHON
        la_mod.LYRICS_VENV_PYTHON = results_root / "nonexistent-venv" / "python.exe"
        try:
            align_song_lyrics(tb_id, raw_lyrics, results_root, worker_cmd_override=None)
            raise AssertionError("Expected PianoSheetError when .venv-lyrics is missing")
        except PianoSheetError as exc:
            assert "tools/setup_lyrics_venv.ps1" in str(exc), f"Unexpected message: {exc}"
        finally:
            la_mod.LYRICS_VENV_PYTHON = orig_venv

        # 2. First Track-B alignment -> version=1, revision=1
        out1 = align_song_lyrics(
            tb_id,
            raw_lyrics,
            results_root,
            worker_cmd_override=_make_mock_worker(0.0),
        )
        p1 = lyrics_path(tb_id, results_root)
        assert p1.is_file() and load_lyrics(tb_id, results_root) is not None
        assert out1["version"] == 1 and out1["revision"] == 1
        assert out1["grid_source"] == "track_b"
        assert out1["raw_text"] == raw_lyrics
        assert len(out1["stanzas"]) == 2
        assert len(out1["cue_phrases"]) == 2
        assert recompute_cue_phrases(out1) == out1["cue_phrases"]
        for st in out1["stanzas"]:
            for req in ("audio_start_s", "audio_end_s", "measure_start", "measure_end", "is_unmatched", "confidence", "line_ids"):
                assert req in st, f"Missing stanza field {req} in {st}"
        for sy in out1["syllables"]:
            for forbidden in ("note_index", "extend_to_slot", "beat_slot"):
                assert forbidden not in sy, f"Forbidden key {forbidden} in {sy}"
            for req in ("start_s", "end_s", "slot_on", "extend", "measure_index", "edited"):
                assert req in sy, f"Missing {req} in {sy}"
            assert isinstance(sy["extend"], bool), sy
            assert sy["edited"] is False, sy

        # 3. Stanza-level lock preserved across re-align (revision == 2)
        out1["stanzas"][0]["locked"] = True
        first_st_id = out1["stanzas"][0]["id"]
        orig_first_start = next(s["start_s"] for s in out1["syllables"] if s["stanza_id"] == first_st_id)
        save_lyrics_atomic(tb_id, out1, results_root)

        out2 = align_song_lyrics(
            tb_id,
            raw_lyrics,
            results_root,
            worker_cmd_override=_make_mock_worker(0.25),
            preserve_locked=True,
        )
        assert out2["revision"] == 2
        st0_after = next(st for st in out2["stanzas"] if st["id"] == first_st_id)
        assert st0_after["locked"] is True
        st0_syl_start = next(s["start_s"] for s in out2["syllables"] if s["stanza_id"] == first_st_id)
        assert abs(st0_syl_start - orig_first_start) < 1e-6, (st0_syl_start, orig_first_start)
        second_st_id = out2["stanzas"][1]["id"]
        st1_syl_start = next(s["start_s"] for s in out2["syllables"] if s["stanza_id"] == second_st_id)
        assert st1_syl_start > 2.1, f"Expected unlocked stanza 1 to shift, got {st1_syl_start}"

        # 4. Single syllable-level lock freezes its entire stanza (revision == 3)
        st1_first_syl = next(s for s in out2["syllables"] if s["stanza_id"] == second_st_id)
        st1_first_syl["locked"] = True
        pinned_st1_start = st1_first_syl["start_s"]
        save_lyrics_atomic(tb_id, out2, results_root)

        out3 = align_song_lyrics(
            tb_id,
            raw_lyrics,
            results_root,
            worker_cmd_override=_make_mock_worker(0.50),
            preserve_locked=True,
        )
        assert out3["revision"] == 3
        st1_syl_after = next(s for s in out3["syllables"] if s["stanza_id"] == second_st_id)
        assert abs(st1_syl_after["start_s"] - pinned_st1_start) < 1e-6, (st1_syl_after, pinned_st1_start)

        # 5. Auto-repeat + UNMATCHED span preservation and unique IDs across lock merge
        def _repeat_unmatched_worker(request_payload: dict) -> dict:
            stanzas_req = request_payload["stanzas"]
            spans = []
            aligned_syls = []
            t = 0.05
            # Span 0: stanza 0, Span 1: stanza 1, Span 2: stanza 1 (auto-repeat), Span 3: UNMATCHED
            plan = [
                (0, 0, False, False),
                (1, 1, False, False),
                (2, 1, True, False),
                (3, None, False, True),
            ]
            for span_idx, st_idx, is_rep, is_unm in plan:
                st_start = t
                if st_idx is not None:
                    st = stanzas_req[st_idx]
                    for ln in st["lines"]:
                        for tok in ln["tokens"]:
                            aligned_syls.append(
                                {
                                    "span_idx": span_idx,
                                    "stanza_idx": st["source_idx"],
                                    "line_id": ln["id"],
                                    "text": tok["surface"],
                                    "align_token": tok["align_token"],
                                    "syllabic": tok["syllabic"],
                                    "lang": tok["lang"],
                                    "start_s": round(t, 4),
                                    "end_s": round(t + 0.3, 4),
                                    "confidence": 0.9,
                                }
                            )
                            t += 0.35
                else:
                    t += 0.5
                spans.append(
                    {
                        "span_idx": span_idx,
                        "stanza_idx": st_idx,
                        "seg_start": span_idx,
                        "seg_end": span_idx + 1,
                        "start_s": round(st_start, 4),
                        "end_s": round(t - 0.05, 4),
                        "score": 0.1 if is_unm else 0.9,
                        "is_auto_repeat": is_rep,
                        "is_unmatched": is_unm,
                    }
                )
            return {"device_used": "cpu", "spans": spans, "syllables": aligned_syls}

        out_rep = align_song_lyrics(
            tb_id,
            raw_lyrics,
            results_root,
            worker_cmd_override=_repeat_unmatched_worker,
            preserve_locked=True,
        )
        assert len(out_rep["stanzas"]) == 4, out_rep["stanzas"]
        assert out_rep["stanzas"][2]["is_auto_repeat"] is True, out_rep["stanzas"][2]
        assert out_rep["stanzas"][3]["is_unmatched"] is True and out_rep["stanzas"][3]["source_idx"] is None, out_rep["stanzas"][3]
        st_ids = [st["id"] for st in out_rep["stanzas"]]
        ln_ids = [ln["id"] for ln in out_rep["lines"]]
        sy_ids = [sy["id"] for sy in out_rep["syllables"]]
        assert len(st_ids) == len(set(st_ids)), f"Duplicate stanza IDs: {st_ids}"
        assert len(ln_ids) == len(set(ln_ids)), f"Duplicate line IDs: {ln_ids}"
        assert len(sy_ids) == len(set(sy_ids)), f"Duplicate syllable IDs: {sy_ids}"
        assert len(out_rep["syllables"]) == 6, f"Expected 6 syllables (2+2+2+0), got {len(out_rep['syllables'])}"
        # Verify line_ids reference valid lines and syllable_ids reference valid syllables
        ln_id_set = set(ln_ids)
        sy_id_set = set(sy_ids)
        for st in out_rep["stanzas"]:
            for lid in st["line_ids"]:
                assert lid in ln_id_set, (st["id"], lid)
        for ln in out_rep["lines"]:
            for sid in ln["syllable_ids"]:
                assert sid in sy_id_set, (ln["id"], sid)

        # --- Track A VAD fallback fixture ---
        ta_id = "song_ta"
        ta_stems = results_root / "v2-track-a" / ta_id / "stems"
        ta_stems.mkdir(parents=True, exist_ok=True)
        (ta_stems / "vocals.mp3").write_bytes(b"ID3DUMMY")
        (results_root / "v2-track-a" / ta_id / "report.json").write_text(
            json.dumps({"title": "TA Test", "bpm": 120.0}),
            encoding="utf-8",
        )
        out_ta = align_song_lyrics(
            ta_id,
            raw_lyrics,
            results_root,
            worker_cmd_override=_make_mock_worker(0.0),
        )
        assert out_ta["version"] == 1 and out_ta["revision"] == 1
        assert out_ta["grid_source"] == "track_a_vad"
        assert len(out_ta["syllables"]) == 4
        for sy in out_ta["syllables"]:
            for forbidden in ("note_index", "extend_to_slot", "beat_slot"):
                assert forbidden not in sy, f"Forbidden key {forbidden} in {sy}"

    return "Track-B & Track-A VAD mock worker, schema, stanza/syllable lock merge, missing venv error PASS"


def _test_7_xml_slot_extraction_and_injection() -> str:
    import xml.etree.ElementTree as ET

    from pianosheet.chords import parse_harte_chord
    from pianosheet.common import ChordEvent, SectionMarker, SongBlueprint
    from pianosheet.engrave import (
        build_leadsheet_score,
        build_piano_solo_score,
        build_piano_vocal_score,
        export_musicxml_and_midi,
        verify_roundtrip,
    )
    from pianosheet.lyrics_xml import extract_xml_note_slots, inject_lyrics_into_musicxml

    # --- Part A: Unit test extract_xml_note_slots with divisions/backup/forward/chord/grace ---
    synthetic_xml = """<?xml version="1.0" encoding="utf-8"?>
<score-partwise version="4.0">
  <part-list>
    <score-part id="P1"><part-name>Piano</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>4</divisions>
      </attributes>
      <note>
        <grace/>
        <pitch><step>B</step><octave>4</octave></pitch>
        <type>eighth</type>
        <staff>1</staff>
      </note>
      <note>
        <pitch><step>C</step><octave>5</octave></pitch>
        <duration>4</duration>
        <voice>1</voice>
        <staff>1</staff>
      </note>
      <note>
        <chord/>
        <pitch><step>E</step><octave>5</octave></pitch>
        <duration>4</duration>
        <voice>1</voice>
        <staff>1</staff>
      </note>
      <forward><duration>2</duration></forward>
      <note>
        <pitch><step>G</step><octave>5</octave></pitch>
        <duration>2</duration>
        <voice>1</voice>
        <staff>1</staff>
      </note>
      <backup><duration>8</duration></backup>
      <note>
        <pitch><step>C</step><octave>3</octave></pitch>
        <duration>8</duration>
        <voice>2</voice>
        <staff>2</staff>
      </note>
      <note>
        <pitch><step>D</step><octave>5</octave></pitch>
        <duration>4</duration>
        <tie type="stop"/>
        <voice>1</voice>
        <staff>1</staff>
      </note>
    </measure>
  </part>
</score-partwise>
"""
    root = ET.fromstring(synthetic_xml)
    rh_slots = extract_xml_note_slots(root, target_part_idx=0, staff_filter="1")
    # grace skipped, chord does not duplicate or advance, forward +2 advances C5(0..4)->G5(6..8)
    # backup -8 rewinds to 0, C3 is on staff 2 (filtered out) and advances to 8, D5(stop) is at 8..12
    assert len(rh_slots) == 3, rh_slots
    assert [s["slot_on"] for s in rh_slots] == [0, 6, 8], rh_slots
    assert [s["slot_off"] for s in rh_slots] == [4, 8, 12], rh_slots
    assert rh_slots[0]["is_tie_continuation"] is False
    assert rh_slots[2]["is_tie_continuation"] is True
    lh_slots = extract_xml_note_slots(root, target_part_idx=0, staff_filter="2")
    assert len(lh_slots) == 1 and lh_slots[0]["slot_on"] == 0 and lh_slots[0]["slot_off"] == 8

    # --- Part B: Build real engraved scores via engrave.py and test all view_kinds ---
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
            structure="intro" if i == 0 else "verse",
        )
        for i in range(3)
    ]
    # Bar 0: intro ins_notes ONLY (must stay lyric-free on b_leadsheet!)
    ins_notes = [
        ScoreNote(slot_on=0, slot_off=8, midi=67, staff="Vocal"),
        ScoreNote(slot_on=8, slot_off=16, midi=69, staff="Vocal"),
    ]
    # Bar 1..2: vocal notes including a barline-tied C5 (slot 28..36 -> split into 28..32 start + 32..36 stop)
    vocal_notes = [
        ScoreNote(slot_on=16, slot_off=20, midi=60, staff="Vocal"),  # 等
        ScoreNote(slot_on=20, slot_off=24, midi=62, staff="Vocal"),  # Hey
        ScoreNote(slot_on=24, slot_off=28, midi=64, staff="Vocal"),  # 사
        ScoreNote(slot_on=28, slot_off=36, midi=72, staff="Vocal"),  # せ (tied across barline 1->2!)
        ScoreNote(slot_on=36, slot_off=44, midi=71, staff="Vocal"),  # か
    ]
    accomp_notes = [
        ScoreNote(slot_on=0, slot_off=16, midi=60, staff="RH"),
        ScoreNote(slot_on=0, slot_off=16, midi=48, staff="LH"),
        ScoreNote(slot_on=16, slot_off=32, midi=64, staff="RH"),
        ScoreNote(slot_on=16, slot_off=32, midi=48, staff="LH"),
        ScoreNote(slot_on=32, slot_off=48, midi=67, staff="RH"),
        ScoreNote(slot_on=32, slot_off=48, midi=55, staff="LH"),
    ]
    # Novice solo: 8th-note re-quantized RH melody in bar 1..2
    solo_rh_notes = [
        ScoreNote(slot_on=0, slot_off=8, midi=60, staff="RH"),
        ScoreNote(slot_on=0, slot_off=16, midi=48, staff="LH"),
        ScoreNote(slot_on=16, slot_off=20, midi=60, staff="RH"),
        ScoreNote(slot_on=20, slot_off=24, midi=62, staff="RH"),
        ScoreNote(slot_on=24, slot_off=28, midi=64, staff="RH"),
        ScoreNote(slot_on=28, slot_off=36, midi=72, staff="RH"),
        ScoreNote(slot_on=36, slot_off=44, midi=71, staff="RH"),
        ScoreNote(slot_on=16, slot_off=32, midi=48, staff="LH"),
        ScoreNote(slot_on=32, slot_off=48, midi=55, staff="LH"),
    ]

    chords = [
        ChordEvent(slot=0, measure_index=0, chord=parse_harte_chord("C:maj"), respec_root="C", respec_bass=None),
    ]
    bp = SongBlueprint(
        song_id="test_xml",
        title="XML Lyric Test",
        audio_path=None,
        bpm=120.0,
        meter_num=4,
        meter_den=4,
        key_tonic="C",
        key_mode="major",
        measures=measures,
        vocal_notes=vocal_notes,
        ins_notes=ins_notes,
        chords=chords,
        sections=[SectionMarker(0, "Intro"), SectionMarker(1, "Verse")],
    )

    lyrics_data = {
        "version": 1,
        "revision": 1,
        "grid_source": "track_b",
        "mode": "track_b",
        "stanzas": [{"id": "st_0", "label": "Verse"}],
        "lines": [{"id": "ln_0", "stanza_id": "st_0", "text": "等 Hey 사 せか"}],
        "syllables": [
            {
                "id": "sy_0",
                "line_id": "ln_0",
                "text": "等",
                "syllabic": "single",
                "start_s": 2.0,
                "end_s": 2.5,
                "measure_index": 1,
                "slot_on": 16,
                "wn_start": 1.0,
                "wn_end": 1.25,
                "extend": False,
            },
            {
                "id": "sy_1",
                "line_id": "ln_0",
                "text": "Hey",
                "syllabic": "single",
                "start_s": 2.5,
                "end_s": 3.0,
                "measure_index": 1,
                "slot_on": 20,
                "wn_start": 1.25,
                "wn_end": 1.5,
                "extend": False,
            },
            {
                "id": "sy_2",
                "line_id": "ln_0",
                "text": "사",
                "syllabic": "single",
                "start_s": 3.0,
                "end_s": 3.5,
                "measure_index": 1,
                "slot_on": 24,
                "wn_start": 1.5,
                "wn_end": 1.75,
                "extend": False,
            },
            {
                "id": "sy_3",
                "line_id": "ln_0",
                "text": "せ",
                "syllabic": "begin",
                "start_s": 3.5,
                "end_s": 4.5,
                "measure_index": 1,
                "slot_on": 28,
                "wn_start": 1.75,
                "wn_end": 2.25,
                "extend": True,
            },
            {
                "id": "sy_4",
                "line_id": "ln_0",
                "text": "か",
                "syllabic": "end",
                "start_s": 4.5,
                "end_s": 5.5,
                "measure_index": 2,
                "slot_on": 36,
                "wn_start": 2.25,
                "wn_end": 2.75,
                "extend": False,
            },
        ],
        "cue_phrases": [
            {
                "line_id": "ln_0",
                "measure_index": 1,
                "slot_on": 16,
                "start_s": 2.0,
                "end_s": 5.5,
                "text": "等 Hey 사 せか",
            }
        ],
    }

    with tempfile.TemporaryDirectory(prefix="ps_xml_test_") as td:
        tdir = Path(td)

        # 1. b_leadsheet: ins_notes bar 0 lyric-free, bar 2 tied stop note lyric-free, roundtrip PASS
        ls_score, ls_logical = build_leadsheet_score(bp, include_intro_ins=True)
        ls_xml = tdir / "ls_base.musicxml"
        ls_mid = tdir / "ls_base.mid"
        export_musicxml_and_midi(ls_score, ls_xml, ls_mid)
        base_rt = verify_roundtrip(ls_xml, ls_mid, ls_logical, bp.bpm)
        assert base_rt["ok"], f"Base leadsheet roundtrip failed: {base_rt}"

        ls_inj_bytes = inject_lyrics_into_musicxml(ls_xml.read_bytes(), lyrics_data, view_kind="b_leadsheet")
        ls_inj_xml = tdir / "ls_inj.musicxml"
        ls_inj_xml.write_bytes(ls_inj_bytes)
        inj_rt = verify_roundtrip(ls_inj_xml, ls_mid, ls_logical, bp.bpm)
        assert inj_rt["ok"], f"Injected leadsheet roundtrip failed: {inj_rt}"

        ls_root = ET.fromstring(ls_inj_bytes)
        ls_measures = ls_root.findall("./part/measure")
        assert len(ls_measures[0].findall(".//lyric")) == 0, "Intro ins_notes bar 0 must have NO lyrics"
        m1_lyrics = [el.text for el in ls_measures[1].findall(".//lyric/text")]
        assert m1_lyrics == ["等", "Hey", "사", "せ"], f"Unexpected bar 1 lyrics: {m1_lyrics}"
        m2_lyrics = [el.text for el in ls_measures[2].findall(".//lyric/text")]
        assert m2_lyrics == ["か"], f"Tied continuation in bar 2 must omit <lyric>, got {m2_lyrics}"
        assert len(ls_measures[1].findall(".//lyric/extend")) == 1, "Melisma <extend/> missing"

        # 2. b_piano: <lyric> on Vocal part (part 0) ONLY, piano parts have 0 <lyric>
        pv_score, pv_logical = build_piano_vocal_score(bp, accomp_notes)
        pv_xml = tdir / "pv_base.musicxml"
        pv_mid = tdir / "pv_base.mid"
        export_musicxml_and_midi(pv_score, pv_xml, pv_mid)
        pv_inj_bytes = inject_lyrics_into_musicxml(pv_xml.read_bytes(), lyrics_data, view_kind="b_piano")
        pv_root = ET.fromstring(pv_inj_bytes)
        pv_parts = pv_root.findall("./part")
        assert len(pv_parts[0].findall(".//lyric")) == 5, "Expected 5 lyrics on Vocal part"
        assert sum(len(p.findall(".//lyric")) for p in pv_parts[1:]) == 0, "Piano parts must have 0 <lyric>"

        # 3. variant_solo (solo_source="track_b_vocal"): RH staff 1 DP remap
        solo_score, solo_logical = build_piano_solo_score(bp, solo_rh_notes)
        solo_xml = tdir / "solo_base.musicxml"
        solo_mid = tdir / "solo_base.mid"
        export_musicxml_and_midi(solo_score, solo_xml, solo_mid)
        solo_inj_bytes = inject_lyrics_into_musicxml(
            solo_xml.read_bytes(),
            lyrics_data,
            view_kind="variant_solo",
            solo_source="track_b_vocal",
        )
        solo_inj_xml = tdir / "solo_inj.musicxml"
        solo_inj_xml.write_bytes(solo_inj_bytes)
        assert verify_roundtrip(solo_inj_xml, solo_mid, solo_logical, bp.bpm)["ok"]
        solo_root = ET.fromstring(solo_inj_bytes)
        solo_lyr_texts = [el.text for el in solo_root.findall(".//lyric/text")]
        assert solo_lyr_texts == ["等", "Hey", "사", "せ", "か"], solo_lyr_texts

        # 4. track_a_topline / track_a_vad: ZERO <lyric> tags, only ps-lyric-cue-* <words> above staff 1
        ta_solo_bytes = inject_lyrics_into_musicxml(
            solo_xml.read_bytes(),
            lyrics_data,
            view_kind="variant_solo",
            solo_source="track_a_topline",
        )
        ta_solo_root = ET.fromstring(ta_solo_bytes)
        assert len(ta_solo_root.findall(".//lyric")) == 0, "track_a_topline must NOT emit <lyric>"
        cue_dirs = [
            d for d in ta_solo_root.findall(".//direction")
            if d.attrib.get("id", "").startswith("ps-lyric-cue-")
        ]
        assert len(cue_dirs) >= 1 and all(d.attrib.get("placement") == "above" for d in cue_dirs), cue_dirs
        assert all(d.find(".//words") is not None for d in cue_dirs)

        vad_data = dict(lyrics_data, grid_source="track_a_vad", mode="track_a_vad")
        vad_bytes = inject_lyrics_into_musicxml(ls_xml.read_bytes(), vad_data, view_kind="b_leadsheet")
        vad_root = ET.fromstring(vad_bytes)
        assert len(vad_root.findall(".//lyric")) == 0, "track_a_vad must NOT emit <lyric>"
        assert len([d for d in vad_root.findall(".//direction") if d.attrib.get("id", "").startswith("ps-lyric-cue-")]) >= 1

        # 5. a_piano: remapped via sync_map start_s -> ZERO <lyric>, cue in correct measure
        sync_map = {
            "measures": [
                {"index": 0, "score_start_wn": 0.0, "score_end_wn": 1.0, "audio_start_s": 0.0, "audio_end_s": 1.0},
                {"index": 1, "score_start_wn": 1.0, "score_end_wn": 2.0, "audio_start_s": 1.0, "audio_end_s": 1.9},
                {"index": 2, "score_start_wn": 2.0, "score_end_wn": 3.0, "audio_start_s": 1.9, "audio_end_s": 4.0},
            ]
        }
        ap_bytes = inject_lyrics_into_musicxml(
            solo_xml.read_bytes(),
            lyrics_data,
            view_kind="a_piano",
            sync_map=sync_map,
        )
        ap_root = ET.fromstring(ap_bytes)
        assert len(ap_root.findall(".//lyric")) == 0, "a_piano must NOT emit <lyric>"
        ap_measures = ap_root.findall("./part")[0].findall("./measure")
        # cue start_s=2.0 falls in sync_map measure 2 ([1.9, 4.0])
        assert len([d for d in ap_measures[2].findall("./direction") if d.attrib.get("id", "").startswith("ps-lyric-cue-")]) == 1

    return "slots(div/backup/forward/chord/grace), CJK+EN+KO+JA inject, ins_notes/tie guards, cue fallback, roundtrip PASS"


def _test_8_cjk_pdf_render_if_musescore() -> str:
    from pianosheet.audio_render import render_pdf
    from pianosheet.common import MUSESCORE_EXE
    from pianosheet.lyrics_xml import inject_lyrics_into_musicxml

    if not MUSESCORE_EXE.is_file():
        return f"SKIPPED (MuseScore not installed at {MUSESCORE_EXE})"

    style_path = Path(__file__).resolve().parent / "lyrics_cjk.mss"
    assert style_path.is_file(), f"Missing style file: {style_path}"

    sample_xml = """<?xml version="1.0" encoding="utf-8"?>
<score-partwise version="4.0">
  <part-list>
    <score-part id="P1"><part-name>Melody</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>4</divisions>
        <key><fifths>0</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>G</sign><line>2</line></clef>
      </attributes>
      <note><pitch><step>C</step><octave>5</octave></pitch><duration>4</duration><type>quarter</type></note>
      <note><pitch><step>D</step><octave>5</octave></pitch><duration>4</duration><type>quarter</type></note>
      <note><pitch><step>E</step><octave>5</octave></pitch><duration>4</duration><type>quarter</type></note>
      <note><pitch><step>G</step><octave>5</octave></pitch><duration>4</duration><type>quarter</type></note>
    </measure>
  </part>
</score-partwise>
""".encode("utf-8")

    lyrics_data = {
        "grid_source": "track_b",
        "syllables": [
            {"id": "s0", "line_id": "l0", "text": "愛", "syllabic": "single", "measure_index": 0, "slot_on": 0, "extend": False},
            {"id": "s1", "line_id": "l0", "text": "せ", "syllabic": "single", "measure_index": 0, "slot_on": 4, "extend": False},
            {"id": "s2", "line_id": "l0", "text": "사", "syllabic": "single", "measure_index": 0, "slot_on": 8, "extend": False},
            {"id": "s3", "line_id": "l0", "text": "Love", "syllabic": "single", "measure_index": 0, "slot_on": 12, "extend": False},
        ],
        "cue_phrases": [],
    }
    injected = inject_lyrics_into_musicxml(sample_xml, lyrics_data, view_kind="b_leadsheet")
    with tempfile.TemporaryDirectory(prefix="ps_cjk_pdf_") as td:
        xml_path = Path(td) / "cjk_test.musicxml"
        pdf_path = Path(td) / "cjk_test.pdf"
        xml_path.write_bytes(injected)
        res = render_pdf(xml_path, pdf_path, timeout_s=120, style_path=style_path)
        assert res.get("ok") is True, f"render_pdf failed: {res}"
        raw = pdf_path.read_bytes()
        assert raw[:5] == b"%PDF-"
        assert len(raw) > 10 * 1024
        assert int(res.get("pages", 0)) >= 1
    return f"MuseScore CJK+JP+KR+EN PDF ok size={res['size_bytes']}B pages={res['pages']}"


def _test_9_per_measure_cue_layout_and_worker_helpers() -> str:
    import xml.etree.ElementTree as ET
    import numpy as np
    from pianosheet.lyrics_worker import (
        _find_unclaimed_vocal_gaps,
        _is_plausible_duration,
        _should_release_weak_stanza,
    )
    from pianosheet.lyrics_xml import CUE_ID_PREFIX, _wrap_cue_text, inject_lyrics_into_musicxml

    # 1. Per-measure cue splitting: max 1 <direction id="ps-lyric-cue-..."> per measure,
    # compact font-size="8" font-style="italic", wrapped lines via "\n".
    wrapped_en = _wrap_cue_text("You nearly gave me a very long heart attack today", max_units=16.0)
    assert "\n" in wrapped_en, wrapped_en
    for ln in wrapped_en.splitlines():
        assert len(ln) <= 16, f"Wrapped EN line too wide: {ln!r}"
    wrapped_cjk = _wrap_cue_text("我真的好想你在這個下著雨的夜晚", max_units=16.0)
    assert "\n" in wrapped_cjk, wrapped_cjk
    for ln in wrapped_cjk.splitlines():
        units = sum(1.8 if ord(ch) > 127 else 1.0 for ch in ln)
        assert units <= 16.0 + 1e-6, f"Wrapped CJK line too wide ({units}): {ln!r}"

    sample_xml = """<?xml version="1.0" encoding="utf-8"?>
<score-partwise version="4.0">
  <part-list>
    <score-part id="P1"><part-name>Piano</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>4</divisions>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>G</sign><line>2</line></clef>
      </attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>16</duration><type>whole</type><staff>1</staff></note>
    </measure>
    <measure number="2">
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>16</duration><type>whole</type><staff>1</staff></note>
    </measure>
  </part>
</score-partwise>
""".encode("utf-8")

    sync_map = {
        "measures": [
            {"index": 0, "audio_start_s": 0.0, "audio_end_s": 2.0},
            {"index": 1, "audio_start_s": 2.0, "audio_end_s": 4.0},
        ]
    }
    lyrics_data = {
        "grid_source": "track_b",
        "syllables": [
            {"id": "s0", "line_id": "l0", "text": "You", "syllabic": "single", "start_s": 0.2, "end_s": 0.6, "measure_index": 0, "slot_on": 0},
            {"id": "s1", "line_id": "l0", "text": "gave", "syllabic": "single", "start_s": 0.8, "end_s": 1.2, "measure_index": 0, "slot_on": 4},
            {"id": "s2", "line_id": "l1", "text": "me", "syllabic": "single", "start_s": 1.4, "end_s": 1.8, "measure_index": 0, "slot_on": 8},
            {"id": "s3", "line_id": "l1", "text": "love", "syllabic": "single", "start_s": 2.5, "end_s": 3.0, "measure_index": 1, "slot_on": 20},
        ],
        "cue_phrases": [
            {"line_id": "l0", "measure_index": 0, "slot_on": 0, "start_s": 0.2, "end_s": 1.2, "text": "You gave"},
            {"line_id": "l1", "measure_index": 0, "slot_on": 8, "start_s": 1.4, "end_s": 3.0, "text": "me love"},
        ],
    }
    out = inject_lyrics_into_musicxml(sample_xml, lyrics_data, view_kind="a_piano", sync_map=sync_map)
    root = ET.fromstring(out)
    measures = list(root.find("part").findall("measure"))
    assert len(measures) == 2
    for m_idx, m_el in enumerate(measures):
        cue_dirs = [d for d in m_el.findall("direction") if d.attrib.get("id", "").startswith(CUE_ID_PREFIX)]
        assert len(cue_dirs) == 1, f"Measure {m_idx} expected 1 cue direction, got {len(cue_dirs)}"
        words = cue_dirs[0].find("direction-type").find("words")
        assert words is not None
        assert words.attrib.get("font-size") == "8", words.attrib
        assert words.attrib.get("font-style") == "italic", words.attrib
    m0_txt = measures[0].find("direction").find("direction-type").find("words").text
    m1_txt = measures[1].find("direction").find("direction-type").find("words").text
    assert m0_txt == "You gave\nme", f"Unexpected m0 cue: {m0_txt!r}"
    assert m1_txt == "love", f"Unexpected m1 cue: {m1_txt!r}"

    # 2. Worker helpers: unclaimed vocal gaps, duration sanity, weak stanza release
    rms = np.zeros(2000, dtype=np.float32)  # 40s at 50 Hz
    rms[100:500] = 0.5   # 2s..10s claimed
    rms[800:1500] = 0.5  # 16s..30s unclaimed active vocal
    gaps = _find_unclaimed_vocal_gaps([(100, 500)], 2000, rms, 0.02, min_gap_s=8.0, min_active_s=4.0)
    assert gaps == [(500, 2000)], f"Unexpected gaps: {gaps}"
    assert _is_plausible_duration(22.0, 63, ref_dur_s=23.0) is True
    assert _is_plausible_duration(5.0, 63, ref_dur_s=23.0) is False
    assert _should_release_weak_stanza(0.09, gap_from_prev_s=20.0, dur_s=20.0, n_tokens=40, alt_best_conf=0.25) is True
    assert _should_release_weak_stanza(0.35, gap_from_prev_s=20.0, dur_s=20.0, n_tokens=40, alt_best_conf=0.50) is False
    return "per-measure cues (1/bar, 8.5pt italic, line-break /) & worker helpers OK"


def _test_10_bilingual_interleaved_lyrics() -> str:
    import json
    import tempfile
    from pathlib import Path
    from pianosheet.lyrics_align import align_song_lyrics
    from pianosheet.lyrics_parse import detect_bilingual_mode, parse_lyrics_input
    from pianosheet.lyrics_xml import inject_lyrics_into_musicxml

    # 1. Exact user sample: Korean + Traditional Chinese with blank line between each pair
    ko_zh_sample = (
        "여전히 널 느낄 수 있지만\n"
        "我依然能感受得到你的一切 但\n\n"
        "꺼진 불꽃처럼 타들어가버린\n"
        "就像熄滅的煙火般 燃燒殆盡\n\n"
        "우리 사랑 모두 다 너무 아프지만\n"
        "我們的愛雖然全是如此傷痛 但\n"
    )
    assert detect_bilingual_mode(ko_zh_sample) == "orig_first"
    parsed = parse_lyrics_input(ko_zh_sample, bilingual_mode="auto")
    assert len(parsed) == 1, f"Expected 1 regrouped stanza, got {len(parsed)}"
    assert len(parsed[0].lines) == 3, f"Expected 3 Korean lines, got {len(parsed[0].lines)}"
    assert parsed[0].lines[0].text == "여전히 널 느낄 수 있지만"
    assert parsed[0].lines[0].translation == "我依然能感受得到你的一切 但"
    assert parsed[0].lines[1].translation == "就像熄滅的煙火般 燃燒殆盡"
    assert parsed[0].lines[2].translation == "我們的愛雖然全是如此傷痛 但"
    for ln in parsed[0].lines:
        assert all(tok.lang == "ko" for tok in ln.tokens), f"Non-Korean token leaked: {ln.tokens}"
        assert all(not (0x4E00 <= ord(ch) <= 0x9FFF) for tok in ln.tokens for ch in tok.surface)

    # 2. trans_first (Chinese line above Korean line)
    zh_ko_sample = (
        "我依然能感受得到你的一切 但\n"
        "여전히 널 느낄 수 있지만\n\n"
        "就像熄滅的煙火般 燃燒殆盡\n"
        "꺼진 불꽃처럼 타들어가버린\n"
    )
    parsed_tf = parse_lyrics_input(zh_ko_sample, bilingual_mode="trans_first")
    assert len(parsed_tf) == 1 and len(parsed_tf[0].lines) == 2
    assert parsed_tf[0].lines[0].text == "여전히 널 느낄 수 있지만"
    assert parsed_tf[0].lines[0].translation == "我依然能感受得到你的一切 但"

    # 3. Japanese + Chinese, English + Chinese, and monolingual negative checks
    ja_zh = "世界を見る\n看著世界\n\n君を忘れない\n不會忘記你\n"
    assert detect_bilingual_mode(ja_zh) == "orig_first"
    en_zh = "I heard that you're settled down\n我聽說你安定下來了\n\nNever mind I'll find someone like you\n沒關係我會找到像你一樣的人\n"
    assert detect_bilingual_mode(en_zh) == "orig_first"
    mono_en = "I heard that you're settled down\nThat you found a girl\nAnd you're married now\nI heard that your dreams came true\n"
    assert detect_bilingual_mode(mono_en) == "none"

    # 4. End-to-end align_song_lyrics preserves translation in lyrics.json while keeping MusicXML clean
    with tempfile.TemporaryDirectory(prefix="ps_bi_lyrics_") as td:
        rr = Path(td)
        song_id = "ko_demo"
        ta_dir = rr / "v2-track-a" / song_id
        stems_dir = ta_dir / "stems"
        stems_dir.mkdir(parents=True)
        (stems_dir / "vocals.mp3").write_bytes(b"fake")
        (ta_dir / "report.json").write_text(json.dumps({"bpm": 120, "meter": "4/4"}), encoding="utf-8")

        def _mock_worker(req: dict) -> dict:
            syls = []
            t = 0.2
            for st in req["stanzas"]:
                for ln in st["lines"]:
                    for tok in ln["tokens"]:
                        syls.append(
                            {
                                "span_idx": 0,
                                "stanza_idx": st["source_idx"],
                                "line_id": ln["id"],
                                "text": tok["surface"],
                                "align_token": tok["align_token"],
                                "syllabic": tok["syllabic"],
                                "lang": tok["lang"],
                                "start_s": round(t, 4),
                                "end_s": round(t + 0.15, 4),
                                "confidence": 0.9,
                            }
                        )
                        t += 0.2
            return {
                "device_used": "cpu",
                "spans": [{"span_idx": 0, "stanza_idx": 0, "start_s": 0.2, "end_s": t, "score": 0.9, "is_auto_repeat": False, "is_unmatched": False}],
                "syllables": syls,
            }

        doc = align_song_lyrics(
            song_id=song_id,
            raw_text=ko_zh_sample,
            results_root=rr,
            bilingual_mode="auto",
            worker_cmd_override=_mock_worker,
        )
        assert doc["bilingual_mode"] == "auto"
        assert doc["lines"][0]["translation"] == "我依然能感受得到你的一切 但"
        xml = b'<?xml version="1.0" encoding="utf-8"?><score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list><part id="P1"><measure number="1"><attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes><note><pitch><step>C</step><octave>4</octave></pitch><duration>16</duration><type>whole</type><staff>1</staff></note></measure></part></score-partwise>'
        inj = inject_lyrics_into_musicxml(xml, doc, view_kind="a_piano").decode("utf-8")
        assert "여" in inj, "Expected Korean lyrics in MusicXML"
        assert "我依然" not in inj, "Chinese translation must NOT leak into MusicXML"
    return "KO+ZH / trans_first / JA+ZH / EN+ZH detect, regroup, clean XML, KTV translation PASS"


def _test_11_hybrid_chord_melody_anchors_and_coalesce() -> str:
    import xml.etree.ElementTree as ET
    from pianosheet.lyrics_xml import extract_xml_note_slots, inject_lyrics_into_musicxml

    # Single measure:
    # - slot 0: RH Voice 1 chord [C4, C5] (target anchor 0, top=72)
    # - slot 2: RH Voice 1 non-vocal fill-in G4 (MUST NOT receive lyric!)
    # - slot 4: RH Voice 1 vocal E5 (target anchor 4)
    # - slot 5: merged away via coalesce_map {5: 4}
    # - RH Voice 2 inner tone E4 at slot 0 (MUST NOT receive lyric!)
    xml = (
        b'<?xml version="1.0" encoding="utf-8"?>'
        b'<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>'
        b'<part id="P1"><measure number="1"><attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>'
        b'<note><pitch><step>C</step><octave>4</octave></pitch><duration>2</duration><voice>1</voice><staff>1</staff></note>'
        b'<note><chord/><pitch><step>C</step><octave>5</octave></pitch><duration>2</duration><voice>1</voice><staff>1</staff></note>'
        b'<note><pitch><step>G</step><octave>4</octave></pitch><duration>2</duration><voice>1</voice><staff>1</staff></note>'
        b'<note><pitch><step>E</step><octave>5</octave></pitch><duration>4</duration><voice>1</voice><staff>1</staff></note>'
        b'<note><rest/><duration>8</duration><voice>1</voice><staff>1</staff></note>'
        b'<backup><duration>16</duration></backup>'
        b'<note><pitch><step>E</step><octave>4</octave></pitch><duration>8</duration><voice>2</voice><staff>1</staff></note>'
        b'<note><rest/><duration>8</duration><voice>2</voice><staff>1</staff></note>'
        b'</measure></part></score-partwise>'
    )
    root = ET.fromstring(xml)
    slots = extract_xml_note_slots(root, target_part_idx=0, staff_filter="1")
    v1_slot0 = next(s for s in slots if s["voice"] == "1" and s["slot_on"] == 0)
    assert v1_slot0.get("top_pitch_midi") == 72, v1_slot0

    lyrics_data = {
        "grid_source": "track_b",
        "mode": "track_b",
        "syllables": [
            {"text": "你", "syllabic": "single", "slot_on": 0, "measure_index": 0, "lang": "zh"},
            {"text": "好", "syllabic": "single", "slot_on": 4, "measure_index": 0, "lang": "zh"},
            {"text": "啊", "syllabic": "single", "slot_on": 5, "measure_index": 0, "lang": "zh"},
        ],
    }
    inj = inject_lyrics_into_musicxml(
        xml,
        lyrics_data,
        view_kind="variant_solo",
        solo_source="hybrid_fusion",
        vocal_bars={0},
        lyric_anchor_slots={0, 4},
        lyric_coalesce_map={5: 4},
    )
    inj_root = ET.fromstring(inj)
    texts = [el.text for el in inj_root.findall(".//lyric/text")]
    assert texts == ["你", "好啊"], f"Expected merged CJK anchor lyrics ['你', '好啊'], got {texts}"
    # Verify NO lyric landed on fill-in G4 (slot 2) or Voice 2 E4
    for note_el in inj_root.findall(".//note"):
        lyr = note_el.find("lyric")
        if lyr is None:
            continue
        v_el = note_el.find("voice")
        assert v_el is not None and v_el.text == "1"
        p_el = note_el.find("pitch/step")
        assert p_el is not None and p_el.text in {"C", "E"}, f"lyric leaked onto {p_el.text}"
    return "hybrid_fusion chord-melody top_pitch_midi, lyric_anchor_slots & coalesce merge PASS"


def _test_12_worker_retokenize_in_lyrics_venv() -> str:
    from unittest.mock import patch
    from pianosheet.lyrics_align import align_song_lyrics
    from pianosheet.lyrics_worker import _retokenize_stanzas_from_request
    from pianosheet.lyrics_parse import ParsedToken

    # 1. align_song_lyrics must pass raw_text, source_format, bilingual_mode to worker
    captured: dict = {}

    def _mock_worker(req: dict) -> dict:
        captured.update(req)
        return {
            "device_used": "cpu",
            "spans": [
                {
                    "span_idx": 0,
                    "stanza_idx": 0,
                    "start_s": 0.0,
                    "end_s": 1.0,
                    "score": 0.9,
                    "is_auto_repeat": False,
                    "is_unmatched": False,
                }
            ],
            "syllables": [
                {
                    "span_idx": 0,
                    "stanza_idx": 0,
                    "line_id": "ln_0_0",
                    "text": "我",
                    "align_token": "wo",
                    "syllabic": "single",
                    "lang": "zh",
                    "start_s": 0.0,
                    "end_s": 0.5,
                    "confidence": 0.9,
                }
            ],
        }

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        ta = root / "v2-track-a" / "zh_song"
        (ta / "stems").mkdir(parents=True)
        (ta / "stems" / "vocals.mp3").write_bytes(b"FAKE")
        (ta / "report.json").write_text(json.dumps({"bpm": 100}), encoding="utf-8")
        align_song_lyrics(
            "zh_song",
            "我愛的是愛我的你",
            root,
            source_format="paste",
            language_hint="zh",
            bilingual_mode="none",
            worker_cmd_override=_mock_worker,
            preserve_locked=False,
        )
    assert captured.get("raw_text") == "我愛的是愛我的你", captured.get("raw_text")
    assert captured.get("source_format") == "paste", captured.get("source_format")
    assert captured.get("bilingual_mode") == "none", captured.get("bilingual_mode")

    # 2. _retokenize_stanzas_from_request re-tokenizes using raw_text and fallback path
    fake_toks = [
        ParsedToken(surface=ch, align_token=py, syllabic="single", lang="zh")
        for ch, py in zip("我愛的是愛我的你", ["wo", "ai", "de", "shi", "ai", "wo", "de", "ni"])
    ]
    with patch("pianosheet.lyrics_worker.tokenize_line_runs", return_value=fake_toks):
        fallback_out = _retokenize_stanzas_from_request(
            {
                "language_hint": "zh",
                "stanzas": [
                    {
                        "source_idx": 0,
                        "label": "Stanza 1",
                        "lines": [
                            {
                                "id": "ln_0_0",
                                "text": "我愛的是愛我的你",
                                "tokens": [
                                    {"surface": ch, "align_token": "a", "syllabic": "single", "lang": "zh"}
                                    for ch in "我愛的是愛我的你"
                                ],
                            }
                        ],
                    }
                ],
            }
        )
    got_fb = [t["align_token"] for t in fallback_out[0]["lines"][0]["tokens"]]
    assert got_fb == ["wo", "ai", "de", "shi", "ai", "wo", "de", "ni"], got_fb

    raw_out = _retokenize_stanzas_from_request(
        {
            "raw_text": "我愛的是愛我的你",
            "source_format": "paste",
            "language_hint": "zh",
            "bilingual_mode": "none",
        }
    )
    assert len(raw_out) == 1 and len(raw_out[0]["lines"][0]["tokens"]) == 8
    return "request carries raw_text/source_format/bilingual_mode & worker retokenizes cleanly PASS"


def run_self_test() -> int:
    tests = [
        ("1 Parser LRC & explicit repeats", _test_1_parser_lrc_and_repeats),
        ("2 Multilingual script-run tokenizer", _test_2_multilingual_script_runs),
        ("3 Chunk stitching continuity", _test_3_chunk_stitching_continuity),
        ("4 Semi-Markov repeat & glued segments", _test_4_semi_markov_repeat_and_glued_segments),
        ("5 Monotonic note DP melisma & overflow", _test_5_monotonic_note_dp_melisma_and_overflow),
        ("6 Orchestrator mock worker & lock merge", _test_6_orchestrator_mock_worker_and_lock_merge),
        ("7 XML slot extraction & injection", _test_7_xml_slot_extraction_and_injection),
        ("8 CJK PDF render (if MuseScore)", _test_8_cjk_pdf_render_if_musescore),
        ("9 Per-measure cue layout & worker helpers", _test_9_per_measure_cue_layout_and_worker_helpers),
        ("10 Bilingual interleaved lyrics", _test_10_bilingual_interleaved_lyrics),
        ("11 Hybrid chord-melody anchors & coalesce", _test_11_hybrid_chord_melody_anchors_and_coalesce),
        ("12 Worker retokenize in lyrics venv", _test_12_worker_retokenize_in_lyrics_venv),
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
