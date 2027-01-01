"""Harte chord parser (including slash inversions) and key-aware pitch spelling.

Critical music21 10.5.2 pitfalls handled here:
1. Never pass `accidental=0` when `alter == 0` -> causes a wall of spurious natural signs!
   Pass `accidental=alter` ONLY when `alter != 0`, then run `part.makeAccidentals(inPlace=True)`.
2. Never pass `alter=` to `pitch.Pitch(...)` -> silently swallowed by `**keywords`.
3. Never construct `harmony.ChordSymbol(figure=...)` for flat roots -> raises ValueError.
   Always use `harmony.ChordSymbol(root=..., kind=..., bass=...)`.
"""
from __future__ import annotations

import re

from pianosheet.common import ParsedChord, PianoSheetError

LETTERS = ("C", "D", "E", "F", "G", "A", "B")
NAT_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}

ROOTS: dict[str, int] = {
    "C": 0, "C#": 1, "Db": 1,
    "D": 2, "D#": 3, "Eb": 3,
    "E": 4, "Fb": 4, "E#": 5,
    "F": 5, "F#": 6, "Gb": 6,
    "G": 7, "G#": 8, "Ab": 8,
    "A": 9, "A#": 10, "Bb": 10,
    "B": 11, "Cb": 11, "B#": 0,
}

# Quality -> (intervals tuple, music21 chord kind)
QUALITY_TABLE: dict[str, tuple[tuple[int, ...], str]] = {
    "": ((0, 4, 7), "major"),
    "maj": ((0, 4, 7), "major"),
    "major": ((0, 4, 7), "major"),
    "min": ((0, 3, 7), "minor"),
    "m": ((0, 3, 7), "minor"),
    "minor": ((0, 3, 7), "minor"),
    "7": ((0, 4, 7, 10), "dominant"),
    "dom7": ((0, 4, 7, 10), "dominant"),
    "maj7": ((0, 4, 7, 11), "major-seventh"),
    "min7": ((0, 3, 7, 10), "minor-seventh"),
    "m7": ((0, 3, 7, 10), "minor-seventh"),
    "min7b5": ((0, 3, 6, 10), "half-diminished"),
    "m7b5": ((0, 3, 6, 10), "half-diminished"),
    "min7b9": ((0, 3, 7, 10, 13), "minor-seventh"),
    "m7b9": ((0, 3, 7, 10, 13), "minor-seventh"),
    "7b13": ((0, 4, 7, 10, 20), "dominant"),
    "7#11": ((0, 4, 7, 10, 18), "dominant"),
    "7b5": ((0, 4, 6, 10), "dominant"),
    "7#5": ((0, 4, 8, 10), "dominant"),
    "maj7b9": ((0, 4, 7, 11, 13), "major-seventh"),
    "maj7#11": ((0, 4, 7, 11, 18), "major-seventh"),
    "minmaj7": ((0, 3, 7, 11), "minor-major-seventh"),
    "minMaj7": ((0, 3, 7, 11), "minor-major-seventh"),
    "dim": ((0, 3, 6), "diminished"),
    "dim7": ((0, 3, 6, 9), "diminished-seventh"),
    "hdim7": ((0, 3, 6, 10), "half-diminished"),
    "aug": ((0, 4, 8), "augmented"),
    "+": ((0, 4, 8), "augmented"),
    "6": ((0, 4, 7, 9), "major-sixth"),
    "maj6": ((0, 4, 7, 9), "major-sixth"),
    "min6": ((0, 3, 7, 9), "minor-sixth"),
    "m6": ((0, 3, 7, 9), "minor-sixth"),
    "sus4": ((0, 5, 7), "suspended-fourth"),
    "sus2": ((0, 2, 7), "suspended-second"),
    "sus4(b7)": ((0, 5, 7, 10), "suspended-fourth"),
    "9": ((0, 4, 7, 10, 14), "dominant-ninth"),
    "7b9": ((0, 4, 7, 10, 13), "dominant-ninth"),
    "7(b9)": ((0, 4, 7, 10, 13), "dominant-ninth"),
    "7#9": ((0, 4, 7, 10, 15), "dominant-ninth"),
    "7(#9)": ((0, 4, 7, 10, 15), "dominant-ninth"),
    "add9": ((0, 4, 7, 14), "major"),
    "maj(9)": ((0, 4, 7, 14), "major"),
    "maj(2)": ((0, 2, 4, 7), "major"),
    "min(9)": ((0, 3, 7, 14), "minor"),
    "madd9": ((0, 3, 7, 14), "minor"),
    "maj9": ((0, 4, 7, 11, 14), "major-ninth"),
    "min9": ((0, 3, 7, 10, 14), "minor-ninth"),
    "m9": ((0, 3, 7, 10, 14), "minor-ninth"),
    "11": ((0, 4, 7, 10, 14, 17), "dominant-11th"),
    "13": ((0, 4, 7, 10, 14, 21), "dominant-13th"),
    "5": ((0, 7), "power"),
}

