# PianoStudio iPad 琴架練琴四件套與譜架專注模式設計規格（Draft v3）

- **Date**: 2026-12-27
- **Status**: Draft v3 (Revised after v1 & v2 Static Codebase Reviews, Pending Approval)
- **Supersedes / Decision Change**:
  - 本規格覆寫（supersede）早期基礎建設規格 [2026-12-26-ipad-offline-pwa-design.md](2026-12-26-ipad-offline-pwa-design.md) 第 2 節「Non-Goals」中暫緩的「A–B 循環、預備拍／節拍提示、藍牙踏板快捷鍵」。
  - **專案編號對齊**：2026-12-26 的 `windows-offline-desktop` 與 `ipad-offline-pwa` 為基礎建設階段（Phase 0，已完成）；2026-12-27 起的練琴體驗升級系列依序為：
    - **練琴升級專案 1（已完成）**：PC 區網 QR Code 直傳 iPad、選項 A 智慧預熱合輯與曲庫搜尋改名（[2026-12-27-lan-qr-transfer-design.md](2026-12-27-lan-qr-transfer-design.md)）。
    - **練琴升級專案 2（本規格）**：iPad／PC 共用練琴四件套（點小節跳播、段落鍵、Web Audio 預備拍 Count-in、A–B 小節循環與樂譜區間高亮）＋ 連續捲動譜架專注模式。
    - **練琴升級專案 3（後續）**：左右手獨立靜音跟練、白鍵／升降調同步變調原曲人聲分軌、首調／固定調簡譜切換。
    - **練琴升級專案 4（後續）**：Casio GP-310 電鋼琴 USB-MIDI 跟彈與等音模式（Wait Mode）。

---

## 1. Intent & Why

練琴升級專案 1 已打通「PC 整理選曲 → QR 區網直傳 → iPad 離線一次匯入」。實際架在 Casio GP-310 電鋼琴譜架上練歌時，仍有四個高頻痛點：
1. **難定位到特定小節**：卡在第 28 小節時無法直接點樂譜跳到該小節重練。
2. **無段落快速跳轉**：想反覆練副歌（Chorus）得手動捲動尋找；舊曲包也希望能免重轉直接顯示段落鍵。
3. **按下播放來不及把手放回琴鍵**：缺少可開關、能自動對齊目標小節拍號與倍速的預備拍（Count-in）。
4. **無法鎖定難段循環、譜面可視面積受限**：缺少 A–B 小節循環與一鍵收折頂欄／控制列的譜架專注模式。

本專案在**不修改後端轉譜管線與 `.pianosheet.zip` Schema v1** 的前提下，透過獨立零依賴前端模組 `pianosheet/ui_static/practice_tools.js` 與 `app.js` 統一播放狀態／入口整合，讓 PC 線上版與 iPad 離線 PWA（含既有舊曲包）同步獲得完整練琴體驗。

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
1. **統一播放路徑、時鐘與入口（前提重構）**：
   - 在 `app.js` 擴充統一狀態查詢 `getActivePlaybackState() -> { t, mode, path, playing }`，同時暴露時間基準 `mode`（`"piano" | "compare"`）與實際音訊路徑 `path`（`"stems_wa" | "stems_media" | "piano_html" | "piano_wa" | "compare_html"`）。
   - 補齊鍵盤左右微調（`ArrowLeft`/`ArrowRight`）使用 `getActivePlaybackState()`，修正原本漏讀 `pianoWa` 的問題。
   - 抽出單一播放入口 `requestPlay()`，所有主播放觸發點（`btnPlay`、鍵盤 `Space`、專注列播放鍵）一律經過它。
2. **點小節跳播（Tap Measure to Seek）**：
   - 點擊 OSMD 樂譜任一小節，立即將游標、鋼琴瀑布流、卡拉 OK 歌詞與主播放時鐘跳至該小節對應起點（`piano` 模式對齊 `score_start_wn`、`compare/stems` 模式對齊該小節發聲區間起點 `audio_start_s`，見 3.1 定義）。
   - **保持原播放狀態**：播放中則從該小節繼續播；暫停中則停在該小節待命。
   - 絕不干擾 PC 端歌詞編輯（`lyrics_ui.js` 已有 bubble-phase `stopPropagation()`，且 `#lyric-popover` 開啟時暫停小節跳播）。
