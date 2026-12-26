# PianoStudio 輕量曲包與 iPad 離線 PWA Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建立 Windows 端 `.pianosheet.zip` 輕量曲包匯出引擎、單一來源雙模式前端（Server / Offline IndexedDB PWA），以及透過免費 GitHub Pages 自動部署的 iPadOS 離線譜架 PWA（`https://stringchiang.github.io/PianoStudio/`）。

**Architecture:** 將同步表合成與歌詞注入邏輯抽至零 `werkzeug` 依賴的 `pianosheet/score_assets.py`，供 `pianosheet/ui.py`（re-export 向後相容）與 `pianosheet/song_pack.py` 共同匯入，消除循環匯入並讓無 `werkzeug` 的 `.venv-guide` 也能直接呼叫 `song_pack.py`。搭配獨立 1-worker CPU `PackExportManager` 與 SHA-256 指紋快取產出 `.pianosheet.zip`。前端 `pianosheet/ui_static/` 新增 `storage_adapter.js` 與無條件載入的 vendored `vendor/fflate.min.js`，在 Offline PWA 模式下以 IndexedDB 儲存曲包、嚴格管理 Blob URL 生命週期、停用全部 `/api/*` 呼叫，並由純 Python `tools/pwa_builder/build_pwa.py` 建置相對路徑 `./` 靜態殼經 GitHub Actions 部署。

**Tech Stack:** Python 3.11、`ffmpeg` (`libmp3lame`)、Werkzeug、Vanilla JS（`fflate.min.js` MIT、IndexedDB、Service Worker、Screen Wake Lock、WebAudio API）、Pillow、Playwright (Edge)、GitHub Pages Actions。

**Spec:** [Docs/superpowers/specs/2026-12-26-ipad-offline-pwa-design.md](../../specs/2026-12-26-ipad-offline-pwa-design.md)

## Global Constraints

- `.pianosheet.zip` Schema v1：`schema_version: 1`、`app_version: APP_VERSION`（`"2.0.0"`），`manifest.json` 內僅允許純相對 POSIX 路徑（`/` 分隔），零絕對路徑、磁碟代號或 `..`。
- WAV→MP3 轉檔一律使用 `get_ffmpeg_exe()` + `subprocess_text_kwargs()`（`libmp3lame -b:a 160k`），且 `compare.mp3` **強制加上 `-joint_stereo 0`** 防止左右聲道串音；既有 `stems/{vocals,piano,band}.mp3` **直接複製不重編碼**（排除 `no_piano.mp3`、`no_vocals.mp3`）；文字/XML/JSON 用 `ZIP_DEFLATED`，MP3/PDF 用 `ZIP_STORED`。
- 同步表合成與歌詞注入邏輯一律位於零 `werkzeug` 依賴的 `pianosheet/score_assets.py`（`load_or_synthesize_sync_map`、`inject_lyrics_for_score` 等）；`song_pack.py` 只匯入 `score_assets.py` 與 `common.py`（**絕不匯入 `ui.py`**）；含歌詞 PDF 僅收錄與當前 `lyrics.json` `revision` 完全相符的 `{prefix}_r{rev}_l1.pdf`（不在匯出時呼叫 MuseScore）。
- 曲包匯出使用獨立 1-worker CPU `PackExportManager`（不排入 GPU `JobManager`），搭配 sidecar `v2-packs/<song_id>.pianosheet.meta.json` SHA-256 指紋快取；專用 2 段下載路由 `GET /files/packs/<filename>` 必須註冊於通用 3 段 `/files/` 路由之前；`delete_song_results()` 連帶清除 `v2-packs`；`download_url` 檔名一律經 `urllib.parse.quote(..., safe="")`。
- 單一來源雙模式前端：不可複製獨立 `app.js` / `piano_roll.js` / `lyrics_ui.js`；零 Node/npm/Vite 建置工具（`node` 僅用於離線語法檢查與單元測試）；零外部 CDN（`vendor/fflate.min.js` 無條件以 `<script>` 載入）；Offline PWA 模式**零 `/api/*` 請求**。
- GitHub Pages 子路徑 `https://stringchiang.github.io/PianoStudio/`：所有靜態資源、`manifest.webmanifest`（`start_url: "./"`、`scope: "./"`）與 `sw.js` precache 清單必須使用相對路徑 `./`；`sw.js` 本身排除於 `build_hash` 與 precache 清單之外，precache 明確包含 `"./"` 且 navigation miss 退回 `"./index.html"`；零歌曲、音檔或模型進入 GitHub。
- 所有面向使用者的文字使用**繁體中文（zh-TW）**；Wake Lock 最低支援 iPadOS 16.4+（舊版靜默略過）；非 standalone iPadOS Safari 顯示「請先加入主畫面再匯入」提醒；啟動與匯入時呼叫 `navigator.storage?.persist?.()`。
- 100% Windows 桌面與開發模式向後相容：既有 `selftest_desktop`、`track_b`、`track_a`、`selftest_simplify`、`selftest_lyrics`、`ui` 全數維持 PASS。

## Review Focus

1. **對 `blob:` URL 附加 `?download=1` 或 `?lyrics=1` 會導致 Safari 載入或下載失敗** → `storage_adapter.js` 直接回傳對應 Blob URL，且下載選單在 `url.startsWith("blob:")` 時省略 `?download=1`（對應測試：Task 3、Task 4、Task 5、Task 7）。
2. **iPadOS Safari 分頁與主畫面 Standalone App 的 IndexedDB 互不相通** → 非 standalone 模式顯示醒目提醒「請先加入主畫面再匯入」並呼叫 `navigator.storage?.persist?.()`（對應測試：Task 4、Task 7）。
3. **損毀 ZIP、錯誤 `schema_version` 或 `manifest.json` 內含 zip-slip 路徑（`../`、`/etc/...`、`C:\...`）** → `importSongPack()` 驗證失敗即回報友善繁中錯誤且不污染 IndexedDB（對應測試：Task 3、Task 7）。
4. **播放分軌時切換歌曲或重複匯入同 `song_id`** → 停止播放、清空 `stemBufferCache`、直接重用轉接層 `blob:` URL（不重複包 `new Blob([buf])`），且無雙重 `revokeObjectURL`（對應測試：Task 3、Task 4、Task 7）。
5. **GitHub Pages `/PianoStudio/` 子路徑導致資源 404 或 Service Worker 失效** → `dist/pwa/` 零 `/static/` 絕對路徑，於 Playwright 將 `dist/pwa/` 掛載於 `/PianoStudio/` 並實測離線重載（對應測試：Task 6、Task 7）。

---

## File Structure

