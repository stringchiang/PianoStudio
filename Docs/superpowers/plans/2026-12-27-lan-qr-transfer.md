# PianoStudio 區網 QR Code 直傳 iPad 與智慧批次曲包 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 分 3 個可獨立驗收的里程碑實作 PC 曲庫搜尋與就地改歌名、選項 A 智慧預熱與 32-bit `ZIP_STORED` 多首合輯曲包、iPad 離線 PWA `File.slice()` 逐首零爆記憶體匯入，以及零依賴純 Python QR Code SVG 與單一區網 IP 唯讀快傳伺服器。

**Architecture:** 將 per-song 鎖（`get_song_op_lock`）、統一顯示標題解析（`resolve_song_display_title`）與安全 MusicXML 標題更新（`update_musicxml_titles`、`rename_song_metadata`）置於零 `werkzeug` 依賴的 `pianosheet/score_assets.py`；在 `pianosheet/song_pack.py` 新增選項 A 預熱展開（`resolve_prewarm_targets`）、共用預熱打包流程（`prewarm_and_pack_song`，接收 callable 以維持零 `werkzeug`）與標準 32-bit `ZIP_STORED` 合輯打包器（`build_song_bundle`）；在 `pianosheet/qr_svg.py` 實作純 Python ISO/IEC 18004 Byte Mode ECC-M Version 1–6 QR SVG 編碼器；在 `pianosheet/lan_share.py` 實作單一選定 IP 唯讀快傳伺服器（`SO_EXCLUSIVEADDRUSE`、`werkzeug.utils.send_file` 串流＋Range、`weakref.WeakSet` 單次 `atexit`、ready 後 30 分鐘 TTL＋`active_downloads` 保護）；前端維持 `pianosheet/ui_static/` 單一來源，於 `storage_adapter.js` 加入 32-bit EOCD/Central Directory 切片與序列多檔匯入。

**Tech Stack:** Python 3.11、Werkzeug 3.1（`werkzeug.utils.send_file`、`ThreadedWSGIServer`）、Vanilla JS（`fflate.min.js` MIT、IndexedDB、`File.slice()`）、Node.js（單元測試與語法檢查）、Playwright (Edge)。

**Spec:** [Docs/superpowers/specs/2026-12-27-lan-qr-transfer-design.md](../../specs/2026-12-27-lan-qr-transfer-design.md)

## Global Constraints

- 零新增第三方 Python (`pip`) 或 Node/npm 建置依賴，開發環境 `.venv` 與 Windows 免安裝包 `build_portable.py` 皆可直接運作。
- 主伺服器維持 `desktop.py` 固定綁定 `127.0.0.1`、`ui.py` 預設 `--host 127.0.0.1`；`/api/lan-share/*` 強制檢查 `remote_addr in {"127.0.0.1", "::1"}` 且 `Host` header 主機名屬於 `{"127.0.0.1", "localhost", "[::1]"}`，不符一律回 `403`。
- 區網快傳伺服器**只綁定選定之單一區網 IPv4**（不綁 `0.0.0.0`），預設埠 `7861`（可由環境變數 `PIANOSHEET_LAN_PORT` 覆寫），繼承 `ThreadedWSGIServer` 並覆寫 `allow_reuse_address = False` 且於 `win32` 設定 `socket.SO_EXCLUSIVEADDRUSE` 確保埠被佔用時退回隨機埠 `0`；測試一律注入 `bind_host="127.0.0.1"`，絕不觸發 Windows 防火牆彈窗。
- 大型曲包／合輯下載一律使用 `werkzeug.utils.send_file(..., as_attachment=True, download_name=..., conditional=True)` 串流與 HTTP `Range` 續傳，禁止 `path.read_bytes()` 或整段 `f.read(length)`。
- 多首合輯限制 `2..50` 首且總體積 `< 3.5 GiB`，採標準 32-bit ZIP（`allowZip64=False`），`bundle_manifest.json` 與 `packs/<song_id>.pianosheet.zip` 皆固定 `ZIP_STORED`（method 0）；單曲打包統一使用 `audio_bitrate="160k"` 並持有 `get_song_op_lock(song_id)`。
- iPad 端合輯匯入必須透過 `File.slice()` 只讀檔尾 EOCD（最多 65,557 bytes）與 Central Directory，依 `compressedSize`（驗證等於 `uncompressedSize`）逐首切出 `Blob` 解壓寫入 IndexedDB，絕不可對外層合輯檔呼叫整檔 `file.arrayBuffer()`；若偵測到 ZIP64 標記則回報友善錯誤請使用者分批傳送。
- QR Code 限定 ISO/IEC 18004 Byte Mode、ECC Level M、Version 1–6（最多 106 UTF-8 bytes，超過拋 `ValueError`），以 4 組參考 golden 矩陣納入 `selftest_lan.py` 逐位比對。
- 預熱降級依 `resolve_song_sources()` 檢查 `raw_transkun.mid` 是否存在（而非 `has_track_a`）；所有面向使用者文案採繁體中文（zh-TW），保留既有 `selftest_ui` / `selftest_pack` / `selftest_simplify` / `build_pwa.py` / `verify_pwa.py` 100% PASS。

## Review Focus

1. 改歌名時曲目帶有變體與已快取含歌詞 PDF → 變體 `.musicxml` 標題須保留 ` — <PROFILE_LABEL>`、`v2-lyrics/<id>/pdf_cache/*.pdf` 須清空、`sort_ts` 維持原曲庫排序位置且 `compute_pack_fingerprint` 改變（Task 1）。
2. 批次勾選混入純 Track B 曲目（無 `raw_transkun.mid`）→ 預熱器自動降級為 `solo_novice`／`solo_beginner` 不報錯中斷（Task 3）。
3. iPad 匯入多首 `ZIP_STORED` 合輯包且其中 1 首損毀 → 外層 `File.arrayBuffer()` 絕不可被呼叫、以 `compressedSize` 精準切片，且單首損毀不影響其餘歌曲成功寫入 IndexedDB（Task 4）。
4. DNS rebinding（惡意 `Host` header）或非 loopback 來源呼叫 `/api/lan-share/*` → 回 `403`；區網埠僅開放有效 `/s/<token>*`，錯誤或過期 Token 回繁中 `403`（Task 7）。
5. iPad 下載途中關閉 PC 彈窗、點停止分享、或 `7861` 埠已佔用 → 關閉彈窗不中斷傳輸（頂欄顯示 `📡 區網分享中`）；`stop(force=False)` 在 `active_downloads > 0` 回傳警告不砍連線；`SO_EXCLUSIVEADDRUSE` 使佔用埠確實 fallback 到隨機埠 `0`（Task 7、Task 8）。

