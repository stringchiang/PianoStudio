# 專案 3 設計規格：左右手獨立靜音跟練、白鍵同步變調分軌、首調／固定調簡譜切換

- **日期**：2026-12-27
- **狀態**：Draft v4（已補齊 `hasExplicitStaff1` 強制檢查與非起始單次變速偵測，待核准）
- **適用範圍**：Windows 桌面／本機伺服器版 + 離線 iPad PWA（`dist/pwa`）
- **關聯文件**：
  - 專案 1：[2026-12-27-lan-qr-transfer-design.md](2026-12-27-lan-qr-transfer-design.md)
  - 專案 2：[2026-12-27-ipad-practice-tools-design.md](2026-12-27-ipad-practice-tools-design.md)

---

## 1. 背景、目標與非目標

### 1.1 使用者需求與痛點
1. **單手分手練習缺口**：目前「合成琴譜」（`piano.wav` / `.mp3`）由 MuseScore 混成單一音檔，練新歌時無法只聽左手讓自己練右手（或只聽右手練左手），儘管 MusicXML 與瀑布流都已清楚標記 `RH` / `LH`。
2. **白鍵模式喪失人聲伴奏**：目前只要切到「白鍵 (C/Am)」且歌曲原調非 C 大調 / A 小調（`transpose_semitones != 0`），整個 3 軌分軌（人聲／原曲鋼琴／其他樂器）就會被鎖定停用，無法在白鍵難度下跟著原曲人聲伴奏彈唱或跟練。
3. **首調視譜習慣**：目前 `piano_roll.js` 的下落音條與鋼琴鍵盤寫死固定調 `1–7`（永遠 `C = 1`），對習慣看首調簡譜（依曲調主音決定 `1`）的使用者在原調曲目上不夠直覺。

### 1.2 核心目標（Goals）
1. **左右手獨立靜音跟練（合成琴譜）**
   - 提供三態切換：**雙手**（預設）／**只聽左手（練右手）**／**只聽右手（練左手）**。
   - 雙手模式維持原本 MuseScore 預渲染 `piano.wav`；單手模式由內建於前端／PWA 的**精簡 MuseScore 真實鋼琴取樣 WebAudio 引擎**直接依 MusicXML 音符即時發聲。
   - **零每曲體積增加**、既有曲庫與舊離線曲包立刻可用；0.6x / 0.75x / 0.85x / 1.0x 變速 100% 維持原音高，完全相容預備拍、A–B 循環、點小節跳轉、段落跳轉與譜架專注模式。
   - 靜音的那一手在瀑布流上呈現**微淡化半透明＋虛線邊框**，讓使用者看譜跟彈時依然清晰，同時一眼辨識哪隻手處於靜音狀態。
2. **白鍵 (C/Am) 同步變調原曲 3 軌分軌**
   - 聚焦現有的「原調 / 白鍵 (C/Am)」雙調性；電腦端使用 `ffmpeg librubberband` 產出移調後的 3 軌分軌（人聲啟用 `formant=preserved` 保留共振峰，鋼琴與其他樂器使用 `formant=shifted`，三軌統一裁切至相同取樣長度並以包絡互相關驗證跨軌同步）。
   - 支援電腦端切換白鍵時自動按需產生、並透過共用預熱流程涵蓋**所有打包入口**（區網 QR 單曲／合輯分享與 `POST /api/export-pack/<song_id>`），以向後相容的 Schema v1 選填欄位打包進 `.pianosheet.zip`，讓 iPad 離線 PWA 在白鍵模式也能完整使用 3 軌混音器（含去鋼琴練琴、只留人聲、滑桿微調與 A–B 循環／預備拍）。
3. **首調／固定調簡譜切換**
   - 作用於瀑布流下落音條與鋼琴鍵盤（五線譜 OSMD 維持乾淨不疊加數字）。
   - 支援「固定調 (`C=1`)」與「首調」即時切換，小調採用華語主流簡譜 **La 型首調（主音 = `6`，關係大調主音 = `1`）**。
   - 支援曲中轉調（解析 MusicXML `<key>` 變更事件），首調模式下鍵盤會將當前調性的 7 個自然音階鍵（含調內黑鍵，如 G 大調的 `F#=7`、F 大調的 `Bb=4`）標上 `1–7`，並保留 `C4` 中央 C 參考標記。

### 1.3 非目標與反目標（Non-Goals & Anti-Goals）
- **非目標**：
  - 不支援任意 `±1..±6` 自由半音移調（僅支援現有的原調與白鍵 `C/Am`）。
  - 不支援將單手合成鋼琴與原曲 3 軌分軌即時混音（原曲人聲／樂團仍走 3 軌分軌，左右手靜音作用於合成琴譜模式）。
  - 不在 OSMD 五線譜音符旁疊加簡譜數字（避免與指法、和弦、歌詞擁擠打架）。
  - 不含 USB-MIDI 電鋼琴輸入或 Wait Mode（留待專案 4，本專案的 `piano_sampler.js` 設計成可作為專案 4 發聲底座）。
- **反目標**：
  - 絕不讓單首 `.pianosheet.zip` 因左右手音檔重複預渲染而膨脹至 40–50 MB。
  - 絕不破壞既有 Schema v1 舊曲包匯入相容性，也絕不在 JS/CSS 引入 `/static/` 字串破壞 PWA 子路徑相容性。
  - 絕不破壞 `build_pwa.py` 禁止 `.mp3` / `.wav` 意外進 `dist/pwa` 的安全防線。

---

## 2. 方案比較與架構決策（Approaches）

針對「白鍵變調分軌」（電腦端 `ffmpeg librubberband` 預算）與「首調／固定調」（前端 `piano_roll.js` 即時換算）兩塊，路線單一明確；主要架構分歧在於 **左右手獨立靜音的發聲機制**，曾評估三個方案：

