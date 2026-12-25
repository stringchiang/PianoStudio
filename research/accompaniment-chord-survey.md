# 任一首歌 → 鋼琴伴奏譜：深度調查報告

- 調查日期：2026-12-21
- 範圍：和弦偵測（主）、旋律抽取、lead sheet、伴奏實現、端到端管線、獨奏譜可行性；**2026-12-21 更新：整合 context-aware/預測角度（detection vs inference）與 automatic harmonization——見 A.6、D.3、D.4、G 章**
- 標註 convention：【文件明說】＝來源文件直接陳述；【推論】＝本報告的綜合判斷；【未查到】＝查無資料或無法確認
- 術語：ACE = Audio Chord Estimation；MIREX = 音訊分析複現測試活動（和弦偵測的正式競賽場域）；**偵測（detection）＝記錄實際彈了什麼；推測（inference/prediction）＝推理「應該」怎麼彈——兩者的張力見 G 章**

---

## 0. 總覽（結論先行）

1. **和弦偵測已有可直接使用的開源 SOTA 級模型，且能在 Windows 上跑。** 最務實的起點是 **BTC**（Bi-directional Transformer for Chord Recognition, ISMIR 2019, MIT 授權）——官方 repo 附 170 和大詞彙權重，另有第三方 HuggingFace 包裝（`puar-playground/btc-chord`）只用 torch+librosa，Windows 可用。更新的选择：**ChordFormer**（Conformer, TASLP 2026）在公開評測上 maj/min 約 84%，已成為 MIREX 2026 的官方 baseline，程式碼與 5-fold 權重有開源。
2. **MIREX 2025/2026 的領先系統分數（供校准期望值）**：Billboard2013 held-out 上，MirexMajMin（大小和弦幀級準確率）約 **79–83%**、MirexSevenths（含七和弦）約 **62–69%**、MirexRoot 約 **81–84%**。這是在「 Pop/rock 全混音、专业标注」條件下的數字；【推論】對「任意歌」的實際体验會因錄音品質、風格而波動，大和弦可用性高、七和弦/轉位/延伸和弦明顯較弱。
3. **「全混音 vs 分離 stem」的證據是：有幫助但不是銀彈。** 2025–2026 多篇論文（APSIPA 2025、arXiv 2509.18700、MIREX 2026 MuQ-BTC）顯示 Demucs 前置處理 + 多版本選擇/集成可小幅穩定提升（例如 UsPop2002 MIREX 分數 80.07→80.85），但也有研究發現「用分離音訊訓練模型反而更差」（分離 artifacts）。【文件明說+推論】建議管線：**多路推理（全混音、去鼓、去鼓去人聲、other+bass）＋集成/選擇**，而非只跑單一路。
4. **旋律抽取有成熟工具**：Spotify **Basic Pitch**（Apache-2.0，Windows 原生支援，對單一 stem 效果最好）+ **Demucs** 人聲 stem 是務實組合；研究 SOTA 是 **Mel-RoFormer**（vocal separation + melody transcription，但官方 melody 權重是否公開【未查到】）與 SheetSage2（ melody F1 較 SheetSage1 大幅提升，權重 CC BY-NC）。
5. **Lead sheet（旋律＋和弦）已有開源端到端系統**：**Sheet Sage**（2022，MIT 碼／NC 權重）與 **SheetSage2**（2026，統一 AR 模型，輸出 ABC 譜＋分離的 melody/chords MIDI），以及 2026-12 的 **SheetSage-A2LS** 資料集（含 lyrics）。這是最接近「任意歌→伴奏譜」的開源既有實作，但權重授權皆為非商業。
6. **伴奏實現（chords→可彈 piano part）建議先走規則式**：voicing 風格（shell/drop2/rootless…）＋voice leading 最小化移動＋可彈性約束（span、每手鍵數、跳進）， deterministically 可控。學習式（AccoMontage2 有 MIT 碼；D3PIA、Style Prior Modelling 未見開源碼）是後續升級選項。POP909 是這個任務的標準資料集（909 首專業鋼琴編曲，MIT）。
7. **獨奏譜（stretch）：技術上可行但瓶頸在「全混音轉譜品質」**。oh-sheet（MIT）已 Demonstrate 音訊→兩手鋼琴 PDF 的完整開源管線；研究上有 PiCoGen 等兩階段方法。【推論】建議**延後而非放棄**：獨奏譜約可复用伴奏管線 70–80% 前端（分離、和弦、節拍、調性），等伴奏譜穩定後再說。
8. **Windows 環境注意點**：madmom 在新 Python 上安裝有問題且模型授權 NC；Essentia 官方不支援 Windows Python bindings（需 WSL）；torch/librosa/ffmpeg/demucs/Beat This!/basic-pitch/omnizart 均可在 Windows 原生安裝。**節拍追蹤建議直接用 Beat This!（MIT 碼＋權重）替代 madmom。**
9. **「偵測」與「推測」是兩層，伴奏譜兩者都需要（2026-12-21 補充）。** 和弦偵測本身已是序列推論問題——逐幀獨立分類是過去式，主流為序列建模（CRF/HMM/Transformer）＋key-aware 解碼，用前後和弦與調性歧義消解當前和弦（A.6）。伴奏實現本質是「由脈絡預測該怎麼彈」：規則式＝套用慣例先驗、學習式＝資料學到的先驗，2026 年新工作已明確採「前 8 小節＋lookahead 1 小節」的 context window（D.3）。Automatic harmonization（旋律→推測和聲）是純推測的相鄰領域，開源 SOTA 可用（MelodyT5/AutoHarmonizer/DeepChoir，皆 MIT 碼），可用来補完低信心段落的和弦（D.4、G 章）。

---

## A. 和弦偵測（Chord Estimation）——核心任務

### A.1 任務定義與评估指標

- 任務：從音訊輸出時間序列的和弦標籤（起始時間、結束時間、和弦符號），【文件明說】見 MIREX ACE 任務頁（https://music-ir.org/mirex/wiki/2026:Audio_Chord_Estimation ）。
- 標準評估：MIREX 指标经 **mir_eval**（Python 套件）計算，包含：
  - **MirexRoot**（根音）、**MirexMajMin**（大小三和弦）、**MirexMajMinBass**、**MirexSevenths**、**MirexSeventhsBass**——皆為「chord symbol recall」型幀級準確率，依 Harte vocabulary 分層（https://music-ir.org/mirex/wiki/2025:Audio_Chord_Estimation_Results ）。
  - **分段指標**：MeanSeg / UnderSeg / OverSeg（和弦切換時間點對齊品質）。
  - 和弦記譜標準：**Harte notation**（MIREX 與多數資料集採用）；評估方法論見「Utrecht Agreement」（Pauwels & Peeters 2013），MIREX 2026 任務頁有引用（https://music-ir.org/mirex/wiki/2026:Audio_Chord_Estimation ）。
- 补充指標：WCSR（Weighted Chord Symbol Recall，ChordFormer 論文用）、frame-level accuracy。【文件明說】https://arxiv.org/abs/2502.11840
- 评估工具碼：https://github.com/ismir-mirex/ace-results （官方重現腳本）、mir_eval 文件 https://mir-eval.readthedocs.io/ 。

### A.2 方法演進（CRF → 深層學習 → Transformer/Conformer → 基礎模型）

| 時期 | 代表方法 | 重點 | 來源 |
|---|---|---|---|
| ~2010 | HMM/模板 matching（Chordino、NNLS chroma） | chroma + 和弦模板，still a MIREX baseline（2025 年 Billboard2013 Root 71.06） | https://music-ir.org/mirex/wiki/2025:Audio_Chord_Estimation_Results |
| 2016 | Deep Chroma + CRF（Korzeniowski & Widmer） | 深度 chroma 特徵 + CRF 序列解碼；madmom 內建 | http://fdlm.github.io/post/deepchroma/ 、https://github.com/CPJKU/madmom |
| 2019 | **BTC**（bidirectional Transformer）、**Harmony Transformer**、large-vocabulary 結構分解（Jiang et al., music-x-lab） | 端到端 attention 取長程上下文；分解 root/bass/quality 多頭輸出 | https://arxiv.org/abs/1907.02698 、https://github.com/jayg996/BTC-ISMIR19 、https://github.com/music-x-lab/ISMIR2019-Large-Vocabulary-Chord-Recognition |
| 2024–2026 | **ChordFormer**（Conformer + class reweighting）、MIREX 2025 領先系統（MD1 degree-based、YK1 semi-supervised disentangled generative、wu-ensemble CRNN+Transformer）、MIREX 2026（**SLASH** harmonic-CQT+結構化解碼、**MuQ-BTC** 用 MuQ 預訓練特徵+SheetSage-Chord 資料集+源分離） | 大詞彙、類別不平衡、結構化解碼、SSL 特徵 | https://arxiv.org/abs/2502.11840 、https://music-ir.org/mirex/wiki/2025:Audio_Chord_Estimation_Results 、https://music-ir.org/mirex/wiki/2026:Audio_Chord_Estimation_Results 、https://chordict.com/labs/slash-mirex-2026.pdf 、https://futuremirex.com/portal/wp-content/uploads/2025/audio-chord-estimation/wu-ensemble.pdf |
| 趨勢 | 基礎模型微調（MusicFM、MuQ、MERT）、合成資料訓練、LLM 後處理 | 見 A.4/A.5；時序脈絡建模見 A.6 | https://arxiv.org/abs/2311.03318 、https://github.com/tencent-ailab/MuQ 、https://arxiv.org/abs/2509.18700 |

