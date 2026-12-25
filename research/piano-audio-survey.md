# 從混音音樂到「可彈奏鋼琴譜」：演算法與工具調查（2026-12 更新版）

> 調查日期：2026-12-21（第二版，依clarified 目標重新組織）。
> **終點定義：拿到一份人能彈的鋼琴譜（PDF / MusicXML），不是音頻。**
> 環境假设：Windows + Python。
> 標記 convention：【文件明說】= 官方文件/論文/Repo 白字寫到的；【推論】= 筆者綜合多來源的判斷；【第三方聲稱】= -blog/評測網站說法，未經官方文件證實。

---

## 總覽（結論先行）

1. **完整管線是五步**：音訊 →（① 分離，可选）→（② 轉錄成音符事件/MIDI）→（③ 編曲/簡化，輸入非純鋼琴時才需要）→（④ 量化清理 + 輸出 MusicXML）→（⑤ 記譜軟體渲染成 PDF）。每一步都有成熟工具，**但沒有任何工具能保證「出譜即彈、不用修」**【推論，見 C6】。
2. **最對口的開源專案是 oh-sheet**（MIT、Python+Flutter）：貼 YouTube 連結或上傳音訊 → Demucs 分離（可選）→ Basic Pitch 轉錄 → 規則式兩手編曲（旋律右手、低音+和聲左手）→ 加踏板/力度 → music21 → MusicXML + LilyPond → PDF【文件明說：README】。這是目前唯一把「任意歌→可彈鋼琴譜」全流程開源化的專案。
3. **商業服務已把「編曲模式」商品化**：Klangio（Transcription Studio / Piano2Notes，可選難度、輸出 PDF/MIDI/MusicXML/Guitar Pro/LilyPond）、Songscription（五個難易度、自動指法號、和弦偵測）【文件明說：各自官網】。优点是直接給「可彈性」調整，缺點是黑箱、無法介入中間步骤。
4. **輸入是純鋼琴獨奏錄音**：最短路徑是「轉錄（Transkun 最佳，含 velocity/pedal）→ MIDI → MuseScore 匯入清理 → PDF」，品質取決於轉錄模型 + 人工校譜。
5. **輸入是多樂器歌曲（有鋼琴軌）**：先分離鋼琴軌再轉錄（htdemucs_6s 品質差、MVSEP/Banquet 較佳，見 A）→ 同上。
6. **輸入是多樂器歌曲（沒有鋼琴軌，最難也最常見）**：三條路——(a) 規則式兩手編曲（oh-sheet）；(b) 商業編曲服務（Klangio/Songscription）；(c) 研究路线：旋律+和弦→鋼琴伴奏生成（AccoMontage2、D3PIA 等）或 symbolic piano reduction（NeurIPS 2025 統一編曲框架、MidiBERT 簡化+和聲化）。**學術上沒有「任意音訊→可彈鋼琴編曲」的端到端 SOTA**；研究多在 symbolic 層（已有譜→鋼琴譜）【文件明說：各論文摘要】。
7. **記譜渲染端**：MuseScore 4（免費、工業標準、MIDI/MusicXML 匯入匯出）+ LilyPond（程式化雕刻）+ music21（Python 操縱音符/調性/聲部）是開源黄金三角【文件明說：各官方文件】。
8. **再合成（音符→音頻）已降權重**：只在「想聽譜子對不對」時需要，保留簡短章節 E。
9. **難點集中在「可彈性」**：手跨度、聲部獨立、踏板 markings、難易分級、rubato 量化——轉錄模型不管這些，規則編曲做不好就會出「理論正確但手弹不了」的譜【推論，佐證：BERT piano reduction 論文自己說輸出「needs only small adjustments in post-processing」【文件明說】】。

---

## 管線總圖（围绕終點）

```
音訊（整首歌 / 钢琴独奏 / YouTube）
   │
   ├─① 分離（可選：歌曲含多乐器時先抽出目標軌）
   │     htdemucs_6s / MVSEP piano / Banquet(query-based) / Mel-Band RoFormer
   │
   ├─② 轉錄（音訊 → 音符事件：onset/pitch/velocity/pedal）
   │     Transkun（鋼琴專屬 SOTA）/ Basic Pitch（通用輕量）/ MT3（多乐器）
   │
   ├─③ 編曲/簡化（輸入非純鋼琴時：多軌 → 兩手鋼琴版）
   │     規則式（oh-sheet：旋律→RH、低音+和聲→LH）
   │     或 symbolic piano reduction / 伴奏生成模型（研究階段）
   │
   ├─④ 清理（量化、調性/拍號、聲部拆分、踏板/力度標記）
   │     music21（quantize/chordify/key detection）/ pretty_midi / partitura
   │
   └─⑤ 記譜渲染（→ MusicXML / PDF）
         MuseScore 4（免費 GUI）/ LilyPond（程式化）/ OSMD（web 檢視）
         → 輸出：可彈奏 PDF + MusicXML（可再匯入 DAW/記譜軟體）
```

