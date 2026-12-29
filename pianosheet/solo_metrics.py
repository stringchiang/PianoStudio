"""Objective Hard Gates and pipeline regression metrics for Route A solo piano arrangements."""
from __future__ import annotations

from pianosheet.arrange import _build_chord_slices, check_playability
from pianosheet.common import SLOTS_PER_BEAT, ScoreNote, SongBlueprint
from pianosheet.solo_arrange import PROFILE_BROKEN_LH_SPAN


def _eff_off(n: ScoreNote) -> int:
    return max(n.slot_off, n.pedal_slot_off if n.pedal_slot_off is not None else n.slot_off)


def _compute_isolated_rest_ratio(final_notes: list[ScoreNote], bp: SongBlueprint) -> float:
    rh_v1 = [n for n in final_notes if n.staff == "RH" and n.voice == 1 and n.slot_off > n.slot_on]
    isolated = 0
    total_note_segs = 0
    total_rests = 0

    for m in bp.measures:
        clipped: list[tuple[int, int]] = []
        for n in rh_v1:
            a = max(m.slot_start, n.slot_on)
            b = min(m.slot_end, n.slot_off)
            if b > a:
                clipped.append((a, b))
        if not clipped:
            total_rests += 1
            continue
        clipped.sort()
        merged: list[tuple[int, int]] = [clipped[0]]
        for a, b in clipped[1:]:
            pa, pb = merged[-1]
            if a <= pb:
                merged[-1] = (pa, max(pb, b))
            else:
                merged.append((a, b))
        total_note_segs += len(merged)

        # Leading rest
        if merged[0][0] > m.slot_start:
            total_rests += 1
        # Internal gaps flanked by sounding notes
        for i in range(len(merged) - 1):
            gap_a = merged[i][1]
            gap_b = merged[i + 1][0]
            if gap_b > gap_a:
                total_rests += 1
                if (gap_b - gap_a) == 1 and gap_a > m.slot_start and gap_b < m.slot_end:
                    isolated += 1
        # Trailing rest
        if merged[-1][1] < m.slot_end:
            total_rests += 1

    denom = max(1, total_note_segs + total_rests)
    return round(isolated / denom, 6)


def _section_density_and_span(
    final_notes: list[ScoreNote],
    bp: SongBlueprint,
    target_sec: str,
) -> tuple[float | None, float | None]:
    bars = [m for m in bp.measures if (m.structure or "").strip().lower() == target_sec]
    if not bars:
        return None, None
    total_beats = sum(max(1, m.total_slots) / SLOTS_PER_BEAT for m in bars)
    sec_notes = [
        n for n in final_notes
        if any(m.slot_start <= n.slot_on < m.slot_end for m in bars)
    ]
    density = len(sec_notes) / max(1e-6, total_beats)
    spans: list[int] = []
    onsets = sorted({n.slot_on for n in sec_notes})
    for s in onsets:
        sounding = [n.midi for n in sec_notes if n.slot_on <= s < n.slot_off]
        if sounding:
            spans.append(max(sounding) - min(sounding))
    mean_span = (sum(spans) / len(spans)) if spans else 0.0
    return density, mean_span