BASS_DEGREES: dict[str, int] = {
    "1": 0, "#1": 1, "b2": 1, "2": 2, "bb3": 2, "#2": 3, "b3": 3, "3": 4,
    "b4": 4, "4": 5, "#4": 6, "b5": 6, "5": 7, "bb6": 7, "#5": 8, "b6": 8,
    "6": 9, "bb7": 9, "#6": 10, "b7": 10, "7": 11,
    "9": 2, "b9": 1, "#9": 3, "11": 5, "#11": 6, "13": 9, "b13": 8,
}

MAJOR_DEG = (0, 2, 4, 5, 7, 9, 11)
MINOR_DEG = (0, 2, 3, 5, 7, 8, 10)

FLAT_SPELLING_KEYS = frozenset({
    ("F", "major"), ("Bb", "major"), ("Eb", "major"),
    ("Ab", "major"), ("Db", "major"), ("Gb", "major"), ("Cb", "major"),
    ("D", "minor"), ("G", "minor"), ("C", "minor"),
    ("F", "minor"), ("Bb", "minor"), ("Eb", "minor"), ("Ab", "minor"),
})

SHARP_SPELL = {1: ("C", 1), 3: ("D", 1), 6: ("F", 1), 8: ("G", 1), 10: ("A", 1)}
FLAT_SPELL = {1: ("D", -1), 3: ("E", -1), 6: ("G", -1), 8: ("A", -1), 10: ("B", -1)}
NATURAL_SPELL = {
    0: ("C", 0), 2: ("D", 0), 4: ("E", 0), 5: ("F", 0),
    7: ("G", 0), 9: ("A", 0), 11: ("B", 0),
}

_PITCH_NAME_RE = re.compile(r"^([A-G])([#b]{0,2})$")
_HARTE_RE = re.compile(r"^([A-G][#b]{0,2})(?::([^/]+))?(?:/(.+))?$")


def parse_pitch_name_pc(name: str) -> int:
    """Parse 0–2 accidental pitch name (e.g. 'A', 'Bb', 'Bbb', 'F##') into pitch class 0..11."""
    m = _PITCH_NAME_RE.match((name or "").strip())
    if not m:
        raise PianoSheetError(f"Invalid pitch name: {name!r}")
    step, acc = m.group(1), m.group(2)
    alter = acc.count("#") - acc.count("b")
    return (NAT_PC[step] + alter) % 12


def _format_pitch_name(step: str, alter: int) -> str:
    if alter > 0:
        return step + "#" * alter
    if alter < 0:
        return step + "b" * (-alter)
    return step


def normalize_mode(mode: str) -> str:
    m = mode.strip().lower()
    if m.startswith("min"):
        return "minor"
    return "major"