3. **段落鍵（Section Jump Bar）**：
   - 支援含穩定 `id` 與 0-based 閉區間 `[startMeasure, endMeasure]` 的段落模型，解析優先序：
     1. MusicXML `<direction><direction-type><rehearsal>`（純 JS 輕量解析器，無 `DOMParser` 依賴；掃描含 `<rehearsal>` 的第一個 `<part>`；若首個 rehearsal 不在 m.0 則自動補 `0..first-1` 開頭段）。
     2. `lyrics.json` 的 `stanzas`（過濾 `is_unmatched`，優先以 `audio_start_s..audio_end_s` 透過區分起／迄邊界規則的 `syncMap` 重映射至當前譜表，重疊相鄰段落自動收斂不重疊；僅於 grid 一致時才退回 `measure_start/measure_end`）。
     3. 每 8 小節備援分段（`m.1`, `m.9`, `m.17`…）。
4. **Web Audio 預備拍（Count-in）**：
   - 可記憶開關（`localStorage["pianosheet_practice_prefs"]`，預設關閉）。
   - 依**目標小節有效的拍號**（優先 MusicXML 逐小節 `<time>` 變更表 → 曲目／變體 metadata `meter` → 預設 `4/4`；支援任意合法 `N/D`，`6/8`/`9/8`/`12/8` 採三連複拍重音 `[1, 4, ...]`）與**目標小節局部拍長**（以 `active_end_wn - active_start_wn` 計算 `localBpm`，避免 pickup／前導休止小節拍速暴衝）排程 1 小節強弱拍提示音＋中央大字倒數浮層。
   - **所有 `requestPlay()` 入口在使用者手勢同步堆疊最前端先呼叫 `unlockAudioContextSync()`**，若啟用 Count-in 則先 `await` 完成主路徑音訊 buffer／media 預載（以 `playRequestGen` 防取消），備妥後再進入單次提交、無競態的 `resume()` / 120 ms 視覺降級排程器（若排程時刻已過期則安全退回立即 `ctx.currentTime + 0.02` 起音）。
   - 僅於手動從停止／暫停啟動播放時觸發；A–B 自動回跳不重複倒數；倒數中若按暫停／停止／Seek／切歌／切譜面立即以 `gen` 取消。
5. **A–B 小節循環（A–B Loop）**：
   - 工具列 `[A]`、`[B]`、`[🔁]`、`[✕]` ＋區間顯示（如 `m.17–m.24`）。
   - **統一雙模式狀態機**：無論透過點譜（`pickA → pickB`）或播放中即時抓點（`[A]`/`[B]` 或 `[` / `]`），只要兩點皆已設定且 `end < start` 一律自動交換；單點狀態不啟用循環；點譜選完 B 自動啟用循環。
   - **區外操作規則**：循環啟用中若使用者點擊區外小節、段落、拖動進度條或按左右箭頭跳到 `[startSec, endSec]` 之外，自動停用循環（保留 A/B 標記以便點 `[🔁]` 重開）並跳至目標位置。
   - **`wrapInProgress` 保護與分路徑提前量**：在 `transportTick()` **最前端（於所有 `ended`／尾段停止判斷之前）** 攔截 A–B 回跳，並於 `audioPiano` `ended` 與 `stemMasterEl.ended` 檢查 `wrapInProgress` 防止最後一小節被誤停。
6. **譜架專注模式（Stand Focus Mode，連續捲動極簡版）**：
   - 維持連續捲動、不在樂譜上覆蓋左右翻頁點擊區。
   - 啟用 `body.stand-focus-mode` 時隱藏 `.topbar`、`#song-header-card`、`#stem-mixer-card`、`.preview-mode-bar`，改以頂部彈性換行 `#stand-focus-bar`（`min-height: 44px` 粗指觸控目標＋安全區留白）提供核心控制，讓 `#stage-workspace` 佔滿剩餘 `100dvh`。
   - **手動捲動保護**：無論是 `PageUp`/`PageDown`（平滑捲動 80% 視窗）或使用者實際捲動 `#osmd-wrap`（`wheel`、`touchmove` 位移 `>= 8px` 或非程式觸發的 `scroll`；單純點擊小節的 `pointerdown` 不會觸發），皆呼叫 `notifyManualScroll()` 暫停自動跟隨 4 秒，避免被 `scrollCursorIntoView()` 拉回。

