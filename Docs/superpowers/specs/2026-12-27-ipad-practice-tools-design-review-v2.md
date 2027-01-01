# 審查：2026-12-27 iPad 練琴設計規格 Draft v2

- **Target**: `Docs/superpowers/specs/2026-12-27-ipad-practice-tools-design.md`
- **Method**: 唯讀靜態審查，對照現有 `app.js`、sync map、lyrics、MusicXML、OSMD bundle 與 CSS；未修改原規格，也未執行測試。
- **Review constraint**: 依使用者指定，Basalt 是 local AI，一次只執行一個 task。

## 總結

Draft v2 明顯改善了舊版：補上統一時鐘／`requestPlay()` 的前提、支援矩陣、Count-in 拍長輸入、A–B 外區點擊規則、 wall-clock lead 換算、OSMD DOM 座標、段落穩定 ID、單一鍵盤 listener、專注模式與真實 iPad 清單，也解決了 roadmap／supersede 衝突。

**但仍不建議直接核准。**目前最嚴重的問題集中在時間換算、拍號變化、A–B 回跳狀態機與 Count-in 整合；這些不是單純措辭問題，會直接影響實作正確性。

---

## 1. Blocking：時間換算仍不自洽

### 1.1 `bpm_raw` 與現有播放時鐘不一致

v2 的 `measureToTransportSec()` 在 piano mode 使用 `syncMap.bpm_raw || syncMap.bpm`（v2 107–110），但現有 `timeToWholeNotes(t, "piano")` 使用 `currentSyncMap.bpm || 120`（`pianosheet/ui_static/app.js:1180-1185`）。

因此 v2 不能宣稱與現有函式「嚴格互逆」。例如實際 sync map 有 `bpm: 72`、`bpm_raw: 71.9`，長曲累積誤差會出現。若要改用 `bpm_raw`，必須同步修改現有換算函式；否則應沿用現有 `bpm`。

### 1.2 compare 模式的小節開頭不等于 score measure opening

v2 的 compare mode 直接回傳 `audio_start_s`／`audio_end_s`（v2 107–111），但現有映射使用 `active_start_wn`／`active_end_wn` 對應 audio interval（`app.js:1186-1213`、`pianosheet/audio_render.py:141-146`）。含 leading/trailing rest 的小節，audio interval 可能只對應有效聲音段，不等于樂譜小節完整邊界。

因此「點小節跳至小節開頭」與 compare mode 的 `audio_start_s` 不能直接畫等號。需要明確區分：

- score measure boundary
- active audio span
- 實際 transport seek position

並補上 rest／pickup 測試，不能只測連續無休止小節。

### 1.3 `computeBeatDurationSec()` 的 localBpm 公式錯用欄位

v2 102–106 用 `(score_end_wn - score_start_wn) * 240 / (audio_end_s - audio_start_s)` 計算 localBpm。現有 `MeasureInfo.local_bpm`實際使用 active quarter-note span：

- `active_ql = (active_slot_end - active_slot_start) / SLOTS_PER_BEAT`
- `local_bpm = 60 * active_ql / (end_s - start_s)`

見 `pianosheet/common.py:261-271`。v2 應使用 `active_end_wn - active_start_wn`，不是完整 score span。

實際 `results/v2-track-b/taeyang-nun-ko-ib/ss2/playback.json:6327-6333` 的第一小節有 `leading_rest: 0.875`、score span `0..1`、audio span 只 `0.01..0.27`。若照 v2 公式，localBpm 會被 clamp 到 260，Count-in 拍長會明顯錯誤。

### 1.4 明確的 API 錯字

v2 109寫 `Clamp idx 至 [0, ms.length - 1]`，但函式參數是 `measureIdx`，也沒有定義 `ms`。若直接照契約實作會產生 ReferenceError；應改成 `syncMap.measures.length`並統一變數名稱。

---

## 2. Blocking：拍號變化無法正確處理

v2 的 Count-in meter 來源順序是「曲目／變體 metadata → MusicXML `<time>` → 4/4」（v2 45），但 `parseMusicXmlMeta()` 只擷取第一個 `<time>`（v2 114–115）。

這與實際 MusicXML 不符：`results/v2-track-b/taeyang-nun-ko-ib/taeyang-nun-ko-ib.leadsheet.musicxml:6963-7016` 在第 61 小節切換成 `2/4`，第 62 小節又切回 `4/4`。若只讀第一個 `<time>`，或元數據優先於 MusicXML，Count-in 會繼續使用錯誤拍號。

**需要修正**：

- `parseMusicXmlMeta()` 應回傳每小節的 time-signature 變更，例如 `{ measureIndex, beats, beatType }`陣列。
- 對目標小節應優先使用該小節有效的 MusicXML `<time>`；全域 metadata 只能作為缺少時的備援。
- Valid但 unsupported 的拍號不能靜默 fallback 成 4/4；應支援任意數字拍號，或明確停用並提示。

---

## 3. Blocking：A–B 回跳仍缺少完整狀態與延遲契約

### 3.1 `shouldWrap()` 缺少範圍與有效性檢查

