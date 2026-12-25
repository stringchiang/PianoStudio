"""Shared constants, error types, and core data structures for PianoSheet v2."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MUSESCORE_EXE = Path(r"C:\Program Files\MuseScore 4\bin\MuseScore4.exe")
SS2_VENV_PYTHON = REPO_ROOT / ".venv-sheetsage2" / "Scripts" / "python.exe"
SS2_SNAPSHOT_DIR = REPO_ROOT / "Datasets" / "sheetsage2" / "SheetSage2"
TRACK_A_VENV_PYTHON = REPO_ROOT / ".venv-track-a" / "Scripts" / "python.exe"
TRACK_A_MODELS_DIR = REPO_ROOT / "Datasets" / "track-a-models"
LYRICS_VENV_PYTHON = REPO_ROOT / ".venv-lyrics" / "Scripts" / "python.exe"

SLOTS_PER_BEAT = 4  # 16th-note grid: 4 slots = 1 quarter-note beat
VOCAL_OCTAVE_AUTO_THRESHOLD = 71  # Median MIDI > B4 (71) -> shift down 1 octave (-12)
NO_PIANO_RMS_GATE = 0.03  # Piano stem RMS / original RMS below this warns to use Track B


class PianoSheetError(Exception):
    """Configuration, input parsing, or notation validation error."""


@dataclass(frozen=True)
class MeasureInfo:
    """Real-audio and score-grid metadata for a single measure."""

    index: int  # 0-based
    start_s: float
    end_s: float
    slot_start: int
    slot_end: int
    leading_rest_slots: int
    trailing_rest_slots: int
    meter_num: int
    meter_den: int
    structure: str = ""

    @property
    def total_slots(self) -> int:
        return max(1, self.slot_end - self.slot_start)

    @property
    def active_slot_start(self) -> int:
        return self.slot_start + self.leading_rest_slots

    @property
    def active_slot_end(self) -> int:
        return max(self.active_slot_start + 1, self.slot_end - self.trailing_rest_slots)

    @property
    def active_ql(self) -> float:
        return max(0.25, (self.active_slot_end - self.active_slot_start) / SLOTS_PER_BEAT)

    @property
    def local_bpm(self) -> float:
        dur_s = self.end_s - self.start_s
        if dur_s <= 1e-4:
            return 120.0
        bpm = 60.0 * self.active_ql / dur_s
        return max(30.0, min(260.0, round(bpm, 3)))


@dataclass(frozen=True)
class ParsedChord:
    """Parsed Harte chord label with optional inversion/slash bass."""

    symbol: str
    root_name: str
    root_pc: int
    quality: str
    intervals: tuple[int, ...]
    bass_name: str | None
    bass_pc: int
    music21_kind: str
    is_rest: bool = False


@dataclass
class ScoreNote:
    """Logical quantized note on the 16th-note grid (before barline splitting)."""

    slot_on: int
    slot_off: int
    midi: int
    staff: str  # "Vocal", "RH", or "LH"
    velocity: int = 80
    source: str = "detected"
    reason: str | None = None
    spelling: tuple[str, int, int] | None = None  # (step, alter, octave)
    voice: int = 1  # 1 (upper/primary) or 2 (lower/secondary) within staff
    pedal_slot_off: int | None = None  # CC64 pedal-extended slot_off (Track A)
    fingering: int | None = None  # 1..5 when fingering annotations are enabled

    @property
    def dur_slots(self) -> int:
        return self.slot_off - self.slot_on

    @property
    def quarter_length(self) -> float:
        return self.dur_slots / SLOTS_PER_BEAT


@dataclass(frozen=True)
class ChordEvent:
    """Chord symbol event placed on the score grid."""

    slot: int
    measure_index: int
    chord: ParsedChord
    respec_root: str
    respec_bass: str | None
    source: str = "detected"


@dataclass(frozen=True)
class SectionMarker:
    """Form section marker displayed as a rehearsal mark."""

    measure_index: int
    label: str


@dataclass
class SongBlueprint:
    """Unified intermediate representation feeding engraving and arrangement."""

    song_id: str
    title: str
    audio_path: Path | None
    bpm: float
    meter_num: int
    meter_den: int
    key_tonic: str
    key_mode: str
    measures: list[MeasureInfo]
    vocal_notes: list[ScoreNote]
    ins_notes: list[ScoreNote]
    chords: list[ChordEvent]
    sections: list[SectionMarker]
    vocal_octave_shift: int = 0
    metadata: dict = field(default_factory=dict)
