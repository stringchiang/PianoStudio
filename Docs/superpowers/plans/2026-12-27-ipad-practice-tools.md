# PianoStudio iPad 琴架練琴四件套與譜架專注模式 Implementation Plan (v2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> **Basalt Dispatch Constraint:** Basalt is a local single-slot inference server (`mistral5` loaded); dispatch **one self-contained task at a time**, with Main Agent acting as 主控／驗收 (reviewing output, fixing edge cases, running TDD RED→GREEN and full suite verification).

**Goal:** 在不修改後端轉譜與曲包 Schema v1 的前提下，透過獨立零依賴模組 `pianosheet/ui_static/practice_tools.js` 與 `app.js` 統一播放時鐘／入口整合，交付點小節跳播、段落鍵、Web Audio 逐小節變拍號預備拍（Count-in）、A–B 小節循環（含深色模式安全分系統高亮與 `wrapInProgress` 防誤停），以及連續捲動譜架專注模式。

**Architecture:** 將所有純邏輯（拍號與局部 `active_wn` 拍速換算、`piano` vs `compare` 雙時間基準、無 `DOMParser` 的 MusicXML `<time>`／`<rehearsal>` 解析、`lyrics.json` `stanzas` 跨 `syncMap` 映射與重疊收斂、備援 `syncMap`、分系統座標命中、A–B 狀態機）與瀏覽器控制器（OSMD SVG 座標擷取、無競態 `CountInScheduler`、生命週期 `scoreGen`）置於 `pianosheet/ui_static/practice_tools.js`；在 `app.js` 抽出 `getActivePlaybackState()`、`prepareActiveTransportForCountIn()`、`requestPlay()`、`wrapInProgress` 自動結束抑制（不阻擋使用者主動停止）與單一 bubble-phase `keydown` 橋接；在 `index.html` / `style.css` 新增 `.osmd-stage-inner`（避免深色反色濾鏡影響高亮層）、`.practice-bar` 與 `#stand-focus-bar`。

**Tech Stack:** Vanilla ES6+ JavaScript（UMD/IIFE + CommonJS `module.exports`）、Web Audio API、OpenSheetMusicDisplay 3.0.0（SVG backend）、Node.js（單元測試與語法檢查）、Python 3.11 + Werkzeug（`STATIC_ALLOWED_FILES` 與 `selftest_ui`）、Playwright (Chromium Edge)。

**Spec:** [Docs/superpowers/specs/2026-12-27-ipad-practice-tools-design.md](../../specs/2026-12-27-ipad-practice-tools-design.md)（Draft v3）

## Global Constraints

- 零新增第三方 Python (`pip`) 或 Node/npm 建置依賴，維持 `pianosheet/ui_static/` 單一來源。
- `practice_tools.js`、`app.js`、`style.css` 內禁止出現任何 `/static/` 字面字串（維持 PWA 子路徑相容）。
- `measureToTransportSec(..., "piano")` 一律使用 `Number(syncMap.bpm) || 120`（與 `timeToWholeNotes(t, "piano")` 嚴格互逆，不混用 `bpm_raw`）；`computeBeatDurationSec()` 依 `active_end_wn - active_start_wn` 計算局部 BPM，且 `activeSpanWn < 0.25` 或 `audioSpan < 0.1` 時退回曲目 `baseBpm`。
- `osmd.EngravingRules.RenderMultipleRestMeasures = false` 與 `AutoGenerateMultipleRestMeasuresFromRestMeasures = false` 必須在 `osmd.load()` 前設定（並於 `load()` 後確認），以維持 `MeasureList` 0-based 索引與 `syncMap.measures` 1:1 對應（不以 `gm.MeasureNumber || idx + 1` 誤判 pickup 小節 0）。
- `#practice-ab-overlay` 必須與 `#osmd-container` 為 `.osmd-stage-inner` 內的兄弟節點（`pointer-events: none`），不被深色模式 `.osmd-wrap.sheet-dark #osmd-container { filter: invert(...) }` 反色。
- 所有 `requestPlay()` 入口必須在使用者手勢同步堆疊最前端呼叫 `unlockAudioContextSync()`；啟用 Count-in 時先 `await prepareActiveTransportForCountIn()`（以 `playRequestGen` 防取消）再排程倒數，若起音時刻已過期則安全降級為 `ctx.currentTime + 0.02`；`CountInScheduler` 之 `resume()` 與 120 ms fallback 以 `committed` 單次鎖定防止雙重排程。
- `wrapInProgress` **僅抑制**自動 `ended`／`duration` 停止，**絕不阻擋**使用者主動停止／暫停／切歌／切譜面（這些操作優先取消 `wrapInProgress` 與 Count-in）。
- 手動捲動抑制僅由 `PageUp`/`PageDown`、`wheel`、`touchmove`（垂直位移 `>= 8px`）觸發；單純點擊小節或按鈕的 `pointerdown` 不觸發抑制。
- 所有面向使用者文案採繁體中文（zh-TW），粗指觸控熱區 `@media (pointer: coarse)` 皆 `min-height: 44px; min-width: 44px`；保留既有全部自測套件 100% PASS。