【推論】①②⑤ 是成熟步驟；③④ 是「可彈奏」品質的勝負手，也是目前開源工具最陽春的部分。

---

## A. 來源分離（步骤①：取得鋼琴軌／各乐器軌）

> 定位：當輸入歌曲含多乐器、且你只要鋼琴軌時才需要。若歌曲根本沒有鋼琴軌，跳到 D 章。

### A1. 模型（與鋼琴的相關性）

| 模型 | 與鋼琴的关系 | 來源 |
|---|---|---|
| **HTDemucs / `htdemucs_6s`** | 官方唯一含 piano stem 的開源模型；README 自己承認 piano「bleeding 和 artifacts 很多、not working great at the moment」【文件明說】。注意：repo 已標注**不再維護**，社群 fork 為 `adefossez/demucs` | https://github.com/facebookresearch/demucs ；論文 https://arxiv.org/abs/2211.08553 |
| **BS-RoFormer** | SDX23 music separation 冠軍；MUSDB18-HQ 無額外資料 9.80 dB avg SDR【文件明說：abstract】。標準輸出為 4-stem（無 piano），社群有多軌 checkpoint | https://arxiv.org/abs/2309.02612 ；https://github.com/lucidrains/BS-RoFormer |
| Mel-Band RoFormer | BS-RoFormer 變體（ISMIR 2023 LBD） | https://arxiv.org/abs/2310.01809 |
| MDX23C | UVR 主力，vocals/instrumental | https://github.com/ZFTurbo/Music-Source-Separation-Training |
| **MVSEP Piano model** | 商業/免費服務，「based on MDX23C, MelRoformer and SCNet Large」，直接輸出 piano stem【文件明說：mvsep.com】 | https://mvsep.com/en/algorithms |
| **Banquet**（query-based） | band-split + PaSST 乐器识别，query 指定乐器；MoisesDB 上 piano/guitar 赢過 htdemucs_6s【文件明說：abstract】 | https://arxiv.org/abs/2406.18747 ；https://github.com/kwatcharasupat/query-bandit |
| GuideSep（user-guided 擴散分離） | 哼唱/彈奏目標旋律 + mask 条件，instrument-agnostic【文件明說：abstract】 | https://arxiv.org/abs/2507.01339 |
| 鋼琴協奏曲分離（LSTM-Transformer） | 專門研究「從協奏曲抽獨奏鋼琴」 | https://computer.org/csdl/proceedings-article/cost/2024/803400a007/20l5tuj5hba |
| Spleeter / Demucs v3 等舊模型 | 無 piano 軌，僅供對照 | https://github.com/deezer/spleeter |

【推論】對「做工具」的人：分離這步直接用 `demucs`（pip）或 `audio-separator` 包起來即可；要高品質 piano 軌，用 MVSEP（線上）或 Banquet/自訓模型（本地）。**分離品質直接決定後續轉錄上限**——piano 軌的 bleeding 會變成譜上的幽靈音符。

### A2. 含鋼琴軌的資料集（訓練/評估用）

- **Slakh2100**：2100 首合成多軌，audio+MIDI 對齊，每個 mix 至少含 piano/guitar/drums/bass【文件明說：官方頁】。https://slakh.com
- **MoisesDB**：240 首真實錄音、12 類型、兩層 stem 分類，6-stem 版含 piano（grand + electric piano）【文件明說：paper + HF `defaults.py`】；非商業授權。https://arxiv.org/abs/2307.15913
- **MUSDB18/HQ**：150 首、4-stem，**無獨立鋼琴軌**。https://sigsep.github.io/datasets/musdb.html
- 7-stem（含 piano）自動策建資料集（2025）：https://arxiv.org/abs/2510.07840
- MAESTRO（獨奏鋼琴，非分離資料集，見 B）：https://arxiv.org/abs/1810.12247

### A3. 工具與評估（簡列）

- 工具：`pip install demucs`；UVR GUI（https://github.com/Anjok07/ultimatevocalremovergui）；`audio-separator`（https://pypi.org/project/audio-separator/）；ZFTurbo MSST 訓練框架（https://github.com/ZFTurbo/Music-Source-Separation-Training）；`pymss` 統一推論（https://github.com/pymss-project/pymss）。
- 評估：BSS Eval（SDR/SIR/SAR/ISR；`museval`：https://github.com/sigsep/sigsep-mus-eval）；主觀 MOS；新趋势：MVSep Quality Checker 平台（TISMIR 2026：https://transactions.ismir.net/articles/10.5334/tismir.366）。
- 【推論】鋼琴分離的公開可比基准缺乏（leaderboard 多報 4-stem），自建工具時需自己准备 piano 測試集。

---

## B. 轉錄（步骤②：音訊 → 音符事件）

> 定位：把（分離後的）鋼琴軌变成 note events（onset、pitch、velocity、pedal）。這步的輸出品質決定譜的「內容正確性」。

### B1. 模型

