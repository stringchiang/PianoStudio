# Stage 1 評估回路研究報告：McGill Billboard、音訊來源與替代資料集

- **日期**：2026-12-22
- **範圍**：(Q1) McGill Billboard 標注資料集細節；(Q2) 評估用音訊來源盤點（只列選項與 trade-off，不代為決定）；(Q3) 替代／互補評估資料集（音檔可合法取得者）。
- **脈絡**：呼應 `research/accompaniment-chord-survey.md`（A.3 資料集表、H 節 Week 2–4 評估回路、里程碑「Billboard 2012 子集 MajMin ≥ 75%」）。本報告結論以本次實際查證為準；背景檔僅作脈絡。
- **標記 convention**：【來源明說】＝文件／頁面原文可查；【實測】＝本次實際存取、下載或計算驗證；【推論】＝由事實合理推導；【待查】＝無法在本次環境確認。
- **環境限制**：`music-ir.org` 與 `ddmal.music.mcgill.ca` 直接存取失敗（前者 transport error、後者 404），改以 futuremirex.com 鏡像、Wayback Machine 與 `ddmal.ca` 現行頁面取得全文（皆已標註）。所有引用 URL 之存取狀態見附錄 A。

---

## 0. 摘要與需決定事項

**摘要（3 行）**

1. McGill Billboard 2.0 標注為 **CC0**、所有標注下載入口實測可用（890 slots／740 首不同歌曲）；**MIREX Billboard2012＝188 首（public，曲目清單已自 ace-results 重建並存檔）、Billboard2013＝161 首（held-out，音檔與 GT never released）**——本地只能重現 B2012，且音檔必須自行取得。
2. 音訊是最大瓶頸：作者群當年對 2000 個 chart slots 也只取得 **68%（1365 個）的音訊**【來源明說】；index 無 album／版本欄位；MIREX 2017 評估音檔與標注參考錄音有 **99/188 首長度漂移（全部較短）**【實測】→ 本報告 §2.8 給出「長度＋A4 指紋＋bothchroma NNLS chroma」五步版本驗證法。
3. 替代方案中 **RWC-Pop（100 首）是唯一「音檔＋GT 皆合法公開」的選項**：2026 年 RWC 以 **CC BY-NC 4.0** 重新釋出（Zenodo，master 級音訊），GT 在 mirex-evaluation repo，且 **N001-M01-T01 ↔ RWC_P001 對應已實測逐值吻合**——建議作為第一條端到端評估回路；Isophonics／JSIR／JAAH／POP909 各有定位（§3）。

**需使用者決定的問題**（詳見 §5）：音訊取得路線、專案授權性質（是否為商業）、評估集建置順序、B2012 全量 vs 高信心子集、power chord 歧義類計分方式、B2013 接受「僅文獻對比」、Isophonics 是否納入。

---

## 1. Q1 — McGill Billboard 資料集：取得、格式、品質、分割

### 1.1 授權與引用

- **CC0（public domain）**。官方頁原文：「we have made them available legally under a **CC0 license**, but we ask that users follow scholarly norms in any public-facing work … by citing the following ISMIR paper」【來源明說＋實測：ddmal.ca 現行頁 200】。
- 引用要求（二擇一）【來源明說】：
  1. Burgoyne, Wild & Fujinaga, "An Expert Ground-Truth Set for Audio Chord Recognition and Music Analysis," ISMIR 2011, pp. 633–638；或
  2. Burgoyne, "Stochastic Processes and Database-Driven Musicology," PhD diss., McGill University, 2012。
- 標注與 SALAMI 計劃的結構標注獨立（「we gathered (and funded) the chord annotations independently from the SALAMI project, hence the distinct citation」）【來源明說】。
- `mirdata` 的 billboard loader 原始碼同為 CC0（LICENSE_INFO），並內含 REMOTES 下載 URL 與 checksum【實測：github.com/mir-dataset-loaders/mirdata 200】。
- **音訊因 copyright 不隨附**：官方頁原文「Although we cannot distribute the original audio due to copyright, we have two feature sets available」【來源明說】。

### 1.2 下載入口（全部實測）

官方現行頁：**https://ddmal.ca/research/The_McGill_Billboard_Project_(Chord_Analysis_Dataset)/**（200【實測】）。舊址 `ddmal.music.mcgill.ca/...` 直接存取 404【實測】；Wayback  captures 仍可用（`web.archive.org/web/20250122221546/https://ddmal.music.mcgill.ca/...`，本 session 稍早驗證）。

| 檔案 | URL（Dropbox，?dl=1） | 狀態 |
|---|---|---|
| `billboard-2.0-index.csv`（61,542 B） | `https://www.dropbox.com/s/o0olz0uwl9z9stb/billboard-2.0-index.csv?dl=1` | 200，已下載【實測】 |
| `billboard-2.0-salami_chords.tar.gz`（340,263 B） | `https://www.dropbox.com/s/2lvny9ves8kns4o/billboard-2.0-salami_chords.tar.gz?dl=1` | 200，已下載解開【實測】 |
| `billboard-2.0.1-lab.tar.gz`（1,037,052 B） | `https://www.dropbox.com/s/t390alzrkx0c9yt/billboard-2.0.1-lab.tar.gz?dl=1` | 200，已解開【實測】 |
| `billboard-2.0.1-mirex.tar.gz`（1,297,692 B） | `https://www.dropbox.com/s/fg8lvy79o7etiyc/billboard-2.0.1-mirex.tar.gz?dl=1` | 200，已解開【實測】 |
| `billboard-2.0-chordino.tar.gz`（263,367,464 B） | `https://www.dropbox.com/s/e9dm23vbawg9dsw/billboard-2.0-chordino.tar.gz?dl=1` | 200，已下載解開【實測】 |
| `billboard-2.0-echonest.tar.gz` | 官方頁列出（.xz/.bz2/.gz） | 【來源明說；本環境未個別開啟】 |
| mirdata 用 index JSON | `https://zenodo.org/records/24325468/files/billboard_index_2.0.json?download=1` | 200【實測，稍早】 |

- 各 tar 內容歸屬【實測：tar -tzf】：lab tar → 每曲 `full.lab`；mirex tar → `majmin.lab`／`majmin7.lab`／`majmininv.lab`／`majmin7inv.lab`；chordino tar → `bothchroma.csv`＋`tuning.csv`；salami tar → `salami_chords.txt`。全部解進同一 `McGill-Billboard/<id>/` 目錄（官方頁明說此設計【來源明說】）。
- 論文全文：ISMIR 2011（頁面參考列 `http://ismir2011.ismir.net/papers/OS8-1.pdf`；本 session 已取得全文分析，存於 `C:\Temp\opencode\burgoyne2011.txt`）。

### 1.3 規模、取樣與版本史

- **index：1300 筆**（id 1–1300）；**890 筆有標注**（740 首不同歌曲）；410 筆只有 `id, chart_date, target_rank` 三欄（官方頁明說：無法取得音訊或標注的 entry 仍以這三欄存在於 index）【實測＋來源明說】。
- 取樣設計（ISMIR 2011 論文 §2）【來源明說】：Billboard Hot 100（1958-08-04 首榜～1991）；3 個 era（pre-1970s／1970s／post-1970s）× 5 個 rank quintile（1–20, 21–40, …, 81–100）；每個 era-quintile 隨機取固定比例 p 個 slots。每個 selected slot 的取得鏈：(a) 嘗試取得 target slot 的 single → (b) 失敗則coin flip 取 ±1 rank → (c) 取另一首 → (d) 再失敗 coin flip ±2 ranks → (e) 另一首 → (f) 記為 missing。**所以標注對應的是「當年榜上該位置的特定錄音」**——這正是 Q2 版本對應問題的根源。
- 取得率（論文 §2.2）【來源明說】：「from a sample of **2000 slots**, we were able to acquire audio for **1365 slots (68 percent)**：424/683 pre-1970s、505/664 1970s、436/653 post-1970s」。1100 首不同 singles、533 位藝人；869 首出現 1 次、202 首 2 次、24 首 3 次、5 首 4 次（取樣以 slot 為單位→流行歌有重覆與能見度偏差；官方頁警告「Training algorithms that assume i.i.d. data should **retain the duplicates**」【來源明說】）。
- 官方頁「remaining 700 entries」之謎【實測解開】：頁面說「We will release annotations for the remaining 700 entries progressively … to ensure that there are unseen data available for evaluating algorithms at MIREX」。700 = 2000（計劃 slots）− 1300（已 indexing）；其中 id ≥1301 的 161 首即 MIREX 2013 held-out（§1.7）。【推論：編號連貫，但「剩餘 700 中哪些永不釋出」無明文】
- **2.0 版警告**【來源明說】：「a small number of entries refer to a different song in version 2.0 than they did in 1.x releases. We recommend all users **replace any previous editions** … with version 2.0.」→ 一律用 2.0/2.0.1，不要混 1.x。
- 2011 論文當時的統計（pre-2.0，僅供對照）【來源明說】：414,059 labeled beats、638 distinct chords、99 chord classes；每曲平均 11.8 個 unique chords（最少 1、最多 84）；1970 後期harmonic variety 最高。