## Review Focus

1. 含前導休止 pickup（0-based index 0 `leading_rest: 0.875`、`activeSpanWn = 0.125`）與中途變拍號（MusicXML 1-based m.61 → m.62，即 0-based index 60 `2/4` → index 61 `4/4`）→ `computeBeatDurationSec` 不暴衝 260 BPM、`resolveMeterForMeasure` 準確切換 2 拍／4 拍（Task 1）。
2. `CountInScheduler` 在 `AudioContext.resume()` 競態、倒數中多次 `start()` 或已排程 oscillator 後 `cancel()` → 單次 `committed` 鎖與 `gen` 世代號確保絕不雙重排程，且已排程 oscillator 立即停止、`onDone` 永不殘留觸發（Task 2）。
3. A–B 循環涵蓋最後一小節且於 `piano_html`／`stems_media` 路徑下 → `wrapInProgress` 在 `transportTick` 與 `ended` 事件抑制自動誤停；但使用者在 wrap 期間按停止／暫停／切歌時仍立刻停止並清除 `wrapInProgress`（Task 4）。
4. 外部 seek（進度條拖曳、箭頭 ±5s、點區外小節／段落、切換播放模式或倍速）→ 統一經由 `notifyExternalSeek()` 取消 Count-in 並於超出 `[startSec, endSec]` 時停用 A–B 循環保留標記；單純點擊小節不觸發 4 秒捲動抑制（Task 4）。
5. 深色模式切換＋視窗縮放／旋轉＋PC 歌詞編輯 → `#practice-ab-overlay` 不被反色濾鏡影響、PC 點擊歌詞音節不誤觸小節跳播、`Escape` 依 `#lyric-popover` → modals → menu → 退出專注 → 取消預備拍／停止播放順序精準收斂（Task 3、Task 4）。

---

## File Structure

- **Create:** `pianosheet/ui_static/practice_tools.js` — 獨立 UMD/IIFE 模組（`window.PianoPractice` + CommonJS `module.exports`）。
- **Create:** `tools/pwa_builder/test_practice_tools.js` — Node 單元測試套件（純邏輯全覆蓋＋`CountInScheduler` 競態／取消／oscillator 停止測試）。
- **Modify:** `pianosheet/ui.py` — `STATIC_ALLOWED_FILES` 新增 `"practice_tools.js"`。
- **Modify:** `pianosheet/ui_static/index.html` — 載入 `practice_tools.js`（早於 `app.js`）、新增 `.osmd-stage-inner` + `#practice-ab-overlay` + `#practice-countin-overlay`、`.practice-bar` 與 `#stand-focus-bar`。
- **Modify:** `pianosheet/ui_static/style.css` — `.practice-bar`、`#stand-focus-bar`、`body.stand-focus-mode`、`.osmd-stage-inner`、`.practice-ab-rect`、`#practice-countin-overlay` 與 `@media (pointer: coarse)` 44px 規則（零 `/static/` 字面）。
- **Modify:** `pianosheet/ui_static/app.js` — `getActivePlaybackState()`、`prepareActiveTransportForCountIn()`、`requestPlay()`、`wrapInProgress` 保護（與使用者停止優先權）、所有外部 seek 接線 `notifyExternalSeek()`、全路徑 `onScoreReset()`、OSMD 雙多小節休止旗標、單一 bubble-phase `keydown` 與真捲動偵測。
- **Modify:** `pianosheet/selftest_ui.py` — 新增 `_test_21_practice_tools_wiring`。
- **Modify:** `tools/pwa_builder/verify_pwa.py` — 擴充離線 Playwright 行為驗證（點小節跳播驗證時間變化、段落鍵跳轉驗證、A–B 循環高亮與回跳驗證、Count-in 倒數與取消驗證、專注模式進出與不溢出、離線零 `/api/*` 與零 `/files/*`）。

