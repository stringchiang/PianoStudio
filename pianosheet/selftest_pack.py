"""Self-tests for score_assets.py and song_pack.py (.pianosheet.zip Schema v1).

Usage:
    python -m pianosheet.selftest_pack
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
import wave
import zipfile

from pianosheet.common import APP_VERSION, PianoSheetError, subprocess_text_kwargs


def _write_tone_wav(path: Path, freq: float = 440.0, duration_s: float = 0.25, sr: int = 16000) -> None:
    """Write a short valid mono PCM16 WAV file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    n_frames = int(duration_s * sr)
    frames = bytearray()
    for i in range(n_frames):
        sample = int(8000.0 * math.sin(2.0 * math.pi * freq * (i / sr)))
        frames.extend(struct.pack("<h", sample))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))


_MINIMAL_MUSICXML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list>
    <score-part id="P1"><part-name>Piano</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>4</divisions>
        <time><beats>4</beats><beat-type>4</beat-type></time>
      </attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><type>quarter</type><staff>1</staff></note>
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>4</duration><type>quarter</type><staff>1</staff></note>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>4</duration><type>quarter</type><staff>1</staff></note>
      <note><pitch><step>F</step><octave>4</octave></pitch><duration>4</duration><type>quarter</type><staff>1</staff></note>
    </measure>
  </part>
