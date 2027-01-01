# 專案 4 設計規格：Casio GP-310 USB-MIDI 連接、Wait Mode 停等跟彈與即時評分回饋

- **日期**：2026-12-27
- **狀態**：Draft v2（待使用者核准）
- **適用範圍**：Windows 桌面／本機伺服器版（Chrome / Edge / Edge WebView2）+ iPad 離線 PWA（使用支援 Web MIDI 的第三方瀏覽器，如 Web MIDI Browser；不支援 Web MIDI 的瀏覽器如一般 Safari 顯示引導提示並維持其餘功能正常）
- **關聯文件**：
  - 專案 2：[2026-12-27-ipad-practice-tools-design.md](2026-12-27-ipad-practice-tools-design.md)
  - 專案 3：[2026-12-27-practice-audio-solfege-design.md](2026-12-27-practice-audio-solfege-design.md)

---

## 1. 背景、目標與非目標

### 1.1 使用者需求與硬體情境
1. **硬體配置**：使用者將 Casio GP-310 電鋼琴透過 USB-B 轉接至置於譜架上的 iPad（以 Web MIDI Browser 開啟 PianoStudio PWA），或在 Windows 電腦端以 Chrome／Edge／桌面版直接連接。
2. **核心練琴痛點**：
   - 練生曲時，即使降速到 0.6x，遇到陌生和弦還是會跟丟、來不及找鍵，需要 **Wait Mode（停等模式）**——樂譜與瀑布流推進到下一個目標音（或和弦）時自動暫停，等你按對琴鍵才往下走。
   - 練熟後想檢驗流暢度時，需要 **自由跟彈即時回饋**——正常播放不暫停，但即時在琴鍵上顯示按對（綠）／按錯（紅）並統計命中率、漏彈與誤觸。
3. **與 GP-310 實體發聲的協作**：Casio GP-310 本身會發出高品質鋼琴聲，因此在雙手 Wait Mode 下系統應保持靜音避免雙重回音；在單手 Wait Mode（接續專案 3 的「只聽左手／只聽右手」）下，系統只等待使用者負責的那隻手，並自動用 `piano_sampler.js` 彈出另一手伴奏。

### 1.2 核心目標（Goals）
1. **標準 Web MIDI 裝置連線與熱插拔（`midi_practice.js`）**
   - 使用標準 W3C `navigator.requestMIDIAccess({ sysex: false })`，同時相容 Windows Chrome/Edge/WebView2 與 iPad Web MIDI Browser。
   - 正確處理電鋼琴常見 MIDI 細節：Note-On `velocity === 0` 視為 Note-Off、忽略 Active Sensing (`0xFE`) / Timing Clock (`0xF8`) / SysEx (`0xF0`)、解析延音踏板 CC 64、過濾音域 `MIDI 21..108`。
   - 監聽 `onstatechange` 支援 GP-310 熱插拔、自動優先選取上次裝置或名稱含 `Casio / GP-310 / Piano` 的裝置、切換裝置時乾淨解除舊監聽防止重複事件。
   - 在不支援 Web MIDI 的瀏覽器（如一般 iPad Safari）顯示友善提示且零報錯。
2. **Wait Mode（停等跟彈模式）**
   - 將目前樂譜解析出的音符（已合併連結線）依 `wnStart` 分組為「和弦步驟序列 `steps[]`」（`<= 25 ms` 內同時起音合併為同一步，連結線續音不重複要求）。
   - 使用獨立 `requestAnimationFrame` 平滑步進時鐘（`path: "midi_wait"`），不對 `<audio>` 反覆 `pause()`/`play()`，徹底避免爆音與延遲。
   - **步驟判定**：支援自然滾奏／分指按齊（同一步驟內按對的目標音符會鎖存進 `matchedInStep`，不強制同毫秒按下，但重複音符需重新 `noteOn`）；附固定真實體感 `150 ms` 提前按鍵寬容窗（換算為 `0.15 * rate` score seconds）；在停等中或提前寬容窗內按錯鍵於鍵盤閃紅但不推進（距離下一目標超過提前窗的空檔按鍵僅亮琥珀色不計誤觸）；提供「⏭ 跳過」按鈕（或停等時按 `Tab`）防止卡死。
   - **單雙手整合**：
     - 雙手模式（`handPracticeMode === "both"`）：等待左右手全部目標音，系統靜音。
     - 只聽左手（`handPracticeMode === "lh"`，練右手）：只等待 `RH` 音符，抵達含 `LH` 伴奏的步驟（含純左手自動通過步驟）時透過 `piano_sampler.js` 新增的 `triggerNotes()` 自動彈出左手伴奏。
     - 只聽右手（`handPracticeMode === "rh"`，練左手）：只等待 `LH` 音符，系統自動彈出右手伴奏。
   - **與既有練習工具整合**：完整相容 0.6x–1.0x 變速、預備拍（Count-in）、A–B 循環、點小節跳轉、段落跳轉、白鍵模式、首調／固定調與譜架專注模式。
3. **自由跟彈模式（Live Follow 即時回饋與正確率統計）**
   - 作為非侵入式監聽器掛載於**任何**現有播放引擎（`piano.wav`、`piano_sampler`、3 軌原曲／白鍵分軌皆支援），所有音源統一經 `timeToWholeNotes(st.t, st.mode) → wnToPianoSec(wn, bpm)` 換算至共用譜面時間軸。
   - 以真實牆鐘寬容窗（1.0x 為 `±180 ms`，慢速適度放寬 `tolWallSec = Math.min(0.24, 0.18 + Math.max(0, 1 - rate) * 0.10)`，再乘以 `rate` 轉為 `tolScoreSec = tolWallSec * rate`）即時比對使用者 `noteOn` 與對應手別的樂譜音符，在 `piano_roll.js` 鍵盤呈現綠（命中）／紅（誤觸）／琥珀（按壓）即時回饋。
   - 即時顯示 `✓ 命中 · ✗ 誤觸/漏彈 · XX%` 統計膠囊；排除曲前／曲後試彈、單手模式下的另一手音符，並防止略早／略晚音符被重複計為 `wrong` 又計為 `miss`；播放結束或停止（當已判定音符 `>= 1`）時以非阻斷 Toast 顯示結算摘要；每次 Seek、A–B 循環折返或重播自動歸零統計。

