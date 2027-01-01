"""Self-tests for PianoStudio local web UI (pianosheet/ui.py)."""
from __future__ import annotations

import builtins
import contextlib
import io
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from werkzeug.test import Client
from werkzeug.wrappers import Response

from pianosheet.common import APP_VERSION
from pianosheet.ui import _default_pipeline_runner, create_app


def _make_fixture(results_root: Path) -> None:
    ta_dir = results_root / "v2-track-a" / "demo-song"
    tb_dir = results_root / "v2-track-b" / "demo-song"
    ta_dir.mkdir(parents=True, exist_ok=True)
    tb_dir.mkdir(parents=True, exist_ok=True)

    (ta_dir / "demo-song.piano.wav").write_bytes(b"RIFF" + b"0" * 124)
    (ta_dir / "demo-song.piano.pdf").write_bytes(b"%PDF-1.7\n" + b"0" * 64)
    (ta_dir / "report.json").write_text(
        json.dumps(
            {
                "song_id": "demo-song",
                "title": "Demo Song",
                "key": "A major",
                "meter": "2/4",
                "bpm": 67,
                "violations": [],
                "roundtrip": {"piano": {"ok": True}},
                "separation": {"mode": "piano", "rms_ratio": 0.4},
                "grid_source": "sheetsage2",
                "hand_split": {"lh_notes": 10, "rh_notes": 20},
                "outputs": {"piano_pdf": {"pages": 2}},
            }
        ),
        encoding="utf-8",
    )
    (tb_dir / "demo-song.leadsheet.pdf").write_bytes(b"%PDF-1.7\n" + b"1" * 64)
    (tb_dir / "demo-song.piano.pdf").write_bytes(b"%PDF-1.7\n" + b"2" * 64)
    (tb_dir / "report.json").write_text(
        json.dumps(
            {
                "song_id": "demo-song",
                "title": "Demo Song",
                "key": "A major",
                "meter": "2/4",
                "bpm": 67,
                "violations": [],
                "roundtrip": {"leadsheet": {"ok": True}, "piano": {"ok": True}},
                "vocal_octave_shift": -12,
                "n_slash_chords": 4,
                "sections": ["Intro", "Verse"],
                "outputs": {"leadsheet_pdf": {"pages": 1}, "piano_pdf": {"pages": 2}},
            }
        ),
        encoding="utf-8",
    )


def _test_1_static_assets() -> str:
    with tempfile.TemporaryDirectory() as td:
        app = create_app(results_root=Path(td) / "results", uploads_root=Path(td) / "uploads")
        c = Client(app, Response)
        r_html = c.get("/")
        r_css = c.get("/static/style.css")
        r_js = c.get("/static/app.js")
        assert r_html.status_code == 200 and b"PianoStudio" in r_html.data
        assert b"song-header-card" in r_html.data
        assert b"toggle-song-header-btn" in r_html.data
        assert b"collapse-song-header-btn" in r_html.data
        assert r_css.status_code == 200 and b"--primary" in r_css.data
        assert r_js.status_code == 200 and b"/api/convert" in r_js.data
        assert b"pianosheet_last_song_id" in r_js.data
        assert b"pianosheet_zoom" in r_js.data
        assert b"pianosheet_split_top" in r_js.data
        assert b"pianosheet_auto_scroll" in r_js.data
        assert b"pianosheet_transport_prefs" in r_js.data
        assert b"pianosheet_song_prefs" in r_js.data
    return "HTML/CSS/JS 200 OK"


def _test_2_songs_library_merge() -> str:
    with tempfile.TemporaryDirectory() as td:
        r_root = Path(td) / "results"
        _make_fixture(r_root)
        app = create_app(results_root=r_root, uploads_root=Path(td) / "uploads")
        c = Client(app, Response)
        resp = c.get("/api/songs")
        assert resp.status_code == 200
        songs = resp.get_json()["songs"]
        assert len(songs) == 1, songs
        s = songs[0]
        assert s["song_id"] == "demo-song"
        assert s["track_a"] is not None and s["track_b"] is not None
        assert s["track_a"]["urls"]["piano_wav"].endswith("demo-song.piano.wav")
        assert s["track_b"]["urls"]["leadsheet_pdf"].endswith("demo-song.leadsheet.pdf")
    return "Track A + Track B merged cleanly under single song_id"


def _test_3_range_and_traversal_guard() -> str:
    with tempfile.TemporaryDirectory() as td:
        r_root = Path(td) / "results"
        _make_fixture(r_root)
        app = create_app(results_root=r_root, uploads_root=Path(td) / "uploads")
        c = Client(app, Response)

        r_range = c.get(
            "/files/track-a/demo-song/demo-song.piano.wav",
            headers={"Range": "bytes=0-63"},
        )
        assert r_range.status_code == 206, r_range.status_code
        assert len(r_range.data) == 64
        assert r_range.headers.get("Content-Range") == "bytes 0-63/128"

        # Path traversal must be blocked (400 or 404)
        r_trav = c.get("/files/track-a/..%2F..%2Fsecret/report.json")
        assert r_trav.status_code in {400, 403, 404}, r_trav.status_code
    return "HTTP 206 byte range verified + traversal blocked"


def _test_4_convert_upload_and_queue() -> str:
    ran = []

    def mock_runner(job, _results_root, log_cb):
        log_cb("mock step")
        ran.append(job["song_id"])

    with tempfile.TemporaryDirectory() as td:
        u_root = Path(td) / "uploads"
        app = create_app(results_root=Path(td) / "results", uploads_root=u_root, runner=mock_runner)
        c = Client(app, Response)

        # Unsupported extension -> 400
        bad = c.post(
            "/api/convert",
            data={"files": (io.BytesIO(b"hello"), "notes.txt"), "mode": "both"},
            content_type="multipart/form-data",
        )
        assert bad.status_code == 400, bad.status_code

        # Valid audio upload -> 202 and completes in mock runner
        ok = c.post(
            "/api/convert",
            data={
                "files": (io.BytesIO(b"ID3fake"), "My Test Song.mp3"),
                "mode": "both",
                "sep_mode": "piano",
                "vocal_octave": "auto",
            },
            content_type="multipart/form-data",
        )
        assert ok.status_code == 202, ok.status_code
        assert (u_root / "My_Test_Song.mp3").is_file()

        # Wait briefly for daemon worker to finish mock job
        deadline = time.time() + 5.0
        final_status = None
        while time.time() < deadline:
            jobs = c.get("/api/jobs").get_json()["jobs"]
            if jobs and jobs[0]["status"] in {"done", "error"}:
                final_status = jobs[0]["status"]
                break
            time.sleep(0.05)
        assert final_status == "done" and ran == ["My_Test_Song"], (final_status, ran)
    return "bad ext rejected (400) + upload saved + mock queue done"


def _test_5_osmd_bundle_and_sync_map() -> str:
    with tempfile.TemporaryDirectory() as td:
        r_root = Path(td) / "results"
        _make_fixture(r_root)
        app = create_app(results_root=r_root, uploads_root=Path(td) / "uploads")
        c = Client(app, Response)

        r_js = c.get("/static/opensheetmusicdisplay.min.js")
        assert r_js.status_code == 200 and len(r_js.data) > 300_000, (r_js.status_code, len(r_js.data))

        r_sm = c.get("/api/sync-map/track-a/demo-song")
        assert r_sm.status_code == 200, r_sm.status_code
        sm = r_sm.get_json()
        assert sm["bpm"] == 67 and len(sm["measures"]) >= 1, sm
        assert "active_start_wn" in sm["measures"][0] and "audio_start_s" in sm["measures"][0]

        r_404 = c.get("/api/sync-map/track-a/..%2Fsecret")
        assert r_404.status_code in {400, 404}, r_404.status_code
    return f"OSMD JS ({len(r_js.data)//1024} KB) + sync-map OK + traversal blocked"


def _test_6_variants_api_and_guards() -> str:
    with tempfile.TemporaryDirectory() as td:
        r_root = Path(td) / "results"
        _make_fixture(r_root)
        # Add a Track-B-only song (no Track A!)
        tb_only = r_root / "v2-track-b" / "vocal-only"
        tb_only.mkdir(parents=True)
        (tb_only / "report.json").write_text(
            json.dumps(
                {
                    "song_id": "vocal-only",
                    "title": "Vocal Only",
                    "key": "C major",
                    "meter": "4/4",
                    "bpm": 90,
                    "violations": [],
                    "roundtrip": {"leadsheet": {"ok": True}, "piano": {"ok": True}},
                    "outputs": {"piano_pdf": {"pages": 1}},
                }
            ),
            encoding="utf-8",
        )

        # Mock variant generator writes minimal files to results/v2-variants/...
        def mock_variant_runner(
            song_id: str,
            profile: str,
            key_mode: str = "original",
            fingering: bool | None = None,
            results_root: Path | None = None,
            **_kwargs,
        ) -> dict:
            from pianosheet.simplify import default_fingering_for_profile, make_variant_key
            from pianosheet.common import PianoSheetError

            use_f = default_fingering_for_profile(profile) if fingering is None else bool(fingering)
            vkey = make_variant_key(profile, key_mode, use_f)
            if profile in {"original", "accomp_novice", "accomp_beginner"} and not (
                (results_root / "v2-track-a" / song_id / "report.json").is_file()
            ):
                raise PianoSheetError(f"Profile {profile!r} requires Track A")
            if vkey == "original__original__f0":
                return {
                    "song_id": song_id,
                    "variant_key": vkey,
                    "profile": profile,
                    "key_mode": key_mode,
                    "fingering": False,
                    "key": "A major",
                    "meter": "2/4",
                    "bpm": 67,
                    "violations": [],
                    "roundtrip": {"piano": {"ok": True}},
                    "aliased_track_a": True,
                }
            vdir = results_root / "v2-variants" / song_id / vkey
            vdir.mkdir(parents=True, exist_ok=True)
            (vdir / f"{song_id}.piano.wav").write_bytes(b"RIFF" + b"v" * 124)
            (vdir / f"{song_id}.piano.pdf").write_bytes(b"%PDF-1.7\n" + b"v" * 32)
            (vdir / f"{song_id}.piano.musicxml").write_text("<score-partwise/>", encoding="utf-8")
            (vdir / "sync_map.json").write_text(
                json.dumps({"bpm": 90, "bpm_raw": 90.0, "compare_shift_s": 0.0, "measures": [{"index": 0, "score_start_wn": 0.0, "score_end_wn": 1.0, "active_start_wn": 0.0, "active_end_wn": 1.0, "audio_start_s": 0.0, "audio_end_s": 2.66}]}),
                encoding="utf-8",
            )
            rep = {
                "song_id": song_id,
                "variant_key": vkey,
                "profile": profile,
                "key_mode": key_mode,
                "fingering": use_f,
                "key": "C major",
                "original_key": "C major",
                "transpose_semitones": 0,
                "meter": "4/4",
                "bpm": 90,
                "solo_source": "track_b_vocal",
                "notes_lh": 4,
                "notes_rh": 8,
                "violations": [],
                "roundtrip": {"piano": {"ok": True}},
                "outputs": {"piano_pdf": {"pages": 1}},
            }
            (vdir / "report.json").write_text(json.dumps(rep), encoding="utf-8")
            return rep

        app = create_app(
            results_root=r_root,
            uploads_root=Path(td) / "uploads",
            variant_runner=mock_variant_runner,
        )
        c = Client(app, Response)

        # GET /api/songs includes capability flags and variants map
        songs = c.get("/api/songs").get_json()["songs"]
        by_id = {s["song_id"]: s for s in songs}
        assert by_id["demo-song"]["has_track_a"] is True and by_id["demo-song"]["has_track_b"] is True
        assert by_id["vocal-only"]["has_track_a"] is False and by_id["vocal-only"]["has_track_b"] is True
        assert isinstance(by_id["demo-song"]["variants"], dict)

        # Track-B-only: solo_novice -> 200, accomp_novice -> 400
        r_ok = c.post(
            "/api/variants/generate",
            json={"song_id": "vocal-only", "profile": "solo_novice", "key_mode": "original", "fingering": True},
        )
        assert r_ok.status_code == 200, r_ok.data
        assert r_ok.get_json()["variant_key"] == "solo_novice__original__f1"

        r_bad = c.post(
            "/api/variants/generate",
            json={"song_id": "vocal-only", "profile": "accomp_novice", "key_mode": "original", "fingering": True},
        )
        assert r_bad.status_code == 400, r_bad.status_code

        # original__original__f0 aliases track-a URLs without creating v2-variants
        r_alias = c.post(
            "/api/variants/generate",
            json={"song_id": "demo-song", "profile": "original", "key_mode": "original", "fingering": False},
        )
        assert r_alias.status_code == 200
        assert r_alias.get_json()["aliased_track_a"] is True
        assert "/files/track-a/demo-song/" in r_alias.get_json()["urls"]["piano_wav"]

        # Range 206 + traversal guard on /files/variants/ and /api/sync-map/variants/
        r_206 = c.get(
            "/files/variants/vocal-only/solo_novice__original__f1/vocal-only.piano.wav",
            headers={"Range": "bytes=0-31"},
        )
        assert r_206.status_code == 206 and len(r_206.data) == 32, r_206.status_code
        r_sm = c.get("/api/sync-map/variants/vocal-only/solo_novice__original__f1")
        assert r_sm.status_code == 200 and r_sm.get_json()["bpm"] == 90

        r_tr1 = c.get("/files/variants/..%2Fsecret/solo_novice__original__f1/report.json")
        r_tr2 = c.get("/api/sync-map/variants/vocal-only/..%2Fsecret")
        r_nul = c.get("/files/variants/vocal-only/solo_novice__original__f1/report.json%00.wav")
        assert r_tr1.status_code in {400, 403, 404}
        assert r_tr2.status_code in {400, 403, 404}
        assert r_nul.status_code in {400, 403, 404}, r_nul.status_code
    return "songs flags + Track-B-only gating + alias + HTTP 206 + traversal/NUL guards PASS"


