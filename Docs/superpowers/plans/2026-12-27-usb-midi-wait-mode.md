# 專案 4：Casio GP-310 USB-MIDI 連接、Wait Mode 停等跟彈與即時評分回饋 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 為 PianoStudio（Windows 桌面／本機伺服器與 iPad Web MIDI Browser 離線 PWA）新增標準 Web MIDI 電鋼琴連線、Wait Mode 停等跟彈（雙手靜音／單手自動伴奏）與跨音源 Live Follow 即時評分回饋。

**Architecture:** 新增零依賴 UMD 模組 `pianosheet/ui_static/midi_practice.js` 封裝 Web MIDI 連線管理、封包解析、和弦步驟分組、`createWaitEngine` 與 `createFollowEvaluator`；擴充 `piano_sampler.js` 提供 `triggerNotes`（支援相對時間差與 Count-in `startAtCtxTime` 排程）與公開 `stopAllVoices()`；於 `piano_roll.js` 新增鍵盤 MIDI 覆蓋層並於 `app.js` 複用單一 `transportTick()` rAF 完整整合生命週期與所有重置掛鉤。

**Tech Stack:** Vanilla ES6 UMD JavaScript (Node.js 單元測試 + 瀏覽器零建置執行)、Web MIDI API (`navigator.requestMIDIAccess({ sysex: false })`)、Web Audio API (`piano_sampler.js`)、HTML5 Canvas (`piano_roll.js`)、Python 3 (`ui.py` / `selftest_ui.py` / `build_pwa.py` / Playwright `verify_pwa.py`)。