- 【文件明說】ChordFormer（TASLP 2026 發表）在 Humphrey & Bello 的 1,217 首歌（Isophonics+Billboard+MARL 合集）上：Root 84.69%、MajMinor 84.09%、MIREX score 83.62%（https://arxiv.org/html/2502.11840 Table II）。SheetSage2 團隊重現得到 84.35%/83.94%（https://huggingface.co/m-a-p/SheetSage2 ）。
- 【文件明說】MIREX 2025 Billboard2013（held-out）領先：MD1 Root 81.35 / MajMin 79.15 / Sevenths 66.40；YK1 81.01 / 78.10 / 64.53；wu-ensemble 74.64 / 71.97 / 55.06；Chordino baseline 71.06 / 67.18 / 48.88。
- 【文件明說】MIREX 2026 Billboard2013：ChordFormer baseline 81.11 / 80.01 / 69.02；SLASH 82.02 / 80.37 / 62.92；MuQ-BTC 78.02 / 74.65 / 62.43。2026 新增爵士測試集 JSIR（267 段、44 首 jazz standards）與 JAAH（113 首爵士）——爵士上分數明顯下滑（ChordFormer JSIR MajMin 僅 52.10），【推論】這正是「任意歌」的風險區：風格外推。
- 【未查到】用戶提到的「ECMA」和弦挑戰——比對後判斷應該是指 **MIREX Audio Chord Estimation**（和弦偵測的正式競賽場域，隸屬 ISMIR 社群）；沒有找到名为 ECMA 的和弦挑戰。

### A.3 資料集與授權

| 資料集 | 規模 | 內容 | 授權 | 備註 |
|---|---|---|---|---|
| **McGill Billboard 2.0** | 890 slots（740 首不同歌曲） | 和弦＋結構＋timing 標注；MIREX 用其 2012（公開）/2013（held-out）分割 | 標注 **CC0**；**音訊因 copyright 不隨附**（僅附 NNLS chroma 與 Echo Nest 特徵） | https://ddmal.ca/research/The_McGill_Billboard_Project_(Chord_Analysis_Dataset)/ |
| **Isophonics** | ~300 首（Beatles 171、Queen 20、Carole King 7、Zweieck 18 等） | 和弦、onset、分段標注 | 原始「not specified」；ChoCo 聯絡作者後以 CC BY 4.0 釋出 | https://isophonics.net/datasets.html 、https://github.com/smashub/choco |
| **ChoCo (Chord Corpus)** | 20,080 個 JAMS 檔、20,530 個 Harte 和弦標注 | 整合 Isophonics、JAAH、Schubert、Billboard、CASD、Robbie Williams、uspop2002、RWC-Pop、Real Book、Weimar Jazz、Wikifonia、iReal Pro、Band-in-a-box 等 | 整體 CC BY 4.0，部分子集 CC BY-NC-SA 4.0 | https://github.com/smashub/choco 、https://www.nature.com/articles/s41597-023-02410-w |
| **Hooktheory（SheetSage 資料集）** | 50 小時、22k 片段、13k  recordings | 對齊的旋律＋和弦 crowdsourced 標注 | **CC BY-NC-SA 3.0** | https://github.com/chrisdonahue/sheetsage |
| **SheetSage-A2LS**（2026-12） | 5,919 clips / 37.5 小時 | 完整 lead sheet（旋律＋和弦＋lyrics 對齊） | 【文件明說】推理碼與 demo 公開；授權細節見論文 | https://arxiv.org/abs/2612.28192 |
| **SheetSage-A2S**（2026-08） | 9,468 clips / 61 小時 | audio-to-score 用 | 見論文 | https://arxiv.org/abs/2608.06165 |
| **JAAH** | 113 首爵士錄音 | 和弦標注 | CC BY-NC-SA 4.0（經 ChoCo） | https://github.com/smashub/choco |
| **RWC-Pop / uspop2002 / Robbie Williams** | 100 / 185 / 65 首 | 和弦標注 | not specified（ChoCo 稱已確認 CC BY 4.0 兼容） | 同上 |
| **POP909** | 909 首 pop 歌 | 專業鋼琴編曲 MIDI（旋律＋伴奏）＋beat/key/chord 標注 | **MIT** | https://github.com/music-x-lab/POP909-Dataset 、https://zenodo.org/records/4245366 |

- 【未查到】用戶提到的「CCMA」資料集——在 chord estimation 語境下找不到此名稱；最接近的可能是 **ChoCo** 或 **Chords1217**（Humphrey & Bello 合集）。若 CCMA 另有指涉，請提供 fuller name。
- 【重要警告】【文件明說】所有和弦標注資料集都**不含音檔**（copyright）。要評估模型，必須自行取得音訊（【推論】注意各法域對重錄/rip 的規範；研究用途通常以「标注+自行取得音訊」為慣例，但商用產品必須处理授权）。

### A.4 關鍵難題：全混音 vs 分離 stem

- 【文件明說】APSIPA 2025（Mitoma & Furuya）：BTC 在 Isophonics+Robbie+uspop（485 首、大詞彙 170 類）上 triads 75.52%；用 HTDemucs 分離後**放大 pitched instruments 音量再混回**，triads 75.72%（統計顯著但幅度小；修正 2,285 frames）；放大 vocals 反而變差（74.75%）。https://www.apsipa.org/proceedings/2025/papers/APSIPA2025_P307.pdf
- 【文件明說】arXiv 2509.18700（LLM chain-of-thought + 多軌）：對全混音、去鼓、去鼓＋去人聲、bass stem 分別跑 301 類和弦模型，再用 LLM 依「N 標籤比例、進行合理性、樂理」選擇最佳；UsPop2002 上 MIREX 分數 80.07→80.85。https://arxiv.org/abs/2509.18700
- 【文件明說】反例（ko28.github.io/chord-transcription）：以 Demucs 處理過的音訊**訓練**模型，平均表現反而不如用原始混音訓練——分離 artifacts 是原因；且無「原始 stem＋和弦標注」配對資料集可訓練。https://ko28.github.io/chord-transcription/
- 【文件明說】MIREX 2026 的 MuQ-BTC 系統名稱即含「Source Separation」，為領先系統之一（但其在 Billboard2013 分數低於 ChordFormer baseline）。
- 【推論】綜合結論：
  1. 「other」stem（吉他/鋼琴等和弦乐器）對和弦偵測最有價值；人聲通常帶旋律而非和聲，但 pop 中人聲常 outlining chord tones，完全去掉人聲在某些段落反而丢資訊。
  2. 最穩的做法是**多路推理＋集成/選擇**（全混音、other+bass、去鼓），而不是賭單一路徑。
  3. 不要用分離音訊去「訓練」模型（證據顯示較差），但可用來「推理時集成」。
  4. 對最終產品（伴奏譜），【推論】和弦時間對齊（segmentation）比单纯幀準確率更影響usable——MIREX 的 UnderSeg/OverSeg 指标值得長期監控。

### A.5 Windows 上實用的 Python 工具/函式庫（含授權）

| 工具 | 工作 | 授權 | Windows | 安裝/備註 |
|---|---|---|---|---|
| **BTC（官方）** | 和弦（25 或 170 類） | MIT | ✅ | https://github.com/jayg996/BTC-ISMIR19 ；原 repo 依賴較舊 |
| **BTC（HF 包裝）** | 同上，輸出 `[{start,end,chord}]` | 依上游 MIT | ✅ | https://huggingface.co/puar-playground/btc-chord ；`pip install torch numpy librosa transformers huggingface_hub` 即可，已修 NumPy 2.x/PyTorch 2.x 相容性；有 170 類與 maj/min 兩套權重 |
| **ChordFormer** | 和弦（大詞彙、結構化） | 見 repo | ✅（torch） | https://github.com/mwaseemrandhawa/ChordFormer ；5-fold checkpoints 有發布；MIREX 2026 baseline |
| **ISMIR2019 大詞彙分解 baseline** | 和弦 | MIT | ✅ | https://github.com/music-x-lab/ISMIR2019-Large-Vocabulary-Chord-Recognition ；MIREX 官方 baseline 之一 |
| **omnizart** | 和弦（Harmony Transformer, 25 類）、節拍、vocal melody、drum、AMT | MIT（碼） | ⚠️ 需實測 | https://github.com/Music-and-Culture-Technology-Lab/omnizart ；`pip install omnizart`＋`omnizart download-checkpoints`；TensorFlow 依賴（舊版），新 Python 環境可能衝突；v0.6.3（2026-05）加入源分離 |
| **madmom** | deep chroma+CRF、CNN+CRF 和弦、key、beat、downbeat | BSD（碼）／**CC BY-NC-SA（模型）** | ❌ 問題多 | https://github.com/CPJKU/madmom ；PyPI 0.16.1 在 Python 3.12+ 壞掉（issues #502/#523/#550），需 git 安裝＋編譯；模型 NC 授权限制商用 |
| **madmom-plus / madmom-infer** | 同上之第三方 modern fork | 見各 repo | ⚠️ | https://github.com/karimkfoure/madmom-plus （Py 3.11–3.15）、https://github.com/openmirlab/madmom-infer ；非官方，權限授權 inherits upstream NC |
| **Essentia** | HPCP、ChordsDetection（模板式）、key、beat 等大量Descriptors | **AGPL-3.0** | ❌ Python bindings 不支援 Windows | https://essentia.upf.edu/installing.html （官方：Windows 需交叉編譯/WSL；issue #1495、PR #1514 進行中）；AGPL 對商用產品是授權风险 |
| **Beat This!** | beat/downbeat tracking（取代 madmom 節拍功能） | **MIT（碼＋權重）** | ✅ | https://github.com/CPJKU/beat_this ；ISMIR 2024；`pip install beat-this` |
| **SheetSage2** | 統一模型：chords＋melody＋beat＋key＋structure，輸出 ABC/MIDI/LAB | 權重 **CC BY-NC 4.0** | ✅（torch；GPU 建議） | https://huggingface.co/m-a-p/SheetSage2 ；输出 `chords.mid`、`melody_vocal.mid`、`melody_instrumental.mid`、`score.abc` |
| **SheetSage2-Refined** | 上者改良：62 種和弦質量、slash chords、奇數拍 | 碼 MIT／權重 CC BY-NC | ✅ | https://huggingface.co/anime-song/SheetSage2-Refined 、https://github.com/anime-song/SheetSage2-Refined |
| **MuQ** | 音樂 SSL 特徵（可接和弦 head）；MuQ-BTC 系统的 encoder | 碼 MIT／權重 CC BY-NC 4.0 | ✅ | https://github.com/tencent-ailab/MuQ ；`pip install muq`；24kHz 輸入 |
| **score7** | 組合式分析 CLI（BTC+madmom+Beat This+PESTO+basic-pitch） | 見 repo | ✅ | https://github.com/KTCrisis/score7 ；「analysis, not faithful transcription」，可当参考實作 |
| **mirflex** | BTC 和弦＋key＋BeatNet | 見 repo | ✅ | https://github.com/amaai-lab/mirflex |
| **ChordMini** | 知識蒸餾和弦模型（含 BTC checkpoint） | 見 repo | ✅ | https://github.com/ptnghia-j/chordmini |

