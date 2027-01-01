# 審查：2026-12-27 iPad 練琴四件套與譜架專注模式設計規格

- **Date**: 2026-12-27
- **Target**: `Docs/superpowers/specs/2026-12-27-ipad-practice-tools-design.md`
- **Method**: 唯讀靜態審查，對照現有前端、曲包／歌詞 schema、PWA 建置與測試程式；未修改原規格，也未執行測試。

## 結論

**不建議直接核准 Draft v1，也不建議直接開始實作。**獨立 `practice_tools.js`、零第三方建置依賴、不修改曲包 Schema、不覆蓋左右翻頁熱區等方向都合理；但播放時鐘、A–B 循環、Count-in、OSMD 幾何與段落資料模型目前有多個 blocking 問題。

---

## 1. Blocking 問題

### 1.1 播放模式、時鐘與 `seek` 橋接定義不完整

規格只定義 `transportSource === "stems"`／`"piano"` 三條路徑（原規格 71–74、48），但現有程式同時維護：

- `transportSource`：`"stems" | "piano"`（`pianosheet/ui_static/app.js:284-285`）
- `activeAudioMode`：`"piano" | "compare" | "stems"`（`app.js:1410-1420`）
- 獨立 `audioCompare` HTMLAudio 路徑（`app.js:2020-2027`）
- 非 1.0x 分軌會使用 HTMLAudio／MediaElementSource，不全是 WebAudio BufferSource（`app.js:1522-1563`、`1665-1692`）

因此，若橋接層的 `getTransportMode()` 只回傳 `transportSource`，`compare.wav` 可能被誤換算成 `"piano"`。此外，現有 `seekActiveTransport()` 只有 stems 與 `audioPiano` 分支，沒有 `audioCompare`；`pianoWa` 備援的實際時鐘也不能直接沿用 `audioPiano.currentTime`（`app.js:1818-1843`、`2063-2074`）。

**需要修正**：以實際 `getActiveTimeAndMode()` 的 clock／mode 為唯一時間來源；明確比較 `compare`、非 1x stems、`pianoWa` 是否支援。不支援的模式要停用功能並提示，而不是假裝支援。

### 1.2 A–B 的「30 ms 無縫回跳」目前無法成立

原規格 48、117、163 假設可在 RAF／`timeupdate` 中呼叫一般 `seek` 即能精準無縫循環。現有實作卻是 restart-style seek：

- WebAudio stems 重啟時延後約 `currentTime + 0.03`（`app.js:1569-1583`、`1622-1647`）
- `pianoWa` 重啟約 `currentTime + 0.02`（`app.js:1387-1403`）
- 非 1x media seek 可能等待 `seeked` 或 500 ms timeout（`app.js:1622-1634`）
- 最終小節的 ended／duration logic 可能先 stop／reset（`app.js:1586-1619`、`2015-2017`、`2041-2043`）

此外，`leadSec = 0.03` 必須定義是 **source audio seconds** 還是 **wall-clock seconds**；0.6x 下兩者不同。

**需要修正**：A–B 必須有 dedicated wrap guard／lookahead scheduler，並整合進 transport ended 檢查之前；若無法在所有路徑保證無縫，應改成可量化的容許誤差，或限制支援模式，刪除「精準無縫」的無條件承諾。

### 1.3 Count-in 的 API、拍號來源與播放入口都有問題

1. `parseMeterBeats()` 回傳 `beatUnit / beatWn`，但 `createCountInScheduler.start({ beats, bpm, speed })` 沒有 `beatWn` 或每拍秒數（原規格 101–102、122–123）。僅憑 `beats` 無法區分 4/4、4/8、6/8、6/4，6/8 會排錯間隔。
2. `sync_map.json` 本身沒有 `meter`，橋接層也沒有現成的 `getMeter`（`pianosheet/audio_render.py:134-149`、`app.js:2847-2852`）。若只從 `currentSyncMap.meter` 讀取，會一直落入預設 4/4。
3. 現有 `btnPlay` 和 `Space` 都直接呼叫 `playActiveTransport()`（`app.js:1745-1794`、`1849-1854`、`2063-2066`）。只在新模組額外綁 `btnPlay` listener，主音訊可能立即播放，`Space` 也會繞過 Count-in。
4. `unlockAudioContextSync()` 的 `resume()` 不回傳 Promise，無法直接 await（`app.js:326-356`）。variable-tempo／pickup 曲目也不能只用單一全域 `syncMap.bpm` 保證對齊。