### 1.3 非目標與反目標（Non-Goals & Anti-Goals）
- **非目標**：
  - 不建立 PC-to-iPad 區網 MIDI WebSocket 轉發伺服器（iPad 端由使用者以 Web MIDI Browser 直接走標準 Web MIDI API）。
  - 不做 MIDI 錄音匯出、演奏力度（velocity）評分、或雲端歷史練習成績資料庫。
  - 不做藍牙 BLE-MIDI 原生掃描（iPad 端若使用 BLE-MIDI 轉接器由 OS／Web MIDI Browser 層透通即可）。
- **反目標**：
  - 絕不對 `<audio>` 反覆 `pause()`/`play()` 實作 Wait Mode（避免爆音與 40–120 ms 延遲）。
  - 絕不因使用者未連接 MIDI 或使用一般 Safari 而干擾既有純看譜／聽音／單手取樣流程。
  - 絕不在任何 JS/CSS 引入 `/static/` 字串。

---

## 2. 方案比較與架構決策（Approaches）

| 方案 | 做法 | 優點 | 取捨 |
|---|---|---|---|
| **方案 1（已採用）** | 新增獨立 UMD 模組 `midi_practice.js`：Wait Mode 採專屬步進時鐘（複用單一 `transportTick` rAF）＋`piano_sampler.triggerNotes()` 單手伴奏；自由跟彈採監聽式時間窗評分；`piano_roll.js` 渲染即時按鍵與目標鍵覆蓋層。 | Wait Mode 零 `<audio>` 停啟爆音與延遲；單手伴奏直接複用專案 3 取樣庫；與 A–B 循環／變速／白鍵／首調完全相容；純邏輯與前端整合可透過 Node＋Playwright Mock MIDI 自動化回歸，搭配實機 Release Gate 驗收。 | Wait Mode 專注鋼琴譜與單手伴奏，不拉扯原曲人聲分軌。 |
| **方案 2（未採用）** | 直接對 `<audio>` / 3 軌分軌反覆呼叫 `pause()`/`play()` 實作 Wait Mode。 | 停等時可帶著原曲人聲走一步停一步。 | 每拍停啟有明顯爆音與 40–120 ms 延遲（iPad 尤甚），且雙手時與 GP-310 重疊發聲。 |

使用者已確認採用 **方案 1**。

---

## 3. 子系統架構與詳細設計

### 3.1 `piano_sampler.js` 擴充：單步即時觸發介面 `triggerNotes` 與 `stopAllVoices`
為支援單手 Wait Mode 每次按對或通過純伴奏步驟時由系統即時彈出另一手，在 `createSamplerPlayer` 新增兩個公開方法：
- **`triggerNotes(notes, opts)`**：
  - `notes`: `Array<{ midi, wnStart, wnEnd, hand }>`（該步驟或單幀跨越之多步驟的伴奏音符列表）
  - `opts`: `{ audioCtx, bpm, rate = 1.0, anchorSec = null, startAtCtxTime = null }`
  - 行為：若已載入取樣庫且 `audioCtx` 可用，建立／確認輸出鏈；計算基準起音時間 `baseCtxTime = Math.max(audioCtx.currentTime + 0.005, Number.isFinite(startAtCtxTime) ? startAtCtxTime : 0)`（供 Count-in 結尾精準對齊，避免倒數期間提前發聲）；若提供 `anchorSec`（預設取該批音符最早的 `wnToPianoSec(wnStart, bpm)`），每顆音符依相對時間差 `delaySec = Math.max(0, (wnToPianoSec(n.wnStart, bpm) - anchorSec) / rate)` 排程於 `baseCtxTime + delaySec`，確保單次 rAF 幀若跨過多個純伴奏步驟，伴奏音符仍按原譜節奏依序發聲而非同時疊響。每顆音符皆共用 `selectNearestSample`、`MAX_VOICES = 48` 聲部上限與 `0.09 s` release 包絡（持續長度 `Math.max(0.08, (wnEnd - wnStart) * (240 / bpm) / rate)`，上限為取樣總長）。
  - 不啟動連續排程計時器。
- **`stopAllVoices()`**（新增公開方法，封裝既有內部 `_stopAllVoices()`）：
  - 立即淡出（`15 ms`）並停止所有進行中與已排程的聲部（含 `triggerNotes` 觸發者），使 `getActiveVoiceCount() === 0`，供 Wait Mode 暫停、停止、切譜與裝置斷線時清理殘留伴奏。

### 3.2 核心模組：`pianosheet/ui_static/midi_practice.js`（零依賴 UMD）
同時支援 Node (`module.exports`) 與瀏覽器 (`window.PianoMidiPractice`)，程式碼零 `/static/` 字串。

