# PianoStudio 區網 QR Code 直傳 iPad 與智慧批次曲包設計規格（專案 1）

- **Date**: 2026-12-27
- **Status**: Draft v2 (Revised after Independent Codebase Review, Pending Approval)
- **Scope**: 專案 1 — PC 曲庫搜尋與就地改歌名（同步更新 `report.json` 與 MusicXML 標題，保留列表排序並清理過期含歌詞 PDF 快取）＋「常用練琴組合」自動預熱（難度／白鍵／指法變體與含歌詞 PDF 補算）＋零外部依賴純 Python QR Code SVG 產生器（Version 1–6）＋獨立唯讀區網快傳伺服器（綁定選定區網 IP、`SO_EXCLUSIVEADDRUSE`、一次性隨機 Token、`werkzeug.utils.send_file` 串流與續傳）＋標準 32-bit `ZIP_STORED` 多首合輯曲包與 iPad 端 `File.slice()` 逐首匯入（支援合輯包與多檔同時匯入）。
- **Roadmap Context**:
  - **專案 1（本規格）**：PC 區網 QR Code 直傳 iPad、智慧預熱批次曲包、PC 曲庫搜尋／改歌名。
  - **專案 2（後續）**：iPad 琴架練琴四件套（點小節跳播、段落鍵、預備拍 Count-in、A–B 循環）與譜架專注全螢幕／左右翻頁 UI。
  - **專案 3（後續）**：左右手獨立靜音跟練、白鍵／升降調同步變調原曲人聲分軌、首調／固定調簡譜切換。
  - **專案 4（後續）**：Casio GP-310 電鋼琴 USB-MIDI 跟彈與等音模式（Wait Mode）。

---

## 1. Intent & Why

使用者的真實日常動線分成兩端：
1. **PC 端（工作台）**：找音樂／貼 YouTube 連結 → 檢查雙軌轉譜效果 → 整理乾淨歌名 → 打包傳送。
2. **iPad 端（架在 Casio GP-310 電鋼琴譜架上）**：完全離線看譜、聽分軌伴奏練琴。

目前從 PC 把歌帶到 iPad 上有三個最卡手的實際痛點：
1. **搬檔流程太繞**：必須在 PC 一首一首點匯出 `.pianosheet.zip`，手動透過雲端硬碟／LINE／AirDrop 搬去 iPad「檔案」App，再到 iPad 主畫面 PianoStudio 一包一包匯入（目前 `<input id="pack-file-input">` 未開啟 `multiple`）。
2. **漏包難度與指法陷阱**：既有 `song_pack.py` 只會打包 `v2-variants/<song_id>/` 中**已經被使用者在 PC 手動點開過**的難度／指法變體，以及曾經切過 PDF 預覽的含歌詞 PDF。若在 PC 只看原版就匯出，坐到鋼琴前想在 iPad 切換「伴奏・入門」、「伴奏・普通」或「顯示指法」，會全部反灰顯示「此難度未包含在曲包中」。
3. **曲庫難整理**：從 YouTube 轉完的歌名常夾帶 `【Official MV】... (HD 高音質)` 等雜訊，PC 曲庫既無法直接改歌名，也沒有關鍵字搜尋或調性／BPM 摘要。

本專案拆分為 **3 個可獨立驗收的里程碑**逐步交付，一次打通「PC 整理選曲 → 掃 QR Code 區網高速下載 → iPad 一次匯入全部歌曲與常用難度」的完整體驗。

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **里程碑 1 — 曲庫搜尋、摘要標籤與就地改歌名（雙端共用搜尋與卡片摘要）**：
  - 曲庫抽屜新增即時搜尋框（可搜歌名、`song_id`、調性如 `A major`、BPM），PC 與 iPad 離線版皆可使用。
  - 曲庫卡片新增顯示 **`Key · ♩=BPM`** 與 **`歌詞 vN`** 標籤。
  - PC 端每張卡片新增 **`✏️ 改名`**（就地編輯標題並以每首歌專屬鎖原子更新 `report.json`、各軌與變體 `.musicxml` 標題、清除過期含歌詞 PDF 快取並使舊曲包快取指紋失效，同時保留原本曲庫排序位置）與 **多選核取方塊 `☑`**。