---

### Task 1: Pure Logic Core in `practice_tools.js` & Comprehensive Node Unit Tests

**Files:**
- Create: `pianosheet/ui_static/practice_tools.js`（純邏輯核心＋UMD/CJS 匯出）
- Create: `tools/pwa_builder/test_practice_tools.js`

**Interfaces:**
- Consumes: 僅標準 JavaScript（無 DOM、無 `DOMParser`）。
- Produces（`window.PianoPractice` 與 `module.exports`）:
  - `parseMeterBeats(meterStr) -> { valid: boolean, beats: number, beatUnit: number, beatWn: number, accentBeats: number[] }`
  - `resolveMeterForMeasure(measureIdx: number, timeSignatures: Array<{ measureIndex: number, beats: number, beatType: number }>, fallbackMeterStr: string | null) -> string`
  - `computeBeatDurationSec({ syncMap, measureIdx, mode, beatWn, speed }) -> number`
  - `measureToTransportSec(syncMap, measureIdx, mode, edge = "start") -> number | null`
  - `transportSecToMeasureIndex(syncMap, sec, mode, boundary = "start") -> number`
  - `parseMusicXmlMeta(xmlText) -> { timeSignatures, rehearsals }`
  - `extractSections({ xmlText, syncMap, lyricsData, totalMeasures, lyricsGridMatches }) -> Array<{ id, label, startMeasure, endMeasure, source }>`
  - `synthesizeFallbackSyncMap(measureCount, bpm = 120, meterStr = "4/4") -> { bpm: number, bpm_raw: number, measures: Array }`（`bpm` 來源為曲目 metadata `bpm` 否則預設 `120`）
  - `hitTestMeasureBoxes(boxes, x, y, tolerancePx = 8) -> number`
  - `createAbLoopState()`（`beginPickA`, `beginPickB`, `applyMeasurePick`, `setPointFromMeasure`, `setRange`, `toggleEnabled`, `clear`, `setWrapInProgress`, `isWrapInProgress`, `shouldWrap`, `getState`）

- [ ] **Step 1: Write failing Node unit tests in `tools/pwa_builder/test_practice_tools.js`**

覆蓋所有契約與邊界：
1. `parseMeterBeats`：`"4/4"`, `"3/4"`, `"2/4"`, `"6/8"`（`[1, 4]`）, `"9/8"`（`[1, 4, 7]`）, `"5/4"`（`[1]`）, `""`（預設 4/4 `valid: true`）, `"bad/meter"` & `"0/4"` & `"4/3"`（`valid: false`）。
2. `computeBeatDurationSec`：`piano` 用 `syncMap.bpm`；`compare` 正常小節用 `active_end_wn - active_start_wn`；前導休止 pickup（0-based index 0：`score 0..1`, `active 0.875..1`, `audio 0.01..0.27`）因 `activeSpanWn < 0.25` 安全退回 `baseBpm` 不暴衝 260 BPM；0.6x 倍速準確放大。
3. `measureToTransportSec` & `transportSecToMeasureIndex`：空 `syncMap` / 空 `measures` 回 `null` / `-1`；`piano` 模式與 `t * (bpm / 240)` 嚴格互逆；`compare` 模式共享邊界時間（`m[0].audio_end_s === m[1].audio_start_s === 2.5`）下 `boundary="start"` 回 `1`、`boundary="end"` 回 `0`。
4. `synthesizeFallbackSyncMap`：傳入 `(4, 96, "3/4")` 驗證產出 4 個小節、`bpm === 96`、每小節 `score_end_wn - score_start_wn === 0.75` 且 `audio_end_s - audio_start_s === 1.875`；傳入 `0` 小節回傳空 `measures: []`。
5. `parseMusicXmlMeta` & `resolveMeterForMeasure`：多 `<part>` MusicXML，Part 1 含 0-based index 0 `4/4`、index 60（MusicXML 1-based m.61）`2/4`、index 61（1-based m.62）`4/4`，Part 2 才含 `<rehearsal>`（含 `&amp;` 實體），驗證 `resolveMeterForMeasure(60, ...)` 回 `"2/4"`、`resolveMeterForMeasure(61, ...)` 回 `"4/4"`，並驗證取到 Part 2 的 `<rehearsal>`。
6. `extractSections`：
   - 首個 `<rehearsal>` 在 index 4 → 自動補 `Intro (0..3)`；中段缺口（例如僅在 index 4 與 index 24 有 `<rehearsal>`）保持互斥不混入 `lyrics`，段 1 涵蓋 `4..23`、段 2 涵蓋 `24..end`。
   - 無 `<rehearsal>` 有 `lyricsData.stanzas`：測試過濾 `is_unmatched: true`、`audio_end_s: null`（退回 `endMeasure = startMeasure`）、相同 `startMeasure` 去重／保序、相鄰重疊（`st_4.end=24`, `st_5.start=24`）與包含型重疊（`10..30` 包住 `15..20`）皆收斂不重疊，且含穩定 `id`。
   - 無 `audio_start_s` 且 `lyricsGridMatches: false` → 安全退回 8 小節備援（`m.1`, `m.9`…）。