- **Create:** `pianosheet/score_assets.py` — 零 `werkzeug` 依賴的共用樂譜資源與歌詞注入模組（`TRACK_DIR_MAP`、安全路徑檢查、`load_or_synthesize_sync_map`、`inject_lyrics_for_score` 等）。
- **Create:** `pianosheet/song_pack.py` — `.pianosheet.zip` Schema v1 匯出引擎、SHA-256 指紋快取、`-joint_stereo 0` WAV→MP3 轉檔、既有分軌直拷（排除 `no_piano`/`no_vocals`）、預先注入歌詞 MusicXML 與 revision 比對含歌詞 PDF 收錄。
- **Create:** `pianosheet/selftest_pack.py` — `song_pack.py` 與 `score_assets.py` 完整單元與整合自測套件。
- **Modify:** `pianosheet/ui.py` — 改由 `score_assets.py` 匯入並 re-export 共用函式、新增 1-worker CPU `PackExportManager`、`POST /api/export-pack/<song_id>`、`GET /api/export-pack/<song_id>/status`、專用 2 段路由 `GET /files/packs/<filename>`、`delete_song_results()` 清除 `v2-packs`、抽出 `STATIC_ALLOWED_FILES` 納入 `storage_adapter.js` 與 `vendor/fflate.min.js`。
- **Modify:** `pianosheet/selftest_ui.py` — 新增並註冊 `_test_15_pack_export_routes_and_cleanup`、`_test_16_dual_mode_pwa_wiring`、`_test_17_ipad_stand_polish` 至 `run_self_test()`（既有第 11 項函式名為 `_test_9_lyrics_api_concurrency_and_cleanup`）。
- **Create:** `pianosheet/ui_static/vendor/fflate.min.js` — MIT 授權 vendored `fflate` UMD 壓縮單檔。
- **Create:** `pianosheet/ui_static/storage_adapter.js` — `window.PianoStorage` 雙模式抽象層（Server / IndexedDB + `fflate.unzip` 匯入 + Blob URL 管理 + CommonJS pure-helper exports）。
- **Create:** `tools/pwa_builder/test_storage_adapter.js` — 落地於 repo 的 `storage_adapter.js` Node 單元測試。
- **Create:** `tools/pwa_builder/test_ipad_polish.js` — Wake Lock 與 Safari 非 1.0x fallback 決策函式的 Node 行為測試。
- **Modify:** `pianosheet/ui_static/index.html`、`pianosheet/ui_static/app.js`、`pianosheet/ui_static/lyrics_ui.js`、`pianosheet/ui_static/style.css` — 串接 `window.PianoStorage`（含 PDF 預覽區與 `onLyricsLoaded` `expectedUrl`）、`disposeStemBufferCache()`、Windows 匯出按鈕、Offline PWA UI 停用矩陣、iPadOS 非 standalone 提醒、Wake Lock、`viewport-fit=cover` / `touch-action: none` / ≥44px 觸控熱區與變速音訊 fallback。
- **Create:** `tools/pwa_builder/manifest.webmanifest` — PWA manifest（相對路徑 `./`）。
- **Create:** `tools/pwa_builder/sw_template.js` — Cache-First Service Worker 範本（navigation fallback 至 `./index.html`、支援 `SKIP_WAITING` 更新）。
- **Create:** `tools/pwa_builder/build_pwa.py` — 純 Python 零 Node PWA 建置與 `--verify`（掃描全部文字檔零 `/static/`）/ `--self-test` 腳本，含 favicon 注入。
- **Create:** `tools/pwa_builder/verify_pwa.py` — Playwright (Edge) 子路徑 `/PianoStudio/` 離線端到端驗收腳本（含 WAV vs MP3 `< 50 ms` 長度/起音差檢查）。
- **Create:** `.github/workflows/deploy-pwa.yml` — GitHub Pages 自動建置部署 workflow（含 `actions/configure-pages@v5`）。

---

### Task 1: `score_assets.py` (Zero-`werkzeug`) & `.pianosheet.zip` Export Engine

**Files:**
- Create: `pianosheet/score_assets.py`
- Modify: `pianosheet/ui.py` (import and re-export from `pianosheet/score_assets.py`; delegate `_serve_musicxml_with_optional_lyrics()` to `inject_lyrics_for_score()`, keep behavior byte-identical)
- Create: `pianosheet/song_pack.py` (imports ONLY from `pianosheet/score_assets.py` and `pianosheet/common.py`, **never** `pianosheet/ui.py`)
- Create: `pianosheet/selftest_pack.py`

**Interfaces:**
- Consumes: `APP_VERSION`, `PianoSheetError`, `get_ffmpeg_exe`, `subprocess_text_kwargs` (`pianosheet/common.py`); `load_lyrics` (`pianosheet/lyrics_align.py`); `inject_lyrics_into_musicxml` (`pianosheet/lyrics_xml.py`).
- Produces in `pianosheet/score_assets.py` (zero `werkzeug` dependency):
  - `TRACK_DIR_MAP = {"track-a": "v2-track-a", "track-b": "v2-track-b"}`
  - `_is_valid_segment(seg: str) -> bool`
  - `_safe_result_path(track_key: str, song_id: str, filename: str, results_root: Path) -> Path | None`
  - `_safe_variant_path(song_id: str, variant_key: str, filename: str, results_root: Path) -> Path | None`
  - `_read_variant_solo_source(song_id: str, variant_key: str, results_root: Path) -> str | None`
  - `_read_variant_sync_map(song_id: str, variant_key: str, results_root: Path) -> dict | None`
  - `_resolve_xml_view_kind(track_key: str, filename: str, variant_key: str | None = None, solo_source: str | None = None) -> tuple[str | None, str | None]`
  - `load_or_synthesize_sync_map(track_key: str, song_id: str, results_root: Path) -> dict | None`
  - `inject_lyrics_for_score(xml_bytes: bytes, track_key: str, filename: str, song_id: str, results_root: Path, variant_key: str | None = None) -> bytes | None` (returns `None` if no lyrics or unsupported view)
- Produces in `pianosheet/song_pack.py`:
  - `SCHEMA_VERSION = 1`
  - `pack_zip_path(song_id: str, results_root: Path) -> Path` (`results_root / "v2-packs" / f"{song_id}.pianosheet.zip"`)
  - `pack_meta_path(song_id: str, results_root: Path) -> Path` (`results_root / "v2-packs" / f"{song_id}.pianosheet.meta.json"`)
  - `compute_pack_fingerprint(song_id: str, results_root: Path, audio_bitrate: str = "160k") -> tuple[str, list[dict]]`
  - `export_song_pack(song_id: str, results_root: Path, out_zip_path: Path | None = None, audio_bitrate: str = "160k", force: bool = False, log_cb: Callable[[str], None] | None = None) -> dict`
