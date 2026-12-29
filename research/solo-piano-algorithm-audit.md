# PianoStudio「聲音 → 鋼琴音符 → 獨奏譜」全管線算法盤點、改進建議與關鍵決策清單

> 建立日期：2026-12-28
> 目標定位：盤點 `PianoStudio` 現有從音訊轉成鋼琴音符的完整管線，聚焦**「產出真正可彈、好聽的雙行鋼琴獨奏譜（2-Staff Grand Staff Piano Solo / Piano Cover）」**，結合 2025–2026 前沿算法提出升級路線與動手前需拍板的關鍵決策點。

---

## 一、最核心的結構性發現：現有雙軌其實「缺了一條真正的標準獨奏譜管線」

盤點 [`pianosheet/track_a.py`](../pianosheet/track_a.py)、[`pianosheet/track_b.py`](../pianosheet/track_b.py) 與 [`pianosheet/simplify.py`](../pianosheet/simplify.py) 後，最關鍵的問題不是單一模型不夠新，而是**面對一般歌曲時，現有產物中並沒有一份「完整、好聽的標準鋼琴獨奏譜」**：

1. **Track A（[`pianosheet/track_a.py`](../pianosheet/track_a.py)）只在「輸入本身就是純鋼琴獨奏」時才是獨奏譜**：
   - 若輸入是**含鋼琴的流行歌**（如 Adele *Someone Like You*、Rihanna *Stay*），BS-RoFormer 抽出的只有**原曲背後的鋼琴伴奏軌**——**完全沒有人聲主旋律**。單獨彈 Track A 聽起來是卡拉 OK 伴奏，而非鋼琴獨奏（Piano Cover）。
   - 若輸入是**無鋼琴的流行／搖滾／電子歌**，分離軌能量低於 `NO_PIANO_RMS_GATE`（[`pianosheet/piano_sep.py`](../pianosheet/piano_sep.py)），轉出來的只剩電吉他或合成器串音（bleed）。
2. **Track B（[`pianosheet/track_b.py`](../pianosheet/track_b.py)）產出的是「單行 Lead Sheet」與「三行彈唱譜（Vocal + Piano Accomp）」**：
   - [`arrange_accompaniment`](../pianosheet/arrange.py) 的右手只負責彈和弦伴奏（除前奏／間奏外不含主旋律），預設使用者會自己開口唱或看第三行 Vocal 譜。
3. **唯一產出「主旋律＋伴奏」雙行獨奏譜的 `simplify_solo`（[`pianosheet/simplify.py`](../pianosheet/simplify.py)）只有極簡兒童級，且有明顯邏輯缺口**：
   - `PROFILES` 只有 `solo_novice`（右手單音、左手全小節單根音）與 `solo_beginner`（右手 8 分網格單音、左手四分音符根五交替），**完全沒有 `solo_standard` / `solo_concert`（標準／原曲風鋼琴獨奏編曲）**。
   - **前奏／間奏右手空白 Bug**：在 `simplify_solo`（`pianosheet/simplify.py` 約 L390–406）中，只要 `bp.vocal_notes` 非空，`raw_melody` 就**只取 `vocal_notes` 而完全丟棄 `bp.ins_notes`**——導致前奏、間奏、尾奏的器樂主旋律在獨奏譜右手變成整段休止符！
   - **雙軌資訊未融合**：即使 [`pianosheet/ui.py`](../pianosheet/ui.py) 在 `mode="both"` 同時跑完了 Track B（拿到精準人聲旋律＋段落＋和弦）與 Track A（拿到原曲真實鋼琴伴奏音型），兩者從未被融合成一份「右手唱主旋律＋雙手保留原曲鋼琴伴奏靈魂」的獨奏譜。