def _test_7_youtube_url_validation_and_queue() -> str:
    from pianosheet.common import PianoSheetError
    from pianosheet.youtube_dl import validate_youtube_url

    # Accepted URLs
    assert validate_youtube_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert validate_youtube_url("https://youtu.be/dQw4w9WgXcQ")
    assert validate_youtube_url("https://music.youtube.com/watch?v=dQw4w9WgXcQ&list=RD123")
    assert validate_youtube_url("https://youtube.com/shorts/abcd1234")

    # Rejected URLs
    for bad in (
        "",
        "file:///C:/secret.mp3",
        "http://127.0.0.1:7860/api/songs",
        "https://evil.example.com/watch?v=abc123",
        "https://www.youtube.com/playlist?list=PL123",
        "https://www.youtube.com/watch?v=abc\n123",
    ):
        try:
            validate_youtube_url(bad)
            raise AssertionError(f"Expected rejection for {bad!r}")
        except PianoSheetError:
            pass

    ran: list[tuple[str, str, str]] = []

    def mock_dl(url, uploads_root, custom_title="", log_cb=None):
        if "blocked" in url:
            raise PianoSheetError("影片需要驗證或受限制")
        if log_cb:
            log_cb("mock yt downloaded")
        out = uploads_root / "Mock_YT_Song.mp3"
        out.write_bytes(b"ID3mock")
        return "Mock_YT_Song", (custom_title or "Mock YT Song"), out

    def mock_runner(job, _results_root, log_cb):
        log_cb("mock pipeline done")
        ran.append((job["song_id"], job["title"], job["audio_path"]))

    with tempfile.TemporaryDirectory() as td:
        u_root = Path(td) / "uploads"
        app = create_app(
            results_root=Path(td) / "results",
            uploads_root=u_root,
            runner=mock_runner,
            youtube_downloader=mock_dl,
        )
        c = Client(app, Response)

        # Invalid URL -> HTTP 400
        r_bad = c.post("/api/convert-youtube", json={"url": "https://evil.example.com/watch?v=1"})
        assert r_bad.status_code == 400, r_bad.status_code

        # Valid URL -> HTTP 202 and completes with resolved song_id/title/audio_path
        r_ok = c.post(
            "/api/convert-youtube",
            json={"url": "https://www.youtube.com/watch?v=okvideo123", "mode": "both", "sep_mode": "piano"},
        )
        assert r_ok.status_code == 202, r_ok.data
        ok_id = r_ok.get_json()["jobs"][0]["id"]

        # Blocked video -> job status error
        r_err = c.post(
            "/api/convert-youtube",
            json={"url": "https://www.youtube.com/watch?v=blocked123", "mode": "both"},
        )
        assert r_err.status_code == 202
        err_id = r_err.get_json()["jobs"][0]["id"]

        deadline = time.time() + 5.0
        by_id = {}
        while time.time() < deadline:
            jobs = c.get("/api/jobs").get_json()["jobs"]
            by_id = {j["id"]: j for j in jobs}
            if (
                by_id.get(ok_id, {}).get("status") in {"done", "error"}
                and by_id.get(err_id, {}).get("status") in {"done", "error"}
            ):
                break
            time.sleep(0.05)

        assert by_id[ok_id]["status"] == "done", by_id[ok_id]
        assert by_id[ok_id]["song_id"] == "Mock_YT_Song"
        assert ran == [("Mock_YT_Song", "Mock YT Song", str(u_root / "Mock_YT_Song.mp3"))], ran
        assert by_id[err_id]["status"] == "error" and "受限制" in (by_id[err_id]["error"] or ""), by_id[err_id]
    return "URL validation + 400 reject + mock dl->queue done + error handling PASS"