| 方案 | 做法 | 優點 | 取捨 |
|---|---|---|---|
| **方案 1（已採用）** | 用本機 MuseScore 4 一次產出 30 顆覆蓋全 88 鍵的稀疏真實鋼琴單音取樣，打包為單一 `piano_bank.bin`（~0.6–1.2 MB）放進前端與 PWA 殼；雙手開時用原本 `piano.wav`，單手靜音時由 WebAudio `PianoSampler` 依 MusicXML 音符即時發聲。 | 每首曲包 **0 KB** 額外琴音體積；免重跑轉檔，既有曲庫與舊曲包立刻支援；0.6x–1.0x 變速 100% 不走音且避開 iPad Safari `<audio>` 坑；可直通專案 4。 | 單手模式無踏板共鳴與細膩強弱層次（雙手全開維持原版 MuseScore 音色）。 |
| **方案 2（未採用）** | 後端每個版本多跑 2 次 MuseScore（純 LH、純 RH），以獨立雙聲道（`-joint_stereo 0`）合併成 `piano_hands` 音檔，前端 `ChannelSplitterNode` 拆軌控制音量混回雙耳中央。 | 單手音色與踏板動態 100% 等同原版 `piano.wav`。 | 轉檔與預熱時間約增 2 倍；每個打包變體增 ~2.5–3.5 MB（加上白鍵分軌單曲可達 40–50 MB）；舊曲庫需全部重算；變速仍受 Safari `<audio>` 限制。 |
| **方案 3（直接排除）** | 每版本額外產出 `piano_lh.mp3` + `piano_rh.mp3` 兩支獨立音檔。 | 實作概念最直觀。 | 同時承擔最大體積與雙 `<audio>` 變速同步漂移風險，全面劣於方案 1 與方案 2。 |

使用者確認選擇 **方案 1**，搭配白鍵 `C/Am` `ffmpeg librubberband` 變調分軌（選項 A）與瀑布流＋鍵盤首調／固定調切換（選項 A）。

---

## 3. 子系統 A：左右手獨立靜音跟練（WebAudio 取樣鋼琴引擎）

### 3.1 鋼琴取樣音色庫規格與產生工具（`tools/gen_piano_samples.py`）
- **取樣來源**：使用本機已安裝的 MuseScore 4 CLI（`get_musescore_exe()`），與現有 `piano.wav` 音源同源、零第三方授權問題。
- **取樣點（完整覆蓋 88 鍵）**：30 顆錨點音符，從 `MIDI 21 (A0)` 到 `MIDI 108 (C8)` 每隔 3 半音取 1 顆，含首尾端點：
  `[21, 24, 27, 30, 33, 36, 39, 42, 45, 48, 51, 54, 57, 60, 63, 66, 69, 72, 75, 78, 81, 84, 87, 90, 93, 96, 99, 102, 105, 108]`。
  - **一致的精度保證**：全 88 鍵（`MIDI 21..108`）任一音符距最近錨點皆嚴格 `<= 1` 半音（`playbackRate` 範圍嚴格落在 `[2^(-1/12), 2^(+1/12)]` ≈ `[0.944, 1.059]`），全音域（含最高八度 `97..108`）皆無倍頻變速音色失真。
- **單音處理管線**（由 `tools/gen_piano_samples.py` 一次產出並納入版本控制）：
  1. 以 `music21` 產生含 30 顆獨立音符（`mf` 力度、足夠間隔避免延音重疊）的暫存 MusicXML，或分批渲染。
  2. 透過 MuseScore 4 CLI 輸出 44.1 kHz WAV。
  3. 逐顆切片：裁除前導靜音（閾值 `-50 dBFS`，保留 2 ms 起音前緣防切頭）、長度上限 `2.6 s`、尾部最後 `150 ms` 套用線性淡出、峰值正規化至 `-3 dBFS`。
  4. 用 `ffmpeg` 轉成單聲道 MP3（`-ac 1 -ar 44100 -b:a 64k`，預估每顆 ~15–21 KB，30 顆合計 ~0.6–0.9 MB；若音質需要可上調至 `80k` 或 `96k`，總體積硬上限 `<= 2.0 MB`）。
  5. 將 30 段獨立 MP3 位元組串接寫入單一二進位檔，並輸出索引 JSON：
     - `pianosheet/ui_static/samples/piano/piano_bank.bin`
     - `pianosheet/ui_static/samples/piano/manifest.json`
     ```json
     {
       "version": 1,
       "format": "audio/mpeg",
       "sample_rate": 44100,
       "bank": "piano_bank.bin",
       "notes": [
         { "midi": 21, "offset": 0, "length": 21504 }
       ]
     }
     ```
- **靜態白名單與 PWA 建置相容**：
  - `pianosheet/ui.py`：
    - `STATIC_ALLOWED_FILES` 新增 `"piano_sampler.js"`、`"samples/piano/manifest.json"`、`"samples/piano/piano_bank.bin"`。
    - `_STATIC_IMMUTABLE_FILES` 新增 `"samples/piano/manifest.json"`、`"samples/piano/piano_bank.bin"`。
    - `MIME_OVERRIDES` 新增 `".bin": "application/octet-stream"`。
  - `tools/pwa_builder/build_pwa.py`：
    - **維持** `FORBIDDEN_SUFFIXES = {".mp3", ".wav", ".ckpt", ".pt", ".zip"}` 不放寬，防止誤把整首曲目音檔包進 PWA 殼。
    - `verify_dist()` 新增檢查：`samples/piano/manifest.json` 與 `samples/piano/piano_bank.bin` 必須存在於 `dist/pwa`，且 `piano_bank.bin` 大小 `<= 2.5 * 1024 * 1024`（2.5 MB），並驗證所有索引 `offset + length <= bin_size`。
  - **零 `/static/` 字面路徑規範**：`piano_sampler.js` 在載入時以 `document.currentScript.src`（並提供選項覆寫 `baseUrl`）計算相對路徑 `new URL("./samples/piano/manifest.json", scriptBaseUrl)`，同時相容 Server `/static/` 與離線 PWA 任意子路徑部署，程式碼內零 `/static/` 字串。

### 3.2 手別判定邊界與固定速度時間軸約定
- **手別判定規則與不可分譜邊界（`piano_roll.js: parseMusicXml`）**：
  - `engrave.py` 產出的鋼琴譜（`build_piano_solo_score`、`build_piano_vocal_score`）皆採標準大譜表（`<attributes><staves>2</staves>`），右手帶 `<staff>1</staff>`、左手帶 `<staff>2</staff>`；主旋律簡譜（`build_leadsheet_score`）為單譜表。
  - `parseMusicXml(xmlText)` 需解析並回傳 `handSplitMeta`：
    - `staves`：整個目標 `<part>` 內 `<attributes><staves>` 的最大值（預設 `1`）。
    - `hasExplicitStaff1` / `hasExplicitStaff2`：是否出現明確帶 `<staff>1</staff>` / `<staff>2</staff>` 標籤的音符（**不含**靠預設規則補出的音符）。
    - `rhCount` / `lhCount`：解析後的 `RH` / `LH` 音符數。
    - `canSplitHands`：`Boolean(staves >= 2 && hasExplicitStaff1 && hasExplicitStaff2 && rhCount > 0 && lhCount > 0)`。
  - **個別音符漏標 vs 整體缺分手資訊的邊界規則**：
    - **個別音符漏標（雙譜表內容錯）**：在 `staves >= 2` 的樂譜中，若個別音符漏標 `<staff>`，先繼承同一 `<voice>` 最近一次明確見到的 `<staff>`；仍無紀錄時預設歸 `"RH"`（不更新 `hasExplicitStaff1`），**不做音高猜測切點**。
    - **整體缺乏雙譜表分手資訊（停用單手模式）**：凡是單譜表（`staves < 2`）、整譜缺少 `<staff>1</staff>` 或缺少 `<staff>2</staff>`（無法確認雙手皆以 `<staff>` 表達）、或任一手音符數為 `0` 的樂譜，`canSplitHands` 一律為 `false`。
  - **UI 停用與回落**：當 `!handSplitMeta.canSplitHands`（涵蓋 `b_leadsheet`、單譜表、缺少整體 `<staff>1`/`<staff>2` 分手資訊或單手空白譜）時，**自動停用**「只聽左手／只聽右手」與 `#stand-focus-hand-btn`，tooltip 顯示 `"此樂譜無明確左右手雙譜表分軌，僅支援雙手播放"`，並強制維持 `"both"`。