- **里程碑 2 — 智慧預熱（選項 A）、32-bit `ZIP_STORED` 合輯曲包與 iPad `File.slice()` 逐首匯入**：
  - 傳送／匯出彈窗提供可記憶（`localStorage`）的預熱勾選組合，**預設勾選**：
    - `原版`（既有 Track A / Track B 基礎譜）
    - `伴奏・入門（含指法 1–5）`（`accomp_novice__original__f1`）
    - `伴奏・普通（含指法 1–5）`（`accomp_beginner__original__f1`）
    - `若有歌詞，自動補齊含歌詞 PDF`
  - 使用者可額外選勾：`同時打包白鍵 (C/Am) 版本`、`獨奏簡化版（入門＋普通，含指法）`。
  - **無 `raw_transkun.mid` 曲目自動降級保護**：實際依 `resolve_song_sources()` 檢查 `v2-track-a/<song_id>/raw_transkun.mid` 是否存在（而非只看 `has_track_a`）；缺少時略過 Track A 專屬變體不報錯，且若勾了伴奏簡化但未勾獨奏簡化，自動改產 Track B 可用的 `solo_novice` / `solo_beginner` 對等簡化譜。
  - 多首（`2..50` 首且總體積 `< 3.5 GiB`）以標準 32-bit `ZIP_STORED` 封裝為單一合輯 `.pianosheet.zip`（`bundle_manifest.json` 亦固定 `ZIP_STORED`）；單首則直接沿用 Schema v1 單曲包。
  - iPad 離線 PWA（`storage_adapter.js`）升級支援 `<input multiple>` 多檔匯入與合輯包 `File.slice()` 逐首切片解壓（**設計目標**：峰值記憶體維持接近單曲匯入水準，而非保證固定上限，避免一次展開整包導致 Safari 分頁 OOM），並提供批次覆蓋單次確認與匯入後可刪除「下載項目」釋放空間的提示。
- **里程碑 3 — 零依賴 QR Code SVG 與獨立唯讀區網快傳伺服器**：
  - 主伺服器維持預設僅綁定 `127.0.0.1`（`desktop.py` 固定綁定 `127.0.0.1`，`ui.py` 預設 `--host 127.0.0.1`），且 `/api/lan-share/*` 強制檢查 `remote_addr` 為 loopback 並驗證 `Host` header 防 DNS rebinding。
  - 點選「📱 QR 傳送到 iPad」時，獨立唯讀快傳伺服器**只綁定使用者選定的單一區網 IPv4**（例如 `192.168.1.88:7861`，不對公用或 VPN 網卡全面綁定 `0.0.0.0`），並啟用 Windows `SO_EXCLUSIVEADDRUSE` / `allow_reuse_address = False` 確保埠被佔用時可靠退回隨機埠 `0`。
  - 使用零外部依賴之純 Python `pianosheet/qr_svg.py`（Version 1–6，ECC Level M，附參考實作 golden 矩陣驗證）即時渲染 SVG QR Code。
  - 網址帶 128-bit 一次性隨機 Token（`http://<SELECTED_LAN_IP>:<PORT>/s/<token>`）；30 分鐘 TTL **自打包完成進入 `ready` 才開始計時**，下載活動會順延 TTL，且有下載連線進行中（`active_downloads > 0`）時自動延後過期不中斷傳輸；關閉（`✕`）彈窗時於頂欄保留 **`📡 區網分享中`** 狀態膠囊，僅在明確點「⏹ 停止分享」、閒置 TTL 到期、或程式結束時關閉監聽埠與清理暫存合輯檔。

### Non-Goals
- 不做網際網路穿透、雲端中繼伺服器或 Tailscale 整合（專注同一個家用 Wi-Fi／區網直傳）。
- 不嘗試從 `https://stringchiang.github.io` 主畫面 PWA 直接以 `fetch()` 跨協定連線 `http://192.168.x.x`（iPadOS WebKit Mixed-Content 安全策略必定阻擋）。
- 不在改歌名時重跑 MuseScore 重新渲染既有原版（無歌詞）PDF（保持改名於毫秒級完成；含歌詞 PDF 快取會立即失效並於下次預覽或匯出預熱時以最新 `.musicxml` 標題重產）。
- 不支援超過 3.5 GiB 的單一 ZIP64 合輯包（改採標準 32-bit ZIP 與上限檢查，避免前端實作複雜易錯的 ZIP64 extra field 解析；超過上限時提示分批傳送）。
- 不在本專案實作點小節跳播、A–B 循環、分手靜音或 MIDI 鍵盤跟彈（已排入專案 2～4）。

### Anti-Goals
- **不可將主管理伺服器（含刪除歌曲、上傳轉檔、歌詞寫入 API）改為預設對區網開放**。
- **不可在 Python 端以 `path.read_bytes()` 或整段 `f.read(length)` 回應大型曲包下載**（統一改用 `werkzeug.utils.send_file(..., conditional=True)` 串流與 Range 續傳）。
- **不可在 iPad 前端對多首合輯包直接呼叫整檔 `file.arrayBuffer()`**（必須走 `File.slice()` 逐首切片解壓）。
- **不可新增任何第三方 Python 套件（`pip`）或 Node/npm 建置依賴**，確保開發環境 `.venv` 與 Windows 免安裝包 `build_portable.py` 零環境變動即可運作。
- **不可讓自動化測試（`selftest_lan`）綁定真實區網 IP 觸發 Windows 防火牆彈窗**（測試一律透過可注入參數綁定 `127.0.0.1`）。