### 1.4 檔案格式（每曲目錄，實測 890 目錄）

每曲 `McGill-Billboard/<id>/` 含【實測】：

| 檔案 | 內容 | 備註 |
|---|---|---|
| `salami_chords.txt` | 完整標注（和弦＋結構＋器樂＋timing） | 見下 |
| `full.lab` | HTK 風格 `start\tend\tchord`（全詞彙） | 976 unique labels |
| `majmin.lab`／`majmin7.lab`／`majmininv.lab`／`majmin7inv.lab` | MIREX 詞彙映射版（ddmal 頁明說對應「vocabularies used for evaluating chord estimation in **MIREX 2013**」） | 【來源明說】 |
| `bothchroma.csv` | NNLS chroma（Chordino VAMP plugin 輸出） | 見下 |
| `tuning.csv` | 調音估計 | 見下 |

**salami_chords.txt**【實測＋來源明說】：

- 標頭：`# title:`／`# artist:`／`# metre:`／`# tonic:`（tonic＝起始調主音級；無明顯調時為 `?`；內文亦可出現 metre/tonic 變換註記）。
- 內文：一行＝一個樂句或同層級音響元素；行首為浮點秒Timestamp＋tab。特殊行：開頭/結尾 `silence`、全曲結束 `end`（實測：`silence` 行 1,732、`end` 行 890）。
- 高層結構：大寫字母（相同字母＝相似段落；`Z`＝非音樂段落如噪音、言語【來源明說】）；一般文字如 `verse`／`chorus`／`bridge`。
- 和弦：Harte et al. (2005) ISMIR 記譜法，小节以 `|` 分隔；`xN`＝重复 N 次（實測 361 處）；`->`＝elided hint【來源明說】；重复和弦以 `.` 記譜。
- **捷記法增補**【來源明說】：`1`＝unharmonised bass notes（無和弦之上只有低音；full.lab 中實測為 `X:1/1` 形式，2,319 events）、`5`＝power chords、`sus2/maj11/11/min11/maj13/13/min13`。
- 兩個非和弦符號【來源明說＋實測】：`*`＝「too musically elaborate to merit beat-level chord annotations」的整小節填充（實測：30 處、26 曲；**這 26 曲恰好就是 full.lab 中 X 標籤出現的 26 曲——集合完全相同**，即 `*` → X）；`&pause`＝小節內短暫pause（實測：115 處、78 曲）。
- 器樂突出標記：`(`…`)` 包圍【來源明說】。
- 和弦簡化至 **beat level**【來源明說】。

**LAB 檔與 timing 警告**【來源明說，重要】：「only the **first chord of each phrase was time-aligned by a human**. The timings for all other chords are **linearly interpolated** assuming a constant tempo for each phrase.」→ 小節內和弦邊界是插值出來的，評估時邊界誤差為預期行為；官方聲稱此假設穩健（<1% 的 tatums 偏離所屬歌曲平均 tempo 超過 ±10%）。

**bothchroma.csv**【實測】：26 欄＝`filename`（僅首行 `"/tmp/audio.wav"`）＋`time`（秒）＋**24 維 NNLS chroma**；影格間距 0.04644 s（≈21.53 Hz）；**890/890 曲全覆盖**；末格時間與 `tuning.csv` 長度在 ±1 s 內者 **890/890** → 確認是在「標注參考錄音」上計算的特徵。官方參數：Chordino 預設值＋rolloff 1%（pop 建議值）【來源明說】。數值未歸一化（觀測range 0～~1.5+）。

**tuning.csv**【實測】：5 欄＝音檔路徑、起點(0)、**錄音總時長（秒）**、A4 頻率（小數點為逗號，如 `445,027`）、A4 顯示字串。890 曲 A4 分佈：**427.5–452.9 Hz、中位 440.375、僅 163 曲（18.3%）在 440±0.5 內**；<435 者 61 曲、>445 者 81 曲。→ 老錄音的 A4 偏離是常態，可用作版本指紋（§2.8）。

### 1.5 和弦詞彙實測統計（890 檔全掃）

| 檔案 | events | unique labels | N（無和弦） | X（不可映射） | 備註 |
|---|---|---|---|---|---|
| `full.lab` | 124,895 | 976 | 4,793 (3.84%) | 124（＝`*` 標記，26 曲） | 全詞彙 |
| `majmin.lab` | 124,895 | 38 | 4,793 | **10,206 (8.17%)** | 七和弦等含三和弦者被映射為 maj/min |
| `majmin7.lab` | 124,895 | 85 | 4,793 | 10,206 | |
| `majmininv.lab` | 124,895 | 91 | 4,793 | 10,206 | slash 53 labels／6,435 events |
| `majmin7inv.lab` | 124,895 | 214 | 4,793 | 10,206 | slash 129 labels／6,758 events |

- **四個 MIREX 詞彙檔的 X 完全相同（10,206）**【實測】：X＝任何詞彙都無法表示的和弦＝無三和弦也無七和弦者。組成【實測，approx】：power chord `:5` 2,829＋`:5/…` 77、root-only `:1/1` 2,319、sus 3,964、dim 206、aug 198、其他非三和弦延伸 ≈613。
- `full.lab` 品質分佈（非轉位形；轉位計入 slash）【實測】：maj 47.27%、min 10.95%、dom7 8.79%、min7 7.01%、slash 10.62%、sus 3.17%、`:5` 2.27%、`(9)` 1.55%、`:1/1` 1.86%、dim 0.16%、aug 0.16%。
- **與 MIREX 2026 wiki 頻率表交叉驗證一致**【實測對照來源明說】：wiki 表 maj 52%／min 13%／7 10%／min7 8%／maj7 3%／**5 2%／1 2%**／maj(9) 1%／…，且「augmented and diminished triads account for 0.2 percent or less each」——我的 dim 0.16%、aug 0.16% 吻合；power chord 2.27%≈2%、root-only 1.86%≈2% 吻合（wiki 表含轉位形，故我的非轉位數字略低）。
- **對 power chord 需求的含義**【實測＋推論】：標準 MIREX maj-min 計分下，`:5`／`:1/1`／sus／dim／aug 全部落入 X＝**被排除計分**——里程碑指標完全測不到「裸五度歧義」。MIREX 2026 wiki 自己說「In future years … we might consider introducing **vocabularies including power chords**」【來源明說】。自訂 audIt 見 §4.2。

### 1.6 標注品質與工作流程