7. `hitTestMeasureBoxes`：同系統命中、跨系統不誤中空白、pickup `measureIndex === 0` 回 `0`、coarse 14px vs fine 8px 容差。
8. `createAbLoopState`：`pickA -> pickB`、`B < A` 自動交換（點譜與 `setPointFromMeasure` 皆交換）、單點不啟用；`shouldWrap` 涵蓋：`currentSec < startSec - 0.25` 回 `false`、`currentSec > endSec`（剛過 B 尾端）仍回 `true`、`null`/`NaN` 回 `false`、`endSec <= startSec` 回 `false`、分路徑 `leadWallSec`（`stems_wa`/`piano_wa` 0.03s vs `piano_html`/`stems_media` 0.08s）、`wrapInProgress === true` 回 `false`、`compare_html` 回 `false`。

- [ ] **Step 2: Run test to verify failure**

Run: `node tools/pwa_builder/test_practice_tools.js`
Expected: FAIL（`MODULE_NOT_FOUND`）。

- [ ] **Step 3: Dispatch pure-logic `pianosheet/ui_static/practice_tools.js` to Basalt (single task), review & write**

派工 Basalt (`mistral5`) 依上述精準簽名實作純邏輯函式與 UMD/CJS 匯出（零 `/static/` 字面、零 `DOMParser`），主控審核後寫入 `pianosheet/ui_static/practice_tools.js`。

- [ ] **Step 4: Run Node test & syntax check to verify pass**

Run: `node --check pianosheet/ui_static/practice_tools.js; node tools/pwa_builder/test_practice_tools.js`
Expected: 零語法錯誤，`test_practice_tools.js: ALL ASSERTIONS PASSED`。

- [ ] **Step 5: Commit**

```bash
git add pianosheet/ui_static/practice_tools.js tools/pwa_builder/test_practice_tools.js
git commit -m "feat(practice): add pure-logic practice_tools.js core and Node unit tests"
```

---

### Task 2: Browser Geometry Extractor, Race-Free `CountInScheduler` & `initPracticeController`

**Files:**
- Modify: `pianosheet/ui_static/practice_tools.js`
- Modify: `tools/pwa_builder/test_practice_tools.js`

**Interfaces:**
- Consumes: Task 1 純邏輯函式；由 `app.js` 傳入之精準 `bridge` 契約：
  ```text
  bridge = {
    getSyncMap: () => dict | null,
    getActivePlaybackState: () => { t: number, mode: "piano"|"compare", path: string, playing: boolean },
    getSpeed: () => number,
    getSongMeta: () => { meter?: string, bpm?: number, lyrics_grid_source?: string } | null,
    getActiveViewKey: () => string,
    getAudioCtx: () => AudioContext | null,
    unlockAudio: () => AudioContext | null,
    prepareForCountIn: () => Promise<boolean>,
    seekToSec: (sec: number, opts?: { fromLoop?: boolean }) => void,
    playDirect: (opts?: { startAtCtxTime?: number | null }) => Promise<void>,
    pause: () => void,
    stop: () => void,
    setSpeed: (rate: number) => void,
    getOsmd: () => object | null,
    getOsmdContainer: () => HTMLElement | null,
    getOsmdStageInner: () => HTMLElement | null,
    getOsmdWrap: () => HTMLElement | null,
    getCurrentRenderToken: () => number,
    isLyricPopoverOpen: () => boolean,
    showToast: (msg: string, type?: string, ms?: number) => void,
  }
  ```