def _test_8_practice_stems_and_api() -> str:
    import numpy as np
    import soundfile as sf
    from pianosheet.piano_sep import build_practice_stems_from_wavs

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        _make_fixture(r_root)
        # Create fake original audio so POST /api/stems/extract can find it
        orig_audio = r_root / "ui-uploads" / "demo-song.mp3"
        orig_audio.parent.mkdir(parents=True, exist_ok=True)
        orig_audio.write_bytes(b"ID3fake")

        # Synthesize 4 short WAV stems (0.5s stereo) and build practice MP3s
        sr = 44100
        t = np.linspace(0, 0.5, int(sr * 0.5), endpoint=False, dtype=np.float32)
        wav_dir = tdp / "wavs"
        wav_dir.mkdir()
        stems_in = []
        for label, freq in [("Vocals", 440.0), ("Piano", 523.25), ("Drums", 110.0), ("Bass", 65.4)]:
            wp = wav_dir / f"demo_({label})_model.wav"
            sig = (0.25 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
            sf.write(str(wp), np.column_stack([sig, sig]), sr, subtype="PCM_16")
            stems_in.append(wp)

        stems_dir = r_root / "v2-track-a" / "demo-song" / "stems"
        meta = build_practice_stems_from_wavs(stems_in, stems_dir, "piano", "BS-Roformer-SW.ckpt")
        assert meta["has_band"] is True
        for fn in ("vocals.mp3", "piano.mp3", "band.mp3", "no_piano.mp3", "no_vocals.mp3", "stems.json"):
            assert (stems_dir / fn).is_file() and (stems_dir / fn).stat().st_size > 0, fn

        extracted = []

        def mock_stems_runner(job, _rr, log_cb):
            log_cb("mock stems extracted")
            extracted.append(job["song_id"])
            return meta

        app = create_app(
            results_root=r_root,
            uploads_root=r_root / "ui-uploads",
            stems_runner=mock_stems_runner,
        )
        c = Client(app, Response)

        # GET /api/songs includes stems metadata
        songs = c.get("/api/songs").get_json()["songs"]
        demo = next(s for s in songs if s["song_id"] == "demo-song")
        assert demo["stems"] is not None and demo["stems"]["has_band"] is True
        assert demo["stems"]["urls"]["no_piano"].endswith("no_piano.mp3")

        # HTTP 206 Range + download + traversal/NUL guards
        r_206 = c.get(
            "/files/stems/demo-song/no_piano.mp3",
            headers={"Range": "bytes=0-127"},
        )
        assert r_206.status_code == 206 and len(r_206.data) == 128, r_206.status_code
        r_dl = c.get("/files/stems/demo-song/no_vocals.mp3?download=1")
        assert r_dl.status_code == 200 and "attachment" in (r_dl.headers.get("Content-Disposition") or "")
        assert c.get("/files/stems/..%2Fsecret/no_piano.mp3").status_code in {400, 403, 404}
        assert c.get("/files/stems/demo-song/no_piano.mp3%00.txt").status_code in {400, 403, 404}

        # POST /api/stems/extract -> 202 and completes
        r_ext = c.post("/api/stems/extract", json={"song_id": "demo-song", "sep_mode": "piano"})
        assert r_ext.status_code == 202, r_ext.data
        deadline = time.time() + 5.0
        st = None
        while time.time() < deadline:
            jobs = c.get("/api/jobs").get_json()["jobs"]
            if jobs and jobs[0]["status"] in {"done", "error"}:
                st = jobs[0]["status"]
                break
            time.sleep(0.05)
        assert st == "done" and extracted == ["demo-song"], (st, extracted)

        # HTML/JS mixer presence check
        assert b"stem-mixer-card" in c.get("/").data
        app_js = c.get("/static/app.js").data
        assert b"/api/stems/extract" in app_js
        assert b"ensureStemMediaNodes" in app_js
        assert b"stemMediaActive" in app_js
        assert b"preservesPitch = true" in app_js
    return "5 MP3 stems + HTTP 206/download/guards + extract queue + UI mixer PASS"


def _test_9_delete_song_and_guards() -> str:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = r_root / "ui-uploads"
        _make_fixture(r_root)
        # Create variant dir and uploaded copy
        v_dir = r_root / "v2-variants" / "demo-song" / "solo_novice__original__f1"
        v_dir.mkdir(parents=True, exist_ok=True)
        (v_dir / "report.json").write_text("{}", encoding="utf-8")
        u_root.mkdir(parents=True, exist_ok=True)
        (u_root / "demo-song.mp3").write_bytes(b"ID3fake")

        app = create_app(results_root=r_root, uploads_root=u_root)
        c = Client(app, Response)

        # Verify redesigned UI markup exists
        html = c.get("/").data
        for token in (
            b"drawer-library",
            b"drawer-upload",
            b"delete-modal",
            b"btn-play",
            b"btn-pause",
            b"btn-stop",
            b"download-menu",
            b"verify-panel",
            b"sheet-light-btn",
            b"sheet-dark-btn",
        ):
            assert token in html, f"Missing UI token: {token}"

        # Traversal & NUL blocked
        assert c.delete("/api/songs/..%2Fsecret").status_code in {400, 404}
        assert c.delete("/api/songs/demo%00song").status_code in {400, 404}

        # Delete existing song -> 200 and cleans all 4 locations
        r_del = c.delete("/api/songs/demo-song")
        assert r_del.status_code == 200, r_del.data
        assert not (r_root / "v2-track-a" / "demo-song").exists()
        assert not (r_root / "v2-track-b" / "demo-song").exists()
        assert not (r_root / "v2-variants" / "demo-song").exists()
        assert not (u_root / "demo-song.mp3").exists()
        assert c.get("/api/songs").get_json()["songs"] == []

        # Deleting again -> 404
        assert c.delete("/api/songs/demo-song").status_code == 404
    return "DELETE song + guards + redesigned UI markup verified"


def _test_10_piano_roll_asset_and_markup() -> str:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = r_root / "ui-uploads"
        _make_fixture(r_root)
        app = create_app(results_root=r_root, uploads_root=u_root)
        c = Client(app, Response)

        r_js = c.get("/static/piano_roll.js")
        assert r_js.status_code == 200 and b"PianoRollEngine" in r_js.data, r_js.status_code

        html = c.get("/").data
        for token in (
            b"layout-sheet-btn",
            b"layout-split-btn",
            b"layout-piano-btn",
            b"piano-roll-canvas",
            b"stage-splitter",
            b"piano-range-select",
            b"piano-bar-label-select",
            b"piano-label-select",
        ):
            assert token in html, f"Missing piano roll UI token: {token}"
    return "piano_roll.js 200 OK + 3-mode layout markup verified"


def _test_9_lyrics_api_concurrency_and_cleanup() -> str:
    import threading

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = r_root / "ui-uploads"
        _make_fixture(r_root)

        # Add minimal MusicXML files for Track B leadsheet, Track B piano, Track A piano
        base_leadsheet_xml = (
            b'<?xml version="1.0" encoding="UTF-8"?>\n'
            b'<score-partwise version="3.1">\n'
            b'  <part-list><score-part id="P1"><part-name>Vocal</part-name></score-part></part-list>\n'
            b'  <part id="P1"><measure number="1">'
            b'    <attributes><divisions>1</divisions></attributes>'
            b'    <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><type>quarter</type></note>'
            b'    <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration><type>quarter</type></note>'
            b'  </measure></part>\n'
            b'</score-partwise>\n'
        )
        tb_xml_path = r_root / "v2-track-b" / "demo-song" / "demo-song.leadsheet.musicxml"
        tb_xml_path.write_bytes(base_leadsheet_xml)
        ta_xml_path = r_root / "v2-track-a" / "demo-song" / "demo-song.piano.musicxml"
        ta_xml_path.write_bytes(base_leadsheet_xml)

        align_started = threading.Event()
        align_release = threading.Event()
        align_calls: list[dict] = []

        def mock_lyrics_aligner(
            song_id,
            raw_text,
            results_root,
            source_format="paste",
            language_hint="auto",
            device="auto",
            log_cb=None,
            preserve_locked=True,
            bilingual_mode="auto",
        ):
            from pianosheet.lyrics_align import save_lyrics_atomic

            align_calls.append({"song_id": song_id, "raw_text": raw_text, "source_format": source_format})
            if "hold" in raw_text:
                align_started.set()
                align_release.wait(timeout=5.0)
            doc = {
                "version": 1,
                "revision": 1,
                "song_id": song_id,
                "mode": "track_b",
                "source_format": source_format,
                "language_hint": language_hint,
                "stanzas": [{"id": "st_0", "source_idx": 0, "label": "Verse", "locked": False}],
                "lines": [{"id": "ln_0", "stanza_id": "st_0", "text": raw_text, "syllable_ids": ["sy_0", "sy_1"]}],
                "syllables": [
                    {
                        "id": "sy_0",
                        "stanza_id": "st_0",
                        "line_id": "ln_0",
                        "text": "Hel-",
                        "align_token": "hel",
                        "syllabic": "begin",
                        "lang": "en",
                        "measure_index": 0,
                        "slot_on": 0,
                        "start_s": 0.0,
                        "end_s": 0.5,
                        "confidence": 0.95,
                        "locked": False,
                    },
                    {
                        "id": "sy_1",
                        "stanza_id": "st_0",
                        "line_id": "ln_0",
                        "text": "lo",
                        "align_token": "lo",
                        "syllabic": "end",
                        "lang": "en",
                        "measure_index": 0,
                        "slot_on": 4,
                        "start_s": 0.5,
                        "end_s": 1.0,
                        "confidence": 0.95,
                        "locked": False,
                    },
                ],
                "cue_phrases": [],
            }
            return save_lyrics_atomic(song_id, doc, results_root)

        pdf_calls: list[Path] = []

        def mock_pdf_renderer(xml_path: Path, pdf_path: Path, timeout_s: int = 300, style_path: Path | None = None):
            pdf_calls.append(pdf_path)
            pdf_path.parent.mkdir(parents=True, exist_ok=True)
            pdf_path.write_bytes(b"%PDF-1.7\n" + b"L" * 128)
            return {"ok": True, "exit": 0, "size_bytes": 137, "pages": 1, "error": ""}

        app = create_app(
            results_root=r_root,
            uploads_root=u_root,
            lyrics_aligner=mock_lyrics_aligner,
            lyrics_pdf_renderer=mock_pdf_renderer,
        )
        c = Client(app, Response)

        # 1. Initially missing
        r0 = c.get("/api/lyrics/demo-song")
        assert r0.status_code == 200, r0.status_code
        assert r0.get_json() == {"exists": False}, r0.get_json()

        # 2. Align creates revision 1 and updates /api/songs
        r_al = c.post(
            "/api/lyrics/align",
            json={
                "song_id": "demo-song",
                "raw_text": "Hello",
                "source_format": "paste",
                "language_hint": "en",
                "device": "cpu",
            },
        )
        assert r_al.status_code == 202, r_al.data
        deadline = time.time() + 5.0
        while time.time() < deadline:
            jobs = c.get("/api/jobs").get_json()["jobs"]
            if jobs and jobs[0]["status"] in {"done", "error"}:
                assert jobs[0]["status"] == "done", jobs[0]
                break
            time.sleep(0.05)
        else:
            raise AssertionError("align job timed out")

        r_get = c.get("/api/lyrics/demo-song")
        assert r_get.status_code == 200
        lyr = r_get.get_json()
        assert lyr["revision"] == 1, lyr

        songs = c.get("/api/songs").get_json()["songs"]
        demo = next(s for s in songs if s["song_id"] == "demo-song")
        assert demo["has_lyrics"] is True, demo
        assert demo["lyrics_revision"] == 1, demo
        assert demo["lyrics_grid_source"] == "track_b", demo

        # 3. PUT with matching base_revision -> 200 (revision 2); stale base_revision -> 409
        lyr["lines"][0]["text"] = "Hello updated"
        r_put_ok = c.put(
            "/api/lyrics/demo-song",
            json={**lyr, "base_revision": 1},
        )
        assert r_put_ok.status_code == 200, r_put_ok.data
        assert r_put_ok.get_json()["revision"] == 2, r_put_ok.get_json()

        r_put_stale = c.put(
            "/api/lyrics/demo-song",
            json={**lyr, "base_revision": 1},
        )
        assert r_put_stale.status_code == 409, r_put_stale.status_code

        # 4. Active align job -> PUT returns 409 Conflict
        r_hold = c.post(
            "/api/lyrics/align",
            json={"song_id": "demo-song", "raw_text": "hold", "source_format": "paste"},
        )
        assert r_hold.status_code == 202
        assert align_started.wait(timeout=5.0), "align worker did not start"
        r_put_busy = c.put(
            "/api/lyrics/demo-song",
            json={**r_put_ok.get_json(), "base_revision": 2},
        )
        assert r_put_busy.status_code == 409, r_put_busy.status_code
        align_release.set()
        deadline = time.time() + 5.0
        while time.time() < deadline:
            jobs = c.get("/api/jobs").get_json()["jobs"]
            if jobs and jobs[0]["status"] in {"done", "error"}:
                break
            time.sleep(0.05)

        # 5. MusicXML ?lyrics=0 is byte-identical; ?lyrics=1 contains <lyric> (both inline and download=1)
        r_xml0 = c.get("/files/track-b/demo-song/demo-song.leadsheet.musicxml?lyrics=0")
        assert r_xml0.status_code == 200
        assert r_xml0.data == base_leadsheet_xml, "base XML was modified on ?lyrics=0"

        r_xml0_dl = c.get("/files/track-b/demo-song/demo-song.leadsheet.musicxml?lyrics=0&download=1")
        assert r_xml0_dl.status_code == 200
        assert r_xml0_dl.data == base_leadsheet_xml, "base XML was modified on ?lyrics=0&download=1"

        r_xml1 = c.get("/files/track-b/demo-song/demo-song.leadsheet.musicxml?lyrics=1")
        assert r_xml1.status_code == 200
        assert b"<lyric" in r_xml1.data, r_xml1.data

        r_xml1_dl = c.get("/files/track-b/demo-song/demo-song.leadsheet.musicxml?lyrics=1&download=1")
        assert r_xml1_dl.status_code == 200
        assert b"<lyric" in r_xml1_dl.data, r_xml1_dl.data
        assert "attachment" in (r_xml1_dl.headers.get("Content-Disposition") or ""), r_xml1_dl.headers

        # 5b. Variant PDF render accepts both "variant" and "variant_piano"
        v_key = "solo_novice__original__f1"
        v_dir = r_root / "v2-variants" / "demo-song" / v_key
        v_dir.mkdir(parents=True, exist_ok=True)
        (v_dir / "demo-song.piano.musicxml").write_bytes(base_leadsheet_xml)
        (v_dir / "report.json").write_text(json.dumps({"solo_source": "track_b_vocal"}), encoding="utf-8")
        for vt in ("variant", "variant_piano"):
            r_vp = c.post(
                "/api/lyrics/render-pdf",
                json={"song_id": "demo-song", "target": vt, "variant_key": v_key},
            )
            assert r_vp.status_code in {200, 202}, (vt, r_vp.status_code, r_vp.data)
            deadline = time.time() + 5.0
            while time.time() < deadline:
                jobs = c.get("/api/jobs").get_json()["jobs"]
                if not any(j["status"] in {"queued", "running"} for j in jobs):
                    break
                time.sleep(0.05)

        # 6. Async PDF render: 202 uncached -> done -> 200 cached + traversal guard
        r_pdf1 = c.post(
            "/api/lyrics/render-pdf",
            json={"song_id": "demo-song", "target": "b_leadsheet", "variant_key": None},
        )
        assert r_pdf1.status_code == 202, r_pdf1.data
        assert r_pdf1.get_json()["ready"] is False
        deadline = time.time() + 5.0
        while time.time() < deadline:
            jobs = c.get("/api/jobs").get_json()["jobs"]
            if jobs and jobs[0]["status"] in {"done", "error"}:
                assert jobs[0]["status"] == "done", jobs[0]
                break
            time.sleep(0.05)
        else:
            raise AssertionError("pdf job timed out")

        r_pdf2 = c.post(
            "/api/lyrics/render-pdf",
            json={"song_id": "demo-song", "target": "b_leadsheet", "variant_key": None},
        )
        assert r_pdf2.status_code == 200, r_pdf2.data
        body2 = r_pdf2.get_json()
        assert body2["ready"] is True and body2["url"].startswith("/files/lyrics-pdf/demo-song/"), body2

        r_pdf_file = c.get(body2["url"])
        assert r_pdf_file.status_code == 200 and r_pdf_file.data.startswith(b"%PDF-1.7")
        assert c.get("/files/lyrics-pdf/..%2Fsecret/b_leadsheet_r1_l1.pdf").status_code in {400, 403, 404}
        assert c.get("/files/lyrics-pdf/demo-song/..%2Fsecret.pdf").status_code in {400, 403, 404}

        # Check older revision pruning
        pdf_cache_dir = r_root / "v2-lyrics" / "demo-song" / "pdf_cache"
        old_pdf = pdf_cache_dir / "b_leadsheet_r0_l1.pdf"
        old_pdf.write_bytes(b"%PDF-1.7\nold")
        # Force new revision via PUT
        cur_lyr = c.get("/api/lyrics/demo-song").get_json()
        r_bump = c.put("/api/lyrics/demo-song", json={**cur_lyr, "base_revision": cur_lyr["revision"]})
        assert r_bump.status_code == 200
        r_pdf3 = c.post(
            "/api/lyrics/render-pdf",
            json={"song_id": "demo-song", "target": "b_leadsheet", "variant_key": None},
        )
        assert r_pdf3.status_code == 202
        deadline = time.time() + 5.0
        while time.time() < deadline:
            jobs = c.get("/api/jobs").get_json()["jobs"]
            if jobs and jobs[0]["status"] in {"done", "error"}:
                assert jobs[0]["status"] == "done", jobs[0]
                break
            time.sleep(0.05)
        assert not old_pdf.exists(), "older cached PDF revision was not pruned"

        # 7. DELETE /api/songs/demo-song deletes results/v2-lyrics/demo-song/
        assert (r_root / "v2-lyrics" / "demo-song").is_dir()
        r_del_song = c.delete("/api/songs/demo-song")
        assert r_del_song.status_code == 200, r_del_song.data
        assert not (r_root / "v2-lyrics" / "demo-song").exists()

        # 8. /static/lyrics_ui.js whitelist (either 200 if present or 404 if file not created yet, never 403)
        # Just verify our whitelist doesn't reject it by ensuring route is reached cleanly.
    return "lyrics API + 409 guards + XML toggle + async PDF cache/prune + cleanup PASS"


def _test_12_lyrics_ui_wiring() -> str:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = tdp / "uploads"
        _make_fixture(r_root)
        app = create_app(results_root=r_root, uploads_root=u_root)
        c = Client(app, Response)

        r_js = c.get("/static/lyrics_ui.js")
        assert r_js.status_code == 200 and b"LyricsUI" in r_js.data, r_js.status_code
        assert b"/api/lyrics/render-pdf" in r_js.data, "lyrics_ui.js missing async lyrics PDF endpoint"

        html = c.get("/").data
        for token in (
            b"toggle-lyrics-check",
            b"toggle-lyrics-panel-btn",
            b"lyrics-drawer",
            b"lyric-popover",
            b"lyrics-bilingual-select",
            b"ktv-font-size-select",
        ):
            assert token in html, f"Missing lyrics UI token: {token}"

        idx_lyrics_js = html.find(b"/static/lyrics_ui.js")
        idx_app_js = html.find(b"/static/app.js")
        assert 0 <= idx_lyrics_js < idx_app_js, "lyrics_ui.js must be loaded before app.js"

        app_js = c.get("/static/app.js").data
        assert b"LyricsUI" in app_js, "app.js missing LyricsUI integration"
        assert b"requestPdfWithLyrics" in app_js, "app.js missing async lyrics PDF call"
        assert b"lyrics=" in app_js, "app.js missing ?lyrics= query param wiring"
        assert b"wnToAudioSeconds" in app_js, "app.js missing wnToAudioSeconds helper"
        assert b"UnknownExpressionTextAlignment" in app_js, "app.js missing OSMD cue alignment rule"
        assert b"UnknownTextHeight" in app_js, "app.js missing OSMD cue font height rule"

        # Assert #piano-karaoke-bar exists inside #piano-pane
        html_str = html.decode("utf-8")
        pane_start = html_str.find('id="piano-pane"')
        assert pane_start >= 0, "Missing #piano-pane"
        open_tag_start = html_str.rfind("<div", 0, pane_start)
        depth = 0
        pos = open_tag_start
        pane_end = -1
        while pos < len(html_str):
            next_open = html_str.find("<div", pos)
            next_close = html_str.find("</div>", pos)
            if next_close == -1:
                break
            if next_open != -1 and next_open < next_close:
                depth += 1
                pos = next_open + 4
            else:
                depth -= 1
                pos = next_close + 6
                if depth == 0:
                    pane_end = pos
                    break
        assert pane_end > pane_start, "Unclosed #piano-pane"
        pane_html = html_str[open_tag_start:pane_end]
        assert 'id="piano-karaoke-bar"' in pane_html, "#piano-karaoke-bar must be inside #piano-pane"
    return "lyrics_ui.js 200 OK + DOM IDs + script order + app.js wiring + #piano-karaoke-bar verified"


def _test_13_guide_routes_and_guards() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        r_root = Path(tmp) / "results"
        u_root = Path(tmp) / "uploads"
        g_empty = Path(tmp) / "guide_empty"
        app_empty = create_app(results_root=r_root, uploads_root=u_root, guide_root=g_empty)
        c_empty = Client(app_empty)

        r_home = c_empty.get("/")
        assert r_home.status_code == 200
        assert b'id="open-guide-btn"' in r_home.data
        assert b'href="/guide"' in r_home.data

        r_redir = c_empty.get("/guide", follow_redirects=False)
        assert r_redir.status_code == 302, f"Expected 302 on /guide, got {r_redir.status_code}"
        assert r_redir.headers.get("Location", "").endswith("/guide/")

        r_ph = c_empty.get("/guide/")
        assert r_ph.status_code == 200
        assert "使用說明尚未建置".encode("utf-8") in r_ph.data

        g_built = Path(tmp) / "guide_built"
        (g_built / "screenshots").mkdir(parents=True, exist_ok=True)
        (g_built / "index.html").write_text("<h1>PianoStudio Guide</h1>", encoding="utf-8")
        (g_built / "screenshots" / "a.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        mp4_bytes = b"0123456789abcdef"
        (g_built / "01-feature-overview.mp4").write_bytes(mp4_bytes)

        app = create_app(results_root=r_root, uploads_root=u_root, guide_root=g_built)
        c = Client(app)

        r_idx = c.get("/guide/")
        assert r_idx.status_code == 200 and b"PianoStudio Guide" in r_idx.data

        r_png = c.get("/guide/screenshots/a.png")
        assert r_png.status_code == 200 and r_png.data.startswith(b"\x89PNG")

        r_head = c.head("/guide/01-feature-overview.mp4")
        assert r_head.status_code == 200
        assert "video/mp4" in (r_head.headers.get("Content-Type") or "")
        assert r_head.headers.get("Content-Length") == str(len(mp4_bytes))
        assert r_head.data == b""

        r_range = c.get("/guide/01-feature-overview.mp4", headers={"Range": "bytes=0-9"})
        assert r_range.status_code == 206 and r_range.data == b"0123456789"

        for bad in (
            "/guide/%2e%2e/ui.py",
            "/guide/..%5cui.py",
            "/guide/a%00.png",
        ):
            r_bad = c.get(bad)
            assert r_bad.status_code in (400, 404), f"Expected 400/404 for {bad}, got {r_bad.status_code}"
    return "topbar link + /guide 302 + placeholder + HEAD/Range 206 + traversal guards PASS"


@contextlib.contextmanager
def _temp_env(updates: dict[str, str | None]):
    keys = tuple(updates.keys())
    saved = {k: os.environ.get(k) for k in keys}
    try:
        for k, v in updates.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        yield
    finally:
        for k in keys:
            os.environ.pop(k, None)
            if saved[k] is not None:
                os.environ[k] = saved[k]


@contextlib.contextmanager
def _forbid_torch_import():
    real_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "torch" or name.startswith("torch."):
            raise AssertionError(f"Unexpected import of {name!r} during non-blocking UI/health check")
        return real_import(name, globals, locals, fromlist, level)

    with patch("builtins.__import__", side_effect=guarded_import):
        yield


def _test_14_health_roots_and_hw_badge() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        tdp = Path(tmp)
        data_dir = tdp / "portable_data"
        guide_dir = tdp / "portable_guide"
        ta_song = data_dir / "v2-track-a" / "portable-song"
        ta_song.mkdir(parents=True, exist_ok=True)
        (ta_song / "report.json").write_text(
            json.dumps(
                {
                    "song_id": "portable-song",
                    "title": "Portable Song",
                    "key": "C major",
                    "meter": "4/4",
                    "bpm": 120,
                    "violations": [],
                    "roundtrip": {"piano": {"ok": True}},
                    "separation": {"mode": "none"},
                    "hand_split": {"lh_notes": 1, "rh_notes": 1},
                    "outputs": {},
                }
            ),
            encoding="utf-8",
        )
        guide_dir.mkdir(parents=True, exist_ok=True)
        (guide_dir / "index.html").write_text("<h1>Portable Guide Marker</h1>", encoding="utf-8")

        # 1. Dynamic roots via env + non-blocking /api/health without importing torch
        torch_was_loaded = "torch" in sys.modules
        with _temp_env(
            {
                "PIANOSHEET_DATA_DIR": str(data_dir),
                "PIANOSHEET_GUIDE_DIR": str(guide_dir),
                "PIANOSHEET_RESOLVED_DEVICE": None,
                "PIANOSHEET_GPU_NAME": None,
                "HF_HUB_OFFLINE": None,
            }
        ):
            with _forbid_torch_import():
                app = create_app()
                c = Client(app, Response)

                r_h = c.get("/api/health")
                assert r_h.status_code == 200, r_h.status_code
                h_data = r_h.get_json()
                assert h_data["ok"] is True, h_data
                assert h_data["version"] == APP_VERSION, h_data
                assert h_data["device"] == "probing", h_data
                assert h_data["gpu_name"] is None, h_data
                assert isinstance(h_data["offline_mode"], bool) and h_data["offline_mode"] is False, h_data
                if not torch_was_loaded:
                    assert "torch" not in sys.modules, "torch must not be imported by create_app() or /api/health"

                # Dynamic PIANOSHEET_DATA_DIR and PIANOSHEET_GUIDE_DIR honored
                r_songs = c.get("/api/songs")
                assert r_songs.status_code == 200
                song_ids = [s["song_id"] for s in r_songs.get_json()["songs"]]
                assert "portable-song" in song_ids, song_ids

                r_guide = c.get("/guide/")
                assert r_guide.status_code == 200 and b"Portable Guide Marker" in r_guide.data, r_guide.data

        # 2. Cached cuda & cpu states on /api/health without importing torch
        with _temp_env(
            {
                "PIANOSHEET_DATA_DIR": str(data_dir),
                "PIANOSHEET_GUIDE_DIR": str(guide_dir),
                "PIANOSHEET_RESOLVED_DEVICE": "cuda",
                "PIANOSHEET_GPU_NAME": "NVIDIA GeForce RTX 5070 Ti",
                "HF_HUB_OFFLINE": "1",
            }
        ):
            with _forbid_torch_import():
                r_cuda = c.get("/api/health")
                assert r_cuda.status_code == 200
                d_cuda = r_cuda.get_json()
                assert d_cuda == {
                    "ok": True,
                    "version": APP_VERSION,
                    "device": "cuda",
                    "gpu_name": "NVIDIA GeForce RTX 5070 Ti",
                    "offline_mode": True,
                }, d_cuda

        with _temp_env(
            {
                "PIANOSHEET_DATA_DIR": str(data_dir),
                "PIANOSHEET_GUIDE_DIR": str(guide_dir),
                "PIANOSHEET_RESOLVED_DEVICE": "cpu",
                "PIANOSHEET_GPU_NAME": None,
                "HF_HUB_OFFLINE": "0",
            }
        ):
            with _forbid_torch_import():
                r_cpu = c.get("/api/health")
                assert r_cpu.status_code == 200
                d_cpu = r_cpu.get_json()
                assert d_cpu == {
                    "ok": True,
                    "version": APP_VERSION,
                    "device": "cpu",
                    "gpu_name": None,
                    "offline_mode": False,
                }, d_cpu

        # 3. Static HTML/JS contains #hw-badge, /api/health fetch, and pywebview open_guide hook
        r_html = c.get("/").data
        assert b'id="hw-badge"' in r_html, "index.html missing #hw-badge"
        r_js = c.get("/static/app.js").data
        assert b"/api/health" in r_js, "app.js missing /api/health fetch"
        assert b"open_guide" in r_js, "app.js missing pywebview open_guide hook"

        # 4. _default_pipeline_runner passes device="auto" (not hardcoded "cuda")
        captured_calls = []

        def fake_track_a(**kwargs):
            captured_calls.append(kwargs)
            return {
                "key": "C major",
                "meter": "4/4",
                "bpm": 120,
                "violations": [],
                "separation": {"rms_ratio": 0.5},
            }

        with patch("pianosheet.track_a.process_song", side_effect=fake_track_a):
            _default_pipeline_runner(
                {
                    "song_id": "portable-song",
                    "title": "Portable Song",
                    "audio_path": str(tdp / "dummy.mp3"),
                    "mode": "track_a",
                    "sep_mode": "none",
                    "vocal_octave": "auto",
                    "force": False,
                },
                data_dir,
                lambda _m: None,
            )
        assert len(captured_calls) == 1, captured_calls
        assert captured_calls[0]["device"] == "auto", captured_calls[0]

    return "non-blocking /api/health + dynamic roots + #hw-badge + device='auto' PASS"


def _test_15_pack_export_routes_and_cleanup() -> str:
    import threading
    import urllib.parse
    import zipfile
    from pianosheet.song_pack import SCHEMA_VERSION, compute_pack_fingerprint, pack_meta_path, pack_zip_path
    from pianosheet.ui import STATIC_ALLOWED_FILES

    # Allowlist check
    assert "storage_adapter.js" in STATIC_ALLOWED_FILES, STATIC_ALLOWED_FILES
    assert "vendor/fflate.min.js" in STATIC_ALLOWED_FILES, STATIC_ALLOWED_FILES

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = tdp / "uploads"
        _make_fixture(r_root)

        # Also create a CJK/Korean/space song_id fixture
        cjk_id = "測試 곡 demo"
        cjk_ta = r_root / "v2-track-a" / cjk_id
        cjk_ta.mkdir(parents=True, exist_ok=True)
        (cjk_ta / "report.json").write_text(
            json.dumps(
                {
                    "song_id": cjk_id,
                    "title": cjk_id,
                    "key": "C major",
                    "meter": "4/4",
                    "bpm": 100,
                    "violations": [],
                    "roundtrip": {"piano": {"ok": True}},
                    "separation": {"mode": "none"},
                    "hand_split": {"lh_notes": 1, "rh_notes": 1},
                    "outputs": {},
                }
            ),
            encoding="utf-8",
        )

        export_started = threading.Event()
        export_release = threading.Event()
        export_calls: list[str] = []

        def mock_pack_exporter(
            song_id: str,
            results_root: Path,
            out_zip_path: Path | None = None,
            audio_bitrate: str = "160k",
            force: bool = False,
            log_cb=None,
        ) -> dict:
            export_calls.append(song_id)
            if song_id == "demo-song":
                export_started.set()
                export_release.wait(timeout=5.0)
            if log_cb:
                log_cb(f"mock packing {song_id}")
            zp = out_zip_path if out_zip_path is not None else pack_zip_path(song_id, results_root)
            mp = pack_meta_path(song_id, results_root)
            zp.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(zp, "w") as zf:
                zf.writestr("manifest.json", json.dumps({"schema_version": SCHEMA_VERSION, "song_id": song_id}))
            fp, _ = compute_pack_fingerprint(song_id, results_root, audio_bitrate=audio_bitrate)
            mp.write_text(
                json.dumps(
                    {
                        "song_id": song_id,
                        "schema_version": SCHEMA_VERSION,
                        "fingerprint": fp,
                        "audio_bitrate": audio_bitrate,
                        "zip_bytes": zp.stat().st_size,
                    }
                ),
                encoding="utf-8",
            )
            return {
                "song_id": song_id,
                "zip_path": str(zp),
                "meta_path": str(mp),
                "fingerprint": fp,
                "cache_hit": False,
                "zip_bytes": zp.stat().st_size,
                "assets_total_bytes": zp.stat().st_size,
                "audio_bitrate": audio_bitrate,
                "file_count": 1,
                "schema_version": SCHEMA_VERSION,
            }

        app = create_app(
            results_root=r_root,
            uploads_root=u_root,
            pack_exporter=mock_pack_exporter,
        )
        c = Client(app, Response)

        # Static traversal guard & Task 3 asset checks
        assert c.get("/static/../ui.py").status_code == 404
        assert c.get("/static/storage_adapter.js").status_code == 200
        assert c.get("/static/vendor/fflate.min.js").status_code == 200

        # Status idle before any export
        r_idle = c.get("/api/export-pack/demo-song/status")
        assert r_idle.status_code == 200, r_idle.status_code
        d_idle = r_idle.get_json()
        assert d_idle["status"] == "idle", d_idle

        # Missing song -> 404
        r_miss = c.post("/api/export-pack/missing-song")
        assert r_miss.status_code == 404, r_miss.status_code

        # Trigger export -> 202, duplicate POST coalesces without duplicating work
        r_post1 = c.post("/api/export-pack/demo-song")
        assert r_post1.status_code == 202, r_post1.data
        assert r_post1.get_json()["status"] in {"queued", "running"}
        assert export_started.wait(timeout=5.0), "mock_pack_exporter did not start"

        r_post2 = c.post("/api/export-pack/demo-song")
        assert r_post2.status_code == 202, r_post2.data
        assert r_post2.get_json()["status"] in {"queued", "running"}

        # GPU JobManager must remain untouched
        jobs_snap = c.get("/api/jobs").get_json()
        assert jobs_snap["busy"] is False and jobs_snap["jobs"] == [], jobs_snap

        # Release and poll until done
        export_release.set()
        deadline = time.time() + 5.0
        st_data = {}
        while time.time() < deadline:
            r_st = c.get("/api/export-pack/demo-song/status")
            assert r_st.status_code == 200
            st_data = r_st.get_json()
            if st_data["status"] in {"done", "error"}:
                break
            time.sleep(0.05)
        assert st_data.get("status") == "done", st_data
        assert export_calls == ["demo-song"], export_calls
        assert st_data["download_url"] == "/files/packs/demo-song.pianosheet.zip?download=1", st_data
        assert isinstance(st_data["size_bytes"], int) and st_data["size_bytes"] > 0, st_data

        # Download ZIP bytes
        r_dl = c.get(st_data["download_url"])
        assert r_dl.status_code == 200, r_dl.status_code
        assert r_dl.data.startswith(b"PK"), r_dl.data[:16]
        assert "application/zip" in (r_dl.headers.get("Content-Type") or ""), r_dl.headers
        assert "attachment" in (r_dl.headers.get("Content-Disposition") or ""), r_dl.headers
        r_dl.close()

        # Cache hit on subsequent POST without force -> 200
        r_hit = c.post("/api/export-pack/demo-song")
        assert r_hit.status_code == 200, r_hit.data
        d_hit = r_hit.get_json()
        assert d_hit["status"] == "done" and d_hit["cache_hit"] is True, d_hit
        assert export_calls == ["demo-song"], "cache hit should not re-run exporter"

        # CJK/Korean/space song_id URL quoting and download
        cjk_encoded = urllib.parse.quote(cjk_id, safe="")
        r_cjk = c.post(f"/api/export-pack/{cjk_encoded}")
        assert r_cjk.status_code == 202, r_cjk.data
        deadline = time.time() + 5.0
        cjk_st = {}
        while time.time() < deadline:
            r_cst = c.get(f"/api/export-pack/{cjk_encoded}/status")
            assert r_cst.status_code == 200
            cjk_st = r_cst.get_json()
            if cjk_st["status"] in {"done", "error"}:
                break
            time.sleep(0.05)
        assert cjk_st.get("status") == "done", cjk_st
        expected_cjk_dl = f"/files/packs/{urllib.parse.quote(f'{cjk_id}.pianosheet.zip', safe='')}?download=1"
        assert cjk_st["download_url"] == expected_cjk_dl, (cjk_st["download_url"], expected_cjk_dl)
        r_cjk_dl = c.get(cjk_st["download_url"])
        assert r_cjk_dl.status_code == 200 and r_cjk_dl.data.startswith(b"PK"), r_cjk_dl.status_code
        r_cjk_dl.close()

        # Path traversal & suffix guards on /files/packs/
        assert c.get("/files/packs/../../secret.zip").status_code in {400, 404}
        assert c.get("/files/packs/..%2F..%2Fsecret.zip").status_code in {400, 404}
        assert c.get("/files/packs/other.txt").status_code == 404

        # Orphan cleanup on DELETE /api/songs/demo-song
        zp = pack_zip_path("demo-song", r_root)
        mp = pack_meta_path("demo-song", r_root)
        assert zp.is_file() and mp.is_file()
        r_del = c.delete("/api/songs/demo-song")
        assert r_del.status_code == 200, r_del.data
        assert not zp.exists(), "v2-packs zip was not removed"
        assert not mp.exists(), "v2-packs meta.json was not removed"

    return "PackExportManager + coalescing + CJK download + guards + orphan cleanup PASS"


def _test_16_dual_mode_pwa_wiring() -> str:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = r_root / "ui-uploads"
        _make_fixture(r_root)
        app = create_app(results_root=r_root, uploads_root=u_root)
        c = Client(app, Response)

        html = c.get("/").data.decode("utf-8")
        for token in (
            "vendor/fflate.min.js",
            "storage_adapter.js",
            "import-pack-btn",
            "pack-file-input",
            "pwa-install-banner",
            "pwa-storage-usage",
        ):
            assert token in html, f"Missing index.html token: {token}"

        app_js = c.get("/static/app.js").data.decode("utf-8")
        for token in (
            "PianoStorage",
            "/api/export-pack/",
            "offline-pwa",
            "disposeStemBufferCache",
            "ownedBlobUrls",
            "resolveMusicXmlUrl",
            "resolvePdfUrl",
        ):
            assert token in app_js, f"Missing app.js token: {token}"

        # Guard ?download=1 against blob: URLs and avoid appending ?lyrics=1 directly
        assert 'startsWith("blob:")' in app_js or "startsWith('blob:')" in app_js, (
            "app.js must guard blob: URLs against ?download=1 / ?lyrics=1"
        )
        assert "OFFLINE_PWA" in app_js and "requestPdfWithLyrics" in app_js, (
            "app.js must guard requestPdfWithLyrics in Offline PWA mode"
        )
        # Ensure Offline PWA branch skips requestPdfWithLyrics
        assert "!OFFLINE_PWA" in app_js, "app.js must gate Server-only calls with !OFFLINE_PWA"

        lyrics_js = c.get("/static/lyrics_ui.js").data.decode("utf-8")
        assert "PianoStorage" in lyrics_js and "loadLyrics" in lyrics_js, (
            "lyrics_ui.js must delegate lyric loading to PianoStorage.loadLyrics"
        )

        # Ruling 3: zero literal "/static/" strings in JS/CSS assets
        for static_path in (
            "/static/app.js",
            "/static/lyrics_ui.js",
            "/static/storage_adapter.js",
            "/static/midi_practice.js",
            "/static/style.css",
        ):
            body = c.get(static_path).data.decode("utf-8")
            assert "/static/" not in body, f"Forbidden '/static/' literal in {static_path}"

    return "Dual-mode PWA markup, PianoStorage wiring, blob guards & /static/ cleanliness PASS"


def _test_17_ipad_stand_polish() -> str:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = r_root / "ui-uploads"
        _make_fixture(r_root)
        app = create_app(results_root=r_root, uploads_root=u_root)
        c = Client(app, Response)

        html = c.get("/").data.decode("utf-8")
        assert "viewport-fit=cover" in html, "index.html viewport meta must include viewport-fit=cover"

        css = c.get("/static/style.css").data.decode("utf-8")
        assert "safe-area-inset-" in css, "style.css missing safe-area-inset-* rules"
        assert "touch-action: none" in css, "style.css missing touch-action: none on splitter"
        assert "(pointer: coarse)" in css, "style.css missing @media (pointer: coarse) touch targets"
        assert "/static/" not in css, "Forbidden '/static/' literal in style.css"

        storage_js = c.get("/static/storage_adapter.js").data.decode("utf-8")
        assert "createWakeLockController" in storage_js, "storage_adapter.js missing createWakeLockController"
        assert "shouldFallbackStemMedia" in storage_js, "storage_adapter.js missing shouldFallbackStemMedia"
        assert "/static/" not in storage_js, "Forbidden '/static/' literal in storage_adapter.js"

        app_js = c.get("/static/app.js").data.decode("utf-8")
        assert "wakeLock" in app_js, "app.js missing wakeLock integration"
        assert "acquireWakeLock" in app_js and "releaseWakeLock" in app_js, "app.js missing acquireWakeLock/releaseWakeLock"
        assert "stemMediaFallback" in app_js, "app.js missing stemMediaFallback Safari audio fallback"
        assert "shouldFallbackStemMedia" in app_js, "app.js missing shouldFallbackStemMedia check"
        assert "audioSession" in app_js, "app.js missing navigator.audioSession playback config"
        assert 'audioCtx.state !== "running"' in app_js, "app.js missing interrupted AudioContext state check"
        assert "startPianoWaPlayback" in app_js, "app.js missing WebAudio piano playback fallback"
        assert "已切換相容變速模式（音高可能略微變化）" in app_js, "app.js missing fallback toast message"
        assert "/static/" not in app_js, "Forbidden '/static/' literal in app.js"

    return "iPadOS viewport-fit=cover, safe-area/touch CSS, Wake Lock & Safari fallback PASS"


def _test_18_song_rename_lock_and_sort_stability() -> str:
    import time
    from pianosheet.score_assets import get_song_op_lock

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = r_root / "ui-uploads"

        minimal_xml = (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 3.1 Partwise//EN" '
            '"http://www.musicxml.org/dtds/partwise.dtd">\n'
            '<score-partwise version="3.1">\n'
            '  <work><work-title>Old Title</work-title></work>\n'
            '  <movement-title>Old Title</movement-title>\n'
            '  <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>\n'
            '  <part id="P1"><measure number="1"><note><rest/><duration>4</duration></note></measure></part>\n'
            '</score-partwise>\n'
        )

        # 1. Create song_older (Track A + Track B + 1 variant + cached lyrics PDF)
        ta_old = r_root / "v2-track-a" / "song_older"
        tb_old = r_root / "v2-track-b" / "song_older"
        var_old = r_root / "v2-variants" / "song_older" / "accomp_novice__original__f1"
        pdf_cache = r_root / "v2-lyrics" / "song_older" / "pdf_cache"
        for d in (ta_old, tb_old, var_old, pdf_cache):
            d.mkdir(parents=True, exist_ok=True)

        (ta_old / "report.json").write_text(
            json.dumps({"song_id": "song_older", "title": "Old Title — Piano", "key": "C major", "meter": "4/4", "bpm": 100}),
            encoding="utf-8",
        )
        (ta_old / "song_older.piano.musicxml").write_text(minimal_xml, encoding="utf-8")
        (tb_old / "report.json").write_text(
            json.dumps({"song_id": "song_older", "title": "Old Title", "key": "C major", "meter": "4/4", "bpm": 100}),
            encoding="utf-8",
        )
        (tb_old / "song_older.piano.musicxml").write_text(minimal_xml, encoding="utf-8")
        (tb_old / "song_older.leadsheet.musicxml").write_text(minimal_xml, encoding="utf-8")
        (var_old / "report.json").write_text(
            json.dumps({"song_id": "song_older", "profile": "accomp_novice", "title": "Old Title — Easy Accomp (Novice)"}),
            encoding="utf-8",
        )
        (var_old / "song_older.piano.musicxml").write_text(minimal_xml, encoding="utf-8")
        cached_pdf = pdf_cache / "a_piano_r1_l1.pdf"
        cached_pdf.write_bytes(b"%PDF-1.4 dummy")

        # Set older mtime explicitly
        older_ts = time.time() - 3600.0
        os.utime(ta_old / "report.json", (older_ts, older_ts))
        os.utime(tb_old / "report.json", (older_ts, older_ts))

        # Create song_newer (pure Track A with " — Piano" suffix, newer mtime)
        ta_new = r_root / "v2-track-a" / "song_newer"
        ta_new.mkdir(parents=True, exist_ok=True)
        (ta_new / "report.json").write_text(
            json.dumps({"song_id": "song_newer", "title": "Song — Piano", "key": "G major", "meter": "4/4", "bpm": 120}),
            encoding="utf-8",
        )

        app = create_app(results_root=r_root, uploads_root=u_root)
        c = Client(app, Response)

        # 9. Pure Track A default "Song — Piano" strips suffix
        r_list0 = c.get("/api/songs")
        assert r_list0.status_code == 200
        songs0 = json.loads(r_list0.data)["songs"]
        assert [s["song_id"] for s in songs0] == ["song_newer", "song_older"], songs0
        assert songs0[0]["title"] == "Song", f"Expected stripped suffix 'Song', got {songs0[0]['title']!r}"

        # 2. Bad input -> 400; missing song -> 404
        for bad_title in ("", "   ", "\x00\x01\n", "a" * 121):
            r_bad = c.patch("/api/songs/song_older", json={"title": bad_title})
            assert r_bad.status_code == 400, f"Expected 400 for {bad_title!r}, got {r_bad.status_code}"
        r_404 = c.patch("/api/songs/nonexistent_song", json={"title": "Valid"})
        assert r_404.status_code == 404, r_404.status_code

        # 3. Valid rename -> 200
        new_name = "安靜 (周杰倫)"
        r_ok = c.patch("/api/songs/song_older", json={"title": f"  {new_name}  "})
        assert r_ok.status_code == 200, f"PATCH failed: {r_ok.status_code} {r_ok.data}"
        payload = json.loads(r_ok.data)
        assert payload == {"song_id": "song_older", "title": new_name}, payload

        # 4. Sort stability: song_newer stays before song_older
        songs1 = json.loads(c.get("/api/songs").data)["songs"]
        assert [s["song_id"] for s in songs1] == ["song_newer", "song_older"], [s["song_id"] for s in songs1]
        assert songs1[1]["title"] == new_name, songs1[1]["title"]

        # 5. Track A & B MusicXML titles updated (and DOCTYPE preserved)
        for xml_p in (ta_old / "song_older.piano.musicxml", tb_old / "song_older.piano.musicxml", tb_old / "song_older.leadsheet.musicxml"):
            txt = xml_p.read_text(encoding="utf-8")
            assert "<!DOCTYPE score-partwise" in txt, f"DOCTYPE lost in {xml_p}"
            assert f"<work-title>{new_name}</work-title>" in txt, txt
            assert f"<movement-title>{new_name}</movement-title>" in txt, txt

        # 6. Variant MusicXML preserves " — Easy Accomp (Novice)"
        expected_var_title = f"{new_name} — Easy Accomp (Novice)"
        vtxt = (var_old / "song_older.piano.musicxml").read_text(encoding="utf-8")
        assert f"<work-title>{expected_var_title}</work-title>" in vtxt, vtxt
        assert f"<movement-title>{expected_var_title}</movement-title>" in vtxt, vtxt
        vrep = json.loads((var_old / "report.json").read_text(encoding="utf-8"))
        assert vrep["title"] == expected_var_title and vrep.get("custom_title") is True

        # 7. Cached lyrics PDF cleared
        assert not cached_pdf.exists(), "v2-lyrics/song_older/pdf_cache/*.pdf must be cleared on rename"

        # 8. Contended lock -> 409 for both PATCH and DELETE
        # Note: RLock is re-entrant in same thread, so acquire from another thread to simulate contention
        import threading
        held = threading.Event()
        release = threading.Event()

        def _hold():
            lk = get_song_op_lock("song_older")
            lk.acquire()
            held.set()
            release.wait(timeout=5.0)
            lk.release()

        t = threading.Thread(target=_hold, daemon=True)
        t.start()
        assert held.wait(timeout=2.0)
        try:
            r_p409 = c.patch("/api/songs/song_older", json={"title": "Another"})
            assert r_p409.status_code == 409, f"Expected 409 on locked PATCH, got {r_p409.status_code}"
            r_d409 = c.delete("/api/songs/song_older")
            assert r_d409.status_code == 409, f"Expected 409 on locked DELETE, got {r_d409.status_code}"
        finally:
            release.set()
            t.join(timeout=2.0)

    return "PATCH rename, XML/variant titles, pdf_cache clear, sort_ts stability & 409 lock PASS"


def _test_19_library_search_and_rename_ui_markers() -> str:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = r_root / "ui-uploads"
        _make_fixture(r_root)
        app = create_app(results_root=r_root, uploads_root=u_root)
        c = Client(app, Response)

        html = c.get("/").data.decode("utf-8")
        for marker in (
            "library-search-input",
            "library-select-all-btn",
            "library-qr-share-btn",
            "library-sel-count",
            "rename-modal",
            "rename-input",
            "rename-cancel-btn",
            "rename-confirm-btn",
        ):
            assert marker in html, f"index.html missing marker: {marker}"

        app_js = c.get("/static/app.js").data.decode("utf-8")
        for marker in (
            "/api/songs/",
            "PATCH",
            "song-sel-check",
            "chip-meta",
            "tag-l",
            "rename-song-btn",
            "getSelectedSongIdsForShare",
        ):
            assert marker in app_js, f"app.js missing marker: {marker}"
        assert "/static/" not in app_js, "Forbidden '/static/' literal in app.js"

        css = c.get("/static/style.css").data.decode("utf-8")
        for marker in (".library-toolbar", ".chip-meta", ".tag-l", ".rename-song-btn"):
            assert marker in css, f"style.css missing selector: {marker}"
        assert "/static/" not in css, "Forbidden '/static/' literal in style.css"

    return "Library search, metadata chips, multi-select & rename modal markers PASS"


def _test_20_lan_share_modal_and_routes() -> str:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = r_root / "ui-uploads"
        _make_fixture(r_root)
        app = create_app(results_root=r_root, uploads_root=u_root)
        try:
            c = Client(app, Response)
            html = c.get("/").data.decode("utf-8")
            for marker in (
                "lan-share-pill",
                "lan-share-modal",
                "lan-ip-select",
                "lan-qr-box",
                "lan-share-url",
                "lan-progress-text",
                "lan-opt-accomp-novice",
                "lan-opt-accomp-beginner",
                "lan-opt-solo",
                "lan-opt-white-key",
                "lan-opt-lyrics-pdf",
                "lan-local-dl-btn",
                "lan-modal-close-btn",
                "lan-stop-share-btn",
                "lan-firewall-tips",
            ):
                assert marker in html, f"index.html missing LAN share marker: {marker}"

            app_js = c.get("/static/app.js").data.decode("utf-8")
            for marker in (
                "/api/lan-share/start",
                "/api/lan-share/switch-ip",
                "/api/lan-share/status",
                "/api/lan-share/stop",
                "pianosheet_ipad_pack_prefs",
                "openLanShareModal",
            ):
                assert marker in app_js, f"app.js missing LAN share marker: {marker}"
            assert "/static/" not in app_js, "Forbidden '/static/' literal in app.js"

            css = c.get("/static/style.css").data.decode("utf-8")
            for marker in ("#lan-qr-box", "#lan-share-pill"):
                assert marker in css, f"style.css missing LAN share selector: {marker}"
            assert "/static/" not in css, "Forbidden '/static/' literal in style.css"
        finally:
            if hasattr(app, "close_lan_share"):
                app.close_lan_share()

    return "LAN QR share modal, topbar pill & API route wiring markers PASS"


def _test_21_practice_tools_wiring() -> str:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = r_root / "ui-uploads"
        _make_fixture(r_root)
        app = create_app(results_root=r_root, uploads_root=u_root)
        try:
            c = Client(app, Response)

            r_js = c.get("/static/practice_tools.js")
            assert r_js.status_code == 200, f"Expected 200 for practice_tools.js, got {r_js.status_code}"
            pt_js = r_js.data.decode("utf-8")
            assert "PianoPractice" in pt_js
            assert "/static/" not in pt_js, "Forbidden '/static/' literal in practice_tools.js"

            html = c.get("/").data.decode("utf-8")
            for marker in (
                "osmd-stage-inner",
                "practice-ab-overlay",
                "practice-countin-overlay",
                "practice-bar",
                "practice-countin-btn",
                "practice-ab-a-btn",
                "practice-ab-b-btn",
                "practice-ab-toggle-btn",
                "practice-ab-clear-btn",
                "practice-ab-label",
                "practice-sections-bar",
                "stand-focus-btn",
                "stand-focus-bar",
                "stand-focus-play-btn",
                "stand-focus-stop-btn",
                "stand-focus-speed-select",
                "stand-focus-countin-btn",
                "stand-focus-ab-toggle-btn",
                "stand-section-select",
                "stand-focus-exit-btn",
            ):
                assert marker in html, f"index.html missing practice marker: {marker}"

            idx_pt = html.find("/static/practice_tools.js")
            idx_app = html.find("/static/app.js")
            assert 0 <= idx_pt < idx_app, "practice_tools.js must be loaded before app.js"

            # Verify #practice-ab-overlay is inside #osmd-stage-inner and NOT inside #osmd-container
            inner_start = html.find('id="osmd-stage-inner"')
            container_start = html.find('id="osmd-container"')
            overlay_start = html.find('id="practice-ab-overlay"')
            assert 0 <= inner_start < container_start < overlay_start, (
                "#practice-ab-overlay must be a sibling AFTER #osmd-container inside #osmd-stage-inner"
            )
            container_close = html.find("</div>", container_start)
            assert container_close != -1 and container_close < overlay_start, (
                "#practice-ab-overlay must NOT be nested inside #osmd-container"
            )

            css = c.get("/static/style.css").data.decode("utf-8")
            for marker in ("stand-focus-mode", "#stand-focus-bar", ".practice-ab-overlay", "pointer-events: none"):
                assert marker in css, f"style.css missing practice selector: {marker}"
            assert "/static/" not in css, "Forbidden '/static/' literal in style.css"

            app_js = c.get("/static/app.js").data.decode("utf-8")
            for marker in (
                "getActivePlaybackState",
                "prepareActiveTransportForCountIn",
                "requestPlay",
                "RenderMultipleRestMeasures",
                "AutoGenerateMultipleRestMeasuresFromRestMeasures",
                "initPracticeController",
                "isWrapInProgress",
                "notifyExternalSeek",
                "isAutoScrollSuppressed",
            ):
                assert marker in app_js, f"app.js missing practice bridge marker: {marker}"
            assert "/static/" not in app_js, "Forbidden '/static/' literal in app.js"
        finally:
            if hasattr(app, "close_lan_share"):
                app.close_lan_share()

    return "practice_tools.js 200 OK, dark-mode-safe overlay, practice bar & stand focus CSS PASS"


def _test_22_shifted_stems_api_and_static_bank() -> str:
    import shutil

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = tdp / "uploads"
        _make_fixture(r_root)

        # Seed original stems + a cached c_am variant (-3 semitones)
        stems_dir = r_root / "v2-track-a" / "demo-song" / "stems"
        stems_dir.mkdir(parents=True, exist_ok=True)
        (stems_dir / "vocals.mp3").write_bytes(b"ID3ORIG_V")
        (stems_dir / "piano.mp3").write_bytes(b"ID3ORIG_P")
        (stems_dir / "band.mp3").write_bytes(b"ID3ORIG_B")
        (stems_dir / "stems.json").write_text(
            json.dumps({"mode": "piano", "duration_s": 12.0, "has_band": True}),
            encoding="utf-8",
        )
        vdir = r_root / "v2-variants" / "demo-song" / "original__c_am__f0"
        vdir.mkdir(parents=True, exist_ok=True)
        (vdir / "report.json").write_text(
            json.dumps({
                "song_id": "demo-song",
                "profile": "original",
                "key_mode": "c_am",
                "fingering": False,
                "key": "C major",
                "original_key": "Eb major",
                "transpose_semitones": -3,
                "meter": "4/4",
                "bpm": 100,
                "violations": [],
                "roundtrip": {"piano": {"ok": True}},
                "outputs": {},
            }),
            encoding="utf-8",
        )
        (vdir / "demo-song.piano.musicxml").write_bytes(b"<score-partwise/>")

        shift_calls: list[tuple[str, int]] = []

        def fake_shifter(song_id: str, semitones: int, results_root: Path, **kwargs) -> dict:
            shift_calls.append((song_id, semitones))
            tag = f"shift_p{semitones}" if semitones > 0 else f"shift_m{abs(semitones)}"
            sdir = results_root / "v2-track-a" / song_id / "stems" / tag
            sdir.mkdir(parents=True, exist_ok=True)
            (sdir / "vocals.mp3").write_bytes(b"ID3SHIFT_V")
            (sdir / "piano.mp3").write_bytes(b"ID3SHIFT_P")
            (sdir / "band.mp3").write_bytes(b"ID3SHIFT_B")
            (sdir / "meta.json").write_text(
                json.dumps({"semitones": semitones, "duration_s": 12.0, "has_band": True}),
                encoding="utf-8",
            )
            return {
                "song_id": song_id,
                "semitones": semitones,
                "shift_tag": tag,
                "duration_s": 12.0,
                "has_band": True,
                "cached": False,
            }

        def fake_pack_exporter(song_id, results_root, out_zip_path=None, audio_bitrate="160k", force=False, log_cb=None):
            zp = results_root / "v2-packs" / f"{song_id}.pianosheet.zip"
            zp.parent.mkdir(parents=True, exist_ok=True)
            zp.write_bytes(b"PK\x05\x06" + b"\x00" * 18)
            return {"zip_path": str(zp), "zip_bytes": zp.stat().st_size}

        app = create_app(
            results_root=r_root,
            uploads_root=u_root,
            stems_shifter=fake_shifter,
            pack_exporter=fake_pack_exporter,
        )
        try:
            c = Client(app, Response)

            # 1. Static allowlist for piano_sampler.js + 30-key sample bank
            r_js = c.get("/static/piano_sampler.js")
            assert r_js.status_code == 200 and b"PianoSampler" in r_js.data, r_js.status_code
            r_man = c.get("/static/samples/piano/manifest.json")
            assert r_man.status_code == 200 and b"piano_bank.bin" in r_man.data, r_man.status_code
            r_bin = c.get("/static/samples/piano/piano_bank.bin")
            assert r_bin.status_code == 200 and len(r_bin.data) > 10000, r_bin.status_code
            assert "octet-stream" in (r_bin.headers.get("Content-Type") or ""), r_bin.headers

            # 2. Validation guards on POST /api/stems/shift
            for bad_body in (
                {"song_id": "demo-song", "semitones": 0},
                {"song_id": "demo-song", "semitones": 7},
                {"song_id": "demo-song", "semitones": -7},
                {"song_id": "../bad", "semitones": -3},
                {"song_id": "missing-song", "semitones": -3},
            ):
                rb = c.post("/api/stems/shift", json=bad_body)
                assert rb.status_code == 400, (bad_body, rb.status_code, rb.data)

            # 3. Valid POST /api/stems/shift -> 200 + URLs + /api/songs exposure + file route
            r_ok = c.post("/api/stems/shift", json={"song_id": "demo-song", "semitones": -3})
            assert r_ok.status_code == 200, (r_ok.status_code, r_ok.data)
            body = r_ok.get_json()
            assert body["semitones"] == -3 and body["urls"]["vocals"] == "/files/stems/demo-song/shift_m3/vocals.mp3", body

            songs = c.get("/api/songs").get_json()["songs"]
            demo = next(s for s in songs if s["song_id"] == "demo-song")
            assert "-3" in (demo.get("stems") or {}).get("shifted", {}), demo.get("stems")

            r_file = c.get("/files/stems/demo-song/shift_m3/vocals.mp3")
            assert r_file.status_code == 200 and r_file.data == b"ID3SHIFT_V", r_file.status_code
            r_file.close()

            # 4. Path traversal & allowlist guards on /files/stems/<id>/<tag>/<fn>
            for bad_url in (
                "/files/stems/demo-song/..%2Fbad/vocals.mp3",
                "/files/stems/demo-song/shift_p9/vocals.mp3",
                "/files/stems/demo-song/shift_m3/meta.json",
                "/files/stems/demo-song/shift_m3/a/b.mp3",
            ):
                rf = c.get(bad_url)
                assert rf.status_code in {400, 403, 404}, (bad_url, rf.status_code)

            # 5. PackExportManager (POST /api/export-pack/demo-song) also aligns cached c_am shifted stems
            shutil.rmtree(stems_dir / "shift_m3", ignore_errors=True)
            shift_calls.clear()
            r_exp = c.post("/api/export-pack/demo-song")
            assert r_exp.status_code in {200, 202}, (r_exp.status_code, r_exp.data)
            deadline = time.time() + 5.0
            while time.time() < deadline:
                st = c.get("/api/export-pack/demo-song/status").get_json()
                if st.get("status") in {"done", "error"}:
                    assert st.get("status") == "done", st
                    break
                time.sleep(0.05)
            assert ("demo-song", -3) in shift_calls, f"PackExportManager did not trigger shifted stems prewarm: {shift_calls}"
        finally:
            if hasattr(app, "close_lan_share"):
                app.close_lan_share()

    return "shifted stems API, 3-segment file route/guards, static sample bank, and PackExportManager prewarm PASS"


def _test_23_project3_ui_wiring() -> str:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = tdp / "uploads"
        _make_fixture(r_root)
        app = create_app(results_root=r_root, uploads_root=u_root)
        try:
            c = Client(app, Response)
            html = c.get("/").data.decode("utf-8")
            for marker in (
                "/static/piano_sampler.js",
                "practice-hand-group",
                'data-hand="both"',
                'data-hand="lh"',
                'data-hand="rh"',
                "stand-focus-hand-btn",
                "piano-solfege-system-select",
                "piano-solfege-key-badge",
                "hand-legend-lh",
                "hand-legend-rh",
            ):
                assert marker in html, f"index.html missing Project 3 marker: {marker}"

            idx_sampler = html.find("/static/piano_sampler.js")
            idx_app = html.find("/static/app.js")
            assert 0 <= idx_sampler < idx_app, "piano_sampler.js must be loaded before app.js"

            for asset in ("style.css", "app.js", "piano_sampler.js", "piano_roll.js"):
                txt = c.get(f"/static/{asset}").data.decode("utf-8")
                assert "/static/" not in txt, f"Forbidden '/static/' literal found in {asset}"

            app_js = c.get("/static/app.js").data.decode("utf-8")
            for marker in (
                "resolveActiveStemsEntry",
                "handPracticeMode",
                "piano_sampler",
                "pianosheet_solfege_system",
                "/api/stems/shift",
                "PianoStudioDebug",
                "setRate",
            ):
                assert marker in app_js, f"app.js missing Project 3 marker: {marker}"
        finally:
            if hasattr(app, "close_lan_share"):
                app.close_lan_share()
    return "Project 3 UI markers, script order, /static/ cleanliness, and app.js hooks PASS"


def _test_24_midi_practice_wiring() -> str:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = r_root / "ui-uploads"
        _make_fixture(r_root)
        app = create_app(results_root=r_root, uploads_root=u_root)
        c = Client(app, Response)
        try:
            resp = c.get("/static/midi_practice.js")
            assert resp.status_code == 200, f"/static/midi_practice.js returned {resp.status_code}"
            midi_js = resp.data.decode("utf-8")
            assert "/static/" not in midi_js, "Forbidden '/static/' literal in midi_practice.js"
            for sym in (
                "PianoMidiPractice",
                "createWaitEngine",
                "createFollowEvaluator",
                "createMidiManager",
            ):
                assert sym in midi_js, f"midi_practice.js missing symbol: {sym}"

            html = c.get("/").data.decode("utf-8")
            for marker in (
                "midi-connect-btn",
                "midi-device-select",
                "midi-mode-select",
                "midi-skip-btn",
                "midi-stats-pill",
                "stand-focus-wait-btn",
                "stand-focus-skip-btn",
            ):
                assert marker in html, f"index.html missing Project 4 marker: {marker}"

            idx_sampler = html.find("/static/piano_sampler.js")
            idx_midi = html.find("/static/midi_practice.js")
            idx_app = html.find("/static/app.js")
            assert 0 <= idx_sampler < idx_midi < idx_app, (
                "midi_practice.js must load after piano_sampler.js and before app.js"
            )
        finally:
            if hasattr(app, "close_lan_share"):
                app.close_lan_share()
    return "Project 4 MIDI practice asset, script order, DOM markers & /static/ cleanliness PASS"


def _test_25_solo_standard_concert_ui_wiring() -> str:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = tdp / "uploads"
        _make_fixture(r_root)
        app = create_app(results_root=r_root, uploads_root=u_root)
        try:
            c = Client(app, Response)
            html = c.get("/").data.decode("utf-8")
            assert 'data-profile="solo_novice"' in html, "missing solo_novice pill"
            assert 'data-profile="solo_beginner"' not in html, "solo_beginner should be hidden from 3-tier solo UI"
            assert 'data-profile="solo_standard"' in html, "missing solo_standard pill"
            assert 'data-profile="solo_concert"' in html, "missing solo_concert pill"
            assert 'id="lan-opt-solo-standard"' in html, "missing LAN solo_standard checkbox"
            assert 'id="lan-opt-solo-concert"' in html, "missing LAN solo_concert checkbox"

            app_js = c.get("/static/app.js").data.decode("utf-8")
            assert "function isSoloProfile(" in app_js, "missing isSoloProfile helper"
            assert '"solo_standard"' in app_js and '"solo_concert"' in app_js
            assert "hiddenForView" in app_js, "missing per-view difficulty pill filtering"
            assert "鋼琴獨奏譜" in app_js, "missing dual-track variant_solo tab label"

            lyr_js = c.get("/static/lyrics_ui.js").data.decode("utf-8")
            assert "hybrid_fusion" in lyr_js, "lyrics_ui.js must recognize hybrid_fusion"

            r_bad = c.post("/api/variants/generate", json={"song_id": "demo-song", "profile": "solo_invalid"})
            assert r_bad.status_code == 400, r_bad.status_code
        finally:
            if hasattr(app, "close_lan_share"):
                app.close_lan_share()
    return "solo_standard/concert UI pills, dual-track variant_solo routing & hybrid_fusion lyrics PASS"


def _test_26_jianpu_and_leadsheet_rename() -> str:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r_root = tdp / "results"
        u_root = tdp / "uploads"
        _make_fixture(r_root)
        app = create_app(results_root=r_root, uploads_root=u_root)
        try:
            c = Client(app, Response)
            r_jp = c.get("/static/jianpu_renderer.js")
            assert r_jp.status_code == 200, f"/static/jianpu_renderer.js returned {r_jp.status_code}"
            jp_js = r_jp.data.decode("utf-8")
            assert "/static/" not in jp_js, "Forbidden '/static/' literal in jianpu_renderer.js"
            for sym in ("JianpuRenderer", "parseMusicXmlForJianpu", "midiToJianpuNote", "JianpuView"):
                assert sym in jp_js, f"jianpu_renderer.js missing symbol: {sym}"

            html = c.get("/").data.decode("utf-8")
            for marker in (
                "mode-jianpu-btn",
                "jianpu-container",
                "jianpu-system-select",
                "jianpu-print-btn",
                "scan-qr-pack-btn",
                "qr-scan-modal",
                "vendor/jsQR.min.js",
            ):
                assert marker in html, f"index.html missing Jianpu/QR marker: {marker}"
            r_qr = c.get("/static/vendor/jsQR.min.js")
            assert r_qr.status_code == 200, f"/static/vendor/jsQR.min.js returned {r_qr.status_code}"
            assert b"/static/" not in r_qr.data, "Forbidden '/static/' literal in jsQR.min.js"
            idx_jp = html.find("/static/jianpu_renderer.js")
            idx_app = html.find("/static/app.js")
            assert 0 <= idx_jp < idx_app, "jianpu_renderer.js must be loaded before app.js"

            # Verify #jianpu-container is sibling between #osmd-container and #practice-ab-overlay
            c_start = html.find('id="osmd-container"')
            j_start = html.find('id="jianpu-container"')
            o_start = html.find('id="practice-ab-overlay"')
            assert 0 <= c_start < j_start < o_start, "#jianpu-container must sit between #osmd-container and #practice-ab-overlay"

            app_js = c.get("/static/app.js").data.decode("utf-8")
            lyr_js = c.get("/static/lyrics_ui.js").data.decode("utf-8")
            assert "主旋律譜" in app_js and "主旋律簡譜" not in app_js, "app.js rename incomplete"
            assert "主旋律譜" in lyr_js and "主旋律簡譜" not in lyr_js, "lyrics_ui.js rename incomplete"
            assert "/static/" not in app_js, "Forbidden '/static/' literal in app.js"
            css = c.get("/static/style.css").data.decode("utf-8")
            assert "printing-jianpu" in css and "/static/" not in css, "style.css Jianpu print rules missing or dirty"
        finally:
            if hasattr(app, "close_lan_share"):
                app.close_lan_share()
    return "jianpu_renderer.js 200 OK, UI wiring, print CSS & 主旋律譜 rename PASS"


def run_self_test() -> int:
    tests = [
        ("1 Static assets", _test_1_static_assets),
        ("2 Library merge", _test_2_songs_library_merge),
        ("3 Range & traversal guard", _test_3_range_and_traversal_guard),
        ("4 Upload & queue", _test_4_convert_upload_and_queue),
        ("5 OSMD bundle & sync-map", _test_5_osmd_bundle_and_sync_map),
        ("6 Variants API & guards", _test_6_variants_api_and_guards),
        ("7 YouTube URL import & queue", _test_7_youtube_url_validation_and_queue),
        ("8 Practice stems & mixer API", _test_8_practice_stems_and_api),
        ("9 Delete song & redesign markup", _test_9_delete_song_and_guards),
        ("10 Piano roll asset & markup", _test_10_piano_roll_asset_and_markup),
        ("11 Lyrics API concurrency & cleanup", _test_9_lyrics_api_concurrency_and_cleanup),
        ("12 Lyrics UI wiring", _test_12_lyrics_ui_wiring),
        ("13 Guide routes & guards", _test_13_guide_routes_and_guards),
        ("14 Health, dynamic roots & hw-badge", _test_14_health_roots_and_hw_badge),
        ("15 Pack export routes, allowlist & cleanup", _test_15_pack_export_routes_and_cleanup),
        ("16 Dual-mode PWA UI wiring", _test_16_dual_mode_pwa_wiring),
        ("17 iPadOS stand polish", _test_17_ipad_stand_polish),
        ("18 Song rename, lock & sort stability", _test_18_song_rename_lock_and_sort_stability),
        ("19 Library search & rename UI markers", _test_19_library_search_and_rename_ui_markers),
        ("20 LAN QR share modal & routes", _test_20_lan_share_modal_and_routes),
        ("21 Practice tools wiring", _test_21_practice_tools_wiring),
        ("22 Shifted stems API & static sample bank", _test_22_shifted_stems_api_and_static_bank),
        ("23 Project 3 UI wiring", _test_23_project3_ui_wiring),
        ("24 MIDI practice wiring", _test_24_midi_practice_wiring),
        ("25 Solo standard/concert UI wiring", _test_25_solo_standard_concert_ui_wiring),
        ("26 Jianpu mode & leadsheet rename", _test_26_jianpu_and_leadsheet_rename),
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
