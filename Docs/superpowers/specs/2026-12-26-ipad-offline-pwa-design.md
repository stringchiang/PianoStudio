# PianoStudio 輕量曲包與 iPad 離線 PWA 設計規格（專案 2）

- **Date**: 2026-12-26
- **Status**: Approved
- **Scope**: 專案 2 — Windows 端 `.pianosheet.zip` 輕量曲包匯出引擎（含 WAV→MP3 壓縮、`-joint_stereo 0` 立體聲分離與共用邏輯預先注入歌詞 MusicXML）＋單一來源雙模式前端 `storage_adapter.js` ＋ iPadOS 離線 PWA（IndexedDB 曲庫、Service Worker 離線快取、Wake Lock 防休眠、主畫面隔離提醒與 iPadOS Safari 音訊保護）＋免費 GitHub Pages 自動部署管線（`https://stringchiang.github.io/PianoStudio/`）。
- **Prerequisite**: 專案 1（Windows 離線可攜桌面版，已合併至 `main`）將使用者曲庫集中存放於 `Data\`（結構與開發機 `results/` 一致），本設計直接沿用該目錄與既有 `pianosheet/ui_static/` 前端程式碼。

---

## 1. Intent & Why

專案 1 解決了親人在 Windows 電腦上零環境門檻使用 PianoStudio 的需求；但鋼琴練習最理想的使用情境是**把 iPad 直接架在鋼琴譜架上**。

受限於不花費 US$99/年購買 Apple Developer 帳號、無實體 Mac/Xcode，且免費側載每 7 天會過期，本專案採用**純免費、永久不過期的離線 PWA 路線**：

1. **Windows 轉好 → 輕量曲包一鍵匯出**：原本一首含多份變體的歌曲在 Windows 磁碟上可能高達 650–800 MB（主因是未壓縮 `.piano.wav` / `.compare.wav`），無法用 LINE 或 AirDrop 分享。匯出 `.pianosheet.zip` 時自動以 `ffmpeg` 將 WAV 轉為 160 kbps MP3，將典型單首曲包（Track A + Track B + 1–4 個變體 + 3 條基礎分軌）壓縮至 **~30–65 MB**（約減少 90% 體積），仍適合透過 LINE / AirDrop / iCloud Drive / Google Drive 傳給親人。
2. **免費 GitHub Pages 提供 HTTPS 離線殼**：iPadOS Safari 規定必須透過 HTTPS 才能啟用離線 Service Worker 與「加入主畫面」。我們透過 GitHub Pages（`https://stringchiang.github.io/PianoStudio/`）發佈約 **~2 MB 的純靜態介面殼**（**零歌曲、零音檔、零 AI 模型**）。
3. **iPad 端一鍵匯入、永久離線練琴**：親人用 iPad Safari 開一次網址並點「加入主畫面」後，在**主畫面 App 內**匯入 `.pianosheet.zip` 至 IndexedDB，之後**完全斷網也能順暢使用**五線譜、即時游標、瀑布流、3 軌伴奏混音、調速、KTV 雙語歌詞、已打包的難度/移調/指法切換與 PDF 檢視/列印。

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **`.pianosheet.zip` 曲包格式（Schema v1）與 Windows 匯出引擎（`pianosheet/song_pack.py`）**：
  - 在 Windows 桌面版與開發 Web UI 的曲庫卡片／下載選單新增「📱 匯出 iPad 曲包」按鈕。
  - **預設全包已產出版本**：自動納入該首歌所有已存在的 Track A、Track B、全部已生成變體（`v2-variants/<song_id>/*`）、3 條基礎分軌（`vocals.mp3`、`piano.mp3`、`band.mp3`）、`lyrics.json`、游標同步表 `sync_map.json`（Track A/B 一律呼叫 `load_or_synthesize_sync_map` 取得，確保舊歌無實體檔時也有游標同步）、PDF（**（預設決定）** 僅收錄 `v2-lyrics/<song_id>/pdf_cache/` 中與**目前 `lyrics.json` `revision` 完全相符**的快取含歌詞 PDF `{prefix}_r{rev}_l1.pdf`，**不在匯出時呼叫 MuseScore 重新渲染**）與 MIDI。
  - **音訊瘦身與聲道保護**：呼叫 `get_ffmpeg_exe()` + `subprocess_text_kwargs()` 將 `.piano.wav` 與 `.compare.wav` 轉為 160 kbps MP3（單首 230s 約 4.6 MB/軌，單軌或變體含 `piano + compare` 約 9.2 MB；`compare.mp3` 強制加 **`-joint_stereo 0`** 避免左右聲道串音）；3 條基礎分軌（`vocals.mp3`、`piano.mp3`、`band.mp3`）**直接複製既有檔案不重編碼**（約 16.5 MB @ 192 kbps，免除二次有損壓縮並加快匯出），衍生混音 `no_piano.mp3` 與 `no_vocals.mp3` 不納入曲包。典型雙軌含 1–4 個變體整包約 **~30–65 MB**。
  - **預先注入歌詞 MusicXML（共用邏輯保證 100% 一致）**：將 `pianosheet/ui.py`（`_serve_musicxml_with_optional_lyrics`、`_resolve_xml_view_kind`、`_read_variant_solo_source`、`_read_variant_sync_map`、`load_or_synthesize_sync_map`、`_safe_result_path`、`_safe_variant_path`）抽成不依賴 `werkzeug` 的共用模組 `pianosheet/score_assets.py`，由 `ui.py`（re-export 向後相容）與 `song_pack.py` 共同呼叫，消除循環匯入並讓無 `werkzeug` 的 `.venv-guide` 也能直接匯入 `song_pack.py`，同時確保 Track A cues、Track B vocal lyrics 與 `variant_solo`（`solo_source="track_b_vocal"`）與桌面版完全一致。
  - **獨立 CPU 匯出工作佇列 + 指紋快取**：匯出成品快取於 `results_root / "v2-packs" / f"{song_id}.pianosheet.zip"`，搭配 sidecar `<song_id>.pianosheet.meta.json` 記錄 SHA-256 指紋（涵蓋 `schema_version`、`APP_VERSION`、`audio_bitrate` 與排序後所有來源檔之 `(rel_path, size_bytes, mtime_ns)`），刪減變體或升級版本皆會自動使舊快取失效。透過**獨立單 worker 的輕量 CPU 執行緒（`PackExportManager`）**執行，不排入 `JobManager` 的 GPU FIFO 佇列，避免卡在長時間 AI 轉譜後面或污染 GPU 佇列徽章。