- **Stems policy**: Copy existing `stems/{vocals,piano,band}.mp3` directly without re-encoding; exclude `no_piano.mp3` and `no_vocals.mp3`.
- **`manifest.json` Schema v1 contract (exact 1:1 parity with `scan_songs()` / `_build_variant_entry()` / `_scan_song_stems()`, replacing `"urls"` with `"files"`)**:
  - Top-level: `schema_version` (`1`), `app_version` (`APP_VERSION`), `exported_at` (ISO-8601), `song` (object below), `assets_total_bytes` (`int`).
  - `song`: `song_id`, `title`, `updated_ts`, `has_track_a`, `has_track_b`, `has_lyrics`, `lyrics_revision`, `lyrics_grid_source`, `track_a` (`object|null`), `track_b` (`object|null`), `variants` (`dict[vkey, object]`), `stems` (`object|null`), `lyrics_file` (`"lyrics/lyrics.json"|null`).
  - `track_a`: `key`, `bpm`, `meter`, `violations_count`, `roundtrip_ok`, `rms_ratio`, `sep_mode`, `grid_source`, `notes_lh`, `notes_rh`, `pdf_pages`, `files` (`piano_wav`, `compare_wav`, `piano_musicxml`, `piano_musicxml_lyrics`, `piano_pdf`, `piano_pdf_lyrics`, `piano_mid`, `sync_map`).
  - `track_b`: `key`, `bpm`, `meter`, `violations_count`, `roundtrip_ok`, `vocal_octave_shift`, `n_slash_chords`, `sections`, `pdf_pages`, `leadsheet_pages`, `files` (`piano_wav`, `compare_wav`, `piano_musicxml`, `piano_musicxml_lyrics`, `leadsheet_musicxml`, `leadsheet_musicxml_lyrics`, `piano_pdf`, `piano_pdf_lyrics`, `leadsheet_pdf`, `leadsheet_pdf_lyrics`, `piano_mid`, `leadsheet_mid`, `sync_map`).
  - `variants[vkey]`: `variant_key`, `profile`, `key_mode`, `fingering`, `key`, `original_key`, `transpose_semitones`, `meter`, `bpm`, `solo_source`, `notes_lh`, `notes_rh`, `violations_count`, `roundtrip_ok`, `pdf_pages`, `compare_skipped`, `aliased_track_a`, `files` (`piano_wav`, `compare_wav`, `piano_musicxml`, `piano_musicxml_lyrics`, `piano_pdf`, `piano_pdf_lyrics`, `piano_mid`, `sync_map`).
  - `stems`: `mode`, `duration_s`, `has_band`, `files` (`vocals`, `piano`, `band`).

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_pack.py`**

Include synthetic fixture tests (generating short real PCM WAV tones via `wave`/`struct` so `ffmpeg` transcodes real audio):
- `test_export_schema_v1_and_relative_paths`: asserts `manifest.json` has `schema_version == 1`, `app_version == APP_VERSION`, `song.song_id`, all `scan_songs()` parity metadata fields (`rms_ratio`, `sep_mode`, `grid_source`, `notes_lh`, `notes_rh`, `compare_skipped`, `aliased_track_a`, `stems.mode`, `stems.has_band`, etc.), `stems` excludes `no_piano.mp3` / `no_vocals.mp3`, every referenced file exists inside zip, zero paths contain `:`, `\`, leading `/`, or `..`.
- `test_synthesize_sync_map_when_missing`: omits `sync_map.json` on Track A/B fixture, asserts exported zip still contains valid `track_a/sync_map.json` and `track_b/sync_map.json`.
- `test_shared_lyrics_injection_byte_identical_and_revision_pdf`: creates `lyrics.json` (`revision=2`), a matching `a_piano_r2_l1.pdf`, a stale `b_piano_r1_l1.pdf`, and a matching `variant_{safe_vkey}_r2_l1.pdf`; asserts `track_a/piano_lyrics.musicxml` is byte-identical to `inject_lyrics_for_score(...)` and contains `<lyric>` or cue text; asserts `r2` PDFs are bundled and stale `r1` PDF is excluded.
- `test_compare_mp3_uses_joint_stereo_0`: mocks `subprocess.run` on `ffmpeg` call, asserts `-codec:a libmp3lame`, `-b:a 160k`, and `-joint_stereo 0` for `compare.mp3` (and confirms `piano.mp3` transcodes cleanly with real `ffmpeg` in integration test).
- `test_fingerprint_cache_hit_and_invalidation`: exports twice → second run reports `cache_hit=True`; deletes one variant dir → rebuilds without deleted variant; **modifies `lyrics.json` (bumping `revision`) → invalidates fingerprint and rebuilds updated `*_lyrics.musicxml` / `*_pdf_lyrics`**; changing `APP_VERSION` invalidates cache.
- `test_song_pack_has_zero_werkzeug_import`: asserts `song_pack` does not import `ui` or `werkzeug` (e.g. checking `sys.modules` in a clean subprocess or inspecting imports).
- `test_missing_optional_parts_and_no_tracks_error`: song with only Track A (no Track B, no stems, no lyrics) succeeds cleanly; missing both tracks raises `PianoSheetError`.
- `test_atomic_output_leaves_no_tmp`: asserts no `.tmp.zip` or `.tmp.meta.json` remains in `v2-packs/`.
- Expose `run_self_test() -> int` and `__main__`.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_pack`
Expected: FAIL (`ModuleNotFoundError: No module named 'pianosheet.song_pack'`).

- [ ] **Step 3: Create `pianosheet/score_assets.py`, refactor `pianosheet/ui.py`, and implement `pianosheet/song_pack.py`**