def compute_solo_metrics(
    bp: SongBlueprint,
    final_notes: list[ScoreNote],
    profile: str,
    profile_limits: dict[str, int],
    *,
    roundtrip_ok: bool,
    active_melody_onsets: set[int],
    effective_vocal_onsets: set[int],
    raw_vocal_onsets: set[int],
    target_topline: dict[int, int],
    bar_sources: dict[int, str],
    coalesced_count: int = 0,
    hybrid_fused_bars: int = 0,
    low_end_signal_source: str = "unavailable",
    low_end_peak_slots: frozenset[int] = frozenset(),
) -> dict:
    """Compute Hard Gates and pipeline regression metrics for a solo piano arrangement."""
    play_viols = len(check_playability(final_notes, **profile_limits))

    topline_viols = 0
    for t in active_melody_onsets:
        top = target_topline.get(t)
        if top is None:
            continue
        has_v1_target = any(
            n.staff == "RH" and n.voice == 1 and n.slot_on == t and n.midi == top
            for n in final_notes
        )
        sounding = [
            n.midi for n in final_notes
            if n.staff == "RH" and n.slot_on <= t < _eff_off(n)
        ]
        if (not has_v1_target) or (not sounding) or (max(sounding) != top):
            topline_viols += 1

    # broken_lh_span_violations scoped ONLY to Stage 4 reason == "solo_lh_arp"
    broken_lim = PROFILE_BROKEN_LH_SPAN.get(profile, 16)
    broken_viols = 0
    arp_lh = [n for n in final_notes if n.staff == "LH" and n.reason == "solo_lh_arp"]
    if arp_lh:
        slices = _build_chord_slices(bp)
        for sl in slices:
            sl_notes = [n.midi for n in arp_lh if sl.slot_on <= n.slot_on < sl.slot_off]
            if sl_notes and (max(sl_notes) - min(sl_notes)) > broken_lim:
                broken_viols += 1

    # True Recall over effective_vocal_onsets
    rh_v1 = [n for n in final_notes if n.staff == "RH" and n.voice == 1]
    if effective_vocal_onsets:
        matched_eff = sum(
            1
            for t in effective_vocal_onsets
            if any(abs(n.slot_on - t) <= 1 and n.midi == target_topline.get(t) for n in rh_v1)
        )
        vocal_recall: float | None = round(matched_eff / len(effective_vocal_onsets), 6)
    else:
        vocal_recall = None

    if raw_vocal_onsets:
        matched_raw = sum(
            1
            for t in raw_vocal_onsets
            if any(abs(n.slot_on - t) <= 1 for n in rh_v1)
        )
        raw_vocal_recall: float | None = round(matched_raw / len(raw_vocal_onsets), 6)
    else:
        raw_vocal_recall = None

    # Intro / interlude coverage across non-vocal bars that had ins or track_a sources
    target_nv_bars = [
        m for m in bp.measures
        if bar_sources.get(m.index) in {"ins", "track_a"}
    ]
    if target_nv_bars:
        covered = sum(
            1 for m in target_nv_bars
            if any(n.staff == "RH" and m.slot_start <= n.slot_on < m.slot_end for n in final_notes)
        )
        intro_cov: float | None = round(covered / len(target_nv_bars), 6)
    else:
        intro_cov = None

    iso_rest_ratio = _compute_isolated_rest_ratio(final_notes, bp)
    micro_notes = sum(1 for n in rh_v1 if n.dur_slots == 1)
    micro_ratio = round(micro_notes / max(1, len(rh_v1)), 6)

    c_den, c_span = _section_density_and_span(final_notes, bp, "chorus")
    v_den, v_span = _section_density_and_span(final_notes, bp, "verse")
    if c_den is not None and v_den is not None and v_den > 1e-6:
        density_ratio: float | None = round(c_den / v_den, 4)
        span_delta: float | None = round((c_span or 0.0) - (v_span or 0.0), 4)
    else:
        density_ratio = None
        span_delta = None

    # Low-end groove alignment in Chorus / Bridge bars
    lh_onsets = {n.slot_on for n in final_notes if n.staff == "LH"}
    cb_bars = [
        m for m in bp.measures
        if (m.structure or "").strip().lower() in {"chorus", "pre-chorus", "prechorus", "bridge"}
    ]
    cb_peaks = [
        s for s in low_end_peak_slots
        if any(m.slot_start <= s < m.slot_end for m in cb_bars)
    ]
    if cb_peaks:
        hit_peaks = sum(1 for p in cb_peaks if any(abs(lo - p) <= 1 for lo in lh_onsets))
        low_end_align: float | None = round(hit_peaks / len(cb_peaks), 4)
    else:
        low_end_align = None

    return {
        "playability_violations": play_viols,
        "topline_invariant_violations": topline_viols,
        "broken_lh_span_violations": broken_viols,
        "roundtrip_ok": bool(roundtrip_ok),
        "vocal_onset_recall": vocal_recall,
        "raw_vocal_onset_recall": raw_vocal_recall,
        "intro_interlude_coverage": intro_cov,
        "isolated_16th_rest_ratio": iso_rest_ratio,
        "micro_note_ratio": micro_ratio,
        "coalesced_count": int(coalesced_count),
        "hybrid_fused_bars": int(hybrid_fused_bars),
        "total_bars": len(bp.measures),
        "chorus_verse_density_ratio": density_ratio,
        "chorus_verse_register_span_delta": span_delta,
        "low_end_signal_source": low_end_signal_source,
        "low_end_alignment_rate": low_end_align,
    }


def solo_hard_gates_ok(metrics: dict) -> tuple[bool, list[str]]:
    """Evaluate the 4 Hard Gates; returns (all_ok, failure_reasons)."""
    reasons: list[str] = []
    if int(metrics.get("playability_violations", 1)) != 0:
        reasons.append(f"playability_violations={metrics.get('playability_violations')}")
    if int(metrics.get("topline_invariant_violations", 1)) != 0:
        reasons.append(f"topline_invariant_violations={metrics.get('topline_invariant_violations')}")
    if int(metrics.get("broken_lh_span_violations", 1)) != 0:
        reasons.append(f"broken_lh_span_violations={metrics.get('broken_lh_span_violations')}")
    if metrics.get("roundtrip_ok") is not True:
        reasons.append("roundtrip_failed")
    return (len(reasons) == 0), reasons


def format_solo_metrics_markdown(metrics: dict) -> list[str]:
    """Render concise Markdown lines for proofread.md."""
    return [
        "## 4. Solo Arrangement Metrics (Route A)",
        f"- hard_gates: playability=`{metrics.get('playability_violations')}`, "
        f"topline=`{metrics.get('topline_invariant_violations')}`, "
        f"broken_lh_span=`{metrics.get('broken_lh_span_violations')}`, "
        f"roundtrip_ok=`{metrics.get('roundtrip_ok')}`",
        f"- melody_preservation: vocal_onset_recall=`{metrics.get('vocal_onset_recall')}`, "
        f"raw_vocal_onset_recall=`{metrics.get('raw_vocal_onset_recall')}`, "
        f"intro_interlude_coverage=`{metrics.get('intro_interlude_coverage')}`",
        f"- rhythm_fragmentation: isolated_16th_rest_ratio=`{metrics.get('isolated_16th_rest_ratio')}`, "
        f"micro_note_ratio=`{metrics.get('micro_note_ratio')}`, "
        f"coalesced_count=`{metrics.get('coalesced_count')}`",
        f"- fusion_and_contrast: hybrid_fused_bars=`{metrics.get('hybrid_fused_bars')}/{metrics.get('total_bars')}`, "
        f"chorus_verse_density_ratio=`{metrics.get('chorus_verse_density_ratio')}`, "
        f"chorus_verse_register_span_delta=`{metrics.get('chorus_verse_register_span_delta')}`",
        f"- low_end_groove: source=`{metrics.get('low_end_signal_source')}`, "
        f"alignment_rate=`{metrics.get('low_end_alignment_rate')}`",
        "",
    ]