---

## 3. Constraints & Technical Realities

1. **iPadOS HTTPS Mixed-Content 與主畫面 IndexedDB 隔離**：
   - 主畫面離線 PWA 來源為 `https://stringchiang.github.io`，無法在背景 `fetch("http://192.168.x.x:7861/...")`；用 iPad 相機掃描 `http://...` QR Code 會開啟 Safari 分頁（其 IndexedDB 與主畫面 App 隔離）。
   - 標準兩步動線：**① iPad 相機掃 QR Code 於 Safari 一鍵高速下載曲包／合輯包至 iPad「下載項目」 → ② 切回主畫面 PianoStudio 點「📥 匯入曲包」選取剛下載的檔案一次匯入全部歌曲**。
2. **iPad 雙倍暫存空間提醒**：
   - 一個 500–800 MB 的合輯包會同時存在於 iPad「檔案 → 下載項目」與 PWA IndexedDB 中。匯入完成 Toast 與區網下載頁須明確提示使用者「匯入完成後，可至 iPad『檔案 → 下載項目』刪除此壓縮檔以釋放空間」。
3. **Windows 防火牆與網路設定檔**：
   - Windows 防火牆提示與規則是以執行檔（`python.exe` / 桌面版）與網路設定檔（私人／公用）為準，而非僅依埠號；最常見的「掃了打不開」原因是家用 Wi-Fi 被設成「公用網路」或防火牆阻擋私人網路連入。預設埠 `7861` 僅供行為可預期，QR 彈窗須附上簡潔的 3 點連線排查提示（同 Wi-Fi／確認 Windows 設為私人網路與允許防火牆／備援本機下載）。
4. **Windows `SO_REUSEADDR` 行為**：
   - `werkzeug.serving.ThreadedWSGIServer` 預設 `allow_reuse_address = True`，在 Windows 上會導致第二個行程靜默搶佔已開啟的埠而非拋出 `OSError`。快傳伺服器須覆寫為 `allow_reuse_address = False` 並在 `win32` 設定 `socket.SO_EXCLUSIVEADDRUSE`，使埠衝突時確定觸發 fallback 至隨機埠 `0`。
5. **單一來源前端與 PWA 相容**：
   - 所有前端修改維持在 `pianosheet/ui_static/` 單一來源，透過 `.server-only` / `OFFLINE_PWA` 區隔 PC 專屬控制項，並通過 `tools/pwa_builder/build_pwa.py` 與 `verify_pwa.py` 離線驗證。

---

## 4. Approaches Considered

| 方案 | 說明 | 取捨與決策 |
|---|---|---|
| **方案 1（採用）** | **獨立唯讀區網快傳埠（綁定選定單一區網 IP＋Token）＋ 32-bit `ZIP_STORED` 合輯包 ＋ iPad `File.slice` 逐首匯入** | 主程式維持本機 `127.0.0.1`、不向 VPN／公用網卡暴露；iPad 掃碼只需點 **1 次下載**＋回主畫面點 **1 次匯入**即可載入 N 首歌，並以 `File.slice()` 降低峰值記憶體避免 Safari OOM。 |
| **方案 2（捨棄）** | 獨立唯讀區網快傳埠，但只列出 N 個單曲下載按鈕（不做合輯包） | 實作略短，但傳 5～10 首歌時使用者得在 iPad Safari 反覆點擊與確認下載 N 次，體驗瑣碎。 |
| **方案 3（捨棄）** | 直接把整個 PianoStudio 主伺服器改綁 `0.0.0.0:7860` | 無認證暴露刪除與 GPU 轉譜 API 至整個區網，且易讓使用者在 Safari 分頁誤用線上版而非主畫面離線版。 |

---

## 5. Detailed Architecture, Schemas & APIs

### 5.0 每首歌統一作業鎖（消除併發與 TOCTOU 競爭）

新增模組級 per-song 鎖表（於 `pianosheet/score_assets.py` 或 `pianosheet/lan_share.py` 集中提供 `get_song_op_lock(song_id)`）：
- **涵蓋所有讀寫同曲資源的路徑**：
  1. `PATCH /api/songs/<song_id>`（改歌名）→ 以 `acquire(blocking=False)` 取得鎖，失敗立即回 `409 Conflict`（無先檢後寫空窗）。
  2. `DELETE /api/songs/<song_id>`（刪除曲目）→ 同步檢查 `jobs.is_song_active(song_id)`、`pack_jobs.is_song_active(song_id)`、`lan_manager.is_song_active(song_id)` 並以 `acquire(blocking=False)` 持有鎖至刪除完成；失敗立即回 `409 Conflict`。
  3. `PackExportManager`（單曲匯出）與 `LanShareManager`（預熱＋打包）→ 單曲打包一律經由共用 per-song 鎖與一致的 `audio_bitrate="160k"` 呼叫 `export_song_pack()`（或委派給 `pack_jobs` 執行），徹底杜絕兩條執行緒同時寫入 `v2-packs/<song_id>.pianosheet.zip` 與 `.tmp` 檔。