- Produces（擴充 `window.PianoPractice` 與 `module.exports`）:
  - `extractOsmdMeasureBoxes(osmd, stageInnerEl) -> Array<{ measureIndex, systemIndex, x, y, width, height }>`
  - `createCountInScheduler(getAudioCtxFn)`（`start({ beats, beatDurationSec, accentBeats, onTick, onDone, onCancel })`, `cancel()`, `isActive()`）
  - `initPracticeController(bridge)`（回傳 `{ onScoreReset, onScoreRendered, onLayoutChanged, onManualScroll, isAutoScrollSuppressed, checkAbLoopWrap, handleEndedForLoop, setWrapInProgress, isWrapInProgress, isCountInActive, cancelCountIn, startCountInThenPlay, notifyExternalSeek, toggleFocusMode, isFocusMode, exitFocusMode, handleMeasurePointShortcut, toggleAbLoop, toggleCountIn, getEffectiveSyncMap }`）

- [ ] **Step 1: Write failing `CountInScheduler` tests in `tools/pwa_builder/test_practice_tools.js`**

針對 Review Focus #2 新增非同步測試（注入 fake `AudioContext` 追蹤建立的 `OscillatorNode` 陣列、`frequency`、`start(t)`、`stop(t)` 與即時 `stop()`）：
1. `resume()` 於 10 ms 內成功 → 採 WebAudio 模式，驗證排程拍數與強／次強／弱拍頻率（1000 / 860 / 720 Hz）、`onDone(audioStartCtxTime)` 精準等於 `t0 + beats * beatDurationSec` 且只觸發 1 次。
2. `resume()` 掛起超過 120 ms → 單次提交降級視覺模式（`onTick` 帶 `{ degraded: true }`），即使 150 ms 後 `resume()` resolve 也絕不重複排程或二次呼叫 `onDone`。
3. WebAudio 已排程 oscillator 後於中途呼叫 `cancel()` → 所有尚未結束之 oscillator 立刻呼叫 `stop()`、`isActive() === false`、`onCancel()` 被呼叫 1 次、`onDone()` 永遠不被呼叫。
4. 連續呼叫兩次 `start()` → 第一次排程被世代號 `gen` 取消並停止舊 oscillator，僅第二次完成 `onDone`。

- [ ] **Step 2: Run test to verify failure**

Run: `node tools/pwa_builder/test_practice_tools.js`
Expected: FAIL（`createCountInScheduler` 未定義）。

- [ ] **Step 3: Dispatch browser runtime additions to Basalt (single task), review & integrate into `practice_tools.js`**

派工 Basalt (`mistral5`) 依上述精準 `bridge` 契約實作 `extractOsmdMeasureBoxes`、`createCountInScheduler`（記錄所有排程 oscillator 並在 `cancel()` 立即 `stop()`＋斷開 `disconnect()`）與 `initPracticeController`（含 `scoreGen`、`synthesizeFallbackSyncMap` 備援、`.osmd-stage-inner` 相對座標與分系統高亮、A–B 雙模式設定、`notifyExternalSeek` 停用區外循環與取消預備拍、4 秒手動捲動抑制、專注模式控制同步），主控審核後併入 `pianosheet/ui_static/practice_tools.js`。

- [ ] **Step 4: Run Node test & syntax check to verify pass**

Run: `node --check pianosheet/ui_static/practice_tools.js; node tools/pwa_builder/test_practice_tools.js`
Expected: 零語法錯誤，全部純邏輯＋Count-in 測試 PASS。

- [ ] **Step 5: Commit**

```bash
git add pianosheet/ui_static/practice_tools.js tools/pwa_builder/test_practice_tools.js
git commit -m "feat(practice): add OSMD geometry extractor, race-free CountInScheduler, and practice controller"
```

---

### Task 3: Static Allowlist, Dark-Mode-Safe Stage Wrapper, Practice Bar & Stand Focus UI