| 模型 | 特色 | 來源 |
|---|---|---|
| **Transkun (V2)** | 鋼琴專屬 SOTA（ISMIR 2024）：Transformer + neural semi-CRF，event-based；輸出 onset/offset + **velocity + pedal**；MAESTRO v3：note onset F1 0.953、onset+offset 0.983、+velocity 0.935、pedal onset+offset 0.838【文件明說：README model cards】；`pip install transkun`，MIT | https://github.com/Yujia-Yan/Transkun ；https://arxiv.org/abs/2404.09466 |
| **Basic Pitch** | Spotify，輕量、instrument-agnostic、多音高、含 pitch bend；`pip install basic-pitch`；Windows 走 ONNX；Apache-2.0；**oh-sheet 用的就是它**【文件明說】 | https://github.com/spotify/basic-pitch ；https://arxiv.org/abs/2203.09893 |
| ByteDance piano-transcription | 高解析 onset/offset 回歸 + pedal（MAESTRO pedal onset F1 91.86%，首个基准）；code/checkpoint 開源 | https://arxiv.org/abs/2010.01815 ；https://github.com/bytedance/piano_transcription |
| Onsets & Frames | 鋼琴轉錄經典 baseline（ISMIR 2018） | https://arxiv.org/abs/1710.11153 |
| MT3 | 多乐器多任務 seq2seq（ICLR 2022）；piano 保持強表現【文件明說：abstract】 | https://arxiv.org/abs/2111.03017 |
| 2025 AMT Challenge | 多乐器轉錄挑戰，2 隊超越 MT3 baseline【文件明說：abstract】 | https://arxiv.org/html/2603.27528v1 |

- 訓練資料標準：**MAESTRO**（Disklavier 獨奏鋼琴 audio+MIDI 對齊，v1 172h+、v3 ~200h/1276 曲）【文件明說】。https://arxiv.org/abs/1810.12247 ；https://magenta.withgoogle.com/maestro-wave2midi2wave
- Velocity/pedal 難題：pedal 無 frame-level 標注、文獻慣例不一致（Transkun README 警告其 checkpoint「without pedal extension」與先前工作不同）【文件明說】；velocity 需額外回歸頭（2025 有 score-informed 修正工作：https://arxiv.org/html/2508.07757v2）。
- 【推論】這些模型都在「獨奏、乾淨錄音」上訓練；吃混音（即使分離過）時精度預期下降，這是「先分離再轉錄」管線的根本噪聲來源。

### B2. 轉錄輸出的形態

- 轉錄模型輸出通常是 **MIDI**（note on/off、velocity、program），部分含 pedal（CC64）【文件明說：Transkun/Basic Pitch README】。
- MIDI 是「演奏事件」，**不是「譜」**：沒有調號、拍號、聲部、符桿、連音、踏板記號——這些是步骤④⑤要補的【推論，定義性問題】。

---

## C. 【新增】音符事件 → 樂譜（score rendering / notation）

> 定位：步骤④⑤。把 MIDI/note events 变成「乾淨、可直接彈」的譜。這一步決定「可彈奏」體驗。

### C1. 格式鏈：MIDI → MusicXML → PDF

- **MIDI**：音符事件（時間、音高、力度），無記譜語意。轉錄模型的輸出格式。
- **MusicXML**：記譜語意的交換格式（調號、拍號、聲部、beam、踏板、力度、歌词…），是記譜軟體之間的通用橋樑。Klangio 官方文件形容它是「MIDI + 譜面 PDF 的混合：可編輯的記譜」【文件明說：klang.io help】。
- **PDF**：最終給人的譜；由記譜軟體/雕刻引擎渲染。
- 【推論】管線設計上應以 **MusicXML 為中間正則格式**（可程式生成、可被人編輯、可再渲染），不要直接從 MIDI 跳 PDF。

### C2. 記譜軟體／渲染引擎

| 工具 | 定位 | 優劣 | 來源 |
|---|---|---|---|
| **MuseScore 4** | 免費、開源、工業標準記譜軟體（Windows/macOS/Linux） | 匯入 MIDI（有量化設定）與 MusicXML、匯出 PDF/MusicXML/MIDI；GUI 校譜體驗最好。【第三方聲稱】MuseScore 4 移除了舊 MIDI import panel、且当 <60% 音符落在拍点上時會重新猜量化——MIDI 匯入「看起来亂」是常見抱怨 | https://musescore.org/en/handbook/3/midi-import ；https://musescore.org/en/4.0 ；messy 討論：https://scorestarling.com/blog/why-midi-imports-look-messy |
| **LilyPond** | 程式化雕刻引擎（文字描述→高品質 PDF/SVG） | 「出版級」美觀；需寫程式/由 music21 生成；oh-sheet 的預設 PDF 後端就是 music21→MusicXML→LilyPond【文件明說：README】 | http://lilypond.org （oh-sheet 使用：https://github.com/Oh-Sheet-Team/oh-sheet） |
| **OSMD (OpenSheetMusicDisplay)** | Web 記譜檢視器（JS） | 在瀏覽器渲染 MusicXML + 同步播放；oh-sheet 的前端檢視器【文件明說】 | https://github.com/OpenSheetMusicDisplay/opensheetmusicdisplay |
| Dorico / Sibelius / Finale | 商業記譜軟體 | 专业校譜/出版；昂貴；匯入 MusicXML 品質依版本而異【推論】 | — |