- 同時於 `PackExportManager` 新增 `is_song_active(song_id: str) -> bool`，於 `LanShareManager` 新增 `is_song_active(song_id: str) -> bool`。

---

### 5.1 歌曲就地改名與標題優先序（`PATCH /api/songs/<song_id>`）

- **標題決定優先序（`scan_songs()`、`resolve_song_sources()` 與 `export_song_pack()` 統一呼叫共用 helper `resolve_song_display_title()`）**：
  1. 若 Track B 或 Track A 的 `report.json` 含有 `"custom_title": true`，一律取 `title`（兩者皆有時以 `title_updated_at` 較新者為準）。
  2. 否則若同時有 Track B 與 Track A，取 `track_b/report.json` 的 `title`。
  3. 否則若僅有 Track A，**一律剝除尾端 `" — Piano"` 後綴**（與 `simplify.py` 現有邏輯一致）作為曲目顯示標題。
- **重轉保護（`force=true` 重新轉檔時保留 `custom_title`）**：
  - 在 `_default_pipeline_runner()` 啟動轉換前，若使用者未在表單輸入新 `title` 且既有 `report.json` 標記 `"custom_title": true`，自動沿用該自訂標題並在寫回 `report.json` 後保留 `"custom_title": true` 與原 `"sort_ts"`（若使用者明確輸入新標題則採用新標題）。
- **曲庫排序穩定（改名不跳位）**：
  - 既有 `scan_songs()` 以 `report.json` 的檔案 `mtime` 作為 `updated_ts` 排序。為避免使用者在曲庫連續幫多首歌改名時卡片一直跳回最上方，改名時若 `report.json` 尚未有 `"sort_ts"` 欄位，先寫入改名前的 `mtime` 作為 `"sort_ts"`；`scan_songs()` 改以 `rep.get("sort_ts") or mtime` 作為 `updated_ts` 排序。檔案實際 `mtime_ns` 仍自然前進，確保 `compute_pack_fingerprint()` 立即失效。
- **API 規格**：`PATCH /api/songs/<song_id>`
  - **Request JSON**：`{"title": "安靜 (周杰倫)"}`
  - **驗證**：`song_id` 須通過 `_is_valid_segment(song_id)` 且存在於 `v2-track-a` 或 `v2-track-b`（否則 `404`）；`title` 去除首尾空白與控制字元（`[\x00-\x1f\x7f]`）後長度須為 `1..120` 字元（否則 `400`）。
  - **併發保護**：先查 `jobs.is_song_active(song_id)`，再非阻塞取得 `get_song_op_lock(song_id)`，失敗回 `409 Conflict`。
  - **原子更新範圍**：
    1. Track B / Track A `report.json`：寫入 `"title": new_title`、`"custom_title": true`、`"title_updated_at": <iso8601>`、保留 `"sort_ts"`（原子 tmp + `os.replace`）。
    2. 既有變體 `v2-variants/<song_id>/<vkey>/report.json`：依 `profile` 寫入 `"title": f"{new_title} — {PROFILE_LABELS[profile]}"`、`"custom_title": true`。
    3. 既有基礎 `.musicxml` 檔頂部 `<work-title>` 與 `<movement-title>`（保留原 XML 宣告與 `<!DOCTYPE>`，XML escape 安全替換）：
       - Track A / Track B `.musicxml` → 寫入 `new_title`。
       - 變體 `v2-variants/<song_id>/<vkey>/<song_id>.piano.musicxml` → 寫入 **`f"{new_title} — {PROFILE_LABELS[profile]}"`**（與 `simplify.py` 新產變體一致）。
    4. **含歌詞 PDF 快取失效**：刪除 `v2-lyrics/<song_id>/pdf_cache/*.pdf`，確保下次預覽或匯出預熱時自動以更新後的 `.musicxml` 標題重新產出含歌詞 PDF（既有原版無歌詞 PDF 不在改名時重跑 MuseScore）。
  - **Response JSON (`200`)**：`{"song_id": song_id, "title": new_title}`。

---

### 5.2 曲庫抽屜搜尋、摘要標籤與多選 UI（`index.html`, `style.css`, `app.js`）

- **曲庫頂部工具列（`#drawer-library`）**：
  - **搜尋輸入框**（PC 與 iPad PWA 皆顯示）：`<input id="library-search-input" type="search" placeholder="🔍 搜尋歌名、調性或 BPM..." />`，前端即時比對 `title`、`song_id`、`track_a.key`、`track_b.key`、`bpm`（不分大小寫）。
  - **批次傳送控制組**（僅 `.server-only` PC 顯示）：
    - `<button id="library-select-all-btn">☑ 全選</button>`（針對目前篩選出的歌曲全選／取消全選）
    - `<button id="library-qr-share-btn" class="btn btn-primary small">📱 QR 傳送到 iPad (<span id="library-sel-count">0</span>)</button>`（未勾選任何歌曲時若當前有開啟中的歌曲，預設帶入當前歌曲）。