- **單一來源雙模式前端（`pianosheet/ui_static/storage_adapter.js` + `app.js` / `lyrics_ui.js`）**：
  - **Server 模式**（Windows 桌面 / 本機開發）：100% 沿用 `/api/*` 與 `/files/*`，`selftest_ui` 零回歸。
  - **Offline PWA 模式**（`window.PIANOSTUDIO_OFFLINE_PWA === true`）：
    - IndexedDB 資料庫 `PianoStudioOfflineDB` v1（object stores：`songs` 存曲目 metadata 與 manifest；`assets` 以 `songId::relPath` 為 key 存 `Blob` / JSON / Text）。
    - 內嵌輕量純 JS ZIP 解壓庫 `fflate`（MIT 授權，vendored 於 `pianosheet/ui_static/vendor/fflate.min.js`，~30 KB，零 Node/Vite 建置工具、零 CDN 依賴）於 iPad 端使用 `fflate.unzip` 進行**記憶體解壓**（約 30–65 MB 曲包可在 iPad 上快速完成；含 schema 驗證、匯入進度提示、同 `song_id` 覆蓋確認、錯誤友善繁中訊息）。
    - **嚴格 Blob URL 與記憶體管理**：一次只為「目前開啟的 1 首歌」建立 `URL.createObjectURL(blob)`；分軌直接重用 `storage_adapter.js` 提供的 `blob:` URL（不在 `ensureStemBuffers` 重複包新 Blob 佔用雙倍記憶體）；切換或刪除歌曲時立即釋放舊曲的 Blob URLs 與 `stemBufferCache`，防止 iPadOS Safari 分頁記憶體累積崩潰。
    - **主畫面隔離提示與持久儲存**：偵測 `!window.navigator.standalone && !window.matchMedia("(display-mode: standalone)").matches` 時顯示醒目提示「請先加入主畫面再匯入曲包（Safari 分頁與主畫面 App 的離線曲庫不互通）」；啟動與匯入時呼叫 `navigator.storage?.persist?.()` 申請持久儲存。
    - 自動隱藏需後端的功能與請求（`/api/health`、`/api/jobs` 輪詢、上傳轉新歌 / YouTube / 轉換佇列 / 抽取分軌按鈕 / 歌詞對齊與編輯儲存 / `/api/variants/generate` / `/api/lyrics/render-pdf` / `/guide` 影片連結 / 下載選單的 `raw_mid` 與 `proofread_md`），改顯示 **「📥 匯入曲包」**、曲庫已用空間估算（`navigator.storage.estimate()`），以及未打包變體的友善停用提示。
- **iPadOS 譜架與離線 PWA 體驗**：
  - `manifest.webmanifest`（`display: "standalone"`、`start_url: "./"`、`scope: "./"`、深色主題與多尺寸 PNG icon）。
  - `sw.js` Service Worker（版本化快取 `pianostudio-pwa-<build_hash>`，預快取全部靜態資源 ~1.8 MB，Cache-First 策略確保斷網秒開，有新版時於背景更新並顯示輕量重新載入提示）。
  - **螢幕防休眠（Wake Lock）**：播放時自動申請 `navigator.wakeLock.request("screen")`（**最低支援 iPadOS 16.4+ 主畫面 PWA 模式**，舊版靜默略過），暫停或切背景釋放、回到前景若播放中自動重新申請。
  - **譜架觸控與安全區優化**：`viewport-fit=cover` + `env(safe-area-inset-*)`、播放/跳轉/頂部按鈕觸控熱區 ≥44px、分隔線拖曳補上 `touch-action: none` 防 iPad 誤捲動，兼顧橫屏（1024–1366px）與直屏（768–834px）收折頂部列最大化樂譜面積。
  - **iPadOS Safari 音訊保護**：首次點擊播放同步解鎖 `AudioContext`；**3 軌練習分軌**在 `1.0x` 時走 WebAudio `AudioBufferSourceNode` + `GainNode`（`piano`/`compare` 維持 `<audio>` 播放）；分軌非 `1.0x` 變速優先走 `<audio>` `preservesPitch=true`，若偵測 iPadOS Safari 阻擋多 `<audio>` 同步播放或解碼失敗，自動退回 WebAudio `playbackRate` 並提示輕量 toast（絕不靜音卡死）。
  - **離線 PDF 檢視／分享**：若開啟「顯示歌詞」且曲包有 `*_pdf_lyrics`（`piano_pdf_lyrics` / `leadsheet_pdf_lyrics`）則優先開啟含歌詞 PDF，否則退回原版 PDF；PDF 透過 Blob URL 開新分頁或原生分享列印，MIDI/XML 觸發 Blob 下載。