v2 124–131 只檢查 `currentSec >= endSec - sourceLead`，沒有檢查：

- `currentSec` 是否已在 `[startSec, endSec]` 內
- `startSec`／`endSec` 是否為有效數字
- `endSec > startSec`
- 實時抓點是否已產生 `B < A`

箭頭 ±5 秒、進度條、模式切換或其他 seek 可能讓播放位置跑到區外，但 v2 只定義使用者點區外小節／段落時停用循環（v2 53）。`shouldWrap()` 本身仍可能在區外重複 wrap。

### 3.2 30 ms lead 與 HTMLAudio seek 延遲矛盾

v2 57–58 明確承認 HTMLAudio／非 1x MediaElementSource 的 `seeked` 延遲通常 50–250 ms、最長 500 ms，但回跳提前量仍固定為 30 ms wall-clock。觸發 seek 時可能還沒到 B 結尾就已經超過 30 ms，音訊可能先 ended 或被 `stopAllPlayback()` 停止。

120 ms 防抖也短於可能的 500 ms seek，不能替代 wrap-in-progress 狀態。需要：

- 依路徑設定看 ahead／lead，或改用提前排程
- 建立 wrap-in-progress，在 seek 完成前抑制 ended／duration stop
- 明確覆蓋 stems、pianoWa、audioPiano 与非 1x stems 的所有結束邏輯，不只 audioPiano（v2 56；現有 `app.js:1586-1619`、`2015-2017`）

### 3.3 雙模式設定規則不對稱

點譜選取模式定義 `B < A` 自動交換（v2 51），但即時抓點模式只說鎖定 A／B（v2 52），沒有定義交換、啟用循環或單點 A／B 時的行為。應統一狀態機規則並補測。

---

## 4. Blocking：Count-in 整合仍有缺口

### 4.1 缺少同步 AudioContext 解鎖要求

v1 明確要求在點擊事件同步堆疊內呼叫 `unlockAudioContextSync()`；v2 完全刪除這條要求，只剩 `audioCtx.resume()` 的非同步處理（v2 138–141）。這會讓 iPadOSSafari 的音訊解鎖風險重新出現。

應在所有 `requestPlay()` 入口（click／pointerdown／鍵盤使用者手勢）最前面同步解鎖，再進行 async resume／排程。

### 4.2 resume 與 120 ms fallback 可能競態

v2 140 用 `resume().catch(() => {})`，120 ms 後若仍非 running就退回純 setTimeout 視覺倒數。沒有定義 resume 成功後的世代號、舊 fallback 是否取消、錯誤是否提示使用者。可能出現視覺倒數與 Web Audio 排程重疊，或主音訊啟動時序不確定。

### 4.3 `onDone()` 沒有主音訊起音契約

排程器只回呼 `onDone()`（v2 138–141），沒有定義主音訊是在 AudioContext 時間、還是 setTimeout 後立即啟動；HTMLAudio與 WebAudio 的起音誤差也沒有量化。視覺倒數使用 setTimeout，也不保證與 audio clock 對齊。

應定義 `onDone(startTime)`／主音訊 `playAt` contract，並給出各路徑可接受誤差；純視覺備援要標示為降級，不應與「有聲 Count-in」混為一談。

---

## 5. High：段落解析仍有邊界問題

### 5.1 Partial rehearsal 不再使用 lyrics

v2 38–42 明確採互斥順位：只要有 rehearsal 就不混入 lyrics。若舊曲包只有部分小節有 rehearsal，其他段落仍會落入錯誤區間，無法用 lyrics 補缺口。需要定義 partial rehearsal 的合併／缺口規則。

### 5.2 起點與終點不能共用同一個無邊界規則的反查

v2 119 對 stanza 的 `audio_start_s` 與 `audio_end_s` 都呼叫 `transportSecToMeasureIndex()`。但實際 sync map 可能相鄰小節共享邊界時間；同一時間同時是前一小節 end 與後一小節 start。起點與終點需要不同邊界規則，或明確使用半開區間／epsilon。

此外，v2 沒有處理 `audio_end_s = null`、unmatched stanza、auto-repeat stanza，也沒有解決實際 stanza 区間重疊。例如 `results/v2-lyrics/taeyang-nun-ko-ib/lyrics.json:93-124` 的 `st_4.measure_end = 24` 與 `st_5.measure_start = 24`。v2 42 所說的「避免重疊」目前只避免混用資料來源，沒有避免 stanza 自身重疊。

### 5.3 stanza 的 measure indices 不能直接用於任意譜表

v2 119 在無法以 audio time 重映射時直接使用 `measure_start / measure_end`。這些欄位只對 stanza 原本的 grid 有效；切到不同變體或 grid 時可能錯位。應驗證 grid 一致，否則改用 bars 備援或停用，而不是直接套用。

### 5.4 純 regex parser 的範圍需要明確

v2 39、114–115 採用純字串／正規表達式解析第一個 part。這可以避免 DOMParser 依賴，但必須明確限定為專案產生的 MusicXML 子集，並用真實多 part、pickup、meter change、實體與 nested direction 測試檔案。第一個 part 若沒有 rehearsal，而其他 part 有，目前會誤判為無 rehearsal。