- 【推論】Windows 優先序：**BTC（HF 包裝）→ Beat This! → music21/pretty_midi → demucs → basic-pitch**；omnizart 当備份；madmom/Essentia 避開（授權＋平台双重重阻力）。

### A.6 Context-aware / Sequential chord estimation：用時序脈絡歧義消解「現在」（2026-12-21 補充）

> 本小節回應「推測/inference」角度：和弦辨識不是逐幀獨立分類，而是「用前後脈絡決定當前和弦」的序列推論問題。這是「由前推現在」的理論基礎。

- 【文件明說】為什麼逐幀獨立分類不够：
  - BTC 論文明說：「Making use of appropriate surrounding frames is essential for successful chord recognition. This context-dependent characteristic of the task is the motivation for applying the self-attention mechanism」；self-attention 的自適應感受野能聚焦同和弦區段（不受目標幀位置稀釋），且遠距依賴不會像 RNN/深 CNN 那样被稀釋。https://arxiv.org/abs/1907.02698
  - 非和弦音（non-chord tones）是 ACE 的主要誤差来源（Frontiers 2017 論文引 Pardo & Birmingham 2002、Lee & Slaney 2006）；單音旋律中非和弦音比例可達 29%（Mozart 奏鳴曲測試集，2,020 音中 593 音）。https://www.frontiersin.org/journals/psychology/articles/10.3389/fpsyg.2017.00666/full
  - 【推論】同一組pitch內容本質歧義（C-E-G 可是 C、Am7、Em/C…），必須靠前後和弦與調性才能定——simultaneous chord+key 估計（2014）與 key-aware 解碼（SLASH，見 A.2）都建立在這個事實之上。https://doi.org/10.1080/09298215.2014.917684

- 【文件明說】序列建模演進（context 由弱到強）：

| 階段 | 方法 | 如何用 context | 來源 |
|---|---|---|---|
| HMM 時代 | Key-dependent HMM（合成音訊訓練） | 每個調定義自己的狀態轉移矩陣，用調性先驗壓掉純觀察壓不掉的混淆 | https://doi.org/10.1109/TASL.2007.914399 |
| HMM 時代 | Simultaneous chord + local key estimation（2014，機率框架） | 和弦與調性联合估計、互相歧義消解 | https://doi.org/10.1080/09298215.2014.917684 |
| CRF 後處理 | DNN-LSTM-CRF（2018） | CRF 当 timewise model，後處理逐幀預測 | https://doi.org/10.1145/3243250.3243270 |
| CRF 後處理 | Duration model + harmonic LM（2018） | 明說 temporal models「only smooth predictions」；結合時值約束＋和聲語言模型才有效 | https://doi.org/10.5281/zenodo.1492335 |
| 序列模型 | Korzeniowski 博士論文（JKU 2018） | 系統性論證 RNN chord-sequence models 優於有限脈絡（n-gram）模型；主張在更高層的 chord symbol 序列上建模 | https://www.cp.jku.at/research/papers/Korzeniowski_dissertation_2018.pdf |
| Transformer | BTC（ISMIR 2019） | 雙向 self-attention：自適應感受野＋長程依賴；單階段端到端訓練 | https://arxiv.org/abs/1907.02698 |
| Transformer | Harmony Transformer（ISMIR 2019） | chord segmentation＋recognition 聯訓多工（chord symbol＋local key＋chord degree＋function）；Billboard 上優於 BLSTM 5.65%、優於 finite-context 模型 3.78% | https://archives.ismir.net/ismir2019/paper/000030.pdf |
| 2025–2026 | Global-context decoding（Aalto 碩士論文 2025） | 淺層 Transformer encoder 在 **beat-synchronous 聚合表徵**上精修局部聲學模型預測；另一 key detection model（median filter 平滑）＋規則式 enharmonic spelling；key 準確率 86.6%（exact）/91.7%（loose）/95.1%（loose±close key） | https://aaltodoc.aalto.fi/handle/123456789/135582 |
| 2025–2026 | BACHI（symbolic，2025） | Boundary-aware：masked iterative decoding，用 neighboring context 与 chord features 決定和弦邊界；pop＋古典 | https://arxiv.org/abs/2510.06528 |
| 2026 | SLASH（MIREX 2026） | key-aware Viterbi structured decoding（見 A.2） | https://chordict.com/labs/slash-mirex-2026.pdf |

- 【文件明說】兩個支撐性事實：
  1. 知道 key 之後，enharmonic spelling「significantly simplified – arguably fully determined」——Aalto 論文因此不訓練 spelling 模型，改用 key detection＋規則。https://aaltodoc.aalto.fi/handle/123456789/135582
  2. 領域入門综述：「Automatic Chord Estimation from Audio: A Review of the State of the Art」（IEEE TASLP 2014），系統整理特徵/建模策略/訓練/評估。https://doi.org/10.1109/taslp.2013.2294580

- 【推論】對本專案的含義：
  1. **不要把逐幀 argmax 当最终输出**：一定要過序列解碼（Viterbi/HMM，帶和弦轉移先驗＋時值先驗）——E.3 管線 step [4] 已按此設計。和弦轉移先驗可由 ChoCo 標注統計估出。
  2. **Key-aware 是必须的**：先估 key（或與和弦聯估）再解碼；同時影響歧義消解與拼譜（spelling 決定譜面可讀性）。
  3. **離線與即時不同**：雙向模型前後都用（離線轉譜沒問題）；若要做「跟著彈的即時預測」，只能靠過去＋短 lookahead（cf. arXiv 2602.15074 的「前 8 小節＋後 1 小節」設計，見 D.3）。
  4. MIREX 分段指標（MeanSeg/UnderSeg/OverSeg）就是在評「脈絡邊界切對沒有」，值得長期監控（呼應 A.4 結論 4）。
- 【未查到】沒有「專門做 context-aware chord estimation」的現成開源函式庫——實務上要麼用內建序列解碼的工具（madmom 的 CRF，但 NC/Windows 問題；BTC/ChordFormer 本身即序列模型），要麼自建 Viterbi 後處理（工程量小：幾十行＋一個轉移矩陣）。

---

## B. 旋律抽取（Melody Extraction）

### B.1 任務與指標

- 任務：從 polyphonic 音樂抽出主旋律（通常是人聲）的 f0 序列＋voicing。【文件明說】標準指標五項：**OA**（overall accuracy，最重要）、RPA（raw pitch accuracy, ±50 cents）、RCA（raw chroma accuracy）、VR（voicing recall）、VFA（voicing false alarm），实作在 `mir_eval.melody`（https://mir-eval.readthedocs.io/stable/api/melody.html 、metrics 出处 Salamon et al. 2014）。
- 【文件明說】note-level 变体指标（Mel-RoFormer 用）：COn / COnP / COnPOff（onset、onset+pitch、onset+pitch+offset 的 F-measure）。

### B.2 資料集

| 資料集 | 規模 | 備註 |
|---|---|---|
| **MIR-1K** | 1,000 clips、約 133 分鐘、19 位素人歌手（中文 pop 卡拉OK） | 最常用訓練集；http://mirlab.org/dataset/public/MIR-1K.zip |
| MIREX 2005（LabROSA） | 13 段 | 測試集 |
| ADC 2004 | 12–20 段 | 測試集 |
| **MedleyDB** | 多軌、專業品質 | 訓練常用； https://github.com/mir-dataset-loaders/mirdata |
| **iKala** | 262 clips、6 位專業歌手 | 測試集 |
| MIR-ST500 | 500 首 | Mel-RoFormer 用的 melody transcription 測試 |
| POP909 | 909 首 | 有旋律軌可当 GT |
| Hooktheory（SheetSage） | 50 小時、22k 片段 | crowdsourced，CC BY-NC-SA |

### B.3 SOTA 與工具

- 【文件明說】研究 SOTA（polyphonic singing melody）：
  - **Mel-RoFormer**（ISMIR 2024, ByteDance）：先訓練 vocal separation 模型再 fine-tune 成 melody transcription；MIR-ST500 COnPOff 0.625、POP909 COnPOff 0.486，SOTA。論文指向開源生態（lucidrains/BS-RoFormer、ZFTurbo/Music-Source-Separation-Training）实作其架構；**官方 melody 權重是否直接 downloadable【未查到】**。https://arxiv.org/abs/2409.04702
  - **HANet**（ICASSP 2025）：ADC2004 OA 95.2%、VFA 2.1%；碼 https://github.com/wwsjj/HANet
  - **MCSSME**（AAAI 2024）：半監督、少標注場景 SOTA；ADC2004 OA 76.7。
  - Joint Network（Interspeech 2025）：OA 91.6/92.5/78.9（ADC2004/MIREX05/MedleyDB）。
  - S2Former（ICASSP 2024）、MF-TFA+SD-MS（ICASSP 2025，碼 https://github.com/SmoothJing/MF-TFA_SD-MS ）。
- 【文件明說】实用工具：
  - **Basic Pitch**（Spotify）：instrument-agnostic AMT（audio→MIDI notes），Apache-2.0（碼；權重依第三方整理亦為 Apache-2.0，https://www.unmixlabs.com/credits ）；**Windows 原生支援**（預設 ONNX runtime）；mono 下混、對「單一樂器/stem」效果最好。https://github.com/spotify/basic-pitch
  - **PESTO**（Sony CSL Paris）：self-supervised 單音 f0、130k 參數、12x realtime on CPU；`pip install pesto-pitch`；LGPL；用背景音樂augmented訓練後對混音robust（MIR-1K RPA 97.7 clean）。https://github.com/SonyCSLParis/pesto 、https://arxiv.org/abs/2508.01488
  - **SheetSage2**：melody F1（RWC-Pop vocal）82.51，遠高於 SheetSage1 的 62.71；權重 CC BY-NC。
  - **omnizart** `vocal` / `vocal-contour` 指令：note-level 與 frame-level vocal melody。