**需要修正**：建立統一的 `requestPlay()` 状態機，所有播放入口都經過它；排程器接收明確的 `beatDurationSec`（或 `beatWn + localBpm + speed`）與預定起音時間；拍號／速度應依目標小節解析，並定義 pause／resume／seek／切歌時的 count-in 規則。

### 1.4 OSMD 幾何座標假設不符合現有 vendor 版本

現有 bundle 自報 OSMD `3.0.0-release`（`pianosheet/ui_static/opensheetmusicdisplay.min.js:2`）。原規格 75–77、120–121 假設：

- `GraphicalMeasure.BoundingBox`
- `AbsolutePosition` 可直接當矩形左上角
- `stave.getBoundingBox()` 回傳 `{x, y, width, height}`
- 可統一乘 `osmd.zoom * 10`

實際 bundle 中是 `gm.boundingBox`／`PositionAndShape`，矩形還需使用 border／BoundingRectangle；VexFlow 的 `getBoundingBox()` 是 `{x, y, w, h}` 且單位不同。`autoResize: true` 與 CSS 響應式 padding 也使單純 `zoom * 10` 不可靠（`app.js:2102-2109`、`style.css:837-848`、`1315-1317`）。

多譜表也不能盲目取所有譜表的聯集：不同樂系的矩形聯集會橫跨空白與其他小節。且 OSMD 可能自動合併多小節休止，使視覺小節 與 `syncMap.measures` 索引不完全一對一。

**需要修正**：以每個 SVG 的 `getScreenCTM()`／`viewBox` 或 DOM `getBoundingClientRect()` 建立共同座標系；依樂系／譜表分組，高亮保留每個譜表的矩形；明確處理或關閉多小節休止合併。

### 1.5 段落備援與現有 lyrics schema 不符

原規格 111–114 說讀 stanza 首個音節的 `measure_index` 或 `start_s`，但實際 stanza 直接擁有：

- `label`
- `measure_start`、`measure_end`
- `audio_start_s`、`audio_end_s`
- `line_ids`

見 `pianosheet/lyrics_align.py:676-691` 與 `results/v2-lyrics/taeyang-nun-ko-ib/lyrics.json:13-31`。`lines` 與 `syllables` 是獨立陣列，stanza 不是內嵌 syllable 物件。

還有幾個無法略過的問題：

- `extractSectionsFromMusicXml()` 沒有 `syncMap` 參數，無法將 lyrics 的實際音訊秒數 跨樂譜 grid 重新映射到目前譜表（`pianosheet/lyrics_xml.py:359-379`）。
- XML 的 `measure number` 是 1-based，lyrics 的 `measure_start` 已是 0-based；end 邊界與 stanza 重疊也需定義。
- 段落 label 可重複，回傳 API 又沒有穩定 ID，不能以 label 當 key。
- `<rehearsal>` 位於 `direction/direction-type/rehearsal`，多 part MusicXML 的 measure number 會重新從 1 開始，需要按 part／measure number 去重排序。
- 只有一部分 rehearsal 時，是否用 lyrics 補缺口也未定義。

**需要修正**：輸入目前 `syncMap`／目前譜表的 sections；優先使用 stanza 直接欄位；以 `audio_start_s → current syncMap interval → measure index` 重映射，再依播放模式換算秒數；保留穩定 ID 並定義半開／閉區間。

---

## 2. High／中高問題

### 2.1 連續捲動、高亮與專注模式缺少座標與自動捲動規則

實際捲動容器是 `#osmd-wrap`（`style.css:837-848`、`index.html:448-450`），原規格 160 只提到 render／ResizeObserver，沒有捲動座標補償。高亮與點擊必須使用同一內容座標系，並隨 `#osmd-wrap.scrollTop` 移動。

專注模式只隱藏 `.topbar` 與 `#song-header-card` 不足以達到 100dvh：`#stem-mixer-card` 和 `.preview-mode-bar` 仍會占高度（`index.html:316-443`）。另外自動捲動預設開啟（`index.html:405-407`），PageUp/PageDown 或藍牙踏板手動捲動可能被 `scrollCursorIntoView()` 拉回（`app.js:1215-1223`）。需要在專注模式停用自動跟隨，或定義手動捲動後暫停自動跟隨。

### 2.2 全域快捷鍵必須有單一事件處理者

現有 `app.js` 已在 document 層級處理 Space／Escape（`app.js:2046-2076`）。新模組再綁同鍵會重複觸發；`preventDefault()` 不會阻止同一 document 的其他 listener。

還需明確：