#### A. 純邏輯函式（Node 單元測試必測）
1. **`parseMidiMessage(data)`**：
   - 輸入：`Uint8Array` 或數字陣列 `[status, data1, data2]`。
   - 規則：
     - 忽略即時訊息（`status >= 0xF0`，如 `0xFE` Active Sensing、`0xF8` Clock、`0xF0` SysEx）→ 回傳 `null`。
     - `cmd = status & 0xF0`，`channel = status & 0x0F`。
     - `cmd === 0x90` 且 `data2 > 0` → `{ type: "noteOn", midi: data1, velocity: data2, channel }`（若 `midi < 21 || midi > 108` 回傳 `null`）。
     - `cmd === 0x80` 或 (`cmd === 0x90 && data2 === 0`) → `{ type: "noteOff", midi: data1, velocity: data2, channel }`（若 `midi < 21 || midi > 108` 回傳 `null`）。
     - `cmd === 0xB0 && data1 === 64` → `{ type: "sustain", down: data2 >= 64, value: data2, channel }`（供狀態記錄／除錯顯示，**不參與**琴鍵判定或鎖存，詳見 3.2 B 延音合約）。
     - 其餘訊息 → 回傳 `null`。
2. **`resolveHandRoles(handPracticeMode, canSplitHands)`**：
   - 若 `!canSplitHands` 或 `handPracticeMode === "both"`：回傳 `{ userHands: ["LH", "RH"], accompHands: [] }`。
   - 若 `handPracticeMode === "lh"`（系統播左手、使用者練右手）：回傳 `{ userHands: ["RH"], accompHands: ["LH"] }`。
   - 若 `handPracticeMode === "rh"`（系統播右手、使用者練左手）：回傳 `{ userHands: ["LH"], accompHands: ["RH"] }`。
3. **`buildPracticeSteps(notes, bpm, { handPracticeMode, canSplitHands, chordToleranceSec = 0.025 })`**：
   - 依 `wnStart` 遞增掃描 `notes`（已由 `parseMusicXml` 合併連結線），將 `wnToPianoSec(n.wnStart, bpm) - groupAnchorSec <= chordToleranceSec` 的音符合併成同一個步驟。
   - 每個步驟回傳：
     ```js
     {
       index: number,
       wnStart: number,
       sec: number, // wnToPianoSec(wnStart, bpm)
       userMidis: number[], // 去重遞增排序，僅含 userHands 的音符
       accompNotes: Array<Note>, // 僅含 accompHands 的音符
     }
     ```
4. **`createWaitEngine({ steps, durationSec })`**（純狀態機，不依賴 DOM／rAF；**時間單位約定**：`currentSec`、`step.sec`、`durationSec`、`abEndSec` 一律為 **1.0x score seconds**，`dtSec` 為 **wall-clock seconds**，每次推進換算為 `scoreDelta = dtSec * rate`）：
   - 內部狀態：`currentSec`, `stepIdx`, `waiting`, `matchedInStep: Set<number>`, `completedSteps: number`, `wrongCount: number`, `skippedCount: number`。
   - **公開讀取方法**：
     - `getCurrentTime() -> number`：回傳 `currentSec`。
     - `getState() -> { currentSec, stepIdx, waiting, waitingMidis, completedSteps, wrongCount, skippedCount }`（其中 `waitingMidis` 為停等時尚未按齊的 `step.userMidis.filter(m => !matchedInStep.has(m))`，非停等時為 `[]`）。
   - **`seekToSec(targetSec)`**：設 `currentSec = Math.max(0, Math.min(durationSec || Infinity, targetSec))`，將 `stepIdx` 定位至第一個 `step.sec >= currentSec - 0.02` 的步驟，清空 `matchedInStep`，`waiting = false`。
   - **`advance(dtSec, { rate = 1.0, abEndSec = null })`**：
     - 回傳 `{ currentSec, waiting, waitingMidis, triggerAccomp: Array<Note>, acompAnchorSec: number | null, reachedAbEnd: boolean, ended: boolean }`。
     - 若目前 `waiting === true`：不推進 `currentSec`（伴奏亦同步停等，符合 Wait Mode「時間於目標音暫停」本質，待使用者按齊或跳過才繼續前進），回傳當前 `waitingMidis`。
     - 若 `waiting === false`：計算 `const prevSec = currentSec; const nextSec = currentSec + Math.max(0, dtSec) * rate;`。
       - 掃描 `steps[stepIdx]`（當 `step.sec <= nextSec + 1e-4` 且若 `abEndSec !== null` 須滿足 `step.sec < abEndSec - 1e-4`）：
         - 若 `step.userMidis.length === 0`（純伴奏自動通過步驟）：將 `step.accompNotes` 附加至 `triggerAccomp`（保留每顆音符原本 `wnStart` 以供 `triggerNotes` 依序排程，`acompAnchorSec` 記錄首筆 `prevSec`），`stepIdx += 1`，繼續迴圈。
         - 若 `step.userMidis.length > 0`：
           - 若 `matchedInStep` 已涵蓋全部 `step.userMidis`（於提前寬容窗內已按齊）：附加 `step.accompNotes` 至 `triggerAccomp`，`completedSteps += 1`，清空 `matchedInStep`，`stepIdx += 1`，繼續迴圈。
           - 否則停駐：設 **`currentSec = step.sec`**、`waiting = true`，中斷迴圈並回傳未按齊的 `waitingMidis`（以及停駐前剛經過的 `triggerAccomp`）。
       - 若迴圈結束且未進入 `waiting`：
         - 若 `abEndSec !== null && nextSec >= abEndSec`：設 **`currentSec = abEndSec`**，回傳 `reachedAbEnd: true`。
         - 否則設 **`currentSec = durationSec > 0 ? Math.min(durationSec, nextSec) : nextSec`**；若 `durationSec > 0 && currentSec >= durationSec - 0.02 && stepIdx >= steps.length`，回傳 `ended: true`。
   - **`handleNoteOn(midi, { rate = 1.0 } = {})`**：
     - 提前寬容窗固定為真實體感 `150 ms`（`EARLY_HIT_WALL_SEC = 0.15`），換算為 score 秒數：`earlyScoreSec = 0.15 * Math.max(0.25, rate)`。
     - 檢查目標步驟 `step = steps[stepIdx]`：
       - 若處於 `waiting === true`，**或**未停等但已進入提前寬容窗（`step && step.userMidis.length > 0 && step.sec - currentSec <= earlyScoreSec && step.sec >= currentSec - 0.02`）：
         - 若 `step.userMidis.includes(midi)`：加入 `matchedInStep`，計算 `remainingMidis = step.userMidis.filter(m => !matchedInStep.has(m))`。
           - 若 `remainingMidis.length === 0`：
             - 若原本 `waiting === true`：立即解除停等（`waiting = false`、`completedSteps += 1`、`stepIdx += 1`、清空 `matchedInStep`），回傳 `{ status: "step_complete", triggerAccomp: step.accompNotes, acompAnchorSec: step.sec, remainingMidis: [] }`。
             - 若仍在提前寬容窗（`waiting === false`）：維持 `matchedInStep`，待 `advance()` 抵達 `step.sec` 時自動通過，回傳 `{ status: "hit", remainingMidis: [] }`。
           - 若 `remainingMidis.length > 0`（和弦部分命中，尚未按齊）：回傳 `{ status: "partial_hit", remainingMidis }`（前端據此立即閃綠並只高亮剩餘未按目標鍵）。
         - 否則（不在 `step.userMidis`）：`wrongCount += 1`，回傳 `{ status: "wrong", remainingMidis: step.userMidis.filter(m => !matchedInStep.has(m)) }`。
       - 其餘時機（距離下一目標步驟 > 提前寬容窗）：回傳 `{ status: "neutral", remainingMidis: [] }`（鍵盤僅亮琥珀色，不計誤觸）。
   - **`skipCurrentStep()`**：
     - 若 `waiting === true` 且 `steps[stepIdx]` 存在：`skippedCount += 1`，`waiting = false`，收集 `triggerAccomp = steps[stepIdx].accompNotes`、`acompAnchorSec = steps[stepIdx].sec`，清空 `matchedInStep`，`stepIdx += 1`，回傳 `{ skipped: true, triggerAccomp, acompAnchorSec }`。