- **GitHub Pages 零 Node 建置與自動發佈（`tools/pwa_builder/build_pwa.py` + `.github/workflows/deploy-pwa.yml`）**：
  - 純 Python 建置腳本從 `pianosheet/ui_static/` 產出 `dist/pwa/`（將 `/static/...` 轉為相對路徑 `./...`、注入 `window.PIANOSTUDIO_OFFLINE_PWA = true`、產生多尺寸 PNG icon、計算 content hash 寫入 `sw.js`、複製 `manifest.webmanifest` 與 `vendor/fflate.min.js`）。
  - GitHub Actions workflow 於推送至 `main`（或手動 `workflow_dispatch`）自動部署至 GitHub Pages（`https://stringchiang.github.io/PianoStudio/`）。

### Non-Goals
- 不在本階段實作 Windows-to-Windows 匯入 `.pianosheet.zip`（使用者明確要求先專注 Windows 匯出 → iPad 匯入）。
- 不實作區網／Tailscale 遠端連回家裡 PC 轉譜或自動雲端同步。
- 不在 iPad 上做本機 AI 轉譜、YouTube 下載、即時生成未打包的變體或歌詞編輯重存（iPad 端歌詞為唯讀：KTV 雙語字幕＋譜面歌詞開關）。
- 不新增桌面版尚未有的新練琴功能（如 A-B 循環、節拍器、外接藍牙 MIDI 鍵盤）。
- 不引入 Node.js / npm / Vite / React 建置工具鏈。
- 不將任何歌曲音檔、`.pianosheet.zip` 曲包或 AI 模型提交至 GitHub。

### Anti-Goals
- 不可複製出獨立的 `app.js` / `piano_roll.js` / `lyrics_ui.js` 造成雙端程式碼分叉。
- 不可使用根路徑 `/static/...` 導致 GitHub Pages 子路徑 `/PianoStudio/` 404。
- 不可讓 iPad 匯入、分軌載入或切換歌曲時重複建立或洩漏 Blob URL 造成 Safari 分頁 OOM reload。
- 不可破壞現有 Windows 桌面版（專案 1）與開發機 `selftest_ui` 行為。

---

## 3. Constraints & Technical Realities

- **GitHub Pages 公開儲存庫前提**：免費 GitHub Pages 要求 repo 為公開狀態（目前 `https://github.com/stringchiang/PianoStudio` 已公開，原始碼、`Docs/`、`research/` 皆可檢視，零歌曲／模型／私密憑證進版控）。Repo 須於 GitHub Settings → Pages 啟用 `Source: GitHub Actions`。
- **iPadOS Safari 儲存空間與記憶體**：IndexedDB 可儲存數 GB（足夠數十首 30–65 MB 曲包），但單一分頁記憶體較嚴格（解碼後 3 條 230s 立體聲分軌 `AudioBuffer` 即佔 ~265 MB）。切歌時必須釋放上一首的 Blob URL 與 `stemBufferCache`，且分軌載入直接重用轉接層提供的 `blob:` URL。
- **iPadOS Safari 與主畫面 App 儲存隔離**：Safari 分頁與「加入主畫面」Standalone App 的 IndexedDB 彼此獨立、互不相通，介面必須明確引導親人先加入主畫面再匯入曲包。
- **MP3 編碼開頭靜音（Encoder Delay）**：LAME MP3 編碼會在開頭補約 ~25 ms 空白（通常由 gapless/LAME header 修正，實際偏移依 Safari 解碼器而異）。驗證階段須包含游標與音訊對齊偏移量檢查。
- **iPadOS 檔案挑選器與 LINE 相容性**：使用雙副檔名 `.pianosheet.zip`（標準 ZIP 格式），並將 `<input type="file">` 設為寬鬆 `accept=".zip,.pianosheet,application/zip,application/octet-stream"`，避免被 iPadOS「檔案」App 灰掉或被通訊軟體攔截。
- **GitHub Pages 子路徑**：部署於 `https://stringchiang.github.io/PianoStudio/`，所有靜態資源、`manifest.webmanifest` 的 `start_url`/`scope` 與 `sw.js` precache 清單必須使用相對路徑 `./`。
- **零外部 CDN**：`fflate`（MIT）以單檔 vendored 至 `pianosheet/ui_static/vendor/fflate.min.js`，比照既有 `opensheetmusicdisplay.min.js`。
- **音訊欄位向後相容**：曲包內音訊統一為 `.mp3`（`audio/mpeg`），`storage_adapter.js` 將其對應回既有 `urls.piano_wav` / `urls.compare_wav` 欄位名稱，確保共用同一套 `app.js` 播放邏輯。
- **Wake Lock 支援範圍**：`navigator.wakeLock` 在 iPadOS 主畫面 PWA 模式需 **iPadOS 16.4+**（舊版靜默略過）。