- **17 位受過訓練的爵士音樂人**完成試音後聘用（論文：「completed the audition and 17 were ultimately hired」）【來源明說】。
- **Double-keying**：每曲两位標注者獨立轉寫；再由**第三人 meta-annotator** 合併兩版本成 master transcription，之後做 time-align＋結構（verse/chorus）＋functional＋器樂標注【來源明說】。
- 成本與工時【來源明說】：「it cost **more than $20 per song** to arrive at this final file」；每曲轉寫中位 **12 分鐘**（多數 8–18 分鐘，最難超過 1 小時）；標注者一天無法超過一打曲目（注意力負荷）。
- **無正式 verified/unverified 分級**【實測：官方頁與論文皆無此機制】；品質保證＝上述流程＋2.0 版 corrections。對照：Isophonics 才有 confidence 分級（§3.1）。
- Isophonics 的品質 caveat 值得引用來設定期望【來源明說】：「please be aware that it will **never be exactly "correct"** … music is always ambiguous, and different people will hear different things … a label can only reflect the perceived truth of a person or a group of people」。
- 標注主觀性之學術對照：ChoCo 文獻 [5]（Koops et al. 2019, *Annotator subjectivity in harmony annotations of popular music*）即針對此語料【來源明說：ChoCo README】。

### 1.7 MIREX 分割：Billboard2012／2013 與版本漂移

- **Billboard 2012＝public 部分，188 首**。2026 wiki 列為「Other Collections」（可用於開發，但須在 extended abstract 揭露）【來源明說：futuremirex 鏡像 200】。ddmal 頁明說 index 的「additional 300 entries (id 1001–1300)」就是「used to evaluate audio chord estimation for MIREX 2012」【來源明說】。
- **曲目清單可重建**【實測——本報告的重要產出】：ace-results repo 的 `2017/Billboard2012/ResultsMirexMajMin/CM2.csv`（及同層其他系統檔）含每曲 `File`（McGill id）＋`Duration (s)`。解析得 **188 個 id（1002–1300），全部存在於公開 index 且全部有標注**；已存檔為 `research/billboard2012-tracklist.csv`（含 chart_date／title／artist／ranks／MIREX2017 時長／與 McGill 標注時長差／A4）。
- **Billboard 2013＝held-out，161 首**。id 範圍 **1301–1525，全部不在公開 index（1–1300）**【實測】。2026 wiki：「Participants are **not allowed** to use any split of the following datasets for training, validation, model selection, …: **Billboard 2013**」【來源明說】。2026 results 頁：「Billboard 2013: The **held-out** portion of the McGill Billboard dataset (**161 songs**)」【來源明說】。
- **B2013 音檔 never released**：MIREX 2013 wiki（Wayback 20240725133028）原文【來源明說】：「Submissions may train on all of the songs that have been publicly released so far: **the MIREX servers have access to the ground-truth annotations and the original audio**. Whether trained or not, all submissions will be tested against a fresh set of **200 songs that have never been released publicly**.」（注意：2013 頁說 200 首、2026 頁說 161 首——【待查】以 161 為準，200 可能是當年起始規模。）2026 年 MIREX 以 docker 提交、主辦端執行→音檔留在主辦端。SLASH/MuQ-BTC 的 2026 系統論文亦稱「Billboard recordings were limited to public identifiers up to 1300: none of the 161 protected Billboard 2013…」「Raw audio is not redistributed, for copyright reasons」【搜尋摘要；全文未開啟，標記為間接佐證】。
- 舊官方音訊下載點 `http://billboard.music.mcgill.ca`（2013/2026 wiki 引用）：**DNS 已死、無 Wayback snapshot**【實測】。→ MIREX 時期音檔無公開取得管道。
- **版本漂移實測**【實測】：MIREX 2017 results CSV 的 `Duration` vs McGill `tuning.csv` 標注錄音時長（B2012 全 188 首）：**99 首較短（>1 s）、89 首相符（±1 s）、0 首較長**；中位差 −2.0 s、最小 −243.51 s。→ MIREX 當年的評估音檔與標注參考錄音存在系統性的「same-or-shorter」差異（edited/trimmed 版本或不同錄音）【推論】。含義：(1) 版本漂移真實且常見（53%）；(2) 標注錄音可能是較長的完整版；(3) 自行收集音檔時，「候選比標注短」是常見案例，需決策處理方式（§2.8）。
- B2012 子集統計【實測】：chart_date 1958-08-18～1991-11-16；年代分佈 1950s:6／1960s:63／1970s:63／1980s:47／1990s:9；A4 中位 440.336（37/188 在 440±0.5）；標注時長中位 201.4 s（115.6–526.8 s）。

### 1.8 MIREX 評估方法學與分數校準

**方法學**（2026 wiki，futuremirex 鏡像全文已取得）【來源明說】：

- GT 格式：`start end chord`（空白分隔，秒，Harte 記譜；`C`＝`C:maj`＝`C:(1,3,5)`）。音檔格式：44.1 kHz 16-bit mono WAV。
- **CSR（chord symbol recall）→ WCSR**（按曲長加權）；精確版以連续重疊時長計算（Harte 2010 §8.1.2）。
- **五個詞彙映射**：(1) root only；(2) maj-min `{N, maj, min}`；(3) sevenths `{N, maj, min, maj7, min7, 7}`；(4) maj-min+inversions；(5) sevenths+inversions。映射規則＝「output 的 interval 集合必須是 input 的最大子集」（例：`G:7(#9)`→`G:maj`（maj-min 時）、→`G:7`（sevenths 時））。**無法表示的和弦：在 GT 中→排除計分；在預測中→算 mismatch**。
- 分段指標：directional Hamming distance（兩方向）→ MeanSeg／UnderSeg／OverSeg；Q = 1 − max(方向Hamming)/總時長。
- 評估程式：`ismir-mirex/mirex-evaluation`（官方 suite，200【實測】）；Python 對應 `mir_eval`（docs 200【實測】）；legacy C++ `MTG/MusOOEvaluator`（200【實測】，JAAH 用其 fork 實作 Jazz5Functions）；方法學源頭「Utrecht Agreement」（Mauch 2010；鏡像 200【實測】）。
- 提交：docker 建議、≤5 GB、推論期無網路、RTX 3090、時限≤測試集總時長×5；sample project：`github.com/futuremirex/audio_chord_estimation_sample_project`【來源明說；未開啟】。

**MIREX 2026 分數（校準用，鏡像頁 2026-12-22 snapshot）**【來源明說】：

| 測試集 | 性質 | Chordino (NNLS baseline) | ChordFormer | SLASH | MuQ-BTC |
|---|---|---|---|---|---|
| Billboard2013 (161) | **held-out，禁訓練** | 71.06 / **67.18** / 48.88 | 81.11 / **80.01** / 69.02 | **82.02 / 80.37** / 62.92 | 78.02 / 74.65 / 62.43 |
| Billboard2012 (188) | additional（可訓練須揭露） | 74.04 / **72.11** / 55.24 | 86.29 / 85.91* / 78.50 | 84.54 / 83.86* / 68.86 | 81.86 / **79.81** / 67.42 |
| RWC-Popular (100) | additional | **78.97 / 77.78** / 63.15 | 89.05 / 87.70* / 75.80 | 89.66 / 89.02* / 71.56 | 88.81 / 86.65* / 75.74 |
| JSIR (267, 爵士) | **held-out，禁訓練** | 38.39 / 32.88 / 17.09 | **55.89 / 52.10** / 39.61 | 47.63 / 41.81 / 25.98 | 54.03 / 47.92 / 35.23 |
| JAAH (113, 爵士) | additional | 45.35 / 41.70 / 23.93 | **60.39 / 59.47** / 46.10 | 53.97 / 51.61* / 36.29 | 58.63 / 55.74 / 43.26 |

（欄序 Root / MajMin / Sevenths；`*`＝在該集訓練過：SLASH 用 public McGill、ChordFormer 用 Humphrey & Bello 1,217 首合集（含 public McGill＋RWC Popular）、MuQ-BTC 用 RWC-Pop 80% fold＋SheetSage-Chord。）

**對里程碑的含義**【推論】：「B2012 MajMin ≥ 75%」＝高於 NNLS chroma baseline（72.11）約 +2.9 pp、遠低於受過訓練的 SOTA（80–86%）。注意：MIREX 分數用的是**他們自己的音檔**（99/188 與標注錄音有漂移）；你在自行收集並驗證過的音檔上的分數與 MIREX 表不會完全可比——里程碑定義時應註明「音檔＝通過 §2.8 驗證之版本」。爵士集分數驟降（JSIR MajMin 52.10）印證 survey 的「風格外推風險」【來源明說＋survey 脈絡】。