- Esc 的優先順序：關 lyric popover／modal → 退出專注 → 停止播放。
- 所有新快捷鍵忽略 `INPUT`／`TEXTAREA`／`SELECT` 與 contenteditable，也忽略 Ctrl／Meta／Alt 組合。
- Button 聚焦時按 Space 不應同時觸發全域播放與 button 原生活性化。
- 避免 capture phase 繞過 `lyrics_ui.js` 的 bubble-phase `stopPropagation()`（`lyrics_ui.js:1365-1378`）。

### 2.3 需補充的狀態機與 UX 邊界

- Count-in 是只在首次停止後播放，還是 pause 後 resume／seek 也數拍？
- A–B 選點模式下的小節 click 是否同時 seek？循環開啟後點區外小節或段落應取消、暫停還是重映射循環？
- 缺少 sync map／空 measures 時要停用功能還是備援；目前 clamp 邏輯沒有處理空陣列。
- iPad 手指的 8 px 容差偏小；一般模式的新工具列也需要 44 px coarse-pointer 規則，且直向 768 px 寛度要避免單行溢出。
- 6/8 的強弱拍應重音第 1／4 拍還是只重音第 1 拍，需要明確決策。

### 2.4 Node 單測的 XML 解析環境需明確

原規格 89、98–114 宣稱 MusicXML 解析可 100% 在 Node 純函式中測試，同時禁止第三方 JS／npm。若實作打算使用瀏覽器 `DOMParser`，Node.js 環境沒有相同 API。需要提供解析器適配器、改用瀏覽器測試，或明確採用可測試的輕量解析策略；不能只寫「Node 可單測」。

---

## 3. 驗收與文件一致性問題

### 3.1 Playwright 不能等於真實 iPad 驗收

現有 `tools/pwa_builder/verify_pwa.py` 只設定 iPad 類似視窗，實際啟動 Chromium Edge，沒有 iPad device descriptor、touch／WebKit（`verify_pwa.py:47-50`、`325-326`、`576-580`）。即使改用 Playwright WebKit，也不能證明真實 iPadOS Safari 的 AudioContext 解鎖、離線 PWA 或藍牙踏板。

原 PWA 規格已有實機驗收清單（`Docs/superpowers/specs/2026-12-26-ipad-offline-pwa-design.md:350-357`），新規格應保留並擴充，而不只寫 Playwright「iPad offline」。另需補 PC 桌面端測試，特別是 lyric editing、split view 與快捷鍵。

建議測試矩陣至少包含：stems 1x／非 1x、HTMLAudio、pianoWa、compare（若支援）、missing sync map、variable tempo／pickup、2／3 staff、多小節休止、zoom／rotation／scroll 後點擊與高亮。

### 3.2 roadmap 與舊規格衝突

新規格 5–10 把 QR transfer 定為專案 1、目前功能定為專案 2；但舊 Windows offline desktop 規格也將自己定為專案 1（`2026-12-26-windows-offline-desktop-design.md:6`），舊 iPad PWA 規格也將自己定為專案 2（`2026-12-26-ipad-offline-pwa-design.md:5`）。前者更把 A–B 循環、節拍器、藍牙功能列為 Non-Goals（舊 PWA 規格 54）。

需要明確標示本文件是哪一份規格的 supersede／decision change，並統一專案 numbering，避免後續實作依舊文件行事。

---

## 建議修改順序

1. **先統一播放基礎**：actual clock／mode、所有 seek 路徑、統一 `requestPlay()`，並決定 compare／非 1x 的支援範圍。
2. **重寫 Count-in 與 A–B 状態機**：拍長、拍號／tempo 來源、wrap lookahead、pause／seek／切歌邊界。
3. **重寫段落與 OSMD 資料模型**：lyrics schema、syncMap 跨 grid 映射、穩定 section ID、DOM coordinate system、樂系／譜表與多小節休止處理。
4. **補齊捲動、專注模式與快捷鍵優先順序**。
5. **重寫驗收計畫**：PC browser、Playwright WebKit（作為補充）、真實 iPad／音訊／藍牙踏板，並修正 roadmap／supersede 關係。

## 方向可保留的部分

- 獨立 `practice_tools.js` 與輕量 app bridge 是合理的模組邊界。
- 不修改後端轉譜與曲包 Schema 的目標合理。
- 維持連續捲動、不新增左右翻頁熱區可以降低誤觸風險。
- `STATIC_ALLOWED_FILES`、index script 順序與 PWA 自動複製／precache 的接線方向正確，但必須在整合階段實際驗證。