> [!IMPORTANT]
> 要把「任何聲音 → 鋼琴獨奏譜」做好，必須同時解決兩件事：
> 1. **純鋼琴／有鋼琴音軌的「轉錄 → 記譜（Audio-to-Score）」精度**（消滅串音幽靈音、支援三連音與琶音摺疊、不斷裂的雙聲部分譜）。
> 2. **一般歌曲的「主旋律＋原曲織度／和聲 → 雙手獨奏編曲（Audio-to-Piano-Cover）」能力**（融合 Track A 原琴音型與 Track B 主旋律，或從多軌轉錄縮編為兩手獨奏）。

---

## 二、現有管線五階段逐層算法盤點與弱點診斷

```mermaid
flowchart LR
    A["輸入音訊 (獨奏 / 帶鋼琴混音 / 無鋼琴混音)"] --> S1["① 分離與特徵抽取<br/>piano_sep.py / ss2_adapter.py"]
    S1 --> S2["② 音符轉錄 AMT<br/>transkun_adapter.py / SheetSage2"]
    S2 --> S3["③ 拍網與節奏量化<br/>piano_quantize.py (固定 1/16 網格)"]
    S3 --> S4["④ 雙手分譜與獨奏編曲<br/>hand_split.py / arrange.py / simplify.py"]
    S4 --> S5["⑤ 記譜雕刻與指法踏板<br/>engrave.py / fingering.py"]
```

### 階段 ①：音源分離與多樂器特徵抽取
- **現有實作**：
  - [`pianosheet/piano_sep.py`](../pianosheet/piano_sep.py) 使用 `BS-Roformer-SW.ckpt`（6-stem）分離 `piano.wav`，並以全曲單一 `NO_PIANO_RMS_GATE` 判斷是否有鋼琴。
  - [`pianosheet/ss2_adapter.py`](../pianosheet/ss2_adapter.py) 使用 `SheetSage2`（MERT 特徵）抽取單音 `vocal_notes`、單音 `ins_notes`、和弦與段落。
- **算法弱點**：
  1. **6-stem 頻譜串音（Guitar / Synth / Rhodes Bleed）**：單次 6-stem 分離在滿編副歌時，刷弦吉他與合成器殘留會漏進 `piano.wav`，直接變成下游譜面上的幽靈音符。
  2. **全曲單一 RMS 比率誤判局部鋼琴段落**：許多流行歌「主歌純鋼琴、副歌全電吉他」，全曲平均 RMS 被拉低；反之無鋼琴曲的吉他串音可能跨過低門檻。
  3. **非鋼琴曲的律動與對位完全流失**：`SheetSage2` 把整個樂團伴奏壓成每小節 1～2 個和弦標籤，原曲 Bass 切分線條、吉他分解音型與鼓組輕重拍（groove）全部消失。

### 階段 ②：音訊轉音符事件（AMT）
- **現有實作**：
  - [`pianosheet/transkun_adapter.py`](../pianosheet/transkun_adapter.py) 跑 `Transkun V2`（Neural Semi-CRF，含 onset/offset/velocity/CC64 pedal），再用固定門檻 `min_velocity=20`、`min_dur_s=0.045` 過濾。
- **算法弱點**：
  1. **`Transkun V2` 本身已是乾淨獨奏鋼琴 SOTA，但後處理是「樂理盲（Harmony-blind）」的一刀切**：固定 `min_velocity=20` 無法區分「力度 28 的真實和弦內弱奏音」與「力度 32 的鼓組／吉他串音半音雜訊」。
  2. **特殊鋼琴音色與高殘響環境魯棒性單一**：`Transkun V2` 主要建構於 MAESTRO（Yamaha Disklavier 平台鋼琴）；遇到直立琴、Felt Piano、老舊高殘響錄音或電鋼琴時，單一模型較易漏音或誤觸發。
  3. **人聲旋律直轉鋼琴缺乏「器樂語法轉換（Idiomatic Vocal-to-Piano Adaptation）」**：歌手唱一句歌詞常在同一個音高上連續發 5～8 個字（同音連唱），直接轉成鋼琴右手音符會變成生硬的「機關槍單音連敲」。