- **頂欄分享狀態膠囊（`.server-only`）**：
  - 當區網分享處於 `preparing` 或 `ready` 且使用者關閉（`✕`）彈窗時，頂欄顯示可點擊的 **`📡 區網分享中`** 膠囊，點一下即可重新展開 QR 彈窗（不會因收起彈窗就砍斷正在傳送給 iPad 的下載）。
- **曲庫卡片（`.song-card`）增強**：
  - 左側（`.server-only`）：核取方塊 `<input type="checkbox" class="song-sel-check" />`（`stopPropagation` 不觸發切歌）。
  - 中間主區：歌名 → 音樂摘要（`${primaryInfo.key} · ${primaryInfo.meter} · ♩=${primaryInfo.bpm}`，離線 PWA 亦直接讀取 manifest 既有欄位）→ 標籤列（`Track A`、`Track B`、`3軌分軌`、`歌詞 vN`）。
  - 右側按鈕區（`.server-only`）：**`✏️`**（就地編輯或輕量改名對話框，Enter 儲存、Esc 取消）與既有 **`🗑`**。

---

### 5.3 智慧預熱與 32-bit `ZIP_STORED` 合輯包規格（`pianosheet/song_pack.py`）

#### 5.3.1 預熱選項展開規則（`resolve_prewarm_targets`）

前端傳送選項結構（記憶於 `localStorage["pianosheet_ipad_pack_prefs"]`）：
```json
{
  "accomp_novice": true,
  "accomp_beginner": true,
  "solo_simplified": false,
  "white_key": false,
  "lyrics_pdf": true
}
```

對每首被選取的 `song_id`，後端呼叫 `resolve_song_sources(song_id, results_root)` 確認 `has_raw_mid = srcs["raw_transkun_mid"] is not None` 與 `has_ss2 = srcs["ss2_dir"] is not None`：
1. **當 `has_raw_mid == True`（具備 Track A `raw_transkun.mid`）**：
   - 若 `white_key == True`：加入 `("original", "c_am", False)`（註：`("original", "original", False)` 即 `v2-track-a` 本身）。
   - 若 `accomp_novice == True`：加入 `("accomp_novice", "original", True)`；若 `white_key == True` 再加 `("accomp_novice", "c_am", True)`。
   - 若 `accomp_beginner == True`：加入 `("accomp_beginner", "original", True)`；若 `white_key == True` 再加 `("accomp_beginner", "c_am", True)`。
   - 若 `solo_simplified == True`：加入 `("solo_novice", "original", True)` 與 `("solo_beginner", "original", True)`（及 `white_key` 時兩者的 `"c_am"` 版本）。
2. **當 `has_raw_mid == False` 且 `has_ss2 == True`（純 Track B 曲目自動降級）**：
   - Track A 專屬變體（`accomp_*`、`original__c_am`）一律略過不報錯。
   - 若 `solo_simplified == True` **或** `accomp_novice == True`：加入 `("solo_novice", "original", True)`（及 `white_key` 時 `"c_am"`）。
   - 若 `solo_simplified == True` **或** `accomp_beginner == True`：加入 `("solo_beginner", "original", True)`（及 `white_key` 時 `"c_am"`）。
3. **執行預熱與打包**：
   - 在共用 `get_song_op_lock(song_id)` 與 `variant_lock` 保護下，對每項缺漏快取的變體呼叫 `_run_variant(song_id, profile, key_mode, fingering, force=False)`（已有快取則直接跳過）。
   - 若 `lyrics_pdf == True` 且該曲有 `v2-lyrics/<song_id>/lyrics.json`（版本 `rev`）：對該曲所有已存在之基礎譜面（`a_piano`、`b_piano`、`b_leadsheet`）與即將打包的各變體，檢查 `pdf_cache/<prefix>_r<rev>_l1.pdf`；缺漏者呼叫抽取自 `ui.py` 的共用 helper `render_cached_lyrics_pdf(...)` 補齊。
   - 預熱完成後以一致的 `audio_bitrate="160k"` 呼叫 `export_song_pack(song_id, results_root, audio_bitrate="160k")` 取得／更新指紋快取 `v2-packs/<song_id>.pianosheet.zip`。

#### 5.3.2 多首合輯曲包格式（標準 32-bit `ZIP_STORED` Bundle）