**Spec:** [Docs/superpowers/specs/2026-12-27-usb-midi-wait-mode-design.md](file:///d:/Code/PianoSheet/Docs/superpowers/specs/2026-12-27-usb-midi-wait-mode-design.md)

## Global Constraints

- 所有 `pianosheet/ui_static/` 下的 `.js` / `.css` 檔案嚴禁出現 `/static/` 字面字串（`selftest_ui.py` 與 `build_pwa.py` 強制檢查）。
- 絕不對 `<audio>` 反覆 `pause()`/`play()` 實作 Wait Mode；Wait Mode 一律走獨立步進時鐘（`path: "midi_wait"`）並複用 `app.js` 唯一 `transportTick()` rAF。
- 所有時間單位嚴格區分 wall-clock seconds 與 1.0x score seconds：Wait Mode 提前窗 `earlyScoreSec = 0.15 * Math.max(0.25, rate)`；Follow Mode 寬容窗 `tolWallSec = Math.min(0.24, 0.18 + Math.max(0, 1 - rate) * 0.10)`、`tolScoreSec = tolWallSec * Math.max(0.25, rate)`。
- Follow Mode 無論播放引擎為 `piano`、`piano_sampler`、原調 `stems` 或白鍵 `shifted stems`，一律透過 `timeToWholeNotes(st.t, st.mode) → wnToPianoSec(wn, bpm)` 換算至統一譜面時間軸。
- 延音踏板（CC 64）僅供狀態記錄（`sustainDown`），Wait Mode／Live Follow 判定與鍵盤 `pressedMidis` 高亮嚴格依據實體 `noteOn`／`noteOff`（含 `velocity === 0`）。
- 不支援 Web MIDI 的瀏覽器（如一般 iPad Safari）須零報錯降級並顯示友善引導 Toast。
- Windows PowerShell 5.1 執行測試指令（以 `;` 串接並檢查 `$LASTEXITCODE`）；Playwright 測試使用 `.\.venv-guide\Scripts\python.exe`，其餘 Python 測試使用 `.\.venv\Scripts\python.exe`。

## Review Focus

1. **按住和弦時切分頁（`window.blur`）或拔掉 USB 線（`disconnected`）導致卡鍵殘留** — `pressedMidis`、`flashes`、`sustainDown` 必須立即清空，無須等 `noteOff`（由 Task 2 `test_midi_practice.js` 與 Task 5 `verify_pwa.py` 鎖定）。
2. **僅含 MusicXML、無 `piano.wav` 的純樂譜曲包無法進入 Wait Mode** — `prepareActiveTransportForCountIn()` 必須在檢查 `audioPiano.dataset.src` 前優先走 `midiPracticeMode === "wait"` 旁路（由 Task 4 與 Task 5 `verify_pwa.py` 鎖定）。
3. **Count-in 倒數期間誤按第 0 秒目標鍵提前鎖存或伴奏提早發聲** — 倒數期間阻斷 `noteOn` 進入 `waitEngine.handleNoteOn()`，並於 `triggerNotes()` 支援 `startAtCtxTime`（由 Task 1 `test_piano_sampler.js` 與 Task 5 `verify_pwa.py` 鎖定）。
4. **相近重複音高（如兩顆間隔 `0.15 s` 的 `C4`）在 Follow Mode 偷走後一顆目標造成誤判漏彈** — 匹配必須依樂譜時間最早者優先（`t.sec` 最小），而非絕對時間差最小者（由 Task 2 `test_midi_practice.js` 鎖定）。
5. **Follow Mode 播放中途切換手別（如 `both` → `lh`）把過去音符全標成 `miss`** — 重建 `followEval` 後須立刻呼叫 `followEval.reset(currentScoreSec)` 將過去音符標為 `skipped`（由 Task 2 `test_midi_practice.js` 與 Task 5 `verify_pwa.py` 鎖定）。

---

### Task 1: 擴充 `piano_sampler.js`（單步相對排程 `triggerNotes` 與公開 `stopAllVoices`）

**Files:**
- Modify: `pianosheet/ui_static/piano_sampler.js:315-519`
- Test: `tools/pwa_builder/test_piano_sampler.js`

**Interfaces:**
- Consumes: `piano_sampler.js` 既有 `selectNearestSample`、`wnToPianoSec`、`buildOutputChain`、`pruneVoices`、`stopVoice`、`_stopAllVoices`、`activeVoices`、`maxVoices`。
- Produces:
  - `player.triggerNotes(notes, { audioCtx, bpm = 120, rate = 1.0, anchorSec = null, startAtCtxTime = null }) -> number`（回傳實際排程發聲的音符數）
  - `player.stopAllVoices() -> void`（公開封裝 `_stopAllVoices()`，立即淡出 `15 ms` 並清空 `activeVoices`）

- [ ] **Step 1: 在 `tools/pwa_builder/test_piano_sampler.js` 新增失敗測試**

新增以下測試案例至 `tools/pwa_builder/test_piano_sampler.js`：
1. `triggerNotes` 多步驟相對排程：載入 Mock 取樣後呼叫 `player.triggerNotes([noteAt0s, noteAt0_5s], { audioCtx: mockCtx, bpm: 120, rate: 0.5, anchorSec: 0 })`，斷言排程數為 `2`、`player.isPlaying() === false`、`player.getActiveVoiceCount() === 2`，且第二顆音符的 `src.start` 時間比第一顆晚 `1.0 s`（`(0.5 - 0) / 0.5`）。
2. `triggerNotes` 遵守 `startAtCtxTime`：設 `mockCtx.currentTime = 1.0`、傳入 `startAtCtxTime = 2.5`，斷言第一顆音符的 `src.start` 為 `2.5`（不早於 Count-in 結束時間）。
3. `triggerNotes` 遵守 `maxVoices` 上限：以 `maxVoices: 3` 連續觸發 5 顆音符，斷言 `player.getActiveVoiceCount() <= 3`。
4. 公開 `stopAllVoices()`：呼叫 `player.stopAllVoices()` 後斷言 `player.getActiveVoiceCount() === 0`。

- [ ] **Step 2: 執行測試確認 RED**

Run: `node tools/pwa_builder/test_piano_sampler.js`
Expected: FAIL（`player.triggerNotes is not a function` 或 `player.stopAllVoices is not a function`）。

- [ ] **Step 3: 於 `pianosheet/ui_static/piano_sampler.js` 實作 `triggerNotes` 與 `stopAllVoices`**

- 抽出或複用共用單音排程邏輯，使 `triggerNotes(notes, opts)` 在 `!loaded || !anchorMidis.length || !Array.isArray(notes) || notes.length === 0` 時直接回傳 `0`。
- 若 `opts.audioCtx` 存在則更新 `audioCtx` 並呼叫 `buildOutputChain(audioCtx)`；無 `audioCtx` 時回傳 `0`。
- 計算 `effBpm`（預設 `120`）、`effRate = Math.max(0.25, opts.rate > 0 ? opts.rate : 1.0)`、`baseCtxTime = Math.max(audioCtx.currentTime + 0.005, Number.isFinite(opts.startAtCtxTime) ? opts.startAtCtxTime : 0)`。
- 若 `opts.anchorSec` 非有限數值，取該批音符最早的 `wnToPianoSec(n.wnStart, effBpm)` 作為 `anchorSec`。
- 呼叫 `pruneVoices()`，逐顆計算 `delaySec = Math.max(0, (wnToPianoSec(n.wnStart, effBpm) - anchorSec) / effRate)`、`whenCtx = baseCtxTime + delaySec`、`holdSec = Math.max(0.08, (wnToPianoSec(n.wnEnd, effBpm) - wnToPianoSec(n.wnStart, effBpm)) / effRate)`，並完整保留既有 `scheduleVoice` 的取樣長度上限契約：`releaseSec = 0.09`、`sampleDuration = (buf.duration || 2.0) / playbackRate`、`totalDuration = Math.max(0.04, Math.min(holdSec + releaseSec, sampleDuration))`，套用 `selectNearestSample` 與 `maxVoices` 驅逐，不啟動 `setInterval` 計時器。
- 在回傳物件加入 `triggerNotes: triggerNotes` 與 `stopAllVoices: _stopAllVoices`。

- [ ] **Step 4: 執行測試確認 GREEN**

Run: `node tools/pwa_builder/test_piano_sampler.js`
Expected: PASS（既有與新增測試全數通過）。

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/ui_static/piano_sampler.js tools/pwa_builder/test_piano_sampler.js
git commit -m "feat(sampler): add triggerNotes relative scheduling and public stopAllVoices"
```

---

### Task 2: 建立核心 UMD 模組 `midi_practice.js` 與完整 Node 單元測試

**Files:**
- Create: `pianosheet/ui_static/midi_practice.js`
- Create: `tools/pwa_builder/test_midi_practice.js`

**Interfaces:**
- Consumes: `window.PianoSampler.wnToPianoSec`（若於 Node 環境未提供則內建同公式 `Math.max(0, (Number(wn) || 0) * (240 / safeBpm))`）。
- Produces (`window.PianoMidiPractice` / `module.exports`):
  - `parseMidiMessage(data) -> { type: "noteOn"|"noteOff", midi, velocity, channel } | { type: "sustain", down, value, channel } | null`
  - `resolveHandRoles(handPracticeMode, canSplitHands) -> { userHands: string[], accompHands: string[] }`
  - `buildPracticeSteps(notes, bpm, { handPracticeMode, canSplitHands, chordToleranceSec = 0.025 }) -> Array<{ index, wnStart, sec, userMidis, accompNotes }>`
  - `createWaitEngine({ steps, durationSec }) -> { getCurrentTime(), getState(), seekToSec(targetSec), advance(dtSec, { rate, abEndSec }), handleNoteOn(midi, { rate }), skipCurrentStep() }`
  - `createFollowEvaluator({ notes, bpm, handPracticeMode, canSplitHands }) -> { reset(fromSec), handleNoteOn(midi, nowScoreSec, rate), advance(nowScoreSec, rate), getStats(), getTargets() }`
  - `pickPreferredMidiInput(inputs, savedName) -> string | null`
  - `createMidiManager({ requestMIDIAccessFn, storage, nowFn, onNoteOn, onNoteOff, onOverlayChange, onDeviceStateChange, onUnsupported }) -> { isSupported(), connect(), disconnect(), selectDevice(id), getDevices(), getSelectedDeviceId(), getState(), setFlash(midi, kind), clearOverlay(), handleWindowBlur() }`

- [ ] **Step 1: 建立 `tools/pwa_builder/test_midi_practice.js` 失敗測試集**

涵蓋所有規格與 Review Focus 斷言：
1. `parseMidiMessage`：`0x90 vel=80` → `noteOn`、`0x90 vel=0` → `noteOff`、`0x80` → `noteOff`、`0xB0 cc=64 val=127/0` → `sustain down=true/false`、忽略 `0xFE`/`0xF8`/`0xF0`、過濾 `midi < 21` 與 `midi > 108`。
2. `pickPreferredMidiInput`：優先 `savedName`、次選 `/casio|gp-?310|digital piano|piano|keyboard/i`、再選首台 `connected`、忽略 `disconnected`。
3. `resolveHandRoles` 與 `buildPracticeSteps`：25 ms 內同時起音合併去重排序；`both` / `lh` / `rh` / `!canSplitHands` 角色拆分正確。
4. `createWaitEngine`：
   - **多幀推進與結束**：連續 5 次 `advance(0.1, { rate: 1.0 })` 驗證 `getCurrentTime()` 持續推進至 `durationSec` 並回傳 `ended: true`。
   - **停等、部分和弦與鎖存**：抵達 `[60, 64]` 停於 `step.sec`；先按 `60` 回傳 `{ status: "partial_hit", remainingMidis: [64] }` 且 `waiting === true`；按錯 `62` 回傳 `{ status: "wrong" }`、`wrongCount === 1`；按 `64` 回傳 `{ status: "step_complete", triggerAccomp, acompAnchorSec, remainingMidis: [] }` 解除停等。
   - **寬容窗外中性鍵**：距下一目標 `> 0.15 * rate` 按鍵回傳 `{ status: "neutral" }` 且 `wrongCount` 不增加。
   - **`0.6x` 提前窗方向**：驗證 `step.sec = 1.0`、`currentSec = 0.92`（差 `0.08 <= 0.15 * 0.6 = 0.09`）回傳 `hit`，而 `currentSec = 0.89`（差 `0.11 > 0.09`）回傳 `neutral`。
   - **單手多步驟伴奏跨越**：單幀跨過 2 個純伴奏步驟時，驗證 `triggerAccomp` 包含兩步音符各自原始 `wnStart` 且 `acompAnchorSec === prevSec`。
   - **重複同音、`skipCurrentStep()`、A–B `reachedAbEnd`、`seekToSec` 重定位**。
5. `createFollowEvaluator`：
   - **`1.0x` 與 `0.6x` 寬容窗**：`1.0x` 為 `±0.18 s`；`0.6x` 為 `tolWallSec = 0.22`、`tolScoreSec = 0.22 * 0.6 = 0.132 s`（`0.12 s` 命中、`0.15 s` 誤觸）。
   - **重複音高依序匹配（Review Focus #4）**：兩顆 `C4` 分別在 `t = 1.00` 與 `t = 1.15`；於 `t = 1.10` 按下第一個 `C4` 必命中 `1.00`（不偷走 `1.15`），於 `t = 1.20` 再按 `C4` 命中 `1.15`，總計 `hits = 2, missed = 0, wrong = 0`。
   - **防重複扣分與排除規則**：略晚 `0.25 s`（`<= tolScoreSec * 2.2`）按對音高記 `wrong = 1` 且標為 `consumed`，後續 `advance(5.0)` 不再增加 `missed`；曲前／曲後與單手另一手音符回傳 `neutral`。
   - **中途換手別重置（Review Focus #5）**：以明確音符陣列（`sec = 1.0, 5.0, 10.0, 14.5, 16.0`）建立 evaluator，呼叫 `reset(15.0)`（將 `sec < 14.98` 即 `1.0..14.5` 標為 `"skipped"`，`16.0` 維持 `"pending"`），再執行 `advance(15.2)` 斷言 `missed === 0`；接著於 `16.0` 送出對應 MIDI 之 `handleNoteOn(midi, 16.0, 1.0)`，斷言 `hits === 1` 且 `missed === 0`（確認未來音符未被誤跳過）。
6. `createMidiManager`（Mock Web MIDI）：
   - 連線自動選取 `Casio GP-310`，送出 `noteOn` / `noteOff` / `noteOn vel=0` 驗證 `pressedMidis` 即時增刪。
   - **CC 64 不鎖存**：踩下 CC 64 (`127`)、按 `60`、放開 `60`（`noteOff`），斷言 `sustainDown === true` 但 `pressedMidis.has(60) === false`。
   - **斷線、熱插拔重連與 `window.blur` 清理（Review Focus #1）**：按住 `60` + 設 `flash` 後觸發 `disconnected` 或 `handleWindowBlur()`，斷言 `pressedMidis.size === 0`、`flashes.size === 0`、`sustainDown === false`；隨後觸發 `connected` 斷言自動重新綁定 `Casio GP-310` 且可正常接收 `noteOn`。
   - **權限拒絕處理**：Mock `requestMIDIAccessFn` reject `SecurityError`，斷言 `connect()` 乾淨回傳 `{ ok: false, reason: "denied" }` 且不拋未捕捉例外。

- [ ] **Step 2: 執行測試確認 RED**

Run: `node tools/pwa_builder/test_midi_practice.js`
Expected: FAIL（`Cannot find module '../../pianosheet/ui_static/midi_practice.js'`）。

- [ ] **Step 3: 建立 `pianosheet/ui_static/midi_practice.js`（零 `/static/` 字串）**

依規格 Section 3.2 A & B 實作完整 UMD 模組（可派工給 Basalt `mistral5` 單檔產出，再由主控審閱邊界條件）：
- 確保 `createWaitEngine.advance()` 嚴格更新 `currentSec = nextSec`（停等設 `step.sec`、A–B 設 `abEndSec`、曲尾夾限於 `durationSec`）。
- 確保 `createFollowEvaluator.handleNoteOn()` 在候選集合中取樂譜時間最早者（`t.sec` 最小，同 `sec` 取索引最小）。
- 確保 `createMidiManager` 支援 `setFlash(midi, kind)` 設定單一 `290 ms` 去抖計時器重繪過期閃爍，並在 `selectDevice` 切換時清除前一個輸入裝置的 `onmidimessage = null`。

- [ ] **Step 4: 執行測試確認 GREEN**

Run: `node tools/pwa_builder/test_midi_practice.js`
Expected: PASS（全數單元測試通過）。

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/ui_static/midi_practice.js tools/pwa_builder/test_midi_practice.js
git commit -m "feat(midi): add midi_practice UMD module with wait engine, follow evaluator, and manager"
```

---

### Task 3: `piano_roll.js` MIDI 鍵盤視覺覆蓋層與 `practice_tools.js` `midi_wait` A–B 提前量

**Files:**
- Modify: `pianosheet/ui_static/piano_roll.js:680-1085`
- Modify: `pianosheet/ui_static/practice_tools.js:710-725`
- Test: `tools/pwa_builder/test_piano_roll.js`, `tools/pwa_builder/test_practice_tools.js`

**Interfaces:**
- Consumes: `piano_roll.js` 既有 `PianoRollView.render()` 與 `keyRects`；`practice_tools.js` 既有 `createAbLoopState().shouldWrap(...)`。
- Produces:
  - `PianoRollView.prototype.setMidiOverlay({ pressedMidis, waitingMidis, flashes }) -> void`
  - `PianoRollView.prototype.getMidiOverlay() -> { pressedMidis: number[], waitingMidis: number[], flashes: Array<{ midi: number, kind: "hit" | "wrong", untilMs: number }> }`（由內部 `Set`/`Map` 正規化匯出，供單元測試與 E2E 檢核）
  - `createAbLoopState().shouldWrap({ ..., path: "midi_wait", speed })` 套用 `leadWallSec = 0.03`。

- [ ] **Step 1: 在 `test_piano_roll.js` 與 `test_practice_tools.js` 新增失敗測試**

- 在 `tools/pwa_builder/test_piano_roll.js` 新增測試：建立 `PianoRollView`（搭配極簡 Mock canvas context），呼叫 `setMidiOverlay({ pressedMidis: new Set([60, 21]), waitingMidis: [64, 67], flashes: new Map([[60, { kind: "hit", untilMs: Infinity }]]) })`（含超出樂譜鍵域的 `MIDI 21`），斷言 `getMidiOverlay()` 正確回傳 `{ pressedMidis, waitingMidis, flashes }` 且 `render()` 安全略過無 `keyRects[m]` 的超範圍鍵無拋錯；再傳入空 overlay 斷言清除乾淨。
- 在 `tools/pwa_builder/test_practice_tools.js` 新增測試：
  1. `speed: 1.0`：`shouldWrap({ currentSec: endSec - 0.025, syncMap, mode: "piano", path: "midi_wait", speed: 1.0 })` 斷言 `wrap === true`，`currentSec: endSec - 0.05` 斷言 `wrap === false`（驗證 `leadWallSec === 0.03`）。
  2. `speed: 0.6`：`sourceLead = Math.max(0.015, 0.03 * 0.6) = 0.018`；斷言 `currentSec: endSec - 0.015` 回傳 `wrap === true`，`currentSec: endSec - 0.025` 回傳 `wrap === false`。

- [ ] **Step 2: 執行測試確認 RED**

Run: `node tools/pwa_builder/test_piano_roll.js; if ($LASTEXITCODE -eq 0) { node tools/pwa_builder/test_practice_tools.js }`
Expected: FAIL（`setMidiOverlay is not a function` 或 `midi_wait` 誤套 `0.08` 導致 `endSec - 0.05` 提早 wrap）。

- [ ] **Step 3: 實作 `piano_roll.js` `setMidiOverlay` 與 `practice_tools.js` `midi_wait` 提前量**

- `pianosheet/ui_static/piano_roll.js`：
  - 在 `PianoRollView` constructor 初始化 `this.midiOverlay = { pressedMidis: new Set(), waitingMidis: new Set(), flashes: new Map() }`。
  - 新增 `setMidiOverlay(overlay)`（接受 `Set`/`Array`、`Map`/plain object，更新後呼叫 `this.render()`）與 `getMidiOverlay()`。
  - 在 `render()` 中維持既有圖層順序避免白鍵覆蓋層蓋住黑鍵：**白鍵 MIDI 覆蓋層**於白鍵迴圈內（黑鍵繪製**之前**）疊繪，**黑鍵 MIDI 覆蓋層**於黑鍵迴圈內（黑鍵繪製**之後**）疊繪；對超出樂譜顯示鍵域、無 `this.keyRects[m]` 的 MIDI 鍵安全略過不報錯（`midi_practice.js` 仍維持完整 `21..108` 判定）：
    - `waitingMidis`：青金色高對比光框（`#38bdf8` 外框 + `#facc15` 鍵頂圓點）。
    - `pressedMidis` / 未過期 `flashes`：`hit` → `#22c55e`（翠綠）、`wrong` → `#ef4444`（鮮紅）、一般按壓 → `#f59e0b`（琥珀金），疊繪半透明填充與亮邊不遮蔽唱名文字。
- `pianosheet/ui_static/practice_tools.js`（line 716）：將 `path === "midi_wait"` 加入 `0.03` 分支。

- [ ] **Step 4: 執行測試確認 GREEN**

Run: `node tools/pwa_builder/test_piano_roll.js; if ($LASTEXITCODE -eq 0) { node tools/pwa_builder/test_practice_tools.js }`
Expected: PASS。

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/ui_static/piano_roll.js pianosheet/ui_static/practice_tools.js tools/pwa_builder/test_piano_roll.js tools/pwa_builder/test_practice_tools.js
git commit -m "feat(ui): add piano_roll MIDI key overlay and practice_tools midi_wait A-B lead"
```

---

### Task 4: 整合 `ui.py`、`index.html`、`style.css`、`app.js` 與伺服器自測

**Files:**
- Modify: `pianosheet/ui.py:61-74`
- Modify: `pianosheet/ui_static/index.html:380-430, 625-641`
- Modify: `pianosheet/ui_static/style.css`
- Modify: `pianosheet/ui_static/app.js`（`setHandPracticeMode`, `getActivePlaybackState`, `prepareActiveTransportForCountIn`, `stopAllPlayback`, `transportTick`, `playActiveTransport`, `pauseActiveTransport`, `seekActiveTransport`, `isCurrentlyPlaying`, `loadOsmdScore`, `PianoStudioDebug`）
- Test: `pianosheet/selftest_ui.py`

**Interfaces:**
- Consumes:
  - `window.PianoMidiPractice`（Task 2）
  - `pianoSampler.triggerNotes(...)` & `pianoSampler.stopAllVoices()`（Task 1）
  - `pianoRoll.setMidiOverlay(...)`（Task 3）
  - `practiceCtrl` A–B / Count-in hooks（Task 3）
- Produces:
  - `GET /static/midi_practice.js`（200 OK）
  - DOM IDs：`#midi-connect-btn`, `#midi-device-select`, `#midi-mode-select`, `#midi-skip-btn`, `#midi-stats-pill`, `#stand-focus-wait-btn`, `#stand-focus-skip-btn`
  - `window.PianoStudioDebug` 新增：`getMidiState()`, `setMidiPracticeMode(mode)`, `getWaitEngineState()`, `getFollowStats()`, `getFollowTargets()`, `getUnifiedScoreSec: () => getUnifiedScoreSec(getActivePlaybackState())`, `getLastAccompTriggerCtxTime()`

- [ ] **Step 1: 在 `pianosheet/selftest_ui.py` 新增失敗測試 `_test_24_midi_practice_wiring` 並更新靜態檔清冊**

1. 於 `selftest_ui.py` 靜態檔檢查清單（約 lines 1407–1415）加入 `"midi_practice.js"`，使「全靜態檔零 `/static/` 字串」檢查明確涵蓋新檔案。
2. 新增 `_test_24_midi_practice_wiring` 並註冊至 `tests` registry（約 lines 1941–1997），驗證：
   - `GET /static/midi_practice.js` 回傳 `200` 且包含 `PianoMidiPractice`、`createWaitEngine`、`createFollowEvaluator`、`createMidiManager`。
   - `GET /` 的 HTML 包含 `<script src="/static/midi_practice.js"></script>` 且位於 `piano_sampler.js` 之後、`app.js` 之前。
   - HTML 包含全部新增 DOM ID（`midi-connect-btn`, `midi-device-select`, `midi-mode-select`, `midi-skip-btn`, `midi-stats-pill`, `stand-focus-wait-btn`, `stand-focus-skip-btn`）。

- [ ] **Step 2: 執行 `selftest_ui.py` 確認 RED**

Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
Expected: FAIL 於 `_test_24_midi_practice_wiring`（`404` for `/static/midi_practice.js`）。

- [ ] **Step 3: 實作 `ui.py`、`index.html`、`style.css` 與 `app.js` 整合**

1. **`pianosheet/ui.py`**：將 `"midi_practice.js"` 加入 `STATIC_ALLOWED_FILES`。
2. **`pianosheet/ui_static/index.html` & `style.css`**：
   - 在 `practice-bar` 新增 `.practice-midi-group`（連接按鈕／裝置下拉選單、模式選單 `關閉 / Wait / 跟彈`、`⏭ 跳過` 按鈕、即時統計膠囊 `#midi-stats-pill`），在 `stand-focus-bar` 新增 `Wait` 切換鍵與 `⏭` 跳過鍵。
   - 在 `</body>` 前載入 `<script src="/static/midi_practice.js"></script>`（位於 `piano_sampler.js` 後、`app.js` 前）。
   - 於 `style.css` 補齊 MIDI 群組與統計膠囊樣式（iPad 橫直向零水平溢位、觸控高度 `>= 36px`）。
3. **`pianosheet/ui_static/app.js`**：
   - 初始化 `midiPracticeMode = "off"`、`waitPlaying = false`、`waitEngine = null`、`followEval = null`、`waitStartCtxTime = 0`、`lastWaitTickMs = 0` 與 `midiManager = PianoMidiPractice.createMidiManager(...)`。
   - **引擎建立時機（`rebuildMidiPracticeEngines({ preserveSec = null })`）**：
     - 封裝統一函式呼叫 `buildPracticeSteps(notes, bpm, { handPracticeMode, canSplitHands })`、`createWaitEngine({ steps, durationSec })` 與 `createFollowEvaluator({ notes, bpm, handPracticeMode, canSplitHands })`；若傳入有限 `preserveSec`，立刻呼叫 `waitEngine.seekToSec(preserveSec)` 與 `followEval.reset(preserveSec)`。
     - 於 `loadOsmdScore()` 呼叫 `pianoRoll.setScore(xmlText)` 之後立刻執行 `rebuildMidiPracticeEngines({ preserveSec: 0 })`（早退無 XML 時設 `waitEngine = null; followEval = null` 並清 overlay）；於 `setHandPracticeMode()` 切換手別時（**同時涵蓋 `transportSource === "stems" && nextMode !== "both"` 的早退分支與 `piano` 主分支**）立刻執行 `rebuildMidiPracticeEngines({ preserveSec: targetSec })`。
   - **統一譜面時間輔助函式（`getUnifiedScoreSec(st)`）**：
     - 若 `st.path === "midi_wait"`：直接回傳 `st.t`（已是 score seconds，不做 round-trip）。
     - 若 `currentSyncMap` 存在：回傳 `PianoSampler.wnToPianoSec(timeToWholeNotes(st.t, st.mode), currentSyncMap.bpm || 120)`。
     - 若 `currentSyncMap === null`：若 `st.mode === "piano"` 直接回傳 `st.t`（鋼琴時間軸即 score seconds）；若為 `compare`/`stems` 則嘗試取用 `practiceCtrl?.getEffectiveSyncMap?.()` 換算，若仍無有效 sync map 則回傳 `null`（Follow Mode 遇 `null` 暫停評分不誤扣並提示狀態）。
   - **Wait Mode 最高優先旁路（`prepareActiveTransportForCountIn` 與 `playActiveTransport`）**：
     - 在 `prepareActiveTransportForCountIn(expectedGen = null)` 取得 `const reqGen = expectedGen !== null ? expectedGen : ++playRequestGen;` 之後，**最優先**插入 `if (midiPracticeMode === "wait")` 分支（位於 `transportSource === "stems"`、`handPracticeMode !== "both"`、`audioPiano.dataset.src` **之前**）：
       - 若雙手靜音模式（`handPracticeMode === "both"` 或 `!canUseSingleHandSplit()`）：直接回傳 `Boolean(waitEngine && (pianoRoll?.getNotes?.()?.length || 0) > 0)`，不依賴 `audioPiano.dataset.src`。
       - 若單手伴奏模式（`handPracticeMode === "lh" | "rh"`）：`const ctx = unlockAudioContextSync(); if (!ctx) return false; if (ctx.state !== "running") await ctx.resume(); if (reqGen !== playRequestGen) return false; await pianoSampler.ensureLoaded(ctx); if (reqGen !== playRequestGen) return false;` 後回傳 `Boolean(waitEngine && (pianoRoll?.getNotes?.()?.length || 0) > 0)`。
     - 在 `playActiveTransport(opts)` **最開頭**同樣優先處理 `if (midiPracticeMode === "wait")`：停掉其他音源（若原為 `stems` 先換算至 piano 秒數並 `waitEngine.seekToSec(targetPianoSec)`），設定 `activeAudioMode = "midi_wait"`、`waitStartCtxTime = opts.startAtCtxTime || 0`、`waitPlaying = true`、`lastWaitTickMs = performance.now()`，複用單一 `stopRaf()` + `requestAnimationFrame(transportTick)`。
   - **Count-in 嚴格凍結與起音後排程（閉環）**：
     - 採用**起音後排程（post-downbeat scheduling）**：`practiceCtrl.startCountInThenPlay()` 於倒數結束前約 `25 ms` 呼叫 `playDirect({ startAtCtxTime })`。在倒數中（`practiceCtrl?.isCountInActive?.()`）**以及** `waitStartCtxTime > 0 && audioCtx && audioCtx.currentTime < waitStartCtxTime` 期間：
       - `transportTick()` **完全不呼叫** `waitEngine.advance(...)`（不可呼叫 `advance(0)`，避免提前處理第 0 秒步驟或變更 `stepIdx`）。
       - `onNoteOn` **完全不呼叫** `waitEngine.handleNoteOn(...)`（僅中性鍵盤亮燈）。
       - 抵達 `audioCtx.currentTime >= waitStartCtxTime` 的首幀才重設 `lastWaitTickMs = nowMs` 並進入正常 `waitEngine.advance(dtSec, ...)` 流程；該幀觸發之伴奏傳入 `startAtCtxTime: waitStartCtxTime` 並記錄 `lastAccompTriggerCtxTime`（必 `>= waitStartCtxTime`）。
   - **Wait Mode 正常事件流（`transportTick`、`onNoteOn`、`skipWaitStep`、`isCurrentlyPlaying`）**：
     - **`isCurrentlyPlaying()`**：明確納入 `waitPlaying`（確保 A–B bridge `wasPlaying` 正確）。
     - **`getActivePlaybackState()`**：`midiPracticeMode === "wait" && (waitPlaying || waitEngine)` 時回傳 `{ t: waitEngine.getCurrentTime(), mode: "piano", path: "midi_wait", playing: waitPlaying }`。
     - **正常 `transportTick()`（`activeAudioMode === "midi_wait"`）**：
       - 呼叫 `const res = waitEngine.advance(dtSec, { rate: getSpeed(), abEndSec: null })`。
       - 若 `res.triggerAccomp.length > 0`：呼叫 `pianoSampler.triggerNotes(res.triggerAccomp, { audioCtx, bpm: getActiveBpm(), rate: getSpeed(), anchorSec: res.acompAnchorSec, startAtCtxTime: waitStartCtxTime || null })` 並記錄 `lastAccompTriggerCtxTime`。
       - 呼叫 `syncVisualsToTime(res.currentSec, "piano", true)`、`updateTransportReadout(res.currentSec, getPianoDuration())` 與 `pianoRoll.setMidiOverlay({ pressedMidis, waitingMidis: res.waitingMidis, flashes })`。
       - A–B 循環直接沿用既有 `practiceCtrl?.checkAbLoopWrap?.(getActivePlaybackState())`（不需修改 `practice_tools.js` 新增 bridge）；若 `res.ended` 為 `true`，先執行 `if (practiceCtrl?.handleEndedForLoop?.(getActivePlaybackState())) return;` 再呼叫 `stopAllPlayback(true)`。
     - **正常 `onNoteOn(midi)`（`midiPracticeMode === "wait"` 且 `waitPlaying && waitEngine` 且非 Count-in）**：
       - 呼叫 `const r = waitEngine.handleNoteOn(midi, { rate: getSpeed() })`。
       - `r.status === "partial_hit" || r.status === "hit"`：`midiManager.setFlash(midi, "hit")`，更新 overlay（`waitingMidis: r.remainingMidis`）。
       - `r.status === "step_complete"`：`midiManager.setFlash(midi, "hit")`，若 `r.triggerAccomp.length > 0` 呼叫 `pianoSampler.triggerNotes(r.triggerAccomp, { audioCtx, bpm: getActiveBpm(), rate: getSpeed(), anchorSec: r.acompAnchorSec })`，更新 overlay（`waitingMidis: []`）。
       - `r.status === "wrong"`：`midiManager.setFlash(midi, "wrong")`，更新 overlay（`waitingMidis: r.remainingMidis`）。
       - `r.status === "neutral"`：不設紅綠 flash，僅維持 `pressedMidis` 琥珀亮燈。
     - **跳過步驟（`skipWaitStep()`）**：呼叫 `const r = waitEngine.skipCurrentStep()`；若 `r.skipped && r.triggerAccomp.length > 0` 呼叫 `pianoSampler.triggerNotes(r.triggerAccomp, { audioCtx, bpm: getActiveBpm(), rate: getSpeed(), anchorSec: r.acompAnchorSec })`；清空 `waitingMidis` overlay 並更新 `lastWaitTickMs = performance.now()`。綁定至 `#midi-skip-btn`、`#stand-focus-skip-btn` 與 `Tab` 快捷鍵（僅當 `waitPlaying && waitEngine?.getState?.().waiting` 且焦點不在輸入框時觸發並 `e.preventDefault()`）。
   - **連線與權限拒絕接線**：`#midi-connect-btn` 點擊執行 `const res = await midiManager.connect()`；若 `!res.ok && res.reason === "denied"`，以 `window.LyricsUI?.showToast?.("MIDI 權限已被拒絕，請於瀏覽器設定允許 MIDI 存取後重試", "error", 4500)` 提示；若 `!midiManager.isSupported()` 顯示友善引導 Toast。
   - **Seek / A–B 與原生 `<audio>` 事件優先順序**：
     - `seekActiveTransport(targetSec)`：在 Wait Mode 下**不**把 `waitPlaying` 設為 `false`（保留播放中狀態以支援 A–B `fromLoop: true` 無縫折返與播放中跳轉），僅呼叫 `waitEngine.seekToSec(targetSec)`、`pianoSampler?.stopAllVoices?.()`、`lastWaitTickMs = performance.now()` 並同步畫面與 overlay；在 Follow Mode 下呼叫 `followEval.reset(getUnifiedScoreSec({ t: targetSec, mode: transportSource === "stems" ? "compare" : "piano", path: "" }))`。
     - `pauseActiveTransport()`、`stopAllPlayback(resetToStart)`、切譜 `loadOsmdScore()`、關閉 Wait Mode、裝置斷線：一律設 `waitPlaying = false`、`stopRaf()`、`pianoSampler?.stopAllVoices?.()` 並清理 overlay。
     - 原生 `<audio>` 事件保護：`audioPiano` 與 `audioCompare` 的 `play` 監聽器啟動前先停掉 `waitPlaying`；`pause` / `ended` / `seeked` 監聽器僅在 `activeAudioMode === "piano"` 或 `"compare"` 時動作，絕不在 `activeAudioMode === "midi_wait"` 時誤觸 `stopRaf()` 或 `stopAllPlayback()`。
   - **Live Follow 完整整合與重置掛鉤**：
     - `transportTick()` 與 `onNoteOn` 在 `midiPracticeMode === "follow"` 且 `isCurrentlyPlaying()` 時呼叫 `const scoreSec = getUnifiedScoreSec(st)`（若 `scoreSec !== null` 才呼叫 `followEval.advance(scoreSec, speed)` / `handleNoteOn(midi, scoreSec, speed)`），更新 `#midi-stats-pill` 與 `midiManager.setFlash`。
     - 在 `seekActiveTransport`（含 A–B `fromLoop: true`）、`playActiveTransport`（由停止啟動）與 `setHandPracticeMode` 兩條分支重建 `followEval` 後，一律立即呼叫 `followEval.reset(currentScoreSec)`。
     - 停止或播畢且 `judged >= 1` 時以現有 Toast 顯示結算摘要。
   - **視窗失焦與 Debug API**：視窗 `blur` 呼叫 `midiManager.handleWindowBlur()`；更新 `window.PianoStudioDebug` 暴露 `getMidiState`、`setMidiPracticeMode`、`getWaitEngineState`、`getFollowStats`、`getFollowTargets`、`getUnifiedScoreSec: () => getUnifiedScoreSec(getActivePlaybackState())`、`getLastAccompTriggerCtxTime`。

- [ ] **Step 4: 執行伺服器自測與全部 Node 單元測試確認 GREEN**

Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test; if ($LASTEXITCODE -eq 0) { node tools/pwa_builder/test_midi_practice.js }; if ($LASTEXITCODE -eq 0) { node tools/pwa_builder/test_piano_sampler.js }; if ($LASTEXITCODE -eq 0) { node tools/pwa_builder/test_piano_roll.js }; if ($LASTEXITCODE -eq 0) { node tools/pwa_builder/test_practice_tools.js }`
Expected: 全部 PASS（`ui --self-test` 24/24）。

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/ui.py pianosheet/ui_static/index.html pianosheet/ui_static/style.css pianosheet/ui_static/app.js pianosheet/selftest_ui.py
git commit -m "feat(app): integrate USB-MIDI wait mode and live follow into PianoStudio UI"
```

---

### Task 5: 離線 PWA 建置與 Playwright Mock `Casio GP-310` E2E 驗收

**Files:**
- Modify: `tools/pwa_builder/verify_pwa.py`
- Rebuild: `dist/pwa`（透過 `build_pwa.py` 建置驗證；`dist/` 為 gitignored 輸出不進版控）

**Interfaces:**
- Consumes: `window.PianoStudioDebug`（含 `getUnifiedScoreSec()`, `getMidiState()`, `getWaitEngineState()`, `getFollowStats()`, `getFollowTargets()`, `getLastAccompTriggerCtxTime()`）、`navigator.requestMIDIAccess`（於 `verify_pwa.py` 透過 Playwright `context.add_init_script` 注入可控 Mock `Casio GP-310` 裝置與 `window.__mockMidi` 派發器）。
- Produces: `verify_pwa.py` 端對端驗證報告（於既有 `1024×768` 橫向與 `768×1024` 直向 **viewport emulation** 迴圈內執行零水平溢位與核心驗證，搭配 Web MIDI Mock context 與權限拒絕／不支援降級 context，零 console/pageerror；真機 iPad 行為由實機 Release Gate 驗收）。

- [ ] **Step 1: 更新 `tools/pwa_builder/verify_pwa.py` 測試基礎設施、專用雙手和弦 Fixture 與 Mock `Casio GP-310` E2E 驗收情境**

先在 `verify_pwa.py` 完成三項基礎設施準備：
- 新增可注入之 Mock Web MIDI `add_init_script`（支援 `mode: "ok" | "denied" | "unsupported"`，提供 `window.__mockMidi.send(bytes)`、`disconnect()`、`reconnect()`）。
- 確認／建立**確定性多小節雙手和弦 MusicXML Fixture**（含明確 `staff=1` RH 與 `staff=2` LH、和弦與多拍步驟，如 m.1 RH `[60, 64]` + LH `[48]`、RH `[67]` 等），使 E2E 可直接透過 `getWaitEngineState().waitingMidis` 與 `getFollowTargets()` 精準發送目標 MIDI。
- 在 `1024×768` 與 `768×1024` 兩個 viewport orientation 迴圈中驗證 MIDI 控制列零水平溢位與核心流程：

1. **Mock Web MIDI 連線與熱插拔**：點擊 `#midi-connect-btn` 驗證自動選取 `Casio GP-310` 並啟用 `#midi-mode-select`；模擬 `disconnect()` 後 `reconnect()` 驗證斷線清理且重連恢復接收。
2. **Wait Mode 雙手、A–B 循環與無音訊曲包**：
   - 切至 `wait`，按播放確認進入 `waiting === true`；依 `waitingMidis` 送出部分和弦鍵驗證 `remainingMidis` 縮減；送出錯誤鍵確認仍停等且 `wrongCount` 遞增；送出剩餘正確鍵解除停等推進；點 `#midi-skip-btn` 跳過下一步驟。
   - **Wait Mode A–B 循環**：設定小節 A–B 範圍並啟用循環，推進至 B 端驗證自動折返至 A 端且維持 `waitPlaying === true` 不停住。
   - 驗證暫停、Seek、切換變體、關閉 Wait Mode 與模擬 `disconnect()` 皆正確處理時鐘與清空 `pressedMidis`/`waitingMidis`。
   - **無音訊曲包旁路（Review Focus #2）**：清除 `audioPiano.dataset.src` 後啟動雙手 Wait Mode，驗證仍正常進入 `waiting === true`。
3. **Wait Mode 單手（`lh`）與 Count-in 對齊（Review Focus #3）**：
   - 開啟預備拍並切至 `lh`，按播放；於 Count-in 倒數期間送出第 0 秒目標鍵，斷言不提前鎖存、`stepIdx` 不變且 `pianoSampler.getActiveVoiceCount() === 0`；倒數結束後送出 `RH` 目標鍵，斷言推進、觸發 `piano_sampler` 伴奏且 `getLastAccompTriggerCtxTime() >= waitStartCtxTime`。
4. **Live Follow 全音源（`piano`、`piano_sampler`、`stems`／白鍵）與重置（Review Focus #5）**：
   - 依序於 `piano`（雙手）、`piano_sampler`（`lh` 單手）與 `stems`（含白鍵分軌）模式下開啟 `follow` 播放，由 `PianoStudioDebug.getFollowTargets()` 與 `getUnifiedScoreSec()` 取得當前窗口目標鍵並送出正確鍵與錯誤鍵，驗證 `#midi-stats-pill` 即時更新。
   - 測試 Seek、A–B 折返與播放中切換 `handPracticeMode`（`both` → `lh`）皆正確呼叫 `followEval.reset(currentScoreSec)`，不殘留舊統計且不把過去音符標為 `miss`；停止後驗證結算 Toast 顯示。
5. **權限拒絕與不支援 Web MIDI 降級**：於 `denied`（`SecurityError`）與 `unsupported`（無 `navigator.requestMIDIAccess`）兩個 context 開啟頁面，點擊 `#midi-connect-btn` 確認皆顯示對應引導 Toast 且零 `console.error` / `pageerror`。

- [ ] **Step 2: 建置離線 PWA 並執行完整回歸驗證**

Run:
```powershell
.\.venv\Scripts\python.exe tools/pwa_builder/build_pwa.py --self-test
if ($LASTEXITCODE -eq 0) { .\.venv\Scripts\python.exe tools/pwa_builder/build_pwa.py --out dist/pwa --verify }
if ($LASTEXITCODE -eq 0) { .\.venv-guide\Scripts\python.exe tools/pwa_builder/verify_pwa.py }
```
Expected:
- `build_pwa.py --self-test` PASS
- `build_pwa.py --out dist/pwa --verify` PASS（`sw.js` 預快取含 `./midi_practice.js`）
- `verify_pwa.py` 全數 PASS（`1024×768` 與 `768×1024` viewport emulation 零 error）

- [ ] **Step 3: 執行全套自動化回歸確認無退化**

Run:
```powershell
.\.venv\Scripts\python.exe -m pianosheet.ui --self-test
if ($LASTEXITCODE -eq 0) { .\.venv\Scripts\python.exe -m pianosheet.selftest_pack }
if ($LASTEXITCODE -eq 0) { node tools/pwa_builder/test_midi_practice.js }
if ($LASTEXITCODE -eq 0) { node tools/pwa_builder/test_piano_sampler.js }
if ($LASTEXITCODE -eq 0) { node tools/pwa_builder/test_piano_roll.js }
if ($LASTEXITCODE -eq 0) { node tools/pwa_builder/test_practice_tools.js }
if ($LASTEXITCODE -eq 0) { node tools/pwa_builder/test_storage_adapter.js }
```
Expected: 全部 100% PASS。

- [ ] **Step 4: Commit**

```powershell
git add tools/pwa_builder/verify_pwa.py
git commit -m "test(e2e): add Mock Casio GP-310 Web MIDI wait and follow E2E verification"
```

---

### 實作後實機 Release Gate（手動，完整對應規格 Section 6.4）
完成 Task 1–5 並合併後，使用者於真實硬體逐項實測：
- **Casio GP-310 + iPad（Web MIDI Browser 離線 PWA）**：實機 USB-B → USB-C 連線、拔插熱插拔自動重連／斷線自動暫停、權限拒絕降級提示、離線 PWA 載入 `piano_bank.bin` 與單手伴奏延遲體感、快彈斷奏與延音踏板無卡鍵殘留。
- **Casio GP-310 + Windows Chrome / Edge / 桌面版（WebView2）**：雙手 Wait Mode 零雙重回音、單手 Wait Mode 伴奏對拍與 A–B 循環流暢度、自由跟彈配原曲／白鍵分軌無時間軸偏移與結算統計。