---

## File Structure

- **Modify:** `pianosheet/score_assets.py` — 新增 `get_song_op_lock`、`resolve_song_display_title`、`update_musicxml_titles`、`rename_song_metadata`（零 `werkzeug`）。
- **Modify:** `pianosheet/simplify.py` — `resolve_song_sources()` 改呼叫 `resolve_song_display_title()`。
- **Modify:** `pianosheet/song_pack.py` — 新增 `MAX_BUNDLE_SONGS`、`MAX_BUNDLE_BYTES`、`BUNDLE_SCHEMA_VERSION`、`DEFAULT_PREWARM_OPTIONS`、`resolve_prewarm_targets`、`prewarm_and_pack_song`、`build_song_bundle`；標題統一呼叫 `resolve_song_display_title()`。
- **Create:** `pianosheet/qr_svg.py` — 純 Python ISO/IEC 18004 Byte Mode ECC-M Version 1–6 QR Code SVG 產生器。
- **Create:** `pianosheet/lan_share.py` — `detect_lan_ipv4s`、`_ExclusiveThreadedWSGIServer`、`LanShareManager`（單一選定 IP 綁定、Token、TTL、`active_downloads`、`weakref.WeakSet` 單次 `atexit`、iPad 下載頁 HTML/JSON/串流下載）。
- **Create:** `pianosheet/selftest_lan.py` — QR golden 矩陣測試＋區網伺服器安全／串流／TTL／`switch_ip`／清理自動化自測（全程 `bind_host="127.0.0.1"`）。
- **Modify:** `pianosheet/ui.py` — `PackExportManager.is_song_active`、`render_cached_lyrics_pdf`、`PATCH /api/songs/<song_id>`、`DELETE` 非阻塞鎖與 active 檢查、`_default_pipeline_runner()` 保留 `custom_title`/`sort_ts`、`GET /files/packs/<filename>` 改用 `send_file`、掛載 `/api/lan-share/*` 與 `app.close_lan_share`。
- **Modify:** `pianosheet/desktop.py` — `finally:` 呼叫 `app.close_lan_share()`（若存在）。
- **Modify:** `pianosheet/ui_static/storage_adapter.js` — 新增 `parseEocd32`、`parseCentralDirectory32`、`parseLocalHeaderDataOffset`、`inspectPackZip`、`importSongPacks`；`importSongPack` 保留相容並委派合輯包。
- **Modify:** `pianosheet/ui_static/index.html`、`style.css`、`app.js` — `#pack-file-input` 加 `multiple`；曲庫搜尋框、摘要標籤、多選核取方塊與改名彈窗；頂欄 `#lan-share-pill`；`#lan-share-modal` QR 傳送彈窗。
- **Modify:** `pianosheet/selftest_ui.py`、`pianosheet/selftest_pack.py`、`tools/pwa_builder/test_storage_adapter.js`、`tools/pwa_builder/verify_pwa.py` — 新增對應單元測試與 Playwright 離線多首合輯驗證。

---

## 里程碑 1：曲庫搜尋、摘要標籤與就地改歌名

### Task 1: Shared Per-Song Lock, Unified Title Resolution & `PATCH /api/songs/<song_id>` Backend

**Files:**
- Modify: `pianosheet/score_assets.py`
- Modify: `pianosheet/simplify.py:564-578`
- Modify: `pianosheet/song_pack.py:296-308`
- Modify: `pianosheet/ui.py:424-560`, `562-625`, `1132-1210`, `1424-1445`
- Modify: `pianosheet/selftest_ui.py`
- Modify: `pianosheet/selftest_pack.py`

**Interfaces:**
- Consumes: 既有 `pianosheet/score_assets.py` `_is_valid_segment`、`TRACK_DIR_MAP`；既有 `pianosheet/simplify.py` `PROFILE_LABELS`。
- Produces:
  - `get_song_op_lock(song_id: str) -> threading.Lock`（`pianosheet/score_assets.py`）
  - `resolve_song_display_title(song_id: str, ta_rep: dict | None, tb_rep: dict | None) -> str`（`pianosheet/score_assets.py`）
  - `update_musicxml_titles(xml_path: Path, new_title: str) -> bool`（`pianosheet/score_assets.py`）
  - `rename_song_metadata(song_id: str, new_title: str, results_root: Path, *, profile_labels: dict[str, str] | None = None) -> str`（`pianosheet/score_assets.py`）
  - `PackExportManager.is_song_active(self, song_id: str) -> bool`（`pianosheet/ui.py`）
  - HTTP `PATCH /api/songs/<song_id>`，body `{"title": str}`，回應 `200 {"song_id": str, "title": str}`、`400`、`404`、`409`。

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_ui.py` and `pianosheet/selftest_pack.py`**

在 `pianosheet/selftest_ui.py` 新增 `_test_18_song_rename_lock_and_sort_stability()` 並註冊至 `run_self_test()`：
```python
def _test_18_song_rename_lock_and_sort_stability() -> str:
    # 1. 建立 song_older (Track A+B + 1 個 accomp_novice__original__f1 變體 + v2-lyrics/pdf_cache/a_piano_r1_l1.pdf) 與 song_newer (較新 mtime)
    # 2. 驗證 PATCH 空白/控制字元 -> 400；不存在 song_id -> 404
    # 3. 驗證 PATCH 改名 song_older 為 "安靜 (周杰倫)" -> 200 {"song_id": "song_older", "title": "安靜 (周杰倫)"}
    # 4. 斷言 GET /api/songs 排序仍為 [song_newer, song_older]（sort_ts 維持原位置）
    # 5. 斷言 Track A/B .musicxml <work-title>/<movement-title> == "安靜 (周杰倫)"
    # 6. 斷言變體 .musicxml <work-title>/<movement-title> == "安靜 (周杰倫) — Easy Accomp (Novice)"
    # 7. 斷言 v2-lyrics/song_older/pdf_cache/ 內 *.pdf 已被清空
    # 8. 斷言持鎖 get_song_op_lock("song_older").acquire() 時 PATCH 與 DELETE 皆立即回 409
    # 9. 斷言純 Track A 預設 title="Song — Piano"（無 custom_title）由 GET /api/songs 回傳 "Song"