---

## 6. High／中高：OSMD、專注模式與生命週期

### 6.1 Pickup measure index 可能錯誤

v2 136 用 `(gm.MeasureNumber || idx + 1) - 1`。若 pickup 的 measure number 為 0，`||` 會把它視為缺值。應使用 OSMD 的實際 measure index／MeasureList 位置，並處理非數字與隱藏 measure。

### 6.2 多小節休止旗標與設定時機需補齊

現有 bundle 同時有 `RenderMultipleRestMeasures` 與 `AutoGenerateMultipleRestMeasuresFromRestMeasures`（`opensheetmusicdisplay.min.js:2`）。v2 135 只指定關閉 `RenderMultipleRestMeasures`，且寫在 `osmd.load()` 後。應明確設定所有相關旗標，並確保在正確的 load／render 階段生效，否則 MeasureList 仍可能含 extra graphical measures。

### 6.3 深色模式會反色高亮層

v2 168 將 `#practice-ab-overlay` 放在 `#osmd-container` 內，但現有深色模式對該容器執行 `filter: invert(...) hue-rotate(...)`（`style.css:860-862`）。高亮層會連同濾鏡反色。應將 overlay 放在未被濾鏡的獨立內容層，或只對 SVG 套用濾鏡。

### 6.4 專注模式仍有觸控與捲動缺口

- v2 166 的 `#stand-focus-bar` 是單行固定列，768 px 直向可能溢出；44 px 規則只明確寫在一般 `.practice-bar`（v2 159），沒有明確套用 focus bar。
- v2 62 只在 PageUp/PageDown 時暫停自動跟隨 4 秒；手指直接捲動 `#osmd-wrap` 不會呼叫 `notifyManualScroll()`，仍可能被 `scrollCursorIntoView()` 拉回。
- 固定 top bar 需要預留高度與 safe-area padding，否則可能遮住樂譜。

### 6.5 刪除了 score reset／render 世代號 lifecycle

v2 只有 Count-in 的 `gen`，沒有 `onScoreReset`／`onScoreRendered` 或 OSMD render token 規則。切歌、切變體或快速重繪時，舊的幾何框、段落與高亮可能殘留；zoom／rotation／focus 切换時也沒有明確的重建觸發條件。應保留 score generation 與 render completion hook。

---

## 7. 中高：其他需要補充的問題

1. **實際 path 無法只靠 mode 區分**：`getActiveTimeAndMode()` 對 stems 與 `audioCompare` 都回傳 `"compare"`，對 `audioPiano` 與 `pianoWa` 都回傳 `"piano"`（`app.js:1410-1420`）。v2 的支援矩陣需要依路徑不同的 seek／loop 行為，但 API 只暴露 mode。應另外暴露 actual path，否則無法正確選擇音訊元素。
2. **缺少 syncMap 與「舊曲包完整體驗」衝突**：v2 23 承諾既有舊曲包獲得完整體驗，但 v2 89 在缺少 syncMap 時停用小節／段落與 A–B。應提供 OSMD／MusicXML measure grid 備援，或縮小目標聲明。
3. **Space 的 button 行為**：v2 149 對 focused button 執行 `preventDefault() + blur()`，避免雙重觸發，但也會讓鍵盤使用者無法用 Space 啟動該 button。應改為 focused button 時讓原生按鈕行為優先，或明確定義替代操作。
4. **驗收需要補 cancellation 與 old-pack 情境**：真實 iPad 清單（v2 188–192）應加上 Count-in 期間 pause／stop／seek／切歌、無主音訊重疊、meter change、缺少 syncMap 的舊曲包、focus bar 溢出與手指捲動。實機驗收應明確成為 release gate。
5. **AudioSession 寫法應精確**：若保留靜音開關測試，應寫 `navigator.audioSession.type = "playback"` 並做 feature detection，不要只寫不完整的 `audioSession = "playback"`。

---

## 建議修改順序

1. 先統一 actual path、clock、score/active boundary 與 `bpm`來源；修正 `computeBeatDurationSec()`與 `measureToTransportSec()`。
2. 將 meter 改成 per-measure time-signature map，並重寫 Count-in 的同步解鎖、resume 與主音訊起音契約。
3. 重寫 A–B wrap-in-progress 與各路徑 lookahead／ended 保護，補齊雙模式狀態機。
4. 修正段落邊界、partial rehearsal、grid 對齊與 pickup／multi-rest 解析。
5. 補回 score lifecycle、深色模式 overlay、focus bar 與手指捲動規則，再完成自動化與真機驗收。

## 可保留並繼續的方向

- `getActiveTimeAndMode()` 與統一 `requestPlay()` 的方向正確。
- 支援矩陣、誠實的精度契約、wall-clock lead 換算都是重要改善。
- OSMD 依 system 分組、避免跨系統聯集、不用硬編 `zoom * 10` 的方向正確。
- 單一 document keydown listener、Esc 優先序與真實 iPad 清單方向正確。