### Non-Goals / Anti-Goals
- 不實作左右點擊翻頁熱區、全程連續節拍器伴奏、或驗證面板 `audioCompare` 的 A–B／Count-in。
- 不修改後端轉譜管線與曲包 Schema v1；零新增第三方 JS/CSS 套件或 npm 建置；JS/CSS 內禁止出現 `/static/` 字面字串。
- 不可讓高亮層或倒數浮層攔截點擊（一律 `pointer-events: none`），且不可在深色模式下被 `filter: invert(...)` 反色。

---

## 3. Technical Architecture & Exact Contracts

### 3.1 播放路徑支援矩陣、時間基準與休止小節定義

| 播放路徑 (`path`) | `mode` | 點小節／段落 | Count-in 起音契約 | A–B 回跳提前量 (`leadWallSec`) 與預期延遲 |
|---|---|---|---|---|
| `stems_wa`（3-Stem 1.0x WebAudio） | `"compare"` | ✅ 支援 | ✅ 精準排程 `onDone(audioStartCtxTime)`（誤差 < 10 ms） | `0.03s`（~20–30 ms 重啟間隙） |
| `stems_media`（3-Stem 非 1.0x MediaElement） | `"compare"` | ✅ 支援 | ✅ 倒數結束即觸發 `.play()`（瀏覽器起音 ~20–80 ms） | `0.08s`（受 `seeked` 延遲 ~50–250 ms，含 `wrapInProgress` 抑制誤停） |
| `piano_wa`（合成琴譜 iPadOS WebAudio 備援） | `"piano"` | ✅ 支援 | ✅ 精準排程 `onDone(audioStartCtxTime)`（誤差 < 10 ms） | `0.03s`（~20 ms 重啟間隙） |
| `piano_html`（合成琴譜 HTMLAudio） | `"piano"` | ✅ 支援 | ✅ 倒數結束即觸發 `.play()`（瀏覽器起音 ~20–80 ms） | `0.08s`（受 `seeked` 延遲 ~50–250 ms，含 `wrapInProgress` 與 `ended` 保護） |
| `compare_html`（驗證面板 `audioCompare`） | `"compare"` | 點小節切回主路徑 | ❌ 不啟用 | ❌ 不啟用（`transportTick` 略過 A–B 攔截） |

**時間基準與三類邊界明確區分**：
1. **`"piano"` 模式（均勻拍速基準）**：
   - 使用 **`bpm = Number(syncMap.bpm) || 120`**（與既有 `app.js:1180-1185` `timeToWholeNotes(t, "piano")` 完全一致，確保嚴格互逆，不混用 `bpm_raw`）。
   - 小節完整邊界秒數：`score_start_wn * (240.0 / bpm)` 至 `score_end_wn * (240.0 / bpm)`。
2. **`"compare"` 模式（實錄音訊區間基準）**：
   - 每個小節 `m` 在 `syncMap.measures` 中記錄完整樂譜邊界 `score_start_wn..score_end_wn`、發聲區間 `active_start_wn..active_end_wn`，以及對應的實錄音訊區間 `audio_start_s..audio_end_s`（含前導／尾隨休止的小節如 pickup m.0，其 `audio_start_s` 對應 `active_start_wn` 的實際發聲起點）。
   - 點擊小節或 A–B 循環於 `"compare"` 模式下，實際 transport seek position 明確定義為該小節的 `audio_start_s`（結尾為 `audio_end_s`）。
3. **缺少 `syncMap` 的舊曲包／邊界備援**：
   - 正常 Schema v1 曲包皆含 `sync_map.json`；若遇極端缺少 `syncMap` 或 `measures` 為空的舊曲目，在 OSMD 渲染完成後由 `synthesizeFallbackSyncMap(measureCount, bpm, meter)` 產生均勻小節表，確保點小節、段落與 A–B 仍可運作；若連小節數也為 0 則自動停用相關按鈕不報錯。

### 3.2 獨立模組介面：`pianosheet/ui_static/practice_tools.js`

以 UMD/IIFE 掛載於 `window.PianoPractice`，並透過 CommonJS `module.exports` 匯出所有純函式供 `tools/pwa_builder/test_practice_tools.js` 在無 `DOMParser` 的 Node.js 環境執行 100% 單元測試。