```
在 `pianosheet/selftest_pack.py` 新增 `test_rename_invalidates_pack_fingerprint`：呼叫 `compute_pack_fingerprint()` → `rename_song_metadata()` → 再呼叫 `compute_pack_fingerprint()`，斷言兩次指紋不同。

- [ ] **Step 2: Run tests to verify failure**

Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test; .\.venv\Scripts\python.exe -m pianosheet.selftest_pack`
Expected: FAIL（`PATCH /api/songs/...` 回 404/405 或 `rename_song_metadata` 未定義）。

- [ ] **Step 3: Implement shared helpers in `score_assets.py` and wire `simplify.py`, `song_pack.py`, `ui.py`**

1. 在 `pianosheet/score_assets.py` 實作：
   - `get_song_op_lock(song_id: str) -> threading.Lock`：模組級 `_song_locks_guard = threading.Lock()` + `_song_locks: dict[str, threading.Lock]`。
   - `resolve_song_display_title(song_id: str, ta_rep: dict | None, tb_rep: dict | None) -> str`：
     - 任一 `report.json` 有 `"custom_title": True` → 取該 `title`（兩者皆有則比較 `"title_updated_at"` ISO 字串取較新者）。
     - 否則若 `tb_rep` 有非空 `"title"` → 取 `tb_rep["title"]`。
     - 否則若 `ta_rep` 有非空 `"title"` → 剝除尾端 `" — Piano"` 後回傳。
     - 否則回傳 `song_id`。
   - `update_musicxml_titles(xml_path: Path, new_title: str) -> bool`：以 `xml.sax.saxutils.escape(new_title)` 透過 regex 替換 `<work-title>...</work-title>` 與 `<movement-title>...</movement-title>` 文字，保留原 XML 宣告與 `<!DOCTYPE>`，以同目錄 `.tmp` + `os.replace` 原子寫入。
   - `rename_song_metadata(song_id: str, new_title: str, results_root: Path, *, profile_labels: dict[str, str] | None = None) -> str`：
     - 清除首尾空白與 `[\x00-\x1f\x7f]`，驗證 `1 <= len(clean) <= 120`（否則拋 `ValueError`）。
     - 對存在的 Track A/B `report.json`：若缺 `"sort_ts"` 則先寫入改名前 `stat().st_mtime`；寫入 `"title": clean`、`"custom_title": True`、`"title_updated_at": now_iso`，原子 `os.replace`。
     - 對存在的 `v2-variants/<song_id>/<vkey>/report.json`：依 `profile_labels.get(profile, profile)` 寫入 `f"{clean} — {label}"` 與 `"custom_title": True`。
     - 更新 Track A/B `.musicxml` 為 `clean`，變體 `.musicxml` 為 `f"{clean} — {label}"`。
     - 刪除 `v2-lyrics/<song_id>/pdf_cache/*.pdf`（不存在則略過）。
2. 在 `pianosheet/simplify.py` 的 `resolve_song_sources()` 改用 `resolve_song_display_title()`；在 `pianosheet/song_pack.py` 的 `export_song_pack()` 改用 `resolve_song_display_title()`（且持有 `get_song_op_lock(song_id)`？注意：呼叫端 `PackExportManager` 與 `prewarm_and_pack_song` 持鎖時，若 `export_song_pack` 本身再用非可重入 `Lock` 會死鎖，因此統一用 `threading.RLock` 或明確規定由呼叫端持鎖；**採用 `threading.RLock()`** 作為 `get_song_op_lock` 的實際回傳型別，註明於 docstring）。
3. 在 `pianosheet/ui.py`：
   - `scan_songs()` 使用 `resolve_song_display_title()` 與 `rep.get("sort_ts") or mtime` 作為 `updated_ts`。
   - `PackExportManager` 新增 `is_song_active(self, song_id: str) -> bool`，並在 `_loop` 內持有 `get_song_op_lock(song_id)` 執行 `self._exporter(...)`。
   - `_default_pipeline_runner()` 在 `force=True` 且使用者未提供新 `title` 時，若既有 `report.json` 有 `"custom_title": True`，重轉前先備份 `custom_title`、`title`、`title_updated_at`、`sort_ts`，完成後寫回 `report.json`。
   - `DELETE /api/songs/<song_id>` 檢查 `jobs.is_song_active(song_id)` 與 `pack_jobs.is_song_active(song_id)`（Task 7 再補上 `lan_manager.is_song_active(song_id)`），並以 `lock.acquire(blocking=False)` 持有至刪除結束（失敗回 `409`）。
   - 新增 `PATCH /api/songs/<song_id>`，同樣檢查 active 並以 `lock.acquire(blocking=False)` 呼叫 `rename_song_metadata(..., profile_labels=PROFILE_LABELS)`。

- [ ] **Step 4: Run tests to verify pass**

Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test; .\.venv\Scripts\python.exe -m pianosheet.selftest_pack`
Expected: 全數 PASS（含 `_test_18_song_rename_lock_and_sort_stability` 與 `test_rename_invalidates_pack_fingerprint`）。

- [ ] **Step 5: Commit**

```bash
git add pianosheet/score_assets.py pianosheet/simplify.py pianosheet/song_pack.py pianosheet/ui.py pianosheet/selftest_ui.py pianosheet/selftest_pack.py
git commit -m "feat(library): add per-song RLock, unified title resolution, and PATCH rename endpoint"
```

---

### Task 2: Library Search, `Key · BPM · 歌詞` Metadata Cards, Multi-Select & Inline Rename UI

**Files:**
- Modify: `pianosheet/ui_static/index.html:43-55`, `385-405`
- Modify: `pianosheet/ui_static/style.css`（`.song-grid`, `.song-card`, `.library-toolbar`, `.chip-meta`, `.tag-l`, `.rename-song-btn`）
- Modify: `pianosheet/ui_static/app.js`（曲庫搜尋、多選 `selectedSongIds`、卡片渲染與改名彈窗）
- Modify: `pianosheet/selftest_ui.py`

**Interfaces:**
- Consumes: `GET /api/songs`（`title`, `key`, `meter`, `bpm`, `has_lyrics`, `lyrics_revision`）；`PATCH /api/songs/<song_id>`。
- Produces:
  - `#library-search-input`（PC 與 iPad PWA 共用）
  - `#library-select-all-btn`、`#library-qr-share-btn`、`#library-sel-count`（`.server-only`）
  - `.song-sel-check`、`.chip-meta`、`.tag-l`、`.rename-song-btn`
  - `#rename-modal`、`#rename-input`、`#rename-cancel-btn`、`#rename-confirm-btn`
  - `getSelectedSongIdsForShare() -> string[]`（供 Task 8 QR 彈窗讀取：有勾選回傳勾選清單，否則回傳 `[activeSongId]`）。