5. **`createFollowEvaluator({ notes, bpm, handPracticeMode, canSplitHands })`**（自由跟彈即時評分器；所有目標與輸入時間皆統一為 **1.0x score seconds**）：
   - 依 `resolveHandRoles` 將音符分為 `targets`（`userHands`，`{ midi, sec, status: "pending" | "hit" | "miss" | "consumed" | "skipped" }`）與 `accompEvents`（`accompHands`，`{ midi, sec }`，用於排除單手練習時誤觸另一手）。
   - 寬容窗換算公式（明確區分 wall-clock 與 score seconds）：
     - `tolWallSec = Math.min(0.24, 0.18 + Math.max(0, 1 - rate) * 0.10)`（1.0x 為 `±180 ms`，0.6x 略放寬至真實 `±220 ms`）。
     - `tolScoreSec = tolWallSec * Math.max(0.25, rate)`（統一轉為 score seconds 與 `target.sec` 比對）。
   - **`reset(fromSec = 0)`**：將 `sec < fromSec - 0.02` 的音符標為 `"skipped"`，`sec >= fromSec - 0.02` 標為 `"pending"`，統計歸零（`hits = 0, missed = 0, wrong = 0`）。
   - **`handleNoteOn(midi, nowScoreSec, rate = 1.0)`**：
     - 若 `targets.length === 0`，或 `nowScoreSec < firstTargetSec - tolScoreSec`（曲前前奏／空拍），或 `nowScoreSec > lastTargetSec + tolScoreSec`（曲尾結束後）→ 回傳 `{ status: "neutral" }`（不計 `wrong`）。
     - 1. **依樂譜順序匹配（防重複音偷竊）**：尋找 `status === "pending" && t.midi === midi && Math.abs(t.sec - nowScoreSec) <= tolScoreSec` 中**樂譜時間最早者（`t.sec` 最小，同 `sec` 取索引最小）** → 標為 `"hit"`，`hits += 1`，回傳 `{ status: "hit", deltaMs: Math.round(((nowScoreSec - t.sec) / Math.max(0.25, rate)) * 1000) }`。此規則保證兩顆相近同音高（如相隔 `0.15 s` 的兩個 `C4`）永遠按順序依序匹配，不會提前偷走後一顆導致前一顆漏彈。
     - 2. 若未命中，檢查是否為單手練習時順手按到另一手音符（`accompEvents` 中存在 `a.midi === midi && Math.abs(a.sec - nowScoreSec) <= tolScoreSec`）→ 回傳 `{ status: "neutral" }`（不扣 `wrong`）。
     - 3. 檢查是否為略早／略晚按到正確目標音（`status === "pending" && t.midi === midi && Math.abs(t.sec - nowScoreSec) <= tolScoreSec * 2.2`，同樣取樂譜時間最早者）→ 標為 `"consumed"`（防止稍後 `advance()` 再重複扣一次 `miss`！），`wrong += 1`，回傳 `{ status: "wrong" }`。
     - 4. 其餘情況 → `wrong += 1`，回傳 `{ status: "wrong" }`。
   - **`advance(nowScoreSec, rate = 1.0)`**：
     - 將所有 `status === "pending" && t.sec < nowScoreSec - tolScoreSec` 標為 `"miss"`，`missed += 1`。
   - **`getStats()`**：回傳 `{ hits, missed, wrong, judged: hits + missed + wrong, accuracyPct: judged > 0 ? Math.round((100 * hits) / judged) : null }`。