def diatonic_map(tonic: str, mode: str) -> tuple[dict[int, tuple[str, int]], set[str]]:
    """Return ({pc: (step, alter)}, diatonic_name_set) for any tonic/mode."""
    if tonic not in ROOTS:
        raise PianoSheetError(f"Invalid tonic name: {tonic!r}")
    mode_n = normalize_mode(mode)
    letter0 = tonic[0]
    tonic_pc = ROOTS[tonic]
    degrees = MAJOR_DEG if mode_n == "major" else MINOR_DEG
    out: dict[int, tuple[str, int]] = {}
    names: set[str] = set()
    for i, deg in enumerate(degrees):
        pc = (tonic_pc + deg) % 12
        step = LETTERS[(LETTERS.index(letter0) + i) % 7]
        alter = (pc - NAT_PC[step]) % 12
        if alter > 6:
            alter -= 12
        out[pc] = (step, alter)
        names.add(_format_pitch_name(step, alter))
    return out, names


def is_flat_key(tonic: str, mode: str) -> bool:
    return (tonic, normalize_mode(mode)) in FLAT_SPELLING_KEYS


def spell_pc_name_in_key(pc: int, tonic: str, mode: str) -> str:
    """Spell a pitch class (0..11) cleanly in the given key."""
    pc_mod = pc % 12
    dmap, _ = diatonic_map(tonic, mode)
    if pc_mod in dmap:
        step, alter = dmap[pc_mod]
        return _format_pitch_name(step, alter)
    if pc_mod in NATURAL_SPELL:
        return NATURAL_SPELL[pc_mod][0]
    table = FLAT_SPELL if is_flat_key(tonic, mode) else SHARP_SPELL
    step, alter = table[pc_mod]
    return _format_pitch_name(step, alter)


def spell_midi_in_key(midi: int, tonic: str, mode: str) -> tuple[str, int, int]:
    """Spell a MIDI note as (step, alter, octave) in the given key."""
    pc = midi % 12
    dmap, _ = diatonic_map(tonic, mode)
    if pc in dmap:
        step, alter = dmap[pc]
    elif pc in NATURAL_SPELL:
        step, alter = NATURAL_SPELL[pc]
    else:
        table = FLAT_SPELL if is_flat_key(tonic, mode) else SHARP_SPELL
        step, alter = table[pc]
    octave = (midi - alter - NAT_PC[step]) // 12 - 1
    return step, alter, octave


def respell_root_in_key(root_name: str, tonic: str, mode: str) -> str:
    """Respell chord root enharmonically if double-accidental or alternative name is diatonic."""
    _, in_key = diatonic_map(tonic, mode)
    if root_name in in_key:
        return root_name
    pc = parse_pitch_name_pc(root_name)
    if len(root_name) > 2:
        return spell_pc_name_in_key(pc, tonic, mode)
    for alt_name, alt_pc in ROOTS.items():
        if alt_pc == pc and len(alt_name) <= 2 and alt_name in in_key:
            return alt_name
    return root_name