- **單首分享（`len(song_ids) == 1`）**：直接提供 `v2-packs/<song_id>.pianosheet.zip`（100% 原生 Schema v1 單曲包）。
- **多首分享（`2 <= len(song_ids) <= 50` 且預計總大小 `< 3.5 GiB`）**：於 `results_root / "v2-packs" / "_bundles" / f"PianoStudio-{len(song_ids)}songs-{session_id}.pianosheet.zip"` 建立標準 32-bit ZIP（`allowZip64=False`，超過 3.5 GiB 事前明確回報錯誤請使用者分批傳送）：
  ```text
  PianoStudio-3songs-<id>.pianosheet.zip
  ├── bundle_manifest.json                       # 固定 compress_type = ZIP_STORED (method 0)
  └── packs/
      ├── <song_id_1>.pianosheet.zip             # 固定 compress_type = ZIP_STORED (method 0)
      ├── <song_id_2>.pianosheet.zip             # 固定 compress_type = ZIP_STORED (method 0)
      └── <song_id_3>.pianosheet.zip             # 固定 compress_type = ZIP_STORED (method 0)
  ```
- **`bundle_manifest.json` 結構**：
  ```json
  {
    "bundle_schema_version": 1,
    "kind": "pianosheet_bundle",
    "app_version": "2.0.0",
    "exported_at": "2026-12-27T10:45:00+08:00",
    "song_count": 3,
    "songs": [
      {
        "song_id": "adele-someone-like-you",
        "title": "Someone Like You (Adele)",
        "arcname": "packs/adele-someone-like-you.pianosheet.zip",
        "size_bytes": 54120384
      }
    ]
  }
  ```
- 設計目標：因內層 MP3/PDF 已壓縮，外層固定 `ZIP_STORED` 幾乎零膨脹，封裝快速且每個內層曲包為連續未壓縮位元組區間，供 iPad `File.slice()` 直接零拷貝切出。

---

### 5.4 零依賴純 Python QR Code SVG 產生器（`pianosheet/qr_svg.py`）

- 實作標準 ISO/IEC 18004 **Byte Mode、錯誤修正等級 M（15% 容錯）**，明確限定支援 **Version 1 至 Version 6**（最高可編碼 **106 bytes** UTF-8；區網分享網址約 50–65 bytes，Version 4-M 為 62 bytes、Version 5-M 為 84 bytes、Version 6-M 為 106 bytes，完全不需 Version 7+ 之 18-bit BCH(18,6) 版本資訊區塊；超過 106 UTF-8 bytes 直接拋出 `ValueError`）。
- 完整實作 GF(256)（本原多項式 `0x11D`）Reed-Solomon 糾錯碼與區塊交錯（Version 5-M / 6-M 含 2 區塊交錯）、Finder / Alignment / Timing / Dark Module 佈局、8 種遮罩（Mask 0..7）四大懲罰分數評選最佳遮罩、15-bit Format Information BCH(15,5) 編碼。
- 輸出單一 `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 N N" shape-rendering="crispEdges">`（含 4 格 Quiet Zone 白邊與合併 `<path>` 深色模組）。

---

### 5.5 獨立唯讀區網快傳伺服器與本機控制 API（`pianosheet/lan_share.py`）

#### 5.5.1 網卡區網 IPv4 偵測（`detect_lan_ipv4s()`）
不使用依賴系統語系的 `ipconfig` 文字解析，純用 Python 標準函式庫實作：
1. 嘗試 UDP socket `connect(("192.0.2.1", 80))` 取得系統預設出站 IP（以 `try / except OSError` 保護完全離線無路由環境）。
2. 結合 `socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)` 收集所有候選 IPv4，僅保留 RFC1918 私有位址（`192.168.0.0/16`、`10.0.0.0/8`、`172.16.0.0/12`），明確排除 loopback `127.*`、link-local `169.254.*` 與 CGNAT `100.64.0.0/10`。
3. 排序規則（並全部列於下拉選單供使用者隨時切換，因應全通道 VPN 佔用預設路由的情境）：
   - 先降低已知虛擬／主機專用子網權重（`192.168.56.*` VirtualBox、`192.168.137.*` Windows ICS、`172.16–31.*` WSL/Docker/Hyper-V）；
   - 非虛擬網段的預設路由 IP 排第 1 → 其餘非虛擬 `192.168.*` → `10.*` → 虛擬網段最後。
4. 若偵測為空，彈窗隱藏 QR Code 並提示連上家用 Wi-Fi，同時保留「⬇ 本機下載曲包」按鈕。

#### 5.5.2 本機控制端點（掛載於主 WSGI `ui.py`，強制 Loopback + Host Header 檢查）
所有 `/api/lan-share/*` 端點強制驗證：
- `req.remote_addr in {"127.0.0.1", "::1"}`
- `Host` header 主機名屬於 `{"127.0.0.1", "localhost", "[::1]"}`（阻擋 DNS rebinding）；不符一律回 `403`。