### C3. Python 工具鏈（步骤④的主力）

| 套件 | 用途 | 來源 |
|---|---|---|
| **music21** | 核心：MIDI 匯入（`music21.midi.translate`，含 quantization 參數 `quantizePost`、`quarterLengthDivisors`【文件明說：docs】）、和弦化 `chordify()`、調性/拍號分析、Voice 操作、**MusicXML 匯出**；oh-sheet 的 engrave -stage 用它產生 MusicXML【文件明說】 | https://music21.org/music21docs/moduleReference/moduleMidiTranslate.html ；https://github.com/cuthbertLab/music21 |
| **music21-rs** | music21 的 Rust 移植（較新、較快）；`from_midi`/`to_musicxml` API【文件明說：PyPI】 | https://pypi.org/project/music21-rs/ |
| **pretty_midi** | 音符事件操縱（oh-sheet 的 arrange/humanize 階段使用；其 wheel 內含 TimGM6mb soundfont 供 fluidsynth 渲染【文件明說：oh-sheet README eval 節】） | https://github.com/craighm/pretty_midi |
| **partitura** | 符號音樂格式統一層：MusicXML/MIDI/Humdrum/MEI 讀寫【文件明說：PyPI】 | https://pypi.org/project/partitura/ |
| **scoreproof** | MusicXML/MIDI/ABC/MEI/Humdrum 互轉 + 渲染可列印 PDF/PNG；主打「修复記譜軟體匯出的怪癖」【文件明說：PyPI】 | https://pypi.org/project/scoreproof/ |
| **mir_eval** | 轉錄評估（precision/recall/F1 with onset tolerance）；oh-sheet 的 eval 用 `mir_eval.transcription.precision_recall_f1_overlap`【文件明說】 | https://github.com/mir_eval/mir_eval |

【推論】自建管線的標準組合就是 oh-sheet 驗證過的：**pretty_midi（事件）→ music21（記譜語意/量化/聲部）→ MusicXML → LilyPond（PDF）或 MuseScore（GUI 校譜）**。

### C4. 商業「audio → sheet music」服務（含編曲）

| 服務 | 輸入→輸出 | 特色 | 來源 |
|---|---|---|---|
| **Klangio Transcription Studio** | 音訊檔/YouTube/錄音 → 譜 | 多乐器（piano/guitar/bass/drums/vocals/strings/winds）；編輯後匯出 **PDF、MIDI、MusicXML、Guitar Pro、LilyPond**【文件明說：官網】 | https://klang.io/transcription-studio |
| **Klangio Piano2Notes** | 任意歌 → 鋼琴譜 | 「piano cover arrangement」；sheet view + piano roll 編輯；匯出 PDF/MIDI/MusicXML【文件明說】 | https://klangio.com/piano2notes |
| **Klangio Arrangement Mode** | 任意歌 → 鋼琴編曲 | 可選難度（Easy→…），「 turns any song into a piano arrangement with realistic playing style」【文件明說：blog】 | https://klang.io/blog/arrangement-update |
| **Songscription** | 音訊 → 譜/MIDI | 多乐器；**piano cover 五個難易度、自動指法號、和弦偵測、piano+vocal 編曲、lead sheet**【文件明說：FAQ】 | https://songscription.ai ；https://songscription.ai/faq |
| 其他小型服務 | — | Latouche Musicale「AI Piano Cover Maker」、Musigana、wondera「piano version remake」等【第三方聲稱，品質未驗證，僅列存在性】 | https://latouchemusicale.com/en/tools/ai-piano-cover-maker ；https://musigana.com/piano ；https://wondera.ai/tools/en/piano-version-remake-tool |

- 【推論】這些服務的價值在「直接給可彈的編曲 + 難度分級 + 指法」，中間过程黑箱；適合「要譜來彈」的一般使用者，不適合「要研究/控制演算法」的人。
- **開源對照組：oh-sheet**（見 D2）。

### C5. OMR（圖像→譜）：不同輸入模態，順帶区分

若手上已有**紙本/掃描/PDF 譜**（而非音訊），走的是 OMR 而非 audio transcription：PlayScore 2（手機、訂閱）、PhotoScore/NotateMe、SmartScore、ScanScore【文件明說：評測頁】。本調查主線是音訊輸入，此節僅供区分。
- https://omr-research.net/2019/11/04/assessing-playscore （PlayScore 評估，含 piano 分數）
- https://playablenotes.com/best-sheet-music-scanners-for-piano （2026 採購指南）

### C6. 哪條路產出「最乾淨、可直接彈」的譜？

