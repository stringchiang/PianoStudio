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
    ".bin": "application/octet-stream",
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


def _augment_pack_for_project3(src_zip: Path, out_zip: Path) -> Path:
    """Ensure temp test pack includes a c_am variant + matching stems.shifted for offline E2E."""
    with zipfile.ZipFile(src_zip, "r") as zin:
        manifest = json.loads(zin.read("manifest.json").decode("utf-8"))
        song = manifest.get("song") or {}
        stems = song.get("stems")
        variants = song.get("variants") or {}
        track_a = song.get("track_a")

        # Check if pack already has a c_am variant with matching shifted stems
        has_wk_shifted = False
        if stems and isinstance(stems.get("shifted"), dict):
            for v in variants.values():
                if v.get("key_mode") == "c_am" and v.get("transpose_semitones"):
                    if str(v["transpose_semitones"]) in stems["shifted"]:
                        has_wk_shifted = True
                        break
        if has_wk_shifted or not stems or not track_a:
            out_zip.write_bytes(src_zip.read_bytes())
            return out_zip

        # Pick existing c_am variant's shift if present, else synthesize original__c_am__f0 with -2
        target_shift = -2
        target_vkey = "original__c_am__f0"
        if target_vkey in variants and variants[target_vkey].get("transpose_semitones"):
            target_shift = int(variants[target_vkey]["transpose_semitones"])
        else:
            ta_files = dict(track_a.get("files") or {})
            variants[target_vkey] = {
                "variant_key": target_vkey,
                "profile": "original",
                "key_mode": "c_am",
                "fingering": False,
                "key": "C major",
                "original_key": track_a.get("key") or "D major",
                "transpose_semitones": target_shift,
                "meter": track_a.get("meter") or "4/4",
                "bpm": track_a.get("bpm") or 100,
                "notes_lh": track_a.get("notes_lh") or 10,
                "notes_rh": track_a.get("notes_rh") or 10,
                "violations_count": 0,
                "roundtrip_ok": True,
                "files": ta_files,
            }
            song["variants"] = variants

        tag = f"shift_p{target_shift}" if target_shift > 0 else f"shift_m{abs(target_shift)}"
        shifted_map = dict(stems.get("shifted") or {})
        sh_files: dict[str, str] = {}
        extra_blobs: dict[str, bytes] = {}
        for k in ("vocals", "piano", "band"):
            orig_rel = (stems.get("files") or {}).get(k)
            if orig_rel and orig_rel in zin.namelist():
                arc = f"stems/{tag}/{k}.mp3"
                sh_files[k] = arc
                extra_blobs[arc] = zin.read(orig_rel)
        shifted_map[str(target_shift)] = {
            "semitones": target_shift,
            "duration_s": float(stems.get("duration_s") or 0.0),
            "has_band": "band" in sh_files,
            "files": sh_files,
        }
        stems["shifted"] = shifted_map

        with zipfile.ZipFile(out_zip, "w") as zout:
            for item in zin.infolist():
                if item.filename == "manifest.json":
                    continue
                zout.writestr(item, zin.read(item.filename))
            for arc, data in extra_blobs.items():
                zout.writestr(arc, data, compress_type=zipfile.ZIP_STORED)
            zout.writestr(
                "manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
                compress_type=zipfile.ZIP_DEFLATED,
            )
    return out_zip