### 1.9 評估工具（本地回路）

- **mir_eval**（Python）：`mir_eval.chord` 提供 chord label 比較、五詞彙對應、segmentation metrics——本地重現 MIREX 計分的標準選擇。docs：`https://craffel.github.io/mir_eval/#module-mir_eval.chord`（200【實測】）。
- **ismir-mirex/mirex-evaluation**（200【實測】）：官方 standardized suite；`MIREX-public-datasets/audio-chord-estimation/Ground-Truth/` 內含 **RWC-Popular 100 個 .lab**（實測 tree）；**無 Billboard GT**（B2012 GT 即 McGill 公開標注，自行下載；B2013 GT 不公開）；**無 JSIR GT**（見 §3.5 不一致說明）。
- **MusOOEvaluator**（C++，`github.com/MTG/MusOOEvaluator` 200【實測】）：Isophonics/Mauch 時期 legacy 工具；JAAH fork 含 Jazz5Functions 比較。
- 解析工具：`billboard-parser`（Haskell，de Haas & Burgoyne 2012；ddmal 頁列出【來源明說；未開啟】）。

---

## 2. Q2 — 音訊來源盤點（選項與 trade-off；不代為決定）

### 2.0 問題難度（實測數據）

1. **無官方音檔**（copyright；§1.1）。舊下載點已死（§1.7）。
2. **index 無版本資訊**：欄位僅 `id, chart_date, target_rank, actual_rank, title, artist, peak_rank, weeks_on_chart`【實測】——無 album、無 mix/edit 註記、無 ISRC、無時長。
3. **標注對應「特定錄音」**：取樣演算法的目標是「當年榜上該 slot 的 single」（§1.3），可能是 single、album 版或編曲較長版；MIREX 2017 音檔 99/188 較標注錄音短（§1.7）→ **即使拿到「同一首歌」，也常是不同版本**。
4. **作者自己只取得 68% 的音訊**（2000 slots→1365）【來源明說】——連專業團隊都常找不到；1958–1991 年美國榜曲的數位取得難度由此可推。
5. 指紋素材齊全：每曲有 `tuning.csv`（標注錄音時長＋A4）與 `bothchroma.csv`（參考錄音 NNLS chroma）→ 可客觀驗證（§2.8），對「音痴、靠數據」的工作流友好【推論】。

### 2.1 選項 A：自購 DRM-free 數位（Bandcamp／Qobuz／7digital／iTunes Store／Amazon）

- **合法性**：購買＝授權複本，私人研究使用一般可接受；不可再散布【推論——管轄區細節自負】。
- **版本對應性**：弱。需自行由 title+artist 搜尋、以時長比對篩選；1958–1991 老歌在 Bandcamp（indie 為主）覆盖差，Qobuz／7digital／iTunes 對主要廠牌老目錄覆盖較廣【推論】。remaster 與原版可能存在類比母帶差異（影响 A4/音質指紋）。
- **實作步驟**：由 `research/billboard2012-tracklist.csv` 逐曲搜尋→選時長最接近 `mcgill_annotated_duration_s` 者→購買→轉 44.1 kHz mono WAV→跑 §2.8 驗證→以 `{id}.wav` 命名並建立驗證 log。
- **風險**：成本（188 首×約 $1–1.5≈$200–300【推論估算】）；部分曲目無數位發行；「買到的版本是否為標注版本」仍需驗證；iTunes 2009 後無 DRM（AAC）【推論】。

### 2.2 選項 B：串流平台離線下載（Spotify／Apple Music／YouTube Music）

- **合法性**：服務條款僅授予 app 內播放；離線檔為 DRM 加密、移出 app 即失效；規避 DRM／外部擷取違反 ToS【來源明說：YouTube ToS 200、Spotify ToS 200（已存取；條文細節未逐條摘錄）】。Apple Media Services 條款頁 URL 本次組測得 404，【待查】。
- **版本對應性**：同 A（且「串流版」常是 edited/playlist 版本，不可控）。
- **風險**：帳號風險；DRM 技術壁壘；研究倫理／合法性最弱的一條路【推論】。**不建議，除非其他路全部失敗且僅供個人測試。**

### 2.3 選項 C：YouTube 擷取（yt-dlp）

- **合法性**：YouTube ToS 禁止未經授權下載【來源明說：ToS 頁 200（已存取）】；重製行為之 copyright 歸屬因管轄而異，私人研究屬灰色地帶【推論】。工具本身：`github.com/yt-dlp/yt-dlp`（200【實測】）。
- **版本對應性**：**覆盖可能是所有非法以外選項中最好的**——官方 audio upload／VEVO 存量大；但一首歌常有多個版本（original single、album version、live、remaster、lyric video），需以時長＋A4 指紋篩選。
- **實作步驟**：yt-dlp 搜尋 `artist title official audio`→優先官方頻道→以 `mcgill_annotated_duration_s ±10 s` 過濾→下載（m4a/opus）→轉 WAV→§2.8 驗證。
- **風險**：ToS/copyright（同 B）；音質有損（源多為有損編碼）；影片下架導致 ID 失效；版本選擇需人工／規則判斷。

### 2.4 選項 D：自有 CD 轉 rip

- **合法性**：轉 rip 已擁有之 CD 供個人使用——備份/format-shifting 合法性因管轄區而異【推論】；**版本控制最強**（disc/catalog 號可核對）。
- **版本對應性**：若擁有正確版本則最佳；但 1958–1991 美國 singles/ compilations 的取得成本與稀有度高【推論】。
- **風險**：人力／時間；硬體；無法覆盖未擁有之曲目。

### 2.5 選項 E：Internet Archive

- **實測**【實測】：以 B2012 兩首樣本（Wild Cherry "Play That Funky Music"、Righteous Brothers "Unchained Melody"）下 `archive.org/advancedsearch.php` 查詢→回傳皆不相關項目→**對榜上流行曲覆盖差**。
- **合法性**：混合（部分 item 為授權/公開 domain、部分為_loan、部分已被 takedown）；需逐 item 檢查 license metadata【推論】。
- **風險**：覆盖、合法性不一致、版本不可控。**作為補充管道，不作主力。**

### 2.6 選項 F：向作者／MIREX 主辦索取

- McGill：官方頁給出聯絡邮箱（Ashley Burgoyne）【來源明說】；但作者群本身也無法散布音檔（copyright，§1.1），且當年只取得 68%。→ **標注可請求訂正，音檔不可得。**
- MIREX：B2013 音檔＋GT 在主辦端（2013 wiki 原文，§1.7）；2026 起以 docker 提交、主辦端執行→**唯一「合法取得 B2013 官方分數」的路＝提交 MIREX**，而非取得音檔。
- **結論**【推論】：此選項不解決本地音訊缺口；但「請求標注訂正」對驗證失敗的曲目可能有用（官方頁明說欢迎 bugs 回報）。

### 2.7 選項 G：MIDI／合成音訊（POP909 等）

- **合法性**：完全乾淨（POP909 MIT，§3.6）。
- **對應性**：與 Billboard 錄音無關；鋼琴編曲≠全混音，分數不可transfer【推論】。
- **用途**：**僅限 pipeline smoke test**（I/O 格式、metric 計算、Viterbi 平滑、beat snapping 的正確性驗證），不可作為里程碑聲稱的依據。

### 2.8 版本對應驗證方法學（核心技術產出）

目標：判斷自行收集的候選音檔 `D` 是否為「標注者當年聽的那個錄音」（＝`tuning.csv`/`bothchroma.csv` 所描述的錄音）。五步，全部可自動化（對音痴工作流友善）【實測素材＋推論方法】：