### 階段 ③：拍網建立與節奏量化（Performance MIDI → Score Timing）
- **現有實作**：
  - [`pianosheet/piano_quantize.py`](../pianosheet/piano_quantize.py) 與 `time_to_slot`（[`pianosheet/ss2_adapter.py`](../pianosheet/ss2_adapter.py)）將真實秒數在小節內做線性內插後，直接 `round()` 到固定 **每拍 4 格（16 分音符，`SLOTS_PER_BEAT = 4`）**。
  - 無 `SheetSage2` 時由 `build_measures_from_beats` 呼叫 `Beat This! (dbn=False)`。
- **算法弱點（目前影響獨奏譜譜面乾淨度的頭號瓶頸）**：
  1. **完全無法表示三連音（Triplets）與 `12/8`、`6/8` 拍細分**：所有三連音都被硬塞進 16 分音符格點，變成「附點十六分＋十六分」或破碎切分音，視譜極痛苦且聽感走樣。
  2. **不懂「琶音滾奏（Rolled Chords）」、「旋律延遲落鍵（Melody Lag）」與「裝飾倚音（Grace Notes）」**：真人獨奏常把一個和弦由下往上在 60–110ms 內滾奏出來，或右手主音比左手低音晚 40ms 彈出；線性 `round()` 會把它們拆成不同 `slot_on`，產生大量 16 分休止符與錯位碎音。
  3. **`Beat This! (dbn=False)` 在自由速度（Rubato）古典或慢歌易鎖錯倍速／半速**：缺少拍號與音符密度聯合的動態規劃（DBN / CRF）約束。

### 階段 ④：雙手分譜（Hand Split）與獨奏編曲（Solo Arrangement）
- **現有實作**：
  - Track A 用 `split_hands_dp`（[`pianosheet/hand_split.py`](../pianosheet/hand_split.py)）對每個 `slot_on` 枚舉切分點，再用 `allocate_two_voices_per_hand` 分配每手最多 2 聲部。
  - Track B 用 `arrange_accompaniment`（[`pianosheet/arrange.py`](../pianosheet/arrange.py)）的 DP 和弦轉位 + 段落固定模板。
- **算法弱點**：
  1. **`split_hands_dp` 的 DP 狀態是「無記憶持續音」的**：DP 轉移成本（`pianosheet/hand_split.py` 約 L355–361）只算「上一個發聲點與這一個發聲點的手部平均音高距離」，**完全不知道上一拍按住還沒放開的長音是否還在手裡**！結果選出來的切分常與持續音衝突，迫使後處理用 8 輪迴圈硬砍長音（`trimmed_cross`）或丟音（`dropped_guard`）。
  2. **缺少「主旋律保護（Melody-First Protection）」**：裁切超跨度音符時只看單一時刻的 `velocity`，可能保留高音裝飾音卻把處於中音區的真正主旋律砍掉。
  3. **獨奏編曲織度過於單薄機械**：缺乏鋼琴獨奏最核心的三種手法：
     - 右手「旋律＋和聲內聲部（RH Melody + Voice-2 Chord Tones / 3rds & 6ths）」；
     - 左手「分解十度／阿爾貝蒂／根-五-八度流動琶音（1-5-8 / 1-5-10 Arpeggio）」（因靜態跨度鎖死 `<= 12` 半音，沒區分「同時按下的和弦跨度」與「靠延音踏板接力的分解琶音跨度」）；
     - 樂句呼吸處的過門填音（Phrase-end Fill-ins）。

### 階段 ⑤：記譜雕刻、踏板與指法
- **現有實作**：[`pianosheet/engrave.py`](../pianosheet/engrave.py) + [`pianosheet/fingering.py`](../pianosheet/fingering.py)。
- **算法弱點**：
  1. **跨小節雙聲部連音被強制截斷**：`hand_split.py` Pass 3 為了避開 `music21` 單一 Stream 混排的 tie 問題，把有內聲部伴奏伴隨的跨小節旋律長音全部在小節線砍斷（`barline_capped`），破壞獨奏旋律線條。
  2. **踏板與強弱記號缺席**：`Transkun V2` 已算出高品質 CC64 踏板區間，和弦切換點也已知，但 MusicXML 沒輸出 `Ped.` 踏板記號與段落強弱（`mp` / `mf` / `f`）。