---

## 4. Approaches Considered

| 決策維度 | 採用方案 | 捨棄方案與原因 |
|---|---|---|
| **前端共用架構** | **方案 P1：單一原始碼雙模式前端**（`storage_adapter.js` 抽象層＋零 Node 建置，共用 ~95% 邏輯） | 方案 P2：獨立重寫 `ipad_pwa/`（維護兩套 ~3,500 行樂譜同步/瀑布流/混音器，日後改版必分叉）。 |
| **曲包副檔名與解壓** | **`.pianosheet.zip`（標準 ZIP）＋ vendored `fflate`**（LINE / AirDrop / iPad 檔案 App 100% 相容，免解壓一鍵匯入） | 純 `.pianosheet`（易被 iOS 檔案挑選器灰掉或通訊軟體擋檔）；未壓縮 WAV 打包（每首 650–800 MB 無法分享）。 |
| **譜面歌詞渲染** | **Windows 匯出時共用 `ui.py` 解析邏輯＋`lyrics_xml.py` 預先注入 `*_lyrics.musicxml`**（體積小、與桌面版 100% 一致） | 在 iPad 端用 JS 重寫 MusicXML 歌詞注入器（重複造輪子且易與 Python 版分歧）。 |
| **匯出背景佇列** | **獨立 1-worker CPU `PackExportManager`**（不阻塞 GPU 轉譜、不污染 GPU 佇列徽章） | 塞進既有 `JobManager` 單 worker GPU 佇列（純 CPU ffmpeg 得等前面轉譜跑完數分鐘）。 |
| **PWA 託管與部署** | **免費 GitHub Pages（GitHub Actions 自動部署）**（零費用、原生 HTTPS、僅託管 ~2 MB 純靜態殼） | 自架 HTTPS 伺服器或購買網域（增加維運成本）。 |

---

## 5. Detailed Architecture & Schemas

### 5.1 `.pianosheet.zip` 曲包結構與 `manifest.json` Schema v1

```text
<song_id>.pianosheet.zip
├── manifest.json
├── track_a/                                   # 若有 Track A
│   ├── piano.mp3                              # 160 kbps
│   ├── compare.mp3                            # 160 kbps (-joint_stereo 0，若有)
│   ├── piano.musicxml
│   ├── piano_lyrics.musicxml                  # 若有歌詞（共用注入邏輯預先產出）
│   ├── piano.pdf                              # 原版 PDF（若有）
│   ├── piano_lyrics.pdf                       # 若 pdf_cache 存在且 revision 相符
│   ├── piano.mid                              # 若有
│   └── sync_map.json                          # 由 load_or_synthesize_sync_map 產出
├── track_b/                                   # 若有 Track B
│   ├── piano.mp3                              # 160 kbps
│   ├── compare.mp3                            # 160 kbps (-joint_stereo 0，若有)
│   ├── piano.musicxml
│   ├── piano_lyrics.musicxml                  # 若有歌詞
│   ├── leadsheet.musicxml                     # 若有
│   ├── leadsheet_lyrics.musicxml              # 若有歌詞
│   ├── piano.pdf
│   ├── piano_lyrics.pdf                       # 若 pdf_cache 存在且 revision 相符
│   ├── leadsheet.pdf
│   ├── leadsheet_lyrics.pdf                   # 若 pdf_cache 存在且 revision 相符
│   ├── piano.mid
│   ├── leadsheet.mid
│   └── sync_map.json                          # 由 load_or_synthesize_sync_map 產出
├── variants/                                  # 全部已生成的變體（選項 A：全包）
│   └── <variant_key>/
│       ├── piano.mp3
│       ├── compare.mp3                        # -joint_stereo 0
│       ├── piano.musicxml
│       ├── piano_lyrics.musicxml              # 若有歌詞
│       ├── piano.pdf
│       ├── piano_lyrics.pdf                   # 若 pdf_cache 存在且 revision 相符
│       ├── piano.mid
│       └── sync_map.json
├── stems/                                     # 若已抽取練習分軌（直接複製既有檔，不重編碼；不含 no_piano/no_vocals）
│   ├── stems.json
│   ├── vocals.mp3
│   ├── piano.mp3
│   └── band.mp3
└── lyrics/                                    # 若有歌詞
    └── lyrics.json
```

**`manifest.json` Schema v1**（`app_version` 取自 `pianosheet.common.APP_VERSION`）：

> **欄位 1:1 對齊規則**：`track_a`、`track_b`、`variants[vkey]` 與 `stems` 的 metadata 欄位必須與 `scan_songs()` / `_build_variant_entry()` / `_scan_song_stems()` 完全一致，僅將 `"urls"` 換成 `"files"`：
> - `track_a`: `key`, `bpm`, `meter`, `violations_count`, `roundtrip_ok`, `rms_ratio`, `sep_mode`, `grid_source`, `notes_lh`, `notes_rh`, `pdf_pages`, `files`
> - `track_b`: `key`, `bpm`, `meter`, `violations_count`, `roundtrip_ok`, `vocal_octave_shift`, `n_slash_chords`, `sections`, `pdf_pages`, `leadsheet_pages`, `files`
> - `variants[vkey]`: `variant_key`, `profile`, `key_mode`, `fingering`, `key`, `original_key`, `transpose_semitones`, `meter`, `bpm`, `solo_source`, `notes_lh`, `notes_rh`, `violations_count`, `roundtrip_ok`, `pdf_pages`, `compare_skipped`, `aliased_track_a`, `files`
> - `stems`: `mode`, `duration_s`, `has_band`, `files`（`vocals`, `piano`, `band`）