- **固定速度時間軸限定（Constant-Tempo Scope）**：
  - 本專案 `piano` 播放模式（含 `engrave.py` 產出的單一 `MetronomeMark`、`piano.wav`、`app.js` 的 `timeToWholeNotes(t, "piano")` 及 `PianoSampler`）**明確限定以單一固定速度 `syncMap.bpm` 進行 whole-note ↔ 秒數換算**（`sec = wn * (240 / bpm)`），確保五者（`PianoSampler`、`piano.wav`、OSMD 游標、`piano_roll.js`、A–B 循環）共享同一時間軸而不偏移。
  - 本專案**不支援**含曲中多段速度變化（rubato / accelerando / ritardando）的外部 MusicXML 動態 tempo map 排程。
  - **非起始速度變化防呆偵測**：
    - `parseMusicXml(xmlText)` 解析每個 `<measure>` 內的 `<sound tempo="...">` 與 `<direction-type><metronome>`（將 `<beat-unit>`／`<beat-unit-dot>`／`<per-minute>` 換算為等值四分音符 BPM），並以 `(wnStart 量化至 1e-3, bpm 量化至 0.1)` 去重，避免同一位置的雙重表示重複計數，輸出依 `wnStart` 排序的 `tempoEvents: [{ wnStart, bpm }]`。
    - 定義 `hasMidScoreTempoChange: boolean`：當 **(a)** `tempoEvents` 含至少兩筆相差 `> 0.5 BPM` 的不同速度，**或 (b)** 僅有單筆速度事件但位於曲中（`wnStart > firstNoteWn + 1e-3`，代表相對於起始預設速度已有曲中變速）時為 `true`。
    - 若 `hasMidScoreTempoChange === true`，仍以 `syncMap.bpm` 維持與游標一致，並於進入單手模式時以非阻斷 Toast 提示 `"偵測到曲中速度變化，單手合成採固定 BPM 排程，可能與原音檔略有偏差"`。

### 3.3 WebAudio 取樣播放器設計（`pianosheet/ui_static/piano_sampler.js`）
- **模組型態**：UMD（瀏覽器暴露 `window.PianoSampler`，Node 可直接 `require()` 測試純邏輯函式）。
- **純邏輯函式（必測）**：
  - `selectNearestSample(targetMidi, anchorMidis)` → `{ anchorMidi, playbackRate }`，其中 `playbackRate = Math.pow(2, (targetMidi - anchorMidi) / 12)`，距離相等時優先較高錨點（向上/向下微調一致）。
  - `filterNotesByHandMode(notes, handMode)`：`handMode ∈ {"both", "lh", "rh"}`；`"lh"` 僅留 `hand === "LH"`，`"rh"` 僅留 `hand === "RH"`。
  - `wnToPianoSec(wn, bpm)` → `wn * (240 / bpm)`；與 `app.js` 的 `timeToWholeNotes(t, "piano")` 嚴格互逆。
  - `collectNotesInWindow(notes, bpm, fromSec, toSec, startIdx)`：在已依 `wnStart` 排序的 `notes` 上線性／二分推進，回傳 `[fromSec, toSec)` 區間內要觸發的音符與更新後的游標索引。
- **播放器執行期行為（`createSamplerPlayer`）**：
  - **延遲載入與快取**：首次使用（或預備拍準備階段 `ensureLoaded(audioCtx)`）才 `fetch` `manifest.json` + `piano_bank.bin`，對每個切片呼叫 `audioCtx.decodeAudioData(bankBuf.slice(offset, offset + length))` 並快取 `Map<midi, AudioBuffer>`；並發呼叫共用同一個載入 Promise。
  - **輸出鏈**：`BufferSource` → per-note `GainNode` → `masterGain` (`0.85`) → `DynamicsCompressorNode`（溫和防破音：`threshold=-12, knee=12, ratio=4, attack=0.003, release=0.15`）→ `audioCtx.destination`。
  - **精準排程（Lookahead Scheduler）**：
    - `start(notes, { bpm, offsetSec, rate, handMode, startAtCtxTime, durationSec })`：
      - `t0 = (typeof startAtCtxTime === "number" && startAtCtxTime > ctx.currentTime + 0.005) ? startAtCtxTime : ctx.currentTime + 0.025`。
      - 每 `25 ms` 檢查一次，將 `[scheduledSec, currentScoreSec + 0.12 * rate]` 內的音符排程至精準 WebAudio 硬體時間：
        `whenCtx = t0 + (noteStartSec - offsetSec) / rate`。
      - 單音實際發聲長度：`holdSec = Math.max(0.05, (noteEndSec - noteStartSec) / rate)`；於 `whenCtx + holdSec` 開始 `0.09 s` 線性淡出（`release`）後自動 `stop()`，避免斷音爆音。
      - `MAX_VOICES = 48`：若同時發聲超過上限，立即優雅淡出（`15 ms`）最早觸發的 voice。
      - 播放總時長 `durationSec`：優先取對應 `piano.wav` / `pianoWa.duration`（若已知），否則取 `max(note.wnEnd) * (240 / bpm) + 0.5`，確保進度條總長與 `piano.wav` 一致。
    - `getCurrentTime()`：播放中回傳 `Math.max(0, Math.min(durationSec, offsetSec + Math.max(0, ctx.currentTime - t0) * rate))`（注意 `Math.max(0, ctx.currentTime - t0)` 防止預備拍排程尚未抵達 `t0` 時倒退）。
    - `stop(resetOffset)`：清除 `setInterval`、對所有進行中 voice 做 `15 ms` 淡出並呼叫 `stop(now + 0.02)`、遞增世代序號 `seq` 防非同步競態。