---

## 三、2025–2026 前沿算法對照：哪些值得引進、哪些不該盲換？

| 任務環節 | 現有方案 | 2025–2026 候選新算法 | 評估結論與取捨建議 |
|---|---|---|---|
| **純鋼琴音符轉錄 (Solo Piano AMT)** | **Transkun V2** (ISMIR 2024, Semi-CRF, 含 velocity + pedal) | **Aria-AMT** (ICLR 2025, Whisper 架構 seq2seq, Apache-2.0)<br>**Score-Informed Velocity Transformer** (2025–2026) | **保留 Transkun V2 為主力，不建議換掉**（Aria-AMT 不預測延音踏板，而踏板對鋼琴獨奏譜至關重要）。可引進 `Aria-AMT` 作為**高殘響／非標準鋼琴音色的雙模型共識過濾**，並在 Transkun 後加**和聲感知去噪層**。 |
| **混音分離 vs 多軌直轉** | **BS-Roformer-SW** (6-stem) + **SheetSage2** | **Mel-Band RoFormer** (兩階段分離+去殘響)<br>**MuScriptor** (Kyutai/Mirelo, 2026-07, 開源權重+MIT 推論碼, 多樂器直轉)<br>**YourMT3+ / MIROS** (2025 AMT Challenge 冠軍系) | **極高價值升級點**：對無鋼琴或複雜編曲歌曲，**MuScriptor** 能直接從混音轉出 Bass、Guitar、Strings、Piano、Vocal 多軌 MIDI，解決 `SheetSage2` 丟失伴奏律動與對位音型的根本瓶頸。 |
| **演奏 MIDI → 樂譜節奏量化 (PM2S)** | 小節線性內插 + **固定 1/16 硬 `round()`** | **DuET** (`wei-zeng98/DuET`, 2026-10 開源，專接 `Transkun V2` 後的 Dual-Encoder Transformer，含流行鋼琴譜 `Gangqinpu` 訓練)<br>**LCM-12 (二連+三連) Beat-DP + 琶音摺疊** | **投資報酬率最高的升級點**！DuET 原生就是為 `Transkun V2 → DuET → MusicXML` 設計的；若要零新模型依賴、100% 確定性，先升級為 **LCM-12 節奏樹 DP + Rolled-Chord 摺疊** 即可消除 80% 譜面碎休止符與三連音崩壞。 |
| **流行歌 → 鋼琴獨奏編曲 (Piano Cover Generation)** | `simplify_solo` 規則單音極簡譜 | **Etude** (arXiv:2509.16522, 2025–2026, `Extract → strucTUralize → DEcode` 拍網鎖定生成)<br>**Cross-Modal Style Q-Former** (arXiv:2608.03050)<br>**MidiBERT Semi-Supervised Piano Reduction** (arXiv:2512.21324)<br>*(註：舊版 `Pop2Piano` 僅 4-beat 視窗、結構鬆散且無手跨度保證，不適合直接出譜)* | 端到端黑箱生成模型常產出「好聽但手彈不了或記譜混亂」的 MIDI；最適合 `PianoStudio` 嚴格品管哲學（`violations == 0`）的是 **「雙軌融合編曲引擎（Hybrid Fusion DP）」** 或 **「多軌轉錄 → 帶可彈性約束的 Symbolic Reduction」**。 |

---

## 四、聚焦「產出獨奏譜」的三條演算法升級路線

### 路線 A（零新模型依賴、立即可落地）：打造真正的 `Standard Piano Solo` 雙軌融合獨奏引擎
直接在現有 Python 架構新增 `pianosheet/solo_arrange.py`（並擴充 `PROFILES` 加入 `solo_standard` / `solo_concert`），一次補齊所有歌曲的獨奏譜：