```json
{
  "schema_version": 1,
  "app_version": "2.0.0",
  "exported_at": "2026-12-26T18:50:00+08:00",
  "song": {
    "song_id": "taeyang-nun-ko-ib",
    "title": "Eyes, Nose, Lips (Taeyang)",
    "updated_ts": 1766746200.0,
    "has_track_a": true,
    "has_track_b": true,
    "has_lyrics": true,
    "lyrics_revision": 1,
    "lyrics_grid_source": "track_b",
    "track_a": {
      "key": "C major",
      "bpm": 72,
      "meter": "4/4",
      "violations_count": 0,
      "roundtrip_ok": true,
      "rms_ratio": 0.42,
      "sep_mode": "roformer",
      "grid_source": "ss2",
      "notes_lh": 412,
      "notes_rh": 538,
      "pdf_pages": 5,
      "files": {
        "piano_wav": "track_a/piano.mp3",
        "compare_wav": "track_a/compare.mp3",
        "piano_musicxml": "track_a/piano.musicxml",
        "piano_musicxml_lyrics": "track_a/piano_lyrics.musicxml",
        "piano_pdf": "track_a/piano.pdf",
        "piano_pdf_lyrics": "track_a/piano_lyrics.pdf",
        "piano_mid": "track_a/piano.mid",
        "sync_map": "track_a/sync_map.json"
      }
    },
    "track_b": {
      "key": "C major",
      "bpm": 72,
      "meter": "4/4",
      "violations_count": 0,
      "roundtrip_ok": true,
      "vocal_octave_shift": 0,
      "n_slash_chords": 4,
      "sections": [],
      "pdf_pages": 6,
      "leadsheet_pages": 2,
      "files": {
        "piano_wav": "track_b/piano.mp3",
        "compare_wav": "track_b/compare.mp3",
        "piano_musicxml": "track_b/piano.musicxml",
        "piano_musicxml_lyrics": "track_b/piano_lyrics.musicxml",
        "leadsheet_musicxml": "track_b/leadsheet.musicxml",
        "leadsheet_musicxml_lyrics": "track_b/leadsheet_lyrics.musicxml",
        "piano_pdf": "track_b/piano.pdf",
        "piano_pdf_lyrics": "track_b/piano_lyrics.pdf",
        "leadsheet_pdf": "track_b/leadsheet.pdf",
        "leadsheet_pdf_lyrics": "track_b/leadsheet_lyrics.pdf",
        "piano_mid": "track_b/piano.mid",
        "leadsheet_mid": "track_b/leadsheet.mid",
        "sync_map": "track_b/sync_map.json"
      }
    },
    "variants": {
      "accomp_novice__c_am__f1": {
        "variant_key": "accomp_novice__c_am__f1",
        "profile": "accomp_novice",
        "key_mode": "c_am",
        "fingering": true,
        "key": "C major",
        "original_key": "C major",
        "transpose_semitones": 0,
        "meter": "4/4",
        "bpm": 72,
        "solo_source": "track_a",
        "notes_lh": 210,
        "notes_rh": 390,
        "violations_count": 0,
        "roundtrip_ok": true,
        "pdf_pages": 4,
        "compare_skipped": false,
        "aliased_track_a": false,
        "files": {
          "piano_wav": "variants/accomp_novice__c_am__f1/piano.mp3",
          "compare_wav": "variants/accomp_novice__c_am__f1/compare.mp3",
          "piano_musicxml": "variants/accomp_novice__c_am__f1/piano.musicxml",
          "piano_musicxml_lyrics": "variants/accomp_novice__c_am__f1/piano_lyrics.musicxml",
          "piano_pdf": "variants/accomp_novice__c_am__f1/piano.pdf",
          "piano_pdf_lyrics": "variants/accomp_novice__c_am__f1/piano_lyrics.pdf",
          "piano_mid": "variants/accomp_novice__c_am__f1/piano.mid",
          "sync_map": "variants/accomp_novice__c_am__f1/sync_map.json"
        }
      }
    },
    "stems": {
      "mode": "piano",
      "duration_s": 230.4,
      "has_band": true,
      "files": {
        "vocals": "stems/vocals.mp3",
        "piano": "stems/piano.mp3",
        "band": "stems/band.mp3"
      }
    },
    "lyrics_file": "lyrics/lyrics.json"
  },
  "assets_total_bytes": 51482034
}
```

> **零路徑洩漏原則**：`manifest.json` 內僅允許純相對 POSIX 路徑（`/` 分隔），不得包含任何磁碟代號、`..` 或開發機/安裝機絕對路徑。

### 5.2 Windows 曲包匯出引擎（`pianosheet/song_pack.py` + `pianosheet/ui.py`）