- 【推論】務實組合：**Demucs 切出 vocals stem → Basic Pitch（或 SheetSage2 melody）→ note events**；單音追蹤備份用 PESTO。純「任意歌→旋律」的端到端 SOTA 研究碼多未附權重，產品上仍以 SheetSage2 或 self-build（vocal stem + basic-pitch）最稳。

---

## C. Lead Sheet 生成（旋律＋和弦）

### C.1 既有系統與論文

- 【文件明說】**Weil & Sikora, ISMIR 2009**：beat-synchronous 框架生成 lead sheet（tempo、time signature、chords、key、melody 各模組互相校正；LilyPond 渲染前处理）。https://archives.ismir.net/ismir2009/paper/000118.pdf
- 【文件明說】**Sheet Sage**（Donahue, Thickstun, Liang, Stanford）：audio→lead sheet 的代表作。
  - 方法：Jukebox 預訓練特徵 + Hooktheory 50 小時對齊資料訓練 melody transcription 與 chord recognition 兩個模型；madmom 估 beat/downbeat；Krumhansl-Schmuckler 估 key；LilyPond 刻譜。
  - 聲稱：旋律轉錄相對spectrogram特徵baseline提升 27–77%；對 pop/rock 常produces near-perfect 結果。
  - 限制：25 秒片段、固定 key/time signature、quiet vocals/layered harmonies 不稳。
  - 授權：碼 MIT；模型與 Hooktheory 資料集 CC BY-NC-SA 3.0。
  - https://github.com/chrisdonahue/sheetsage 、https://arxiv.org/abs/2212.01884 、論文 https://raw.githubusercontent.com/chrisdonahue/sheetsage/paper/sheetsage.pdf
- 【文件明說】**SheetSage2**（2026，m-a-p）：統一 AR 模型（MERT-v2-FullSong encoder + event tokens），输出 ABC 譜＋MIDI（ melody_vocal / melody_instrumental / chords 分離）＋ LAB；合成資料（MIDI 渲染成音訊）＋結構化解碼＋AR 蒸餾。15 個 benchmark-metric 对中 12 個最佳。限制：16 分音符網格、和弦詞彙無 9 以上延伸、僅 pop/steady beat。權重 CC BY-NC 4.0。https://huggingface.co/m-a-p/SheetSage2 、https://arxiv.org/html/2610.05336
- 【文件明說】**SheetSage-A2LS**（2026-12）：完整 A2LS（melody＋chords＋syllable-aligned lyrics）資料集（5,919 clips/37.5h）＋兩種典範（modular pipeline vs end-to-end）；top model 為 modular，total Symbol Error Rate 19.81%；「Inference code and a demonstration page are publicly available」。https://arxiv.org/abs/2612.28192
- 【文件明說】**SheetSage2-Refined**（anime-song）：補奇數拍/拍號變換、62 種和弦質量、slash chords、9 種調式；另有獨立和弦模型 Tsumugi-Chords。碼 MIT、權重 CC BY-NC。https://huggingface.co/anime-song/SheetSage2-Refined

### C.2 「怎么組裝」——lead sheet 的胶水層

【文件明說+推論】從各系統归纳，melody＋chords → 可讀譜需要：
1. **beat/downbeat 追蹤**（Beat This! 或 madmom）→ 小节線與量化網格；
2. **key estimation**（madmom CNN / S-KEY / 由和弦序列推）→ 決定拼譜（spelling）與調號；
3. **和弦 snap 到 beat 網格**＋HMM/Viterbi 平滑（減少 fragment）；
4. **旋律 note 量化**到 subdivision（常用 8 分或 16 分音符）；
5. **刻譜**：music21（Python，→MusicXML→PDF via LilyPond/MuseScore）或 ABC notation（abctools/abcjs）或 LilyPond 直接。oh-sheet 用 music21→LilyPond；Sheet Sage 用 LilyPond；SheetSage2 输出 ABC。

---

## D. 伴奏實現（Chords/Lead sheet → 可彈的鋼琴伴奏）

### D.1 規則式（建議起點）

- 【文件明說】Voicing 風格是成熟領域：close/open/shell/drop2/drop3/rootless/quartal/block/spread 等，各有明确定义與使用場景（https://chordprogressions.org/tools/piano-voicing-generator/ ）。
- 【文件明說】Voice leading：以「共同音保留、最小移動」為目標，可用 DP/Viterbi 對整進行式求解（範例：root position 總移動 156 vs 最佳化 23.6，同上 URL）。
- 【文件明說】可彈性約束的文献与實作：
  - Fluid Voicing Generator（Impro-Visor 延伸）：以「模擬 pianist 雙手」為參數化约束（每手 span、音數、音域、voice leading 加權）。https://hdl.handle.net/2027/spo.bbp2372.2016.033
  - Statistical Piano Reduction（arXiv 2018）：可彈性启发式「每手同時 ≤5 音、span <14 semitones」並討論其不完备。https://arxiv.org/abs/1808.05006
  - **pianoize**（開源）：文件化約束——每手 ≤7 鍵、span ≤12 度、跳進限制（19 semitones/0.2s、26/0.36s、>36 禁止）、不.cross hands、旋律在最高聲部；附 `check-arrangement` 驗證器。https://github.com/zeikar/pianoize
  - **piakura**（開源）：MIDI→兩手編曲，三難度層級，驗證 hand spans/notes per hand/fast leaps/crossed hands。https://github.com/anosatsuk124/piakura
  - Band-in-a-Box：商業規則式先驅（style patterns＋voice leading 模式：Transpose Only / Smooth / Riff Based）。https://nn.pgmusic.com/pgfiles/support/misc/manual/bandinabox_win_2021_printable_manual.pdf
- 【推論】對「chord-based piano accompaniment」，規則式 v1 可非常陽春且有效：LH＝根音（或根＋五度）＋低音域，RH＝triad/七和弦（drop2 或 close），每小節重復或 simple arpeggio pattern，and弦切換時做最小 voice leading；再加可彈性检查（span、手位）。這條路 determinism、可控、易除錯，适合作為長期專案的地基。

### D.2 學習式（升級選項）

- 【文件明說】**AccoMontage / AccoMontage2**（NYU Shanghai Music X Lab, ISMIR 2022）：
  - AccoMontage2 完整系统：lead melody → harmonization module（模板检索＋DP，三層 loss：note-chord 协和度、phrase-template、全曲连贯）→ accompaniment（phrase-level 检索＋VAE style transfer re-harmonization）。
  - 輸入需求：旋律 MIDI、key、mode、**phrase segmentation（手動）**、4/4 only。
  - 風格輸出：chord progression styles（Pop-standard/Pop-complex/Dark/R&B）×texture（密度×聲部數 4 級）。
  - 授權：**MIT**；碼 https://github.com/billyblu2000/AccoMontage2 ；論文 https://arxiv.org/abs/2209.00353 、https://archives.ismir.net/ismir2022/paper/000029.pdf
  - 備註：其 chord progression templates 資料集（5,762 首，自 Niko dataset 整理）有公開發布。
- 【文件明說】**D3PIA**（2026-02）：discrete denoising diffusion，lead sheet（piano-roll 表示）→鋼琴伴奏；POP909 上 chord accuracy 80.1%、chord similarity 93.6%、推論 1.7s/8 bars；主觀測試優於 Polyffusion 與 C&E-E。**未查到公開碼**。https://arxiv.org/abs/2602.03523
- 【文件明說】**Structured Multi-Track Accompaniment Arrangement via Style Prior Modelling**（NeurIPS 2024）：兩階段 lead sheet→piano→多軌 orchestration；VQ＋multi-stream Transformer。**未查到公開碼**。https://arxiv.org/html/2310.16334v4 、https://dl.acm.org/doi/10.5555/3737916.3741161
- 【文件明說】其他相关：Audio-to-Symbolic Arrangement via Cross-Modal Representation Learning（ICASSP 2022，audio→chord/melody→texture 生成，https://doi.org/10.1109/icassp43922.2022.9747884 ）；PiCoGen（見 F 節）。
- 【文件明說】評測指标（D3PIA 論文归纳）：OOK（out-of-key tone ratio）、CA（chord accuracy）、CS（chord similarity）、GS（grooving pattern similarity）。POP909 是標準 benchmark。
- 【推論】學習式模型普遍瓶頸：需要「旋律＋和弦→伴奏」配對資料（POP909 规模仅 909 首）、對輸入 cleanly 的 lead sheet 敏感、風格可控性不如規則式。長期專案可留 Phase 4 再評估 AccoMontage2（唯一有碼的完整系統）。

### D.3 Predictive / generative accompaniment realization：如何 condition on 脈絡（2026-12-21 補充）

> 回應「推測」角度第二部分：伴奏生成不是「把和弦翻譯成音」，而是「根據脈絡（和弦、旋律、風格、前小節）預測 pianist 在這裡會怎麼彈」。規則式與學習式的差異，就是「慣例先驗」與「學到的先驗」的差異。

- 【推論】兩種「推測」的定義：
  - **規則式＝慣例先驗（conventional prior）**：Band-in-a-Box style patterns（和弦×風格→預設伴奏音型，見 D.1）、AccoMontage 模板檢索（5,762 條和弦進行模板＋phrase-level 檢索）、voice leading DP。先驗來自人類慣例庫，本質是「最接近的慣例」的推論。
  - **學習式＝習得先驗（learned prior）**：神經網路從資料學「什麼後面常接什麼」的分布，推論時取樣/解碼。
- 【文件明說】各系統的 conditioning 輸入（「由前推現在」的「前」包含什麼）：