**Files:**
- Modify: `pianosheet/ui.py:55-68`（`STATIC_ALLOWED_FILES` 加入 `"practice_tools.js"`）
- Modify: `pianosheet/ui_static/index.html`（`#osmd-stage-inner`、`#practice-ab-overlay`、`#practice-countin-overlay`、`#practice-bar`、`#stand-focus-bar`、`practice_tools.js` 載入順序）
- Modify: `pianosheet/ui_static/style.css`（`.practice-bar`、`#stand-focus-bar`、`body.stand-focus-mode`、`.osmd-stage-inner`、`.practice-ab-rect`、`#practice-countin-overlay`、44px coarse targets）
- Modify: `pianosheet/selftest_ui.py`（新增 `_test_21_practice_tools_wiring`）

**Interfaces:**
- Consumes: Task 2 `practice_tools.js`。
- Produces:
  - HTTP `GET /static/practice_tools.js` → `200 OK`
  - DOM IDs：`#osmd-stage-inner`、`#practice-ab-overlay`、`#practice-countin-overlay`、`#practice-bar`、`#practice-countin-btn`、`#practice-ab-a-btn`、`#practice-ab-b-btn`、`#practice-ab-toggle-btn`、`#practice-ab-clear-btn`、`#practice-ab-label`、`#practice-sections-bar`、`#stand-focus-btn`、`#stand-focus-bar`、`#stand-focus-play-btn`、`#stand-focus-stop-btn`、`#stand-focus-speed-select`、`#stand-focus-countin-btn`、`#stand-focus-ab-toggle-btn`、`#stand-section-select`、`#stand-focus-exit-btn`。

- [ ] **Step 1: Write failing test `_test_21_practice_tools_wiring` in `pianosheet/selftest_ui.py`**

斷言：
1. `GET /static/practice_tools.js` 回 `200` 且包含 `PianoPractice`、零 `/static/` 字面。
2. `GET /` 包含所有上述 DOM IDs，且 `/static/practice_tools.js` 早於 `/static/app.js`。
3. `#practice-ab-overlay` 位於 `#osmd-stage-inner` 內、且**不在** `#osmd-container` 內部（防止深色反色濾鏡，Review Focus #5）。
4. `GET /static/style.css` 包含 `stand-focus-mode`、`#stand-focus-bar`、`.practice-ab-overlay`、`pointer-events: none` 與零 `/static/` 字面。

- [ ] **Step 2: Run test to verify failure**

Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
Expected: FAIL。

- [ ] **Step 3: Update `ui.py`, `index.html`, and `style.css`**

1. `ui.py`：`STATIC_ALLOWED_FILES` 加入 `"practice_tools.js"`。
2. `index.html`：將 `#osmd-container` 包入 `#osmd-stage-inner` 並加入兄弟節點 `#practice-ab-overlay`；於 `#stem-mixer-card` 下方加入 `#practice-bar`；於 `<main>` 頂部加入 `#stand-focus-bar`（預設 `hidden`）與全域 `#practice-countin-overlay`（預設 `hidden`）；於 `app.js` 前載入 `<script src="/static/practice_tools.js"></script>`。
3. `style.css`：實作 `.practice-bar`、`#stand-focus-bar`（`flex-wrap: wrap` 避免 768px 直向溢出）、`body.stand-focus-mode`（隱藏 `.topbar`、`#song-header-card`、`#stem-mixer-card`、`.preview-mode-bar`，`#stage-workspace` 佔滿剩餘 `100dvh` 含 `env(safe-area-inset-*)`）、`.osmd-stage-inner`、`.practice-ab-rect`、`#practice-countin-overlay`，並於 `@media (pointer: coarse)` 納入 `.practice-bar button` 與 `#stand-focus-bar button/select` 的 `min-height: 44px; min-width: 44px`。

- [ ] **Step 4: Run `selftest_ui` to verify pass**

Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
Expected: `21/21 passed`。

- [ ] **Step 5: Commit**

```bash
git add pianosheet/ui.py pianosheet/ui_static/index.html pianosheet/ui_static/style.css pianosheet/selftest_ui.py
git commit -m "feat(ui): add practice_tools static allowlist, dark-mode-safe overlay, practice bar, and stand focus CSS"
```

---

### Task 4: Wire `app.js` Unified Playback State, Pre-Prepare Count-in, `wrapInProgress` & Shortcuts

**Files:**
- Modify: `pianosheet/ui_static/app.js`
- Modify: `pianosheet/selftest_ui.py`（擴充 `_test_21_practice_tools_wiring` 驗證 `app.js` 橋接符號）

