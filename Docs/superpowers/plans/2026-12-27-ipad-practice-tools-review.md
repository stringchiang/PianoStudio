# 審查：2026-12-27 iPad 練琴 Implementation Plan

- **Target**: `Docs/superpowers/plans/2026-12-27-ipad-practice-tools.md`
- **Spec**: `Docs/superpowers/specs/2026-12-27-ipad-practice-tools-design.md`（Draft v3）
- **Method**: 唯讀審查，對照現有 `app.js`、測試檔案與 git 狀態；未修改計畫，也未執行測試。
- **Constraint**: 依使用者指定，Basalt 是 local AI，一次只執行一個 task。

## 總結

計畫與 Draft v3 的架構、函式簽名、支援路徑、OSMD 旗標、深色模式 overlay、Count-in 鎖與真機驗收方向大體一致，也正確納入「一次一個 task」的 Basalt 限制。

**但在進入 Task 1–6 前，仍建議先補幾個執行層缺口**，尤其 Count-in 的 async 起音準備、外部 seek 接線、wrapInProgress 與使用者停止的優先順序，以及驗收覆蓋範圍。

---

## 1. Count-in 的精準起音契約與 async 準備不匹配

計畫 Task 4 說要讓 `startStemBufferSources()`／`startPianoWaPlayback()` 支援 `startAtCtxTime`（計畫 222），但現有 `startPianoWaPlayback()` 會在起音前 await `fetch()`、`arrayBuffer()` 與 `decodeAudioData()`（`app.js:1357-1392`）。若 Count-in 已經倒數完成，才進入這些 async 步驟，`audioStartCtxTime` 可能已過期，無法達到規格的精準起音。

**建議修正**：Count-in 前先完成 audio buffer／media 準備，或把「準備完成」納入 requestPlay 状态機；若準備不及，明確降級並修正精度承諾，不要只加 optional startAtCtxTime。

## 2. 外部 seek 接線不完整

計畫的 controller interface 有 `notifyExternalSeek()`（計畫 115），但 Task 4 的實作清單沒有明確接線進度條、點小節／段落、模式或速度切換等外部 seek（計畫 221–226）。Draft v3 第 51 條要求區外操作停用循環並保留標記，Count-in 也必須在 Seek 時取消。

**建議修正**：列出所有 seek 入口，統一呼叫 `notifyExternalSeek()`，並補測進度條、箭頭、點小節、段落與模式切換。

## 3. wrapInProgress 不能阻擋使用者主動停止

計畫 Task 4 說要把 `isWrapInProgress()` 接進 `stopAllPlayback()`（計畫 205、223）。若不區分 ended／duration 自動停止與使用者主動 stop、切歌、切譜面，使用者在 wrap 期間可能無法停止。

**建議修正**：wrapInProgress 只抑制自動 ended／duration stop；使用者 stop／cut/reset 必須優先執行並取消 wrap／Count-in。補測這個優先順序。

## 4. pointerdown 會把一般點擊誤判為手動捲動

計畫 Task 4 與 Draft v3 都要求在 `pointerdown` 呼叫 `notifyManualScroll()`（計畫 208、spec 176）。點小節或 A–B 選點也是 pointerdown，會白白暫停自動跟隨 4 秒。

**建議修正**：以 wheel、touchmove 或 pointermove 的移動量／閾值判斷真捲動；pointerdown單純點擊不應觸發抑制。

## 5. 自動化驗收與計畫宣稱的覆蓋範圍不一致

計畫 Task 5 宣稱驗證點小節跳播、段落鍵、A–B、Count-in（計畫 249），但詳細步驟只實際測試 A–B 選點／高亮、Count-in 按鈕 toggle 與 focus mode（計畫 253–258）：

- 沒有斷言點小節後的 transport time／cursor。
- 沒有實際點段落鍵並驗證跳轉。
- 沒有驗證 A–B 實際回跳，只驗證高亮出現。
- Count-in 只切開關，沒有驗證排程、倒數、取消或主音訊不重疊。
- 零 `/api/*` 沒有包含 `/files/*`，離線 PWA 若新增 `/files` 請求可能漏測。

**建議修正**：補 behavior assertions，並在 offline reload 後檢查所有 backend 請求（`/api/*`、`/files/*`）。

## 6. 純邏輯測試有明顯缺口

計畫 Task 1 的 interfaces 包含 `synthesizeFallbackSyncMap()`（計畫 63），但 Step 1 測試清單沒有為它編寫測試（計畫 67–79）。此外還應補：

- `shouldWrap()` 的 `currentSec > endSec`、null／NaN、`endSec <= startSec`。
- stanza `audio_end_s = null`、相同 start、nested／包含型重疊。
- partial rehearsal 的中段缺口。
- CountInScheduler 已排程 oscillator 後 cancel、多次 start 的世代號保護、onDone 時間戳與 accent 排程。

這些都與 Draft v3 的契約直接相關，不應只靠實機 checklist 覆蓋。

## 7. bridge 與 lifecycle 契約仍不夠具體

計畫只寫 `initPracticeController(bridge)`（計畫 115、201），沒有列出 bridge 必須提供的精確方法與回傳值。Task 4 也只在 `renderPendingOsmdIfNeeded()` 接 onScoreReset／onScoreRendered（計畫 224），沒有明確覆蓋所有切歌／變體 reset 路徑。

**建議修正**：補 bridge API 表，並在 song／variant／score change 的實際入口呼叫 onScoreReset，而非只依賴 OSMD render。

## 8. 全套回歸與 clean git status 有兩個問題

1. 計畫 Task 6 的完整回歸省略 `pianosheet/selftest_lyrics.py`（計畫 279–293），而本專案直接修改 lyrics 互動與段落解析，應加入 `python -m pianosheet.selftest_lyrics`。
2. Task 6 期望 `git status --short` 乾淨（計畫 296–299），但目前 spec、plan 與 review 文件都是 untracked；Task 1–5 的 commits 只加入 code/test 文件，不會自動解決這些文件。

**建議修正**：加入 lyrics 回歸；並決定是否提交 Docs 文件，或把驗收改成「code changes 已 commit、僅保留已知的 Docs untracked」。

## 9. 小型但應修正的文件不一致

- 計畫 Review Focus #1 使用 m.61 → m.62（計畫 26），Task 1 測試則使用 0-based m.60／m.61（計畫 73）。應統一並標明是 0-based 還是 MusicXML 1-based measure number。
- `initPracticeController(bridge)` 的橋接方法、onDone 時間戳、fallback sync map 的 base BPM來源，也應在計畫中明確，避免每個 worker 各自詮釋。

---

## 建議執行前的最小修正清單

1. Count-in 前的 audio prepare／ late-start fallback。
2. 所有外部 seek 的 `notifyExternalSeek()` 接線與測試。
3. wrapInProgress 與使用者 stop 的優先順序。
4. pointerdown 改為真捲動偵測。
5. 補 Task 1／Task 5 的 behavior 與 fallback 測試。
6. 補 lyrics 回歸，並修正 Task 6 的 clean-tree 判定。

## 方向可保留

- 任務拆分、TDD RED→GREEN、單一 Basalt task、純邏輯與瀏覽器控制器分離都合理。
- Draft v3 的時間基準、路徑矩陣、OSMD旗標、深色模式 overlay 與真機 release gate 都有納入。
- Task 3 的 `.osmd-stage-inner` 兄弟 overlay 設計可直接解決深色反色問題。