【推論，基於上述文件綜合】：
1. **純鋼琴獨奏錄音 → Transkun → MIDI → MuseScore 人工校譜**：內容正確性最高（velocity/pedal 都有），但「乾淨度」取決於人工校譜；自動輸出的量化/調性/聲部仍需修。
2. **任意歌曲（有鋼琴軌）→ 分離 → Transkun → 同上**：多一層分離噪聲（bleeding → 幽靈音符），需更多校譜。
3. **任意歌曲（無鋼琴軌）→ oh-sheet / Klangio arrangement**：直接獲得「兩手編曲 + 難度可選」的譜，**可彈性設計最好**（目標就是讓人彈），但內容是「編曲出來的」而非「原曲钢琴軌的忠實記錄」，且黑箱服務無法介入。
4. **共同現實【推論】**：所有自動管線的輸出都預設需要人工在 MuseScore 裡 final check（小節線、踏板、指法、排版）。宣稱「seconds、playable」的專案（oh-sheet、Klangio）指的是「起稿可用」，不是「出版級無須修改」。

---

## D. 【新增】多樂器音樂 → 鋼琴編曲／Reduction（步骤③）

> 定位：輸入不是純鋼琴（例：流行歌有人聲、鼓、貝斯、其他乐器），要得到「鋼琴彈得起來」的譜。這是 clarified 目標下最關鍵、也最不成熟的一塊。

### D1. 問題定義

「鋼琴編曲」≠「鋼琴轉錄」。轉錄是「記錄既有的钢琴声部」；編曲是「把整首歌的音樂內容重新分配給兩手」。後者涉及：旋律抽取、和聲偵測、低音線、伴奏音型、聲部分配（哪聲部給右手）、手跨度限制、難易分級【推論，定義性整理】。

### D2. 路線一：規則式兩手編曲（開源實作代表：oh-sheet）

**oh-sheet**（MIT，Python 3.10+/FastAPI + Flutter）【文件明說：README】：
- 管線：yt-dlp 下載/上傳 →（可選）Demucs 分離 → Basic Pitch 轉錄 + beat tracking/tempo map/key detection → **ARRANGE：「Melody goes to right hand, bass + harmony to left hand, with intelligent voice assignment」** → HUMANIZE（micro-timing、velocity dynamics、 pedal marks、articulations）→ ENGRAVE（music21 → MusicXML + LilyPond → PDF）→ OSMD web 檢視 + 下載 PDF/MusicXML/MIDI。
- 變體：`full`（YouTube）、`audio_upload`、`midi_upload`（跳過轉錄）、`sheet_only`（跳過 humanize，出乾淨量化版）。
- 狀態：423 stars、274 commits、活跃；engraver 的 remote 後端（`oh-sheet-ml-pipeline`）是proprietary、未開源，自架只能用 local（music21+LilyPond）後端【文件明說：README + issue #107】。
- 評估：內建 offline transcription eval（25 個 fixture、fluidsynth 合成、`mir_eval` P/R/F1、byte-identical baseline）【文件明說】。
- https://github.com/Oh-Sheet-Team/oh-sheet
- 【推論】這是「任意歌→可彈譜」目前最透明的開源参考實作；其 arrange 規则是規則式（無學習模型），所以「 intelligently」的實際上限取決於規則品質——對複雜編曲（交織聲部、大量和弦外音）預期需要人工修。

### D3. 路線二：旋律+和弦 → 鋼琴伴奏生成（研究，symbolic 層）

當你有旋律線與和弦（lead sheet），生成鋼琴伴奏是成熟度較高的研究子題：
- **AccoMontage2**（ISMIR 2022）：lead melody → 全曲 harmonization + 鋼琴伴奏編曲【文件明說：abstract】。https://arxiv.org/abs/2209.00353
- **Structured Multi-Track Accompaniment Arrangement via Style Prior Modelling**（NeurIPS 2024）：lead sheet →  retrieves piano texture styles 生成鋼琴編曲 → 再擴展為多軌配器；VQ + multi-stream Transformer 建模長期風格流【文件明說：abstract】。https://arxiv.org/abs/2310.16334
- **Structure-Aware Piano Accompaniment**（2026）：style planning 與 note-level realization 解耦；lightweight transformer 预测可解讀的風格规划 + dataset-aligned pattern retrieval【文件明說：abstract】。https://arxiv.org/abs/2602.15074
- **D3PIA**（2026）：離散擴散模型，從 lead sheet（旋律+和弦約束）生成鋼琴伴奏【文件明說：abstract】。https://arxiv.org/abs/2602.03523
- 【推論】這批研究的輸入是 **lead sheet（symbolic）**，不是音訊；要接到「任意歌曲」需前置「旋律抽取 + 和弦偵測」（轉錄/AMT 的相鄰領域）。商業服務（Klangio/Songscription 的 arrangement mode）本質上就是在做這整條鏈，但未公開方法。

### D4. 路線三：Symbolic piano reduction（已有譜 → 鋼琴譜）