</score-partwise>
""".encode("utf-8")


def _write_fake_pdf(path: Path, tag: str = "pdf") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(f"%PDF-1.4\n%{tag}\n%%EOF\n".encode("ascii"))


def _write_fake_mp3(path: Path, tag: str = "mp3") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"ID3\x03\x00\x00\x00\x00\x00\x00" + tag.encode("ascii"))


def _write_fake_mid(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x01\xe0")


def _make_sample_lyrics(revision: int = 2, grid_source: str = "track_b") -> dict:
    return {
        "schema_version": 1,
        "revision": revision,
        "grid_source": grid_source,
        "mode": grid_source,
        "syllables": [
            {
                "id": "sy_0",
                "line_id": "ln_0",
                "measure_index": 0,
                "slot_on": 0,
                "text": "Hel",
                "syllabic": "begin",
                "start_s": 0.0,
                "end_s": 0.5,
            },
            {
                "id": "sy_1",
                "line_id": "ln_0",
                "measure_index": 0,
                "slot_on": 4,
                "text": f"lo{revision}",
                "syllabic": "end",
                "start_s": 0.5,
                "end_s": 1.0,
            },
        ],
        "cue_phrases": [
            {
                "line_id": "ln_0",
                "measure_index": 0,
                "slot_on": 0,
                "start_s": 0.0,
                "end_s": 1.0,
                "text": f"Hello rev {revision}",
            }
        ],
    }


def _create_full_song_fixture(
    results_root: Path,
    song_id: str = "demo_song",
    *,
    include_track_b: bool = True,
    include_sync_map: bool = True,
    include_variants: bool = True,
    include_stems: bool = True,
    include_lyrics: bool = True,
    lyrics_revision: int = 2,
) -> None:
    # Track A
    ta_dir = results_root / "v2-track-a" / song_id
    ta_dir.mkdir(parents=True, exist_ok=True)
    _write_tone_wav(ta_dir / f"{song_id}.piano.wav", 440.0)
    _write_tone_wav(ta_dir / f"{song_id}.compare.wav", 523.25)
    (ta_dir / f"{song_id}.piano.musicxml").write_bytes(_MINIMAL_MUSICXML)
    _write_fake_pdf(ta_dir / f"{song_id}.piano.pdf", "ta_piano")
    _write_fake_mid(ta_dir / f"{song_id}.piano.mid")
    if include_sync_map:
        (ta_dir / "sync_map.json").write_text(
            json.dumps(
                {
                    "bpm": 120,
                    "bpm_raw": 120.0,
                    "compare_shift_s": 0.0,
                    "measures": [
                        {
                            "index": 0,
                            "score_start_wn": 0.0,
                            "score_end_wn": 1.0,
                            "active_start_wn": 0.0,
                            "active_end_wn": 1.0,
                            "audio_start_s": 0.0,
                            "audio_end_s": 2.0,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
    (ta_dir / "report.json").write_text(
        json.dumps(
            {
                "title": "Demo Song",
                "key": "C major",
                "bpm": 120,
                "bpm_raw": 120.0,
                "meter": "4/4",
                "n_measures": 1,
                "violations": [],
                "roundtrip": {"piano": {"ok": True}},
                "separation": {"rms_ratio": 0.42, "mode": "piano"},
                "grid_source": "sheetsage2",
                "hand_split": {"lh_notes": 4, "rh_notes": 8},
                "outputs": {"piano_pdf": {"pages": 2}, "compare_wav": {"shift_s": 0.0}},
            }
        ),
        encoding="utf-8",
    )

    # Track B
    if include_track_b:
        tb_dir = results_root / "v2-track-b" / song_id
        tb_dir.mkdir(parents=True, exist_ok=True)
        _write_tone_wav(tb_dir / f"{song_id}.piano.wav", 330.0)
        _write_tone_wav(tb_dir / f"{song_id}.compare.wav", 392.0)
        (tb_dir / f"{song_id}.piano.musicxml").write_bytes(_MINIMAL_MUSICXML)
        (tb_dir / f"{song_id}.leadsheet.musicxml").write_bytes(_MINIMAL_MUSICXML)
        _write_fake_pdf(tb_dir / f"{song_id}.piano.pdf", "tb_piano")
        _write_fake_pdf(tb_dir / f"{song_id}.leadsheet.pdf", "tb_lead")
        _write_fake_mid(tb_dir / f"{song_id}.piano.mid")
        _write_fake_mid(tb_dir / f"{song_id}.leadsheet.mid")
        if include_sync_map:
            (tb_dir / "sync_map.json").write_text(
                json.dumps(
                    {
                        "bpm": 120,
                        "bpm_raw": 120.0,
                        "compare_shift_s": 0.0,
                        "measures": [
                            {
                                "index": 0,
                                "score_start_wn": 0.0,
                                "score_end_wn": 1.0,
                                "active_start_wn": 0.0,
                                "active_end_wn": 1.0,
                                "audio_start_s": 0.0,
                                "audio_end_s": 2.0,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
        (tb_dir / "report.json").write_text(
            json.dumps(
                {
                    "title": "Demo Song",
                    "key": "C major",
                    "bpm": 120,
                    "bpm_raw": 120.0,
                    "meter": "4/4",
                    "n_measures": 1,
                    "violations": [{"code": "v1"}],
                    "roundtrip": {"leadsheet": {"ok": True}, "piano": {"ok": True}},
                    "vocal_octave_shift": -1,
                    "n_slash_chords": 3,
                    "sections": ["Verse", "Chorus"],
                    "outputs": {
                        "piano_pdf": {"pages": 3},
                        "leadsheet_pdf": {"pages": 1},
                        "compare_wav": {"shift_s": 0.0},
                    },
                }
            ),
            encoding="utf-8",
        )

    # Variants
    if include_variants:
        vkey = "solo_novice__C__f0"
        vdir = results_root / "v2-variants" / song_id / vkey
        vdir.mkdir(parents=True, exist_ok=True)
        _write_tone_wav(vdir / f"{song_id}.piano.wav", 493.88)
        _write_tone_wav(vdir / f"{song_id}.compare.wav", 587.33)
        (vdir / f"{song_id}.piano.musicxml").write_bytes(_MINIMAL_MUSICXML)
        _write_fake_pdf(vdir / f"{song_id}.piano.pdf", "var_piano")
        _write_fake_mid(vdir / f"{song_id}.piano.mid")
        (vdir / "sync_map.json").write_text(
            json.dumps(
                {
                    "bpm": 110,
                    "bpm_raw": 110.0,
                    "compare_shift_s": 0.0,
                    "measures": [
                        {
                            "index": 0,
                            "score_start_wn": 0.0,
                            "score_end_wn": 1.0,
                            "active_start_wn": 0.0,
                            "active_end_wn": 1.0,
                            "audio_start_s": 0.0,
                            "audio_end_s": 2.2,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        (vdir / "report.json").write_text(
            json.dumps(
                {
                    "profile": "solo_novice",
                    "key_mode": "C",
                    "fingering": False,
                    "key": "C major",
                    "original_key": "G major",
                    "transpose_semitones": 5,
                    "meter": "4/4",
                    "bpm": 110,
                    "solo_source": "track_b_vocal",
                    "notes_lh": 2,
                    "notes_rh": 4,
                    "violations": [],
                    "roundtrip": {"piano": {"ok": True}},
                    "outputs": {
                        "piano_pdf": {"pages": 1},
                        "compare_wav": {"skipped": False},
                    },
                    "aliased_track_a": False,
                }
            ),
            encoding="utf-8",
        )

    # Stems
    if include_stems:
        stems_dir = results_root / "v2-track-a" / song_id / "stems"
        stems_dir.mkdir(parents=True, exist_ok=True)
        _write_fake_mp3(stems_dir / "vocals.mp3", "vocals")
        _write_fake_mp3(stems_dir / "piano.mp3", "piano")
        _write_fake_mp3(stems_dir / "band.mp3", "band")
        _write_fake_mp3(stems_dir / "no_piano.mp3", "no_piano")
        _write_fake_mp3(stems_dir / "no_vocals.mp3", "no_vocals")
        (stems_dir / "stems.json").write_text(
            json.dumps({"mode": "piano+band", "duration_s": 12.5, "has_band": True}),
            encoding="utf-8",
        )

    # Lyrics + revision-matched / stale PDFs
    if include_lyrics:
        lyr_dir = results_root / "v2-lyrics" / song_id
        pdf_cache = lyr_dir / "pdf_cache"
        pdf_cache.mkdir(parents=True, exist_ok=True)
        (lyr_dir / "lyrics.json").write_text(
            json.dumps(_make_sample_lyrics(revision=lyrics_revision, grid_source="track_b"), ensure_ascii=False),
            encoding="utf-8",
        )
        _write_fake_pdf(pdf_cache / f"a_piano_r{lyrics_revision}_l1.pdf", "a_lyr_current")
        _write_fake_pdf(pdf_cache / f"b_piano_r{max(0, lyrics_revision - 1)}_l1.pdf", "b_lyr_stale")
        _write_fake_pdf(pdf_cache / f"variant_solo_novice__C__f0_r{lyrics_revision}_l1.pdf", "v_lyr_current")


class SongPackTests(unittest.TestCase):
    def test_export_schema_v1_and_relative_paths(self) -> None:
        from pianosheet.song_pack import SCHEMA_VERSION, export_song_pack

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_full_song_fixture(root, "demo_song")
            res = export_song_pack("demo_song", root, audio_bitrate="160k")
            zip_path = Path(res["zip_path"])
            self.assertTrue(zip_path.is_file())
            self.assertFalse(res["cache_hit"])

            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("manifest.json", names)
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))

                # Top-level contract
                self.assertEqual(manifest["schema_version"], SCHEMA_VERSION)
                self.assertEqual(manifest["schema_version"], 1)
                self.assertEqual(manifest["app_version"], APP_VERSION)
                self.assertTrue(manifest["exported_at"])
                self.assertGreater(manifest["assets_total_bytes"], 0)

                song = manifest["song"]
                self.assertEqual(song["song_id"], "demo_song")
                self.assertEqual(song["title"], "Demo Song")
                self.assertTrue(song["has_track_a"])
                self.assertTrue(song["has_track_b"])
                self.assertTrue(song["has_lyrics"])
                self.assertEqual(song["lyrics_revision"], 2)
                self.assertEqual(song["lyrics_grid_source"], "track_b")
                self.assertEqual(song["lyrics_file"], "lyrics/lyrics.json")
                self.assertIn("lyrics/lyrics.json", names)

                # Track A metadata parity
                ta = song["track_a"]
                self.assertEqual(ta["rms_ratio"], 0.42)
                self.assertEqual(ta["sep_mode"], "piano")
                self.assertEqual(ta["grid_source"], "sheetsage2")
                self.assertEqual(ta["notes_lh"], 4)
                self.assertEqual(ta["notes_rh"], 8)
                self.assertEqual(ta["pdf_pages"], 2)
                self.assertTrue(ta["roundtrip_ok"])
                self.assertIn("piano_wav", ta["files"])
                self.assertIn("compare_wav", ta["files"])
                self.assertIn("sync_map", ta["files"])

                # Track B metadata parity
                tb = song["track_b"]
                self.assertEqual(tb["violations_count"], 1)
                self.assertEqual(tb["vocal_octave_shift"], -1)
                self.assertEqual(tb["n_slash_chords"], 3)
                self.assertEqual(tb["sections"], ["Verse", "Chorus"])
                self.assertEqual(tb["pdf_pages"], 3)
                self.assertEqual(tb["leadsheet_pages"], 1)
                self.assertTrue(tb["roundtrip_ok"])

                # Variant metadata parity
                vkey = "solo_novice__C__f0"
                self.assertIn(vkey, song["variants"])
                ve = song["variants"][vkey]
                self.assertEqual(ve["profile"], "solo_novice")
                self.assertEqual(ve["original_key"], "G major")
                self.assertEqual(ve["transpose_semitones"], 5)
                self.assertEqual(ve["solo_source"], "track_b_vocal")
                self.assertEqual(ve["compare_skipped"], False)
                self.assertEqual(ve["aliased_track_a"], False)

                # Stems policy: excludes no_piano / no_vocals
                stems = song["stems"]
                self.assertEqual(stems["mode"], "piano+band")
                self.assertEqual(stems["duration_s"], 12.5)
                self.assertTrue(stems["has_band"])
                self.assertEqual(set(stems["files"].keys()), {"vocals", "piano", "band"})
                for forbidden in ("stems/no_piano.mp3", "stems/no_vocals.mp3"):
                    self.assertNotIn(forbidden, names)

                # All referenced paths are safe relative paths and exist in zip
                for name in names:
                    self.assertNotIn(":", name)
                    self.assertNotIn("\\", name)
                    self.assertFalse(name.startswith("/"))
                    self.assertNotIn("..", name.split("/"))

                def check_files_dict(files_dict: dict[str, str]) -> None:
                    for rel in files_dict.values():
                        self.assertIn(rel, names)
                        self.assertNotIn(":", rel)
                        self.assertNotIn("\\", rel)
                        self.assertFalse(rel.startswith("/"))
                        self.assertNotIn("..", rel.split("/"))

                check_files_dict(ta["files"])
                check_files_dict(tb["files"])
                check_files_dict(ve["files"])
                check_files_dict(stems["files"])

    def test_synthesize_sync_map_when_missing(self) -> None:
        from pianosheet.song_pack import export_song_pack

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_full_song_fixture(root, "nosync", include_sync_map=False)
            res = export_song_pack("nosync", root)
            with zipfile.ZipFile(res["zip_path"], "r") as zf:
                names = set(zf.namelist())
                self.assertIn("track_a/sync_map.json", names)
                self.assertIn("track_b/sync_map.json", names)
                sm_a = json.loads(zf.read("track_a/sync_map.json").decode("utf-8"))
                sm_b = json.loads(zf.read("track_b/sync_map.json").decode("utf-8"))
                self.assertGreaterEqual(len(sm_a.get("measures", [])), 1)
                self.assertGreaterEqual(len(sm_b.get("measures", [])), 1)

    def test_shared_lyrics_injection_byte_identical_and_revision_pdf(self) -> None:
        from pianosheet.score_assets import inject_lyrics_for_score
        from pianosheet.song_pack import export_song_pack

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_full_song_fixture(root, "lyr_song", lyrics_revision=2)
            res = export_song_pack("lyr_song", root)
            expected_ta = inject_lyrics_for_score(
                _MINIMAL_MUSICXML,
                "track-a",
                "lyr_song.piano.musicxml",
                "lyr_song",
                root,
            )
            self.assertIsNotNone(expected_ta)
            with zipfile.ZipFile(res["zip_path"], "r") as zf:
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                song = manifest["song"]
                actual_ta = zf.read("track_a/piano_lyrics.musicxml")
                self.assertEqual(actual_ta, expected_ta)
                text_ta = actual_ta.decode("utf-8")
                self.assertTrue("<lyric" in text_ta or "Hello2" in text_ta)

                # Revision-matched PDFs included, stale r1 excluded
                self.assertEqual(song["track_a"]["files"].get("piano_pdf_lyrics"), "track_a/piano_lyrics.pdf")
                self.assertIn("track_a/piano_lyrics.pdf", zf.namelist())
                self.assertNotIn("piano_pdf_lyrics", song["track_b"]["files"])
                self.assertNotIn("track_b/piano_lyrics.pdf", zf.namelist())
                vkey = "solo_novice__C__f0"
                self.assertEqual(
                    song["variants"][vkey]["files"].get("piano_pdf_lyrics"),
                    f"variants/{vkey}/piano_lyrics.pdf",
                )
                self.assertIn(f"variants/{vkey}/piano_lyrics.pdf", zf.namelist())

    def test_compare_mp3_uses_joint_stereo_0(self) -> None:
        from pianosheet.song_pack import export_song_pack

        recorded_cmds: list[list[str]] = []

        def fake_run(cmd, *args, **kwargs):
            recorded_cmds.append(list(cmd))
            out_path = Path(cmd[-1])
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(b"ID3FAKE")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_full_song_fixture(
                root,
                "mp3_flags",
                include_track_b=False,
                include_variants=False,
                include_stems=False,
                include_lyrics=False,
            )
            with mock.patch("pianosheet.song_pack.subprocess.run", side_effect=fake_run):
                export_song_pack("mp3_flags", root, audio_bitrate="160k")

        compare_cmds = [c for c in recorded_cmds if "compare" in c[-1]]
        piano_cmds = [c for c in recorded_cmds if "piano" in c[-1]]
        self.assertGreaterEqual(len(compare_cmds), 1)
        self.assertGreaterEqual(len(piano_cmds), 1)
        for cmd in compare_cmds:
            self.assertIn("-codec:a", cmd)
            self.assertIn("libmp3lame", cmd)
            self.assertIn("-b:a", cmd)
            self.assertIn("160k", cmd)
            idx = cmd.index("-joint_stereo")
            self.assertEqual(cmd[idx + 1], "0")

    def test_fingerprint_cache_hit_and_invalidation(self) -> None:
        from pianosheet import song_pack

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_full_song_fixture(root, "cache_song", lyrics_revision=1)

            r1 = song_pack.export_song_pack("cache_song", root)
            self.assertFalse(r1["cache_hit"])

            r2 = song_pack.export_song_pack("cache_song", root)
            self.assertTrue(r2["cache_hit"])
            self.assertEqual(r1["fingerprint"], r2["fingerprint"])

            # Delete variant dir -> invalidates fingerprint & rebuilds without variant
            import shutil

            shutil.rmtree(root / "v2-variants" / "cache_song" / "solo_novice__C__f0")
            r3 = song_pack.export_song_pack("cache_song", root)
            self.assertFalse(r3["cache_hit"])
            self.assertNotEqual(r2["fingerprint"], r3["fingerprint"])
            with zipfile.ZipFile(r3["zip_path"], "r") as zf:
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                self.assertEqual(manifest["song"]["variants"], {})

            # Bump lyrics.json revision -> invalidates fingerprint & updates injected files
            time.sleep(0.02)
            lyr_path = root / "v2-lyrics" / "cache_song" / "lyrics.json"
            lyr_path.write_text(
                json.dumps(_make_sample_lyrics(revision=2, grid_source="track_b"), ensure_ascii=False),
                encoding="utf-8",
            )
            _write_fake_pdf(
                root / "v2-lyrics" / "cache_song" / "pdf_cache" / "a_piano_r2_l1.pdf",
                "a_lyr_r2",
            )
            r4 = song_pack.export_song_pack("cache_song", root)
            self.assertFalse(r4["cache_hit"])
            self.assertNotEqual(r3["fingerprint"], r4["fingerprint"])
            with zipfile.ZipFile(r4["zip_path"], "r") as zf:
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                self.assertEqual(manifest["song"]["lyrics_revision"], 2)
                self.assertIn("Hello2", zf.read("track_a/piano_lyrics.musicxml").decode("utf-8"))
                self.assertIn("track_a/piano_lyrics.pdf", zf.namelist())

            # Change APP_VERSION -> invalidates cache
            with mock.patch.object(song_pack, "APP_VERSION", "9.9.9"):
                r5 = song_pack.export_song_pack("cache_song", root)
                self.assertFalse(r5["cache_hit"])
                self.assertNotEqual(r4["fingerprint"], r5["fingerprint"])

    def test_song_pack_has_zero_werkzeug_import(self) -> None:
        code = (
            "import sys; "
            "import pianosheet.song_pack; "
            "bad = [m for m in ('werkzeug', 'pianosheet.ui') if m in sys.modules]; "
            "assert not bad, f'Forbidden imports loaded: {bad}'; "
            "print('OK')"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            check=False,
            **subprocess_text_kwargs(),
        )
        self.assertEqual(proc.returncode, 0, msg=f"stderr={proc.stderr} stdout={proc.stdout}")
        self.assertIn("OK", proc.stdout)

    def test_missing_optional_parts_and_no_tracks_error(self) -> None:
        from pianosheet.song_pack import export_song_pack

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_full_song_fixture(
                root,
                "only_a",
                include_track_b=False,
                include_variants=False,
                include_stems=False,
                include_lyrics=False,
            )
            res = export_song_pack("only_a", root)
            with zipfile.ZipFile(res["zip_path"], "r") as zf:
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                song = manifest["song"]
                self.assertTrue(song["has_track_a"])
                self.assertFalse(song["has_track_b"])
                self.assertFalse(song["has_lyrics"])
                self.assertIsNone(song["track_b"])
                self.assertIsNone(song["stems"])
                self.assertIsNone(song["lyrics_file"])
                self.assertEqual(song["variants"], {})

            with self.assertRaises(PianoSheetError):
                export_song_pack("does_not_exist", root)

    def test_atomic_output_leaves_no_tmp(self) -> None:
        from pianosheet.song_pack import export_song_pack

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_full_song_fixture(
                root,
                "atomic_song",
                include_track_b=False,
                include_variants=False,
                include_stems=False,
                include_lyrics=False,
            )
            export_song_pack("atomic_song", root)
            packs_dir = root / "v2-packs"
            leftover = [
                p.name
                for p in packs_dir.iterdir()
                if p.name.endswith(".tmp.zip") or p.name.endswith(".tmp.meta.json") or ".tmp" in p.name
            ]
            self.assertEqual(leftover, [])

    def test_rename_invalidates_pack_fingerprint(self) -> None:
        from pianosheet.score_assets import rename_song_metadata
        from pianosheet.simplify import PROFILE_LABELS
        from pianosheet.song_pack import compute_pack_fingerprint

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_full_song_fixture(root, "rename_fp_song")
            fp1, _ = compute_pack_fingerprint("rename_fp_song", root)
            rename_song_metadata("rename_fp_song", "Renamed Title", root, profile_labels=PROFILE_LABELS)
            fp2, _ = compute_pack_fingerprint("rename_fp_song", root)
            self.assertNotEqual(fp1, fp2)

    def test_resolve_prewarm_targets_dual_and_track_b_fallback(self) -> None:
        from pianosheet.song_pack import DEFAULT_PREWARM_OPTIONS, resolve_prewarm_targets

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Case 1: Dual track WITH raw_transkun.mid
            ta_dir = root / "v2-track-a" / "dual_song"
            tb_ss2 = root / "v2-track-b" / "dual_song" / "ss2"
            ta_dir.mkdir(parents=True, exist_ok=True)
            tb_ss2.mkdir(parents=True, exist_ok=True)
            (ta_dir / "report.json").write_text(json.dumps({"song_id": "dual_song"}), encoding="utf-8")
            (ta_dir / "raw_transkun.mid").write_bytes(b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x00\x60")
            (tb_ss2 / "events.json").write_text("{}", encoding="utf-8")
            (tb_ss2 / "playback.json").write_text("{}", encoding="utf-8")

            targets_default = resolve_prewarm_targets("dual_song", root, DEFAULT_PREWARM_OPTIONS)
            self.assertEqual(
                targets_default,
                [
                    ("accomp_novice", "original", True),
                    ("accomp_beginner", "original", True),
                ],
            )
            targets_wk = resolve_prewarm_targets(
                "dual_song", root, {**DEFAULT_PREWARM_OPTIONS, "white_key": True}
            )
            self.assertIn(("original", "c_am", False), targets_wk)
            self.assertIn(("accomp_novice", "c_am", True), targets_wk)
            self.assertIn(("accomp_beginner", "c_am", True), targets_wk)

            # Case 2: Track A report exists, NO raw_transkun.mid, Track B ss2 exists -> fallback to solo_novice/solo_beginner
            ta_no_raw = root / "v2-track-a" / "tb_only_song"
            tb_only_ss2 = root / "v2-track-b" / "tb_only_song" / "ss2"
            ta_no_raw.mkdir(parents=True, exist_ok=True)
            tb_only_ss2.mkdir(parents=True, exist_ok=True)
            (ta_no_raw / "report.json").write_text(json.dumps({"song_id": "tb_only_song"}), encoding="utf-8")
            (tb_only_ss2 / "events.json").write_text("{}", encoding="utf-8")
            (tb_only_ss2 / "playback.json").write_text("{}", encoding="utf-8")

            targets_fb = resolve_prewarm_targets("tb_only_song", root, DEFAULT_PREWARM_OPTIONS)
            self.assertEqual(
                targets_fb,
                [
                    ("solo_novice", "original", True),
                    ("solo_beginner", "original", True),
                ],
            )

    def test_prewarm_and_pack_song_calls_variant_and_lyrics_pdf(self) -> None:
        from pianosheet.song_pack import prewarm_and_pack_song

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_full_song_fixture(root, "pw_song", include_variants=False, include_lyrics=True, lyrics_revision=1)
            (root / "v2-track-a" / "pw_song" / "raw_transkun.mid").write_bytes(b"MThd")
            # Remove pre-created lyrics pdf cache so pre-warmer must generate them
            pdf_cache = root / "v2-lyrics" / "pw_song" / "pdf_cache"
            if pdf_cache.is_dir():
                for p in pdf_cache.glob("*.pdf"):
                    p.unlink()

            var_calls: list[tuple[str, str, str, bool]] = []
            pdf_calls: list[tuple[str, str, str | None]] = []

            def fake_run_variant(song_id, profile, key_mode, fingering, force=False):
                var_calls.append((song_id, profile, key_mode, bool(fingering)))
                vkey = f"{profile}__{key_mode}__{'f1' if fingering else 'f0'}"
                vdir = root / "v2-variants" / song_id / vkey
                vdir.mkdir(parents=True, exist_ok=True)
                (vdir / "report.json").write_text(
                    json.dumps({"song_id": song_id, "profile": profile, "key_mode": key_mode, "fingering": fingering}),
                    encoding="utf-8",
                )
                (vdir / f"{song_id}.piano.musicxml").write_bytes(_MINIMAL_MUSICXML)
                (vdir / f"{song_id}.piano.pdf").write_bytes(b"%PDF-1.4 var")

            def fake_render_lyrics_pdf(song_id, target, variant_key, results_root):
                pdf_calls.append((song_id, target, variant_key))
                cdir = results_root / "v2-lyrics" / song_id / "pdf_cache"
                cdir.mkdir(parents=True, exist_ok=True)
                prefix = f"variant_{variant_key}" if target == "variant" and variant_key else target
                out = cdir / f"{prefix}_r1_l1.pdf"
                out.write_bytes(b"%PDF-1.4 lyrics")
                return out

            res = prewarm_and_pack_song(
                "pw_song",
                root,
                {"accomp_novice": True, "accomp_beginner": False, "solo_simplified": False, "white_key": False, "lyrics_pdf": True},
                run_variant_fn=fake_run_variant,
                render_lyrics_pdf_fn=fake_render_lyrics_pdf,
            )
            self.assertEqual(var_calls, [("pw_song", "accomp_novice", "original", True)])
            self.assertTrue(len(pdf_calls) >= 3, f"Expected lyrics PDFs generated, got {pdf_calls}")
            self.assertTrue(Path(res["zip_path"]).is_file())

    def test_prewarm_invalidates_stale_solo_and_handles_standard_concert(self) -> None:
        from pianosheet.score_assets import lyrics_pdf_cache_filename
        from pianosheet.song_pack import (
            DEFAULT_PREWARM_OPTIONS,
            _lyrics_pdf_cache_path,
            prewarm_and_pack_song,
            resolve_prewarm_targets,
        )

        self.assertIn("solo_standard", DEFAULT_PREWARM_OPTIONS)
        self.assertIn("solo_concert", DEFAULT_PREWARM_OPTIONS)
        self.assertFalse(DEFAULT_PREWARM_OPTIONS["solo_standard"])
        self.assertFalse(DEFAULT_PREWARM_OPTIONS["solo_concert"])

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_full_song_fixture(root, "sw_song", include_variants=False, include_lyrics=True, lyrics_revision=1)
            (root / "v2-track-a" / "sw_song" / "raw_transkun.mid").write_bytes(b"MThd")
            # Seed complete legacy solo_novice cache WITHOUT algo_version
            vdir = root / "v2-variants" / "sw_song" / "solo_novice__original__f1"
            vdir.mkdir(parents=True, exist_ok=True)
            (vdir / "report.json").write_text(json.dumps({"song_id": "sw_song", "profile": "solo_novice"}), encoding="utf-8")
            (vdir / "sw_song.piano.musicxml").write_bytes(_MINIMAL_MUSICXML)
            (vdir / "sw_song.piano.pdf").write_bytes(b"%PDF-1.4 old")

            targets = resolve_prewarm_targets(
                "sw_song", root,
                {**DEFAULT_PREWARM_OPTIONS, "accomp_novice": False, "accomp_beginner": False, "solo_simplified": True, "solo_standard": True, "solo_concert": True, "white_key": True},
            )
            self.assertIn(("solo_standard", "original", True), targets)
            self.assertIn(("solo_standard", "c_am", True), targets)
            self.assertIn(("solo_concert", "original", True), targets)

            forced_calls: list[tuple[str, bool]] = []

            def fake_run(song_id, profile, key_mode, fingering, force=False):
                from pianosheet.simplify import SOLO_ALGO_VERSION

                forced_calls.append((profile, bool(force)))
                vd = root / "v2-variants" / song_id / f"{profile}__{key_mode}__{'f1' if fingering else 'f0'}"
                vd.mkdir(parents=True, exist_ok=True)
                (vd / "report.json").write_text(json.dumps({"song_id": song_id, "profile": profile, "algo_version": SOLO_ALGO_VERSION}), encoding="utf-8")
                (vd / f"{song_id}.piano.musicxml").write_bytes(_MINIMAL_MUSICXML)
                (vd / f"{song_id}.piano.pdf").write_bytes(b"%PDF-1.4 new")

            prewarm_and_pack_song(
                "sw_song", root,
                {"accomp_novice": False, "accomp_beginner": False, "solo_simplified": True, "solo_standard": False, "solo_concert": False, "white_key": False, "lyrics_pdf": False},
                run_variant_fn=fake_run,
            )
            self.assertIn(("solo_novice", True), forced_calls, f"stale solo_novice MUST be called with force=True: {forced_calls}")

            # Fingerprinted PDF lookup WITH sync_map and solo_meta
            ta_xml = root / "v2-track-a" / "sw_song" / "sw_song.piano.musicxml"
            smap = {"bpm": 120, "measures": [{"index": 0, "score_start_wn": 0.0, "score_end_wn": 1.0}]}
            smeta = {"solo_source": "hybrid_fusion", "vocal_bars": [0], "lyric_anchor_slots": [0]}
            fp_name = lyrics_pdf_cache_filename("a_piano", 1, ta_xml, smap, smeta)
            fp_pdf = root / "v2-lyrics" / "sw_song" / "pdf_cache" / fp_name
            fp_pdf.parent.mkdir(parents=True, exist_ok=True)
            fp_pdf.write_bytes(b"%PDF-1.4 fp")
            found = _lyrics_pdf_cache_path("sw_song", "a_piano", 1, root, xml_path=ta_xml, sync_map=smap, solo_meta=smeta)
            self.assertEqual(found, fp_pdf)

    def test_build_song_bundle_zip_stored_32bit(self) -> None:
        from pianosheet.song_pack import BUNDLE_SCHEMA_VERSION, build_song_bundle, export_song_pack

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_full_song_fixture(root, "s1", include_track_b=False, include_variants=False, include_stems=False, include_lyrics=False)
            _create_full_song_fixture(root, "s2", include_track_b=False, include_variants=False, include_stems=False, include_lyrics=False)
            r1 = export_song_pack("s1", root)
            r2 = export_song_pack("s2", root)
            p1, p2 = Path(r1["zip_path"]), Path(r2["zip_path"])

            out_bundle = root / "v2-packs" / "_bundles" / "test_bundle.pianosheet.zip"
            info = build_song_bundle(
                [
                    {"song_id": "s1", "title": "Song One", "zip_path": p1},
                    {"song_id": "s2", "title": "Song Two", "zip_path": p2},
                ],
                out_bundle,
            )
            self.assertTrue(out_bundle.is_file())
            self.assertEqual(info["song_count"], 2)

            with zipfile.ZipFile(out_bundle, "r") as zf:
                mi = zf.getinfo("bundle_manifest.json")
                self.assertEqual(mi.compress_type, zipfile.ZIP_STORED)
                manifest = json.loads(zf.read("bundle_manifest.json").decode("utf-8"))
                self.assertEqual(manifest["bundle_schema_version"], BUNDLE_SCHEMA_VERSION)
                self.assertEqual(manifest["kind"], "pianosheet_bundle")
                self.assertEqual(manifest["song_count"], 2)
                self.assertEqual(len(manifest["songs"]), 2)
                for entry, orig_p in zip(manifest["songs"], (p1, p2)):
                    zi = zf.getinfo(entry["arcname"])
                    self.assertEqual(zi.compress_type, zipfile.ZIP_STORED)
                    self.assertEqual(entry["size_bytes"], orig_p.stat().st_size)
                    self.assertEqual(zi.file_size, orig_p.stat().st_size)
                    self.assertEqual(zi.compress_size, orig_p.stat().st_size)

    def test_build_song_bundle_limits(self) -> None:
        from pianosheet.song_pack import build_song_bundle

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dummy = root / "d.pianosheet.zip"
            dummy.write_bytes(b"PK\x05\x06" + b"\x00" * 18)
            out_bundle = root / "out.zip"
            # 51 songs exceeds MAX_BUNDLE_SONGS (50)
            too_many = [{"song_id": f"s{i}", "title": f"S{i}", "zip_path": dummy} for i in range(51)]
            with self.assertRaises(PianoSheetError):
                build_song_bundle(too_many, out_bundle)
            # Exceeds max_bytes
            with self.assertRaises(PianoSheetError):
                build_song_bundle(
                    [
                        {"song_id": "s1", "title": "S1", "zip_path": dummy},
                        {"song_id": "s2", "title": "S2", "zip_path": dummy},
                    ],
                    out_bundle,
                    max_bytes=10,
                )

    def test_export_song_pack_includes_shifted_stems_and_invalidates_fingerprint(self) -> None:
        from pianosheet.song_pack import compute_pack_fingerprint, export_song_pack

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_full_song_fixture(root, "shifted_pack_song", include_stems=True)
            fp_before, _ = compute_pack_fingerprint("shifted_pack_song", root)

            shift_dir = root / "v2-track-a" / "shifted_pack_song" / "stems" / "shift_m3"
            shift_dir.mkdir(parents=True, exist_ok=True)
            (shift_dir / "vocals.mp3").write_bytes(b"ID3SHIFT_VOC")
            (shift_dir / "piano.mp3").write_bytes(b"ID3SHIFT_PNO")
            (shift_dir / "band.mp3").write_bytes(b"ID3SHIFT_BND")
            (shift_dir / "meta.json").write_text(
                json.dumps({"semitones": -3, "duration_s": 12.5, "has_band": True}),
                encoding="utf-8",
            )

            fp_after, _ = compute_pack_fingerprint("shifted_pack_song", root)
            self.assertNotEqual(fp_before, fp_after)

            res = export_song_pack("shifted_pack_song", root)
            with zipfile.ZipFile(res["zip_path"], "r") as zf:
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                self.assertEqual(manifest["schema_version"], 1)
                stems = manifest["song"]["stems"]
                self.assertIn("shifted", stems)
                self.assertIn("-3", stems["shifted"])
                sh = stems["shifted"]["-3"]
                self.assertEqual(sh["semitones"], -3)
                self.assertEqual(sh["files"]["vocals"], "stems/shift_m3/vocals.mp3")
                self.assertEqual(sh["files"]["piano"], "stems/shift_m3/piano.mp3")
                self.assertEqual(sh["files"]["band"], "stems/shift_m3/band.mp3")
                for arc in sh["files"].values():
                    self.assertEqual(zf.getinfo(arc).compress_type, zipfile.ZIP_STORED)

    def test_ensure_white_key_shifted_stems_prewarm_and_graceful_degrade(self) -> None:
        from pianosheet.song_pack import prewarm_and_pack_song

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_full_song_fixture(root, "wk_song", include_variants=False, include_stems=True, include_lyrics=False)
            (root / "v2-track-a" / "wk_song" / "raw_transkun.mid").write_bytes(b"MThd")
            # Change song key to E minor so white-key shift to A minor is +5 semitones
            ta_rep_p = root / "v2-track-a" / "wk_song" / "report.json"
            ta_rep = json.loads(ta_rep_p.read_text(encoding="utf-8"))
            ta_rep["key"] = "E minor"
            ta_rep_p.write_text(json.dumps(ta_rep), encoding="utf-8")

            shift_calls: list[tuple[str, int]] = []

            def fake_run_variant(song_id, profile, key_mode, fingering, force=False):
                vkey = f"{profile}__{key_mode}__{'f1' if fingering else 'f0'}"
                vdir = root / "v2-variants" / song_id / vkey
                vdir.mkdir(parents=True, exist_ok=True)
                (vdir / "report.json").write_text(
                    json.dumps({
                        "song_id": song_id,
                        "profile": profile,
                        "key_mode": key_mode,
                        "fingering": fingering,
                        "transpose_semitones": 5 if key_mode == "c_am" else 0,
                    }),
                    encoding="utf-8",
                )
                (vdir / f"{song_id}.piano.musicxml").write_bytes(_MINIMAL_MUSICXML)

            def fake_shift(song_id, semitones, results_root, **kwargs):
                shift_calls.append((song_id, semitones))
                sdir = results_root / "v2-track-a" / song_id / "stems" / f"shift_p{semitones}"
                sdir.mkdir(parents=True, exist_ok=True)
                (sdir / "vocals.mp3").write_bytes(b"ID3V")
                (sdir / "piano.mp3").write_bytes(b"ID3P")
                (sdir / "meta.json").write_text(
                    json.dumps({"semitones": semitones, "duration_s": 10.0, "has_band": False}),
                    encoding="utf-8",
                )
                return {"semitones": semitones, "cached": False}

            res = prewarm_and_pack_song(
                "wk_song",
                root,
                {"accomp_novice": False, "accomp_beginner": False, "solo_simplified": False, "white_key": True, "lyrics_pdf": False},
                run_variant_fn=fake_run_variant,
                shift_stems_fn=fake_shift,
            )
            self.assertEqual(shift_calls, [("wk_song", 5)])
            with zipfile.ZipFile(res["zip_path"], "r") as zf:
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                self.assertIn("5", manifest["song"]["stems"]["shifted"])

            # Graceful degradation: shift failure logs warning and STILL packs cleanly
            logs: list[str] = []

            def failing_shift(song_id, semitones, results_root, **kwargs):
                raise PianoSheetError("no rubberband")

            res_deg = prewarm_and_pack_song(
                "wk_song",
                root,
                {"accomp_novice": False, "accomp_beginner": False, "solo_simplified": False, "white_key": True, "lyrics_pdf": False},
                run_variant_fn=fake_run_variant,
                shift_stems_fn=failing_shift,
                log_cb=logs.append,
            )
            self.assertTrue(Path(res_deg["zip_path"]).is_file())
            self.assertTrue(any("no rubberband" in m for m in logs), f"Expected warning log, got {logs}")

            # C major (shift == 0) must NEVER invoke shift_stems_fn
            _create_full_song_fixture(root, "cmaj_song", include_variants=False, include_stems=True, include_lyrics=False)
            cmaj_calls: list[tuple[str, int]] = []
            prewarm_and_pack_song(
                "cmaj_song",
                root,
                {"accomp_novice": False, "accomp_beginner": False, "solo_simplified": False, "white_key": True, "lyrics_pdf": False},
                shift_stems_fn=lambda sid, st, rr, **kw: cmaj_calls.append((sid, st)),
            )
            self.assertEqual(cmaj_calls, [], "C major (0 semitones) must never call shift_stems_fn")


def run_self_test() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SongPackTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(run_self_test())