#### 純邏輯函式（Zero-DOM, Zero-Dependency）
1. **`parseMeterBeats(meterStr) -> { valid: boolean, beats: number, beatUnit: number, beatWn: number, accentBeats: number[] }`**
   - 支援任意合法 `N/D`（`1 <= N <= 16`、`D ∈ {1, 2, 4, 8, 16}`）：`beatWn = 1 / D`。
   - 複拍（`D === 8 && N >= 6 && N % 3 === 0` 如 `6/8`, `9/8`, `12/8`）重音設為 `[1, 4, ...]`（第 1 拍強音 1000 Hz、次重音 860 Hz、弱拍 720 Hz）；其餘合法拍號重音為 `[1]`。
   - 若 `meterStr == null || meterStr === ""` 回傳預設 `4/4`（`valid: true`）；若傳入無法解析或超範圍的非空拍號字串，回傳 `{ valid: false, ... }` 供上層停用 Count-in 並提示，絕不靜默錯用 4/4。
2. **`resolveMeterForMeasure(measureIdx, timeSignatures, fallbackMeterStr) -> string`**
   - 在 `timeSignatures`（按 `measureIndex` 遞增）中找最後一筆 `ts.measureIndex <= measureIdx` 回傳 `f"{ts.beats}/{ts.beatType}"`；無符合項目時退回 `fallbackMeterStr`（曲目 metadata），再退回 `"4/4"`。
3. **`computeBeatDurationSec({ syncMap, measureIdx, mode, beatWn, speed }) -> number`**
   - 基準 BPM：`baseBpm = Number(syncMap?.bpm_raw || syncMap?.bpm) || 120`。
   - 若 `mode === "compare"` 且 `syncMap?.measures?.[measureIdx]` 存在：
     - 取 **`activeSpanWn = Number(m.active_end_wn) - Number(m.active_start_wn)`** 與 `audioSpan = Number(m.audio_end_s) - Number(m.audio_start_s)`（對齊 `pianosheet/common.py:261-271` 之 `MeasureInfo.local_bpm` 公式！）。
     - 僅當 `activeSpanWn >= 0.25 && audioSpan >= 0.1` 時計算 `localBpm = clamp((activeSpanWn * 240.0) / audioSpan, 30, 260)`；否則（例如前導休止 0.875 的極短 pickup 小節）安全退回 `baseBpm`。
   - 若 `mode === "piano"`：使用 `localBpm = Number(syncMap?.bpm) || 120`。
   - 回傳 `(beatWn * (240.0 / localBpm)) / Math.max(0.25, Number(speed) || 1.0)`。
4. **`measureToTransportSec(syncMap, measureIdx, mode, edge = "start") -> number | null`**
   - 若 `!syncMap || !Array.isArray(syncMap.measures) || syncMap.measures.length === 0`，回傳 `null`。
   - `const idx = Math.max(0, Math.min(syncMap.measures.length - 1, Math.floor(Number(measureIdx) || 0)))`，取 `const m = syncMap.measures[idx]`。
   - `mode === "piano"`：`(edge === "end" ? m.score_end_wn : m.score_start_wn) * (240.0 / (Number(syncMap.bpm) || 120))`。
   - `mode !== "piano"`：`edge === "end" ? m.audio_end_s : m.audio_start_s`。
5. **`transportSecToMeasureIndex(syncMap, sec, mode, boundary = "start") -> number`**
   - 空 `measures` 回傳 `-1`。
   - `boundary === "start"`：使用半開區間 `sec < end - 1e-4`（相鄰小節共享邊界時間時歸屬後一小節起點）。
   - `boundary === "end"`：使用閉區間 `sec <= end + 1e-4`（共享邊界時間歸屬前一小節結尾）。
6. **`parseMusicXmlMeta(xmlText) -> { timeSignatures: Array<{ measureIndex: number, beats: number, beatType: number }>, rehearsals: Array<{ measureIndex: number, label: string }> }`**
   - 純 JS 字串／正規表達式解析，明確限定於 PianoStudio 產出的 MusicXML 子集（無 `DOMParser` 依賴）：
     - 掃描所有 `<part ...>...</part>` 區塊：`<timeSignatures>` 取自第一個含 `<time>` 的 `<part>`；`<rehearsals>` 取自第一個含 `<rehearsal>` 的 `<part>`（避免多 part 重複計算或漏讀非第一 part 的排練記號）。
     - 在選定的 `<part>` 內以 0-based 出現序號 `measureIdx` 走訪 `<measure ...>...</measure>`，擷取每次 `<time><beats>N</beats><beat-type>D</beat-type></time>` 與 `<direction>...<direction-type>...<rehearsal ...>TEXT</rehearsal>`（解碼 `&amp;/&lt;/&gt;/&quot;/&apos;` 實體並去重排序）。