- **共用輔助函式抽取（`pianosheet/score_assets.py`，零 `werkzeug` 依賴）**：
  - 將 `TRACK_DIR_MAP`、`_is_valid_segment`、`_safe_result_path`、`_safe_variant_path`、`_read_variant_solo_source`、`_read_variant_sync_map`、`_resolve_xml_view_kind`、`load_or_synthesize_sync_map` 與 `inject_lyrics_for_score(...)` 集中於 `pianosheet/score_assets.py`。
  - `pianosheet/ui.py` 改為從 `score_assets.py` 匯入並 re-export（維持向後相容）；`pianosheet/song_pack.py` **僅匯入 `score_assets.py` 與 `common.py`（絕不匯入 `ui.py`）**，消除循環匯入並確保無 `werkzeug` 的 `.venv-guide` 也能直接呼叫 `song_pack.py`。
- **核心匯出函式（`pianosheet/song_pack.py`）**：
  - `compute_pack_fingerprint(song_id, results_root, audio_bitrate) -> tuple[str, list[dict]]`：對 `(schema_version=1, APP_VERSION, audio_bitrate, sorted[(rel_path, size_bytes, mtime_ns)])` 計算 SHA-256；來源檔清單涵蓋所有打包檔案、`report.json`、`sync_map.json`、兩處 `ss2/playback.json` 候選、`stems/stems.json` 與 `stems/{vocals,piano,band}.mp3`、`lyrics.json` 及與當前 `revision` 相符的 `pdf_cache/{prefix}_r{rev}_l1.pdf`。
  - `export_song_pack(song_id: str, results_root: Path, out_zip_path: Path | None = None, audio_bitrate: str = "160k", force: bool = False, log_cb: Callable[[str], None] | None = None) -> dict`
  - 內部步驟：
    1. 掃描 `v2-track-a/<song_id>`、`v2-track-b/<song_id>`、`v2-variants/<song_id>/*`、`v2-track-a/<song_id>/stems`、`v2-lyrics/<song_id>/lyrics.json`（與對應 revision 的 `pdf_cache/{prefix}_r{rev}_l1.pdf`）。兩軌皆不存在則拋出 `PianoSheetError`。
    2. 比對 sidecar `v2-packs/<song_id>.pianosheet.meta.json` 內的指紋；若相符且 zip 存在且非 `force`，直接複用快取。
    3. 於暫存目錄執行 WAV→MP3 轉檔（`get_ffmpeg_exe()` + `subprocess_text_kwargs()`，`-codec:a libmp3lame -b:a <audio_bitrate>`；`compare.mp3` 額外加上 **`-joint_stereo 0`** 防止左右聲道串音）；`stems/{vocals,piano,band}.mp3` 直接複製不重編碼（排除 `no_piano.mp3`、`no_vocals.mp3`）。
    4. 若存在 `lyrics.json`，呼叫共用 `inject_lyrics_for_score()` 為每個 Track A / Track B / variant 產生對應的 `*_lyrics.musicxml`。
    5. 寫入 `manifest.json`（文字/XML/JSON 用 `ZIP_DEFLATED`，MP3/PDF 用 `ZIP_STORED` 節省匯出時間）。
    6. 原子性寫入：先產至 `.tmp.zip` 與 `.tmp.meta.json`，完成後 `os.replace()` 生效。若匯出前後指紋不一致（代表匯出途中來源檔被修改），仍寫入一致的 zip 快照但**略過寫入 `meta.json`**，讓下次匯出自動重算重建。
- **獨立背景匯出管理器與 HTTP 路由（`pianosheet/ui.py`）**：
  - 新增輕量 1-worker CPU `PackExportManager`（不排入 `JobManager` 的 GPU FIFO 佇列）。
  - `POST /api/export-pack/<song_id>`：排入背景匯出（若快取命中直接回傳 `status="done"` 與下載網址）。
  - `GET /api/export-pack/<song_id>/status`：回傳 `{"status": "idle|queued|running|done|error", "stage": str, "download_url": str|null, "size_bytes": int|null, "error": str|null}`。
  - 專用 2 段下載路由 `GET /files/packs/<filename>`（**註冊於通用 3 段 `/files/` 路由之前**），含 path traversal 防護並沿用 `_serve_file(..., download=True)`。
  - **清理孤兒曲包**：`delete_song_results()` 一併刪除 `v2-packs/<song_id>.pianosheet.zip` 與 `v2-packs/<song_id>.pianosheet.meta.json`。

### 5.3 單一來源雙模式前端（`storage_adapter.js` + `app.js` / `lyrics_ui.js`）

`pianosheet/ui_static/storage_adapter.js` 定義統一非同步介面（掛載為 `window.PianoStorage`）：