def _prepare_song_pack(tmp_dir: Path) -> tuple[str, Path, Path]:
    real_results = REPO_ROOT / "results"
    real_song_id = "taeyang-nun-ko-ib"
    real_dir = real_results / "v2-track-a" / real_song_id
    raw_zip = tmp_dir / f"{real_song_id}.raw.pianosheet.zip"
    out_zip = tmp_dir / f"{real_song_id}.pianosheet.zip"

    if real_dir.is_dir():
        export_song_pack(real_song_id, real_results, out_zip_path=raw_zip, force=True)
        _augment_pack_for_project3(raw_zip, out_zip)
        return real_song_id, real_results, out_zip

    fixture_id = "fixture-song"
    fixture_results = tmp_dir / "results"
    _write_minimal_fixture(fixture_results, fixture_id)
    export_song_pack(fixture_id, fixture_results, out_zip_path=raw_zip, force=True)
    _augment_pack_for_project3(raw_zip, out_zip)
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
    proc = subprocess.run(cmd, capture_output=True, check=False, timeout=120)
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
                    if (typeof wrap.scrollIntoView === "function") {
                        wrap.scrollIntoView({ block: "end", behavior: "instant" });
                    }
                    const wrapRect = wrap.getBoundingClientRect();
                    const centerY = b.y + b.height / 2;
                    const targetTop = Math.max(0, centerY - wrapRect.height * 0.5);
                    if (typeof wrap.scrollTo === "function") {
                        wrap.scrollTo({ top: targetTop, behavior: "instant" });
                    } else {
                        wrap.scrollTop = targetTop;
                    }
                    const sr = stage.getBoundingClientRect();
                    const wr = wrap.getBoundingClientRect();
                    const rawY = sr.top + centerY;
                    const clampedY = Math.max(wr.top + 10, Math.min(wr.bottom - 10, rawY));
                    const clampedX = Math.max(wr.left + 10, Math.min(wr.right - 10, sr.left + b.x + b.width / 2));
                    return { x: clampedX, y: clampedY };
                }""",
                idx,
            )
            page.wait_for_timeout(60)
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

        # 6c. Project 3 Offline E2E: Hand-mute sampler transitions, speed ratio, stems<->single-hand, white-key shifted stems, movable-do
        page.locator("#btn-stop").click()
        page.wait_for_timeout(100)

        def _wait_osmd_settled() -> None:
            page.wait_for_timeout(120)
            page.wait_for_function(
                """() => {
                    const st = document.getElementById("osmd-status");
                    const svg = document.querySelector("#osmd-container svg");
                    const ctrl = window.PianoPractice?.getActiveController?.();
                    return Boolean(st && st.classList.contains("hidden") && svg && ctrl && ctrl.getMeasureBoxes().length >= 1);
                }""",
                timeout=30000,
            )

        # Ensure we are on piano view with original__original__f0 for clean 2-staff hand split
        orig_prof_btn = page.locator('#profile-pills .vp-btn[data-profile="original"]')
        if orig_prof_btn.count() and orig_prof_btn.is_enabled():
            orig_prof_btn.click()
            _wait_osmd_settled()
        orig_key_btn = page.locator('.vk-btn[data-key="original"]')
        if orig_key_btn.count() and orig_key_btn.is_enabled():
            orig_key_btn.click()
            _wait_osmd_settled()

        dbg0 = page.evaluate("() => window.PianoStudioDebug.getPlaybackState()")
        assert dbg0["canSplitHands"] is True, f"Expected canSplitHands=true on 2-staff piano score, got {dbg0}"

        # (1) Single-hand LH playback + muted RH legend + A-B loop wrap on piano_sampler path
        page.locator('#practice-hand-group button[data-hand="lh"]').click()
        page.wait_for_timeout(80)
        assert "is-muted" in (page.locator("#hand-legend-rh").get_attribute("class") or ""), "RH legend must show muted in LH mode"

        # Pick A-B measures (m.2..m.4) before playback so auto-scroll cannot shift coordinates during click
        page.locator("#practice-ab-a-btn").click()
        page.wait_for_timeout(50)
        _click_measure_box(2)
        _click_measure_box(4)
        ab_diag = page.evaluate(
            """() => {
                const ctrl = window.PianoPractice.getActiveController();
                const boxes = ctrl ? ctrl.getMeasureBoxes() : [];
                const wrap = document.getElementById("osmd-wrap");
                const stage = document.getElementById("osmd-stage-inner");
                const sr = stage ? stage.getBoundingClientRect() : null;
                const b2 = boxes[2] || null;
                const pt2 = b2 && sr ? { x: sr.left + b2.x + b2.width / 2, y: sr.top + b2.y + b2.height / 2 } : null;
                const hitEl = pt2 ? document.elementFromPoint(pt2.x, pt2.y) : null;
                return {
                    rects: document.querySelectorAll("#practice-ab-overlay .practice-ab-rect").length,
                    abLabel: (document.getElementById("practice-ab-label")?.textContent || "").trim(),
                    aBtnCls: document.getElementById("practice-ab-a-btn")?.className || "",
                    boxes: boxes.length,
                    b2,
                    pt2,
                    hitTag: hitEl ? `${hitEl.tagName}#${hitEl.id}.${hitEl.className}` : null,
                    wrapTop: wrap?.getBoundingClientRect()?.top,
                };
            }"""
        )
        assert ab_diag["rects"] >= 1, f"Expected A-B highlight rects for sampler check, diag={ab_diag}"

        page.locator("#btn-play").click()
        page.wait_for_function(
            """() => {
                const s = window.PianoStudioDebug.getPlaybackState();
                return s.path === "piano_sampler" && s.samplerPlaying && s.t > 0.15;
            }""",
            timeout=15000,
        )
        st_lh = page.evaluate("() => window.PianoStudioDebug.getPlaybackState()")
        assert st_lh["pianoHtmlPlaying"] is False and st_lh["pianoWaPlaying"] is False and st_lh["stemPlaying"] is False, (
            f"Other audio sources must be silent during piano_sampler: {st_lh}"
        )
        wrap_sampler = page.evaluate(
            """() => {
                const ctrl = window.PianoPractice.getActiveController();
                const sm = ctrl.getEffectiveSyncMap();
                const startSec = window.PianoPractice.measureToTransportSec(sm, 2, "piano", "start");
                const endSec = window.PianoPractice.measureToTransportSec(sm, 4, "piano", "end");
                const wrapped = ctrl.checkAbLoopWrap({ t: endSec, mode: "piano", path: "piano_sampler", playing: true });
                ctrl.setWrapInProgress(false);
                return { wrapped, startSec, afterT: window.PianoStudioDebug.getPlaybackState().t };
            }"""
        )
        assert wrap_sampler["wrapped"] is True, f"Expected A-B loop wrap to work on piano_sampler path: {wrap_sampler}"
        assert abs(wrap_sampler["afterT"] - wrap_sampler["startSec"]) < 0.6, (
            f"Expected sampler clock to wrap back near m.2 start ({wrap_sampler['startSec']:.2f}s), got {wrap_sampler['afterT']:.2f}s"
        )
        page.locator("#practice-ab-clear-btn").click()
        page.wait_for_timeout(50)
        print(f"  [OK] Single-hand LH piano_sampler active offline (t={st_lh['t']:.2f}s, A-B wrap -> {wrap_sampler['afterT']:.2f}s OK)")

        # (2) Live mid-playback speed change 1.0x -> 0.75x with quantitative advancement ratio check
        page.locator("#speed-select").select_option("0.75")
        page.wait_for_timeout(80)
        st_sp0 = page.evaluate("() => ({ t: window.PianoStudioDebug.getPlaybackState().t, rate: window.PianoStudioDebug.getPlaybackState().samplerRate, playing: window.PianoStudioDebug.getPlaybackState().samplerPlaying, wall: performance.now() })")
        assert st_sp0["playing"] is True and abs(st_sp0["rate"] - 0.75) < 1e-6, f"Expected samplerRate=0.75, got {st_sp0}"
        page.wait_for_timeout(600)
        st_sp1 = page.evaluate("() => ({ t: window.PianoStudioDebug.getPlaybackState().t, wall: performance.now() })")
        wall_sec = (st_sp1["wall"] - st_sp0["wall"]) / 1000.0
        adv_ratio = (st_sp1["t"] - st_sp0["t"]) / max(0.05, wall_sec)
        assert 0.62 <= adv_ratio <= 0.88, f"Expected ~0.75x speed advancement ratio in [0.62, 0.88], got {adv_ratio:.3f} (dt={st_sp1['t']-st_sp0['t']:.3f}s, wall={wall_sec:.3f}s)"
        page.locator("#speed-select").select_option("1")
        page.wait_for_timeout(60)
        print(f"  [OK] Live speed change 1.0x -> 0.75x verified quantitatively (ratio={adv_ratio:.2f}x)")

        # (3) Single-hand Pause / Resume preserves pause position (does not reset to 0)
        page.locator("#btn-pause").click()
        page.wait_for_timeout(80)
        st_p0 = page.evaluate("() => window.PianoStudioDebug.getPlaybackState()")
        assert st_p0["samplerPlaying"] is False and st_p0["samplerVoices"] == 0 and st_p0["t"] > 0.3, f"Unexpected pause state: {st_p0}"
        paused_t = st_p0["t"]
        page.wait_for_timeout(160)
        st_p1 = page.evaluate("() => window.PianoStudioDebug.getPlaybackState()")
        assert abs(st_p1["t"] - paused_t) < 0.05, f"Clock drifted while paused: {paused_t} -> {st_p1['t']}"
        page.locator("#btn-play").click()
        page.wait_for_function("() => window.PianoStudioDebug.getPlaybackState().samplerPlaying === true", timeout=5000)
        st_resumed = page.evaluate("() => window.PianoStudioDebug.getPlaybackState()")
        assert st_resumed["t"] >= paused_t - 0.05, f"Resume jumped back to start: paused={paused_t}, resumed={st_resumed['t']}"
        print(f"  [OK] Single-hand pause/resume preserved position ({paused_t:.2f}s -> {st_resumed['t']:.2f}s)")

        # (4) Single-hand external seek (tap measure) advances cleanly without stale voices
        _click_measure_box(4)
        st_seeked = page.evaluate("() => window.PianoStudioDebug.getPlaybackState()")
        assert st_seeked["samplerPlaying"] is True and st_seeked["t"] > paused_t, f"Tap-measure seek failed in sampler: {st_seeked}"

        # (5) Live mid-playback hand switch (lh -> rh -> both -> lh): continuous clock, NO count-in re-run, NO dual source
        # Enable count-in first to prove mid-playback hand switch NEVER triggers count-in overlay!
        page.locator("#practice-countin-btn").click()
        t_before_sw = page.evaluate("() => window.PianoStudioDebug.getPlaybackState().t")
        page.locator('#practice-hand-group button[data-hand="rh"]').click()
        page.wait_for_timeout(120)
        st_rh = page.evaluate("() => window.PianoStudioDebug.getPlaybackState()")
        overlay_hidden_1 = page.locator("#practice-countin-overlay").evaluate("el => el.classList.contains('hidden')")
        assert overlay_hidden_1 is True, "Mid-playback hand switch must NOT re-trigger count-in"
        assert st_rh["samplerPlaying"] is True and st_rh["handPracticeMode"] == "rh" and st_rh["t"] >= t_before_sw - 0.1, st_rh
        assert st_rh["pianoHtmlPlaying"] is False and st_rh["pianoWaPlaying"] is False, st_rh

        t_before_both = st_rh["t"]
        page.locator('#practice-hand-group button[data-hand="both"]').click()
        page.wait_for_timeout(150)
        st_both = page.evaluate("() => window.PianoStudioDebug.getPlaybackState()")
        overlay_hidden_2 = page.locator("#practice-countin-overlay").evaluate("el => el.classList.contains('hidden')")
        assert overlay_hidden_2 is True, "Switching rh -> both mid-playback must NOT re-trigger count-in"
        assert st_both["samplerPlaying"] is False and st_both["samplerVoices"] == 0, f"Sampler must stop on -> both: {st_both}"
        assert st_both["t"] >= t_before_both - 0.2, f"Clock reset on rh -> both: {t_before_both} -> {st_both['t']}"

        page.locator('#practice-hand-group button[data-hand="lh"]').click()
        page.wait_for_timeout(120)
        st_back_lh = page.evaluate("() => window.PianoStudioDebug.getPlaybackState()")
        assert st_back_lh["handPracticeMode"] == "lh" and st_back_lh["pianoHtmlPlaying"] is False and st_back_lh["pianoWaPlaying"] is False, st_back_lh
        # Turn count-in back off
        page.locator("#practice-countin-btn").click()
        print("  [OK] Live hand switches (lh -> rh -> both -> lh): continuous clock, no count-in re-run, zero audio overlap")

        # (6) Bidirectional Single-Hand <-> 3-Stem switching
        stem_no_piano_btn = page.locator('#stem-presets button[data-mode="stems"]').first
        if stem_no_piano_btn.count() and stem_no_piano_btn.is_enabled():
            stem_no_piano_btn.click()
            page.wait_for_timeout(150)
            st_stems = page.evaluate("() => window.PianoStudioDebug.getPlaybackState()")
            assert st_stems["transportSource"] == "stems" and st_stems["handPracticeMode"] == "both", st_stems
            assert st_stems["samplerPlaying"] is False and st_stems["samplerVoices"] == 0, st_stems
            assert "is-muted" not in (page.locator("#hand-legend-rh").get_attribute("class") or ""), "RH mute legend must clear on stems"

            # Reverse: click RH solo from stems -> auto-switches to piano + sampler
            page.locator('#practice-hand-group button[data-hand="rh"]').click()
            page.wait_for_timeout(150)
            st_rev = page.evaluate("() => window.PianoStudioDebug.getPlaybackState()")
            assert st_rev["transportSource"] == "piano" and st_rev["handPracticeMode"] == "rh" and st_rev["stemPlaying"] is False, st_rev
            print("  [OK] Bidirectional single-hand <-> 3-stem switching verified")

        # (6b) Switching variant while piano_sampler is playing must stop old score's sampler cleanly (#1)
        page.locator("#btn-play").click()
        page.wait_for_function("() => window.PianoStudioDebug.getPlaybackState().samplerPlaying === true", timeout=5000)
        novice_btn = page.locator('#profile-pills .vp-btn[data-profile="accomp_novice"]')
        if novice_btn.count() and novice_btn.is_enabled():
            novice_btn.click()
            _wait_osmd_settled()
            st_after_var = page.evaluate("() => window.PianoStudioDebug.getPlaybackState()")
            assert st_after_var["samplerPlaying"] is False and st_after_var["samplerVoices"] == 0, (
                f"Expected sampler to stop on variant switch, got {st_after_var}"
            )
            orig_prof_btn.click()
            _wait_osmd_settled()
            print("  [OK] Variant switch during sampler playback stopped old score cleanly")

        page.locator("#btn-stop").click()
        page.wait_for_timeout(80)

        # (7) Single-staff b_leadsheet disables single-hand buttons
        ls_tab = page.locator('#view-tabs button[data-view="b_leadsheet"]')
        if ls_tab.count() >= 1:
            ls_tab.click()
            _wait_osmd_settled()
            assert page.locator('#practice-hand-group button[data-hand="lh"]').is_disabled(), "LH must be disabled on b_leadsheet"
            assert page.locator('#practice-hand-group button[data-hand="rh"]').is_disabled(), "RH must be disabled on b_leadsheet"
            assert page.locator("#stand-focus-hand-btn").is_disabled(), "Stand focus hand btn must be disabled on b_leadsheet"
            st_ls = page.evaluate("() => window.PianoStudioDebug.getPlaybackState()")
            assert st_ls["handPracticeMode"] == "both", st_ls
            # Switch back to a_piano
            page.locator('#view-tabs button[data-view="a_piano"]').click()
            _wait_osmd_settled()
            print("  [OK] Single-staff b_leadsheet disabled single-hand mode and reset to both")

        # (8) White-key (c_am) shifted 3-stem unlock offline
        wk_btn = page.locator('.vk-btn[data-key="c_am"]')
        if wk_btn.count() >= 1 and wk_btn.is_enabled():
            wk_btn.click()
            _wait_osmd_settled()
            wk_stem_btn = page.locator('#stem-presets button[data-mode="stems"]').first
            assert wk_stem_btn.is_enabled(), "White-key shifted 3-stem button must be unlocked offline"
            wk_stem_btn.click()
            page.wait_for_timeout(100)
            st_wk = page.evaluate("() => window.PianoStudioDebug.getPlaybackState()")
            assert st_wk["transportSource"] == "stems" and str(st_wk["activeStemCacheKey"]).startswith("shift_"), (
                f"Expected white-key stems using shift_* cacheKey, got {st_wk}"
            )
            page.locator('.vk-btn[data-key="original"]').click()
            _wait_osmd_settled()
            print(f"  [OK] White-key (c_am) shifted 3-stem unlocked offline ({st_wk['activeStemCacheKey']})")

        # (9) Movable-do / Fixed-do toggle, key badge, localStorage persistence & non-overflow
        page.locator("#piano-solfege-system-select").select_option("movable")
        page.wait_for_timeout(80)
        badge_vis = page.locator("#piano-solfege-key-badge").is_visible()
        badge_txt = (page.locator("#piano-solfege-key-badge").text_content() or "").strip()
        ls_val = page.evaluate("() => localStorage.getItem('pianosheet_solfege_system')")
        assert badge_vis and badge_txt.startswith("1="), f"Expected visible movable-do badge '1=...', got vis={badge_vis} txt={badge_txt!r}"
        assert ls_val == "movable", f"Expected localStorage pianosheet_solfege_system='movable', got {ls_val!r}"
        ov_body = page.evaluate("() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth })")
        assert ov_body["sw"] <= ov_body["cw"] + 2, f"Viewport overflowed horizontally with Project 3 controls: {ov_body}"
        page.locator("#piano-solfege-system-select").select_option("fixed")
        assert page.locator("#piano-solfege-key-badge").is_hidden()
        print(f"  [OK] Movable-do toggle & persistence verified (badge={badge_txt!r}, overflow={ov_body})")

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


def _prepare_midi_chord_pack(tmp_dir: Path) -> Path:
    """Create a deterministic 4-measure, 2-staff chord song pack for Project 4 MIDI E2E."""
    song_id = "fixture-midi-chords"
    results_root = tmp_dir / "results_midi"
    ta_dir = results_root / "v2-track-a" / song_id
    ta_dir.mkdir(parents=True, exist_ok=True)

    # 8 seconds of 440Hz WAV (4 measures at 120 BPM = 8.0s)
    wav_path = ta_dir / f"{song_id}.piano.wav"
    sr = 22050
    n_samples = int(sr * 8.0)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n_samples):
            val = int(8000 * math.sin(2 * math.pi * 440.0 * i / sr))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))

    # 4 measures, 4/4, divisions=4 (1 quarter = 4, 1 measure = 16 = 2.0s at 120 BPM)
    # m1: beat1 (0.0s) RH [C4=60, E4=64] + LH [C3=48]; beat2 (0.5s) LH [G3=55]; beat3 (1.0s) RH [G4=67] + LH [C3=48]; beat4 (1.5s) RH [C5=72]
    # m2..m4: quarter notes for A-B loop & Live Follow testing
    musicxml = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 3.1 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">
<score-partwise version="3.1">
  <work><work-title>MIDI Chord Etude</work-title></work>
  <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>4</divisions>
        <key><fifths>0</fifths><mode>major</mode></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <staves>2</staves>
        <clef number="1"><sign>G</sign><line>2</line></clef>
        <clef number="2"><sign>F</sign><line>4</line></clef>
      </attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><staff>1</staff></note>
      <note><chord/><pitch><step>E</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><staff>1</staff></note>
      <note><rest/><duration>4</duration><voice>1</voice><type>quarter</type><staff>1</staff></note>
      <note><pitch><step>G</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><staff>1</staff></note>
      <note><pitch><step>C</step><octave>5</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><staff>1</staff></note>
      <backup><duration>16</duration></backup>
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>4</duration><voice>2</voice><type>quarter</type><staff>2</staff></note>
      <note><pitch><step>G</step><octave>3</octave></pitch><duration>4</duration><voice>2</voice><type>quarter</type><staff>2</staff></note>
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>8</duration><voice>2</voice><type>half</type><staff>2</staff></note>
    </measure>
    <measure number="2">
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><staff>1</staff></note>
      <note><pitch><step>F</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><staff>1</staff></note>
      <note><pitch><step>A</step><octave>4</octave></pitch><duration>8</duration><voice>1</voice><type>half</type><staff>1</staff></note>
      <backup><duration>16</duration></backup>
      <note><pitch><step>D</step><octave>3</octave></pitch><duration>8</duration><voice>2</voice><type>half</type><staff>2</staff></note>
      <note><pitch><step>A</step><octave>3</octave></pitch><duration>8</duration><voice>2</voice><type>half</type><staff>2</staff></note>
    </measure>
    <measure number="3">
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>8</duration><voice>1</voice><type>half</type><staff>1</staff></note>
      <note><pitch><step>G</step><octave>4</octave></pitch><duration>8</duration><voice>1</voice><type>half</type><staff>1</staff></note>
      <backup><duration>16</duration></backup>
      <note><pitch><step>E</step><octave>3</octave></pitch><duration>16</duration><voice>2</voice><type>whole</type><staff>2</staff></note>
    </measure>
    <measure number="4">
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>16</duration><voice>1</voice><type>whole</type><staff>1</staff></note>
      <backup><duration>16</duration></backup>
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>16</duration><voice>2</voice><type>whole</type><staff>2</staff></note>
    </measure>
  </part>
</score-partwise>
"""
    (ta_dir / f"{song_id}.piano.musicxml").write_text(musicxml, encoding="utf-8")
    sync_map = {
        "bpm": 120.0,
        "bpm_raw": 120.0,
        "measures": [
            {"index": i, "score_start_wn": float(i), "score_end_wn": float(i + 1), "audio_start_s": i * 2.0, "audio_end_s": (i + 1) * 2.0}
            for i in range(4)
        ],
    }
    (ta_dir / f"{song_id}.sync_map.json").write_text(json.dumps(sync_map), encoding="utf-8")
    (ta_dir / "report.json").write_text(
        json.dumps({"song_id": song_id, "title": "MIDI Chord Etude", "key": "C major", "meter": "4/4", "bpm": 120}),
        encoding="utf-8",
    )
    out_zip = tmp_dir / f"{song_id}.pianosheet.zip"
    export_song_pack(song_id, results_root, out_zip_path=out_zip, force=True)
    return out_zip