7. **`extractSections({ xmlText, syncMap, lyricsData, totalMeasures, lyricsGridMatches = false }) -> Array<{ id: string, label: string, startMeasure: number, endMeasure: number, source: "rehearsal" | "lyrics" | "bars" }>`**
   - `nMeasures = totalMeasures || syncMap?.measures?.length || 0`；`nMeasures <= 0` 回傳 `[]`。
   - **順位 1（`<rehearsal>`）**：由 `parseMusicXmlMeta(xmlText).rehearsals` 產生；若第一筆 `measureIndex > 0` 自動補一段 `{ id: "rehearsal_intro_0", label: "Intro", startMeasure: 0, endMeasure: first - 1, source: "rehearsal" }`；其餘各段 `endMeasure = next.startMeasure - 1`（末段 `nMeasures - 1`），`id = "rehearsal_" + startMeasure + "_" + i`。
   - **順位 2（`lyricsData.stanzas`）**：過濾 `st.is_unmatched === true`；每筆 stanza 優先使用 `Number.isFinite(st.audio_start_s)` 搭配 `syncMap` 以 `boundary="start"` 反查 `startMeasure`，若有 `Number.isFinite(st.audio_end_s)` 則以 `boundary="end"` 反查 `endMeasure`（否則等於 `startMeasure`）；無 `audio_start_s` 時僅當 `lyricsGridMatches === true` 才採用 `st.measure_start / st.measure_end`；依 `startMeasure` 排序後收斂重疊（若 `prev.endMeasure >= curr.startMeasure && curr.startMeasure > prev.startMeasure`，設 `prev.endMeasure = curr.startMeasure - 1`）；穩定 ID `stanza_${st.id || i}`。
   - **順位 3（8 小節備援）**：每 8 小節一段（`bars_${start}`）。
8. **`synthesizeFallbackSyncMap(measureCount, bpm = 120, meterStr = "4/4") -> dict`**
   - 當舊曲目缺少 `syncMap` 但已有 OSMD 小節數時，產生與 `sync_map.json` 同結構之均勻小節映射表。
9. **`hitTestMeasureBoxes(boxes, x, y, tolerancePx = 8) -> number`**
   - `boxes` 元素為 `{ measureIndex, systemIndex, x, y, width, height }`；先精準命中，再於 `tolerancePx`（coarse `14px` / fine `8px`）內找最近矩形，未命中回傳 `-1`。
10. **`createAbLoopState()`**
    - 狀態：`{ startMeasure: null, endMeasure: null, enabled: false, pickMode: "none", wrapInProgress: false }`。
    - 統一正規化：無論 `applyMeasurePick(mIdx)` 或 `setPointFromMeasure("A"|"B", mIdx)`，只要 `startMeasure !== null && endMeasure !== null && endMeasure < startMeasure` 即自動交換。
    - `shouldWrap({ currentSec, syncMap, mode, path, speed = 1.0 }) -> { wrap: boolean, targetSec: number }`：
      - 若 `!enabled || wrapInProgress || path === "compare_html"` → `{ wrap: false, targetSec: 0 }`。
      - 取 `startSec`、`endSec`，驗證兩者皆有限數字且 `endSec > startSec`。
      - 若 `currentSec < startSec - 0.25`（已被跳離區間前）→ `{ wrap: false, targetSec: 0 }`。
      - `leadWallSec = (path === "stems_wa" || path === "piano_wa") ? 0.03 : 0.08`，`sourceLead = Math.max(0.015, leadWallSec * Math.max(0.25, speed))`。
      - 若 `currentSec >= endSec - sourceLead` → `{ wrap: true, targetSec: startSec }`。