def parse_harte_chord(symbol: str, key_tonic: str = "C", key_mode: str = "major") -> ParsedChord:
    """Parse Harte chord labels including inversions and double accidentals (e.g. 'Bbb:maj6', 'C#:min/5')."""
    raw = (symbol or "").strip()
    if not raw or raw in {"N", "X", "?"}:
        return ParsedChord(
            symbol=raw or "N",
            root_name="N",
            root_pc=-1,
            quality="N",
            intervals=(),
            bass_name=None,
            bass_pc=-1,
            music21_kind="none",
            is_rest=True,
        )
    m = _HARTE_RE.match(raw)
    if not m:
        raise PianoSheetError(f"Unrecognized Harte chord label: {raw!r}")
    root_name, qual_raw, bass_raw = m.group(1), (m.group(2) or ""), m.group(3)
    root_pc = parse_pitch_name_pc(root_name)
    # Normalize theoretical double-flat/double-sharp roots (e.g. Bbb -> A) for clean sheet display
    if len(root_name) > 2:
        root_name = spell_pc_name_in_key(root_pc, key_tonic, key_mode)

    quality = qual_raw.strip()
    if quality in QUALITY_TABLE:
        intervals, kind = QUALITY_TABLE[quality]
    else:
        base_candidates = [k for k in QUALITY_TABLE if k and quality.startswith(k)]
        if not base_candidates:
            raise PianoSheetError(f"Unrecognized chord quality in {raw!r}")
        base_q = max(base_candidates, key=len)
        intervals, kind = QUALITY_TABLE[base_q]
        rem = quality[len(base_q) :]
        deg_add_map = {
            "9": 14,
            "b9": 13,
            "#9": 15,
            "11": 17,
            "#11": 18,
            "13": 21,
            "b13": 20,
            "b5": 6,
            "#5": 8,
            "2": 2,
            "4": 5,
            "6": 9,
            "7": 11,
            "b7": 10,
            "add9": 14,
            "add11": 17,
            "add13": 21,
        }
        tokens: list[str] = []
        pos = 0
        bare_re = re.compile(r"^(?:add13|add11|add9|b13|#11|b9|#9|b5|#5|13|11|9|7|6|4|2)")
        while pos < len(rem):
            if rem[pos] == "(":
                close = rem.find(")", pos + 1)
                if close == -1:
                    raise PianoSheetError(f"Unrecognized chord quality in {raw!r}")
                inner = rem[pos + 1 : close]
                for tok in inner.split(","):
                    tk = tok.strip()
                    if tk not in deg_add_map:
                        raise PianoSheetError(f"Unrecognized chord quality in {raw!r}")
                    tokens.append(tk)
                pos = close + 1
            else:
                bm = bare_re.match(rem[pos:])
                if not bm:
                    raise PianoSheetError(f"Unrecognized chord quality in {raw!r}")
                tokens.append(bm.group(0))
                pos += bm.end()
        extra_iv = list(intervals)
        for tk in tokens:
            if tk == "b5":
                extra_iv = [6 if x == 7 else x for x in extra_iv]
                if 6 not in extra_iv:
                    extra_iv.append(6)
            elif tk == "#5":
                extra_iv = [8 if x == 7 else x for x in extra_iv]
                if 8 not in extra_iv:
                    extra_iv.append(8)
            else:
                semi = deg_add_map[tk]
                if semi not in extra_iv:
                    extra_iv.append(semi)
        intervals = tuple(sorted(extra_iv))

    bass_name: str | None = None
    bass_pc = root_pc
    if bass_raw:
        b = bass_raw.strip()
        if b in BASS_DEGREES:
            bass_pc = (root_pc + BASS_DEGREES[b]) % 12
            if bass_pc != root_pc:
                bass_name = spell_pc_name_in_key(bass_pc, key_tonic, key_mode)
        elif _PITCH_NAME_RE.match(b):
            bass_pc = parse_pitch_name_pc(b)
            if bass_pc != root_pc:
                bass_name = spell_pc_name_in_key(bass_pc, key_tonic, key_mode) if len(b) > 2 else b
        else:
            raise PianoSheetError(f"Invalid chord bass token {b!r} in {raw!r}")

    return ParsedChord(
        symbol=raw,
        root_name=root_name,
        root_pc=root_pc,
        quality=quality or "maj",
        intervals=intervals,
        bass_name=bass_name,
        bass_pc=bass_pc,
        music21_kind=kind,
        is_rest=False,
    )


def make_pitch(midi: int, spelling: tuple[str, int, int] | None = None):
    """Build a music21 Pitch WITHOUT setting accidental=0 (prevents wall of natural signs)."""
    from music21 import pitch  # type: ignore

    if spelling is None:
        return pitch.Pitch(midi=midi)
    step, alter, octave = spelling
    if alter == 0:
        return pitch.Pitch(step=step, octave=octave)
    return pitch.Pitch(step=step, accidental=alter, octave=octave)


def make_chord_symbol(root_name: str, kind: str, bass_name: str | None = None):
    """Build a music21 ChordSymbol using root=/kind=/bass= (avoids figure= flat-root bug)."""
    from music21 import harmony  # type: ignore

    if bass_name and bass_name != root_name:
        try:
            return harmony.ChordSymbol(root=root_name, kind=kind, bass=bass_name)
        except Exception:
            pass
    try:
        return harmony.ChordSymbol(root=root_name, kind=kind)
    except Exception:
        return harmony.ChordSymbol(root=root_name, kind="major")
