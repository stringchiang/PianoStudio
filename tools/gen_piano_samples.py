#!/usr/bin/env python3
"""Generate and verify the static 30-key MuseScore piano sample bank."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import librosa
import music21
from music21 import dynamics, instrument, meter, note, stream, tempo
import numpy as np
import soundfile as sf


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pianosheet.common import (
    get_ffmpeg_exe,
    get_musescore_exe,
    subprocess_text_kwargs,
)


DEFAULT_OUT_DIR = REPO_ROOT / "pianosheet" / "ui_static" / "samples" / "piano"
ANCHOR_MIDIS: tuple[int, ...] = tuple(range(21, 109, 3))  # 30 notes: A0 (21) .. C8 (108)
SAMPLE_RATE = 44100
MAX_BANK_BYTES = 2_000_000


def trim_and_normalize_note(
    mono: np.ndarray,
    sr: int = SAMPLE_RATE,
    max_s: float = 2.6,
    fade_out_s: float = 0.15,
) -> np.ndarray:
    """Trim leading silence, apply tail fade-out, and peak-normalize to -3 dBFS."""
    arr = np.asarray(mono, dtype=np.float32)
    if arr.ndim != 1:
        raise ValueError("mono must be a 1D array")

    threshold = 10 ** (-50.0 / 20.0)
    audible = np.flatnonzero(np.abs(arr) >= threshold)
    if audible.size == 0:
        raise RuntimeError("Rendered note slice is silent")

    pre_attack = int(round(0.002 * sr))
    start = max(0, int(audible[0]) - pre_attack)
    max_samples = int(round(max_s * sr))
    arr = arr[start : start + max_samples].copy()

    fade_samples = min(len(arr), int(round(fade_out_s * sr)))
    if fade_samples > 0:
        fade = np.linspace(1.0, 0.0, fade_samples, dtype=np.float32)
        arr[-fade_samples:] *= fade

    peak = float(np.max(np.abs(arr))) if arr.size else 0.0
    if peak <= 0.0:
        raise RuntimeError("Rendered note slice is silent")

    target_peak = 10 ** (-3.0 / 20.0)
    arr *= np.float32(target_peak / peak)
    return np.asarray(arr, dtype=np.float32)


def _build_score() -> music21.stream.Score:
    score = stream.Score()
    part = stream.Part(instrument.Piano())

    for idx, midi in enumerate(ANCHOR_MIDIS):
        measure_number = idx * 2 + 1
        measure = stream.Measure(number=measure_number)

        if idx == 0:
            measure.insert(0, tempo.MetronomeMark(number=60))
            measure.insert(0, meter.TimeSignature("4/4"))
            measure.insert(0, dynamics.Dynamic("mf"))

        pitched_note = note.Note(midi)
        pitched_note.quarterLength = 4.0
        pitched_note.volume.velocity = 80
        measure.append(pitched_note)

        rest_measure = stream.Measure(number=measure_number + 1)
        rest_measure.append(note.Rest(quarterLength=4.0))

        part.append(measure)
        part.append(rest_measure)

    score.insert(0, part)
    return score


def generate_bank(
    out_dir: Path = DEFAULT_OUT_DIR,
    bitrate: str = "64k",
) -> dict:
    """Render, encode, and atomically write the piano bank and manifest."""
    ms_exe = get_musescore_exe()
    if not ms_exe or not Path(ms_exe).is_file():
        raise RuntimeError(f"MuseScore 4 is not installed ({ms_exe})")

    ffmpeg_exe = get_ffmpeg_exe()
    if not ffmpeg_exe:
        raise RuntimeError("ffmpeg is not installed or could not be located")

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    mp3_blobs: list[bytes] = []
    notes: list[dict[str, int]] = []
    offset = 0

    with tempfile.TemporaryDirectory(prefix="piano_samples_") as tmp_dir_name:
        tmp_dir = Path(tmp_dir_name)
        xml_path = tmp_dir / "piano_anchors.musicxml"
        wav_path = tmp_dir / "piano_anchors.wav"

        score = _build_score()
        score.write("musicxml", fp=str(xml_path))

        result = subprocess.run(
            [str(ms_exe), "-o", str(wav_path), str(xml_path)],
            capture_output=True,
            text=True,
            timeout=300,
            **subprocess_text_kwargs(),
        )
        if result.returncode != 0:
            details = (result.stderr or result.stdout or "").strip()
            raise RuntimeError(
                "MuseScore failed to render the piano score"
                + (f": {details[:400]}" if details else "")
            )
        if not wav_path.is_file():
            raise RuntimeError("MuseScore did not produce a rendered WAV file")

        rendered, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
        mono = np.asarray(rendered.mean(axis=1), dtype=np.float32)

        if sr != SAMPLE_RATE:
            mono = np.asarray(
                librosa.resample(mono, orig_sr=sr, target_sr=SAMPLE_RATE),
                dtype=np.float32,
            )
            sr = SAMPLE_RATE

        for idx, midi in enumerate(ANCHOR_MIDIS):
            start = max(0, int((idx * 8.0 - 0.01) * sr))
            end = min(len(mono), int((idx * 8.0 + 3.2) * sr))
            window = mono[start:end]

            processed = trim_and_normalize_note(window, sr)

            input_wav = tmp_dir / f"note_{idx:02d}.wav"
            output_mp3 = tmp_dir / f"note_{idx:02d}.mp3"
            sf.write(str(input_wav), processed, SAMPLE_RATE, subtype="PCM_16")

            encode_result = subprocess.run(
                [
                    str(ffmpeg_exe),
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(input_wav),
                    "-ac",
                    "1",
                    "-ar",
                    "44100",
                    "-codec:a",
                    "libmp3lame",
                    "-b:a",
                    bitrate,
                    str(output_mp3),
                ],
                capture_output=True,
                text=True,
                timeout=120,
                **subprocess_text_kwargs(),
            )
            if encode_result.returncode != 0:
                details = (encode_result.stderr or encode_result.stdout or "").strip()
                raise RuntimeError(
                    f"ffmpeg failed to encode MIDI {midi}"
                    + (f": {details[:400]}" if details else "")
                )

            blob = output_mp3.read_bytes()
            if not blob:
                raise RuntimeError(f"Encoded MP3 for MIDI {midi} is empty")

            mp3_blobs.append(blob)
            notes.append({"midi": midi, "offset": offset, "length": len(blob)})
            offset += len(blob)

    bank_data = b"".join(mp3_blobs)
    total_bytes = len(bank_data)
    if total_bytes > MAX_BANK_BYTES:
        raise RuntimeError(
            f"Piano bank is {total_bytes} bytes, exceeding the {MAX_BANK_BYTES}-byte limit"
        )

    manifest = {
        "version": 1,
        "format": "audio/mpeg",
        "sample_rate": SAMPLE_RATE,
        "bank": "piano_bank.bin",
        "notes": notes,
    }

    bank_path = out_dir / "piano_bank.bin"
    bank_tmp = out_dir / "piano_bank.bin.tmp"
    bank_tmp.write_bytes(bank_data)
    os.replace(bank_tmp, bank_path)

    manifest_path = out_dir / "manifest.json"
    manifest_tmp = out_dir / "manifest.json.tmp"
    manifest_tmp.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    os.replace(manifest_tmp, manifest_path)

    return {
        "out_dir": str(out_dir),
        "count": len(notes),
        "total_bytes": total_bytes,
        "bitrate": bitrate,
    }


def verify_piano_sample_bank(
    samples_dir: Path = DEFAULT_OUT_DIR,
    max_bytes: int = MAX_BANK_BYTES,
) -> list[str]:
    """Return human-readable validation errors; an empty list means PASS."""
    samples_dir = Path(samples_dir)
    manifest_path = samples_dir / "manifest.json"
    bank_path = samples_dir / "piano_bank.bin"
    errors: list[str] = []

    bank_data: bytes | None = None
    bin_size = 0
    if not bank_path.is_file():
        errors.append(f"Missing piano bank: {bank_path}")
    else:
        bin_size = bank_path.stat().st_size
        if not 0 < bin_size <= max_bytes:
            errors.append(
                f"Invalid piano bank size {bin_size}; expected 0 < size <= {max_bytes}"
            )
        bank_data = bank_path.read_bytes()

    if not manifest_path.is_file():
        errors.append(f"Missing manifest: {manifest_path}")
        return errors

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"Cannot read manifest JSON: {exc}")
        return errors

    if not isinstance(manifest, dict):
        errors.append("Manifest must be a JSON object")
        return errors

    expected_fields = {
        "version": 1,
        "format": "audio/mpeg",
        "sample_rate": 44100,
        "bank": "piano_bank.bin",
    }
    for field, expected in expected_fields.items():
        if manifest.get(field) != expected:
            errors.append(
                f"Invalid manifest field {field!r}: expected {expected!r}, got {manifest.get(field)!r}"
            )

    notes = manifest.get("notes")
    if not isinstance(notes, list):
        errors.append("Manifest notes must be a list")
        notes = []

    midis = [entry.get("midi") if isinstance(entry, dict) else None for entry in notes]
    if midis != list(ANCHOR_MIDIS):
        errors.append(f"Manifest MIDIs must be exactly {list(ANCHOR_MIDIS)}, got {midis}")

    expected_offset = 0
    for idx, entry in enumerate(notes):
        label = f"notes[{idx}]"
        if not isinstance(entry, dict):
            errors.append(f"{label} must be an object")
            continue

        midi = entry.get("midi")
        if isinstance(midi, int):
            label = f"notes[{idx}] (MIDI {midi})"
        offset = entry.get("offset")
        length = entry.get("length")

        valid_offset = isinstance(offset, int) and not isinstance(offset, bool) and offset >= 0
        valid_length = isinstance(length, int) and not isinstance(length, bool) and length > 0

        if not valid_offset:
            errors.append(f"{label}: offset must be a non-negative integer")
        if not valid_length:
            errors.append(f"{label}: length must be a positive integer")
        if not valid_offset or not valid_length:
            continue

        slice_end = offset + length
        if offset != expected_offset:
            relation = "overlaps" if offset < expected_offset else "has gap before"
            errors.append(f"{label}: {relation} expected offset {expected_offset} (got {offset})")
        expected_offset = slice_end

        if slice_end > bin_size:
            errors.append(f"{label}: slice ends at {slice_end}, beyond bank size {bin_size}")
            continue

        if bank_data is None:
            continue

        slice_data = bank_data[offset:slice_end]
        if not slice_data:
            errors.append(f"{label}: empty MP3 slice")
            continue

        frame_pos = 0
        if slice_data.startswith(b"ID3"):
            if len(slice_data) < 10:
                errors.append(f"{label}: truncated ID3v2 header")
                continue
            tag_size = (
                ((slice_data[6] & 0x7F) << 21)
                | ((slice_data[7] & 0x7F) << 14)
                | ((slice_data[8] & 0x7F) << 7)
                | (slice_data[9] & 0x7F)
            )
            frame_pos = 10 + tag_size
        has_valid_mpeg_frame = False
        if frame_pos + 4 <= len(slice_data):
            b0, b1, b2 = slice_data[frame_pos], slice_data[frame_pos + 1], slice_data[frame_pos + 2]
            mpeg_ver = (b1 >> 3) & 0x03
            layer = (b1 >> 1) & 0x03
            bitrate_idx = (b2 >> 4) & 0x0F
            sr_idx = (b2 >> 2) & 0x03
            has_valid_mpeg_frame = (
                b0 == 0xFF
                and (b1 & 0xE0) == 0xE0
                and mpeg_ver != 1
                and layer != 0
                and bitrate_idx not in (0, 15)
                and sr_idx != 3
            )
        if not has_valid_mpeg_frame:
            errors.append(f"{label}: slice lacks valid MPEG audio frame header after ID3 tag")
        elif not any(slice_data[frame_pos + 4 :]):
            errors.append(f"{label}: slice has zeroed MPEG payload")

    if bank_data is not None and not errors and expected_offset != bin_size:
        errors.append(f"Bank trailing bytes: covered {expected_offset} of {bin_size} bytes")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--bitrate", default="64k")
    parser.add_argument(
        "--verify",
        action="store_true",
        help="verify an existing sample bank instead of generating one",
    )
    args = parser.parse_args(argv)

    if args.verify:
        errors = verify_piano_sample_bank(args.out_dir)
        if errors:
            for error in errors:
                print(f"ERROR: {error}", file=sys.stderr)
            return 1
        print(f"PASS: piano sample bank in {args.out_dir}")
        return 0

    summary = generate_bank(args.out_dir, bitrate=args.bitrate)
    print(json.dumps(summary, indent=2))

    errors = verify_piano_sample_bank(args.out_dir)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1

    print(f"PASS: verified {summary['count']} piano samples ({summary['total_bytes'] / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