### 3.4 與現有播放引擎及專案 2 練習工具整合（`app.js`）
- **狀態定義（我們的預設決策）**：
  - `handPracticeMode`: `"both" | "lh" | "rh"`（預設 `"both"`）。
  - 切換曲目或重新整理頁面時重設回 `"both"`（避免隔天練琴疑惑「為什麼右手沒聲音」）；同一首歌內切換難度變體或原調／白鍵時保留目前的 `handPracticeMode`（若新載入變體 `!handSplitMeta.canSplitHands` 則自動回落 `"both"`）。
- **模式切換與無縫交接**：
  - 當 `transportSource === "piano"`：
    - `handPracticeMode === "both"` → 沿用現有 `audioPiano` / `pianoWa`（完整 MuseScore 音色）。
    - `handPracticeMode === "lh"` 或 `"rh"` → 改由 `PianoSampler` 播放（使用目前分數解析出的 `pianoRoll.getNotes()` 或 `parseMusicXml(currentXmlText).notes`）。
    - 播放中切換 `both ↔ lh ↔ rh`：記下當前秒數 `cur`，立刻停止舊音源（確保無舊音源殘留發聲）並從 `cur` 無縫接續新音源（**不**重跑預備拍，並通知 `practiceCtrl.notifyExternalSeek(cur)`）。
  - 當使用者在 `stems` 模式下點擊「只聽左手」或「只聽右手」（且 `handSplitMeta.canSplitHands === true`）：自動停止 `stems` 並切換 `transportSource = "piano"` 與顯示提示 Toast（`"已切至合成琴譜單手跟練"`），避免按鈕看似無反應。
  - **反向切換決策（系統預設）**：當使用者處於單手模式（`lh` / `rh`）並點擊任何 3 軌分軌預設（切回 `transportSource = "stems"`）時，立刻停止 `pianoSampler`、`handPracticeMode` 自動重設回 `"both"` 並清除瀑布流 `mutedHands` 淡化，確保按鈕狀態與實際播放音源始終一致（不會出現「亮著只聽左手卻在播原曲人聲」的誤導）。
  - 當 `!handSplitMeta.canSplitHands`（含 `activeViewKey === "b_leadsheet"`、單譜表或無明確 `<staff>` 分手資訊）：停用單手按鈕（含 `#stand-focus-hand-btn`），自動切回 `"both"`。
- **與專案 2 整合**：
  - `getActivePlaybackState()` 新增 `piano_sampler` 路徑：回傳 `{ t, mode: "piano", path: "piano_sampler", playing: samplerPlaying }`。
  - `prepareActiveTransportForCountIn(reqGen)`：若當前為 `piano` 模式且 `handPracticeMode !== "both"`，在預備拍開始前先 `await pianoSampler.ensureLoaded(audioCtx)`（檢查 `reqGen === playRequestGen`），確保預備拍第 1 拍與鋼琴取樣音符在 `startAtCtxTime` 毫秒級對齊。
  - `transportTick()`：若 `activeAudioMode === "piano" && pianoSampler.isPlaying()`，執行與 `pianoWa` 相同的 A–B 循環檢查、結束處理、進度條更新、OSMD 游標與瀑布流同步。
  - `stopAllPlayback` / `pauseActiveTransport` / `seekActiveTransport` / `speedSelect` 皆完整納入 `pianoSampler` 控制。
- **瀑布流視覺回饋（`piano_roll.js`）**：
  - 新增選項 `mutedHands: { LH: boolean, RH: boolean }`。
  - 被靜音的那一手：
    - 音條填色透明度降為 `0.38`，改繪虛線邊框（`setLineDash([4, 3])`），音條內數字／音名／指法文字維持高對比白字（透明度 `0.92`），方便看譜跟彈。
    - 鍵盤亮鍵與擊鍵光暈透明度降為 `0.42`。
  - `#piano-controls` 中的左手／右手圖例同步顯示狀態（靜音手加 `.is-muted` 樣式與 `（靜音）` 標記）。

---

## 4. 子系統 B：白鍵 (C/Am) 同步變調原曲 3 軌分軌

### 4.1 後端變調演算法與快取目錄（`pianosheet/piano_sep.py`）
- **目錄結構**：
  - 既有原調分軌：`results/v2-track-a/<song_id>/stems/{vocals.mp3, piano.mp3, band.mp3, stems.json}`
  - 變調分軌目錄：`results/v2-track-a/<song_id>/stems/<shift_tag>/`，其中 `shift_tag(semitones)` 定義為：
    - `semitones > 0` → `f"shift_p{semitones}"`（例：`shift_p2`）
    - `semitones < 0` → `f"shift_m{abs(semitones)}"`（例：`shift_m3`）
    - 嚴格驗證 `isinstance(semitones, int)` 且 `-6 <= semitones <= 6` 且 `semitones != 0`。
  - 目錄內檔案：`vocals.mp3`、`piano.mp3`、選填 `band.mp3`、`meta.json`。
- **新增函式 `build_shifted_stems(song_id, semitones, results_root, *, audio_bitrate="160k", force=False) -> dict`**：
  1. 確認來源 `stems/stems.json`、`vocals.mp3`、`piano.mp3` 存在（否則拋出 `PianoSheetError`）。
  2. 讀取來源檔案的 `(size, mtime_ns)` 指紋；若 `meta.json` 已存在且 `force=False` 且指紋與 `semitones`、`audio_bitrate` 完全一致且所有宣告 MP3 檔存在，直接回傳 `cached=True`。
  3. 計算音高倍率 `ratio = 2.0 ** (semitones / 12.0)`，在暫存資料夾內以 `ffmpeg`（`get_ffmpeg_exe()`）逐軌轉出暫存 WAV（註：`channels=together` 僅鎖定單一輸入檔內部的左右立體聲通道，並不保證跨輸入檔之間的波形相位一致，因此此流程的保證目標為**等長對齊與可量測之跨軌起音同步**，而非跨軌相位鎖定）：
     - **人聲 (`vocals`)**：`rubberband=tempo=1:pitch={ratio:.8f}:formant=preserved:pitchq=quality:transients=smooth:channels=together`
     - **鋼琴 (`piano`)**：`rubberband=tempo=1:pitch={ratio:.8f}:formant=shifted:pitchq=quality:transients=crisp:channels=together`
     - **其他樂器 (`band`)**（若有）：同 `piano` 參數。
  4. 以 `soundfile` 讀入各變調 WAV（統一為 stereo `float32`），量測各軌原始輸出樣本長度差 `max_raw_len_diff_ms`（正常應 `<= 50 ms`），再統一裁切至共同最短取樣數 `min_len`，確保三軌輸出**時間長度一致**。
  5. 計算加總峰值 `max(|voc + pno + band|)`，若 `> 0.98` 等比例縮小防削波。
  6. 透過 `_encode_wav_array_to_mp3(..., bitrate=audio_bitrate)` 編碼至暫存 MP3（預設 `160k`），原子替換（`os.replace`）寫入目標目錄，最後原子寫入 `meta.json`：
     ```json
     {
       "semitones": -3,
       "engine": "ffmpeg-rubberband",
       "formant_vocals": "preserved",
       "audio_bitrate": "160k",
       "duration_s": 210.48,
       "max_raw_len_diff_ms": 2.4,
       "has_band": true,
       "sources": {
         "vocals.mp3": [5012345, 1735290000000000000],
         "piano.mp3": [4987654, 1735290000000000000],
         "band.mp3": [5023456, 1735290000000000000]
       }
     }
     ```
  7. 錯誤處理：若環境 `ffmpeg` 不支援 `rubberband` 濾鏡，拋出清楚可讀的 `PianoSheetError("目前環境的 ffmpeg 未內建 librubberband 濾鏡，無法產生變調分軌")`。