- [ ] **Step 1: Write failing test `_test_19_library_search_and_rename_ui_markers` in `pianosheet/selftest_ui.py`**

斷言 `GET /` 包含 `library-search-input`、`library-select-all-btn`、`library-qr-share-btn`、`library-sel-count`、`rename-modal`、`rename-input`；`GET /static/app.js` 包含 `/api/songs/`、`PATCH`、`song-sel-check`、`chip-meta`、`tag-l`。

- [ ] **Step 2: Run test to verify failure**

Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
Expected: FAIL（缺少 `#library-search-input` 等 DOM 標記）。

- [ ] **Step 3: Implement library toolbar, enhanced song cards, and rename modal**

1. `index.html`：在 `#drawer-library` 的 `.drawer-head` 下方加入 `.library-toolbar`（含 `#library-search-input` 與 `.server-only` 的 `#library-select-all-btn`、`#library-qr-share-btn`）；新增 `#rename-modal`（比照 `#delete-modal`）。
2. `app.js`：
   - 新增 `libraryQuery = ""` 與 `selectedSongIds = new Set()`。
   - `getFilteredSongs()` 比對 `title`、`song_id`、`track_a?.key`、`track_b?.key`、`track_a?.bpm`、`track_b?.bpm`（case-insensitive）。
   - 卡片顯示 `primaryInfo`（優先 `track_b` 再 `track_a`）的 `${key} · ${meter} · ♩=${bpm}` 與 `has_lyrics` 的 `歌詞 v${lyrics_revision || 1}`。
   - 核取方塊與 `✏️` 按鈕皆 `e.stopPropagation()` 不觸發切歌；`#rename-modal` 支援 Enter 送出、Esc 關閉，成功後呼叫 `PATCH /api/songs/<id>` → `loadSongs()`（若改的是當前曲，同步更新 `#view-title` 並設 `currentXmlKey = ""` 重載 OSMD 顯示新標題）。
3. `style.css`：補上 `.library-toolbar`、`.chip-meta`、`.tag-l`、`.song-card-actions`、`.rename-song-btn` 與 `pointer: coarse` 下 ≥44px 觸控熱區。

- [ ] **Step 4: Run syntax check and UI self-test**

Run: `node --check pianosheet/ui_static/app.js; .\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
Expected: 零語法錯誤，且 `selftest_ui` 全數 PASS。

- [ ] **Step 5: Commit**

```bash
git add pianosheet/ui_static/index.html pianosheet/ui_static/style.css pianosheet/ui_static/app.js pianosheet/selftest_ui.py
git commit -m "feat(ui): add library search, Key/BPM/lyrics cards, multi-select, and rename modal"
```

---

## 里程碑 2：選項 A 智慧預熱、32-bit `ZIP_STORED` 合輯曲包與 iPad `File.slice()` 匯入

### Task 3: Shared Lyrics PDF Helper, Option A Pre-Warmer & 32-bit `ZIP_STORED` Bundle Builder

**Files:**
- Modify: `pianosheet/song_pack.py`
- Modify: `pianosheet/ui.py`（抽出 `render_cached_lyrics_pdf`，`JobManager._loop` 的 `lyrics_pdf` 分支共用之）
- Modify: `pianosheet/selftest_pack.py`

**Interfaces:**
- Consumes: `pianosheet/score_assets.py`（`get_song_op_lock`, `resolve_song_display_title`, `_is_valid_segment`）；`pianosheet/simplify.py`（`resolve_song_sources`, `make_variant_key`）。
- Produces:
  - `BUNDLE_SCHEMA_VERSION = 1`、`MAX_BUNDLE_SONGS = 50`、`MAX_BUNDLE_BYTES = int(3.5 * 1024 * 1024 * 1024)`、`DEFAULT_PREWARM_OPTIONS`（`pianosheet/song_pack.py`）
  - `normalize_prewarm_options(raw: dict | None) -> dict[str, bool]`（`pianosheet/song_pack.py`）
  - `resolve_prewarm_targets(song_id: str, results_root: Path, options: dict | None = None) -> list[tuple[str, str, bool]]`（`pianosheet/song_pack.py`）
  - `prewarm_and_pack_song(song_id: str, results_root: Path, options: dict | None = None, *, run_variant_fn: Callable | None = None, render_lyrics_pdf_fn: Callable | None = None, pack_exporter: Callable | None = None, variant_lock: threading.Lock | None = None, audio_bitrate: str = "160k", log_cb: Callable[[str], None] | None = None) -> dict`（`pianosheet/song_pack.py`）
  - `build_song_bundle(song_entries: list[dict], out_zip_path: Path, *, max_songs: int = MAX_BUNDLE_SONGS, max_bytes: int = MAX_BUNDLE_BYTES) -> dict`（`pianosheet/song_pack.py`；每筆 `song_entries` 含 `{"song_id", "title", "zip_path"}`）
  - `render_cached_lyrics_pdf(song_id: str, target: str, variant_key: str | None, results_root: Path, *, lyrics_data: dict | None = None, pdf_renderer: Callable | None = None) -> Path`（`pianosheet/ui.py`）。

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_pack.py`**

新增 4 個測試方法：
1. `test_resolve_prewarm_targets_dual_and_track_b_fallback`：
   - 有 `raw_transkun.mid` + 預設選項 → 回傳 `[("accomp_novice", "original", True), ("accomp_beginner", "original", True)]`；加 `white_key=True` → 額外包含 `("original", "c_am", False)`、`("accomp_novice", "c_am", True)`、`("accomp_beginner", "c_am", True)`。
   - **無 `raw_transkun.mid`（即使 `v2-track-a/<id>/report.json` 存在）** + 有 `ss2/` + 預設選項（`accomp_novice=True, accomp_beginner=True, solo_simplified=False`）→ 自動降級為 `[("solo_novice", "original", True), ("solo_beginner", "original", True)]`。