6. **`pickPreferredMidiInput(inputs, savedName)`**：
   - 若有連線中（`state === "connected"`）裝置名稱與 `savedName` 相符，優先回傳其 `id`。
   - 否則優先回傳名稱符合 `/casio|gp-?310|digital piano|piano|keyboard/i` 的第一台連線裝置。
   - 否則回傳第一台連線裝置，無裝置時回傳 `null`。

#### B. 瀏覽器 Web MIDI 管理器（`createMidiManager`）
- 支援注入 `requestMIDIAccessFn`（供 Playwright / 單元測試注入 Mock GP-310，真實環境使用 `navigator.requestMIDIAccess.bind(navigator)`）。
- `connect()`：呼叫 `requestMIDIAccess({ sysex: false })`，綁定 `access.onstatechange`，自動以 `pickPreferredMidiInput` 選取輸入裝置並掛上 `onmidimessage`。
- `selectDevice(deviceId)`：解除前一個裝置的 `onmidimessage = null`，記憶名稱於 `localStorage["pianosheet_midi_device_name"]`，綁定新裝置。
- 維護即時按鍵集合 `pressedMidis: Set<number>`、延音踏板狀態 `sustainDown: boolean` 與短暫回饋閃爍表 `flashes: Map<number, { kind: "hit" | "wrong", untilMs: number }>`（持續 `280 ms`），並遵循嚴格清理與延音契約：
  - **Note-Off 與防卡鍵清理**：`noteOff`（含 `noteOn velocity === 0`）立即執行 `pressedMidis.delete(midi)` 並通知重繪；裝置斷線（`onstatechange` → `disconnected`）、切換裝置、換歌、離開 MIDI 模式或視窗失焦（`window.blur`）時，立即執行 `pressedMidis.clear()`、`flashes.clear()` 與 `sustainDown = false` 杜絕卡鍵殘留。
  - **延音踏板（CC 64）明確合約**：`parseMidiMessage` 解析 CC 64 並由管理器更新 `sustainDown` 供狀態／除錯讀取，但 **Wait Mode 停等判定、Live Follow 評分與鍵盤 `pressedMidis` 高亮一律嚴格依據實體琴鍵 `noteOn` / `noteOff` 事件**；踩住延音踏板**不會**在放開實體鍵後讓 `pressedMidis` 維持亮起，亦**不會**用來滿足重複同音步驟。
  - **閃爍過期清理**：`flashes` 在每次繪製前清除 `untilMs <= performance.now()` 的過期項目；每次新增 flash 時設定單一去抖計時器（`290 ms`）補觸發一次重繪，確保即使處於暫停／待機狀態，紅綠閃爍也會在 280 ms 後準時消退不殘留。

### 3.3 `piano_roll.js` 即時 MIDI 視覺回饋層
新增輕量公開方法 `setMidiOverlay({ pressedMidis, waitingMidis, flashes })`（觸發 `render()`，零重解析）：
- **等待中的目標鍵（`waitingMidis`）**：在鍵盤對應白鍵／黑鍵上繪製高對比青金色光框（`#38bdf8` / `#facc15`）與鍵頂指示點，讓使用者一眼鎖定系統正在等哪幾顆鍵。
- **實體按壓鍵（`pressedMidis`）**：
  - 若該鍵處於 `hit` 閃爍 → **翠綠色（`#22c55e`）**。
  - 若該鍵處於 `wrong` 閃爍 → **鮮紅色（`#ef4444`）**。
  - 一般按壓（如未播放試彈）→ **琥珀金色（`#f59e0b`）**。
- **短暫對錯閃爍（`flashes`）**：即使斷奏極快放開，鍵面仍保有 `280 ms` 綠／紅回饋，確保視覺清楚可辨。