| 步驟 | 方法 | 通過條件（建議【推論】） | 依據 |
|---|---|---|---|
| 0. 準備 | 由 `research/billboard2012-tracklist.csv` 取 `mcgill_annotated_duration_s`、`a4_hz` | — | §1.7 產出 |
| 1. 時長 | `|dur(D) − tuning 時長|` | ≤±1 s 严格；≤±2 s 宽松 | tuning 時長＝標注錄音長度（890/890 與 bothchroma 末格吻合）【實測】 |
| 2. A4 指紋 | 估計 D 的 A4（如持續音頻譜峰／逐格 tuning 估計中位數），與 `tuning.csv` A4 比 | ≤±1.5 Hz | 890 曲 A4 427.5–452.9、僅 18% 在 440±0.5→強判別力【實測分佈；「類比母帶或轉速差異」為推論】 |
| 3. chroma 對齊 | 對 D 跑**同一** NNLS chroma 萃取（Chordino VAMP 預設＋rolloff 1%，或 librosa chroma+NNLS 近似），與 `bothchroma.csv` 逐格比：最優時間平移下的平均 cosine correlation | 同錄音→高相關（≥0.9【推論阈值】）；不同版本→即使最佳平移也明显下降 | bothchroma＝參考錄音特徵【實測】；阈值需先以已知同版本樣本校準【推論】 |
| 4. 和弦一致性 | 對 D 跑自己的系統→與 `majmin.lab` 計分；或僅做 GT-to-GT 的 onset 對齊檢查 | 同錄音→分數落在_expected range（如 Chordino baseline ±數 pp）；不同版本→timing 錯開導致驟降 | §1.8 分數表可作 range【推論】 |
| 5. 記錄 | 將五步結果回寫 `billboard2012-tracklist.csv`（新欄 `verified/duration_ok/a4_ok/corr/score`） | — | 可重現性 |

**已知限制與對策**【實測＋推論】：

- **99/188 首 MIREX 音檔比標注短**→存在大量「edit 版」；若候選 D 比標注短且 chroma 相關高（前半曲吻合）→是「同一錄音的較短剪輯」：可選 (a) 排除該曲、(b) 只在重疊區間計分（custom）、(c) 接受邊界 penalty。**此為需要決策的計分政策**（§5-Q4）。
- 89/188 首「MIREX 音檔時長＝標注時長」→這些曲的標注錄音具有「標準長度」，候选較易吻合【推論：可作第一批次，非保證】。
- remaster 會同時改變 A4 與頻譜→步驟 2/3 失败但步驟 1 通過時，可能是「同一錄音的 remaster」：值得手動复核而非直接丢弃【推論】。
- `bothchroma` 的 24 維 chroma 無歸一化、含 excitation 量級→比相關時建议每曲標準化【推論】。

### 2.9 風險總表

| 選項 | 合法性 | 覆盖（1958–1991 美榜） | 版本可控 | 成本 | 主要風險 |
|---|---|---|---|---|---|
| A 自購 DRM-free | 高（個人使用） | 中（老目錄不全） | 中 | ~$200–300/188首【推論】 | 買到的非標注版本 |
| B 串流離線 | **低（ToS/DRM）** | 高 | 低 | 低 | 帳號/法律；技術壁壘 |
| C YouTube rip | **低-中（灰色）** | **高** | 中（多版本需篩） | 低 | ToS/copyright；音質；下架 |
| D 自有 CD | 中-高（個人備份灰色） | 低（取用既有） | **高** | 既有 | 覆盖；人力 |
| E Internet Archive | 混合 | **低（實測）** | 低 | 低 | takedown；版本不可控 |
| F 索取 | 高 | —（音檔不可得） | — | — | 不解決音訊缺口 |
| G MIDI 合成 | **高** | n/a（非目標錄音） | n/a | 低 | 分數不可外推 |

---

## 3. Q3 — 替代／互補評估資料集

### 3.1 Isophonics（Beatles／Queen／Carole King／Zweieck／Michael Jackson）

- **内容**：和弦、onset、結構標注（LAB／JAMS／RDF）；**音檔不隨附**——頁面原文「Provided you have **the original audio file**, the RDF file can be directly opened in Sonic Visualiser」【來源明說＋實測】。
- **下載**：`https://isophonics.net/content/reference-annotations.html`（200【實測】）；各_collection 頁：`reference-annotations-beatles.html`（200【實測】，annotations **v1.2**，含單曲 tar.gz）、`-queen.html`、`-carole-king.html`、`-zweieck.html`、**`-michael-jackson.html`**（新發現；survey 未列）【實測：連結存在於主頁；子頁未逐頁開啟】。Beatles tar：`https://isophonics.net/files/annotations/The%20Beatles%20Annotations.tar.gz`（200【實測，稍早】）。
- **授權**：原始站頁面**未見授權聲明**【實測】；survey 載「ChoCo 聯絡作者後以 CC BY 4.0 釋出」【來源明說：survey】；ChoCo 例外清單（§3.2）不含 Isophonics→經 ChoCo 為 **CC BY 4.0**【實測：ChoCo README】。
- **confidence 分級**（唯一有分級的語料）【來源明說＋實測】：Beatles＝use with confidence；Queen／Zweieck＝use with moderate confidence；Carole King＝use with care。**CD 版本號列表**（版本對應性的關鍵優勢）：Carole King *Tapestry*, Ode, 4931802003；Queen *Greatest Hits I*, Parlophone, 0777 7 8950424；*GH II*, CDP 7979712；*GH III*…；Beatles 12 張專輯 CDP 碼（稍早驗證）。→ **照 CD 號找音檔，版本對應性遠優于 Billboard**【推論】。
- **規模**：ChoCo 表列 300 首（pop, rock）【來源明說】；survey 載 Beatles 171、Queen 20、Carole King 7、Zweieck 18 等。
- **MIREX 角色**：2013 wiki「used for Audio Chord Estimation in MIREX for many years」；2026 wiki 仍列為 Other Collections【來源明說】。
- **trade-off**：音質/標注品質高＋版本有據，但**音檔仍需自取**（Beatles/Queen 目錄在合法通路難取得；Beatles 數位的合法取得是已知難題【推論】）；規模小。

### 3.2 ChoCo（Chord Corpus）

- **規模**：20,080 個 JAMS＝**2,283 audio＋17,803 symbolic**；另有 554 structural＋286 beat 標注；audio 平均時長 191.29±85.04 s【來源明說：README 200/已取全文】。
- **子集**（audio partition 中與本案相關者）【來源明說＋實測】：Isophonics 300、**JAAH 113（jazz）**、Schubert-Winterreise 25、**Billboard 890 (740)**、Chordify 50×4（主觀性）、Robbie Williams 61、**Uspop 2002 195**、**RWC-Pop 100**、Weimar Jazz 456；symbolic：Real Book 2,486、Wikifonia 6,500+、iReal Pro 2,000+、Band-in-a-Box 5,000+ 等。
- **授權**：**雙軌**——資料與程式碼 CC BY 4.0，**例外**：*Chordify Annotator Subjectivity Dataset*、*Mozart Piano Sonata*、*JAAH* 為 **CC BY-NC-SA 4.0**【來源明說：README 原文】。→ Isophonics／Billboard／uspop2002／RWC-Pop 經 ChoCo 為 CC BY 4.0。
- **音檔**：**不隨附**（JAMS 為標注檔；README 無 audio 下載）【推論：自 README 結構】。
- **用途**：和弦轉移先驗／語言模型訓練（survey E.3 已引）、跨語料魯棒性檢查；**非音訊來源**。
- 出處：Polifonia H2020 #101004746；paper：Nature Sci Data 2023（`nature.com/articles/s41597-023-02410-w`，survey 引用；本 session 未重驗）。

### 3.3 RWC（Real World Computing）——2026 年重大變化