**Interfaces:**
- Consumes: Task 2 `window.PianoPractice.initPracticeController(bridge)` 與 Task 3 DOM 元素。
- Produces:
  - `getActivePlaybackState() -> { t, mode: "piano"|"compare", path: "stems_wa"|"stems_media"|"piano_html"|"piano_wa"|"compare_html", playing: boolean }`
  - `prepareActiveTransportForCountIn() -> Promise<boolean>`（預載 stems buffer / media 或 `pianoWa` buffer，使 Count-in 結束時無 async decode 延遲；以 `playRequestGen` 防取消）
  - `requestPlay()`（同步呼叫 `unlockAudioContextSync()` → 若 Count-in 開啟則先 `await prepareActiveTransportForCountIn()` 再交由 `practiceCtrl.startCountInThenPlay()`，若起音 `startAtCtxTime` 已過期則安全降級為 `ctx.currentTime + 0.02`；否則直接 `playActiveTransport()`）
  - `wrapInProgress` 精準優先權：`transportTick()` 尾段與 `audioPiano`/`stemMasterEl` `ended` 檢查 `isWrapInProgress()` 抑制自動誤停；**使用者主動** `stopAllPlayback()` / `pauseActiveTransport()` / 切歌 / 切譜面 / 切變體永遠優先執行並清除 `setWrapInProgress(false)` 與 `cancelCountIn()`（Review Focus #3）
  - 全外部 seek 接線 `notifyExternalSeek(targetSec, opts)`：進度條 `#transport-seek`、`ArrowLeft`/`ArrowRight`、點小節、點段落、切換播放模式（`stem-presets`）與倍速切換（`#speed-select` / `#stand-focus-speed-select`）（Review Focus #4）
  - 全路徑 `onScoreReset()`：於 `loadSongs()` 切歌、點歌曲卡片、切 `view-tabs`、切難度／白鍵／指法變體、`renderPendingOsmdIfNeeded()` 前皆呼叫 `practiceCtrl.onScoreReset()`
  - 單一 bubble-phase `keydown`（完整 `Esc` 優先序、`Space` 保留 focused `<button>` 原生行為、按鈕點擊後 `blur()`、`PageUp`/`PageDown`、`ArrowLeft`/`ArrowRight`、`[`/`]`/`L`/`C`/`F`，Review Focus #5）
  - 真手動捲動偵測：`#osmd-wrap` 綁定被動 `wheel` 與 `touchmove`（追蹤 touchstart Y 僅於 `Math.abs(dy) >= 8` 時觸發 `onManualScroll()`，單純點擊小節的 `pointerdown` 不觸發）；`scrollCursorIntoView()` 檢查 `!practiceCtrl.isAutoScrollSuppressed()`。

- [ ] **Step 1: Extend `_test_21_practice_tools_wiring` in `pianosheet/selftest_ui.py` with `app.js` bridge assertions**

斷言 `GET /static/app.js` 包含 `getActivePlaybackState`、`prepareActiveTransportForCountIn`、`requestPlay`、`RenderMultipleRestMeasures`、`AutoGenerateMultipleRestMeasuresFromRestMeasures`、`initPracticeController`、`isWrapInProgress`、`notifyExternalSeek`、`isAutoScrollSuppressed`。

- [ ] **Step 2: Run test to verify failure**

Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
Expected: FAIL。

- [ ] **Step 3: Implement `app.js` bridge, unified `requestPlay()`, `wrapInProgress` guard, external seek & shortcuts**

依上述介面清單在 `pianosheet/ui_static/app.js` 完成接線，並以 feature detection 保護 `navigator.audioSession?.type = "playback"`。

- [ ] **Step 4: Run syntax check and `selftest_ui` to verify pass**