### 3.4 與 `app.js`、`practice_tools.js` 完整生命週期整合
- **模式定義**：`midiPracticeMode`: `"off" | "wait" | "follow"`（頁面重新整理預設 `"off"`，避免沒接琴時意外卡在 Wait Mode）。
- **Wait Mode 完整生命週期（`path: "midi_wait"`，複用唯一 `transportTick()` rAF）**：
  - **單一 rAF 防重複**：Wait Mode **不**另開第二條 `requestAnimationFrame`，而是納入 `app.js` 現有唯一 `rafId` / `transportTick()` 分支（`if (activeAudioMode === "midi_wait")`），啟動前一律先 `stopRaf()` 再掛載。
  - **`isCurrentlyPlaying()`**：明確回傳 `stemPlaying || Boolean(pianoSampler?.isPlaying?.()) || waitPlaying || pianoWa.playing || !audioPiano.paused || !audioCompare.paused`。
  - **`getActivePlaybackState()`**：當 `midiPracticeMode === "wait"` 且 `(waitPlaying || waitEngine !== null)` 時，回傳 `{ t: waitEngine.getCurrentTime(), mode: "piano", path: "midi_wait", playing: waitPlaying }`。
  - **無音訊曲包旁路與 Count-in 對齊（`prepareActiveTransportForCountIn` + `startAtCtxTime`）**：
    - `prepareActiveTransportForCountIn(reqGen)` 必須在檢查 `audioPiano.dataset.src` **之前**優先處理 `midiPracticeMode === "wait"` 旁路分支：
      - 若為雙手靜音 Wait Mode（`handPracticeMode === "both"` 或 `!canSplitHands`）：**不依賴** `piano.wav` / `audioPiano.dataset.src`，直接檢查 `Boolean(waitEngine && (pianoRoll?.getNotes?.()?.length || 0) > 0)` 即回傳 `true`（僅有 MusicXML 的純樂譜曲包亦可正常進入 Wait Mode）。
      - 若為單手伴奏 Wait Mode（`handPracticeMode === "lh" | "rh"`）：同樣**不依賴** `audioPiano.dataset.src`，僅確保 `audioCtx.resume()` 與 `await pianoSampler.ensureLoaded(ctx)`（每次 `await` 後檢查 `reqGen !== playRequestGen`），成功且有樂譜音符即回傳 `true`。
    - `playActiveTransport({ startAtCtxTime })` 進入 Wait Mode 時，記錄 `waitStartCtxTime = startAtCtxTime`（若為未來時間）：
      - 在 Count-in 進行中（`practiceCtrl?.isCountInActive?.()`）或尚未抵達 `waitStartCtxTime` 的尾段（`waitStartCtxTime > 0 && audioCtx && audioCtx.currentTime < waitStartCtxTime`）：`transportTick()` **完全不呼叫 `waitEngine.advance()`**（不可傳入 `dtSec = 0`，避免提前處理第 0 秒步驟或變更 `stepIdx`），且 **MIDI `noteOn` 事件一律阻斷不送入 `waitEngine.handleNoteOn()`**（僅做中性按鍵高亮，防止第 0 秒目標音在倒數期間被提前鎖存）。
      - 採用**起音後排程**：抵達 `audioCtx.currentTime >= waitStartCtxTime` 該幀才重設 `lastWaitTickMs` 並開始以 `dtSec = Math.min(0.05, (nowMs - lastWaitTickMs) / 1000)` 呼叫 `waitEngine.advance(...)`，該幀若產生 `triggerAccomp` 即呼叫 `pianoSampler.triggerNotes(..., { startAtCtxTime: waitStartCtxTime })`（於起音後立即發聲，絕不早於倒數結束）。
  - **`pauseActiveTransport()`**：若 `waitPlaying`，設 `waitPlaying = false`、`stopRaf()`、`pianoSampler?.stopAllVoices?.()`（不歸零 `waitEngine` 位置），更新狀態為 `"跟隨：已暫停"` 並釋放 Wake Lock。
  - **`stopAllPlayback(resetToStart)`**：一律設 `waitPlaying = false`、`pianoSampler?.stopAllVoices?.()`；若 `resetToStart` 則 `waitEngine?.seekToSec(0)` 並清除 `waitingMidis`／`flashes` overlay；若為 Follow Mode 且 `judged >= 1` 先顯示結算 Toast 再呼叫 `followEval.reset(0)`。
  - **`seekActiveTransport(targetSec)`**：Wait Mode 下呼叫 `waitEngine.seekToSec(targetSec)`、`pianoSampler?.stopAllVoices?.()` 並立即同步游標與瀑布流；Follow Mode 下將目標秒數經統一換算為 `nowScoreSec` 後呼叫 `followEval.reset(nowScoreSec)`。
  - **即時變速（`speedSelect`）**：Wait Mode 每幀直接讀 `getSpeed()` 傳入 `waitEngine.advance(dtSec, { rate })`，無須停啟；Follow Mode 同步讀取新 `getSpeed()` 動態更新 `tolScoreSec`。
  - **A–B 循環**：`practice_tools.js` 對 `path === "midi_wait"` 套用 `leadWallSec = 0.03`；當 `advance()` 回傳 `reachedAbEnd` 或 `checkAbLoopWrap` 觸發時，折返至 A 點並呼叫 `waitEngine.seekToSec(startSec)`。
  - **離開模式或裝置斷線（`onstatechange` → `disconnected`）**：自動停止 `waitPlaying`（保留當前 `t`）、呼叫 `pianoSampler?.stopAllVoices?.()`、清空 `pressedMidis`/`waitingMidis`/`flashes` overlay；斷線時顯示非阻斷 Toast `"MIDI 裝置已中斷連線"`。
- **自由跟彈（`midiPracticeMode === "follow"`）統一時間基準**：
  - 不干擾任何既有音源播放；無論當前播放 `piano.wav`、`piano_sampler`、原調 `stems` 或白鍵 `shifted stems`，在 `transportTick()` 與 MIDI `noteOn` 回呼中皆透過統一輔助函式計算譜面時間：
    `const st = getActivePlaybackState(); const wn = timeToWholeNotes(st.t, st.mode); const nowScoreSec = window.PianoSampler.wnToPianoSec(wn, currentSyncMap?.bpm || 120);`
  - 以此統一 `nowScoreSec` 呼叫 `followEval.advance(nowScoreSec, speed)` 與 `followEval.handleNoteOn(midi, nowScoreSec, speed)`，確保所有播放引擎零時間軸錯位。
  - **Follow Mode 完整重置掛鉤（Seek / A–B 折返 / 重播 / 換手別）**：
    - `seekActiveTransport(targetSec)`（涵蓋進度條拖曳、點小節／段落跳轉，以及 `practiceCtrl` A–B 循環折返呼叫 `seekToSec(..., { fromLoop: true })`）：將目標秒數統一換算為 `nowScoreSec` 後呼叫 `followEval.reset(nowScoreSec)`，清空舊統計與目標狀態並將起點前音符標為 `"skipped"`。
    - `playActiveTransport()` 從停止狀態或曲首重新開始播放時：以目前 `nowScoreSec` 呼叫 `followEval.reset(nowScoreSec)`。
    - 切換 `handPracticeMode`（`both / lh / rh`）重建 `followEval` 時：重建後**立即**以目前 `currentScoreSec` 呼叫 `followEval.reset(currentScoreSec)`，避免下一幀 `advance()` 將所有過去音符誤標為 `"miss"`。