- **舊況**：audio 非 public domain、須購買實體媒體＋簽 Pledge【來源明說：RWC Revisited 論文（TISMIR 2026, Balke et al., open access）；SMF/pledge 頁面經搜尋摘要，未開啟】。
- **新況（2026-02-16）**【來源明說＋實測】：**CC BY-NC 4.0** 正式重新釋出，Zenodo record **18656623**（API 實測：license `cc-by-nc-4.0`、open）：
  - 檔案：`RWC-J.zip` 2.13 GB、`RWC-C.zip` 2.97 GB、`RWC-G.zip` 3.93 GB、**`RWC-P.zip` 4.07 GB**（Popular）、`RWC-R.zip` 320 MB、`changelog.txt`。v2 變更：按子collection 分拆 zip【來源明說：changelog】。
  - 論文原文【來源明說】：「we announce the official release of the original RWC audio material under a Creative Commons license (**CC BY-NC 4.0**) … hosted on Zenodo. Crucially, the distributed files stem from the **original master tracks** used in the CD production—**not from consumer-ripped copies**.」
  - Record 描述：「available online for **research purposes**. Users are requested to **credit the original authors** and publications.」
- **和弦標注**【實測】：`github.com/rwc-music/rwc-annotations`（200）：`01_annotations_preprocessed/chords/RWC-P/RWC_P001.csv …`（100 檔）。`chords/README.md` 原文：「Basis are the annotations by **Cho and Bello**: git://github.com/tmc323/Chord-Annotations.git；2026/04: (Stefan Balke and Arda Özgün) converted the file format」。格式：分號分隔、10 ms 解析度、`t_start;t_end;chord`。repo 授權【待查：README 未見 LICENSE 敘述】。
- **MIREX GT**【實測】：`ismir-mirex/mirex-evaluation` 的 `RWC-Popular/` 含 100 個 `.lab`（`N001-M01-T01.lab … N100-M07-T10.lab`，空白分隔三欄）。**對應已驗證**：`RWC_P001.csv` 與 `N001-M01-T01.lab` 内容逐值相同（0.0/0.104 N、0.104/1.858 Ab:min、1.858/3.646 Gb:maj…）→ **N### ↔ RWC_P### 以序號對應**【實測：第 1 首吻合；其餘推定同律】。音檔命名 `RWC-P###`【來源明說：changelog】與 chord CSV `RWC_P###` 僅分隔符差異。
- **MIREX 2026**：RWC-Popular＝additional test set（100 首，**20% 英文／80% 日文歌词**）；分數見 §1.8 表。Chordino 在此集 MajMin 77.78（高于 Billboard2013 的 67.18）【來源明說】。
- **評估回路含義**【推論】：**RWC-Pop 是目前唯一「音檔（master 級、CC BY-NC 4.0）＋GT（公開）＋版本固定」三者齊备的語料**→端到端回路零音訊取得歧義。限制：NC（非商業）授权→需確認專案-license 兼容性（§5-Q2）；80% 日文歌→對「美國榜曲」里程碑是補充而非替代；`N###-M##-T##` 命名中 M/T 含義【待查】。

### 3.4 JAAH（Jazz Audio-Aligned Harmony）

- **規模**：113 首爵士錄音，1917–1989，17,600 和弦segments，mean BPM 164.6；和弦使用 dom 43.4%／maj 27.1%／min 19.2%／N 5.8%／hdim7／dim【來源明說：mtg.github.io/JAAH 200】。
- **授權**：Zenodo record **1290737**（API 實測）：**CC BY-NC-SA 4.0**；檔案 `MTG/JAAH-v0.1.zip`（316,282,970 B）。ChoCo 例外清單含 JAAH→同 CC BY-NC-SA【實測】。
- **内容**：GitHub `MTG/JAAH`（200）：annotations（JSON）、features（chroma）、**labs.zip（LAB 和弦標注）**、docs、utils；MusOOEvaluator fork（Jazz5Functions）。**zip 是否含音檔：【待查】**——README 内容清單無 audio 項、316 MB 與 113 首全曲音訊體量不符→**推論：標注＋features，不含音檔**（若含商業爵士錄音也無法以 CC 授權散布）。
- **MIREX 2026**：JAAH＝**new additional test set**（113 首，official published annotations）；分數见 §1.8（ChordFormer MajMin 59.47 vs Chordino 41.70→爵士上显著下滑）。MIREX 主辦端如何取得音檔【待查】（可能同 Isophonics 模式：主辦端自有）。
- **含義**：風格壓力測試（爵士）；音檔取得問題與 Billboard 同型且更難（1917–1989 爵士錄音）；NC-SA 授权需確認兼容性。

### 3.5 JSIR（Jazz Segment Instrumental Recognition?）

- **規模**：267 段錄音、44 首 jazz standards【來源明說：2026 results 頁】；agreement 97.0% chord quality【來源明說：README，稍早】。
- **授權**：**CC BY-SA 4.0**【來源明說：README】。
- **音檔**：**不含**——須依 `metadata.json` 的 `{youtube_id}.wav` 自行收集【來源明說：README】→音訊取得＝YouTube 路線（§2.3 灰色地帶）。
- **MIREX 2026**：**main test set（held-out，禁訓練）**；只評估 authors 標記的 valid segments（rubato intro、unambiguous passages 等排除）【來源明說：results 頁】；分數驟降（ChordFormer MajMin 52.10）。
- **不一致记錄**【實測】：ace-results tree 含 `2026/JSIR/` 結果檔（79 paths），但 mirex-evaluation tree snapshot（2,123 paths）**無 JSIR GT**→GT 可能未隨 repo 發布或較新 commit 才有；使用時以 JSIR repo/paper 為準【待查】。
- 論文：Lee & Jeong 2026（`arxiv.org/abs/2610.15356`，results 頁引用；未開啟）。

### 3.6 POP909

- **規模**：909 首 pop 歌專業鋼琴編曲；**MIT**【實測：GitHub API spdx=MIT】。
- **内容**【來源明說：README】：`index.xlsx`；每曲 `index.mid`（MELODY／BRIDGE／PIANO tracks）、`beat_audio/beat_midi.txt`、`chord_audio/beat_audio.txt`（和弦 start/end/name，秒）、`key_audio.txt`、`versions/`；另有 processing scripts 與 `pop-pickle.zip`（Magenta tokens）。**README 結構未列音檔**→【推論】zip 以 MIDI 為主；chord/beat/key 標注為「extracted from the raw audio/midi」（原文如此，語意含混【待查】）。
- **下載**：`POP909.zip` 在 GitHub master（raw HEAD 200【實測】）；Zenodo record 4245366 僅含論文 PDF `89.pdf`（API 實測——survey 同時引两個 URL，注意 Zenodo 無資料_zip）。
- **含義**：完全合法、可合成音訊→**僅供 pipeline smoke test**（§2.7-G）；鋼琴編曲≠全混音，分數不可外推到 Billboard 里程碑【推論】。survey 已定位其為「piano arrangement generation」標準集（D3PIA 等）。

### 3.7 uspop2002

- ChoCo 子集「Uspop 2002」：audio partition、Harte LAB、**195 首**、pop【來源明說：ChoCo README】。出處引用 [8]＝Berenzweig, Logan, Ellis & Whitman 2004, *A large-scale evaluation of acoustic and subjective music-similarity measures*, Computer Music Journal 63–76【來源明說】。
- 授權：經 ChoCo（不在例外清單）→CC BY 4.0【實測】；survey 載原始「not specified（ChoCo 稱已確認 CC BY 4.0 兼容）」。
- **音檔來源：【待查】**——2004 論文語料，無公開下載線索；APSIPA 2025 論文曾使用（Isophonics+Robbie+uspop 485 首）【來源明說：survey】。**在找到音檔前，列為不可用。**

### 3.8 評估過但未採用

- **MedleyDB**：多軌高品質錄音，但標注為 melody／instrument——**無和弦標注**，不適用本評估回路（survey 亦僅將其列於 melody extraction）【推論＋survey 脈絡】。
- **Yamaha_JPop (249)／Yamaha_Balanced (228)**：MIREX 2026 main test sets，**private dataset**【來源明說：results 頁】→不可得。
- **Real Book／Wikifonia／iReal Pro／Band-in-a-Box／Nottingham 等 ChoCo symbolic 子集**：無音訊→僅訓練/先驗用途。
- **McGill Billboard 1.x**：官方明說 2.0 有 corrections 且部分 entry 歌曲不同→**一律使用 2.0/2.0.1**【來源明說】。