「piano reduction」在文獻裡指**把合奏/樂團譜縮編為鋼琴譜**（symbolic→symbolic），是 2024–2026 活躍子題：
- **Unifying Symbolic Music Arrangement**（NeurIPS 2025，arXiv 2408.15176）：單一預訓練 symbolic 模型處理 band arrangement / **piano reduction** / drum arrangement；REMI-z 结构化 tokenization；客觀+主觀都超越 task-specific SOTA【文件明說：abstract】。https://arxiv.org/abs/2408.15176
- **Towards Practical Automatic Piano Reduction using BERT with Semi-supervised Learning**（2025-12，arXiv 2512.21324）：兩步「simplification → harmonization」，用 MidiBERT + 半監督（利用大量無標注古典音樂）；輸出「practical and realistic…needs only small adjustments in post-processing」【文件明說：abstract】。https://arxiv.org/abs/2512.21324
- **Difficulty-Controlled Simplification of Piano Scores with Synthetic Data**（2025-11，arXiv 2511.16228）：難易度可控的鋼琴譜簡化（包容性音樂教育場景）【文件明說：abstract】。https://arxiv.org/html/2511.16228v1
- 較早期：SMC 2017 用 melody/chords/rhythm/音符數四要素做譜→鋼琴編曲【文件明說：proceedings】。http://smc2017.aalto.fi/media/materials/proceedings/SMC17_p35.pdf
- 【推論】這批工作解决的是「有譜→鋼琴譜」；對你的目標的意義是：**若先轉錄出多軌 MIDI（或找到现成 MIDI），再接 reduction 模型，是一條研究可行的「音訊→可彈譜」路徑**，但目前沒有論文把「音訊輸入」端到端做通。

### D5. 現況與難點整理

【文件明說 + 推論】：
1. **沒有公開的「任意音訊→可彈鋼琴編曲」端到端模型/SOTA**。開源只有 oh-sheet 的規則式管線；商業（Klangio/Songscription）黑箱。
2. **研究斷層**：轉錄（音訊→symbolic）與 arrangement/reduction（symbolic→symbolic）是兩個分開的領域，連接處（多軌 MIDI→單鍵盤兩手譜）沒有標準化資料集與基准【推論】。
3. **「可彈性」無客觀指標**：手跨度、聲部交織、指法、難易分級——文獻几乎不评估這些；難度控制只有 2511.16228（教育場景）與商業服務的難度旋鈕碰觸【推論，佐證：各論文未見 playability metric】。
4. **資料缺口**：大規模「多樂器音訊 ↔ 人類钢琴編曲譜」配对資料集不存在（Slakh/MoisesDB 是分离任務的，MAESTRO 是獨奏的）【推論】。
5. **分離路線的局限**：若歌曲沒有鋼琴軌（多数流行歌以電吉他/ synth 為主），「分离→转录」路线根本拿不到鋼琴內容，必須走編曲路线【推論，定義性】。

---

## E. 再合成（音符→音頻）——降權重，僅供「聽譜驗證」

> 本节已非調查重點。唯一用途：把做出來的譜/MIDI 渲染成音頻，快速檢查譜是否合理（oh-sheet 的 humanized playback、Klangio 的 sheet viewer playback 都是這個用途）。

- 取樣/soundfont：**Salamander Grand Piano**（免費 SFZ，Yamaha C5）https://sfzinstruments.github.io/pianos/salamander/ ；MuseScore 內建 soundfont 即可播放【推論：常見用法】。
- 物理建模：**Pianoteq**（commercial 標竿）https://www.pianoteq.com ；學術：Physical Modeling of Piano Sound https://arxiv.org/abs/2409.03481。
- 神經合成：DDSP https://arxiv.org/abs/2001.04643 ；DDSP-Piano https://hal.science/hal-04073770v2/file/DDSP_Piano_JAES_final.pdf ；Piano-SSM（DAFx 2025，MIDI→raw audio）https://github.com/domdal/piano-ssm ；CPR（2026，piano MIDI-to-Music rendering）https://arxiv.org/abs/2609.18216。
- ⚠️ 前一版提到的「Wanassowski」物理建模：检索不到對應文獻/工具，无法確認（維持第一版結論）。

---

## F. 2024–2026 新趨勢（围绕「拿到譜」重组）