- **換譜／換歌／換手別一致性**：
  - `loadOsmdScore()` 進入新譜時停止 Wait Mode（`stopMidiWait(false)`）並清除舊 overlay，待新譜解析完成後重建 `waitEngine` 與 `followEval`。
  - 切換 `handPracticeMode`（`both / lh / rh`）時，立即停止殘留伴奏並依新 `resolveHandRoles` 重建 `waitEngine`（保留當前 `t` 並重新定位 `stepIdx`）與 `followEval`（並立刻 `followEval.reset(currentScoreSec)`）。
  - Wait Mode 啟動時若使用者在 `stems` 模式，自動停掉 `stems`、切至 `piano` 模式並將 `stems` 秒數透過 `timeToWholeNotes(t, "compare")` → `wnToPianoSec(wn, bpm)` 精準換算到 `waitEngine.seekToSec(targetPianoSec)`。

---

## 4. 介面配置文字草圖

```text
[Transport / Practice Bar — MIDI Group]
  [🥁 預備拍] | [🎹 雙手][🟣 只聽左手][🔵 只聽右手] | [A][B][🔁][✕] | [🎹 MIDI: GP-310 ▾] [模式：關閉 / Wait / 跟彈 ▾] [⏭ 跳過] [✓42 ✗3 93%] | [🎼 譜架專注]

[Stand Focus Floating Bar]
  [▶/⏸] [⏹] [1.0x ▾] [🥁] [🎹雙手] [⏸ Wait] [⏭] [🔁] [段落跳轉… ▾] [✕ 退出專注]
```

- **未連線／不支援狀態**：
  - 未插琴時：裝置膠囊顯示 `🎹 連接 MIDI`（點擊請求權限並掃描裝置）；模式選單停用（tooltip `"請先連接 USB-MIDI 鍵盤"`）。
  - 一般 Safari（無 `navigator.requestMIDIAccess`）：顯示 `🎹 MIDI (不支援)`，點擊彈出友善引導 Toast（`"此瀏覽器不支援 Web MIDI（iPad 請使用 Web MIDI Browser 開啟，或使用電腦版 Chrome / Edge）"`）。
  - 僅在 `midiPracticeMode === "wait"` 時顯示 `⏭ 跳過` 按鈕；僅在 `midiPracticeMode === "follow"` 且有統計時顯示 `✓ / ✗ / %` 統計膠囊，保持平時介面極簡不雜亂。

---

## 5. 影響檔案清單

| 檔案 | 變更摘要 |
|---|---|
| `pianosheet/ui_static/midi_practice.js`（新增） | UMD Web MIDI 連線管理、封包解析、和弦步驟分組、`createWaitEngine`、`createFollowEvaluator`、`pickPreferredMidiInput` |
| `pianosheet/ui_static/piano_sampler.js` | 新增公開方法 `triggerNotes(notes, { audioCtx, bpm, rate, anchorSec, startAtCtxTime })`（支援多步驟相對時間排程與 Count-in 對齊）與 `stopAllVoices()`（封裝內部 `_stopAllVoices()`） |
| `pianosheet/ui_static/piano_roll.js` | 新增 `setMidiOverlay({ pressedMidis, waitingMidis, flashes })` 與鍵盤等待光框／綠紅琥珀即時回饋渲染 |
| `pianosheet/ui_static/practice_tools.js` | `leadWallSec` 納入 `"midi_wait"` |
| `pianosheet/ui_static/index.html` / `style.css` / `app.js` | 載入 `midi_practice.js`、新增 MIDI 裝置與模式控制群組（含譜架專注列 `Wait`/`⏭`）、整合 `midi_wait` 時鐘與 `follow` 即時評分、更新 `PianoStudioDebug` |
| `pianosheet/ui.py` | `STATIC_ALLOWED_FILES` 加入 `"midi_practice.js"` |
| 測試檔案 | `tools/pwa_builder/test_midi_practice.js`（新增）、`tools/pwa_builder/test_piano_sampler.js`（新增 `triggerNotes` 測試）、`pianosheet/selftest_ui.py`（`_test_24_midi_practice_wiring`）、`tools/pwa_builder/verify_pwa.py`（注入 Mock Casio GP-310 離線 E2E） |

---

## 6. 驗證與驗收標準（Acceptance Criteria）