Run: `node --check pianosheet/ui_static/app.js; .\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
Expected: 零語法錯誤，`21/21 passed`。

- [ ] **Step 5: Commit**

```bash
git add pianosheet/ui_static/app.js pianosheet/selftest_ui.py
git commit -m "feat(app): wire practice_tools controller, unified requestPlay, A-B wrap guard, and stand focus shortcuts"
```

---

### Task 5: Offline PWA Rebuild & Playwright Behavior Verification

**Files:**
- Modify: `tools/pwa_builder/verify_pwa.py`

**Interfaces:**
- Consumes: Task 1–4 所有前端變更與 `tools/pwa_builder/build_pwa.py`。
- Produces: 離線 Chromium Edge（1024×768 與 768×1024 視窗）行為級自動化驗證（覆蓋點小節跳播、段落跳轉、A–B 循環高亮與回跳、Count-in 倒數與中途取消、譜架專注模式進出不溢出、離線零 `/api/*` 與零 `/files/*` 請求）。

- [ ] **Step 1: Extend `tools/pwa_builder/verify_pwa.py` with behavior-level practice tools checks**

1. 在 `on_request` 同時攔截 `/api/` **與** `/files/`（離線重整後零 `/api/*` 與零 `/files/*` 請求）。
2. 在 `_run_viewport_check` 匯入單曲並渲染出 OSMD `<svg>` 後新增行為級驗證：
   - **段落鍵跳轉**：斷言 `#practice-sections-bar button` 數量 >= 1；點擊第 2 顆段落鍵（若有），驗證 `#transport-now` 或 `#transport-seek` 數值往前移動。
   - **點小節跳播**：透過 `window.PianoPractice.extractOsmdMeasureBoxes` 取得小節框座標，點擊第 2 個小節中心並斷言 `#transport-seek` 數值改變。
   - **A–B 選點、高亮與回跳清除**：點 `#practice-ab-a-btn` → 點第 1 小節 → 點第 2 小節 → 斷言 `#practice-ab-overlay .practice-ab-rect` 數量 >= 1 且 `#practice-ab-label` 顯示 `m.` 區間 → 觸發 `checkAbLoopWrap` 模擬到達終點秒數斷言回傳 `wrap: true` → 點 `#practice-ab-clear-btn` 斷言高亮歸零。
   - **Count-in 倒數與中途取消**：點 `#practice-countin-btn` 啟用 → 點 `#btn-play` 驗證 `#practice-countin-overlay` 出現倒數 → 立即點 `#btn-stop` 取消，驗證倒數消失且播放狀態為未播放（絕無幽靈啟動），最後還原關閉 Count-in。
   - **譜架專注模式**：點 `#stand-focus-btn` 斷言 `body.stand-focus-mode` 啟用、`#stand-focus-bar` 可見且 `scrollWidth <= clientWidth + 2`（768px 直向不溢出），再點 `#stand-focus-exit-btn` 退出。
   - 確認零 console error、零 page error、零 `/api/*`、零 `/files/*`。

- [ ] **Step 2: Rebuild PWA and run Playwright verification**

Run: `.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --verify; .\.venv-guide\Scripts\python.exe tools\pwa_builder\verify_pwa.py`
Expected: `VERIFY PASS` 與 `ALL SUBPATH OFFLINE PWA CHECKS PASSED`。

- [ ] **Step 3: Commit**

```bash
git add tools/pwa_builder/verify_pwa.py
git commit -m "test(pwa): verify practice tools tap-seek, sections, A-B loop, count-in cancel, and stand focus offline"
```

---

### Task 6: Full Regression Verification Gate & Hardware Release Checklist

**Files:**
- Verify only（若有回歸則定位修復並重跑全套）

- [ ] **Step 1: Run complete Node, Python backend (including lyrics), and PWA regression suite**

Run:
```powershell
node tools/pwa_builder/test_practice_tools.js
node tools/pwa_builder/test_storage_adapter.js
node tools/pwa_builder/test_ipad_polish.js
.\.venv\Scripts\python.exe -m pianosheet.selftest_lan
.\.venv\Scripts\python.exe -m pianosheet.selftest_pack
.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics
.\.venv\Scripts\python.exe -m pianosheet.ui --self-test
.\.venv\Scripts\python.exe -m pianosheet.simplify --self-test
.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --self-test
.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --verify
.\.venv-guide\Scripts\python.exe tools\pwa_builder\verify_pwa.py
```
Expected: 全部 exit code `0`、100% PASS。

- [ ] **Step 2: Verify code commits & present Real iPadOS Hardware Release Gate Checklist**

Run: `git status --short; git log -n 8 --oneline`
Expected: 所有程式碼與測試檔案均已 commit（僅保留已知的 `Docs/superpowers/*` 文件，視使用者指示決定是否一併提交），並附上規格 5.2 節真實 iPadOS 硬體 Release Gate 實機清單供上線前確認。