端點清單：
1. `POST /api/lan-share/start`
   - Body：`{"song_ids": ["..."], "options": {...}, "ip": "<optional_selected_ip>"}`（`1 <= len(song_ids) <= 50`）。
   - 行為：取消舊會話（若無進行中下載即清理舊暫存檔）→ 決定目標綁定 IP（預設為 `detect_lan_ipv4s()[0]`，測試時支援注入 `bind_host="127.0.0.1"`）→ 啟動唯讀 `LanShareServer` **僅綁定該選定 IP**（預設埠 `7861`；繼承 `ThreadedWSGIServer` 並覆寫 `allow_reuse_address = False`，在 `win32` 上於 `bind()` 前設定 `socket.SO_EXCLUSIVEADDRUSE`，確保埠被佔用時可靠拋出 `OSError` 退回隨機埠 `0`）→ 產生 `token = secrets.token_urlsafe(16)`（128-bit）→ 背景預熱＋打包。
   - **TTL 規則**：預熱中不計時；進入 `status == "ready"` 時開始計算 30 分鐘 TTL，每次下載請求會順延過期時間，且當 `active_downloads > 0` 時延後過期直到下載結束。
2. `POST /api/lan-share/switch-ip`
   - Body：`{"ip": "192.168.1.88"}`。將唯讀監聽伺服器重新綁定至新選定的 IP（保留目前進行中或已完成的打包結果與 Token，不重跑預熱），並回傳新的 `share_url` 與 `qr_svg`。
3. `GET /api/lan-share/status`
   - 回傳會話即時狀態（`status`: `"idle" | "preparing" | "ready" | "error"`、`progress`、`active_downloads`、`total_bytes`、`local_download_url`、`ips`、`selected_ip`、`share_url`、`qr_svg`、`expires_at`）。
4. `GET /api/lan-share/download`
   - 透過 `werkzeug.utils.send_file(..., as_attachment=True, download_name=..., conditional=True)` 供 PC 彈窗「⬇ 本機下載曲包」串流下載（支援 Range 續傳與 RFC 5987 UTF-8 檔名）。
5. `POST /api/lan-share/stop`
   - 取消進行中的預熱、作廢 Token、關閉唯讀監聽 socket 並刪除 `_bundles/` 暫存合輯檔。若 `active_downloads > 0` 且未傳 `{"force": true}`，先回傳進行中下載數提醒使用者避免誤砍正在載給 iPad 的檔案；點確認強制停止則立即關閉。

#### 5.5.3 iPad 掃碼開啟的唯讀區網下載頁（綁定於選定區網 IP）
僅開放唯讀路由（其餘 `404`；Token 比對使用 `hmac.compare_digest`，無效／逾時回傳友善繁中 `403` 頁面）：
- `GET /s/<token>`：iPad 大按鈕下載頁（預熱中自動輪詢 `/s/<token>/status` 顯示即時進度；就緒後顯示 **`⬇ 一鍵下載曲包（N 首 · XXX MB）`** 主按鈕、兩步離線匯入教學、匯入後可刪除「下載項目」原壓縮檔釋放空間提醒，以及 `N >= 2` 時可展開的逐首下載備援清單）。
- `GET /s/<token>/status`：唯讀 JSON 進度。
- `GET /s/<token>/download` 與 `GET /s/<token>/song/<song_id>.pianosheet.zip`：一律使用 `werkzeug.utils.send_file(..., as_attachment=True, download_name=..., conditional=True)` 提供串流＋HTTP `Range` `206` 續傳＋ETag＋UTF-8 檔名，並於回應生命週期計數 `active_downloads`（以 `response.call_on_close(...)` 遞減，確保檔案傳輸完畢或連線斷開皆正確歸零）。

---

### 5.6 iPad 離線 PWA `File.slice()` 合輯與多檔匯入（`storage_adapter.js`, `index.html`, `app.js`）

1. **開啟多檔挑選**：`index.html` 的 `<input id="pack-file-input" ... multiple hidden />` 加上 `multiple`。
2. **輕量 32-bit ZIP 檔尾目錄探測器（`inspectPackZip(blob)` in `storage_adapter.js`）**：
   - 只切取檔尾 `blob.slice(Math.max(0, blob.size - 65557))`（最大 ZIP EOCD + 64 KB comment 上限）轉為 `Uint8Array`，由後往前尋找 End of Central Directory 簽章 `0x06054b50`。
   - 若偵測到 ZIP64 標記（`0xFFFFFFFF` / `0xFFFF`），回傳友善錯誤「此合輯檔超過單檔上限，請在電腦端分批傳送」。
   - 依 EOCD 切取 Central Directory `blob.slice(cdOffset, cdOffset + cdSize)` 解析項目清單（檔名、`compressionMethod`、`compressedSize`、`uncompressedSize`、`localHeaderOffset`）。
   - 驗證頂層存在 `bundle_manifest.json`（須 `compressionMethod === 0`，直接以 `compressedSize` 切片後 `TextDecoder` 解析並驗證 `kind === "pianosheet_bundle"`、`bundle_schema_version === 1`）或 `manifest.json`（判定為單曲 Schema v1 曲包）。