1. **開源端到端「song→playable piano sheet」出現**：oh-sheet（Basic Pitch + Demucs + 規則兩手編曲 + music21/LilyPond 雕刻，活跃开发）【文件明說：README】。
2. **商業服務把「編曲+難度分級+指法」商品化**：Klangio arrangement mode、Songscription（5 級難度、指法號）【文件明說：官網】。
3. **Symbolic arrangement/reduction 模型統一化**：NeurIPS 2025 統一框架（band/piano/drum arrangement 一套模型）；MidiBERT 半監督 reduction（2025-12）。
4. **鋼琴伴奏生成從 GAN/VAE 走向擴散與解耦规划**：D3PIA（離散擴散，2026）、Structure-Aware（style planning 與 realization 解耦，2026）。
5. **轉錄 SOTA 持續推進**：Transkun（2024，velocity+pedal）、2025 AMT Challenge（2026 結果發表）。
6. **分離走向 query-based / user-guided**：Banquet（ISMIR 2024）、GuideSep（ISMIR 2025）——對「指定要抽什麼乐器」的工具設計有直接帮助。
7. **難度可控簡化**进入研究（包容性教育场景，2511.16228）——與「可彈奏」目標最近的研究線之一。
8. 【推論】趨勢整體是「符號層（arrangement/reduction）模型進展快、音訊層（audio→arranged score）仍靠工程拼裝」；兩端接縫（多軌 MIDI→兩手譜的可彈性优化）是明显的研究空窗。

---

## 建議起點（围绕目標：拿到可彈奏鋼琴譜）

### 情境 A：輸入是「鋼琴獨奏錄音」，要譜
1. `pip install transkun` → `transkun input.wav out.mid`（注意 README 的 pedal extension 慣例警告）。
2. 把 MIDI 匯入 **MuseScore 4**（注意量化設定；【第三方聲稱】MIDI 匯入可能亂，需手修）→ 校譜 → 匯出 PDF。
3. 對照組：`pip install basic-pitch`（較快較糙）、ByteDance piano-transcription（pedal 強）。

### 情境 B：輸入是「任意歌曲」，要可彈鋼琴譜（最可能的场景）
1. **先試開源**：跑 oh-sheet（需要 Python 3.10+、ffmpeg、LilyPond；Windows 上 LilyPond 安裝需自行確認【推論：未實測 Windows 安裝路徑】）→ 直接拿 PDF/MusicXML。
2. **或試商業**：Klangio Piano2Notes / Transcription Studio、Songscription（有免費額度【推論：未驗證價格】）→ 選難度 → 匯出 MusicXML → MuseScore 校譜。
3. **自建工具**（研究/產品化）：`audio-separator`/`demucs`（分离，可選）→ `basic-pitch` 或 `transkun`（轉錄）→ `pretty_midi`+`music21`（量化/聲部/調性）→ MusicXML → `LilyPond` 或 MuseScore CLI 渲染。oh-sheet 的 `backend/services/`（arrange.py、humanize.py、engrave_local.py）可直接当参考實作读。

### 情境 C：研究「多樂器→可彈編曲」
- 讀：oh-sheet README（工程参考）→ AccoMontage2（2209.00353）→ NeurIPS 2025 統一編曲（2408.15176）→ MidiBERT reduction（2512.21324）→ 難度可控簡化（2511.16228）→ D3PIA（2602.03523）。
- 机会點【推論】：(1) 多軌 MIDI→兩手譜的「可彈性」优化（手跨度/聲部/指法約束）無公开基准；(2) 「音訊→arranged score」端到端資料集不存在；(3) 轉錄+編曲的接缝没有標準化評估。

### 論文閱讀清單（依情境）
- 轉錄：Transkun（2404.09466）、ByteDance pedals（2010.01815）、Basic Pitch（2203.09893）、MAESTRO（1810.12247）
- 分離（需要時）：HTDemucs（2211.08553）、BS-RoFormer（2309.02612）、Banquet（2406.18747）、MoisesDB（2307.15913）
- 編曲/reduction：AccoMontage2（2209.00353）、Style Prior Arrangement（2310.16334，NeurIPS 2024）、統一編曲（2408.15176，NeurIPS 2025）、MidiBERT reduction（2512.21324）、難度可控簡化（2511.16228）、D3PIA（2602.03523）
- 記譜/工具文件：music21 MIDI translate docs、MuseScore MIDI import handbook、oh-sheet README

### 查不到 / 无法確認（誠實回報，含第一版遗留）
- 「Wanassowski」鋼琴物理建模：检索無結果，无法確認（第一版已報，維持）。
- 「Separate What You Transcribe」論文：arXiv API 精確短語检索 `totalResults: 0`，web 检索無命中，无法確認存在。
- MuseScore 4「移除舊 MIDI import panel / <60% beat 重新猜」：來自第三方 blog（scorestarling.com），**未在 MuseScore 官方文件证实**，標為【第三方聲稱】。
- Latouche/Musigana/wondera 等小型服務：僅列存在性，品質与定价未驗證。
- oh-sheet 在 Windows 的安裝可行性（LilyPond/ffmpeg/Flutter）：未實測。
- Songscription/Klangio 免費額度与价格：未驗證。

---

## 參考資料（URL 清單）