def _midi_mock_init_script(mode: str = "ok") -> str:
    """Return Playwright add_init_script JS mocking navigator.requestMIDIAccess."""
    if mode == "unsupported":
        return """
        Object.defineProperty(navigator, 'requestMIDIAccess', {
          value: undefined,
          configurable: true,
          writable: true,
        });
        """
    if mode == "denied":
        return """
        navigator.requestMIDIAccess = async function () {
          const e = new Error('Permission denied');
          e.name = 'SecurityError';
          throw e;
        };
        """
    return """
    (function () {
      const gpInput = {
        id: 'mock-gp310',
        name: 'CASIO GP-310',
        manufacturer: 'CASIO',
        state: 'connected',
        onmidimessage: null,
      };
      const inputs = new Map([[gpInput.id, gpInput]]);
      const access = { inputs, onstatechange: null };
      navigator.requestMIDIAccess = async function () {
        return access;
      };
      window.__mockMidi = {
        send(bytes) {
          if (gpInput.state === 'connected' && typeof gpInput.onmidimessage === 'function') {
            gpInput.onmidimessage({ data: new Uint8Array(bytes) });
          }
        },
        noteOn(midi, vel = 90) {
          this.send([0x90, midi, vel]);
        },
        noteOff(midi) {
          this.send([0x80, midi, 0]);
        },
        disconnect() {
          gpInput.state = 'disconnected';
          if (typeof access.onstatechange === 'function') {
            access.onstatechange({ port: gpInput });
          }
        },
        reconnect() {
          gpInput.state = 'connected';
          if (typeof access.onstatechange === 'function') {
            access.onstatechange({ port: gpInput });
          }
        },
      };
    })();
    """