### 4.2 伺服器 API、掃描與檔案路由（`pianosheet/ui.py`）
- **`_scan_song_stems(song_id, results_root)` 擴充**：
  - 掃描 `stems/shift_[pm][1-6]/meta.json`，驗證對應 `vocals.mp3` 與 `piano.mp3` 存在且來源指紋未過期（或直接由目錄存在性掃描，重新 `extract_practice_stems` 時主動清理舊的 `shift_*` 子目錄以杜絕殘留過期檔！**決策：在 `build_practice_stems_from_wavs` 寫入新分軌前，自動刪除既有 `stems/shift_*` 目錄，最簡單徹底**）。
  - 在回傳的 `stems` 物件加上 `"shifted"` 欄位（無變調分軌時為 `{}`）：
    ```json
    "shifted": {
      "-3": {
        "semitones": -3,
        "duration_s": 210.48,
        "has_band": true,
        "urls": {
          "vocals": "/files/stems/<song_id>/shift_m3/vocals.mp3",
          "piano": "/files/stems/<song_id>/shift_m3/piano.mp3",
          "band": "/files/stems/<song_id>/shift_m3/band.mp3"
        }
      }
    }
    ```
- **靜態／分軌檔案路由**：
  - 既有 `GET /files/stems/<song_id>/<filename>` 保持不變。
  - 新增 3 段式 `GET /files/stems/<song_id>/<shift_tag>/<filename>`：
    - 嚴格驗證 `song_id`（`_is_valid_segment`）、`shift_tag`（正規表達式 `^shift_[pm][1-6]$`）、`filename`（僅允許 `{"vocals.mp3", "piano.mp3", "band.mp3"}`），防路徑穿越並透過 `_serve_file` 提供 Range 串流。
- **按需產生端點 `POST /api/stems/shift`**：
  - Request JSON：`{ "song_id": str, "semitones": int, "force": bool = false }`。
  - 驗證 `song_id`、`semitones`（整數 `-6..6` 且非 `0`），確認 `stems/stems.json` 存在（否則回 `400`）。
  - 取得 `with get_song_op_lock(song_id):` 呼叫 `build_shifted_stems(...)`（同步回傳，約 3–8 秒；與 `DELETE` / `PATCH` 互斥，重複請求會自動命中快取）。
  - Response `200` JSON：`{ "song_id", "semitones", "duration_s", "has_band", "cached", "urls": { "vocals", "piano", "band"? } }`。

### 4.3 離線曲包 Schema v1 向後相容擴充（`song_pack.py` & `storage_adapter.js`）
- **`song_pack.py`**：
  - `_collect_input_files(song_id, results_root)`：納入所有合法 `v2-track-a/<song_id>/stems/shift_[pm][1-6]/{meta.json, vocals.mp3, piano.mp3, band.mp3}`，讓曲包指紋在白鍵分軌新增或更新時自動失效重包。
  - `export_song_pack(...)`：
    - 將存在的 `stems/shift_*` 音檔以 `ZIP_STORED` 打包至 `stems/<shift_tag>/{vocals.mp3, piano.mp3, band.mp3}`。
    - `manifest.song.stems` 新增選填欄位 `"shifted"`（結構同 API，檔案路徑使用相對路徑 `files: { vocals, piano, band? }`）。
    - **`schema_version` 維持 `1`**，舊版與新版離線 PWA 皆可相容。
  - **共用白鍵分軌預熱輔助函式與所有打包入口對齊（`song_pack.py`、`lan_share.py`、`ui.py`）**：
    - 於 `song_pack.py` 新增共用函式 `ensure_white_key_shifted_stems(song_id, results_root, *, include_white_key=False, shift_stems_fn=None, audio_bitrate="160k", log_cb=None)`：
      - 收集該曲目應具備的變調半音集合：掃描 `v2-variants/<song_id>/*/report.json` 中所有 `key_mode == "c_am"` 且 `transpose_semitones != 0` 的半音數（若 `include_white_key=True` 且尚未找到任何 `c_am` 變體，則以曲目原調 `compute_white_key_shift` 補算）。
      - 若原調 `stems/stems.json` 存在，逐一呼叫 `shift_stems_fn`（預設 `build_shifted_stems`）。
      - **錯誤降級決策（系統預設）**：捕獲 `PianoSheetError`（例如環境 `ffmpeg` 缺 `librubberband` 或單曲變調失敗）改以 `log_cb` 記錄警告並**繼續完成打包**（不中斷單曲匯出或區網多曲合輯）；iPad PWA 遇到無 `stems.shifted` 的曲包會自然降級顯示提示並以合成琴譜播放。相對地，直接呼叫 `POST /api/stems/shift` 仍回傳明確 `400`/`500` JSON 錯誤供電腦端即時提示。（因 `get_song_op_lock` 為可重入 `RLock`，鎖內呼叫不會死鎖。）
    - **所有實際打包呼叫入口對齊**：
      1. **區網 QR 分享（單曲與多曲合輯：`LanShareManager._prepare_worker` in `lan_share.py`）**：將 `opts["white_key"]`（來自 `#lan-opt-white-key`）與可注入的 `shift_stems_fn` 傳入 `prewarm_and_pack_song`，由 `prewarm_and_pack_song` 呼叫 `ensure_white_key_shifted_stems(..., include_white_key=opts["white_key"])`；同時下載選單「📱 匯出 iPad 曲包」也是開啟 `#lan-share-modal` 走此路徑。
      2. **單曲背景匯出 API（`POST /api/export-pack/<song_id>` → `PackExportManager` in `ui.py`）**：在呼叫 `export_song_pack` 前，呼叫 `ensure_white_key_shifted_stems(song_id, self.results_root, include_white_key=False)`，確保已產生過 `c_am` 白鍵變體的歌曲透過此 API 匯出時同樣自動帶入白鍵變調分軌，不出現入口落差。