- Move `TRACK_DIR_MAP`, `_is_valid_segment`, `_safe_result_path`, `_safe_variant_path`, `_read_variant_solo_source`, `_read_variant_sync_map`, `_resolve_xml_view_kind`, `load_or_synthesize_sync_map`, and new `inject_lyrics_for_score` into `pianosheet/score_assets.py` (stdlib + `lyrics_align`/`lyrics_xml` only, zero `werkzeug`).
- Update `pianosheet/ui.py` to import & re-export those helpers from `pianosheet/score_assets.py`, and delegate `_serve_musicxml_with_optional_lyrics()` to `inject_lyrics_for_score()`.
- Implement `pianosheet/song_pack.py` importing ONLY from `score_assets.py` and `common.py`:
  - `compute_pack_fingerprint` hashes `(SCHEMA_VERSION, APP_VERSION, audio_bitrate, sorted[(rel_path, size_bytes, mtime_ns)])` over ALL input sources: bundled track/variant files + `report.json` + `sync_map.json` + both `playback.json` candidates (`v2-track-b/<sid>/ss2/playback.json`, `stage3-v1-ab/<sid>/ss2/playback.json`) + `v2-track-a/<sid>/stems/stems.json` + bundled stem MP3s (`vocals.mp3`, `piano.mp3`, `band.mp3`) + `v2-lyrics/<sid>/lyrics.json` + revision-matched `v2-lyrics/<sid>/pdf_cache/{prefix}_r{rev}_l1.pdf`.
  - Compute `fp_before` at export start and `fp_after` before writing `meta.json`; if `fp_before != fp_after`, still write the consistent zip snapshot via `os.replace()` but **omit writing `meta.json`** so the next export detects staleness and rebuilds.
  - Strictly validate `song_id` (no `/`, `\`, `..`, `\x00`), transcode `.wav` → `.mp3` via `get_ffmpeg_exe()` + `subprocess_text_kwargs()` (adding `-joint_stereo 0` for `compare.mp3`), copy existing `stems/{vocals,piano,band}.mp3` without re-encoding (exclude `no_piano.mp3`, `no_vocals.mp3`), store MP3/PDF with `ZIP_STORED` and text/XML/JSON with `ZIP_DEFLATED`, write atomically via `.tmp` + `os.replace`.

- [ ] **Step 4: Run tests to verify pass**

Run:
```powershell
.\.venv\Scripts\python.exe -m pianosheet.selftest_pack
.\.venv\Scripts\python.exe -m pianosheet.ui --self-test
```
Expected: Both PASS (exit 0).

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/score_assets.py pianosheet/ui.py pianosheet/song_pack.py pianosheet/selftest_pack.py
git commit -m "feat(pack): add zero-werkzeug score_assets helper and .pianosheet.zip Schema v1 exporter"
```

---

### Task 2: Dedicated CPU `PackExportManager`, Export/Download Routes, Static Allowlist & Orphan Cleanup

**Files:**
- Modify: `pianosheet/ui.py`
- Modify: `pianosheet/selftest_ui.py`

**Interfaces:**
- Consumes: `export_song_pack`, `pack_zip_path`, `pack_meta_path`, `compute_pack_fingerprint` (`pianosheet/song_pack.py`).
- Produces:
  - `STATIC_ALLOWED_FILES = frozenset({"style.css", "app.js", "piano_roll.js", "lyrics_ui.js", "opensheetmusicdisplay.min.js", "storage_adapter.js", "vendor/fflate.min.js"})`
  - `class PackExportManager` (dedicated 1-worker background CPU thread; does NOT touch `JobManager`).
  - `POST /api/export-pack/<song_id>`:
    - `404` if song has neither Track A nor Track B.
    - `200` (`status="done"`, `cache_hit=True`) if valid cached zip matches fingerprint and not `force`.
    - `202` coalescing duplicate POST if already `queued` or `running` (returns current job state).
    - `202` (`status="queued"`) when enqueuing a fresh export (including retry after `error` or stale cache).
    - Response JSON: `{"song_id": str, "status": "queued|running|done|error", "cache_hit": bool, "download_url": str|None, "size_bytes": int|None, "error": str|None}`
  - `GET /api/export-pack/<song_id>/status`:
    - `200` with `status="idle"` when never exported and no valid cache exists.
    - `200` with `status="done"` when valid cached pack matches fingerprint and no active job.
    - Response JSON: `{"song_id": str, "status": "idle|queued|running|done|error", "stage": str, "download_url": str|None, "size_bytes": int|None, "error": str|None}`
  - `download_url`: always URL-quote filename with `urllib.parse.quote(f"{song_id}.pianosheet.zip", safe="")` → `/files/packs/<quoted_filename>?download=1`.
  - `GET /files/packs/<filename>` (2-segment route registered **BEFORE** generic 3-segment `/files/` route) → serves `v2-packs/<filename>` via `_serve_file(..., download=True)` with path traversal guard and `.pianosheet.zip` suffix check.
  - `delete_song_results()` also deletes `v2-packs/<song_id>.pianosheet.zip` and `v2-packs/<song_id>.pianosheet.meta.json`.

- [ ] **Step 1: Add failing route tests in `pianosheet/selftest_ui.py` and register in `run_self_test()`**

Add `_test_15_pack_export_routes_and_cleanup` and **explicitly register** `("15 Pack export routes, allowlist & cleanup", _test_15_pack_export_routes_and_cleanup)` in `run_self_test()` list (note: existing item 11 is named `_test_9_lyrics_api_concurrency_and_cleanup`):
- Asserts `GET /api/export-pack/demo-song/status` returns `200` with `status == "idle"` before any export.
- Triggers `POST /api/export-pack/demo-song` with a mocked `pack_exporter` (verifies `202`, coalescing duplicate POST returns `202` without duplicating work, and `GET /api/jobs` remains empty/idle — proves GPU `JobManager` is untouched).
- Polls `GET /api/export-pack/demo-song/status` until `status == "done"`, downloads `download_url`, asserts `200` and ZIP bytes.
- Tests a CJK/Korean/space `song_id` (e.g. `"測試 곡 demo"`): asserts `download_url` is properly URL-quoted and download succeeds with `200`.
- Asserts `POST /api/export-pack/missing-song` returns `404`.
- Asserts `GET /files/packs/../../secret.zip` returns `400` or `404` and `GET /files/packs/other.txt` returns `404`.
- Creates fake `v2-packs/demo-song.pianosheet.zip` and `.meta.json`, calls `DELETE /api/songs/demo-song`, asserts both files are removed.
- Asserts `"storage_adapter.js"` and `"vendor/fflate.min.js"` are in `STATIC_ALLOWED_FILES` and `GET /static/../ui.py` returns `404` (HTTP `200` delivery test is added in Task 3 once the files exist).

- [ ] **Step 2: Run UI self-test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
Expected: FAIL on `/api/export-pack/demo-song` 404 / missing `STATIC_ALLOWED_FILES`.

- [ ] **Step 3: Implement `STATIC_ALLOWED_FILES`, `PackExportManager`, routes, and cleanup in `pianosheet/ui.py`**

- Extract `STATIC_ALLOWED_FILES = frozenset(...)` including `"storage_adapter.js"` and `"vendor/fflate.min.js"` (empty cache-bust headers for `"vendor/fflate.min.js"` and `"opensheetmusicdisplay.min.js"`).
- Add `MIME_OVERRIDES[".zip"] = "application/zip"` and `MIME_OVERRIDES[".webmanifest"] = "application/manifest+json"`.
- Add optional `pack_exporter: Callable | None = None` parameter to `create_app()` for clean test injection (defaults to `export_song_pack`).
- Register `GET /files/packs/<filename>` strictly BEFORE `if method == "GET" and path.startswith("/files/"):`.
- Update `delete_song_results()` to remove `v2-packs/<song_id>.pianosheet.zip` and `.meta.json` if present (using safe `is_relative_to` check).

- [ ] **Step 4: Run UI and pack self-tests**

Run:
```powershell
.\.venv\Scripts\python.exe -m pianosheet.ui --self-test
.\.venv\Scripts\python.exe -m pianosheet.selftest_pack
```
Expected: Both PASS (exit 0).

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/ui.py pianosheet/selftest_ui.py
git commit -m "feat(ui): add dedicated CPU PackExportManager, /files/packs route, and orphan pack cleanup"
```

---

### Task 3: Vendor `fflate.min.js` & Dual-Mode `storage_adapter.js` (TDD)

**Files:**
- Create: `pianosheet/ui_static/vendor/fflate.min.js`
- Create: `tools/pwa_builder/test_storage_adapter.js`
- Create: `pianosheet/ui_static/storage_adapter.js`
- Modify: `pianosheet/ui_static/index.html` (load `vendor/fflate.min.js` **unconditionally** via `<script>` directly before `storage_adapter.js`)
- Modify: `pianosheet/selftest_ui.py` (assert HTTP `200` for `/static/storage_adapter.js` and `/static/vendor/fflate.min.js`)

**Interfaces:**
- Consumes: `window.fflate.unzip` (`vendor/fflate.min.js`), IndexedDB (`PianoStudioOfflineDB` v1: stores `songs` keyed by `song_id` and `assets` keyed by `songId::relPath`), `manifest.json` Schema v1.
- **`manifest.json` Schema v1 → offline `song` object mapping (1:1 parity with `scan_songs()`)**:
  - `song`: `song_id`, `title`, `updated_ts`, `has_track_a`, `has_track_b`, `has_lyrics`, `lyrics_revision`, `lyrics_grid_source`, `track_a`, `track_b`, `variants`, `stems`, `lyrics_file`.
  - `track_a` metadata preserved: `key`, `bpm`, `meter`, `violations_count`, `roundtrip_ok`, `rms_ratio`, `sep_mode`, `grid_source`, `notes_lh`, `notes_rh`, `pdf_pages`; `files.*` → `urls.*` (`piano_wav`, `compare_wav`, `piano_musicxml`, `piano_musicxml_lyrics`, `piano_pdf`, `piano_pdf_lyrics`, `piano_mid`, `sync_map`).
  - `track_b` metadata preserved: `key`, `bpm`, `meter`, `violations_count`, `roundtrip_ok`, `vocal_octave_shift`, `n_slash_chords`, `sections`, `pdf_pages`, `leadsheet_pages`; `files.*` → `urls.*` (including `leadsheet_*` and `sync_map`).
  - `variants[vkey]` metadata preserved: `variant_key`, `profile`, `key_mode`, `fingering`, `key`, `original_key`, `transpose_semitones`, `meter`, `bpm`, `solo_source`, `notes_lh`, `notes_rh`, `violations_count`, `roundtrip_ok`, `pdf_pages`, `compare_skipped`, `aliased_track_a`; `files.*` → `urls.*`.
  - `stems` metadata preserved: `mode`, `duration_s`, `has_band`; `files.*` → `urls.*` (`vocals`, `piano`, `band`).
- Produces: `window.PianoStorage` with:
  - `isOfflinePwa() -> boolean`
  - `isStandaloneMode() -> boolean`
  - `requestPersistentStorage() -> Promise<boolean>`
  - `getStorageUsage() -> Promise<{usedBytes: number, quotaBytes: number} | null>`
  - `listSongs() -> Promise<Array<object>>`
  - `deleteSong(songId: string) -> Promise<void>`
  - `activateSongAssets(song: object) -> Promise<object>` (revokes previous song's Blob URLs first, maps `files.*` → `urls.*` and `stems.files.*` → `stems.urls.*` as `blob:` URLs while preserving all metadata keys)
  - `revokeActiveSongAssets() -> void`
  - `getActiveBlobUrlSet() -> Set<string>`
  - `getSyncMapUrl(song: object, trackKey: string, variantKey: string | null) -> string | null`
  - `loadSyncMap(url: string) -> Promise<object | null>`
  - `loadLyrics(songId: string) -> Promise<object | null>`
  - `resolveMusicXmlUrl(baseUrl: string | null, lyricsUrl: string | null, withLyrics: boolean) -> string | null`
  - `resolvePdfUrl(baseUrl: string | null, lyricsUrl: string | null, withLyrics: boolean) -> string | null`
  - `importSongPack(file: File, opts?: {onProgress?: (msg: string, pct: number) => void, onConfirmOverwrite?: (title: string) => Promise<boolean>}) -> Promise<object>`
  - Pure helpers exported for Node unit tests via `if (typeof module !== "undefined" && module.exports) { module.exports = { isSafeRelativeZipPath, validateManifest, resolveMusicXmlUrl, resolvePdfUrl, buildOfflineSongObject }; }`

- [ ] **Step 1: Vendor MIT-licensed `fflate.min.js`**

Download the official UMD minified `fflate` bundle (`fflate@0.8.2/umd/index.js`, MIT license, ~30 KB) into `pianosheet/ui_static/vendor/fflate.min.js`. Verify non-empty (~30 KB), exposes `fflate.unzip` and `fflate.zipSync`, and has zero external CDN references.

- [ ] **Step 2: Write failing `tools/pwa_builder/test_storage_adapter.js` and HTTP 200 static checks in `pianosheet/selftest_ui.py`**

- In `tools/pwa_builder/test_storage_adapter.js`, require `../../pianosheet/ui_static/storage_adapter.js` and assert:
  - `validateManifest` accepts a full Schema v1 manifest (with `track_a`, `track_b`, `variants`, `stems`, `lyrics_file`).
  - `validateManifest` rejects wrong `schema_version`, missing declared file, and zip-slip paths (`../evil.mp3`, `/etc/passwd`, `C:\Windows\foo`).
  - `resolveMusicXmlUrl` and `resolvePdfUrl` never append `?lyrics=1` to `blob:` URLs and pick the `*_lyrics` URL when `withLyrics === true` (falling back to base URL when absent).
  - `buildOfflineSongObject` preserves every metadata field (`rms_ratio`, `compare_skipped`, `aliased_track_a`, `stems.mode`, `stems.has_band`, etc.) while mapping `files.*` → `urls.*`.
- In `pianosheet/selftest_ui.py` (`_test_15_pack_export_routes_and_cleanup`), add assertions that `GET /static/storage_adapter.js` and `GET /static/vendor/fflate.min.js` return HTTP `200`.

- [ ] **Step 3: Run tests to verify they fail**

Run:
```powershell
node tools\pwa_builder\test_storage_adapter.js
.\.venv\Scripts\python.exe -m pianosheet.ui --self-test
```
Expected: Both FAIL (`Cannot find module` / `404` on `/static/storage_adapter.js`).

- [ ] **Step 4: Implement `pianosheet/ui_static/storage_adapter.js` and update `index.html`**

- Implement all methods in Interfaces:
  - `isSafeRelativeZipPath(p)`: rejects empty strings, `\0`, `\`, leading `/`, Windows drive letters (`^[A-Za-z]:`), or any `..` path segment.
  - `validateManifest(manifest, zipEntries)`: checks `manifest.schema_version === 1`, `manifest.song?.song_id`, non-empty `song_id` without unsafe path chars, validates every path in `track_a.files`, `track_b.files`, `variants.*.files`, `stems.files`, and `lyrics_file` is safe AND exists in `zipEntries`.
  - `importSongPack(file, opts)`: reads `file.arrayBuffer()`, runs `fflate.unzip` in memory, parses & validates `manifest.json`, checks overwrite via `onConfirmOverwrite` if `song_id` already exists in `songs`, stores all declared files as typed `Blob`s (`audio/mpeg`, `application/xml`, `application/pdf`, `application/json`, `audio/midi`) in `assets` + metadata in `songs` inside IndexedDB, and returns the stored song entry. On any error, throws a friendly zh-TW `Error` without leaving partial state.
  - `activateSongAssets(song)`: revokes previous song's Object URLs cleanly before building the new map via `buildOfflineSongObject`; never double-revokes; exposes `getActiveBlobUrlSet()`.
  - Export pure helpers via CommonJS `if (typeof module !== "undefined" && module.exports)`.
- In `pianosheet/ui_static/index.html`, load `<script src="/static/vendor/fflate.min.js"></script>` **unconditionally** directly before `<script src="/static/storage_adapter.js"></script>` (both before `lyrics_ui.js` and `app.js`).

- [ ] **Step 5: Verify syntax, Node unit tests, and UI self-test pass**

Run:
```powershell
node --check pianosheet\ui_static\storage_adapter.js
node tools\pwa_builder\test_storage_adapter.js
node -e "const fflate=require('./pianosheet/ui_static/vendor/fflate.min.js'); if(typeof fflate.unzip!=='function') throw new Error('missing fflate.unzip'); console.log('fflate OK:', Object.keys(fflate).length);"
.\.venv\Scripts\python.exe -m pianosheet.ui --self-test
```
Expected: All exit 0.

- [ ] **Step 6: Commit**

```powershell
git add pianosheet/ui_static/vendor/fflate.min.js pianosheet/ui_static/storage_adapter.js pianosheet/ui_static/index.html tools/pwa_builder/test_storage_adapter.js pianosheet/selftest_ui.py
git commit -m "feat(pwa): vendor fflate and add dual-mode IndexedDB PianoStorage adapter"
```

---

### Task 4: Wire Dual-Mode UI, Server Export UX & Read-Only PWA Mode (TDD)

**Files:**
- Modify: `pianosheet/ui_static/app.js`
- Modify: `pianosheet/ui_static/lyrics_ui.js`
- Modify: `pianosheet/ui_static/index.html`
- Modify: `pianosheet/ui_static/style.css`
- Modify: `pianosheet/selftest_ui.py`

**Interfaces:**
- Consumes: `window.PianoStorage` from Task 3, `POST /api/export-pack/<song_id>` / `GET /api/export-pack/<song_id>/status` from Task 2.
- Produces: Complete dual-mode behavior matching the Offline PWA UI & API matrix in spec §5.3, including `disposeStemBufferCache(songId)`.

- [ ] **Step 1: Add failing `_test_16_dual_mode_pwa_wiring` in `pianosheet/selftest_ui.py` and register in `run_self_test()`**

Register `("16 Dual-mode PWA UI wiring", _test_16_dual_mode_pwa_wiring)` in `run_self_test()` and assert:
- `index.html` includes `vendor/fflate.min.js`, `storage_adapter.js`, `import-pack-btn`, `pack-file-input`, `pwa-install-banner`.
- `app.js` references `PianoStorage`, `/api/export-pack/`, `offline-pwa`, `disposeStemBufferCache`, `ownedBlobUrls`, `resolveMusicXmlUrl`, and `resolvePdfUrl`.
- `app.js` guards `?download=1` / `?lyrics=1` against `blob:` URLs, and handles Offline PWA PDF preview without calling `requestPdfWithLyrics`.

- [ ] **Step 2: Run UI self-test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
Expected: FAIL on `_test_16_dual_mode_pwa_wiring`.

- [ ] **Step 3: Wire `app.js`, `lyrics_ui.js`, `index.html`, and `style.css` to `window.PianoStorage`**

- **Server mode additions**:
  - Add「📱 匯出 iPad 曲包」button in the Download Menu invoking `exportSongPack(song)`. Polls `/api/export-pack/<song_id>/status` every 1s until `done`, then triggers download via hidden `<a>` (`download_url`). Show progress/error via toast/status text.
- **Offline PWA mode wiring (`const OFFLINE_PWA = Boolean(window.PianoStorage?.isOfflinePwa?.())`)**:
  - **Zero `/api/*` calls**: skip `checkHealth()` (`/api/health`), skip `pollJobs()` (`/api/jobs`), never call `/api/variants/generate`, `/api/lyrics/render-pdf`, `/api/stems/extract`, `/api/convert`, `/api/convert-youtube`, or `PUT/DELETE /api/lyrics/...`.
  - **UI toggles**: add `body.offline-pwa` class when `OFFLINE_PWA === true`; CSS hides `#toggle-upload-btn`, `#drawer-upload`, `#queue-badge`, `#hw-badge`, `#open-guide-btn`, stem extract button, and lyrics edit/align/save/delete/popover controls. Show `#import-pack-btn` (`📥 匯入曲包`), hidden `<input id="pack-file-input" type="file" accept=".zip,.pianosheet,application/zip,application/octet-stream" />`, storage usage pill (`#pwa-storage-usage`), and empty-state import button.
  - **Non-standalone iPadOS Safari banner**: if `OFFLINE_PWA && !window.PianoStorage.isStandaloneMode()`, show `#pwa-install-banner` ("建議先點「分享 → 加入主畫面」安裝到桌面再匯入曲包，避免 Safari 與主畫面曲庫不互通"). Call `window.PianoStorage.requestPersistentStorage()` on startup and import.
  - **Asset activation & `disposeStemBufferCache(songId)`**: extract `disposeStemBufferCache(songId)` that pauses/disconnects `cached.media`, revokes `cached.blobUrls` **only when `cached.ownedBlobUrls !== false`**, and deletes `stemBufferCache[songId]`. Call it on song deletion (`app.js:704–719`), song switch (before `activateSongAssets`), and re-import overwrite of the same `song_id`. In `ensureStemBuffers`, when `urls[k].startsWith("blob:")`, reuse it directly (`ownedBlobUrls: false`); in Server mode create Blob URLs with `ownedBlobUrls: true`.
  - **Route ALL 4 score/PDF URL sites through `window.PianoStorage`**:
    1. `renderViewer()` OSMD MusicXML (`app.js:1992`) → `resolveMusicXmlUrl(urls.piano_musicxml / leadsheet_musicxml, urls.*_musicxml_lyrics, showLyrics)`.
    2. `onLyricsLoaded` `expectedUrl` (`app.js:2073`) → same `resolveMusicXmlUrl` helper so `currentXmlKey` matches cleanly.
    3. `renderViewer()` PDF preview pane (`app.js:1995–2020`) → in Offline PWA mode, use `resolvePdfUrl(pdfUrl, lyricsPdfUrl, showLyrics)` directly without calling `requestPdfWithLyrics` (`/api/lyrics/render-pdf`).
    4. `renderDownloadMenu()` (`app.js:1824–1880`) → omit `raw_mid` and `proofread_md` in Offline PWA mode, use `resolveMusicXmlUrl` + `resolvePdfUrl`, and omit `?download=1` / `?lyrics=1` when `u.startsWith("blob:")`.
  - **Sync map & unbundled variants**: use `window.PianoStorage.getSyncMapUrl(song, isA ? "track-a" : "track-b", useVariant ? vkey : null)` and `loadSyncMap()`. In `renderVariantToolbar` / `ensureAndRenderVariant`, when `OFFLINE_PWA` and `!song.variants?.[vkey]` (and not `"original__original__f0"`), dim pill with `title="此難度未包含在曲包中"` and skip API call.
  - **`lyrics_ui.js`**: in `loadLyricsForSong`, delegate to `window.PianoStorage.loadLyrics(songId)`; keep KTV bilingual karaoke bar & `showLyrics` toggle fully working in read-only mode; hide edit/align/popover controls when `OFFLINE_PWA`.

- [ ] **Step 4: Verify JS syntax, Node unit tests, and Python self-tests**

Run:
```powershell
node --check pianosheet\ui_static\app.js
node --check pianosheet\ui_static\lyrics_ui.js
node --check pianosheet\ui_static\storage_adapter.js
node tools\pwa_builder\test_storage_adapter.js
.\.venv\Scripts\python.exe -m pianosheet.ui --self-test
.\.venv\Scripts\python.exe -m pianosheet.selftest_pack
```
Expected: All exit 0.

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/ui_static/app.js pianosheet/ui_static/lyrics_ui.js pianosheet/ui_static/index.html pianosheet/ui_static/style.css pianosheet/selftest_ui.py
git commit -m "feat(ui): wire dual-mode PianoStorage adapter, pack export UX, and read-only Offline PWA mode"
```

---

### Task 5: iPadOS Stand Polish — Wake Lock, Touch Safe-Areas, Splitter Touch & Safari Audio Fallback (TDD)

**Files:**
- Modify: `pianosheet/ui_static/index.html`
- Modify: `pianosheet/ui_static/style.css`
- Modify: `pianosheet/ui_static/app.js`
- Create: `tools/pwa_builder/test_ipad_polish.js`
- Modify: `pianosheet/selftest_ui.py`

**Interfaces:**
- Consumes: Task 4 transport & layout hooks.
- Produces: Screen Wake Lock (`acquireWakeLock`/`releaseWakeLock`), iPadOS safe-area insets + ≥44px touch targets + `#stage-splitter` `touch-action: none`, synchronous `AudioContext` unlock on play gesture, non-`1.0x` 3-stem iPadOS Safari fallback to WebAudio `AudioBufferSourceNode.playbackRate` with one-time zh-TW toast, clean Blob PDF open (`window.open(url, "_blank")`), and pure helper(s) tested by `tools/pwa_builder/test_ipad_polish.js`.

- [ ] **Step 1: Add failing `_test_17_ipad_stand_polish` in `pianosheet/selftest_ui.py` (registered in `run_self_test()`) and create `tools/pwa_builder/test_ipad_polish.js`**

- Register `("17 iPadOS stand polish", _test_17_ipad_stand_polish)` in `run_self_test()`, asserting `viewport-fit=cover` in `index.html`, `safe-area-inset-` and `touch-action: none` in `style.css`, and `wakeLock` + `stemMediaFallback` in `app.js`.
- Create `tools/pwa_builder/test_ipad_polish.js` exercising the Wake Lock guard (graceful no-op when `navigator.wakeLock` is undefined) and Safari non-`1.0x` fallback decision helper (returns fallback when `play()` rejects OR when `currentTime` fails to advance after `300 ms`).

- [ ] **Step 2: Run tests to verify they fail**

Run:
```powershell
node tools\pwa_builder\test_ipad_polish.js
.\.venv\Scripts\python.exe -m pianosheet.ui --self-test
```
Expected: Both FAIL.

- [ ] **Step 3: Implement iPadOS stand enhancements**

- `index.html`: update viewport meta to `width=device-width, initial-scale=1.0, viewport-fit=cover`.
- `style.css`:
  - Apply `padding-top: env(safe-area-inset-top)`, `padding-left/right: env(safe-area-inset-left/right)`, and bottom safe-area padding on fixed/sticky bars.
  - Set `touch-action: none;` on `#stage-splitter` so dragging the sheet/piano-roll divider on iPad does not scroll the page.
  - Add `@media (pointer: coarse)` rules ensuring key transport/topbar buttons (`play`, `±5s`, collapse, import) meet `min-height: 44px; min-width: 44px`.
  - Tune responsive spacing for iPad landscape (`1024px`) and portrait (`768px`).
- `app.js`:
  - Add `acquireWakeLock()` / `releaseWakeLock()` using `navigator.wakeLock?.request?.("screen")` (graceful no-op if unsupported / < iPadOS 16.4), invoked on play start/pause/stop and `visibilitychange`.
  - Ensure the play click handler creates and calls `audioCtx.resume()` synchronously before any `await`.
  - In 3-stem non-`1.0x` playback: if `<audio>` `play()` rejects OR `currentTime` fails to advance after `300 ms`, set session flag `stemMediaFallback = true`, restart playback using WebAudio `AudioBufferSourceNode` with `playbackRate.value = stemRate`, and show one-time zh-TW toast `"已切換相容變速模式（音高可能略微變化）"`.
  - In Offline PWA download menu, clicking a `blob:` PDF link opens `window.open(u, "_blank")` (or triggers native iOS share/print view cleanly).

- [ ] **Step 4: Verify JS syntax, behavioral Node test, and UI self-test pass**

Run:
```powershell
node --check pianosheet\ui_static\app.js
node tools\pwa_builder\test_ipad_polish.js
.\.venv\Scripts\python.exe -m pianosheet.ui --self-test
```
Expected: All exit 0.

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/ui_static/index.html pianosheet/ui_static/style.css pianosheet/ui_static/app.js tools/pwa_builder/test_ipad_polish.js pianosheet/selftest_ui.py
git commit -m "feat(pwa): add Wake Lock, iPadOS safe-area/touch polish, and Safari audio speed fallback"
```

---

### Task 6: Pure-Python PWA Builder, Service Worker, Manifest & GitHub Actions Workflow

**Files:**
- Create: `tools/pwa_builder/manifest.webmanifest`
- Create: `tools/pwa_builder/sw_template.js`
- Create: `tools/pwa_builder/build_pwa.py`
- Create: `.github/workflows/deploy-pwa.yml`

**Interfaces:**
- Consumes: `pianosheet/ui_static/*` (including `vendor/fflate.min.js`, `storage_adapter.js`, `opensheetmusicdisplay.min.js`).
- Produces:
  - `dist/pwa/` containing pure static PWA shell (~2 MB, zero audio/model files): `index.html`, `style.css`, `app.js`, `lyrics_ui.js`, `piano_roll.js`, `storage_adapter.js`, `opensheetmusicdisplay.min.js`, `vendor/fflate.min.js`, `manifest.webmanifest`, `sw.js`, `icons/icon-{180,192,512}.png`.
  - `build_pwa.py` CLI: `--out-dir` (default `dist/pwa`), `--verify`, `--self-test`.
  - `.github/workflows/deploy-pwa.yml`: GitHub Pages deploy on `main` push & `workflow_dispatch`.

- [ ] **Step 1: Create `manifest.webmanifest`, `sw_template.js`, `build_pwa.py`, and `deploy-pwa.yml`**

- `manifest.webmanifest`: `name: "PianoStudio"`, `short_name: "PianoStudio"`, `display: "standalone"`, `start_url: "./"`, `scope: "./"`, `background_color: "#0f172a"`, `theme_color: "#0f172a"`, icons `192x192` & `512x512` (relative `./icons/...`).
- `sw_template.js`: placeholders `__CACHE_NAME__` and `__PRECACHE_URLS__`; `install` precaches all listed relative URLs (incl. `"./"` and `"./index.html"`, **excluding `"./sw.js"`**); `activate` deletes older `pianostudio-pwa-*` caches; `fetch` serves Cache-First for same-origin GET requests (skipping `blob:` / `data:` / non-GET), and when `event.request.mode === "navigate"` misses cache, falls back to `caches.match("./index.html")`; `message` listens for `{type: "SKIP_WAITING"}`.
- `build_pwa.py`:
  - Self-contained Pillow piano-key PNG icon generator (`180/192/512` px — does NOT import from `tools/windows_pkg/`).
  - Rewrites all `/static/` URLs in `index.html` to `./` and injects: `window.PIANOSTUDIO_OFFLINE_PWA = true;`, `manifest.webmanifest` link, `<link rel="icon" type="image/png" href="./icons/icon-192.png" />` (prevents Chromium `/favicon.ico` 404), `apple-touch-icon`, `apple-mobile-web-app-capable`, `apple-mobile-web-app-status-bar-style`, and SW registration snippet `navigator.serviceWorker.register("./sw.js", { scope: "./" })` displaying non-intrusive zh-TW banner `"發現新版本，點此更新"` when an updated worker reaches `installed`.
  - Computes SHA-256 over all sorted output files **excluding `sw.js`** → 8-char `build_hash` → writes `sw.js` with `pianostudio-pwa-<build_hash>` and exact sorted `./...` precache list (explicitly including `"./"` and **excluding `sw.js`**).
  - `--verify`: scans **ALL `.html`, `.js`, `.css`, `.webmanifest` files** in `dist/pwa/` for forbidden `/static/` references; asserts all referenced relative assets exist, valid JSON manifest with `./` `start_url`/`scope`, `sw.js` precache list matches disk files 100% (plus `"./"`, excluding `sw.js`), and zero `.mp3`/`.wav`/`.ckpt`/`.pt`/`.zip` files in `dist/pwa/`.
  - `--self-test`: tests build + verify into a temp dir and confirms tamper check catches an injected `/static/` leak (including inside a `.js` file) or missing precache asset.
- `.github/workflows/deploy-pwa.yml`:
  - `permissions: { contents: read, pages: write, id-token: write }`
  - `environment: { name: github-pages, url: ${{ steps.deployment.outputs.page_url }} }`
  - `paths: ['pianosheet/ui_static/**', 'tools/pwa_builder/**', '.github/workflows/deploy-pwa.yml']`
  - Installs Pillow, runs `python tools/pwa_builder/build_pwa.py --out-dir dist/pwa --verify` (fails job on non-zero exit), then `actions/configure-pages@v5`, `actions/upload-pages-artifact@v3`, `actions/deploy-pages@v4`.

- [ ] **Step 2: Run `--self-test` and real `dist/pwa` build + verify**

Run:
```powershell
.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --self-test
.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --out-dir dist\pwa --verify
```
Expected: Both PASS (exit 0); print `dist/pwa` total size (~1.7–2.0 MB).

- [ ] **Step 3: Commit**

```powershell
git add tools/pwa_builder/manifest.webmanifest tools/pwa_builder/sw_template.js tools/pwa_builder/build_pwa.py .github/workflows/deploy-pwa.yml
git commit -m "feat(pwa): add pure-Python PWA builder, Cache-First SW, manifest, and GitHub Pages workflow"
```

---

### Task 7: End-to-End Subpath `/PianoStudio/` Offline Playwright Verification & Full Regression

**Files:**
- Create: `tools/pwa_builder/verify_pwa.py`

**Interfaces:**
- Consumes: `dist/pwa/` from Task 6, `export_song_pack()` from Task 1 (now zero-`werkzeug`, importable directly under `.venv-guide`), `.venv-guide\Scripts\python.exe` (Playwright + Edge already installed).
- Produces: `verify_pwa.py` exiting `0` iff all subpath offline Playwright checks pass.

- [ ] **Step 1: Implement `tools/pwa_builder/verify_pwa.py`**

1. Serve `dist/pwa/` mounted at **`http://127.0.0.1:<port>/PianoStudio/`** using Python stdlib `http.server` in a background thread (correct MIME types incl. `.webmanifest`, `.js`, `.css`).
2. Prepare a real `.pianosheet.zip`: if `results/v2-track-a/taeyang-nun-ko-ib` exists, export it into a temp dir via `export_song_pack()` (imports `pianosheet.song_pack` directly under `.venv-guide` with zero `werkzeug`); otherwise build a minimal valid temp song fixture and export it.
3. Verify WAV vs MP3 alignment concretely: decode source WAV and exported MP3 via `ffmpeg` PCM output (or `ffprobe`), asserting **duration delta `< 50 ms`** AND **first non-silent onset delta `< 50 ms`**.
4. Launch Playwright Edge (`channel="msedge"`) at iPad Landscape (`1024×768`) and Portrait (`768×1024`):
   - Assert zero `/api/*` requests and **zero HTTP 404 responses** on load (including no `/favicon.ico` 404).
   - Assert non-standalone iPad guidance banner `#pwa-install-banner` is visible.
   - Wait for Service Worker to register & control `/PianoStudio/`, then call `context.set_offline(True)` and `page.reload()` — assert app still loads offline!
   - Test corrupt ZIP rejection (upload bogus bytes via `#pack-file-input`, assert friendly zh-TW error shown and library stays empty).
   - Upload real `.pianosheet.zip` via `#pack-file-input` while offline — assert IndexedDB populated, song card rendered, OSMD renders `<svg>`, bundled variant switches cleanly, unbundled variant pill is disabled, KTV bilingual lyrics + score lyrics toggle cleanly (when song has lyrics), and deleting the song empties IndexedDB.
   - Verify no unhandled console errors or uncaught page errors (excluding expected offline font/external errors if any).

- [ ] **Step 2: Run full verification & regression suite (before committing)**

Run:
```powershell
node tools\pwa_builder\test_storage_adapter.js
node tools\pwa_builder\test_ipad_polish.js
.\.venv\Scripts\python.exe -m pianosheet.selftest_pack
.\.venv\Scripts\python.exe -m pianosheet.selftest_desktop
.\.venv\Scripts\python.exe -m pianosheet.track_b --self-test
.\.venv\Scripts\python.exe -m pianosheet.track_a --self-test
.\.venv\Scripts\python.exe -m pianosheet.selftest_simplify
.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics
.\.venv\Scripts\python.exe -m pianosheet.ui --self-test
.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --self-test
.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --out-dir dist\pwa --verify
.\.venv-guide\Scripts\python.exe tools\pwa_builder\verify_pwa.py
```
Expected: All 12 commands exit 0! Fix any failure and re-run before proceeding to Step 3.

- [ ] **Step 3: Commit `verify_pwa.py` (only after all checks pass)**

```powershell
git add tools/pwa_builder/verify_pwa.py
git commit -m "feat(pwa): add subpath /PianoStudio/ offline Playwright verification suite"
```

---

## Post-Merge Manual Step

- After merging and pushing to `main`, open GitHub repository **Settings → Pages** and set **Source** to **GitHub Actions** so `.github/workflows/deploy-pwa.yml` publishes `https://stringchiang.github.io/PianoStudio/`.

## Self-Review Checklist (Completed)

1. **Spec coverage**: Every requirement in `2026-12-26-ipad-offline-pwa-design.md` maps to a task — Zero-`werkzeug` `score_assets.py` + Schema v1 exporter + `-joint_stereo 0` + stems copy policy + complete fingerprint + mid-export mutation safety + lyrics revision invalidation test (Task 1), independent CPU `PackExportManager` behavioral contract + URL-quoted `download_url` + `/files/packs/` + `STATIC_ALLOWED_FILES` + orphan cleanup + `run_self_test()` registration (Task 2), unconditional vendored `fflate.min.js` + `PianoStorage` exact 1:1 parity + CommonJS exports + committed `test_storage_adapter.js` (Task 3), dual-mode UI wiring across all 4 score/PDF sites + `disposeStemBufferCache()` + zero `/api/*` in PWA + non-standalone banner (Task 4), Wake Lock + safe-area + touch splitter + Safari speed fallback + `test_ipad_polish.js` (Task 5), zero-Node `build_pwa.py` + favicon + SW `./` precache/navigate fallback excluding `sw.js` + all-text-file `--verify` + `configure-pages@v5` GitHub Actions deploy (Task 6), `/PianoStudio/` offline Playwright E2E + `< 50 ms` WAV vs MP3 duration/onset check + run-before-commit regression (Task 7).
2. **Step scan**: Each task specifies exact signatures, file names, CLI commands, and assertions without bloated implementation transcripts.
3. **Type consistency**: `SCHEMA_VERSION`, `TRACK_DIR_MAP`, `STATIC_ALLOWED_FILES`, `inject_lyrics_for_score`, `load_or_synthesize_sync_map`, `compute_pack_fingerprint`, `export_song_pack`, `pack_zip_path`, `pack_meta_path`, `PackExportManager`, `window.PianoStorage` methods, `disposeStemBufferCache`, `#import-pack-btn`, `#pack-file-input`, `#pwa-install-banner` match verbatim across Tasks 1–7.
4. **Review Focus**: All 5 high-risk failure modes (`blob:` query strings, Safari vs Home-Screen IndexedDB isolation, corrupt/zip-slip packs, Blob URL reuse/teardown, `/PianoStudio/` subpath) are explicitly pinned to tests.
5. **Proportion**: Concise, modular, zero scope creep (no Windows-to-Windows import, no backend changes beyond export/routes).