### 3.9 比較總表

| 資料集 | 規模 | 音檔合法取得 | 標注授權 | 型 | 版本對應難度 | MIREX 2026 角色 | 評估回路定位 |
|---|---|---|---|---|---|---|---|
| McGill B2012 | 188 | **無（須自取，§2）** | CC0 | 美榜 pop 1958–91 | **高** | additional（可訓練須揭露） | **里程碑-required** |
| McGill B2013 | 161 | **never released** | CC0（GT 未公開） | 同 | — | **held-out** | 僅文獻對比／MIREX 提交 |
| RWC-Pop | 100 | **有（CC BY-NC 4.0，master 級）** | Cho&Bello basis（repo 授權待查）＋MIREX GT 公開 | 日文 pop 80% | **低（音檔固定）** | additional | **第一條端到端回路（最佳成本效益）** |
| Isophonics | ~300 | 無（須自取；CD 號已知） | 原站未聲明；ChoCo CC BY 4.0 | Beatles/Queen 等 rock | 中（CD 版本號） | 多年使用／Other | 補充高品質集（音檔難） |
| JAAH | 113 | 待查（推論不含） | CC BY-NC-SA 4.0 | jazz 1917–89 | 高 | additional（2026 new） | 風格壓力測試 |
| JSIR | 267 段/44 首 | 無（YouTube 自收） | CC BY-SA 4.0 | jazz standards | 高 | **held-out（2026 new）** | 風格壓力測試（灰色音訊） |
| POP909 | 909 | **有（MIDI 合成，MIT）** | MIT | 鋼琴編曲 pop | n/a | — | pipeline smoke test only |
| uspop2002 | 195 | 待查 | 經 ChoCo CC BY 4.0 | pop (2002?) | — | — | 暂不可用 |
| ChoCo 整體 | 20,080 JAMS | 無（標注庫） | CC BY 4.0（部分 NC-SA） | 混合 | — | — | 訓練/先驗/魯棒性 |

---

## 4. 評估回路建路径（建議，非決定）

### 4.1 阶段劃分

- **Phase 0（零音訊，立即可做）**：建評分 harness——以 `mir_eval`／`mirex-evaluation` 對 `majmin.lab` 等做 scoring script；用「合成預測」（對 GT 加擾動）驗證 metric 行為（boundary、X 排除、inversions 映射）；定義 power chord 自定義 audit（§4.2）。此阶段完全客觀、可重現，符合「音痴靠數據」約束。
- **Phase 1（RWC-Pop 100 首）**：下載 `RWC-P.zip`（4.07 GB，CC BY-NC 4.0——**先確認專案授權兼容性，§5-Q2**）→以 `N###↔RWC_P###` 對應 GT→跑系統→**第一條零歧義的端到端回路**（音檔＝master、版本固定、GT 公開）。
- **Phase 2（B2012 里程碑）**：由 `billboard2012-tracklist.csv` 出發，先做「高信心批次」（89 首 MIREX 時長＝標注時長者【推論：較易吻合】），逐曲跑 §2.8 五步驗證→擴量至 188；報告 MajMin 時附版本驗證通過率與漂移處理政策。校準：Chordino 72.11／MuQ-BTC 79.81（MIREX 2026， their audio）。
- **Phase 3（風格壓力）**：JSIR 或 JAAH（预期大幅下滑：ChordFormer JSIR MajMin 52.10）→定義產品風格范围。
- **B2013**：不訓練（wiki 禁止）；僅作文獻對比；如需官方分數→MIREX docker 提交。
- **三路對比**（survey Week 2–4：full mix vs other+bass vs 去鼓）：需 source separation（如 Demucs）——屬 Phase 2 後的實驗軸，不影響音訊取得決策。

### 4.2 Power chord 歧義類（需求：里程碑須含裸五度）

- 現狀【實測】：標準 maj-min 計分下 `:5`（2,906 events）／`:1/1`（2,319）／sus（3,964）全部 X＝排除→**測不到**。
- 自建 audit【推論 proposal】：在標準五詞彙之外，加报一組「歧義類指標」：對 GT 為 `:5`／`:1/1` 的区間，統計 (a) 預測 root 正確率、(b) 預測是否给出不確定/無 quality 輸出、(c) 預測误判為 maj/min 的比例（power chord 被當 major 是典型系統性錯误）。MIREX wiki 自己预告「future years … vocabularies including power chords」【來源明說】→此 audit 與國際趋勢一致。
- 也可考虑：以 `+inversions` 詞彙為底、把 `:5` 映射為「root-only class」的自訂第六詞彙【推論】。

---

## 5. 需使用者決定的問題

1. **音訊取得路線**（§2）：A 自購（合法乾淨，~$200–300/188 首，覆盖不全）／C YouTube rip（覆盖最好，ToS/copyright 灰色）／D 自有 CD／組合？——合法性邊界由你決定，本報告只列 trade-off。
2. **專案授權性質**：PianoSheet 是否為商業用途？→決定 RWC（CC BY-NC 4.0）、JAAH（CC BY-NC-SA）、ChoCo 部分子集能否使用（Phase 1 的前提）。
3. **評估集建置順序**：先 RWC-Pop（全合法音檔、最快端到端）再 B2012？或直接 B2012（里程碑 required）？
4. **B2012 范围與漂移政策**：全 188 首 vs 先高信心子集（89 首長度吻合者）？對「候選比標注短」的 99 首漂移曲：排除／重疊區計分／接受 boundary penalty？
5. **Power chord 歧義類**：接受 §4.2 自建 audit（標準 MIREX 分數之外加報）？還是只用標準五詞彙？
6. **B2013**：接受「僅文獻對比、不本地重現」（音檔 never released）？或規劃 MIREX docker 提交以取得官方 held-out 分數？
7. **Isophonics**：是否納入（Beatles/Queen 版本有 CD 號、標注有 confidence 分級，但音檔同樣須自取且合法取得難；另發現 Michael Jackson collection 頁）？

---

## 附錄 A — URL 驗證表（2026-12-22，本環境）

### McGill / ddmal
| URL | 狀態 | 驗證內容 |
|---|---|---|
| `https://ddmal.ca/research/The_McGill_Billboard_Project_(Chord_Analysis_Dataset)/` | 200 | 現行官方頁：CC0 原文、下載連結、salami/LAB/bothchroma/tuning 格式、890/740 overview、「remaining 700」、2.0 警告、聯絡邮箱 |
| `https://ddmal.music.mcgill.ca/research/...` | 404 | 舊址失效（本環境） |
| `https://web.archive.org/web/20250122221546/https://ddmal.music.mcgill.ca/...` | 200 | 舊頁 Wayback 全文（本 session 稍早） |
| Dropbox index/salami/lab/mirex/chordino 五 URL（§1.2） | 200 | 全部實際下載；salami 340,263 B、chordino 263,367,464 B 已解開 |
| `https://zenodo.org/records/24325468/files/billboard_index_2.0.json?download=1` | 200 | mirdata index（稍早） |
| `http://billboard.music.mcgill.ca` | DNS 死 | 無 Wayback snapshot（`archive.org/wayback/available` 回傳空） |
| `http://ismir2011.ismir.net/papers/OS8-1.pdf` | 未開啟 | 論文參考 URL（ddmal 頁列出）；全文已於本 session 取得分析 |
| `http://hackage.haskell.org/package/billboard-parser/` | 未開啟 | ddmal 頁列出 |
| `https://github.com/mir-dataset-loaders/mirdata` | 200 | billboard loader、CC0 LICENSE_INFO、REMOTES |