1. **Node 單元測試（`test_midi_practice.js` & `test_piano_sampler.js`）**：
   - `parseMidiMessage`：Note-On、Note-Off、Note-On `vel=0` 判為 Note-Off、CC 64 Sustain、忽略 `0xFE` Active Sensing／`0xF8` Clock／音域外音符。
   - `pickPreferredMidiInput`：優先記憶裝置、次選 Casio GP-310 名稱匹配、再選首台連線裝置、忽略 `disconnected`。
   - `buildPracticeSteps`：25 ms 內同時起音合併為單一和弦步驟、不同手別角色拆分（`both` / `lh` / `rh` / `!canSplitHands`）。
   - `createWaitEngine`：
     - **多幀時間推進與結束**：連續多次 `advance(dtSec, { rate })` 確認 `currentSec` / `getCurrentTime()` 持續遞增並於曲尾正確觸發 `ended: true`。
     - **停等、部分和弦與鎖存**：抵達目標步驟精準停於 `step.sec`；和弦先按一鍵回傳 `{ status: "partial_hit", remainingMidis }`，按齊回傳 `{ status: "step_complete", triggerAccomp, acompAnchorSec }` 解除停等；按錯鍵回傳 `wrong` 且不推進；寬容窗外回傳 `neutral` 不計誤觸。
     - **變速與壁鐘提前窗**：驗證 `0.6x` 下 `150 ms` 提前窗換算為 `0.15 * 0.6 = 0.09` score seconds（真實體感仍為 `150 ms`）。
     - **單手混合伴奏與多步驟跨越**：單幀跨越多個純伴奏步驟時，驗證 `triggerAccomp` 完整保留各音符原始 `wnStart` 與 `acompAnchorSec`；驗證重複同音須重新 `noteOn`、`skipCurrentStep()`、A–B 循環 `reachedAbEnd` 與 `seekToSec` 重定位。
   - `createFollowEvaluator`：
     - **變速寬容窗方向**：驗證 `1.0x`（`±0.18 s`）與 `0.6x`（`tolWallSec = 0.22 s`，`tolScoreSec = 0.22 * 0.6 = 0.132 s`）邊界命中與超窗誤觸。
     - **重複音高依序匹配**：兩顆相隔 `0.15 s` 的相同音高（如 `C4`）按順序命中第一顆再第二顆，不發生偷竊與誤判漏彈。
     - **防重複扣分與排除規則**：略早／略晚按到正確音高標為 `consumed` 不再被 `advance()` 扣 `miss`；曲前／曲後與單手另一手音符回傳 `neutral` 不計 `wrong`。
     - **重置與換手別**：`reset(fromSec)` 將 `fromSec` 前音符標為 `skipped`（不計 `miss`），統計歸零。
   - `createMidiManager`（Mock Web MIDI）：`noteOff` / `noteOn vel=0` / 斷線 / `window.blur` 正確清除 `pressedMidis` 與 `flashes`；CC 64 踩下與放開更新 `sustainDown` 且**不會**讓已放開的實體鍵留在 `pressedMidis`。
   - `piano_sampler.js`：`triggerNotes` 依 `wnStart - anchorSec` 與 `startAtCtxTime` 排程不同 `startTime`、遵守 `MAX_VOICES`、呼叫公開 `stopAllVoices()` 後 `getActiveVoiceCount() === 0`。
2. **伺服器與 PWA 建置測試**：
   - `ui --self-test`（24/24）：`GET /static/midi_practice.js` 200 OK、腳本載入順序在 `app.js` 之前、DOM 標記齊全、全靜態檔零 `/static/` 字串。
   - `build_pwa.py --self-test` & `--verify` 通過（`sw.js` 完整預快取 `midi_practice.js`）。
3. **Playwright 離線 E2E（`verify_pwa.py`，iPad 橫直向，注入 Mock `Casio GP-310` Web MIDI）**：
   - 模擬點擊「連接 MIDI」自動選取 `Casio GP-310` 並顯示連線狀態。
   - **Wait Mode 雙手與無音訊曲包**：
     - 開始播放後自動推進至第 1 目標和弦並進入 `waiting === true`；送出部分和弦鍵驗證剩餘目標更新；送出錯誤鍵確認仍停等且 `wrongCount` 增加；按齊解除停等推進；點 `⏭ 跳過` 前進。
     - 驗證**無音訊檔（僅 MusicXML）曲包**可直接進入 Wait Mode 不被 `prepareActiveTransportForCountIn` 擋下。
     - 驗證暫停（`pause`）、停止（`stop`）、Seek、切變體、關閉 Wait Mode 與模擬裝置斷線（`disconnected`）均立即停止時鐘與殘留伴奏並清除鍵盤 overlay。
   - **Wait Mode 單手（`lh`）與 Count-in 對齊**：
     - 開啟 Count-in 啟動 Wait Mode：驗證倒數期間送出第 0 秒目標鍵**不會**提前鎖存，倒數結束後才進入正常停等與伴奏觸發。
     - 確認僅等待 `RH` 音符，按對時透過 `piano_sampler` 觸發 `LH` 伴奏。
   - **自由跟彈（Live Follow）跨引擎與重置**：
     - 正常播放（含 `piano` 與 `stems`／白鍵分軌）中送出對應譜面時間之目標鍵與錯誤鍵，驗證統一時間基準命中與即時統計膠囊（`✓` / `✗` / `%`）。
     - 驗證 Seek、A–B 循環折返與播放中切換 `handPracticeMode`（`both` → `lh`）皆正確呼叫 `followEval.reset(currentScoreSec)`，不殘留舊統計且不把過去音符誤標為 `miss`；停止後顯示結算 Toast。
   - **無 Web MIDI 降級**：確認不支援環境下無任何 console/pageerror。
4. **實機硬體 Release Gate 清單（上線前手動實測，自動化 Mock 無法取代）**：
   - **Casio GP-310 + iPad Web MIDI Browser**：實機 USB-B → USB-C 連線、拔插熱插拔自動重連／斷線自動暫停、權限拒絕降級提示、離線 PWA 載入 `piano_bank.bin` 與單手伴奏延遲體感、快彈斷奏與延音踏板無卡鍵殘留。
   - **Casio GP-310 + Windows Chrome / Edge / 桌面版（WebView2）**：雙手 Wait Mode 零雙重回音、單手 Wait Mode 伴奏對拍與 A–B 循環流暢度、自由跟彈配原曲／白鍵分軌無時間軸偏移。

---

## 7. 留給實作階段（Builder）決定的細節
- `piano_roll.js` 等待目標鍵光框的脈動動畫頻率或靜態高亮細部色票微調。
- 裝置選單採原生 `<select>` 或下拉選單樣式（以在 iPad 橫直向零水平溢位、觸控高度 `>= 36px` 為準）。
- `Tab` 跳過快捷鍵在焦點位於輸入框時保持停用（沿用現有 `keydown` 規則）。
