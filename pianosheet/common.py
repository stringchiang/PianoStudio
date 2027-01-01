"""Shared constants, error types, and core data structures for PianoSheet v2."""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

APP_VERSION: str = "2.0.0"

REPO_ROOT = Path(__file__).resolve().parent.parent
MUSESCORE_EXE = Path(r"C:\Program Files\MuseScore 4\bin\MuseScore4.exe")
SS2_VENV_PYTHON = REPO_ROOT / ".venv-sheetsage2" / "Scripts" / "python.exe"
SS2_SNAPSHOT_DIR = REPO_ROOT / "Datasets" / "sheetsage2" / "SheetSage2"
TRACK_A_VENV_PYTHON = REPO_ROOT / ".venv-track-a" / "Scripts" / "python.exe"
TRACK_A_MODELS_DIR = REPO_ROOT / "Datasets" / "track-a-models"
LYRICS_VENV_PYTHON = REPO_ROOT / ".venv-lyrics" / "Scripts" / "python.exe"
UNIFIED_VENV_PYTHON = (
    REPO_ROOT
    / ".venv"
    / ("Scripts" if sys.platform == "win32" else "bin")
    / ("python.exe" if sys.platform == "win32" else "python")
)


def _env_path(var_name: str, default: Path) -> Path:
    val = os.environ.get(var_name, "").strip()
    return Path(val) if val else default


def get_app_dir() -> Path:
    """Return the application root directory (env PIANOSHEET_APP_DIR else REPO_ROOT)."""
    return _env_path("PIANOSHEET_APP_DIR", REPO_ROOT)


def get_data_dir() -> Path:
    """Return the writable data directory (env PIANOSHEET_DATA_DIR else REPO_ROOT/results)."""
    return _env_path("PIANOSHEET_DATA_DIR", REPO_ROOT / "results")


def get_guide_dir() -> Path:
    """Return the guide assets directory (env PIANOSHEET_GUIDE_DIR else REPO_ROOT/Docs/guide)."""
    return _env_path("PIANOSHEET_GUIDE_DIR", REPO_ROOT / "Docs" / "guide")


def get_python_exe(role: str) -> Path:
    """Return the worker Python executable for the given role.

    Resolution precedence:
    1. ``PIANOSHEET_PYTHON_EXE`` environment override (portable desktop / custom env).
    2. Role-specific legacy venv (``.venv-track-a``, ``.venv-sheetsage2``, ``.venv-lyrics``) if present.
    3. Unified repo ``.venv`` (``UNIFIED_VENV_PYTHON``) if present (single-venv GitHub install).
    4. Role-specific default path (so callers report an actionable path if no venv exists).
    """
    role_map = {
        "track_a": TRACK_A_VENV_PYTHON,
        "sheetsage2": SS2_VENV_PYTHON,
        "lyrics": LYRICS_VENV_PYTHON,
    }
    if role not in role_map:
        raise ValueError(f"Unknown python role {role!r}; expected one of {tuple(role_map)}")
    env_val = os.environ.get("PIANOSHEET_PYTHON_EXE", "").strip()
    if env_val:
        return Path(env_val)
    role_path = role_map[role]
    if role_path.is_file():
        return role_path
    if UNIFIED_VENV_PYTHON.is_file():
        return UNIFIED_VENV_PYTHON
    return role_path


def get_musescore_exe() -> Path:
    """Return the MuseScore 4 executable path."""
    return _env_path("PIANOSHEET_MUSESCORE_EXE", MUSESCORE_EXE)


def get_ss2_snapshot_dir() -> Path:
    """Return the SheetSage2 model snapshot directory."""
    return _env_path("PIANOSHEET_SS2_DIR", SS2_SNAPSHOT_DIR)


def get_track_a_models_dir() -> Path:
    """Return the Track A models directory."""
    return _env_path("PIANOSHEET_TRACK_A_MODELS_DIR", TRACK_A_MODELS_DIR)


def get_ffmpeg_exe() -> str:
    """Return ffmpeg command or bundled executable path."""
    env_val = os.environ.get("PIANOSHEET_FFMPEG_EXE", "").strip()
    if env_val:
        return env_val
    bundled = get_app_dir() / "runtime" / "ffmpeg" / "ffmpeg.exe"
    if bundled.is_file():
        return str(bundled)
    return "ffmpeg"


