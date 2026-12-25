"""Self-tests for PianoSheet Studio local web UI (pianosheet/ui.py)."""
from __future__ import annotations

import io
import json
import tempfile
import time
from pathlib import Path

from werkzeug.test import Client
from werkzeug.wrappers import Response

from pianosheet.ui import create_app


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
        assert r_html.status_code == 200 and b"PianoSheet Studio" in r_html.data
        assert r_css.status_code == 200 and b"--primary" in r_css.data
        assert r_js.status_code == 200 and b"/api/convert" in r_js.data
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


def run_self_test() -> int:
    tests = [
        ("1 Static assets", _test_1_static_assets),
        ("2 Library merge", _test_2_songs_library_merge),
        ("3 Range & traversal guard", _test_3_range_and_traversal_guard),
        ("4 Upload & queue", _test_4_convert_upload_and_queue),
        ("5 OSMD bundle & sync-map", _test_5_osmd_bundle_and_sync_map),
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