#### 瀏覽器端幾何、音訊與生命週期控制器
11. **`extractOsmdMeasureBoxes(osmd, stageInnerEl) -> Array<{ measureIndex, systemIndex, x, y, width, height }>`**
    - `app.js` 在 `new OpenSheetMusicDisplay(...)` 後、**呼叫 `osmd.load()` 之前**即設定：
      - `osmd.EngravingRules.RenderMultipleRestMeasures = false`
      - `osmd.EngravingRules.AutoGenerateMultipleRestMeasuresFromRestMeasures = false`
      （並於 `osmd.load()` 後再次確認），確保 `MeasureList` 與 `syncMap.measures` 維持 0-based 1:1 對應（直接以 `MeasureList` 索引 `idx` 作為 `measureIndex`，避免 pickup 小節號 0 被 `||` 誤判）。
    - 計算座標相對於 `.osmd-stage-inner`（非 `#osmd-container`，避免深色模式 `filter: invert(...)` 反色）：走訪每個 `GraphicalMeasure` 的 VexFlow stave SVG group（或退回 `PositionAndShape` 搭配實際 SVG `viewBox` 與 `svg.getBoundingClientRect()` 換算），依 `(measureIndex, systemIndex)` 合併同系統高音／低音譜表，絕不跨系統合併。
12. **`createCountInScheduler(getAudioCtxFn)`**
    - `start({ beats, beatDurationSec, accentBeats, onTick, onDone, onCancel })`：
      - 遞增 `myGen = ++gen` 與單次提交鎖 `committed = false`。
      - 若 `ctx && ctx.state === "running"` 立即採 WebAudio 模式排程 `beats` 下脈衝（強拍 1000 Hz / 複拍次強 860 Hz / 弱拍 720 Hz），於最後一拍結束前 ~25 ms 呼叫 `onDone(t0 + beats * beatDurationSec)`（WebAudio 路徑可精準 `start(audioStartCtxTime)`；HTMLAudio 路徑於倒數結束呼叫 `.play()`）。
      - 若 `ctx && ctx.state !== "running"`，讓 `ctx.resume()` 與 120 ms timer 競速，**先完成者以 `committed = true` 單次鎖定模式**（`resume` 成功走 WebAudio；超時走純視覺降級並傳 `degraded: true` 供 UI 提示「已改用靜音視覺倒數」），絕不雙重排程。
      - `cancel()` 遞增 `gen`、立即停止所有排程 oscillator 與 timer 並觸發 `onCancel()`。
13. **Score Lifecycle（世代號防護）**：
    - `practiceCtrl.onScoreReset()`：切歌／切譜面／切難度變體前立即呼叫，遞增 `scoreGen`、取消 Count-in、清除 A–B 狀態與高亮層、清空小節座標快取。
    - `practiceCtrl.onScoreRendered(expectedRenderToken, xmlText, lyricsData)`：OSMD 渲染完畢後檢查 token 相符才重建小節框、段落鍵與 A–B 高亮；視窗 `ResizeObserver`、縮放滑桿與專注模式切換時以同一 `scoreGen` 重算幾何與高亮。

### 3.3 單一全域快捷鍵與 `Esc` 優先序（整合於 `app.js`）
- 單一 bubble-phase `document.addEventListener("keydown", ...)`（不使用 capture phase，保留 `lyrics_ui.js` 的 `stopPropagation()`）。
- 忽略 `e.ctrlKey || e.metaKey || e.altKey` 及焦點在 `INPUT` / `TEXTAREA` / `SELECT` / `isContentEditable`。
- **`Space`**：若焦點在 `<button>` 上，保留按鈕原生行為不劫持（滑鼠／觸控點擊控制列按鈕後主動 `blur()`，確保一般操作下按 `Space` 皆控制播放／暫停）。
- **`Escape` 優先序**：`#lyric-popover` → `#rename-modal` → `#delete-modal` → `#lan-share-modal` → `#download-menu` → 退出譜架專注模式 → 取消預備拍／停止播放。
- **`PageUp` / `PageDown`**：平滑捲動 `#osmd-wrap` ±80% 視窗高度並呼叫 `notifyManualScroll()` 暫停自動捲動 4 秒。
- **`ArrowLeft` / `ArrowRight`**：由 `getActivePlaybackState()` 取得當前秒數（含 `pianoWa`）微調 ±5 秒（若超出啟用中的 A–B 區間則停用循環保留標記）。
- **`[` / `]` / `L` / `C` / `F`**：即時設 A、設 B、開關 A–B 循環、開關預備拍、開關專注模式。

---

## 4. UI Layout & Dark-Mode Safe Overlay