| 方法 | Server 模式（Windows / Dev） | Offline PWA 模式（iPad） |
|---|---|---|
| `isOfflinePwa()` | `false` | `true`（依 `window.PIANOSTUDIO_OFFLINE_PWA === true`） |
| `listSongs()` | `GET /api/songs` | 讀 IndexedDB `songs` store（依 `updated_ts` 降序） |
| `deleteSong(songId)` | `DELETE /api/songs/<songId>` | 刪除 `songs` 與所有 `songId::*` assets；若為當前曲目釋放 Blob URLs |
| `activateSongAssets(song)` | 回傳原 `song` 物件（零轉換） | 先 `revokeActiveSongAssets()`，再從 IndexedDB 讀出當前曲目 Blob 建立 Object URL，映射回 `urls.*` / `stems.urls.*`（分軌 URL 由 `ensureStemBuffers` 直接重用不重複包 Blob） |
| `revokeActiveSongAssets()` | no-op | 對所有已建立的 Blob URL 執行 `URL.revokeObjectURL()` 並清空映射（協調 `stemBufferCache` 避免雙重 revoke） |
| `getSyncMapUrl(song, trackKey, variantKey)` | 回傳 `/api/sync-map/...` | 回傳已激活的 `sync_map` Blob URL（或 `null`） |
| `loadSyncMap(url)` | `fetch(url).then(r => r.json())` | 直接從已激活的 Blob URL 或 IndexedDB 讀取 JSON |
| `loadLyrics(songId)` | `GET /api/lyrics/<songId>` | 從 IndexedDB 讀 `lyrics/lyrics.json`（唯讀） |
| `resolveMusicXmlUrl(baseUrl, lyricsUrl, withLyrics)` | 沿用 `?lyrics=1` 查詢參數 | 切換為預先打包的 `*_lyrics.musicxml` 或 `*.musicxml` Blob URL |
| `importSongPack(file, {onProgress})` | N/A | 用 `fflate.unzip` 進行記憶體解壓、驗證 `manifest.json`（`schema_version === 1`）、寫入 IndexedDB `assets` + `songs`、回報進度 |
| `getStorageUsage()` | `null` | 呼叫 `navigator.storage.estimate()` 回傳 `{usedBytes, quotaBytes}` |

**Offline PWA 模式 UI 與 API 停用矩陣**：

| 元素 / 請求 | Server 模式 | Offline PWA 模式 |
|---|---|---|
| `GET /api/health` | 輪詢顯示 `#hw-badge` | **略過不呼叫**，隱藏 `#hw-badge` |
| `GET /api/jobs` 輪詢 | 背景輪詢轉換佇列 | **完全略過不呼叫**，隱藏佇列徽章 |
| `➕ 轉新歌 / YouTube` 抽屜、`📖 使用說明` 連結 | 顯示 | **隱藏** |
| `📥 匯入曲包` 按鈕與曲庫空間統計 | 隱藏 | **顯示**（頂部列與曲庫空狀態皆有明顯入口） |
| 非 Standalone 模式提示條 | 隱藏 | 若不在主畫面 App 內，顯示「請先加入主畫面再匯入」提醒 |
| `📱 匯出 iPad 曲包` 按鈕 | **顯示** | 隱藏 |
| 難度 / 移調 / 指法工具列 | 全部可點（呼叫 `/api/variants/generate`） | 已打包變體正常切換；未打包變體反灰標示「未打包」（不呼叫 API） |
| 分軌抽取按鈕 | 顯示 | 隱藏（若曲包有 `stems` 則混音器正常顯示） |
| 歌詞面板（KTV 雙語 + 譜面歌詞開關） | 可編輯/對齊/呼叫 `/api/lyrics/render-pdf` | **唯讀顯示**（隱藏對齊/儲存/刪除/編輯 popover，不呼叫 API） |
| 下載選單 | 含 `raw_mid`、`proofread_md`、含歌詞 PDF | **隱藏 `raw_mid` 與 `proofread_md`**；若開啟「顯示歌詞」且曲包有 `*_pdf_lyrics` 則優先開含歌詞 PDF，否則開原版 PDF |

### 5.4 iPadOS PWA 殼與音訊/觸控保護

- **`tools/pwa_builder/build_pwa.py`**：
  - 複製 `pianosheet/ui_static/` 至 `dist/pwa/`（保留 `opensheetmusicdisplay.min.js`、`vendor/fflate.min.js`）。
  - 改寫 `dist/pwa/index.html`：將 `/static/...` 轉為 `./...`；在 `<head>` 注入 `viewport-fit=cover`、Apple PWA meta tags、`manifest.webmanifest`、`<link rel="icon" type="image/png" href="./icons/icon-192.png" />`（避免瀏覽器自動請求 `/favicon.ico` 造成 404）、`apple-touch-icon` 與 `<script>window.PIANOSTUDIO_OFFLINE_PWA = true;</script>`。
  - 使用 Pillow 自給產生 `icons/icon-180.png`、`icon-192.png`、`icon-512.png`（不依賴 `tools/windows_pkg/launcher/` 即可獨立建置，視覺風格與專案 1 鋼琴鍵盤一致）。
  - 計算全部靜態檔（**排除 `sw.js` 本身**）SHA-256 前 8 碼作為 `build_hash`，產生 `dist/pwa/sw.js`（precache 清單**排除 `sw.js`** 並明確包含 `"./"` 與 `"./index.html"`，且在 `event.request.mode === "navigate"` 未命中時退回 `"./index.html"`）。
- **Service Worker 更新策略（預設決定）**：
  - `fetch` 採 Cache-First（斷網直接回傳快取，保證飛航模式秒開）。
  - 新版 `sw.js` 安裝完畢後不強制中斷正在練琴的頁面，改於頂部顯示輕量提示條「發現新版本，點此更新」，點擊後發送 `SKIP_WAITING` 並重新載入。