| 系統 | Conditioning 輸入 | 輸出 | 碼 |
|---|---|---|---|
| AccoMontage2（ISMIR 2022） | 旋律 MIDI＋key/mode＋手動 phrase segmentation＋風格標籤（Pop-standard/complex/Dark/R&B × texture 4 級） | 和弦進行＋帶紋理伴奏（DP：micro/meso/macro loss） | MIT |
| D3PIA（2026） | lead sheet（piano-roll 表示） | 離散擴散鋼琴伴奏 | 未查到 |
| Style Prior（NeurIPS 2024） | lead sheet | 兩階段 piano→多軌交響；disentangled style factors | 未查到 |
| **Structure-Aware Piano Accompaniment（2026-02）** | **前 8 小節＋lookahead 1 小節的 local window**＋section/phrase 結構向量＋功能調和（Roman numeral）＋旋律摘要（密度/音域/輪廓/節奏模板）＋可選關鍵字 prompt | 逐小節 style slots（力度/ articulation/節奏活性/tension/texture/register）→ pattern retriever（人類演奏corpus）＋能量函數（和弦可行性/結構角色/voice leading 連續性/風格/重複控制） | 未查到 |
| STAGE（ISMIR 2025） | 既有 mix 或 beat track（prefix conditioning，EnCodec tokens）＋文字 prompt | 音頻級 drums/bass stem（MusicGen-Small fine-tune；MoisesDB 240 首） | 未查到 |
| NY 鋼琴編排（Ziyu Wang 博士論文 2025） | 旋律＋完整和弦進行＋**前 2 小節伴奏**（history conditioning） | 16 小節鋼琴伴奏 continuations；主旋律休止時填入 secondary melody line | 論文（碼未 separately 確認） |
| APSIPA 2025 unpaired piano | lead sheet（旋律＋和弦）当 style-agnostic content anchor＋arranger style tokens | performance tokens（實測 token-based conditioning 最佳） | 未查到 |
| REMI-z unified arrangement（NeurIPS 2025） | instrument/content/**history（前段 tokens）** 三條件 | band arrangement、piano reduction、drum arrangement（any-to-any） | 論文 |
| ICYS（2010，即時） | jazz solo＋和弦符號；event-driven（在計算開始前就生成事件） | rhythm vector＋multivariate Gaussian chord model＋NN（voicing/voice leading/solo 互動） | 未查到 |
| RNN 即時爵士伴奏（2021） | lead sheet | 即時自適應伴奏（研究 RNN 對即興的適應性） | 未查到 |

  - 來源：https://arxiv.org/abs/2602.15074 、https://arxiv.org/abs/2504.05690 、https://ismir2025program.ismir.net/poster_269.html 、https://cs.nyu.edu/media/publications/Compressed_PhD_Thesis_Ziyu_Wang_26Aug2025.pdf 、https://www.apsipa.org/proceedings/2025/papers/APSIPA2025_P424.pdf 、https://proceedings.neurips.cc/paper_files/paper/2025/file/15a5d4408b2bb41b9f923d724bb943f3-Paper-Conference.pdf 、https://doi.org/10.30175/iwcamt.201011.0168 、https://pmc.ncbi.nlm.nih.gov/articles/PMC7907589/
- 【文件明說】Structure-Aware 論文明說其「由前推現在」設計理由：「accompanists strongly condition on what just happened (texture inertia, continuation of rhythmic motor) while also anticipating near-future harmonic events (cadences, section boundaries)」——所以用「前 8＋後 1」window。且其 planner 非自回歸產音符，而是預測離散 style slots 再檢索，論文称此分工 data-efficient 且 musically transparent；bidirectional encoder 等價於學習「高階 context-conditioned transition model」。
- 【推論】對本專案的含義：
  1. **v1 規則式也是一種推測**：pattern 庫（和弦×拍號×強度→音型）＋voice leading 就是「慣例先驗推論」；先走這條（D.1），但介面保留「style slot → 具體音符」的兩段式空間。
  2. **v2 可仿兩段式設計**：先預測逐小節 style/texture slots（小模型或規則），再檢索/填充具體音符——比直接自回歸生成音符更可控、可解釋（arXiv 2602.15074 的立場），也較不需要大資料集（POP909 只有 909 首）。
  3. **Harmonic rhythm 是可控維度**：harmonization 研究已把「和弦變換密度」做成使用者參數（AutoHarmonizer 的 RHYTHM_DENSITY，見 D.4）；伴奏音型密度/切分程度同理可做調整。
  4. 【推論】若走音頻路線（不出譜），STAGE 式「prefix conditioning 生成缺失 stem」是另一條路——直接 condition 在原 mix 上生成伴奏 stem；但那是「生成新音頻」不是「產譜」，與本專案目標不同，僅供參考。

### D.4 Automatic harmonization：「由旋律推測伴奏」的相鄰領域（2026-12-21 補充）

> 任務：單音旋律（無和弦）→ 推測和弦進行。反向任務為 chords→melody（melodization）。這個領域**本質全是推測**（無唯一正解），與本專案「伴奏譜」目標高度同構——差別只在輸入端是「偵測到的和弦」還是「旋律」。

- 【文件明說】為什麼是純推測：同一旋律有多種和聲方式；「the harmony implied by a melody (without accompaniment) could differ from the harmony of the accompaniment」（Temperley 2007，Frontiers 2017 論文引用）。https://www.frontiersin.org/journals/psychology/articles/10.3389/fpsyg.2017.00666/full
- 【文件明說】系統列表：

| 系統 | 方法 | 重點 | 碼/授權 | 來源 |
|---|---|---|---|---|
| Monophonic chord arrangement（2017） | DP＋chord n-gram＋chord-dependent GMM chroma＋key models | 單音音樂自動和聲配置；Viterbi 解碼＋n-best keys 排序 | 未查到 | https://doi.org/10.1109/icsiit.2017.29 |
| CGSM（2017） | BLSTM | lead sheet 資料庫訓練；key/拍號正規化特徵；比 HMM 提升 23.8%、比 DNN-HMM 提升 11.4%；用戶研究偏好 | 未查到 | https://arxiv.org/abs/1712.01011 |
| STHarm | 旋律音符→和弦直接映射 | 每小節兩和弦；僅適用 4/4 | 未查到 | 经 AutoHarmonizer 論文引用 |
| VTHarm | Key-aware variational Transformer | 捕捉更寬音樂脈絡與結構；同為每小節兩和弦、4/4 only | 未查到 | 同上 |
| Weighted pitch context vectors（ISMIR 2023） | **免訓練**：每音符建 pitch context vector→候選和弦清單＋強度→score function 找最優路徑 | 高度參數化、極Flexible；專家survey 結果正面 | 未查到 | https://archives.ismir.net/ismir2023/paper/000046.pdf |
| **AutoHarmonizer**（EURASIP JASMP 2024） | 神經＋密度控制 | **RHYTHM_DENSITY∈[0,1] 控制 harmonic density**；flexible harmonic rhythm；1,462 種和弦詞彙；Wikifonia 5,204 lead sheets 訓練 | **MIT** | https://github.com/sander-wood/autoharmonizer ；https://link.springer.com/article/10.1186/s13636-023-00314-6 ；https://arxiv.org/abs/2112.11122 |
| **MelodyT5**（ISMIR 2024） | 統一 score-to-score Transformer（ABC notation，bar patching） | MelodyHub 261,900 首旋律/1,067,747 task instances（harmonization 子集 41,984）；harmonization 上優於 STHarm：PCS 0.3274 vs 0.2343、MCTD 1.2080 vs 1.3125、CTnCTR 0.7108 vs 0.5963；技術棧較舊（Py3.7/torch1.13） | **MIT 碼＋HF 權重** | https://github.com/sanderwood/melodyt5 ；https://arxiv.org/abs/2407.02277 ；https://huggingface.co/sander-wood/melodyt5 |
| DeepChoir（ICASSP 2023） | Chord-conditioned melody harmonization | 旋律＋和弦進行→四部和聲 chorale；harmonicity 可調（對 D.1/D.3 的 voicing 也有參考價值） | **MIT** | https://github.com/sander-wood/deepchoir ；https://arxiv.org/abs/2202.08423 |
| Function Alignment（2025） | Adaptor 微調（music-for-music） | Nottingham 1,020 首，melody↔chord 雙向；CTnCTR 0.9484 > MelodyT5 0.8463 | 未查到 | https://arxiv.org/abs/2506.15548 |
| FlexChord（2025，IJMSTA） | 多目標優化（**免訓練**） | Style-specific（少至一首範例曲即為風格條件）；處理 cadence/voice leading；全曲長度＋全域結構 | 未查到 | https://www.comp.nus.edu.sg/~leowwk/papers/ijmsta2025.pdf |
| SentHYMNent（KDD 2024） | 情緒驅動＋compositional principles | 可解釋；計算成本低 | 未查到 | https://doi.org/10.1145/3637528.3671626 |
| 其他（2024–2025） | Rhythmic complexity 可控（latent regularization，AIMC 2024）；diffusion-inspired MLM（非自回歸、固定時間網格）；HarmonyTok（tokenization 比較，17k lead sheets）；emotion-driven（旋律變體＋功能表徵） | — | — | https://aimc2024.pubpub.org/pub/m2ub7gup ；https://www.mdpi.com/2076-3417/15/17/9513 ；https://www.mdpi.com/2078-2489/16/9/759 ；https://arxiv.org/abs/2407.20176 |

- 【文件明說】資料集：**Nottingham**（~1,020 首民謠，旋律＋和弦；MelodyT5/Function Alignment 標準測試集）；**Wikifonia** lead sheets（6,675→過濾後 5,204；AutoHarmonizer 訓練集）；**Hooktheory HLSD**（15,440 MIDI 首/另一研究過濾後 16,110；多篇 2024–2025 論文共用）；**CMD**（Chord Melody Dataset；STHarm/VTHarm）；**Chordified**（DeepChoir）；**MelodyHub** harmonization 子集（41,984 instances）。
- 【文件明說】評估指標：六個通用指標 **CHE/CC/CTD/CTnCTR/PCS/MCTD**（chord histogram entropy、chord coverage、chord tonal distance、chord tone to non-chord tone ratio、pitch consonance score、melody-chord tonal distance）＋和聲節奏指標 **HRC/HRHE/CBS**（chord beat strength）。【文件明說】AutoHarmonizer 論文自己承認：這些指標「not meant to be an all-encompassing evaluation of chord progression quality, as such assessments are inherently intricate and subjective」——呼應 G 章「推測層無客觀 ground truth」。
- 【文件明說】音頻層的 implied harmony（從單音旋律補完隐含和聲）：Frontiers 2017 的 GrFNN（gradient frequency neural network）pitch memory 模型——以音頻短期記憶的 cohesion/inhibition 區分和弦音與非和弦音；在 Mozart 七首奏鳴曲（405 個 chord spans、29% 非和弦音）上，和弦音的 trace prolongation 顯著較長（420 vs 76 ms），分段處理（每个 chord span 獨立跑）進一步改善；論文明說目前只是 feature extractor、不是完整系統，且「旋律隐含的和聲可能與伴奏的和聲不同」。https://www.frontiersin.org/journals/psychology/articles/10.3389/fpsyg.2017.00666/full
- 【推論】對本專案的用法（直接對應「推測未明確彈出的伴奏」）：
  1. **低信心段落補完**：和弦偵測在稀疏伴奏/清唱段落信心低時，用偵測到的旋律推和弦填補——MelodyT5/AutoHarmonizer 皆 MIT、可本地跑；输出應標記「inferred」與「detected」來源（見 G.4）。
  2. **QC 信号**：用 CTnCTR/PCS 計算偵測和弦序列與旋律的协和度，自动标记可疑段落送人工複核。
  3. **DeepChoir 式選項**：旋律＋和弦→四部和聲，可当「chorale 風格」伴奏 texture 選項。
- 【未查到】STHarm/VTHarm/CGSM 的官方碼；Function Alignment/FlexChord/SentHYMNent/Structure-Aware（2602.15074）/STAGE 的碼。

---

## E. 端到端管線與既有實作

### E.1 開源專案

- **oh-sheet**（https://github.com/oh-sheet-team/oh-sheet ，MIT）：
  - 【文件明說】YouTube URL/音訊→（可選 Demucs 分離）→Basic Pitch 轉譜→beat tracking/tempo/key→**兩手編排（melody→RH，bass+harmony→LH）**→humanize→music21→MusicXML＋LilyPond→PDF/MusicXML/MIDI。
  - 【文件明說】碼中另有：chord recognition（模板＋HMM，输出 chord events）、`chords.mid` 输出、AMT-APC cover mode（MIT，misya11p/amt-apc，pianistic cover）、Pop2Piano path（已 deprecated）。
  - 定位：主要產出「獨奏/兩手鋼琴譜」，**不是** chord-sheet/accompaniment 專屬產品；【推論】但其 chord recognition 模組與 engraving 链可借用。
- **Sheet Sage / SheetSage2 / SheetSage2-Refined**：見 C 節——最接近「任意歌→chords＋melody lead sheet」的開源端到端；權重 NC。
- 【未查到】以「chord/accompaniment 譜」為明確目標的完整開源專案（音訊→和弦譜→伴奏 MIDI→PDF）——這個 gap 存在，【推論】正是本專案的機會。

### E.2 商業服務（公開資訊范围）

- **Chordify**（https://chordify.net ）：和弦專屬服务。【文件明說】技術 blog：spectrogram→深度神經網絡（chord network＋beat/downbeat network）；早期版本用 Haskell 的 **HarmTrace**（開源，https://hackage.haskell.org/package/HarmTrace ）＋NNLS chroma＋Western tonal harmony 模型选和弦；用户编辑会回训模型。https://chordify.net/pages/technology-algorithm-explained/ 、https://ismir2015.ismir.net/LBD/LBD42.pdf
- **Klangio**（https://klang.io ）：多乐器轉譜＋「Chords are detected automatically and shown as chord symbols above the notes」；有 lead sheet 模式、API（含 source separation、beat tracking）。https://klang.io/transcription-studio/
- **Songscription**（https://www.songscription.ai ）：chord finder（上傳音訊→和弦符號叠在譜上＋piano roll）；lead sheet 输出＝旋律單譜＋和弦符號；piano cover 可選難度。公開文件未披露模型細節；「Detection can miss, especially on dense or unusual harmony」。https://www.songscription.ai/chord-finder 、https://www.songscription.ai/blog/get-chords-for-any-song
- 【推論】商業產品的共同模式：和弦偵測＋beat tracking＋對齊到譜面＋**可编辑 UI 補救錯誤**（Chordify/Songscription 皆強調）——這提示自建管線也應預留「人工校訂」环节或输出可编辑格式（MusicXML/ABC）。

### E.3 建議自建管線（起點）

```
任意音訊 (mp3/wav/YouTube)
  │  ffmpeg → mono, 22.05k/44.1k
  ▼
[1] Demucs (htdemucs_ft) → vocals / drums / bass / other stems   (MIT 碼; 權重授權見下方警告)
  ▼
[2] Beat This! → beats / downbeats / tempo                        (MIT 碼+權重)
  ▼
[3] Key estimation → madmom CNN 或 S-KEY 或由和弦序列推導
  ▼
[4] 和弦偵測（多路）:
    a. full mix        → BTC large_voca
    b. other + bass    → BTC large_voca
    c. drums-removed   → BTC large_voca
    集成/選擇 (mir_eval 逻辑 + 樂理規則) → Viterbi/HMM 平滑 → snap 到 beat 網格 → key-aware spelling
    低信心段落 → 用旋律 harmonization 補和弦（MelodyT5/AutoHarmonizer，見 D.4；標記 inferred）
    输出: LAB/JSON [(start, end, chord, source), ...]   source = detected | inferred
  ▼
[5] (選配, lead sheet 用) 旋律: vocals stem → Basic Pitch / SheetSage2 melody
  ▼
[6] 伴奏實現（規則式 v1）:
    chords + beat grid → voicing (LH root/5th, RH triad drop2) → voice leading → 可彈性檢查
    → pretty_midi/music21 MIDI
    (v2 升級：先預測逐小節 style slot 再檢索音型的兩段式設計，見 D.3)
  ▼
[7] 刻譜: music21 → MusicXML → (MuseScore CLI / LilyPond) PDF
  ▼
[8] 評估回路: mir_eval chord metrics (McGill Billboard 子集) + 人工聆聽
```

- 【重要警告】【文件明說】Demucs 碼為 MIT，但**權重授權不明**（訓練含 MUSDB 研究限定資料；作者明說無法釐清；6-source 變體likely CC-NC-BY）。https://pypi.org/project/demucs/ 【推論】研究/個人使用無虞；商用需法務评估或改用授權明確的分離模型（如 Mel-Band Roformer 生态，權重授權亦需逐一確認）。
- 【推論】[4] 的「多路集成」起步可簡化为：先只跑 full mix＋other+bass 兩路，手動比較再决定是否需要 LLM/規則選擇器。
- 【推論】MVP 順序建議：[2]→[4a]→[6]→[7] 最小闭环先通，再逐步加 stem、加旋律、加評估自動化。

---

## F. 獨奏譜（stretch）可行性

- 【文件明說】oh-sheet 已 Demonstrate「任意歌→兩手鋼琴譜 PDF」的開源完整链（見 E.1），但本質是「轉譜＋規則兩手分配」，對 dense mix 的轉譜品質是瓶頸（Basic Pitch 對單一 stem 最好、對全混音噪聲多）。
- 【文件明說】研究方向：
  - **PiCoGen**（2024）：兩階段——先用 SheetSage 抽 lead sheet（旋律＋和弦），再以 decoder-only Transformer 生成鋼琴 cover token 序列；聲稱在 pop/blues/disco 上與 Pop2Piano 相比有競爭力或更好，hip-hop 較差（因 lead sheet 抽取品質）。https://arxiv.org/html/2407.20883
  - Audio-to-Symbolic Arrangement（ICASSP 2022）：audio→chord/melody→texture 生成（https://doi.org/10.1109/icassp43922.2022.9747884 ）。
  - POP909 資料集本身即為「piano arrangement generation」任務設計（見 A.3）。
- 【推論】可行性判斷：
  1. 獨奏譜＝旋律抽取＋伴奏編排＋ engraving；其中**旋律抽取與編排品質**是比和弦偵測更难的子題（全混音 AMT 噪聲、兩手分配、踏板、難易度控制）。
  2. 與伴奏譜管線的**前端重疊度高**（分離、beat、key、chords、engraving 全复用），估 70–80%。
  3. 建議：**不要現在放棄，但排後**。等伴奏譜（chords→piano part）稳定、有評估回路後，獨奏譜是在同一管線加「melody stem 轉譜＋兩手整合」的新模块；oh-sheet 的 arrange/humanize 模組可当参考實作。

---

## G. Detection vs Inference：轉錄與預測的張力（2026-12-21 補充）

> 本章明確處理「推測/預測」角度：伴奏譜不只是「記錄實際彈了什麼」（detection/transcription），還包含「推理該怎麼彈」（inference/prediction）。A.6（和弦的序列推論）與 D.3/D.4（預測式伴奏、harmonization）是本章的技術基礎。

### G.1 區分

| | 偵測/轉錄（Detection） | 推測/預測（Inference） |
|---|---|---|
| 問題 | 實際彈/唱了什麼？ | 「應該」怎麼彈？ |
| Ground truth | 存在於音訊中（人工標注是近似） | 無唯一正解 |
| 典型任務 | 和弦偵測、旋律抽取、beat/key 追蹤 | Harmonization、voicing 選擇、伴奏生成、和弦補完 |
| 評估 | 幀級/音符級客觀對比（MIREX、mir_eval） | 統計指標（CHE/CTnCTR/PCS…）＋人類評測 |
| 錯誤性質 | 辨識錯誤（可與 GT 對比） | 規範性選擇（多條路都「對」） |

- 【文件明說】Harmonization 是一对多：「the same melody can be harmonized in many different ways」；「the harmony implied by a melody (without accompaniment) could differ from the harmony of the accompaniment」（Temperley 2007，Frontiers 2017 論文引用）。https://www.frontiersin.org/journals/psychology/articles/10.3389/fpsyg.2017.00666/full
- 【文件明說】连「偵測」端標注也有主觀性：ISMIR 2025 poster 討論 consonance-based 和弦評估指標與 annotator subjectivity 爭議。https://ismir2025program.ismir.net/poster_268.html

### G.2 本管線各環節各屬何者

- **和弦偵測（A）＝含推論成分的偵測**：聲學證據（chroma/CQT）＋序列先驗（轉移機率/key）——純觀察不足以致歧義消解（A.6）。MIREX 把它当偵測評（對比人工標注），但標注本身有主觀性。
- **旋律抽取（B）＝偵測**：演唱者確實唱了那些音；困難来自複音與非和弦音，不是「無正解」。
- **Lead sheet（C）＝偵測＋編排**：旋律與和弦是偵測的，但「用哪個八度記、怎么拼譜（spelling）」是推測。
- **Harmonization（D.4）＝純推測**：旋律→和弦，無唯一答案。
- **伴奏實現（D.1–D.3）＝純推測**：原錄音可能根本沒有鋼琴聲部；「伴奏譜」本質是**規範性產物（normative artifact）**而非描述性產物——同一和弦進行有無限多種正確 voicing/pattern 選擇。
- **獨奏譜（F）＝混合**：彈哪些音是轉錄（偵測），雙手怎么分配、怎么填充是編排推測。

### G.3 「補完隐含和聲／推測未明確彈出的伴奏」——有哪些方法明确处理

- 【文件明說】符號域（旋律→和聲）：harmonization 整個領域即此事（D.4）；ISMIR 2023 免訓練 pitch context vectors 法；2017 monophonic chord arrangement（DP＋key model）。
- 【文件明說】音頻域：implied harmony estimation（Frontiers 2017 GrFNN，仍是 feature extractor 階段、非完整系統）；STAGE（ISMIR 2025）——condition 在既有 mix 上生成 drums/bass stem，字面意義的「補出沒有彈出的伴奏」（但輸出是音頻非譜）。https://arxiv.org/abs/2504.05690
- 【文件明說】 continuations/填充：NY 論文鋼琴編排——給旋律＋和弦＋前 2 小節伴奏，模型續生成且「 fills in a secondary melody line when the lead melody is at rest」。https://cs.nyu.edu/media/publications/Compressed_PhD_Thesis_Ziyu_Wang_26Aug2025.pdf
- 【推論】本專案对应设计：和弦偵測低信心時用 harmonization 補完並標記「inferred」；產品層提供可编辑 UI（E.2 商業模式皆如此），因為推測結果無客觀 ground truth、需要人工终审。

### G.4 設計原則（推論）

1. **分層**：偵測層輸出「證據＋信心分數」，推測層在證據上做規範性決策；兩層可分離、可個別替換（換和弦模型不影響 voicing engine）。
2. **信心驱动**：高信心→直接 voicing；低信心→harmonization 補完＋人工複核標記。
3. **評估分層**：偵測層用 MIREX/mir_eval 客觀指標；推測層用統計指標＋人工聆聽，不假裝有客觀 ground truth（harmonization 論文自己承認指標主觀性，見 D.4）。
4. **來源標記**：输出譜上每個和弦/音符可追溯「detected」或「inferred」——這是伴奏譜特有的品質信号；商業產品可编辑 UI 本質就是這個原則的人機介面版。

---

## H. 建議管線與起點（濃縮版）

1. **Week 1 環境**：Python 3.11 venv；`pip install torch librosa demucs beat-this basic-pitch mir-eval music21 pretty_midi transformers`；ffmpeg 装好。跳過 madmom/Essentia。
2. **Week 1–2 跑通和弦**：用 `puar-playground/btc-chord`（HF）對 3–5 首熟悉的歌输出和弦序列，肉眼检查；再跑 Beat This! 拿 beat grid。
3. **Week 2–4 建評估回路**：下载 McGill Billboard 2.0 LAB（公開 2012 部分），自行取得對應音訊，用 mir_eval 算 Root/MajMin/Sevenths；比較 full mix vs other+bass vs 去鼓 三路。【注意】这一步是「文件明說」的標準做法，但音訊取得需自負 copyright 责任。
4. **Month 2 伴奏實現 v1**：規則式 voicing＋voice leading＋可彈性檢查→MIDI→music21→MusicXML/PDF。
5. **Month 3+**：加旋律（vocals stem→Basic Pitch）、加 lead sheet 输出、評估自動化、考慮 SheetSage2/ChordFormer/AccoMontage2 升级。

---

## I. 建議學習/研究路線图

### 階段 0：地基（1–2 週）
- 讀：mir_eval chord API 文件（理解 Root/MajMin/Sevenths/segmentation 怎么算）、Harte 和弦記譜法（MIREX 標準）、McGill Billboard 標注格式（ddmal.ca 頁面的 format 說明）。
- 做：環境搭建＋BTC HF 包裝跑通＋Beat This! 跑通。
- 里程碑：對任意一首歌輸出「和弦序列＋beat grid」的 CLI。

### 階段 1：和弦品質（2–6 週）
- 讀：BTC 論文（https://arxiv.org/abs/1907.02698 ）、ChordFormer 論文（https://arxiv.org/abs/2502.11840 ）、MIREX 2025/2026 結果頁、APSIPA 2025 源分離前置論文；**脈絡建模：Aalto 2025 global-context 論文（https://aaltodoc.aalto.fi/handle/123456789/135582 ）與 Korzeniowski 論文（chord sequence models），見 A.6**。
- 做：McGill Billboard 評估回路；三路（full mix/other+bass/去鼓）對比实验；HMM/Viterbi 平滑與 beat snapping 實作。
- 里程碑：在 Billboard 2012 子集上 MajMin ≥ 75%、有可重現的評估腳本。

### 階段 2：伴奏譜產品化（1–2 月）
- 讀：Fluid Voicing Generator 論文、pianoize/piakura 的约束文件、POP909 論文。
- 做：規則式 voicing engine v1（含可彈性檢查）；music21 engraving；輸出 PDF＋MusicXML＋MIDI。
- 里程碑：端到端「音訊→和弦譜 PDF」對 10 首歌稳定可用；人工校订清单产出。

### 階段 3：旋律與 lead sheet（2–3 月）
- 讀：Sheet Sage 論文（https://arxiv.org/abs/2212.01884 ）、SheetSage2 技術報告（https://arxiv.org/html/2610.05336 ）、mir_eval melody 文件。
- 做：vocals stem→Basic Pitch 旋律链；lead sheet 組裝（beat 量化＋key spelling）；与 SheetSage2 输出对比。
- 里程碑：「音訊→lead sheet（旋律＋和弦）」输出；與 SheetSage2 的 ABC 输出做 A/B。

### 階段 4：升级与 stretch（3 月後）
- 選項 A：和弦模型升级——ChordFormer 自建（有碼有權重）或 SheetSage2-Refined（注意 NC 授權）。
- 選項 B：學習式伴奏——AccoMontage2（MIT，需 phrase segmentation 前置）。
- 選項 C：獨奏譜——oh-sheet 风格兩手编排＋PiCoGen 思路。
- **選項 D：推測層（inference layer）——用 MelodyT5/AutoHarmonizer/DeepChoir（皆 MIT）做低信心段落和弦補完＋CTnCTR/PCS QC；見 D.4/G 章**。
- 里程碑：依 A/B/C/D 各做 spike 再决定投入。

### 持续關注
- MIREX ACE 年賽結果（https://music-ir.org/mirex/wiki/2026:Audio_Chord_Estimation_Results ）——年度 SOTA 風向球。
- SheetSage 系列後續（A2LS 含 lyrics；MERT-v2 生態）。
- 和弦評估方法論爭議（annotator subjectivity、 consonance-based metrics，見 ISMIR 2025 poster https://ismir2025program.ismir.net/poster_268.html ）。

---

## J. 缺口與不確定性（明說）

1. **「ECMA」與「CCMA」**：均未查到对应實體；判断分别指 MIREX ACE 與 ChoCo/Chords1217 之类，待用户確認。
2. **Mel-RoFormer 官方 melody 權重**：論文指向開源生態，但未确认官方 weights 直接发布。
3. **D3PIA、Style Prior Modelling、SLASH、MuQ-BTC、MD1、YK1**：均未查到公開程式碼/權重（僅論文或 system description）。
4. **Demucs 權重授權**：作者明说无法釐清（MUSDB 研究限定資料＋Meta 內部資料）；商用风险未解。
5. **音訊取得**：所有和弦資料集不含音檔；评估需自行取得音訊，copyright 责任自負。
6. **oh-sheet 的和弦模块品質**：模板＋HMM 實作（非 DL SOTA），实际準確率无公開量化数据。
7. **Chordify/Klangio/Songscription 内部模型**：公開資訊僅到「DNN＋beat tracking＋alignment」層級，無論文/模型细节。
8. **MIREX 2026 的 ChordyV-ACE**：分數异常低（Billboard2013 MajMin 37.58），原因未深查（可能為 metric synchronization 問題）。
9. 【推論】所有「Pop/rock 全混音」分數（~80% MajMin）不等於「任意歌」体验；爵士/古典/密集編制上分數显著下滑（JSIR/JAAH 結果），產品需定義風格范围或做風格路由。
10. **STHarm/VTHarm/CGSM 官方碼**：未查到（僅論文引用或 arXiv）；對照組：AutoHarmonizer/MelodyT5/DeepChoir 皆 MIT 且碼＋權重公開（https://github.com/sander-wood/autoharmonizer 、https://github.com/sanderwood/melodyt5 、https://github.com/sander-wood/deepchoir ）。
11. **Structure-Aware Piano Accompaniment（arXiv 2602.15074）、STAGE（arXiv 2504.05690）、Function Alignment（arXiv 2506.15548）、FlexChord、SentHYMNent**：論文詳細但均未查到公開碼。
12. **推測層缺乏客觀評估**：harmonization 指標（CHE/CTnCTR…）被論文自己承認「inherently intricate and subjective」；音頻級 implied harmony 無標準 benchmark（僅 Mozart 405 chord spans 的小規模實驗，Frontiers 2017）——本專案的「推測品質」最終得靠人工聆聽＋可编辑 UI 把關（見 G.4）。

---

## K. 參考資料（URL 清單）

### 和弦偵測
- MIREX 2025 ACE Results: https://music-ir.org/mirex/wiki/2025:Audio_Chord_Estimation_Results
- MIREX 2026 ACE Results: https://music-ir.org/mirex/wiki/2026:Audio_Chord_Estimation_Results
- MIREX 2026 ACE Task: https://music-ir.org/mirex/wiki/2026:Audio_Chord_Estimation
- MIREX ace-results (evaluation code): https://github.com/ismir-mirex/ace-results
- mir_eval: https://mir-eval.readthedocs.io/
- BTC paper: https://arxiv.org/abs/1907.02698 ；repo: https://github.com/jayg996/BTC-ISMIR19 ；HF: https://huggingface.co/puar-playground/btc-chord
- ChordFormer paper: https://arxiv.org/abs/2502.11840 ；repo: https://github.com/mwaseemrandhawa/ChordFormer
- ISMIR2019 Large-Vocab baseline: https://github.com/music-x-lab/ISMIR2019-Large-Vocabulary-Chord-Recognition
- SLASH (MIREX 2026): https://chordict.com/labs/slash-mirex-2026.pdf
- wu-ensemble (MIREX 2025): https://futuremirex.com/portal/wp-content/uploads/2025/audio-chord-estimation/wu-ensemble.pdf
- MuQ: https://github.com/tencent-ailab/MuQ ；paper: https://arxiv.org/abs/2501.01108
- MusicFM/ByteDance foundation model: https://arxiv.org/abs/2311.03318
- LLM CoT + MSS: https://arxiv.org/abs/2509.18700
- APSIPA 2025 source separation preprocessing: https://www.apsipa.org/proceedings/2025/papers/APSIPA2025_P307.pdf
- Ko chord-transcription (MSS 反例): https://ko28.github.io/chord-transcription/
- ISMIR 2025 consonance-based ACE: https://ismir2025program.ismir.net/poster_268.html
- Deep Chroma Extractor: http://fdlm.github.io/post/deepchroma/
- madmom: https://github.com/CPJKU/madmom ；install issues: https://github.com/CPJKU/madmom/issues/523
- Beat This!: https://github.com/CPJKU/beat_this
- omnizart: https://github.com/Music-and-Culture-Technology-Lab/omnizart ；docs: https://music-and-culture-technology-lab.github.io/omnizart-doc/
- Essentia chords tutorial: https://essentia.upf.edu/tutorial_tonal_chords.html ；installing: https://essentia.upf.edu/installing.html ；Win issue: https://github.com/MTG/essentia/issues/1495
- score7: https://github.com/KTCrisis/score7
- mirflex: https://github.com/amaai-lab/mirflex
- ChordMini: https://github.com/ptnghia-j/chordmini
- Chordify technology: https://chordify.net/pages/technology-algorithm-explained/ ；HarmTrace: https://hackage.haskell.org/package/HarmTrace

### 資料集
- McGill Billboard: https://ddmal.ca/research/The_McGill_Billboard_Project_(Chord_Analysis_Dataset)/
- Isophonics: https://isophonics.net/datasets.html
- ChoCo: https://github.com/smashub/choco ；paper: https://www.nature.com/articles/s41597-023-02410-w
- POP909: https://github.com/music-x-lab/POP909-Dataset ；https://zenodo.org/records/4245366
- mirdata loaders: https://github.com/mir-dataset-loaders/mirdata

### 旋律抽取
- mir_eval melody: https://mir-eval.readthedocs.io/stable/api/melody.html
- Basic Pitch: https://github.com/spotify/basic-pitch
- PESTO: https://github.com/SonyCSLParis/pesto ；paper: https://arxiv.org/abs/2508.01488
- Mel-RoFormer: https://arxiv.org/abs/2409.04702
- HANet: https://github.com/wwsjj/HANet
- MCSSME: https://doi.org/10.1609/aaai.v38i1.27790
- MIR-1K: http://mirlab.org/dataset/public/MIR-1K.zip
- unmixlabs credits (licensing summary): https://www.unmixlabs.com/credits

### Lead sheet / 端到端
- Sheet Sage: https://github.com/chrisdonahue/sheetsage ；paper: https://arxiv.org/abs/2212.01884
- SheetSage2: https://huggingface.co/m-a-p/SheetSage2 ；report: https://arxiv.org/html/2610.05336
- SheetSage-A2LS: https://arxiv.org/abs/2612.28192
- SheetSage-A2S: https://arxiv.org/abs/2608.06165
- SheetSage2-Refined: https://huggingface.co/anime-song/SheetSage2-Refined
- Weil & Sikora 2009 lead sheets: https://archives.ismir.net/ismir2009/paper/000118.pdf
- oh-sheet: https://github.com/oh-sheet-team/oh-sheet
- Klangio: https://klang.io/transcription-studio/
- Songscription chord finder: https://www.songscription.ai/chord-finder
- Songscription vs Klangio: https://www.songscription.ai/blog/songscription-vs-klangio

### 伴奏實現
- AccoMontage: https://arxiv.org/html/2108.11213v1 ；AccoMontage2: https://arxiv.org/abs/2209.00353 ；repo: https://github.com/billyblu2000/AccoMontage2 ；demo: https://billyyi.site/accomontage2/
- D3PIA: https://arxiv.org/abs/2602.03523
- Style Prior Modelling: https://arxiv.org/html/2310.16334v4
- Audio-to-Symbolic Arrangement: https://doi.org/10.1109/icassp43922.2022.9747884
- PiCoGen: https://arxiv.org/html/2407.20883
- Fluid Voicing Generator: https://hdl.handle.net/2027/spo.bbp2372.2016.033
- Statistical Piano Reduction: https://arxiv.org/abs/1808.05006
- pianoize: https://github.com/zeikar/pianoize
- piakura: https://github.com/anosatsuk124/piakura
- Piano voicing generator (voicing styles): https://chordprogressions.org/tools/piano-voicing-generator/
- Band-in-a-Box manual: https://nn.pgmusic.com/pgfiles/support/misc/manual/bandinabox_win_2021_printable_manual.pdf
- Demucs: https://pypi.org/project/demucs/ ；https://github.com/adefossez/demucs
- ZFTurbo MSS training (Mel-Band Roformer 等): https://github.com/zfturbo/music-source-separation-training

### Context-aware / 序列和弦建模（A.6、G 章）
- Harmony Transformer (ISMIR 2019): https://archives.ismir.net/ismir2019/paper/000030.pdf
- Korzeniowski dissertation (JKU 2018, chord sequence models): https://www.cp.jku.at/research/papers/Korzeniowski_dissertation_2018.pdf
- Aalto 2025 thesis (global context, beat-synchronous transformer decoding): https://aaltodoc.aalto.fi/handle/123456789/135582
- Key-dependent HMMs (TASLP): https://doi.org/10.1109/TASL.2007.914399
- DNN-LSTM-CRF: https://doi.org/10.1145/3243250.3243270
- Duration + harmonic language models: https://doi.org/10.5281/zenodo.1492335
- Simultaneous chord + local key estimation: https://doi.org/10.1080/09298215.2014.917684
- BACHI (boundary-aware symbolic chord recognition): https://arxiv.org/abs/2510.06528
- Attend to Chords (TISMIR 2021): https://doi.org/10.5334/tismir.65
- ACE review (IEEE TASLP 2014): https://doi.org/10.1109/taslp.2013.2294580

### Automatic harmonization / 推測式生成（D.4、G 章）
- MelodyT5: https://arxiv.org/abs/2407.02277 ；https://github.com/sanderwood/melodyt5 ；https://huggingface.co/sander-wood/melodyt5 ；MelodyHub: https://huggingface.co/datasets/sander-wood/melodyhub
- AutoHarmonizer: https://arxiv.org/abs/2112.11122 ；https://link.springer.com/article/10.1186/s13636-023-00314-6 ；https://github.com/sander-wood/autoharmonizer
- DeepChoir: https://arxiv.org/abs/2202.08423 ；https://github.com/sander-wood/deepchoir
- CGSM (BLSTM chord generation): https://arxiv.org/abs/1712.01011
- Function Alignment (Nottingham melody↔chord): https://arxiv.org/abs/2506.15548
- FlexChord (style-specific, optimization-based): https://www.comp.nus.edu.sg/~leowwk/papers/ijmsta2025.pdf
- SentHYMNent (KDD 2024): https://doi.org/10.1145/3637528.3671626
- Rhythmic complexity controllable (AIMC 2024): https://aimc2024.pubpub.org/pub/m2ub7gup
- Pitch context vectors (ISMIR 2023, training-free): https://archives.ismir.net/ismir2023/paper/000046.pdf
- HarmonyTok (tokenization comparison): https://www.mdpi.com/2078-2489/16/9/759
- Diffusion-inspired MLM (non-AR harmony): https://www.mdpi.com/2076-3417/15/17/9513
- Emotion-driven harmonization: https://arxiv.org/abs/2407.20176
- Monophonic chord arrangement (DP + key): https://doi.org/10.1109/icsiit.2017.29
- Chord recommendation for melodic lines: https://doi.org/10.1007/s11042-016-3984-z
- Implied harmony (GrFNN pitch memory): https://www.frontiersin.org/journals/psychology/articles/10.3389/fpsyg.2017.00666/full

### 脈絡条件式伴奏生成（D.3、G 章）
- Structure-Aware Piano Accompaniment (style planning + pattern retrieval): https://arxiv.org/abs/2602.15074
- STAGE (prefix-conditioned stemmed accompaniment, ISMIR 2025): https://arxiv.org/abs/2504.05690 ；https://ismir2025program.ismir.net/poster_269.html
- Transformer-Based Unpaired Piano Accompaniment (APSIPA 2025): https://www.apsipa.org/proceedings/2025/papers/APSIPA2025_P424.pdf
- Unifying Symbolic Music Arrangement (REMI-z, NeurIPS 2025): https://proceedings.neurips.cc/paper_files/paper/2025/file/15a5d4408b2bb41b9f923d724bb943f3-Paper-Conference.pdf
- ICYS (interactive jazz comping, 2010): https://doi.org/10.30175/iwcamt.201011.0168
- RNN real-time jazz accompaniment (2021): https://pmc.ncbi.nlm.nih.gov/articles/PMC7907589/
- NY PhD thesis (Ziyu Wang, history-conditioned piano arrangement): https://cs.nyu.edu/media/publications/Compressed_PhD_Thesis_Ziyu_Wang_26Aug2025.pdf