- **`storage_adapter.js`**：
  - `_collectDeclaredPaths(song)`：若有 `song.stems && song.stems.shifted`，走訪每個 key 並收集其 `files` 路徑進行安全路徑與存在性驗證。
  - `buildOfflineSongObject(songMeta, urlForRelPath)`：若 `songMeta.stems && songMeta.stems.shifted` 存在，將每個 entry 透過 `_mapSectionWithUrls` 轉換出 `urls`（`blob:` URLs），掛載於 `song.stems.shifted[k]`。
  - 舊曲包（無 `stems.shifted`）完全不受影響。

### 4.4 前端白鍵變調分軌切換與快取（`app.js`）
- **解析輔助函式 `resolveActiveStemsEntry(song, transposeSemitones)`**：
  - `transposeSemitones === 0`（原調，或曲目本來就是 C 大調 / A 小調）→ 回傳 `{ cacheKey: "orig", entry: song.stems, shiftSemitones: 0, pendingShift: false }`。
  - `transposeSemitones !== 0` → 查 `song.stems?.shifted?.[String(transposeSemitones)]`：
    - 若存在 → `{ cacheKey: "shift_" + transposeSemitones, entry: shiftedEntry, shiftSemitones: transposeSemitones, pendingShift: false }`。
    - 若不存在 → `{ cacheKey: "shift_" + transposeSemitones, entry: null, shiftSemitones: transposeSemitones, pendingShift: true }`。
- **快取隔離**：
  - `stemBufferCache` 的鍵改為 `${songId}::${cacheKey}`（如 `demo::orig` 與 `demo::shift_-3`），避免原調與白鍵分軌互相覆蓋；`disposeStemBufferCache(songId)` 清理所有前綴為 `${songId}::` 的快取與 blob URLs。
- **Server 模式自動按需產生**：
  - 切換至白鍵模式且 `pendingShift === true` 且 `!OFFLINE_PWA` 時：
    - `renderTransportBar` 暫時停用分軌模式按鈕並於 `#stem-status` 顯示 `"正在產生白鍵變調分軌..."`。
    - 以去重防抖（per-song + semitones in-flight guard）發送 `POST /api/stems/shift`。
    - 成功後寫回記憶體內 `song.stems.shifted[String(semitones)]`，重新呼叫 `renderTransportBar` 解鎖所有 3 軌分軌按鈕；若使用者偏好為 `stems` 且目前未在播放，自動切回 `stems` 模式。
    - 失敗時於 `#stem-status` 顯示錯誤訊息，維持「合成琴譜」可正常播放。
- **離線 PWA 模式**：
  - 若曲包已含 `stems.shifted[String(semitones)]`，切至白鍵立刻解鎖所有 3 軌分軌（零等待）。
  - 若為舊曲包未含白鍵分軌，停用分軌按鈕並提示 `"此曲包未含白鍵變調分軌（請於電腦版勾選「含白鍵版」後重新匯出）"`，自動回落至「合成琴譜」。
- **切換原調 ↔ 白鍵播放狀態處理**：
  - 切換調性時若正在播放分軌，停止舊調分軌並保留秒數（或停止），避免原調分軌繼續配著白鍵樂譜播。

---

## 5. 子系統 C：首調／固定調簡譜切換（瀑布流＋鍵盤）

### 5.1 樂理換算規格（`pianosheet/ui_static/piano_roll.js`）
- **MusicXML 調號解析（支援曲中轉調）**：
  - `parseMusicXml(xmlText)` 解析每個 `<measure>` 內 `<attributes><key>` 的 `<fifths>`（整數 `-7..+7`）與 `<mode>`（`"major"` / `"minor"`，預設 `"major"`），記錄 `keyChanges: [{ wnStart, fifths, mode, doPc }]`。
  - 同時為每顆音符記錄 `step`（`<pitch><step>`，`"C".."B"`）與 `alter`（`<pitch><alter>` 數值，預設 `0`），供非自然音階變化音相對於調號判斷升（`#`）或降（`b`）。
  - **`doPc` 計算（大調主音 = `1`、小調採華語主流 La 型主音 = `6`）**：
    - 在 MusicXML 規範中，小調的 `<fifths>` 原本就等於其關係大調的 `<fifths>`（例如 A 小調 `fifths=0` 對應 C 大調、E 小調 `fifths=1` 對應 G 大調、C 小調 `fifths=-3` 對應 Eb 大調）。
    - 因此大調與 La 型小調統一適用同一個公式：
      `doPc = (((fifths * 7) % 12) + 12) % 12`。
  - **純函式 `parseKeyStringToInfo(keyStr)`**（當 MusicXML 缺少 `<key>` 時的後備解析）：
    - 支援 `"C major"`, `"A minor"`, `"F# minor"`, `"Bb major"`, `"Eb minor"`, `"C# major"` 等格式；同步換算 `(fifths, mode, doPc)`，若為 `minor`，`doPc = (tonicPc + 3) % 12`（關係大調主音），若為 `major`，`doPc = tonicPc`。
- **純函式 `keyAlterForStep(step, fifths)` 與 `formatSolfegeLabel(midi, { system, doPc, alter, fifths, step })`**（系統預設決策：採相對於調號的升降方向，正確標示升號調的還原降音如 G 大調 `F♮ → b7` 與降號調的還原升音如 F 大調 `B♮ → #4`）：
  - `keyAlterForStep(step, fifths)`：
    - `fifths > 0`：前 `fifths` 個升音階名 `["F", "C", "G", "D", "A", "E", "B"]` 回傳 `+1`，其餘 `0`。
    - `fifths < 0`：前 `-fifths` 個降音階名 `["B", "E", "A", "D", "G", "C", "F"]` 回傳 `-1`，其餘 `0`。
    - `fifths === 0`：回傳 `0`。
  - `system === "fixed"`：維持現有 `SOLFEGE_BAR_LABELS`（`["1", "#1", "2", "#2", "3", "4", "#4", "5", "#5", "6", "#6", "7"]`），確保既有視覺與測試 100% 不變。
  - `system === "movable"`：
    - `effDoPc = ((doPc % 12) + 12) % 12`、`relPc = (((midi - effDoPc) % 12) + 12) % 12`。
    - 自然音階對照表（`{ 0: "1", 2: "2", 4: "3", 5: "4", 7: "5", 9: "6", 11: "7" }`）：永遠回傳純數字 `1–7`。
    - 變化音（`1, 3, 6, 8, 10`）：
      - 若提供 `step` 與 `fifths`，計算 `relAlter = (alter || 0) - keyAlterForStep(step, fifths)`；`relAlter < 0` 用降記號（`b2, b3, b5, b6, b7`），`relAlter > 0` 用升記號（`#1, #2, #4, #5, #6`）。
      - 若無 `step` 或 `relAlter === 0`（罕見後備）：`alter < 0 || (alter === 0 && (fifths || 0) < 0)` 用降記號，否則升記號。