1. **全曲連續主旋律軌縫合與鋼琴語法化（Idiomatic Melody Builder）**：
   - 自動縫合 `SheetSage2` 的 `vocal_notes`（有人聲小節）與 `ins_notes` / Track A 最高音線（前奏、間奏、尾奏與人聲長休止空檔），徹底修掉前奏空白問題。
   - **同音連唱去碎化（Repeated-Note Coalescing）**：偵測歌手在同一音高上的密集短音節（如連續 16 分同音），在非強拍處自動合併為附點／八分音符或轉化為輕巧的鄰音裝飾。
2. **雙軌智慧融合（Hybrid Track A + Track B Fusion，針對有鋼琴原曲）**：
   - 逐小節計算分離鋼琴軌的諧波能量置信度；在有真實鋼琴的小節，將 **RH Voice 1 鎖定為主旋律**，再把 `Transkun V2` 轉出的原曲鋼琴音符濾除與主旋律碰撞的音（距離主旋律 `≤ 2` 半音或高於主旋律的伴奏音下移八度／剔除），透過 DP 分配至 **LH（低音與分解伴奏）** 與 **RH Voice 2（主旋律下方的和弦內填音）**。
3. **無鋼琴曲的「多層次獨奏織度引擎（Rich Solo Texture Engine）」**：
   - 依段落能量自動切換專業鋼琴獨奏織度：
     - **Intro / Verse**：左手 `1–5–8` 或 `1–5–9/10`（搭配踏板標記的流動分解琶音，瞬時手跨度仍 `≤ 12`）＋ 右手單音旋律（強拍偶加六度／三度雙音柔化）。
     - **Pre-Chorus / Bridge**：左手八分音符推進低音 ＋ 右手 `Voice 1` 旋律與 `Voice 2` 拍點內聲部和弦音交替（旋律長音拍尾自動補上經過音 Fill-in）。
     - **Chorus**：左手八度重低音切分律動（參考原曲低頻 onset 能量包絡對齊鼓／貝斯重拍）＋ 右手旋律八度加厚或飽滿柱式和弦頂音（Chord-Melody Voicing，確保旋律永遠在和弦最高音 `max(RH) == melody_pitch`，手跨度嚴格 `≤ 12`）。

### 路線 B（純算法精度升級）：升級量化器、和聲去噪與雙手分譜 DP
1. **和聲與拍點雙重感知去幽靈音（Harmonic-Metric Note Denoiser）**：結合當下小節和弦與調內音階計算每個音符的置信分數 $S = w_v \cdot \text{vel} + w_d \cdot \log(\text{dur}) + w_h \cdot \mathbb{I}(\text{in\_chord\_or\_scale}) + w_m \cdot \text{on\_beat}$，精準剔除混音分離殘留的非和聲低力度幽靈音。
2. **升級 `SLOTS_PER_BEAT = 12`（LCM-12 拍網）+ 琶音滾奏摺疊（Rolled-Chord Folder）**：量化前先將 `< 90 ms` 單向滾奏和弦摺疊至同一拍點並標記 `<arpeggiate>`；`< 65 ms` 鄰接碎音轉為倚音；每拍以 12 細分格跑 Viterbi DP 自動擇優「八分／十六分」與「三連音」。
3. **帶持續音記憶的雙手分譜 DP + 完整雙 `stream.Voice` 跨小節連音 + `Ped.` 踏板記號**：把持續按住的長音納入 `split_hands_dp` 狀態，並在 `engrave.py` 建立完整獨立的 `Voice 1` / `Voice 2` 以保留跨小節旋律連音線。