def _run_midi_e2e_checks(browser, base_url: str, midi_zip_path: Path, stems_zip_path: Path) -> None:
    """Run Project 4 Mock Casio GP-310 E2E across both viewport orientations + denied/unsupported."""
    print("\n[MIDI E2E] Running Project 4 Mock Casio GP-310 verification...")

    # 1. Both viewport orientations (1024x768 & 768x1024 viewport emulation)
    for label, viewport in VIEWPORTS:
        context = browser.new_context(viewport=viewport)
        context.add_init_script(_midi_mock_init_script("ok"))
        page = context.new_page()
        console_errors: list[str] = []
        page_errors: list[str] = []
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        try:
            page.goto(base_url, wait_until="networkidle")
            page.wait_for_function("() => Boolean(window.PianoMidiPractice && window.PianoStudioDebug)", timeout=15000)

            # Import deterministic 2-staff chord pack
            page.locator("#empty-import-pack-btn").wait_for(state="visible", timeout=10000)
            page.locator("#pack-file-input").set_input_files(str(midi_zip_path))
            page.wait_for_function(
                "() => (window.PianoStudioDebug?.getWaitEngineState?.() !== null)",
                timeout=20000,
            )

            # Connect Mock Casio GP-310
            page.locator("#midi-connect-btn").click()
            page.wait_for_function(
                "() => window.PianoStudioDebug?.getMidiState?.()?.connected === true",
                timeout=5000,
            )
            ms = page.evaluate("() => window.PianoStudioDebug.getMidiState()")
            assert ms["selectedDeviceId"] == "mock-gp310", f"Expected mock-gp310, got {ms}"
            assert not page.locator("#midi-mode-select").is_disabled()

            # Zero horizontal overflow check in this viewport orientation
            ov = page.evaluate("() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth })")
            assert ov["sw"] <= ov["cw"] + 2, f"{label} overflowed with MIDI controls: {ov}"

            # Only run the full deep behavioral sequence once (landscape), keep portrait fast + core
            if viewport["width"] >= 1000:
                # 1a. Wait Mode both-hands: partial chord -> wrong -> complete -> skip
                page.locator("#midi-mode-select").select_option("wait")
                page.locator("#btn-play").click()
                page.wait_for_function(
                    "() => window.PianoStudioDebug?.getWaitEngineState?.()?.waiting === true",
                    timeout=5000,
                )
                ws0 = page.evaluate("() => window.PianoStudioDebug.getWaitEngineState()")
                assert sorted(ws0["waitingMidis"]) == [48, 60, 64], f"Expected [48,60,64], got {ws0}"

                # Partial hit (60)
                page.evaluate("() => window.__mockMidi.noteOn(60)")
                ws1 = page.evaluate("() => window.PianoStudioDebug.getWaitEngineState()")
                assert sorted(ws1["waitingMidis"]) == [48, 64], f"Expected [48,64] remaining, got {ws1}"

                # Wrong key (62)
                page.evaluate("() => window.__mockMidi.noteOn(62)")
                ws2 = page.evaluate("() => window.PianoStudioDebug.getWaitEngineState()")
                assert ws2["wrongCount"] == 1 and ws2["waiting"] is True, f"Expected wrongCount=1, got {ws2}"

                # Complete chord (48, 64) -> unlocks step 0 and advances to next step (55 at 0.5s)
                page.evaluate("() => { window.__mockMidi.noteOn(48); window.__mockMidi.noteOn(64); }")
                page.wait_for_function(
                    "() => window.PianoStudioDebug?.getWaitEngineState?.()?.completedSteps >= 1",
                    timeout=5000,
                )
                page.wait_for_function(
                    "() => window.PianoStudioDebug?.getWaitEngineState?.()?.waiting === true && window.PianoStudioDebug.getWaitEngineState().stepIdx === 1",
                    timeout=5000,
                )

                # Skip step via button
                page.locator("#midi-skip-btn").click()
                ws_skip = page.evaluate("() => window.PianoStudioDebug.getWaitEngineState()")
                assert ws_skip["skippedCount"] == 1 and ws_skip["stepIdx"] == 2, f"Expected skip, got {ws_skip}"

                # Wait Mode A-B loop wrap (sets A=m.1, B=m.2, verifies wrap keeps waitPlaying === true)
                page.wait_for_function(
                    "() => (window.PianoPractice?.getActiveController?.()?.getMeasureBoxes?.()?.length || 0) >= 2",
                    timeout=10000,
                )
                def _click_m(m_idx: int) -> None:
                    pt = page.evaluate(
                        """(idx) => {
                            const ctrl = window.PianoPractice.getActiveController();
                            const b = ctrl.getMeasureBoxes()[idx];
                            const wrap = document.getElementById('osmd-wrap');
                            const stage = document.getElementById('osmd-stage-inner');
                            if (typeof wrap.scrollIntoView === 'function') {
                                wrap.scrollIntoView({ block: 'end', behavior: 'instant' });
                            }
                            const wrapRect = wrap.getBoundingClientRect();
                            const centerY = b.y + b.height / 2;
                            const targetTop = Math.max(0, centerY - wrapRect.height * 0.5);
                            if (typeof wrap.scrollTo === 'function') {
                                wrap.scrollTo({ top: targetTop, behavior: 'instant' });
                            } else {
                                wrap.scrollTop = targetTop;
                            }
                            const sr = stage.getBoundingClientRect();
                            const wr = wrap.getBoundingClientRect();
                            return {
                                x: Math.max(wr.left + 10, Math.min(wr.right - 10, sr.left + b.x + b.width / 2)),
                                y: Math.max(wr.top + 10, Math.min(wr.bottom - 10, sr.top + centerY)),
                            };
                        }""",
                        m_idx,
                    )
                    page.wait_for_timeout(60)
                    page.mouse.click(pt["x"], pt["y"])
                    page.wait_for_timeout(120)

                # Pause before picking A-B measures (while playing, clicking A sets current measure immediately instead of pickMode)
                page.locator("#btn-pause").click()
                pb_paused = page.evaluate("() => window.PianoStudioDebug.getPlaybackState()")
                assert pb_paused["waitPlaying"] is False, f"Pause must stop waitPlaying: {pb_paused}"

                page.locator("#practice-ab-a-btn").click()
                page.wait_for_timeout(40)
                _click_m(0)
                _click_m(1)
                page.wait_for_function(
                    "() => !document.getElementById('practice-ab-toggle-btn').disabled",
                    timeout=5000,
                )
                page.locator("#btn-play").click()
                page.wait_for_function("() => window.PianoStudioDebug.getPlaybackState().waitPlaying === true", timeout=3000)
                # Seek slightly before m.2 end (endSec - 0.12) via transport-seek so waitEngine advances into wrap zone while waitPlaying stays true
                page.evaluate("""() => {
                  const ctrl = window.PianoPractice.getActiveController();
                  const sm = ctrl.getEffectiveSyncMap();
                  const endSec = window.PianoPractice.measureToTransportSec(sm, 1, 'piano', 'end');
                  const ap = document.getElementById('audio-piano');
                  const dur = (ap && Number.isFinite(ap.duration) && ap.duration > 0) ? ap.duration : 8.5;
                  const sk = document.getElementById('transport-seek');
                  sk.value = String(Math.max(1, Math.round(((endSec - 0.12) / dur) * 1000)));
                  sk.dispatchEvent(new Event('change', { bubbles: true }));
                }""")
                page.wait_for_function(
                    "() => window.PianoStudioDebug.getPlaybackState().waitPlaying === true && window.PianoStudioDebug.getPlaybackState().t < 0.5",
                    timeout=5000,
                )
                page.locator("#practice-ab-clear-btn").click()
                page.locator("#btn-pause").click()

                # Hot-plug disconnect & reconnect
                page.locator("#btn-play").click()
                page.wait_for_function("() => window.PianoStudioDebug.getPlaybackState().waitPlaying === true", timeout=3000)
                page.evaluate("() => window.__mockMidi.noteOn(60)")
                page.evaluate("() => window.__mockMidi.disconnect()")
                ms_disc = page.evaluate("() => window.PianoStudioDebug.getMidiState()")
                assert ms_disc["connected"] is False and ms_disc["waitPlaying"] is False and ms_disc["pressedMidis"] == [], f"Disconnect cleanup failed: {ms_disc}"
                page.evaluate("() => window.__mockMidi.reconnect()")
                ms_re = page.evaluate("() => window.PianoStudioDebug.getMidiState()")
                assert ms_re["connected"] is True and ms_re["selectedDeviceId"] == "mock-gp310", f"Reconnect failed: {ms_re}"

                # Audio-less song pack bypass (Review Focus #2)
                page.evaluate("""() => {
                  const ap = document.getElementById('audio-piano');
                  ap.dataset.origSrcBackup = ap.dataset.src || '';
                  delete ap.dataset.src;
                  ap.removeAttribute('src');
                }""")
                page.locator("#btn-stop").click()
                page.locator("#btn-play").click()
                page.wait_for_function(
                    "() => window.PianoStudioDebug.getPlaybackState().waitPlaying === true && window.PianoStudioDebug.getWaitEngineState().waiting === true",
                    timeout=5000,
                )
                page.locator("#btn-stop").click()
                # Restore audio-piano src
                page.evaluate("""() => {
                  const ap = document.getElementById('audio-piano');
                  if (ap.dataset.origSrcBackup) {
                    ap.dataset.src = ap.dataset.origSrcBackup;
                    ap.src = ap.dataset.origSrcBackup;
                  }
                }""")

                # 1b. Single-hand Wait Mode (lh) + Count-in gating (Review Focus #3)
                page.locator("#practice-hand-group button[data-hand='lh']").click()
                page.locator("#practice-countin-btn").click()
                page.locator("#btn-play").click()
                # Immediately send RH chord during Count-in -> must NOT latch step 0 and samplerVoices must be 0
                page.wait_for_timeout(120)
                page.evaluate("() => { window.__mockMidi.noteOn(60); window.__mockMidi.noteOn(64); window.__mockMidi.noteOff(60); window.__mockMidi.noteOff(64); }")
                ci_check = page.evaluate("""() => ({
                  ws: window.PianoStudioDebug.getWaitEngineState(),
                  pb: window.PianoStudioDebug.getPlaybackState(),
                })""")
                assert ci_check["ws"]["stepIdx"] == 0 and ci_check["ws"]["completedSteps"] == 0, f"Count-in leaked noteOn: {ci_check}"
                assert ci_check["pb"]["samplerVoices"] == 0, f"Count-in triggered accomp early: {ci_check}"

                # Wait for Count-in to finish (~2.1s at 120 BPM 4/4) and enter waiting for RH [60, 64]
                page.wait_for_function(
                    "() => window.PianoStudioDebug.getPlaybackState().waitPlaying === true && window.PianoStudioDebug.getWaitEngineState().waiting === true",
                    timeout=8000,
                )
                downbeat_ctx = page.evaluate("() => window.PianoStudioDebug.getAudioCtxCurrentTime()")
                ws_lh = page.evaluate("() => window.PianoStudioDebug.getWaitEngineState()")
                assert sorted(ws_lh["waitingMidis"]) == [60, 64], f"Single-hand lh should wait only RH [60,64], got {ws_lh}"
                page.evaluate("() => { window.__mockMidi.noteOn(60); window.__mockMidi.noteOn(64); }")
                page.wait_for_function(
                    "() => window.PianoStudioDebug.getWaitEngineState().completedSteps >= 1",
                    timeout=3000,
                )
                trig_t = page.evaluate("() => window.PianoStudioDebug.getLastAccompTriggerCtxTime()")
                assert trig_t is not None and trig_t >= downbeat_ctx - 0.05, f"Expected accomp trigger >= downbeat ({downbeat_ctx}), got {trig_t}"
                # Turn off Count-in and stop
                page.locator("#practice-countin-btn").click()
                page.locator("#btn-stop").click()

                # 1c. Live Follow across piano_sampler (lh) and piano (both) + mid-song hand-switch reset + summary Toast
                page.locator("#midi-mode-select").select_option("follow")
                # Start in lh mode (piano_sampler)
                page.locator("#btn-play").click()
                page.wait_for_function("() => window.PianoStudioDebug.getPlaybackState().playing === true", timeout=5000)
                page.wait_for_timeout(150)
                # Send deterministic target from getFollowTargets() near current unified score sec
                hit_res = page.evaluate("""() => {
                  const t = window.PianoStudioDebug.getUnifiedScoreSec();
                  const targets = window.PianoStudioDebug.getFollowTargets();
                  const near = targets.find(x => x.status === 'pending' && Math.abs(x.sec - t) <= 0.25) || targets[0];
                  if (near) window.__mockMidi.noteOn(near.midi);
                  window.__mockMidi.noteOn(61); // deliberate wrong key
                  return { t, near, stats: window.PianoStudioDebug.getFollowStats() };
                }""")
                assert hit_res["stats"]["judged"] >= 1, f"Expected follow stats judged >= 1 on piano_sampler, got {hit_res}"
                assert not page.locator("#midi-stats-pill").is_hidden()

                # Mid-song switch hand mode lh -> both: must reset followEval cleanly (missed === 0 immediately after switch)
                page.locator("#practice-hand-group button[data-hand='both']").click()
                page.wait_for_timeout(120)
                stats_after_sw = page.evaluate("() => window.PianoStudioDebug.getFollowStats()")
                assert stats_after_sw["missed"] == 0, f"Mid-song hand switch must reset followEval without past misses: {stats_after_sw}"

                # Send a note on piano mode then stop -> summary Toast appears
                page.evaluate("""() => {
                  const t = window.PianoStudioDebug.getUnifiedScoreSec();
                  const targets = window.PianoStudioDebug.getFollowTargets();
                  const near = targets.find(x => x.status === 'pending' && Math.abs(x.sec - t) <= 0.35);
                  if (near) window.__mockMidi.noteOn(near.midi);
                  else window.__mockMidi.noteOn(61);
                }""")
                page.locator("#btn-stop").click()
                toast_txt = page.locator("#lyrics-toast").inner_text()
                assert "跟彈結算" in toast_txt, f"Expected follow summary toast on stop, got {toast_txt!r}"

                # 1d. Live Follow on stems/white-key pack
                page.locator("#pack-file-input").set_input_files(str(stems_zip_path))
                page.wait_for_function("() => document.querySelectorAll('.song-card').length >= 2", timeout=20000)
                page.locator("#btn-play").click()
                page.wait_for_timeout(200)
                stems_u = page.evaluate("() => window.PianoStudioDebug.getUnifiedScoreSec()")
                assert stems_u is not None and stems_u >= 0, f"Expected valid unified score sec on stems pack, got {stems_u}"
                page.locator("#btn-stop").click()

            assert not console_errors, f"MIDI E2E {label} console errors: {console_errors}"
            assert not page_errors, f"MIDI E2E {label} page errors: {page_errors}"
            print(f"  [OK] MIDI E2E {label} viewport emulation passed (overflow={ov})")
        finally:
            context.close()

    # 2. Permission denied & unsupported Web MIDI degradation contexts
    for mode, expected_substr in (("denied", "權限已被拒絕"), ("unsupported", "不支援 Web MIDI")):
        context = browser.new_context(viewport=VIEWPORTS[0][1])
        context.add_init_script(_midi_mock_init_script(mode))
        page = context.new_page()
        console_errors = []
        page_errors = []
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        try:
            page.goto(base_url, wait_until="networkidle")
            page.locator("#pack-file-input").set_input_files(str(midi_zip_path))
            page.wait_for_function("() => document.querySelectorAll('.song-card').length === 1", timeout=15000)
            page.locator("#midi-connect-btn").click()
            page.wait_for_timeout(200)
            toast_txt = page.locator("#lyrics-toast").inner_text()
            assert expected_substr in toast_txt, f"Expected {expected_substr!r} toast for mode={mode}, got {toast_txt!r}"
            assert not console_errors, f"MIDI {mode} console errors: {console_errors}"
            assert not page_errors, f"MIDI {mode} page errors: {page_errors}"
            print(f"  [OK] MIDI {mode} graceful degradation verified (toast={toast_txt!r})")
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
        midi_zip = _prepare_midi_chord_pack(tmp_dir)
        print(f"[MIDI PACK] Prepared {midi_zip.name} ({midi_zip.stat().st_size} bytes)")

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
                    _run_midi_e2e_checks(browser, base_url, midi_zip, zip_path)
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()

    print("\nALL SUBPATH OFFLINE PWA CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