- **純函式 `formatMovableKeyBadge(keyInfo)`**：
  - 依 `doPc` 轉為調名（`fifths < 0` 優先用降記號名稱如 `Bb / Eb / Ab / Db`，否則升記號名稱如 `F# / C#`）。
  - 大調顯示 `1=G`、`1=Bb`；小調顯示 `1=G (Em)`、`1=C (Am)`（清楚標示 `1` 在哪裡且為小調）。

### 5.2 瀑布流與鍵盤繪製行為（`piano_roll.js`）
- **下落音條**：
  - 當 `barLabelMode === "solfege"` 時，依該音符 `nt.wnStart` 所屬調性取得 `{ doPc, fifths }`，呼叫 `formatSolfegeLabel(nt.midi, { system: this.solfegeSystem, doPc, alter: nt.alter, fifths, step: nt.step })`。
- **鋼琴鍵盤**：
  - 當 `keyLabelMode === "solfege"`：
    - **`solfegeSystem === "fixed"`**：完全維持現況（白鍵顯示 `1–7`，`MIDI 60` 標示 `C4`）。
    - **`solfegeSystem === "movable"`**：依 `this.currentWn` 的當前調性 `doPc`，將所有屬於該調自然音階（`relPc ∈ {0, 2, 4, 5, 7, 9, 11}`）的**白鍵與黑鍵**標上 `1–7`：
      - 白鍵：深色粗體數字於鍵底。
      - 黑鍵（當 `this.blackW >= 9`）：白色高對比粗體數字於黑鍵下緣（例如 G 大調的 `F#` 顯示 `7`、F 大調的 `Bb` 顯示 `4`）。
      - 非調內鍵：留白，一眼看出哪些鍵屬於本調音階。
      - `MIDI 60 (C4)` 仍保留藍色 `C4` 參考標記（若 `C` 為調內音則置於數字上方，若非調內音則置於鍵底）。

### 5.3 UI 配置與偏好保存（`index.html`、`app.js`、`style.css`）
- **控制項位置**：
  - **左右手靜音控制**：置於 `#practice-bar`（與預備拍、A–B 循環並列）及 `#stand-focus-bar`（精簡三態切換或循環按鈕，方便譜架專注模式下單手點切）：
    - `#practice-bar` 新增群組 `#practice-hand-group`：
      - `button[data-hand="both"]`：`🎹 雙手`（預設 active）
      - `button[data-hand="lh"]`：`🟣 只聽左手`（title: `"靜音右手，自己練習右手"`）
      - `button[data-hand="rh"]`：`🔵 只聽右手`（title: `"靜音左手，自己練習左手"`）
    - `#stand-focus-bar` 新增精簡按鈕 `#stand-focus-hand-btn`（點擊循環切換 `雙手 → 只聽左手 → 只聽右手`）。
  - **首調／固定調切換**：置於 `#piano-controls` 緊鄰音條／琴鍵標示選單：
    - `<select id="piano-solfege-system-select">`：`固定調 (C=1)` / `首調 (1=主音)`。
    - `<span id="piano-solfege-key-badge" class="pill hidden">`：切換為首調時顯示當前調性標記（例如 `1=G (Em)`）。
    - 儲存於 `localStorage["pianosheet_solfege_system"]`（預設 `"fixed"`，不改變既有使用者預設畫面）。

---

## 6. 介面配置文字草圖

```text
[Transport / Practice Bar]
  [🥁 預備拍] | [🎹 雙手][🟣 只聽左手][🔵 只聽右手] | [A][B][🔁][✕] | [Intro][Verse][Chorus] | [🎼 譜架專注]

[Stand Focus Floating Bar]
  [▶/⏸] [⏹] [1.0x ▾] [🥁] [🎹雙手] [🔁] [段落跳轉… ▾] [✕ 退出專注]

[Piano Controls Bar]
  ●左手(靜音)  ●右手 | [鍵盤：自動範圍 ▾] [音條：數字 1-7 ▾] [琴鍵：數字 1-7 ▾] [簡譜：首調 ▾] [1=G (Em)] [字幕：中 ▾]
```

---

## 7. 影響檔案清單與模組邊界

| 檔案 | 變更摘要 |
|---|---|
| `tools/gen_piano_samples.py`（新增） | 一次性的 MuseScore 4 + ffmpeg 鋼琴取樣產生與封包工具（產出 `piano_bank.bin` + `manifest.json`） |
| `pianosheet/ui_static/samples/piano/piano_bank.bin`（新增） | 30 顆覆蓋全 88 鍵（MIDI 21–108）的稀疏真實鋼琴單音 MP3 串接檔（`<= 2.0 MB`） |
| `pianosheet/ui_static/samples/piano/manifest.json`（新增） | 取樣點 MIDI 與位元組切片索引 |
| `pianosheet/ui_static/piano_sampler.js`（新增） | UMD WebAudio 稀疏鋼琴取樣排程器（`PianoSampler`） |
| `pianosheet/ui_static/piano_roll.js` | 擴充 `parseMusicXml`（`handSplitMeta`、`tempoEvents`/`hasMidScoreTempoChange`、`keyChanges`、`step`、`alter`）、`keyAlterForStep`、`formatSolfegeLabel`、`parseKeyStringToInfo`、`formatMovableKeyBadge`、首調黑鍵標示、靜音手虛線半透明渲染、`getNotes()` |
| `pianosheet/piano_sep.py` | 新增 `shift_tag`、`build_shifted_stems`（`ffmpeg librubberband` 保留人聲共振峰＋等長裁切）；`build_practice_stems_from_wavs` 清理過期 `shift_*` |
| `pianosheet/ui.py` | 靜態白名單＋MIME 擴充；`_scan_song_stems` 附帶 `shifted`；`GET /files/stems/<id>/<shift_tag>/<fn>`；`POST /api/stems/shift`；`PackExportManager` 對齊白鍵變調分軌預熱 |
| `pianosheet/song_pack.py` / `lan_share.py` | `_collect_input_files` 與 `export_song_pack` 納入 `stems/shift_*`；新增 `ensure_white_key_shifted_stems` 並串接 `prewarm_and_pack_song` 與 `LanShareManager` |
| `pianosheet/ui_static/storage_adapter.js` | `_collectDeclaredPaths` 與 `buildOfflineSongObject` 支援 `stems.shifted`（維持 Schema v1） |
| `pianosheet/ui_static/index.html` / `style.css` / `app.js` | 左右手切換控制（含譜架專注列）、`PianoSampler` 與播放引擎／預備拍／A–B 循環整合、白鍵變調分軌自動產生與解鎖、首調／固定調選單與調性徽章 |
| `tools/pwa_builder/build_pwa.py` | 維持禁止 `.mp3`/`.wav`，新增 `samples/piano/piano_bank.bin` 存在性、大小上限與切片邊界驗證 |
| 測試檔案 | `tools/pwa_builder/test_piano_sampler.js`（新增）、`tools/pwa_builder/test_piano_roll.js`（新增或擴充）、`tools/pwa_builder/test_storage_adapter.js`、`pianosheet/selftest_pack.py`、`pianosheet/selftest_ui.py`、`tools/pwa_builder/verify_pwa.py` |