### 路線 C（新模型整合進階路線）：引入 `DuET`（PM2S）與 `MuScriptor`（多軌轉錄）
1. **接上 [`DuET`](https://github.com/wei-zeng98/DuET)（2026-10）**：直接吃 `Transkun V2` 產出的演奏 MIDI 與音訊特徵，由 Dual-Encoder Transformer 預測真實記譜拍點、拍號與音符時值。
2. **接上 [`MuScriptor`](https://github.com/muscriptor/muscriptor)（2026-07）**：對無鋼琴混音直接抽出多軌 MIDI（Vocal + Bass + Guitar + Strings + Keys），再餵入可彈性約束獨奏縮編器，還原原曲招牌吉他 Riff、弦樂對位與貝斯 Groove。

---

## 五、三條升級路線效益與成本總結表

| 升級路線 | 新增大型模型？ | 解決的核心痛點 | 對「產出獨奏譜」的直接價值 | 工程複雜度 |
|---|---|---|---|---|
| **路線 A：雙軌融合＋專業獨奏編曲引擎 (`solo_standard`)** | **零新增模型**（複用 Transkun V2 + SheetSage2） | 補齊標準獨奏譜缺口、修掉前奏空白、消除人聲同音狂敲、融合原曲鋼琴伴奏與人聲旋律、生成 Chord-Melody 與分解伴奏 | **最高（從「只有伴奏或兒歌單音譜」升級為「完整可演奏 Piano Cover 獨奏譜」）** | 中 |
| **路線 B：和聲去噪 + LCM-12 三連音／琶音量化 + 記憶型分譜與踏板** | **零新增模型** | 消滅混音串音幽靈音、支援三連音與滾奏琶音、消除 16 分碎休止符、保留跨小節雙聲部旋律長音、印出踏板線 | **高（大幅提升純鋼琴與帶鋼琴曲轉譜的譜面乾淨度與音樂性）** | 中 |
| **路線 C：引進 `DuET` 量化模型 / `MuScriptor` 多軌轉錄** | **需新增 PyTorch 權重**（約 0.5–2 GB） | Rubato 自由速度曲的神經級記譜量化（DuET）；無鋼琴搖滾／電音曲的真實多樂器 Riff 與對位抽取（MuScriptor） | **中高（突破規則量化與單一 Lead Sheet 的資訊上限）** | 中高 |

---

## 六、動手前需要思考與拍板的關鍵決策點（Decision Checklist）

在正式進入設計規格與寫程式前，建議先針對以下 **7 個關鍵問題** 想清楚取捨，這會直接決定後續架構怎麼切：

### 1. 你的主力音源場景是什麼？（決定先做路線 A、B 還是 C）
- [ ] **場景偏「一般流行歌／YouTube MV 轉鋼琴獨奏」**：應優先做 **路線 A**，因為目前最大的痛點是「沒有鋼琴獨奏編曲層」，換再強的轉錄模型也生不出原曲沒有的雙手獨奏織度。
- [ ] **場景偏「純鋼琴錄音／別人的 Piano Cover 音檔直轉譜」**：應優先做 **路線 B（量化與分譜升級）** 或 **路線 C（`DuET` Spike）**，因為音符已經在音檔裡，痛點在於三連音、滾奏琶音、碎休止符與左右手聲部切分。

### 2. 「獨奏譜」的難度分級與手跨度／踏板邊界要開到哪裡？
- [ ] **難度檔位設計**：除了現有的 `solo_novice`（啟蒙）與 `solo_beginner`（初學），是否要新增兩個主力檔位——例如 **`solo_standard`（中階好上手流行獨奏：右手旋律偶加雙音＋左手流動分解和弦）** 與 **`solo_concert`（進階原曲風 Piano Cover：右手和弦頂音旋律＋內聲部填音＋左手八度切分）**？
- [ ] **「瞬時跨度」vs「踏板接力分解跨度」規則**：目前 `check_playability` 硬性限制單手 `span <= 12`（八度）。在真實鋼琴獨奏裡，「同時按下的柱式和弦」必須 `≤ 12` 半音，但左手最經典好聽的 **`1–5–10` 分解十度琶音（如 `C2 → G2 → E3`）** 是靠轉指＋延音踏板接力完成的（同一瞬間按住的音跨度從未超過八度）。是否要在 `check_playability` 區分「同時按下跨度 `≤ 12`」與「踏板延音分解跨度 `≤ 16`」？

### 3. 雙軌融合時，「忠於原曲鋼琴」與「主旋律突出度」衝突時誰讓誰？
- [ ] 當一首歌本身有鋼琴伴奏（Track A）又有人聲主旋律（Track B）時，若原曲鋼琴伴奏音高剛好撞到或高於人聲旋律：
  - **方案 α（旋律絕對優先）**：在人聲發聲期間，任何高於主旋律或距離主旋律 `≤ 2` 半音的原曲伴奏音一律壓低八度或剔除，保證右手最高音（Topline）永遠是清晰的主旋律。
  - **方案 β（呼吸式對話）**：人聲唱歌時伴奏讓位至旋律下方；一旦人聲進入長音維持或樂句休止，立刻放行 Track A 的原曲高音鋼琴過門（Fill-in）浮上來。

### 4. 人聲旋律轉鋼琴右手時，「對齊歌詞」與「鋼琴好聽度」如何兼顧？
- [ ] 歌手常在同一音高連唱多個字（同音連敲）。若將弱拍同音合併成附點或長音，鋼琴獨奏聽起來會自然非常多，但**音符數量會少於歌詞字數**：
  - 是否在「純獨奏譜模式」預設啟用**同音連唱合併與鋼琴語法化**，而當使用者開啟「顯示歌詞／彈唱對照」時才保留逐字音符（或將多字合併掛載在同一長音下）？

### 5. 節拍網格（Grid）要不要從 `SLOTS_PER_BEAT = 4` 全域升級為 `12`？
- [ ] 要支援**三連音（Triplets）**，工程上有兩條路：
  - **全域 `SLOTS_PER_BEAT = 12`**：八分（6）、十六分（3）、八分三連音（4）全部是精確整數，數學與 DP 最乾淨；但需評估對既有 `lyrics_dp.py`、`sync_map.json` 與歷史測試快照的相容層。
  - **維持 `SLOTS_PER_BEAT = 4` + 局部拍內 Tuplet 容器**：對既有程式碼與快取零破壞，只在量化器判定某拍為三連音時產生局部三等分子拍。

### 6. Windows 可攜版（`PianoStudio.exe`）的模型體積、推論耗時與授權底線
- [ ] **可攜版體積與速度預算**：目前單一環境加模型快取已約 10–12 GB。你希望下一階段維持**「零新增大型權重」**（路線 A + B 純演算法升級，推論時間幾乎不增加），還是願意為更強的自由速度量化／無鋼琴多軌抽取再納入 0.5–2 GB 的新模型（路線 C：`DuET` / `MuScriptor`）？
- [ ] **開源授權檢查**：專案目前因 `SheetSage2`（CC BY-NC 4.0）定調為個人非商業使用；若未來有商業化或公開散佈可攜版的打算，引進任何新模型權重前都必須先卡授權條款。

### 7. 如何用「不靠耳朵的客觀指標」驗收新的獨奏譜算法？
- [ ] 延續專案在 `Docs/project-state.md` 建立的客觀驗證紀律（不依賴主觀聽感驗收），動手前應先釘死獨奏譜的自動評估指標：
  1. **全曲主旋律覆蓋率（Full-Song Topline Recall）**：在人聲段與前奏／間奏器樂段，獨奏譜右手最高音涵蓋原曲主旋律音高的比例（直接防堵前奏空白或主旋律被伴奏淹沒）。
  2. **譜面節奏碎裂率（16th-Rest Fragmentation Rate）**：孤立 16 分休止符與異常短碎音佔總音符數的比例（量化器越聰明，碎裂率越低）。
  3. **可彈性零違規（Playability Violations = 0）**：雙手不交叉、同時按下手指數 `≤ 5`、瞬時手跨度合規、MusicXML/MIDI round-trip 100% 通過。
  4. **織度對比度與伴奏律動吻合度（Section Contrast & Bass Onset Alignment）**：副歌與主歌的音符密度／音域寬度比值，以及左手重音與原曲低頻能量峰值的對齊率。