2. `test_prewarm_and_pack_song_calls_variant_and_lyrics_pdf`：以 fake `run_variant_fn` 與 fake `render_lyrics_pdf_fn` 驗證預設會補算缺漏變體與缺漏含歌詞 PDF，並產生有效 `.pianosheet.zip`。
3. `test_build_song_bundle_zip_stored_32bit`：以 2 首單曲包建立合輯，斷言 `bundle_manifest.json` 與 `packs/*.pianosheet.zip` 的 `ZipInfo.compress_type == zipfile.ZIP_STORED`、`bundle_schema_version == 1`、`kind == "pianosheet_bundle"`、`song_count == 2`，且 `size_bytes` 與內層 ZIP 大小完全一致。
4. `test_build_song_bundle_limits`：傳入 `51` 首或 `max_bytes` 小於總和 → 拋出 `PianoSheetError`。

- [ ] **Step 2: Run tests to verify failure**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_pack`
Expected: FAIL（`ImportError: cannot import name 'resolve_prewarm_targets'`）。

- [ ] **Step 3: Implement pre-warm helpers, bundle builder, and shared lyrics PDF renderer**

1. `pianosheet/song_pack.py`：實作上述常數與函式。`build_song_bundle` 使用 `zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_STORED, allowZip64=False)` 並於寫入前加總檔案大小檢查 `< max_bytes`，最後 `os.replace(tmp_path, out_zip_path)`。`prewarm_and_pack_song` 持有 `get_song_op_lock(song_id)`，依序補算缺漏變體（在 `variant_lock` 內呼叫 `run_variant_fn`）、補算缺漏的 `pdf_cache/<prefix>_r<rev>_l1.pdf`（當 `options["lyrics_pdf"]` 為真且有 `lyrics.json`），最後以 `audio_bitrate="160k"` 呼叫 `pack_exporter`（預設 `export_song_pack`）。
2. `pianosheet/ui.py`：抽出 `render_cached_lyrics_pdf(...)`，讓 `JobManager._loop` 的 `lyrics_pdf` 分支改呼叫它，避免重複邏輯。

- [ ] **Step 4: Run tests to verify pass**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_pack; .\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
Expected: 全數 PASS。

- [ ] **Step 5: Commit**

```bash
git add pianosheet/song_pack.py pianosheet/ui.py pianosheet/selftest_pack.py
git commit -m "feat(pack): add Option A pre-warmer, shared lyrics PDF helper, and 32-bit ZIP_STORED bundle builder"
```

---

### Task 4: iPad Offline PWA `File.slice()` 32-bit ZIP Bundle & Multi-File Importer

**Files:**
- Modify: `pianosheet/ui_static/storage_adapter.js`
- Modify: `pianosheet/ui_static/index.html:30`
- Modify: `pianosheet/ui_static/app.js`（`packFileInput` listener 與 `handlePackFileImport`）
- Modify: `tools/pwa_builder/test_storage_adapter.js`

**Interfaces:**
- Consumes: `bundle_manifest.json`（Task 3 Schema）；既有 `importSongPack` / `validateManifest` / `IndexedDB` 寫入邏輯。
- Produces（掛載於 `window.PianoStorage` 並於 CommonJS `module.exports` 匯出純函式供 Node 測試）:
  - `parseEocd32(tailBytes, fileSize) -> { entryCount, cdSize, cdOffset }`（若見 `0xFFFFFFFF` / `0xFFFF` ZIP64 標記則拋錯：「此合輯檔超過單檔上限，請在電腦端分批傳送。」）
  - `parseCentralDirectory32(cdBytes, expectedEntries) -> Array<{ name, method, compressedSize, uncompressedSize, localHeaderOffset }>`
  - `parseLocalHeaderDataOffset(lhBytes, localHeaderOffset) -> number`（驗證簽章 `0x04034b50`，回傳 `localHeaderOffset + 30 + fnLen + extraLen`）
  - `inspectPackZip(blob) -> Promise<{ kind: "single" } | { kind: "bundle", manifest, entries }>`
  - `importSongPacks(fileList, opts) -> Promise<{ imported: Array, failed: Array<{ name, error }>, cancelled: boolean }>`
  - `importSongPack(file, opts)` 維持既有單曲回傳格式；若傳入合輯檔則自動委派至 `importSongPacks([file], opts)`。

- [ ] **Step 1: Write failing tests in `tools/pwa_builder/test_storage_adapter.js`**

新增測試案例：
1. `parseEocd32` / `parseCentralDirectory32` / `parseLocalHeaderDataOffset` 針對真實記憶體建構的 32-bit `ZIP_STORED` 合輯 `Buffer`（含 UTF-8 檔名與 extra field）解析正確。
2. **ZIP64 友善錯誤測試**：將 EOCD `cdSize` 設為 `0xFFFFFFFF` → `parseEocd32` 拋出含「超過單檔上限」或「分批」的錯誤。
3. **Anti-OOM Teeth Test**：建立一個 2 首有效曲包組成的 `ZIP_STORED` 合輯 `Blob`，覆寫外層 `outerBlob.arrayBuffer = () => { throw new Error("OOM: outer arrayBuffer must never be called"); }`，呼叫 `inspectPackZip(outerBlob)` 與依 `slice()` 展開內層子曲包，斷言成功解析兩首且外層 `arrayBuffer` 呼叫次數為 `0`，每首以 `compressedSize`（驗證 `=== uncompressedSize`）切片。
4. **單首損毀容錯測試**：3 首合輯中第 2 首損毀，以 fake IndexedDB 驗證 `importSongPacks` 完成後 `imported.length === 2` 且 `failed.length === 1`。

- [ ] **Step 2: Run Node test to verify failure**

Run: `node tools/pwa_builder/test_storage_adapter.js`
Expected: FAIL（`inspectPackZip` / `parseEocd32` 未定義）。

- [ ] **Step 3: Implement 32-bit ZIP slicing in `storage_adapter.js` and wire `index.html` / `app.js`**

1. `storage_adapter.js`：
   - 檔尾只切 `blob.slice(Math.max(0, blob.size - 65557))`，由後往前找 `0x06054b50`。
   - `bundle_manifest.json` 須 `method === 0`，直接 `slice` 讀取並驗證 `kind === "pianosheet_bundle"`、`bundle_schema_version === 1`。
   - 合輯內每首 `packs/*.pianosheet.zip` 驗證 `method === 0` 且 `compressedSize === uncompressedSize`，以 `compressedSize` 切出子 `Blob`。
   - `importSongPacks(fileList, opts)` 先查詢既有 `STORE_SONGS` ID 集合；重複 `K >= 2` 首只呼叫一次 `onConfirmBatchOverwrite(titles)`；序列 `for ... await` 逐首解壓寫入並回報進度 `"正在匯入 (i/N)：title…"`。
2. `index.html`：`<input id="pack-file-input" type="file" accept=".zip,.pianosheet,application/zip,application/octet-stream" multiple hidden />`。
3. `app.js`：更新 `packFileInput` listener 與 `handlePackFileImport(files)` 呼叫 `importSongPacks`，完成 Toast 顯示成功／失敗首數並提示「可於 iPad『檔案 → 下載項目』刪除原壓縮檔釋放空間」。

- [ ] **Step 4: Run Node tests and syntax check**

Run: `node tools/pwa_builder/test_storage_adapter.js; node tools/pwa_builder/test_ipad_polish.js; node --check pianosheet/ui_static/storage_adapter.js; node --check pianosheet/ui_static/app.js`
Expected: 全數 PASS，零錯誤。

- [ ] **Step 5: Commit**

```bash
git add pianosheet/ui_static/storage_adapter.js pianosheet/ui_static/index.html pianosheet/ui_static/app.js tools/pwa_builder/test_storage_adapter.js
git commit -m "feat(pwa): support multi-file and File.slice() 32-bit ZIP_STORED bundle import"
```

---

### Task 5: Offline Playwright Bundle Import & Library Search Verification

**Files:**
- Modify: `tools/pwa_builder/verify_pwa.py`

**Interfaces:**
- Consumes: `pianosheet/song_pack.py` `build_song_bundle`、`tools/pwa_builder/build_pwa.py` 建置產物 `dist/pwa/`。
- Produces: 端對端離線 `/PianoStudio/` Playwright 驗證覆蓋 2 首合輯匯入、曲庫搜尋 `#library-search-input`、`Key · BPM` 顯示、清空 IDB。

- [ ] **Step 1: Extend `verify_pwa.py` with 2-song bundle import + library search check**

新增 `_prepare_two_song_bundle(tmp_dir, zip_path)`（複製或建立第二首最小曲包並呼叫 `build_song_bundle` 打包 2 首合輯包），在離線 `/PianoStudio/` 視窗匯入後斷言：
1. IDB `songs === 2`；
2. `#library-search-input` 輸入第 2 首關鍵字後 `.song-card` 篩選為 `1` 張，清空恢復 `2` 張；
3. 卡片內可見 `.chip-meta` 文字；
4. 逐首刪除後 IDB `songs === 0 && assets === 0`，零 console error、零 `/api/*` 請求。

- [ ] **Step 2: Build PWA and run Playwright verification**

Run: `.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --verify; .\.venv\Scripts\python.exe tools\pwa_builder\verify_pwa.py`
Expected: `ALL SUBPATH OFFLINE PWA CHECKS PASSED`。

- [ ] **Step 3: Commit**

```bash
git add tools/pwa_builder/verify_pwa.py
git commit -m "test(pwa): verify offline 2-song bundle import and library search in Playwright"
```

---

## 里程碑 3：純 Python QR Code SVG 與獨立唯讀區網快傳伺服器

### Task 6: Pure-Python Zero-Dependency QR Code SVG Generator (`pianosheet/qr_svg.py`)

**Files:**
- Create: `pianosheet/qr_svg.py`
- Create: `pianosheet/selftest_lan.py`（本任務先建立 QR 測試與 golden 矩陣，Task 7 補齊區網伺服器測試）

**Interfaces:**
- Consumes: 僅 Python 標準函式庫。
- Produces:
  - `MAX_QR_UTF8_BYTES = 106`
  - `encode_qr_matrix(text: str) -> list[list[bool]]`（ISO/IEC 18004 Byte Mode, ECC-M, Versions 1–6；GF(256) `0x11D`；Version 5-M / 6-M 雙區塊 RS 交錯；8-mask 懲罰評選；15-bit BCH(15,5) format bits；超過 106 UTF-8 bytes 拋 `ValueError`）
  - `render_qr_svg(text: str, *, quiet_zone: int = 4, dark_color: str = "#0f172a", light_color: str = "#ffffff") -> str`。

- [ ] **Step 1: Write failing QR tests + 4 golden fixtures in `pianosheet/selftest_lan.py`**

在 `pianosheet/selftest_lan.py` 加入 4 組由標準 ISO/IEC 18004 參考實作產生的 golden bit-matrix fixture（存為緊湊十六進位／字串）：
1. Version 1-M（`"HI"`，21×21）
2. Version 3-M（`"http://192.168.1.88:7861/s/abc123"`, 29×29）
3. Version 4-M（典型區網網址 52 bytes，33×33）
4. Version 6-M（含 2 區塊 RS 交錯的 100-byte URL，41×41）
外加斷言：`""` 拋 `ValueError`、`"a" * 106` 成功回傳 41×41、`"a" * 107` 拋 `ValueError`、`render_qr_svg()` 輸出合法 SVG 含 `viewBox`、`shape-rendering="crispEdges"` 與單一合併 `<path>`。

- [ ] **Step 2: Run test to verify failure**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_lan`
Expected: FAIL（`ModuleNotFoundError: No module named 'pianosheet.qr_svg'`）。

- [ ] **Step 3: Implement `pianosheet/qr_svg.py`**

實作完整 ISO/IEC 18004 Byte Mode ECC-M Versions 1–6（容量表：`1→14, 2→26, 3→42, 4→62, 5→84, 6→106`；RS 區塊與糾錯字數表：`1→(1,16,10)`, `2→(1,28,16)`, `3→(1,44,26)`, `4→(2,32,18)` → 注意核對 ISO 18004 Table 9：V4-M 為 2 區塊 × (32 data, 18 ecc)、V5-M 為 2 區塊 × (43 data, 24 ecc)、V6-M 為 4 區塊 × (27 data, 16 ecc)！實作時依 ISO/IEC 18004 Table 9 逐項校驗，並以 golden 矩陣逐位驗證）。

- [ ] **Step 4: Run test to verify pass**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_lan`
Expected: 4 組 golden 矩陣逐位完全相符，全部 QR 測試 PASS。

- [ ] **Step 5: Commit**

```bash
git add pianosheet/qr_svg.py pianosheet/selftest_lan.py
git commit -m "feat(qr): add zero-dependency ISO 18004 Byte Mode ECC-M V1-V6 QR SVG encoder"
```

---

### Task 7: Read-Only Single-IP LAN Transfer Server (`pianosheet/lan_share.py`) & `ui.py` / `desktop.py` Integration

**Files:**
- Create: `pianosheet/lan_share.py`
- Modify: `pianosheet/ui.py`（`_is_trusted_local_control`、`/api/lan-share/*`、`GET /files/packs/<filename>` 改用 `send_file`、`DELETE`/`PATCH` 檢查 `lan_manager.is_song_active`、`app.close_lan_share`、`finally:` 呼叫）
- Modify: `pianosheet/desktop.py:567-585`（`finally:` 呼叫 `app.close_lan_share()`）
- Modify: `pianosheet/selftest_lan.py`

**Interfaces:**
- Consumes: `pianosheet/qr_svg.py` (`render_qr_svg`)；`pianosheet/song_pack.py`（`prewarm_and_pack_song`, `build_song_bundle`, `normalize_prewarm_options`, `pack_zip_path`）；`pianosheet/score_assets.py`（`_is_valid_segment`, `get_song_op_lock`）。
- Produces:
  - `DEFAULT_LAN_PORT = 7861`、`DEFAULT_LAN_TTL_S = 1800.0`
  - `detect_lan_ipv4s() -> list[dict]`（每筆 `{"ip": str, "label": str, "is_virtual": bool}`）
  - `_ExclusiveThreadedWSGIServer(ThreadedWSGIServer)`（`allow_reuse_address = False`、`win32` 設 `socket.SO_EXCLUSIVEADDRUSE`）
  - `LanShareManager(results_root, *, run_variant_fn=None, render_lyrics_pdf_fn=None, pack_exporter=None, variant_lock=None, bind_host=None, default_port=DEFAULT_LAN_PORT, ttl_s=DEFAULT_LAN_TTL_S, ip_detector=None)`：
    - `start(song_ids: list[str], options: dict | None = None, selected_ip: str | None = None) -> dict`
    - `switch_ip(ip: str) -> dict`
    - `get_status() -> dict`
    - `get_download_info() -> tuple[Path, str] | None`
    - `stop(*, force: bool = False) -> dict`
    - `close() -> None`
    - `is_song_active(song_id: str) -> bool`
  - 主 WSGI 新增端點：`POST /api/lan-share/start`、`POST /api/lan-share/switch-ip`、`GET /api/lan-share/status`、`GET /api/lan-share/download`、`POST /api/lan-share/stop`
  - 唯讀區網端點：`/s/<token>`、`/s/<token>/status`、`/s/<token>/download`、`/s/<token>/song/<song_id>.pianosheet.zip`。

- [ ] **Step 1: Write failing LAN server tests in `pianosheet/selftest_lan.py`**

新增測試（全部注入 `bind_host="127.0.0.1"`，絕不綁定真實區網或跳防火牆）：
1. `test_detect_lan_ipv4s_ranking_and_filters`：驗證排除 `127.*`、`169.254.*`、`100.64.0.1`，並將 `192.168.56.1`、`172.17.0.1` 排於真實 `10.0.0.5` 與預設路由 `192.168.1.88` 之後。
2. `test_exclusive_port_fallback`：先佔用一個本機臨時埠，再以該埠作為 `default_port` 啟動 `LanShareManager`，斷言 `_ExclusiveThreadedWSGIServer` 可靠偵測衝突並退回隨機埠（`port != occupied_port`）。
3. `test_local_control_security_guards`：以 `Client(app, Response)` 驗證非 loopback `REMOTE_ADDR="192.168.1.50"` → `403`；`REMOTE_ADDR="127.0.0.1"` 但惡意 `HTTP_HOST="evil.example"` → `403`。
4. `test_lan_readonly_routes_token_range_and_cleanup`：
   - 錯誤 token → `403`（繁中訊息）；未知路由 `/api/songs` → `404`。
   - 有效 `/s/<token>/download` 帶 `Range: bytes=0-63` → `206` 且長度為 64、`Content-Range` 正確。
   - `/s/<token>` 回傳含兩步匯入教學與「下載項目」釋放空間提醒的 HTML。
   - `switch_ip` 在 `ready` 狀態切換不重跑預熱，且回傳新 `share_url` 與 `qr_svg`。
   - 呼叫 `stop()` 後舊 token 失效且 `_bundles/` 內暫存檔數歸零；模擬 `active_downloads == 1` 時 `stop(force=False)` 回傳 `stopped=False` 與警告，不提前關閉。
5. `test_ttl_starts_at_ready_and_defers_while_downloading`：驗證預熱中 `expires_at is None`；進入 `ready` 後才設 `expires_at`；下載進行中即使超過 TTL 也不過期。

- [ ] **Step 2: Run test to verify failure**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_lan`
Expected: FAIL（`ModuleNotFoundError: No module named 'pianosheet.lan_share'`）。

- [ ] **Step 3: Implement `pianosheet/lan_share.py` and wire `ui.py` and `desktop.py`**

1. `pianosheet/lan_share.py`：實作上述函式與類別。使用模組級 `_ACTIVE_MANAGERS: weakref.WeakSet[LanShareManager]` 與只註冊一次的 `atexit.register(_cleanup_all_managers)`。下載回應使用 `werkzeug.utils.send_file(path, req.environ, as_attachment=True, download_name=name, conditional=True)` 並以 `resp.call_on_close(dec_active)` 管理 `active_downloads`。
2. `pianosheet/ui.py`：
   - 實作 `_is_trusted_local_control(req) -> bool`。
   - 將 `GET /files/packs/<filename>` 改為 `werkzeug.utils.send_file(..., as_attachment=True, conditional=True)`。
   - 掛載 5 個 `/api/lan-share/*` 端點與 `app.close_lan_share = lan_manager.close`。
   - `DELETE`/`PATCH` 同步檢查 `lan_manager.is_song_active(song_id)`。
   - `main()` 的 `finally:` 呼叫 `app.close_lan_share()`。
3. `pianosheet/desktop.py`：`finally:` 區塊呼叫 `if hasattr(app, "close_lan_share"): app.close_lan_share()`（以 `try/except Exception` 保護）。

- [ ] **Step 4: Run tests to verify pass**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_lan; .\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
Expected: 全數 PASS，且無任何防火牆彈窗。

- [ ] **Step 5: Commit**

```bash
git add pianosheet/lan_share.py pianosheet/ui.py pianosheet/desktop.py pianosheet/selftest_lan.py
git commit -m "feat(lan): add single-IP read-only LAN QR transfer server with send_file Range streaming"
```

---

### Task 8: PC QR Share Modal, Topbar `📡 區網分享中` Pill & Download Menu Integration

**Files:**
- Modify: `pianosheet/ui_static/index.html`
- Modify: `pianosheet/ui_static/style.css`
- Modify: `pianosheet/ui_static/app.js`
- Modify: `pianosheet/selftest_ui.py`

**Interfaces:**
- Consumes: Task 2 `getSelectedSongIdsForShare()`；Task 7 `/api/lan-share/*` 端點。
- Produces:
  - `#lan-share-pill`（頂欄 `.server-only`，狀態為 `preparing`/`ready` 且彈窗關閉時顯示，點擊重新開啟彈窗）
  - `#lan-share-modal`、`#lan-opt-accomp-novice`、`#lan-opt-accomp-beginner`、`#lan-opt-solo`、`#lan-opt-white-key`、`#lan-opt-lyrics-pdf`、`#lan-ip-select`、`#lan-qr-box`、`#lan-share-url`、`#lan-progress-text`、`#lan-local-dl-btn`、`#lan-modal-close-btn`、`#lan-stop-share-btn`、`#lan-firewall-tips`
  - 下載選單 `#export-pack-btn` 改為開啟 `#lan-share-modal` 並帶入當前單曲 `[song.song_id]`。

- [ ] **Step 1: Write failing UI marker test `_test_20_lan_share_modal_and_routes` in `pianosheet/selftest_ui.py`**

斷言 `GET /` 含 `lan-share-pill`、`lan-share-modal`、`lan-ip-select`、`lan-qr-box`、`lan-opt-accomp-novice`、`lan-opt-accomp-beginner`、`lan-stop-share-btn`、`lan-firewall-tips`；`GET /static/app.js` 含 `/api/lan-share/start`、`/api/lan-share/switch-ip`、`/api/lan-share/stop`、`pianosheet_ipad_pack_prefs`。

- [ ] **Step 2: Run test to verify failure**

Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
Expected: FAIL（缺少 `#lan-share-modal` 等標記）。

- [ ] **Step 3: Implement QR Share Modal and topbar sharing pill**

1. `index.html`：頂欄加入 `#lan-share-pill`（預設 `hidden`，標記 `.server-only`）；新增 `#lan-share-modal`（含選項 A 預設勾選核取方塊、網卡下拉 `#lan-ip-select`、SVG 容器 `#lan-qr-box`、網址與複製按鈕、進度條／文字、`#lan-firewall-tips` 三點提示、`#lan-local-dl-btn`、`#lan-modal-close-btn` 關閉保留分享、`#lan-stop-share-btn` 停止分享）。
2. `app.js`：
   - 選項讀寫 `localStorage["pianosheet_ipad_pack_prefs"]`。
   - 勾選變更時顯示「重新打包」或自動以新選項呼叫 `/api/lan-share/start`。
   - `#lan-ip-select` 變更呼叫 `POST /api/lan-share/switch-ip` 更新 QR Code。
   - `#lan-modal-close-btn` 只隱藏彈窗並維持 `#lan-share-pill` 顯示與背景輪詢；`#lan-stop-share-btn` 呼叫 `POST /api/lan-share/stop`，若回傳 `active_downloads > 0` 則跳 `confirm` 確認後再送 `{"force": true}`。
   - 無可用區網 IP 時隱藏 `#lan-qr-box` 顯示提示，保留 `#lan-local-dl-btn`。
3. `style.css`：補上 `#lan-share-modal`、`#lan-qr-box svg`（白底圓角 padding 確保深色主題下掃描率）、`#lan-share-pill` 樣式與響應式佈局。

- [ ] **Step 4: Run syntax check and UI self-test**

Run: `node --check pianosheet/ui_static/app.js; .\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
Expected: 零語法錯誤，且 `selftest_ui` 全數 PASS。

- [ ] **Step 5: Commit**

```bash
git add pianosheet/ui_static/index.html pianosheet/ui_static/style.css pianosheet/ui_static/app.js pianosheet/selftest_ui.py
git commit -m "feat(ui): add LAN QR share modal, NIC switcher, and topbar sharing pill"
```

---

### Task 9: Full Regression, PWA Rebuild & End-to-End Verification Gate

**Files:**
- Verify only（無預期新程式碼變更；若有回歸則於此任務定位並修復後重跑）

**Interfaces:**
- Consumes: Tasks 1–8 所有交付物。
- Produces: 全套驗證命令綠燈證明（證據先於宣稱完成）。

- [ ] **Step 1: Run full backend self-test suite**

Run:
```powershell
.\.venv\Scripts\python.exe -m pianosheet.selftest_lan
.\.venv\Scripts\python.exe -m pianosheet.selftest_pack
.\.venv\Scripts\python.exe -m pianosheet.ui --self-test
.\.venv\Scripts\python.exe -m pianosheet.simplify --self-test
```
Expected: 全部 exit code `0`、PASS。

- [ ] **Step 2: Run Node unit tests and PWA build/verify/Playwright suite**

Run:
```powershell
node tools/pwa_builder/test_storage_adapter.js
node tools/pwa_builder/test_ipad_polish.js
.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --self-test
.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --verify
.\.venv\Scripts\python.exe tools\pwa_builder\verify_pwa.py
```
Expected: 全部 exit code `0`，且 `verify_pwa.py` 輸出 `ALL SUBPATH OFFLINE PWA CHECKS PASSED`。

- [ ] **Step 3: Check `git status` and commit any final cleanup (if needed)**

Run: `git status --short; git log -n 10 --oneline`
Expected: working tree 乾淨、里程碑 1–3 commits 清晰完整。