def subprocess_windowless_kwargs() -> dict[str, int]:
    """Return subprocess kwargs suppressing Windows console windows."""
    if sys.platform == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def subprocess_text_kwargs() -> dict[str, object]:
    """Return UTF-8 text decoding and windowless kwargs for subprocess.run."""
    return {"encoding": "utf-8", "errors": "replace", **subprocess_windowless_kwargs()}


def detect_torch_device(requested: str = "auto", torch_mod=None) -> str:
    """Resolve 'cuda' or 'cpu' safely with cached-env fast path and CUDA smoke check."""
    req = (requested or "auto").strip().lower()
    if req == "cpu":
        return "cpu"
    if req == "auto" and torch_mod is None:
        cached = os.environ.get("PIANOSHEET_RESOLVED_DEVICE", "").strip().lower()
        if cached in ("cuda", "cpu"):
            return cached
    if torch_mod is None:
        try:
            import torch as torch_mod  # type: ignore[no-redef]
        except Exception as exc:
            print(f"[warn] torch unavailable ({exc}); falling back to cpu", file=sys.stderr)
            return "cpu"
    try:
        if torch_mod.cuda.is_available():
            torch_mod.zeros(1, device="cuda")
            return "cuda"
    except Exception as exc:
        print(f"[warn] CUDA smoke check failed ({exc}); falling back to cpu", file=sys.stderr)
    return "cpu"


def probe_hardware_subprocess(python_exe: Path | None = None, timeout_s: int = 45) -> dict[str, object]:
    """Probe CUDA availability and GPU name in a short-lived child process."""
    exe = str(python_exe) if python_exe is not None else sys.executable
    offline_mode = os.environ.get("HF_HUB_OFFLINE", "").strip() == "1"
    probe_code = (
        "import json\n"
        "dev, name = 'cpu', None\n"
        "try:\n"
        "    import torch\n"
        "    if torch.cuda.is_available():\n"
        "        torch.zeros(1, device='cuda')\n"
        "        dev = 'cuda'\n"
        "        name = torch.cuda.get_device_name(0)\n"
        "except Exception:\n"
        "    dev, name = 'cpu', None\n"
        "print(json.dumps({'device': dev, 'gpu_name': name}))\n"
    )
    device = "cpu"
    gpu_name: str | None = None
    try:
        proc = subprocess.run(
            [exe, "-c", probe_code],
            capture_output=True,
            timeout=timeout_s,
            check=False,
            **subprocess_text_kwargs(),
        )
        raw_out = (proc.stdout or "").strip()
        if proc.returncode != 0:
            err_lines = (proc.stderr or "").strip().splitlines()
            detail = err_lines[-1][:200] if err_lines else ""
            suffix = f" ({detail})" if detail else ""
            print(
                f"[warn] hardware probe failed: exit code {proc.returncode}{suffix}; falling back to cpu",
                file=sys.stderr,
            )
        elif not raw_out:
            print(
                "[warn] hardware probe failed: empty output; falling back to cpu",
                file=sys.stderr,
            )
        else:
            payload = None
            try:
                payload = json.loads(raw_out)
            except json.JSONDecodeError:
                for line in reversed(raw_out.splitlines()):
                    line = line.strip()
                    if line.startswith("{") and line.endswith("}"):
                        try:
                            payload = json.loads(line)
                            break
                        except json.JSONDecodeError:
                            continue
            if not isinstance(payload, dict):
                print(
                    "[warn] hardware probe failed: could not parse JSON output; falling back to cpu",
                    file=sys.stderr,
                )
            elif payload.get("device") == "cuda":
                device = "cuda"
                raw_name = payload.get("gpu_name")
                gpu_name = raw_name if isinstance(raw_name, str) and raw_name.strip() else None
    except subprocess.TimeoutExpired:
        print(
            f"[warn] hardware probe failed: timed out after {timeout_s}s; falling back to cpu",
            file=sys.stderr,
        )
        device = "cpu"
        gpu_name = None
    except FileNotFoundError:
        print(
            f"[warn] hardware probe failed: executable not found ({exe}); falling back to cpu",
            file=sys.stderr,
        )
        device = "cpu"
        gpu_name = None
    except Exception as exc:
        print(
            f"[warn] hardware probe failed: {type(exc).__name__}: {exc}; falling back to cpu",
            file=sys.stderr,
        )
        device = "cpu"
        gpu_name = None
    return {"device": device, "gpu_name": gpu_name, "offline_mode": offline_mode}