- `#osmd-wrap` 內部改為：
  ```html
  <div id="osmd-stage-inner" class="osmd-stage-inner">
    <div id="osmd-container"></div>
    <div id="practice-ab-overlay" class="practice-ab-overlay" aria-hidden="true"></div>
  </div>
  ```
  `.osmd-wrap.sheet-dark #osmd-container` 的反色濾鏡只套用在 `#osmd-container`，兄弟節點 `#practice-ab-overlay` 維持自然半透明青色高亮且隨 `#osmd-wrap` 自然捲動。
- `#stand-focus-bar` 與 `.practice-bar` 皆採 `flex-wrap: wrap`，於 768px iPad 直向不橫向溢出，於 `@media (pointer: coarse)` 統一 `min-height: 44px; min-width: 44px`，專注模式頂部預留 `env(safe-area-inset-top)` 不遮擋樂譜。
- `#osmd-wrap` 綁定被動 `wheel` 與 `touchmove`（垂直位移 `>= 8px`）監聽器（搭配程式自動捲動旗標，單純點擊小節的 `pointerdown` 不觸發）呼叫 `notifyManualScroll()`，使用者手動捲譜後暫停自動跟隨 4 秒。

---

## 5. Verification Plan & Real-Device Release Gate

### 5.1 自動化驗證（CI / 本機回歸）
1. **Node 單元測試**（`node tools/pwa_builder/test_practice_tools.js`）：
   - 拍號與局部拍速：4/4、3/4、2/4、6/8 `[1,4]`、無效拍號回報 `valid: false`；`taeyang-nun-ko-ib` 風格 `leading_rest=0.875` pickup 小節不暴衝 260 BPM；`piano` 模式使用 `syncMap.bpm` 與 `timeToWholeNotes` 嚴格互逆。
   - MusicXML 輕量解析：多 `<part>`、m.61 `2/4` → m.62 `4/4` 變拍號、`<rehearsal>` XML 實體、開頭自動補 Intro。
   - 段落模型：`lyrics.json` `stanzas`（含 `is_unmatched` 過濾、共享邊界 `start`/`end` 區分、相鄰重疊 stanza 收斂、跨 `syncMap` 重映射、grid 不符安全降級 8 小節）。
   - A–B 狀態機：點譜與即時抓點雙模式 `B < A` 自動交換、區外點擊不誤觸 wrap、分路徑 `leadWallSec`（0.03s vs 0.08s）與 `wrapInProgress` 抑制。
   - 座標命中：同系統合併、跨系統獨立、coarse 14px vs fine 8px、pickup 索引 0 正確命中。
2. **後端／靜態自測**（`selftest_ui` `_test_21_practice_tools_wiring`）：驗證 `/static/practice_tools.js` 200 OK、腳本順序、DOM IDs、`.osmd-stage-inner` 結構與零 `/static/` 字面。
3. **PWA 建置與 Chromium Edge Playwright 視窗驗證**（`build_pwa.py --self-test`、`build_pwa.py --verify`、`.venv-guide\Scripts\python.exe tools\pwa_builder\verify_pwa.py`）：
   - 定位為 Chromium Edge 1024×768 / 768×1024 離線邏輯與 PC 互動驗證：點小節跳播、段落鍵、A–B 選點與高亮、預備拍開關、專注模式進出、零 console error／零 `/api/*`、PC 歌詞編輯不衝突。

### 5.2 真實 iPadOS 硬體 Release Gate（上線前必測）
- [ ] iPadOS 主畫面離線 PWA 開啟預備拍後點播放：同步解鎖 `AudioContext`（含 `navigator.audioSession.type = "playback"` feature detection）正常發聲；倒數期間按暫停／停止／Seek／切歌皆立即取消且無殘留音訊重疊。
- [ ] 含中途變拍號（如 4/4 → 2/4 → 4/4）與 pickup 前導休止曲目，在不同小節啟動 Count-in 拍數與速度正確。
- [ ] 3-stem 1.0x、非 1.0x（0.75x）與合成琴譜（含最後一小節）A–B 循環連續回跳 5 輪以上不卡死、不被誤停。
- [ ] 缺少 `sync_map.json` 的舊曲包透過備援均勻映射仍可點小節與 A–B 循環。
- [ ] iPad 橫向與直向（768px）進入譜架專注模式：`#stand-focus-bar` 不溢出、不遮擋 Safe Area；深色模式下 A–B 高亮框不反色；手指滑動捲譜與藍牙踏板 `PageUp`/`PageDown` 不會立刻被自動捲動拉回、`Space` 正確播放／暫停。
