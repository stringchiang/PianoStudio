"""End-to-end subpath /PianoStudio/ offline Playwright verification suite."""
from __future__ import annotations

import array
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
import wave
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pianosheet.common import get_ffmpeg_exe
from pianosheet.song_pack import build_song_bundle, export_song_pack

DIST_DIR = REPO_ROOT / "dist" / "pwa"
MOUNT_PREFIX = "/PianoStudio"
MOUNT_SLASH = f"{MOUNT_PREFIX}/"

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".wasm": "application/wasm",
    ".mp3": "audio/mpeg",
    ".pdf": "application/pdf",
}

VIEWPORTS = [
    ("iPad Landscape", {"width": 1024, "height": 768}),
    ("iPad Portrait", {"width": 768, "height": 1024}),
]

SAMPLE_RATE = 16000
ONSET_THRESHOLD = 164  # ~0.005 of s16le full scale (32768)
MAX_DELTA_MS = 50.0


def _make_handler(root_dir: Path):
    root_resolved = root_dir.resolve()

    class SubpathHandler(SimpleHTTPRequestHandler):
        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0].split("#", 1)[0]
            if path == MOUNT_PREFIX:
                self.send_response(302)
                self.send_header("Location", MOUNT_SLASH)
                self.end_headers()
                return
            if not path.startswith(MOUNT_SLASH):
                self.send_error(404, "Not Found")
                return

            rel = path[len(MOUNT_SLASH):]
            if not rel:
                rel = "index.html"
            target = (root_resolved / rel).resolve()
            try:
                target.relative_to(root_resolved)
            except ValueError:
                self.send_error(403, "Forbidden")
                return

            if not target.is_file():
                self.send_error(404, "Not Found")
                return

            data = target.read_bytes()
            ctype = MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            pass

    return SubpathHandler


def _start_server(root_dir: Path) -> tuple[ThreadingHTTPServer, threading.Thread, str]:
    handler = _make_handler(root_dir)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}{MOUNT_SLASH}"
    return server, thread, base_url


def _write_minimal_fixture(results_root: Path, song_id: str) -> None:
    ta_dir = results_root / "v2-track-a" / song_id
    ta_dir.mkdir(parents=True, exist_ok=True)

    # 1.0s WAV with 100ms leading silence then 440Hz tone
    wav_path = ta_dir / f"{song_id}.piano.wav"
    sr = 22050
    n_samples = sr
    silence_n = int(sr * 0.1)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n_samples):
            val = 0 if i < silence_n else int(12000 * math.sin(2 * math.pi * 440.0 * i / sr))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))

    musicxml = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 3.1 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">
<score-partwise version="3.1">
  <work><work-title>Fixture Song</work-title></work>
  <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><type>whole</type></note>
    </measure>
  </part>