def get_hardware_info(torch_mod=None) -> dict[str, object]:
    """Return resolved hardware/offline info, reading cached env vars without importing torch."""
    offline_mode = os.environ.get("HF_HUB_OFFLINE", "").strip() == "1"
    if torch_mod is None:
        cached = os.environ.get("PIANOSHEET_RESOLVED_DEVICE", "").strip().lower()
        if cached in ("cuda", "cpu"):
            raw_name = os.environ.get("PIANOSHEET_GPU_NAME", "").strip()
            gpu_name = raw_name if (cached == "cuda" and raw_name) else None
            return {"device": cached, "gpu_name": gpu_name, "offline_mode": offline_mode}
    device = detect_torch_device("auto", torch_mod=torch_mod)
    gpu_name: str | None = None
    if device == "cuda":
        mod = torch_mod if torch_mod is not None else sys.modules.get("torch")
        if mod is not None:
            try:
                name = mod.cuda.get_device_name(0)
                if isinstance(name, str) and name.strip():
                    gpu_name = name
            except Exception:
                gpu_name = None
    return {"device": device, "gpu_name": gpu_name, "offline_mode": offline_mode}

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
    arpeggiate: bool = False
    arpeggiate_dir: str | None = None  # "normal" (up) | "down" | None
    rolled_group_id: int | None = None  # Shared ID for notes folded into a rolled chord
    tuplet_beat_slot: int | None = None  # Beat-start global slot (multiple of SLOTS_PER_BEAT)
    tuplet_sub_on: int | None = None  # 0, 1, 2
    tuplet_sub_dur: int | None = None  # 1, 2, 3
    tuplet_ratio: tuple[int, int] | None = None  # (3, 2)

    @property
    def dur_slots(self) -> int:
        return self.slot_off - self.slot_on

    @property
    def exact_start_ql(self) -> Fraction:
        if (
            self.tuplet_ratio == (3, 2)
            and self.tuplet_beat_slot is not None
            and self.tuplet_sub_on is not None
        ):
            return Fraction(self.tuplet_beat_slot, SLOTS_PER_BEAT) + Fraction(self.tuplet_sub_on, 3)
        return Fraction(self.slot_on, SLOTS_PER_BEAT)

    @property
    def exact_end_ql(self) -> Fraction:
        if (
            self.tuplet_ratio == (3, 2)
            and self.tuplet_beat_slot is not None
            and self.tuplet_sub_on is not None
            and self.tuplet_sub_dur is not None
        ):
            return Fraction(self.tuplet_beat_slot, SLOTS_PER_BEAT) + Fraction(
                self.tuplet_sub_on + self.tuplet_sub_dur, 3
            )
        return Fraction(self.slot_off, SLOTS_PER_BEAT)

    @property
    def quarter_length(self) -> float:
        return float(self.exact_end_ql - self.exact_start_ql)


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


_WIN_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_FORBIDDEN_SONG_ID_CHARS = frozenset('/\\:"\'<>|*?;\x00') - {";"}


def file_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Return the hex SHA-256 digest of a file, streaming in chunks."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def validate_song_id(song_id: str) -> str:
    """Validate that song_id is a single safe path segment on Windows and POSIX."""
    if (
        not isinstance(song_id, str)
        or not song_id
        or song_id != song_id.strip()
        or song_id in {".", ".."}
        or song_id.startswith(".")
        or ".." in song_id
    ):
        raise PianoSheetError(f"Invalid song_id: {song_id!r}")
    if any((c in _FORBIDDEN_SONG_ID_CHARS or ord(c) < 32) for c in song_id):
        raise PianoSheetError(f"Invalid song_id: {song_id!r}")
    p = Path(song_id)
    if p.is_absolute() or p.drive or len(p.parts) != 1:
        raise PianoSheetError(f"Invalid song_id: {song_id!r}")
    stem = song_id.split(".", 1)[0].upper()
    if stem in _WIN_RESERVED_NAMES:
        raise PianoSheetError(f"Invalid song_id: {song_id!r}")
    return song_id


def safe_song_dir(base_dir: Path, song_id: str) -> Path:
    """Validate song_id and return a resolved child directory strictly inside base_dir."""
    validate_song_id(song_id)
    base = base_dir.resolve()
    target = (base / song_id).resolve()
    if target == base or target.parent != base or not target.is_relative_to(base):
        raise PianoSheetError(f"song_id escapes output directory: {song_id!r}")
    return target