3. **逐首序列匯入流程（`PianoStorage.importSongPacks(files, opts)`）**：
   - 展開使用者選取的所有檔案：單曲直接排入；合輯檔針對每個 `packs/<song_id>.pianosheet.zip` 驗證 `compressionMethod === 0` 且 `compressedSize === uncompressedSize`，讀取 30-byte Local File Header（`blob.slice(lhOff, lhOff + 30)`）取得 `fnLen + extraLen`，以 **`blob.slice(lhOff + 30 + fnLen + extraLen, lhOff + 30 + fnLen + extraLen + compressedSize, "application/zip")`** 取得零拷貝子 `Blob`。
   - **批次覆蓋單次確認**：寫入前先查詢 IndexedDB `STORE_SONGS` 已存在清單；若有 `K >= 2` 首歌重複，只詢問一次是否覆蓋更新（單首則維持既有確認行為）。
   - **嚴格序列執行**：以 `for ... await` 一次只解壓並寫入 1 首歌，回報 `"正在匯入 (2/5)：Someone Like You…"`；若其中 1 首損毀，記錄錯誤並繼續匯入其餘歌曲，結束後以 Toast 回報成功首數、失敗清單，並附註「可於 iPad『檔案 → 下載項目』刪除原壓縮檔釋放空間」。

---

## 6. Lifecycle, Error Handling & Edge Cases

- **無洩漏的行程結束清理**：使用模組級 `weakref.WeakSet` 追蹤活躍的 `LanShareManager`，僅註冊**一次** `atexit` 清理函式（避免測試反覆呼叫 `create_app()` 造成 `atexit` 累積）；同時於 `app.close_lan_share` 掛載清理方法，供 `desktop.py` 與 `ui.py` 的 `finally:` 區塊明確關閉監聽埠與清除 `_bundles/` 暫存檔。
- **打包／轉檔／改名／刪歌零競爭**：全面透過共用 per-song 鎖（`get_song_op_lock`）與 `is_song_active()` 保護，杜絕寫入同一 `.pianosheet.zip` 或 TOCTOU 問題。
- **PC 防火牆與連線排查**：QR 彈窗內建清楚提示（同 Wi-Fi／Windows 私人網路防火牆設定／備援本機下載按鈕）。

---

## 7. Implementation Milestones & Verification Gates

本專案拆為三個可獨立驗收的里程碑依序實作：

1. **里程碑 1（曲庫搜尋、摘要與改歌名）**：
   - `PATCH /api/songs/<song_id>`、統一標題解析與 `custom_title`／`sort_ts` 保留、`.musicxml` 標題同步（含變體後綴）與含歌詞 PDF 快取失效、每首歌作業鎖、前端曲庫搜尋框與卡片摘要／改名 UI。
   - 驗收：`selftest_ui` 擴充測試（含改名同步 `.musicxml`、不跳排序、使包指紋與含歌詞 PDF 快取失效、409 鎖定衝突）。
2. **里程碑 2（智慧預熱、合輯曲包與 iPad `File.slice()` 匯入）**：
   - 選項 A 預熱器（含 `raw_transkun.mid` 檢查與純 Track B 降級）、標準 32-bit `ZIP_STORED` 合輯包建立器、iPad `storage_adapter.js` 32-bit EOCD/CD 切片與序列多檔匯入、本機批次下載驗證。
   - 驗收：`node tools/pwa_builder/test_storage_adapter.js`（含 **Anti-OOM Teeth Test**：覆寫外層合輯 `arrayBuffer()` 陷阱確保只對 `slice()` 子區間解壓）＋ `selftest_pack` ＋ `build_pwa.py` & `verify_pwa.py` Playwright 離線多首合輯匯入驗證。
3. **里程碑 3（純 Python QR Code SVG 與獨立唯讀區網快傳伺服器）**：
   - `pianosheet/qr_svg.py`（Version 1–6 ECC-M，以參考實作產生 4 組 golden 矩陣納入 `selftest_lan.py` 逐位比對）。
   - `pianosheet/lan_share.py`（單一選定 IP 綁定、`SO_EXCLUSIVEADDRUSE`、Loopback＋Host header 檢查、`werkzeug.utils.send_file` Range 串流、ready 後計時 TTL＋`active_downloads` 保護、切 IP 重綁不重算、頂欄 `📡 區網分享中` 膠囊與 iPad 下載頁）。
   - 驗收：`python -m pianosheet.selftest_lan`（全程注入 `bind_host="127.0.0.1"` 不跳防火牆視窗）＋全量既有回歸（`selftest_ui`、`selftest_pack`、`selftest_simplify`、`build_pwa.py`、`verify_pwa.py`）全綠。