---

## 8. 驗證與驗收標準（Acceptance Criteria）

1. **單元與整合測試（Node + Python）**：
   - `piano_sampler.js`：`selectNearestSample` 涵蓋全 88 鍵（`21..108` 最大距錨點 `<= 1` 半音）、`filterNotesByHandMode`、`wnToPianoSec` 與 `timeToWholeNotes` 互逆性、`collectNotesInWindow` 視窗掃描與邊界。
   - `piano_roll.js`：`handSplitMeta`（大譜表雙手、單譜表、僅有 `<staff>2` 缺 `<staff>1`、雙譜表個別音符漏標繼承、單手空白譜、`canSplitHands`）、`tempoEvents` 去重與 `hasMidScoreTempoChange`（起始同位置雙標記不誤報、曲中單次變速與多段變速皆正確觸發）、大調／La 型小調首調換算（C major、G major、F major、A minor、E minor、C minor）、相對於調號的變化音判斷（如 G 大調 `F♮ → b7`、F 大調 `B♮ → #4`）、曲中轉調 `keyChanges`、無 `<key>` 時 `keyHint` 後備、靜音手狀態。
   - `piano_sep.py`：`shift_tag` 驗證、`build_shifted_stems` 針對含明確起音脈衝（如 `t = 0.50 s, 1.50 s, 2.50 s`）的合成三軌測試音訊跑 `semitones=-3` 實測：
     - **等長驗證**：三軌輸出解碼後長度差 `<= 25 ms`，且與原音檔總長偏差 `<= 50 ms`。
     - **跨軌時間同步驗證**：以能量包絡互相關量測 `vocals` vs `piano` 及 `vocals` vs `band` 的起音相對延遲，必須 `<= 15 ms`。
     - **音高驗證**：主頻比值符合 `2**(semitones/12)`（誤差 `<= 1.5%`）。
     - 快取命中、來源檔案變更自動失效、非法 `semitones` (`0`, `7`, `-7`) 拒絕。
   - `ui.py` & `song_pack.py` & `lan_share.py` & `storage_adapter.js`：`POST /api/stems/shift` 路由與安全擋牆、`GET /files/stems/<id>/<shift_tag>/<fn>` 防路徑穿越、`prewarm_and_pack_song(white_key=True)` 與 `LanShareManager` 及 `PackExportManager`（含已快取 `c_am` 變體）皆自動打包 `stems.shifted` 且失敗時降級不中斷、Schema v1 新舊曲包皆通過 `validateManifest` 與 `buildOfflineSongObject`、靜態資源零 `/static/` 字串。
2. **PWA 建置與離線行為 E2E 驗證（`verify_pwa.py`，iPad 橫直向）**：
   - `build_pwa.py --self-test` 與 `--verify` 通過（確認 `piano_bank.bin <= 2.5 MB`、30 顆取樣索引邊界有效、SW precache 完整包含 `piano_sampler.js` 與 `samples/piano/*`）。
   - Playwright 離線 E2E 涵蓋所有核心流程與**完整播放切換狀態機**：
     - **單手基本流程**：切換「只聽左手／只聽右手」成功進入 `piano_sampler` 路徑、預備拍與 A–B 循環正常運作、靜音手圖例與瀑布流選項同步更新、無 console/pageerror。
     - **播放中即時切換手別（`both → lh → rh → both`）**：驗證時鐘 `t` 連續前進不歸零、**不重跑預備拍**（`#practice-countin-overlay` 不出現）、且舊音源（`audioPiano`/`pianoWa` 與 `pianoSampler`）完全停止無並存殘留。
     - **單手暫停／續播（`pause → play`）**：驗證暫停秒數保留，續播從暫停點接續不回 0。
     - **單手即時變速（`1.0x → 0.75x`）**：驗證播放不中斷、時鐘平順推進且無重複疊音。
     - **單手外部跳轉（進度條 / 點小節 / 段落跳轉）**：驗證立即跳至目標秒數並清除舊排程 voice，游標與瀑布流同步。
     - **單手 ↔ 3 軌分軌來回切換**：
       - `stems` 中點「只聽左手」→ 停止 `stems`、切至 `piano` + `piano_sampler`、顯示切換提示。
       - 單手中點 3 軌預設（如「去鋼琴練琴」）→ 停止 `piano_sampler`、`handPracticeMode` 重設回 `"both"`、清除 `mutedHands` 淡化與圖例標記。
     - **無雙譜表分軌曲譜（如 `b_leadsheet`）**：驗證單手按鈕與 `#stand-focus-hand-btn` 停用且強制維持 `"both"`。
     - **白鍵變調分軌**：含 `stems.shifted` 的白鍵曲目切至 `白鍵 (C/Am)` 後 3 軌分軌按鈕解鎖可播放。
     - **首調／固定調切換**：更新調性徽章與 `localStorage` 持久化，瀑布流正常繪製無破版。

---

## 9. 留給實作階段（Builder）決定的細節
- `tools/gen_piano_samples.py` 使用單次長譜切片或分批渲染 MuseScore WAV（只要最終產出的 30 顆音符切片品質無雜音、起音無延遲、總檔 `<= 2.0 MB` 即可）。
- `piano_sampler.js` 的 voice-stealing 實作細節與淡出曲線微調（linear vs exponential ramp）。
- 下載選單是否額外列出白鍵變調分軌 MP3 的單檔下載連結（非必選，保持選單簡潔為原則）。
- `piano_roll.js` 在極窄鍵寬（如 88 鍵模式窄螢幕）隱藏黑鍵首調數字的精確像素門檻微調。