### MIREX
| URL | 狀態 | 驗證內容 |
|---|---|---|
| `https://futuremirex.com/mirex/wiki/2026:Audio_Chord_Estimation` | 200 | 全文：B2013 禁訓練、B2012 Other Collections、五詞彙+映射規則、頻率表、WCSR/分段、GT/音檔格式、docker 提交、「future … power chords」 |
| `https://futuremirex.com/mirex/wiki/2026:Audio_Chord_Estimation_Results` | 200 | 全文：五測試集定義、全部分數表、訓練揭露註記、X-label fix update |
| `https://futuremirex.com/mirex/wiki/The_Utrecht_Agreement_on_Chord_Evaluation` | 200 | Mauch 2010 初始文本 |
| `https://web.archive.org/web/20240725133028/https://www.music-ir.org/mirex/wiki/2013:Audio_Chord_Estimation` | 200 | 全文：Data（Isophonics+Billboard）、Training and Testing（「MIREX servers have access to … the original audio」「fresh set of 200 songs that have never been released publicly」） |
| `https://www.music-ir.org/mirex/wiki/...`（canonical） |  inaccessible | 本環境 transport error（稍早）；一律以鏡像/Wayback 引用 |
| `https://github.com/ismir-mirex/ace-results` | 200 | tree 2,863 paths；`2017/Billboard2012|2013/ResultsMirexMajMin/*.csv` 實際取得（188+161 id+duration）；`2026/JSIR/` 結果存在 |
| `https://github.com/ismir-mirex/mirex-evaluation` | 200 | tree 2,123 paths；RWC-Popular GT 100 .lab；無 Billboard/JSIR GT |
| `https://raw.githubusercontent.com/ismir-mirex/mirex-evaluation/main/MIREX-public-datasets/audio-chord-estimation/Ground-Truth/RWC-Popular/N001-M01-T01.lab` | 200 | 内容取得並與 RWC_P001.csv 對比 |
| `https://craffel.github.io/mir_eval/#module-mir_eval.chord`、`https://github.com/craffel/mir_eval` | 200 | 評估工具 |
| `https://github.com/MTG/MusOOEvaluator` | 200 | legacy 工具（JAAH fork） |
| `https://github.com/futuremirex/audio_chord_estimation_sample_project` | 未開啟 | 2026 wiki 列出 |
| SLASH／MuQ-BTC 2026 PDF（futuremirex portal uploads） | 搜尋摘要 | 「Billboard recordings limited to public identifiers up to 1300」「Raw audio is not redistributed」——全文未開啟，間接佐證 |

### Isophonics / ChoCo / JAAH / JSIR
| URL | 狀態 | 驗證內容 |
|---|---|---|
| `https://isophonics.net/content/reference-annotations.html` | 200 | confidence 分級原文、CD 版本號、「never be exactly correct」、Sonic Visualiser（自備音檔）敘述、各 collection 頁連結（含 Michael Jackson） |
| `https://isophonics.net/content/reference-annotations-beatles.html` | 200 | v1.2、tar 連結（稍早） |
| `https://isophonics.net/files/annotations/The%20Beatles%20Annotations.tar.gz` | 200 | 稍早驗證 |
| `https://isophonics.net/datasets.html` | 200 | collection 頁索引 |
| `-queen/-carole-king/-zweieck/-michael-jackson.html` | 連結存在 | 未逐頁開啟 |
| `https://github.com/smashub/choco` | 200 | README 全文：20,080 JAMS、子集表、雙授權與例外清單、Polifonia |
| `https://github.com/MTG/JAAH` | 200 | README：annotations/features/labs.zip、MusOO fork |
| `https://mtg.github.io/JAAH/` | 200 | 統計（113 tracks、1917–1989、17,600 segments、chord usage） |
| `https://zenodo.org/records/1290737` | API 200 | CC BY-NC-SA 4.0；`MTG/JAAH-v0.1.zip` 316,282,970 B |
| `https://github.com/MALerLab/JSIR` | 200 | CC BY-SA 4.0、267 recordings、youtube_id 自收、97.0%（稍早） |
| `https://www.nature.com/articles/s41597-023-02410-w` | 未重驗 | ChoCo paper（survey 引用） |
| `https://arxiv.org/abs/2610.15356`（JSIR paper） | 未開啟 | results 頁引用 |

### RWC / POP909 / 其他
| URL | 狀態 | 驗證內容 |
|---|---|---|
| `https://zenodo.org/records/18656623` | API 200 | CC BY-NC 4.0（license id `cc-by-nc-4.0`）、RWC-J/C/G/P/R.zip 尺寸、changelog、description 原文 |
| `https://staff.aist.go.jp/m.goto/PAPER/TISMIR202602balke.pdf` | 200 | 15 頁全文：CC BY-NC 4.0 宣告、「original master tracks—not consumer-ripped」、Zenodo community、rwc-annotations GitHub |
| `https://github.com/rwc-music/rwc-annotations` | 200 | tree 897 paths；`chords/RWC-P/RWC_P001.csv` 取得並與 MIREX GT 對比吻合；`chords/README.md`（Cho & Bello basis、2026/04 轉换、格式） |
| `https://github.com/music-x-lab/POP909-Dataset` | 200 | license API＝MIT；README 全文；`POP909.zip` raw HEAD 200 |
| `https://zenodo.org/records/4245366` | API 200 | 僅含 `89.pdf`（論文） |
| `https://www.youtube.com/static?template=terms` | 200 | ToS（條文未逐摘） |
| `https://www.spotify.com/legal/end-user-agreement/` | 200 | ToS（同上） |
| `https://github.com/yt-dlp/yt-dlp` | 200 | 工具 |
| Apple Media Services ToS（候選 URL） | 404 | 未能驗證→本文不引其 URL |
| `https://archive.org/advancedsearch.php?q=...` | 200 | 兩首 B2012 樣本查詢→覆盖差（§2.5） |
| `https://github.com/mwaseemrandhawa/ChordFormer` | 200 | baseline 系統 |

## 附錄 B — 實測分析方法

- 環境：Windows（pwsh）、Python 3.14.2（pypdf 可用、numpy 不可用）、curl。日期 2026-12-22。
- 資料落地：`C:\Temp\opencode\bb\`（index CSV、四個 tar.gz、解開的 `McGill-Billboard\` 890 目錄、`vocab_stats.json`）；論文全文 `C:\Temp\opencode\burgoyne2011.txt`；Wiki 全文 `C:\Temp\opencode\wiki2013.txt`；ddmal 頁全文 `C:\Temp\opencode\ddmal_ca.txt`；RWC `C:\Temp\opencode\rwc_paper.txt`、`rwc_p001.csv`、`rwc_gt_sample.lab`。
- 腳本：`analyze.py`／`analyze2.py`（稍早）、`analyze3.py`（五 lab 詞彙統計、bothchroma 結構/覆盖、A4 與時長分佈）、`analyze4.py`（salami token、full.lab 品質、bothchroma 欄語意）、`check5.py`／`check6.py`／`check7.py`（HTTP 驗證：Zenodo API、GitHub tree、ddmal/Isophonics 頁面、ToS、URL 狀態）。
- **注意**：`C:\Temp\opencode` 為暫存，可能被清理；需長期保存的產物已寫入 `research/`（附錄 C）。
- 已知未解（不影響結論）：bothchroma 第三欄語意（實測為 chroma 維，非時間）；`N###-M##-T##` 中 M/T 含義；JAAH zip 是否含音檔；「remaining 700」中永不釋出部分；rwc-annotations 授權；uspop2002 音檔來源；2013 wiki「200 songs」vs 161。

## 附錄 C — 本次產出檔案

| 檔案 | 内容 |
|---|---|
| `research/stage1-billboard-eval.md` | 本報告 |
| `research/billboard2012-tracklist.csv` | B2012 188 首：id、chart_date、title、artist、target/actual/peak rank、weeks_on_chart、MIREX2017 時長、與 McGill tuning 時長差、McGill 標注時長、A4 Hz（重建自 ace-results＋McGill index/tuning；版本驗證的输入清單） |
| `research/billboard2013-ids.txt` | B2013 161 個 id＋MIREX 時長＋來源註記（held-out 證據；無標注/音檔） |