</score-partwise>
"""
    (ta_dir / f"{song_id}.piano.musicxml").write_text(musicxml, encoding="utf-8")
    (ta_dir / "report.json").write_text(
        json.dumps({"song_id": song_id, "title": "Fixture Song", "key": "C major", "meter": "4/4", "bpm": 120}),
        encoding="utf-8",
    )


def _prepare_two_song_bundle(tmp_dir: Path, song_id_1: str, zip_path_1: Path) -> tuple[Path, str]:
    second_id = "fixture-nocturne"
    second_title = "夜曲 Nocturne"
    second_root = tmp_dir / "results_second"
    _write_minimal_fixture(second_root, second_id)
    rep_p = second_root / "v2-track-a" / second_id / "report.json"
    rep_p.write_text(
        json.dumps({"song_id": second_id, "title": second_title, "key": "E minor", "meter": "4/4", "bpm": 84}),
        encoding="utf-8",
    )
    zip_path_2 = tmp_dir / f"{second_id}.pianosheet.zip"
    export_song_pack(second_id, second_root, out_zip_path=zip_path_2, force=True)

    bundle_zip = tmp_dir / "two_songs.pianosheet.zip"
    build_song_bundle(
        [
            {"song_id": song_id_1, "title": song_id_1, "zip_path": zip_path_1},
            {"song_id": second_id, "title": second_title, "zip_path": zip_path_2},
        ],
        bundle_zip,
    )
    return bundle_zip, "Nocturne"


def _prepare_song_pack(tmp_dir: Path) -> tuple[str, Path, Path]:
    real_results = REPO_ROOT / "results"
    real_song_id = "taeyang-nun-ko-ib"
    real_dir = real_results / "v2-track-a" / real_song_id
    out_zip = tmp_dir / f"{real_song_id}.pianosheet.zip"

    if real_dir.is_dir():
        export_song_pack(real_song_id, real_results, out_zip_path=out_zip, force=True)
        return real_song_id, real_results, out_zip

    fixture_id = "fixture-song"
    fixture_results = tmp_dir / "results"
    _write_minimal_fixture(fixture_results, fixture_id)
    out_zip = tmp_dir / f"{fixture_id}.pianosheet.zip"
    export_song_pack(fixture_id, fixture_results, out_zip_path=out_zip, force=True)
    return fixture_id, fixture_results, out_zip


def _decode_pcm_mono_s16(audio_path: Path) -> tuple[float, float]:
    """Decode audio to 16kHz mono s16le via ffmpeg and return (duration_ms, first_onset_ms)."""
    ffmpeg = get_ffmpeg_exe()
    cmd = [
        ffmpeg,
        "-v",
        "error",
        "-i",
        str(audio_path),
        "-f",
        "s16le",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"ffmpeg decode failed for {audio_path}: {proc.stderr.decode('utf-8', errors='replace')}"
        )
    pcm = array.array("h")
    pcm.frombytes(proc.stdout)
    total_samples = len(pcm)
    if total_samples == 0:
        raise RuntimeError(f"Decoded PCM is empty for {audio_path}")

    duration_ms = (total_samples / SAMPLE_RATE) * 1000.0
    onset_idx = None
    for i, sample in enumerate(pcm):
        if abs(sample) >= ONSET_THRESHOLD:
            onset_idx = i
            break
    if onset_idx is None:
        raise RuntimeError(f"No non-silent onset found in {audio_path}")
    onset_ms = (onset_idx / SAMPLE_RATE) * 1000.0
    return duration_ms, onset_ms


def _verify_wav_mp3_alignment(song_id: str, results_root: Path, zip_path: Path, tmp_dir: Path) -> None:
    with zipfile.ZipFile(zip_path, "r") as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        names = set(zf.namelist())
        song = manifest.get("song") or {}
        track_a = song.get("track_a") or {}
        mp3_entry = (track_a.get("files") or {}).get("piano_wav") or track_a.get("piano_mp3") or track_a.get("audio_mp3")
        if not mp3_entry or mp3_entry not in names:
            for cand in ("track_a/piano.mp3", "stems/piano.mp3"):
                if cand in names:
                    mp3_entry = cand
                    break
        if not mp3_entry:
            raise AssertionError(f"No piano MP3 found in {zip_path}; entries={sorted(names)}")
        mp3_bytes = zf.read(mp3_entry)

    mp3_path = tmp_dir / "extracted_piano.mp3"
    mp3_path.write_bytes(mp3_bytes)

    ta_dir = results_root / "v2-track-a" / song_id
    wav_candidates = [ta_dir / f"{song_id}.piano.wav", ta_dir / "piano.wav"]
    wav_path = next((p for p in wav_candidates if p.is_file()), None)
    if wav_path is None:
        raise AssertionError(f"Source WAV not found in {ta_dir}")

    wav_dur, wav_onset = _decode_pcm_mono_s16(wav_path)
    mp3_dur, mp3_onset = _decode_pcm_mono_s16(mp3_path)
    dur_delta = abs(mp3_dur - wav_dur)
    onset_delta = abs(mp3_onset - wav_onset)

    print(
        f"[ALIGN] WAV ({wav_path.name}): duration={wav_dur:.2f}ms onset={wav_onset:.2f}ms | "
        f"MP3 ({mp3_entry}): duration={mp3_dur:.2f}ms onset={mp3_onset:.2f}ms | "
        f"dur_delta={dur_delta:.2f}ms onset_delta={onset_delta:.2f}ms"
    )
    assert dur_delta < MAX_DELTA_MS, f"Duration delta {dur_delta:.2f}ms >= {MAX_DELTA_MS}ms"
    assert onset_delta < MAX_DELTA_MS, f"Onset delta {onset_delta:.2f}ms >= {MAX_DELTA_MS}ms"


def _idb_counts(page) -> dict:
    return page.evaluate(
        """async () => {
            return await new Promise((resolve, reject) => {
                const req = indexedDB.open("PianoStudioOfflineDB", 1);
                req.onupgradeneeded = () => {
                    const db = req.result;
                    if (!db.objectStoreNames.contains("songs")) {
                        db.createObjectStore("songs", { keyPath: "song_id" });
                    }
                    if (!db.objectStoreNames.contains("assets")) {
                        db.createObjectStore("assets");
                    }
                };
                req.onerror = () => reject(req.error);
                req.onsuccess = () => {
                    const db = req.result;
                    const tx = db.transaction(["songs", "assets"], "readonly");
                    const sReq = tx.objectStore("songs").count();
                    const aReq = tx.objectStore("assets").count();
                    tx.oncomplete = () => {
                        db.close();
                        resolve({ songs: sReq.result, assets: aReq.result });
                    };
                    tx.onerror = () => {
                        db.close();
                        reject(tx.error);
                    };
                };
            });
        }"""
    )


def _is_ignored_offline_console_error(text: str, offline: bool) -> bool:
    if not offline:
        return False
    lower = text.lower()
    if "fonts.googleapis.com" in lower or "fonts.gstatic.com" in lower:
        return True
    return False


def _run_viewport_check(
    browser,
    base_url: str,
    zip_path: Path,
    bad_zip_path: Path,
    bundle_zip_path: Path,
    bundle_search_term: str,
    label: str,
    viewport: dict,
) -> None:
    print(f"\n=== Viewport: {label} ({viewport['width']}x{viewport['height']}) ===")
    context = browser.new_context(viewport=viewport)
    page = context.new_page()

    api_requests: list[str] = []
    http_404s: list[str] = []
    console_errors: list[str] = []
    page_errors: list[str] = []
    offline_state = {"offline": False}

    def on_request(req) -> None:
        if "/api/" in req.url or "/files/" in req.url:
            api_requests.append(req.url)

    def on_response(resp) -> None:
        if resp.status == 404:
            http_404s.append(resp.url)

    def on_console(msg) -> None:
        if msg.type == "error":
            text = msg.text
            if not _is_ignored_offline_console_error(text, offline_state["offline"]):
                console_errors.append(text)

    def on_pageerror(err) -> None:
        page_errors.append(str(err))

    page.on("request", on_request)
    page.on("response", on_response)
    page.on("console", on_console)
    page.on("pageerror", on_pageerror)

    try:
        # 1. Online initial load
        page.goto(base_url, wait_until="networkidle")
        assert not api_requests, f"Unexpected /api/* requests: {api_requests}"
        assert not http_404s, f"Unexpected HTTP 404 responses: {http_404s}"

        # 2. Check non-standalone iPad guidance banner
        banner = page.locator("#pwa-install-banner")
        banner.wait_for(state="visible", timeout=5000)
        print(f"  [OK] #pwa-install-banner visible")

        # 3. Wait for SW registration & control
        page.evaluate(
            """async () => {
                if (!("serviceWorker" in navigator)) {
                    throw new Error("ServiceWorker not supported");
                }
                await navigator.serviceWorker.ready;
                if (!navigator.serviceWorker.controller) {
                    await new Promise((resolve) => {
                        const timer = setTimeout(resolve, 4000);
                        navigator.serviceWorker.addEventListener("controllerchange", () => {
                            clearTimeout(timer);
                            resolve();
                        }, { once: true });
                    });
                }
            }"""
        )
        has_controller = page.evaluate("() => Boolean(navigator.serviceWorker.controller)")
        if not has_controller:
            page.reload(wait_until="networkidle")
            has_controller = page.evaluate("() => Boolean(navigator.serviceWorker.controller)")
        assert has_controller, "Service Worker did not take control of /PianoStudio/"
        sw_scope = page.evaluate("() => navigator.serviceWorker.ready.then((r) => r.scope)")
        assert sw_scope.endswith("/PianoStudio/"), f"Unexpected SW scope: {sw_scope}"
        print(f"  [OK] SW controlling scope={sw_scope}")

        # 4. Go offline & reload
        offline_state["offline"] = True
        context.set_offline(True)
        page.reload(wait_until="domcontentloaded")
        page.locator("#pack-file-input").wait_for(state="attached", timeout=10000)
        page.locator("#toggle-library-btn").wait_for(state="visible", timeout=10000)
        assert not api_requests, f"Unexpected /api/* requests after offline reload: {api_requests}"
        assert not http_404s, f"Unexpected HTTP 404 after offline reload: {http_404s}"
        print("  [OK] Offline reload succeeded")
        assert not console_errors, f"Unhandled console errors before corrupt ZIP check: {console_errors}"

        # 5. Corrupt ZIP rejection
        page.locator("#pack-file-input").set_input_files(str(bad_zip_path))
        page.wait_for_function(
            """() => {
                const toast = document.getElementById("lyrics-toast");
                return toast && !toast.classList.contains("hidden") && (toast.textContent || "").trim().length > 0;
            }""",
            timeout=10000,
        )
        err_text = (page.locator("#lyrics-toast").text_content() or "").strip()
        assert any("\u4e00" <= ch <= "\u9fff" for ch in err_text), (
            f"Expected friendly zh-TW error message, got: {err_text!r}"
        )
        counts_after_bad = _idb_counts(page)
        assert counts_after_bad["songs"] == 0, f"Expected empty songs after corrupt ZIP, got {counts_after_bad}"
        print(f"  [OK] Corrupt ZIP rejected with zh-TW error: {err_text}")

        # Only ignore console errors directly caused by the intentional corrupt ZIP rejection
        console_errors[:] = [
            msg
            for msg in console_errors
            if not any(tok in msg.lower() for tok in ("zip", "unzip", "fflate", "曲包", "解壓縮", "損毀"))
        ]

        # 6. Upload real .pianosheet.zip while offline
        page.locator("#pack-file-input").set_input_files(str(zip_path))
        page.wait_for_function(
            """() => document.querySelectorAll(".song-card").length >= 1""",
            timeout=30000,
        )
        counts_after_import = _idb_counts(page)
        assert counts_after_import["songs"] == 1, f"Expected 1 song in IDB, got {counts_after_import}"
        assert counts_after_import["assets"] > 0, f"Expected assets in IDB, got {counts_after_import}"
        print(f"  [OK] Imported offline -> IDB={counts_after_import}")

        # Wait for OSMD to render <svg>
        page.locator("#osmd-container svg").first.wait_for(state="visible", timeout=30000)
        svg_count = page.locator("#osmd-container svg").count()
        assert svg_count >= 1, "OSMD did not render any <svg>"
        print(f"  [OK] OSMD rendered {svg_count} <svg>")

        # Check variant pills (if toolbar visible)
        variant_toolbar = page.locator("#variant-toolbar")
        if variant_toolbar.is_visible():
            disabled_pills = page.locator("#profile-pills .vp-btn[disabled]").count()
            enabled_pills = page.locator("#profile-pills .vp-btn:not([disabled])")
            print(f"  [OK] Variant toolbar visible (enabled={enabled_pills.count()}, disabled={disabled_pills})")
            # Switch to another bundled variant if available
            other_clicked = False
            for i in range(enabled_pills.count()):
                btn = enabled_pills.nth(i)
                cls = btn.get_attribute("class") or ""
                if "active" not in cls.split():
                    btn.click()
                    page.locator("#osmd-container svg").first.wait_for(state="visible", timeout=20000)
                    other_clicked = True
                    print(f"  [OK] Switched bundled variant -> {btn.get_attribute('data-profile')}")
                    break
            if not other_clicked:
                print("  [INFO] Only 1 bundled variant enabled in pack")
        else:
            print("  [INFO] Variant toolbar hidden (no variants in pack)")

        # Check lyrics toggles when song has lyrics
        lyrics_check = page.locator("#toggle-lyrics-check")
        has_lyrics_ui = page.evaluate(
            """() => {
                const wrap = document.getElementById("toggle-lyrics-wrap");
                return wrap && !wrap.classList.contains("hidden");
            }"""
        )
        if has_lyrics_ui and lyrics_check.is_enabled():
            before = lyrics_check.is_checked()
            lyrics_check.click()
            assert lyrics_check.is_checked() != before
            lyrics_check.click()
            assert lyrics_check.is_checked() == before
            print("  [OK] Score lyrics toggle switched cleanly")

        ktv_bar = page.locator("#piano-karaoke-bar")
        if ktv_bar.is_visible():
            print("  [OK] KTV karaoke bar visible")

        # 6b. Practice Tools behavior verification (sections, tap-measure seek, A-B loop & wrap, count-in cancel, stand focus)
        page.locator("#practice-bar").wait_for(state="visible", timeout=5000)
        sec_btns = page.locator("#practice-sections-bar button")
        sec_count = sec_btns.count()
        assert sec_count >= 1, f"Expected >= 1 section jump buttons, got {sec_count}"
        print(f"  [OK] Practice sections rendered ({sec_count} buttons)")

        # Section jump test (click 2nd button if available)
        if sec_count >= 2:
            before_seek = int(page.locator("#transport-seek").input_value() or "0")
            sec_btns.nth(1).click()
            page.wait_for_timeout(150)
            after_seek = int(page.locator("#transport-seek").input_value() or "0")
            assert after_seek >= before_seek and (after_seek > 0 or before_seek > 0), (
                f"Expected section jump to advance seek: before={before_seek}, after={after_seek}"
            )
            print(f"  [OK] Section jump moved transport seek {before_seek} -> {after_seek}")

        # Measure geometry, tap-measure seek, A-B loop pick/overlay/wrap/clear
        boxes_info = page.evaluate(
            """() => {
                const ctrl = window.PianoPractice?.getActiveController?.();
                const boxes = ctrl ? ctrl.getMeasureBoxes() : [];
                return { count: boxes.length, first: boxes[0] || null, second: boxes[1] || null };
            }"""
        )
        assert boxes_info["count"] >= 2, f"Expected >= 2 OSMD measure boxes, got {boxes_info}"
        print(f"  [OK] extractOsmdMeasureBoxes returned {boxes_info['count']} boxes")

        # Reset seek to 0 and test real tap-measure seek on measure[1]
        page.locator("#btn-stop").click()
        page.wait_for_timeout(100)
        def _click_measure_box(idx: int) -> None:
            pt = page.evaluate(
                """(i) => {
                    const ctrl = window.PianoPractice.getActiveController();
                    const b = ctrl.getMeasureBoxes()[i];
                    const wrap = document.getElementById("osmd-wrap");
                    const stage = document.getElementById("osmd-stage-inner");
                    const wrapRect = wrap.getBoundingClientRect();
                    const targetTop = Math.max(0, b.y - wrapRect.height * 0.35);
                    if (typeof wrap.scrollTo === "function") {
                        wrap.scrollTo({ top: targetTop, behavior: "instant" });
                    } else {
                        wrap.scrollTop = targetTop;
                    }
                    const sr = stage.getBoundingClientRect();
                    return { x: sr.left + b.x + b.width / 2, y: sr.top + b.y + b.height / 2 };
                }""",
                idx,
            )
            page.wait_for_timeout(50)
            page.mouse.click(pt["x"], pt["y"])
            page.wait_for_timeout(150)

        _click_measure_box(1)
        tapped_seek = int(page.locator("#transport-seek").input_value() or "0")
        assert tapped_seek > 0, f"Expected tap-measure seek > 0, got {tapped_seek}"
        print(f"  [OK] Tap measure[1] updated transport seek -> {tapped_seek}")

        # A-B loop pick (measures 0..1), verify highlight rects, wrap check, and clear
        sibling_ok = page.evaluate(
            """() => {
                const container = document.getElementById("osmd-container");
                const overlay = document.getElementById("practice-ab-overlay");
                return Boolean(container && overlay && !container.contains(overlay) && container.parentElement === overlay.parentElement);
            }"""
        )
        assert sibling_ok, "#practice-ab-overlay must be a sibling outside #osmd-container"

        page.locator("#practice-ab-a-btn").click()
        page.wait_for_timeout(50)
        _click_measure_box(2)
        _click_measure_box(4)
        rect_count = page.locator("#practice-ab-overlay .practice-ab-rect").count()
        ab_label = (page.locator("#practice-ab-label").text_content() or "").strip()
        assert rect_count >= 1, f"Expected >= 1 A-B highlight rect, got {rect_count}"
        assert "m." in ab_label, f"Expected A-B label containing 'm.', got {ab_label!r}"

        wrap_ok = page.evaluate(
            """() => {
                const ctrl = window.PianoPractice.getActiveController();
                const sm = ctrl.getEffectiveSyncMap();
                const endSec = window.PianoPractice.measureToTransportSec(sm, 4, "piano", "end");
                const wrapped = ctrl.checkAbLoopWrap({ t: endSec, mode: "piano", path: "piano_html", playing: true });
                ctrl.setWrapInProgress(false);
                return wrapped;
            }"""
        )
        assert wrap_ok is True, f"Expected checkAbLoopWrap to return True at B end, got {wrap_ok}"

        page.locator("#practice-ab-clear-btn").click()
        assert page.locator("#practice-ab-overlay .practice-ab-rect").count() == 0
        print(f"  [OK] A-B loop highlight ({rect_count} rects, {ab_label}), wrap trigger & clear verified")

        # Count-in toggle & cancel test (verify overlay shows & Stop cancels without lingering)
        # Switch to piano mode so prepareActiveTransportForCountIn completes instantly offline
        piano_mode_btn = page.locator('#stem-presets button[data-mode="piano"]')
        if piano_mode_btn.count() >= 1:
            piano_mode_btn.click()
        countin_btn = page.locator("#practice-countin-btn")
        countin_btn.click()
        assert "active" in (countin_btn.get_attribute("class") or "").split(), "Count-in button must activate"
        page.locator("#btn-play").click()
        page.locator("#practice-countin-overlay").wait_for(state="visible", timeout=10000)
        page.locator("#btn-stop").click()
        page.wait_for_function(
            """() => document.getElementById("practice-countin-overlay").classList.contains("hidden")""",
            timeout=3000,
        )
        page.wait_for_timeout(400)
        sync_txt = (page.locator("#sync-status").text_content() or "").strip()
        assert "▶" not in sync_txt, f"Expected stopped state after cancelling count-in, got {sync_txt!r}"
        # Restore count-in off
        countin_btn.click()
        assert "active" not in (countin_btn.get_attribute("class") or "").split()
        print("  [OK] Count-in overlay appeared and Stop cancelled cleanly")

        # Stand focus mode enter, non-overflow check, and exit
        page.locator("#stand-focus-btn").click()
        page.wait_for_function(
            """() => document.body.classList.contains("stand-focus-mode")""",
            timeout=3000,
        )
        focus_bar = page.locator("#stand-focus-bar")
        focus_bar.wait_for(state="visible", timeout=3000)
        overflow = page.evaluate(
            """() => {
                const bar = document.getElementById("stand-focus-bar");
                return { sw: bar.scrollWidth, cw: bar.clientWidth };
            }"""
        )
        assert overflow["sw"] <= overflow["cw"] + 2, f"Stand focus bar overflowed: {overflow}"
        page.locator("#stand-focus-exit-btn").click()
        page.wait_for_function(
            """() => !document.body.classList.contains("stand-focus-mode")""",
            timeout=3000,
        )
        print(f"  [OK] Stand focus mode entered, no overflow ({overflow}), and exited")

        # 7. Delete song and confirm IDB emptied
        page.locator("#toggle-library-btn").click()
        del_btn = page.locator(".song-card .btn-del, .song-card .song-card-del, .song-card button[title*='刪除']").first
        del_btn.wait_for(state="visible", timeout=5000)
        del_btn.click()
        page.locator("#del-confirm-btn").wait_for(state="visible", timeout=5000)
        page.locator("#del-confirm-btn").click()
        page.wait_for_function(
            """() => document.querySelectorAll(".song-card").length === 0""",
            timeout=10000,
        )
        counts_after_del = _idb_counts(page)
        assert counts_after_del["songs"] == 0, f"Expected 0 songs after delete, got {counts_after_del}"
        assert counts_after_del["assets"] == 0, f"Expected 0 assets after delete, got {counts_after_del}"
        print(f"  [OK] Delete emptied IDB -> {counts_after_del}")

        # 8. Import 2-song ZIP_STORED bundle offline + test library search & metadata chips
        page.locator("#pack-file-input").set_input_files(str(bundle_zip_path))
        page.wait_for_function(
            """() => document.querySelectorAll(".song-card").length === 2""",
            timeout=30000,
        )
        counts_bundle = _idb_counts(page)
        assert counts_bundle["songs"] == 2, f"Expected 2 songs in IDB after bundle import, got {counts_bundle}"
        print(f"  [OK] 2-song bundle imported offline -> IDB={counts_bundle}")

        if page.locator("#drawer-library").evaluate("el => el.classList.contains('hidden')"):
            page.locator("#toggle-library-btn").click()
        page.locator("#library-search-input").wait_for(state="visible", timeout=5000)
        chip_meta_count = page.locator(".song-card .chip-meta").count()
        assert chip_meta_count >= 1, "Expected .chip-meta metadata visible on song cards"

        page.locator("#library-search-input").fill(bundle_search_term)
        page.wait_for_function(
            """() => document.querySelectorAll(".song-card").length === 1""",
            timeout=5000,
        )
        page.locator("#library-search-input").fill("")
        page.wait_for_function(
            """() => document.querySelectorAll(".song-card").length === 2""",
            timeout=5000,
        )
        print("  [OK] Library search filtered 2 -> 1 -> 2 and .chip-meta visible")

        # Delete both songs from bundle to confirm clean IDB
        for expected_rem in (1, 0):
            del_btn = page.locator(".song-card .del-song-btn").first
            del_btn.wait_for(state="visible", timeout=5000)
            del_btn.click()
            page.locator("#del-confirm-btn").wait_for(state="visible", timeout=5000)
            page.locator("#del-confirm-btn").click()
            page.wait_for_function(
                f"() => document.querySelectorAll('.song-card').length === {expected_rem}",
                timeout=10000,
            )
        counts_final = _idb_counts(page)
        assert counts_final["songs"] == 0 and counts_final["assets"] == 0, f"Expected empty IDB, got {counts_final}"
        print(f"  [OK] Deleted both bundle songs -> IDB={counts_final}")

        assert not api_requests, f"Unexpected /api/* requests: {api_requests}"
        assert not http_404s, f"Unexpected HTTP 404 responses: {http_404s}"
        assert not console_errors, f"Unhandled console errors: {console_errors}"
        assert not page_errors, f"Uncaught page errors: {page_errors}"
        print(f"  [PASS] {label} passed all checks")
    finally:
        context.close()


def main() -> int:
    if not (DIST_DIR / "index.html").is_file():
        print(f"ERROR: {DIST_DIR / 'index.html'} not found. Run build_pwa.py first.")
        return 1

    with tempfile.TemporaryDirectory(prefix="pianostudio_pwa_verify_") as tmp:
        tmp_dir = Path(tmp)
        song_id, results_root, zip_path = _prepare_song_pack(tmp_dir)
        print(f"[PACK] Prepared {zip_path.name} ({zip_path.stat().st_size} bytes) for song_id={song_id}")

        _verify_wav_mp3_alignment(song_id, results_root, zip_path, tmp_dir)

        bad_zip = tmp_dir / "corrupt.pianosheet.zip"
        bad_zip.write_bytes(b"NOT A VALID ZIP ARCHIVE 1234567890")
        bundle_zip, bundle_search_term = _prepare_two_song_bundle(tmp_dir, song_id, zip_path)
        print(f"[BUNDLE] Prepared {bundle_zip.name} ({bundle_zip.stat().st_size} bytes)")

        server, _thread, base_url = _start_server(DIST_DIR)
        print(f"[SERVER] Serving {DIST_DIR} at {base_url}")
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                browser = p.chromium.launch(channel="msedge", headless=True)
                try:
                    for label, viewport in VIEWPORTS:
                        _run_viewport_check(
                            browser,
                            base_url,
                            zip_path,
                            bad_zip,
                            bundle_zip,
                            bundle_search_term,
                            label,
                            viewport,
                        )
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()

    print("\nALL SUBPATH OFFLINE PWA CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