**記譜／譜輸出（C 章）**
- MuseScore 4：https://musescore.org/en/4.0 ；MIDI import handbook：https://musescore.org/en/handbook/3/midi-import
- MuseScore MIDI 匯入問題（第三方）：https://scorestarling.com/blog/why-midi-imports-look-messy
- LilyPond：http://lilypond.org
- OSMD：https://github.com/OpenSheetMusicDisplay/opensheetmusicdisplay
- music21（MIDI translate docs）：https://music21.org/music21docs/moduleReference/moduleMidiTranslate.html ；repo：https://github.com/cuthbertLab/music21
- music21-rs：https://pypi.org/project/music21-rs/
- pretty_midi：https://github.com/craighm/pretty_midi
- partitura：https://pypi.org/project/partitura/
- scoreproof：https://pypi.org/project/scoreproof/
- mir_eval：https://github.com/mir_eval/mir_eval
- Klangio Transcription Studio：https://klang.io/transcription-studio ；Piano2Notes：https://klangio.com/piano2notes ；Arrangement update：https://klang.io/blog/arrangement-update ；MusicXML 說明：https://klang.io/help/d2n/download-formats
- Songscription：https://songscription.ai ；FAQ：https://songscription.ai/faq
- 其他 piano cover 服務（存在性）：https://latouchemusicale.com/en/tools/ai-piano-cover-maker ；https://musigana.com/piano ；https://wondera.ai/tools/en/piano-version-remake-tool
- OMR（图像→譜，区分用）：https://omr-research.net/2019/11/04/assessing-playscore ；https://playablenotes.com/best-sheet-music-scanners-for-piano

**編曲／Reduction（D 章）**
- oh-sheet（開源 song→piano sheet）：https://github.com/Oh-Sheet-Team/oh-sheet
- AccoMontage2：https://arxiv.org/abs/2209.00353
- Structured Multi-Track Accompaniment Arrangement（NeurIPS 2024）：https://arxiv.org/abs/2310.16334
- Unifying Symbolic Music Arrangement（NeurIPS 2025）：https://arxiv.org/abs/2408.15176
- BERT semi-supervised piano reduction：https://arxiv.org/abs/2512.21324
- Difficulty-controlled piano score simplification：https://arxiv.org/html/2511.16228v1
- Structure-Aware Piano Accompaniment：https://arxiv.org/abs/2602.15074
- D3PIA：https://arxiv.org/abs/2602.03523
- SMC17 譜→鋼琴編曲：http://smc2017.aalto.fi/media/materials/proceedings/SMC17_p35.pdf
- hear-say（音樂→piano MIDI/播放，開源）：https://github.com/Batuhanalperen/hear-say

**分離（A 章）**
- Demucs/HTDemucs：https://github.com/facebookresearch/demucs ；https://arxiv.org/abs/2211.08553
- BS-RoFormer：https://arxiv.org/abs/2309.02612 ；Mel-Band RoFormer：https://arxiv.org/abs/2310.01809
- Banquet：https://arxiv.org/abs/2406.18747 ；code：https://github.com/kwatcharasupat/query-bandit
- GuideSep：https://arxiv.org/abs/2507.01339
- MVSEP：https://mvsep.com/en/algorithms
- audio-separator：https://pypi.org/project/audio-separator/ ；UVR：https://github.com/Anjok07/ultimatevocalremovergui
- ZFTurbo MSST：https://github.com/ZFTurbo/Music-Source-Separation-Training ；pymss：https://github.com/pymss-project/pymss
- Slakh2100：https://slakh.com ；MoisesDB：https://arxiv.org/abs/2307.15913 ；MUSDB18：https://sigsep.github.io/datasets/musdb.html
- 7-stem 資料集：https://arxiv.org/abs/2510.07840
- 鋼琴協奏曲分離：https://computer.org/csdl/proceedings-article/cost/2024/803400a007/20l5tuj5hba
- MVSep Quality Checker（TISMIR 2026）：https://transactions.ismir.net/articles/10.5334/tismir.366 ；museval：https://github.com/sigsep/sigsep-mus-eval

**轉錄（B 章）**
- Transkun：https://github.com/Yujia-Yan/Transkun ；https://arxiv.org/abs/2404.09466
- Basic Pitch：https://github.com/spotify/basic-pitch ；https://arxiv.org/abs/2203.09893
- ByteDance piano transcription：https://arxiv.org/abs/2010.01815 ；https://github.com/bytedance/piano_transcription
- Onsets & Frames：https://arxiv.org/abs/1710.11153 ；MT3：https://arxiv.org/abs/2111.03017
- MAESTRO：https://arxiv.org/abs/1810.12247 ；https://magenta.withgoogle.com/maestro-wave2midi2wave
- 2025 AMT Challenge：https://arxiv.org/html/2603.27528v1
- Velocity 修正：https://arxiv.org/html/2508.07757v2

**再合成（E 章，降權重）**
- Salamander：https://sfzinstruments.github.io/pianos/salamander/
- Pianoteq：https://www.pianoteq.com
- DDSP：https://arxiv.org/abs/2001.04643 ；DDSP-Piano：https://hal.science/hal-04073770v2/file/DDSP_Piano_JAES_final.pdf
- Piano-SSM：https://github.com/domdal/piano-ssm ；CPR：https://arxiv.org/abs/2609.18216
- Physical Modeling of Piano Sound：https://arxiv.org/abs/2409.03481