- **iPadOS Safari 音訊與防休眠保護**：
  - **AudioContext 解鎖**：於播放按鈕 `click`/`pointerdown` 同步建立並 `audioCtx.resume()`。
  - **Wake Lock**：封裝 `acquireWakeLock()` / `releaseWakeLock()`（iPadOS 16.4+ 主畫面模式支援，舊版靜默略過），掛載於播放開始/暫停與 `visibilitychange` 事件。
  - **混音與變速音訊保護**：**3 軌練習分軌**在 `1.0x` 時走 WebAudio `AudioBufferSourceNode` + `GainNode`（`piano`/`compare` 維持 `<audio>`）；分軌非 `1.0x` 時優先走 `<audio>` `preservesPitch=true`，若偵測到 iPadOS Safari 阻擋多 `<audio>` 同步播放或 300ms 後 `currentTime` 仍未前進，自動切換為 WebAudio `AudioBufferSourceNode.playbackRate` 播放並顯示一次輕量提示「已切換相容變速模式（音高可能略微變化）」。
  - **分隔線觸控**：在 `style.css` 的 `#stage-splitter` 補上 `touch-action: none;`，並將播放/±5s/收折等關鍵按鈕觸控熱區確保 ≥ `44×44px`。

### 5.5 GitHub Actions 自動部署（`.github/workflows/deploy-pwa.yml`）

- Trigger：`push` 至 `main`（限定 `paths: ['pianosheet/ui_static/**', 'tools/pwa_builder/**', '.github/workflows/deploy-pwa.yml']`）與 `workflow_dispatch`。
- Permissions：`contents: read`、`pages: write`、`id-token: write`；`environment: github-pages`。
- Steps：checkout → setup-python 3.11 → 安裝 Pillow → 執行 `python tools/pwa_builder/build_pwa.py --out-dir dist/pwa --verify` → `actions/configure-pages@v5` → `actions/upload-pages-artifact@v3` → `actions/deploy-pages@v4`。
- 部署目標：`https://stringchiang.github.io/PianoStudio/`（純靜態殼 ~2 MB，零歌曲/模型/私密資料）。

---

## 6. Verification Strategy

1. **Windows 曲包匯出與 API 回歸測試（`pianosheet/selftest_pack.py` + `selftest_ui.py`）**：
   - 驗證 `export_song_pack()` 產出合法 `.pianosheet.zip`（`manifest.json` Schema v1、所有宣告檔案存在、WAV→MP3 轉檔成功、`compare.mp3` 套用 `-joint_stereo 0`、舊歌無實體 `sync_map.json` 仍合成寫入、含歌詞時共用注入邏輯產出 `*_lyrics.musicxml` 含 `<lyric>` 且與桌面版 byte-identical、僅收錄與當前 revision 相符的 `*_pdf_lyrics`、零絕對路徑洩漏、刪減變體後指紋失效並重包、`delete_song_results` 連帶清除 `v2-packs`）。
   - 驗證 `POST /api/export-pack/<song_id>`、`GET /api/export-pack/<song_id>/status` 與 2 段路由 `GET /files/packs/<song_id>.pianosheet.zip?download=1`（含 path traversal 防護），確認不阻塞 GPU `JobManager`。
   - 驗證既有 `selftest_ui` 全部 14+ 項測試零回歸。
2. **PWA 建置靜態驗收（`tools/pwa_builder/build_pwa.py --self-test`）**：
   - 檢查 `dist/pwa/index.html` 零殘留 `/static/` 絕對路徑、所有相對引用檔案存在、`manifest.webmanifest` 合法且 `start_url`/`scope` 為 `./`、`sw.js` precache 清單與實際檔案 100% 吻合、且不含任何 `.mp3`/`.wav`/`.ckpt`/`.pt`。
3. **無頭瀏覽器子路徑離線模擬驗證（Playwright + Edge，模擬 iPad `1024×768` 與 `768×1024`）**：
   - 以本機靜態伺服器將 `dist/pwa/` 掛載於 **`/PianoStudio/`** 子路徑（完全模擬 GitHub Pages）：
     - 驗證 Service Worker 註冊成功，切為離線模式（`context.set_offline(True)`）後重整頁面仍正常開啟。
     - 透過 `<input type="file">` 匯入真實產出的 `.pianosheet.zip`，驗證 IndexedDB 寫入、曲庫顯示、OSMD 五線譜渲染、切換已打包難度、未打包變體反灰停用、切換 KTV 雙語歌詞與譜面歌詞、刪除曲目清空 IndexedDB。
     - 驗證無後端時 **零 `/api/*` 請求（零 404）**。
     - 驗證同一段來源 WAV 與轉檔後 MP3 的總長度差距 `< 50 ms` 且首次非靜音起音時間差距 `< 50 ms`。
4. **實機 iPad 驗收清單（使用者確認）**：
   - iPad Safari 開啟 `https://stringchiang.github.io/PianoStudio/` → 分享 → 「加入主畫面」→ 從桌面圖示開啟 → 匯入透過 LINE/AirDrop 傳送的 `.pianosheet.zip` → 開啟**飛航模式**實測播放、調速、3 軌混音、KTV 歌詞與橫/直屏防休眠（iPadOS 16.4+）。

---

## 7. What's Left to the Builder

- 匯入進度條、已用空間提示與 Toast 的細部樣式（沿用既有深色主題變數 `--primary` / `--muted`）。
- PWA PNG 圖示的繪製細節（於 `tools/pwa_builder/` 內獨立以 Pillow 繪製鋼琴鍵盤圖示）。
- 橫屏與直屏 iPad 斷點的微調（維持 1024px 橫屏與 768px 直屏下樂譜可讀性良好即可）。
