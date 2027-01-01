# PianoStudio「聲音 → 鋼琴音符 → 獨奏譜」全管線算法盤點、改進建議與關鍵決策清單

> 建立日期：2026-12-29
> 目標定位：盤點 `PianoStudio` 現有從音訊轉成鋼琴音符的完整管線，聚焦**「產出真正可彈、好聽的雙行鋼琴獨奏譜（2-Staff Grand Staff Piano Solo / Piano Cover）」**，結合 2025–2026 前沿算法提出升級路線與動手前需拍板的關鍵決策點。

---

## 一、最核心的結構性發現：現有雙軌其實「缺了一條真正的標準獨奏譜管線」

盤點 [`pianosheet/track_a.py`](../pianosheet/track_a.py)、[`pianosheet/track_b.py`](../pianosheet/track_b.py) 與 [`pianosheet/simplify.py`](../pianosheet/simplify.py) 後，最關鍵的問題不是單一模型不夠新，而是**面對一般歌曲時，現有產物中並沒有一份「完整、好聽的標準鋼琴獨奏譜」**：

1. **Track A（[`pianosheet/track_a.py`](../pianosheet/track_a.py)）只在「輸入本身就是純鋼琴獨奏」時才是獨奏譜**：
   - 若輸入是**含鋼琴的流行歌**（如 Adele *Someone Like You*、Rihanna *Stay*），BS-RoFormer 抽出的只有**原曲背後的鋼琴伴奏軌**——**完全沒有人聲主旋律**。單獨彈 Track A 聽起來是卡拉 OK 伴奏，而非鋼琴獨奏（Piano Cover）。
   - 若輸入是**無鋼琴的流行／搖滾／電子歌**，分離軌能量低於 `NO_PIANO_RMS_GATE`（[`pianosheet/piano_sep.py`](../pianosheet/piano_sep.py) L312–325）時僅會產生低能量警示（warning），Track A 仍會照常執行 `Transkun V2`（[`pianosheet/track_a.py`](../pianosheet/track_a.py) L231–234），不會中止或自動切換至 Track B，因此轉出來的只剩電吉他或合成器串音（bleed）。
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
  - [`pianosheet/piano_sep.py`](../pianosheet/piano_sep.py) 使用 `BS-Roformer-SW.ckpt`（6-stem）分離 `piano.wav`，並以全曲單一 `NO_PIANO_RMS_GATE`（L312–325）於低能量時輸出警示（不中止流程，亦不自動切換 Track B；見 [`pianosheet/track_a.py`](../pianosheet/track_a.py) L231–234）。
  - [`pianosheet/ss2_adapter.py`](../pianosheet/ss2_adapter.py) 使用 `SheetSage2`（MERT 特徵）抽取單音 `vocal_notes`、單音 `ins_notes`、和弦與段落。
- **算法弱點**：
  1. **6-stem 頻譜串音（Guitar / Synth / Rhodes Bleed）**：單次 6-stem 分離在滿編副歌時，刷弦吉他與合成器殘留會漏進 `piano.wav`，直接變成下游譜面上的幽靈音符。
  2. **全曲單一 RMS 比率誤判局部鋼琴段落**：許多流行歌「主歌純鋼琴、副歌全電吉他」，全曲平均 RMS 被拉低；反之無鋼琴曲的吉他串音可能跨過低門檻。
  3. **非鋼琴曲的律動與對位完全流失**：`SheetSage2` 把整個樂團伴奏壓成每小節 1～2 個和弦標籤，原曲 Bass 切分線條、吉他分解音型與鼓組輕重拍（groove）全部消失。

### 階段 ②：音訊轉音符事件（AMT）
- **現有實作**：
  - [`pianosheet/transkun_adapter.py`](../pianosheet/transkun_adapter.py) 跑 `Transkun V2`（Neural Semi-CRF，含 onset/offset/velocity/CC64 pedal），再用固定門檻 `min_velocity=20`、`min_dur_s=0.045` 過濾。
- **算法弱點**：
  1. **`Transkun V2` 在乾淨獨奏鋼琴上已具備成熟的 onset / offset / velocity / CC64 轉錄能力，但後處理是「樂理盲（Harmony-blind）」的一刀切**：固定 `min_velocity=20` 無法區分「力度 28 的真實和弦內弱奏音」與「力度 32 的鼓組／吉他串音半音雜訊」（至於其與新候選模型的相對精度，仍需在相同資料集上實測比較）。
  2. **特殊鋼琴音色與高殘響環境魯棒性單一**：`Transkun V2` 主要建構於 MAESTRO（Yamaha Disklavier 平台鋼琴）；遇到直立琴、Felt Piano、老舊高殘響錄音或電鋼琴時，單一模型較易漏音或誤觸發。
  3. **人聲旋律直轉鋼琴缺乏「器樂語法轉換（Idiomatic Vocal-to-Piano Adaptation）」**：歌手唱一句歌詞常在同一個音高上連續發 5～8 個字（同音連唱），直接轉成鋼琴右手音符會變成生硬的「機關槍單音連敲」。

### 階段 ③：拍網建立與節奏量化（Performance MIDI → Score Timing）
- **現有實作**：
  - [`pianosheet/piano_quantize.py`](../pianosheet/piano_quantize.py) 與 `time_to_slot`（[`pianosheet/ss2_adapter.py`](../pianosheet/ss2_adapter.py)）將真實秒數在小節內做線性內插後，直接 `round()` 到固定 **每拍 4 格（16 分音符，`SLOTS_PER_BEAT = 4`）**。
  - 無 `SheetSage2` 時由 `build_measures_from_beats` 呼叫 `Beat This! (dbn=False)`。
- **算法弱點（目前影響獨奏譜譜面乾淨度的頭號瓶頸）**：
  1. **無法表示簡拍三連音（Triplets），且 `Beat This!` fallback 強制輸出 `x/4` 拍號**：固定 1/16 網格（每四分音符 4 格、八分音符 2 格）本身可精確表示 `6/8`（12 格）與 `12/8`（24 格），[`pianosheet/ss2_adapter.py`](../pianosheet/ss2_adapter.py) L300–306 也已支援 `meter_den == 8`。真正的問題有二：(a) **簡拍三連音**（每拍三等分 = 4/3 格）無法準確落格，被迫硬塞進 16 分音符格點，變成「附點十六分＋十六分」或破碎切分音，視譜痛苦且聽感走樣；(b) 現有 `Beat This!` fallback（[`pianosheet/piano_quantize.py`](../pianosheet/piano_quantize.py) L91、L106、L134、L155、L161）將 `meter_den` 寫死為 `4`，會把 6 拍群組輸出成 `6/4` 或退回 `4/4`，容易誤判複合拍。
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
  1. **特定雙聲部情況下的跨小節連音被截斷**：`hand_split.py` Pass 3（L265–296）為了避開 `music21` 10.5.2 跨小節線 tie 問題，並非截斷所有跨小節長音，而是當「同譜表於 `s_on < o < b_end` 之間有其他新發聲點」或「雙聲部同時跨越同一條小節線（僅保留較晚起音／Voice 1 的聲部，截斷另一聲部）」時會強制在小節線砍斷（`barline_capped`），在伴奏密集時仍會切斷獨奏旋律線條。
  2. **踏板與強弱記號缺席**：`Transkun V2` 已算出高品質 CC64 踏板區間，和弦切換點也已知，但 MusicXML 沒輸出 `Ped.` 踏板記號與段落強弱（`mp` / `mf` / `f`）。

---

## 三、2025–2026 前沿算法對照：哪些值得引進、哪些不該盲換？

| 任務環節 | 現有方案 | 2025–2026 候選新算法 | 評估結論與取捨建議 |
|---|---|---|---|
| **純鋼琴音符轉錄 (Solo Piano AMT)** | **Transkun V2** (ISMIR 2024, arXiv:2404.09466, Semi-CRF, 含 velocity + pedal) | **Aria-AMT** (`EleutherAI/aria-amt` seq2seq 模型：程式碼 `Apache-2.0`，但公開 checkpoint `piano-medium-double-1.0.safetensors` 託管於標示 **`CC BY-NC-SA 4.0`** 的 `loubb/aria-midi` dataset repo；配套資料集論文 **Aria-MIDI** 發表於 ICLR 2025, arXiv:2504.15071) | **暫保留 Transkun V2 為主力，待實測與授權核實後再決定是否替換或並用**。Aria-AMT 的 tokenizer 與訓練目標明確包含 note 與 `pedal-on` / `pedal-off` tokens，應依實際公開 checkpoint、輸出格式與相同測試集，重新比較兩者的音符與踏板輸出品質；若考慮引入，須分開核實程式碼（`Apache-2.0`）與 checkpoint（`loubb/aria-midi` `CC BY-NC-SA 4.0`）授權。實測前可先將 `Aria-AMT` 列為高殘響／非標準鋼琴音色的對照候選，並在 Transkun 後加和聲感知去噪層（待驗證假設）。 |
| **已有譜的力度校正 (Score-Informed Velocity Refinement)** | 無（現行管線直接採用 Transkun V2 輸出之 velocity） | **Score-Informed Velocity Transformer** (*Score-Informed Transformer for Refining MIDI Velocity in Automatic Piano Transcription*, arXiv:2508.07757, 2025, ~1M 參數後處理模組) | **不可取代獨立 AMT 模型**：此方法需以**已有樂譜（reference score）**作為條件輸入來校正上游 AMT 產出的 MIDI velocity，屬於「已有譜時的力度精修後處理」，不適用於無譜音訊直轉 MIDI；僅在未來建立「對齊現有樂譜」或二次重算表現力模式時具參考價值。 |
| **混音分離 vs 多軌直轉** | **BS-Roformer-SW** (6-stem) + **SheetSage2** | **Mel-Band RoFormer** (arXiv:2310.01809 / 2409.04702，兩階段分離+去殘響)<br>**MuScriptor** (Kyutai/Mirelo, 2026-07, MIT 推論碼 + **CC BY-NC 4.0 非商用 open-weight 權重與輸出限制**；`medium` ~1.23 GB、`large` F32 ~5.1–5.47 GB，多樂器直轉)<br>**MIROS**（2025 AMT Challenge Rank 1 冠軍，arXiv:2603.27528）與 **YourMT3+**（Rank 2 亞軍，arXiv:2407.04822） | **高潛力待驗證升級點（非商用權重限定）**：對無鋼琴或複雜編曲歌曲，**MuScriptor** 預期能直接從混音轉出 Bass、Guitar、Strings、Piano、Vocal 多軌 MIDI，作為改善 `SheetSage2` 丟失伴奏律動與對位音型的候選方案；實際精度、推論耗時及 **CC BY-NC 4.0** 權重／輸出授權與體積成本需先做 Spike 評估。 |
| **演奏 MIDI → 樂譜節奏量化 (PM2S)** | 小節線性內插 + **固定 1/16 硬 `round()`** | **DuET** (`wei-zeng98/DuET`, arXiv:2610.21467, 2026-10, MIT 程式碼 + **CC BY-NC 4.0 非商用 open-weight 權重**；Note–Frame Dual-Encoder Transformer，原生吃 performance MIDI，音訊輸入時可選配 `Transkun V2` 前端，含流行鋼琴譜 `Gangqinpu` 訓練)<br>**LCM-12 Beat-DP + 琶音摺疊**（**本計畫提出之規則式演算法**，非外部論文模型） | **優先 Spike 候選點（實際效益待基準量測）**：DuET 論文在流行鋼琴 `Gangqinpu` 報告了明顯改善，但在古典 `ASAP` 上 MUSTER 誤差僅由 `11.30%` 降至 `11.22%`——足以支持做流行獨奏譜 Spike，尚不足以證明它能單獨解決整體轉譜品質。若優先零新模型依賴、100% 確定性方案，可導入本計畫提出之 **LCM-12 節奏樹 DP + 隨 tempo 正規化的 Rolled-Chord 摺疊**，預期可減少譜面碎休止符與簡拍三連音錯位（具體降幅待建立客觀基準後實測，屬待驗證假設）。 |
| **流行歌 → 鋼琴獨奏編曲 (Piano Cover Generation)** | `simplify_solo` 規則單音極簡譜 | **Etude** (arXiv:2509.16522, 2025, `Extract → strucTUralize → DEcode` 拍網鎖定生成)<br>**BOSSA / Cross-Modal Style Q-Former** (arXiv:2608.03050, 2026)<br>**Semi-Supervised BERT Piano Reduction** (arXiv:2512.21324, 2025)<br>*(註：舊版 `Pop2Piano` 僅 4-beat 視窗、結構鬆散且無手跨度保證，不適合直接出譜)* | 端到端黑箱生成模型常產出「好聽但手彈不了或記譜混亂」的 MIDI；較符合 `PianoStudio` 規則品管哲學（`rule-based violations == 0`，見 [`pianosheet/arrange.py`](../pianosheet/arrange.py) L342–399）的候選方向為 **「雙軌融合編曲引擎（Hybrid Fusion DP）」** 或 **「多軌轉錄 → 帶規則式可彈性約束的 Symbolic Reduction」**（效果待驗證）。 |

---

## 四、聚焦「產出獨奏譜」的三條演算法升級路線

### 路線 A（零新模型依賴、立即可落地）：打造真正的 `Standard Piano Solo` 雙軌融合獨奏引擎
直接在現有 Python 架構新增 `pianosheet/solo_arrange.py`（並擴充 `PROFILES` 加入 `solo_standard` / `solo_concert`），補齊一般流行歌的標準雙行獨奏譜編曲能力（註：無鋼琴原曲仍以和弦與織度規則編配為主，無法僅靠規則引擎還原原曲招牌吉他 Riff 或複雜多樂器對位）：

1. **全曲連續主旋律軌縫合與鋼琴語法化（Idiomatic Melody Builder）**：
   - 自動縫合 `SheetSage2` 的 `vocal_notes`（有人聲小節）與 `ins_notes` / Track A 最高音線（前奏、間奏、尾奏與人聲長休止空檔），徹底修掉前奏空白問題。
   - **同音連唱去碎化（Repeated-Note Coalescing）**：偵測歌手在同一音高上的密集短音節（如連續 16 分同音），在非強拍處自動合併為附點／八分音符或轉化為輕巧的鄰音裝飾。
2. **雙軌智慧融合（Hybrid Track A + Track B Fusion，針對有鋼琴原曲）**：
   - 定義時變目標旋律序列 `target_topline(t)`（僅在存在目標旋律音的發聲點 `t ∈ active_melody_onsets` 上有定義；前奏／間奏無目標旋律音或方案 β 放行高音 Fill-in 的區段不強制鎖定）。
   - 逐小節計算分離鋼琴軌的諧波能量置信度；在有真實鋼琴且 `t ∈ active_melody_onsets` 的時刻，將 **RH Voice 1 鎖定為 `target_topline(t)`**，並過濾 `Transkun V2` 轉出的原曲鋼琴伴奏音：凡距離 `target_topline(t)` `≤ 2` 半音或高於 `target_topline(t)` 的伴奏音，不可僅降一次八度（例如旋律 `C4`、伴奏 `C6` 降一次變 `C5` 仍高於旋律），須在**兼顧和弦轉位與聲部進行（voice-leading）連續性**的前提下，優先反覆下移八度直至 `≤ target_topline(t) - 3` 或替換為鄰近和弦內音；若下移會破壞低音轉位／聲部走向、落入低音混濁區或與左手衝突，則直接剔除。剩餘音符透過 DP 分配至 **LH（低音與分解伴奏）** 與 **RH Voice 2（主旋律下方的和弦內填音）**，並於生成後檢查所有 `t ∈ active_melody_onsets` 滿足 Topline 不變量。
3. **無鋼琴曲的「多層次獨奏織度引擎（Rich Solo Texture Engine）」**：
   - 依段落能量自動切換鋼琴獨奏織度（屬編曲設計方案，實際表現待客觀指標與必要試聽抽檢驗證）：
     - **Intro / Verse**：左手 `1–5–8` 或 `1–5–9/10`（搭配踏板標記的流動分解琶音，瞬時按鍵跨度仍 `≤ 12`）＋ 右手單音旋律（強拍偶加六度／三度雙音柔化）。
     - **Pre-Chorus / Bridge**：左手八分音符推進低音 ＋ 右手 `Voice 1` 旋律與 `Voice 2` 拍點內聲部和弦音交替（旋律長音拍尾自動補上經過音 Fill-in）。
     - **Chorus**：左手八度重低音切分律動（對齊低頻節奏組或分離 Bass stem 重拍包絡）＋ 右手旋律八度加厚或柱式和弦頂音（Chord-Melody Voicing）。須明確定義時變 **Topline 不變量**：若該時刻採原八度旋律為頂音（`target_topline(t) = melody_pitch(t)`），八度加厚一律**向下疊拇指低八度** `[melody_pitch(t) - 12, melody_pitch(t)]`；若段落採高八度張力，則顯式令 `target_topline(t) = melody_pitch(t) + 12`（加厚音為 `melody_pitch(t)`），並在生成後強制檢查所有存在目標旋律音的發聲點 `t ∈ active_melody_onsets` 滿足 `max(RH_onset(t)) == target_topline(t)` 且瞬時按鍵跨度符合該難度 profile 上限。

### 路線 B（純算法精度升級）：升級量化器、和聲去噪與雙手分譜 DP
1. **和聲與拍點雙重感知去幽靈音（Harmonic-Metric Note Denoiser，本計畫提出之待校準特徵設計）**：結合正規化至同量綱的特徵（如正規化力度 $\tilde{v} \in [0, 1]$、對數時值正規化項 $\tilde{d}$、拍點對齊度與當下小節和聲／調內音階相容度）建立置信評分（具體量綱轉換與權重需在標註開發集校準，不可將原始 `vel`、`log(dur)` 與指示函數直接相加）；同時**必須對候選主旋律軌／高音經過音設豁免或獨立門檻**，避免和聲過濾將合法的非和弦主旋律音、經過音或倚音誤判為噪音。
2. **升級 `SLOTS_PER_BEAT = 12`（本計畫提出之規則式 `LCM-12` 拍網方案）+ 琶音滾奏摺疊（Rolled-Chord Folder）**：量化前以**隨 tempo 正規化的門檻**（例如 `rolled_thresh = min(90 ms, α_roll · T_beat)`、`grace_thresh = min(65 ms, α_grace · T_beat)`，避免高 BPM 時誤吞正常 16 分音符）將單向滾奏和弦摺疊至同一拍點並標記 `<arpeggiate>`、鄰接短碎音轉為倚音；每拍以 12 細分格跑 Viterbi DP 自動擇優「八分／十六分」與「三連音」。
3. **帶持續音記憶的雙手分譜 DP + 完整雙 `stream.Voice` 跨小節連音 + `Ped.` 踏板記號**：把持續按住的長音納入 `split_hands_dp` 狀態，並在 `engrave.py` 建立完整獨立的 `Voice 1` / `Voice 2` 以保留跨小節旋律連音線。

### 路線 C（新模型整合進階路線，非商用 open-weight）：引入 `DuET`（PM2S）與 `MuScriptor`（多軌轉錄）
1. **接上 [`DuET`](https://github.com/wei-zeng98/DuET)（arXiv:2610.21467，2026-10，MIT code + CC BY-NC 4.0 weights）**：原生可直接接收 performance MIDI，或接收音訊並以 `Transkun V2` 作為 optional frontend 產生 MIDI，再由 Note–Frame Dual-Encoder Transformer 聯合編碼音符與連續時間框架，預測記譜拍點、拍號與音符時值（建議先於本專案曲目做小規模 Spike 驗證）。
2. **接上 [`MuScriptor`](https://github.com/muscriptor/muscriptor)（2026-07，MIT code + CC BY-NC 4.0 weights；`medium` ~1.23 GB、`large` F32 ~5.1–5.47 GB）**：對無鋼琴混音直接抽出多軌 MIDI（Vocal + Bass + Guitar + Strings + Keys），再餵入帶規則式可彈性約束的獨奏縮編器，嘗試還原原曲招牌吉他 Riff、弦樂對位與貝斯 Groove（需先確認非商用授權與體積預算）。

---

## 五、三條升級路線效益與成本總結表

| 升級路線 | 新增大型模型？ | 解決的核心痛點 | 對「產出獨奏譜」的預期價值（待基準驗證） | 工程複雜度 |
|---|---|---|---|---|
| **路線 A：雙軌融合＋標準獨奏編曲引擎 (`solo_standard`)** | **零新增模型**（複用 Transkun V2 + SheetSage2） | 補齊標準獨奏譜缺口、修掉前奏空白、消除人聲同音狂敲、融合原曲鋼琴伴奏與人聲旋律、生成 Chord-Melody 與分解伴奏 | **預期最高（研究假設：優先補齊一般歌曲「從無到有」的雙行獨奏編曲層；實際音樂性與指標改善待測試集驗證）** | 中 |
| **路線 B：和聲去噪 + LCM-12 三連音／琶音量化 + 記憶型分譜與踏板** | **零新增模型** | 抑制混音串音幽靈音、支援簡拍三連音與滾奏琶音、減少 16 分碎休止符、改善跨小節雙聲部連音、印出踏板線 | **預期高（研究假設：針對純鋼琴與帶鋼琴曲的量化與分譜痛點；實際碎裂率降幅待基準量測）** | 中 |
| **路線 C：引進 `DuET` 量化模型 / `MuScriptor` 多軌轉錄** | **需新增 PyTorch open-weight 權重**（皆為 **CC BY-NC 4.0 非商用**；`DuET` 約數百 MB、`MuScriptor medium` ~1.23 GB、`large` F32 ~5.1–5.47 GB） | 探索 Rubato 自由速度下的演奏 MIDI 轉譜量化（PM2S，需另做本專案 benchmark；`DuET` 於 ASAP 誤差僅由 11.30% 降至 11.22%）；無鋼琴搖滾／電音曲的多樂器 Riff 與對位抽取（MuScriptor） | **待 Spike 驗證（預期中高；需先驗證本專案曲目收益，並受非商用授權與體積成本約束）** | 中高 |

---

## 六、動手前需要思考與拍板的關鍵決策點（Decision Checklist）

在正式進入設計規格與寫程式前，建議先針對以下 **7 個關鍵問題** 想清楚取捨，這會直接決定後續架構怎麼切：

### 1. 你的主力音源場景是什麼？（決定先做路線 A、B 還是 C）
- [ ] **場景偏「一般流行歌／YouTube MV 轉鋼琴獨奏」**：應優先做 **路線 A**，因為目前最大的痛點是「沒有鋼琴獨奏編曲層」，換再強的轉錄模型也生不出原曲沒有的雙手獨奏織度。
- [ ] **場景偏「純鋼琴錄音／別人的 Piano Cover 音檔直轉譜」**：應優先做 **路線 B（量化與分譜升級）** 或 **路線 C（`DuET` Spike）**，因為音符已經在音檔裡，痛點在於三連音、滾奏琶音、碎休止符與左右手聲部切分。

### 2. 「獨奏譜」的難度分級與手跨度／踏板邊界要開到哪裡？
- [ ] **難度檔位設計**：除了現有的 `solo_novice`（啟蒙）與 `solo_beginner`（初學），是否要新增兩個主力檔位——例如 **`solo_standard`（中階好上手流行獨奏：右手旋律偶加雙音＋左手流動分解和弦）** 與 **`solo_concert`（進階原曲風 Piano Cover：右手和弦頂音旋律＋內聲部填音＋左手八度切分）**？
- [ ] **「手指實際按住跨度」vs「延音踏板延留分解跨度」規則**：目前 `check_playability` 硬性限制單手 `span <= 12`（八度）。實際鋼琴演奏中超過八度（如九度／十度）的柱式和弦並非全然不可彈，但在本專案目前難度 profile 下，建議先將**「手指實際同時按住的音符跨度」**設為 `≤ 12` 半音作為設計限制；同時明確區分「手指實際按住」與「靠轉指＋延音踏板延留（pedal-sustained）的分解跨度」，讓左手經典的 **`1–5–10` 分解十度琶音（如 `C2 → G2 → E3`）** 在手指瞬時跨度仍 `≤ 12` 的前提下，允許踏板延留分解跨度放寬至 `≤ 16`。

### 3. 雙軌融合時，「忠於原曲鋼琴」與「主旋律突出度」衝突時誰讓誰？
- [ ] 當一首歌本身有鋼琴伴奏（Track A）又有人聲主旋律（Track B）時，若原曲鋼琴伴奏音高在存在目標旋律音的發聲點（`t ∈ active_melody_onsets`）剛好撞到或高於時變目標旋律 `target_topline(t)`：
  - **方案 α（旋律絕對優先）**：在 `t ∈ active_melody_onsets` 期間，凡高於 `target_topline(t)` 或距離 `≤ 2` 半音的原曲伴奏音，在兼顧和聲轉位與 voice-leading 連續性下反覆下移八度直至 `≤ target_topline(t) - 3`（破壞聲部或衝突時則剔除），並在生成後檢查所有 `t ∈ active_melody_onsets` 滿足 `max(RH_onset(t)) == target_topline(t)`（若旋律啟用八度加厚則明確採向下疊低八度或顯式更新 `target_topline(t)`）。
  - **方案 β（呼吸式對話）**：在 `t ∈ active_melody_onsets` 時伴奏讓位至旋律下方（同上 Topline 與聲部約束）；一旦進入人聲長音維持或樂句休止（無新目標旋律 onset），立刻放行 Track A 的原曲高音鋼琴過門（Fill-in）浮上來。

### 4. 人聲旋律轉鋼琴右手時，「對齊歌詞」與「鋼琴好聽度」如何兼顧？
- [ ] 歌手常在同一音高連唱多個字（同音連敲）。若將弱拍同音合併成附點或長音，鋼琴獨奏聽起來會自然非常多，但**音符數量會少於歌詞字數**：
  - 是否在「純獨奏譜模式」預設啟用**同音連唱合併與鋼琴語法化**，而當使用者開啟「顯示歌詞／彈唱對照」時才保留逐字音符（或將多字合併掛載在同一長音下）？

### 5. 節拍網格（Grid）要不要從 `SLOTS_PER_BEAT = 4` 全域升級為 `12`？
- [ ] 要支援**三連音（Triplets）**，工程上有兩條路：
  - **全域 `SLOTS_PER_BEAT = 12`**：八分（6）、十六分（3）、八分三連音（4）全部是精確整數，數學與 DP 最乾淨；但必須一併改寫所有硬編碼 `16`（預設 `1 全音符 = 16 slots`）的位置與相容層，包含：
    - [`pianosheet/ss2_adapter.py`](../pianosheet/ss2_adapter.py) L295–308（`score_start` / `score_end` / `leading_rest` / `trailing_rest` 的 `* 16` 與拍號推斷 `16 // meter_den`、`% 4`、`% 2`）
    - [`pianosheet/piano_quantize.py`](../pianosheet/piano_quantize.py) L69、L107（120 BPM fallback 的 `i * 16` 與 `bar_slots = 16`）
    - [`pianosheet/audio_render.py`](../pianosheet/audio_render.py) L141–144（`build_sync_map` 的 `/ 16.0`）
    - [`pianosheet/lyrics_dp.py`](../pianosheet/lyrics_dp.py) L281–282、L431–432（`wn_start` / `wn_end` 的 `/ 16.0`）
    - [`pianosheet/lyrics_align.py`](../pianosheet/lyrics_align.py) L364–365 與 [`pianosheet/selftest_lyrics.py`](../pianosheet/selftest_lyrics.py) L289–290、L767–768（預設小節範圍 `i * 16`）
    - 以及既有 `sync_map.json` 與歷史測試快照的相容層。
  - **維持 `SLOTS_PER_BEAT = 4` + 局部拍內 Tuplet 容器**：對既有程式碼與快取零破壞，只在量化器判定某拍為三連音時產生局部三等分子拍。

### 6. Windows 可攜版（`PianoStudio.exe`）的模型體積、推論耗時與授權底線
- [ ] **可攜版體積與速度預算**：目前單一環境加模型快取已約 10–12 GB。你希望下一階段維持**「零新增大型權重」**（路線 A + B 不新增模型權重，但雙軌融合 DP、LCM-12 Viterbi 與記憶型分譜皆會增加 CPU 計算與執行期成本，實際推論耗時仍需基準量測），還是願意為路線 C 額外承擔對應模型體積與下載成本（`DuET` 約數百 MB；`MuScriptor medium` 約 `1.23 GB`，`MuScriptor large` F32 約 `5.1–5.47 GB`）？
- [ ] **模型權重與輸出授權清單（非商用邊界）**：除專案現有的 `SheetSage2`（`CC BY-NC 4.0`）外，候選模型的授權邊界如下：
  - **`MuScriptor`**：推論程式碼 `MIT`；模型權重為 **`CC BY-NC 4.0`**（Hugging Face gated repo）。**官方模型卡亦將 MuScriptor 產生的輸出內容（生成的 MIDI／樂譜）納入 `CC BY-NC 4.0` 非商用授權條件**；且使用者提供之輸入音訊素材的合法授權／版權責任仍須由使用者自行確保（轉錄不清除原曲著作權）。
  - **`DuET`**：程式碼 `MIT`，模型權重 **`CC BY-NC 4.0`**。
  - **`Aria-AMT`**：`EleutherAI/aria-amt` 程式碼 `Apache-2.0`，但公開 checkpoint（`piano-medium-double-1.0.safetensors`）託管於標示 **`CC BY-NC-SA 4.0`** 的 `loubb/aria-midi` dataset repo，導入前須另行確認 checkpoint 本身的獨立授權條款。
  - 若未來有商業化或將權重直接打包進可攜版公開散佈的計畫，上述非商用權重（含 `MuScriptor` 連帶的輸出非商用條款）皆不可直接用於商業場景，須事前卡授權條款、改選商用授權模型，或改由使用者端自行同意條款下載。

### 7. 如何以「客觀自動指標為主、必要試聽抽檢為輔」驗收新的獨奏譜算法？
- [ ] 延續專案在 `Docs/project-state.md` 建立的客觀回歸驗證紀律，動手前應先釘死獨奏譜的自動化指標作為硬性門檻，再輔以抽樣試聽檢驗音樂性與織度自然度：
  1. **主旋律覆蓋率（拆成管線回歸與獨立評估兩層，避免循環評估）**：
     - **管線內旋律保留率（Pipeline Melody Preservation）**：比對編曲結果右手最高音與上游輸入（`vocal_notes` / `ins_notes`）的涵蓋度，僅用於回歸測試（防堵前奏空白或伴奏淹沒主旋律），不可當作絕對轉錄準確度。
     - **真實主旋律召回率（Ground-Truth Topline Recall）**：對照**獨立人工標註或校對參考旋律**（非 `SheetSage2` 自身預測），並明確規範調性轉置容差與八度等價／八度重複判定規則。
  2. **譜面節奏碎裂指標（Rhythm Fragmentation Metrics，統一量綱與分母）**：
     - **孤立短休止符率**：孤立 16 分（或更短）休止符佔「總記譜事件數（音符＋休止符）」或「總時值格數」的比例；
     - **異常短碎音率**：異常短碎音佔「總音符數」的比例（避免將休止符混入分子卻除以總音符數）。
  3. **規則式可彈性檢查零違規（Rule-Based Playability Violations = 0）**：以 [`check_playability`](../pianosheet/arrange.py)（L342–399）驗證雙手音域不交叉、同時發聲音數 `≤` 上限、手指實際按住跨度合規、MusicXML/MIDI round-trip 100% 通過（註：此為規則式邊界檢查，不等同於完整指法／手指生物力學可達性，進階可彈性應另結合 [`pianosheet/fingering.py`](../pianosheet/fingering.py) 指法代價指標評估）。
  4. **織度對比度與低頻律動對齊率（Section Contrast & Low-End Rhythm Alignment）**：副歌與主歌的音符密度／音域寬度比值，以及左手低音 onset 與原曲低頻重拍的對齊率；實作時須明確標示**訊號來源**（例如改採 6-stem 分離後的 `bass` stem 作為 Bass 參考，或明確將原曲低頻能量峰值定義為包含 Kick + Bass + 鋼琴低音的「低頻節奏組包絡」而非純 bass ground truth）與**對齊容差**（例如 `±50 ms` 或 `±1 slot`）。

---

## 七、參考資料與模型卡集中清單（References）

| 項目 | 類型 | 正式來源連結 | 授權（程式碼 / 權重與輸出） | 主要評估指標與備註 |
|---|---|---|---|---|
| **Transkun V2** | 論文 / 現有主力 | [ISMIR 2024, arXiv:2404.09466](https://arxiv.org/abs/2404.09466) | 依上游套件條款 | Neural Semi-CRF；MAESTRO note & pedal F1 |
| **Aria-AMT / Aria-MIDI** | 論文 / 模型 / 資料集 | [Aria-AMT 論文](https://www.alexander-spangher.com/papers/aria_amt.pdf) · [EleutherAI/aria-amt](https://github.com/EleutherAI/aria-amt) · [Aria-MIDI (ICLR 2025, arXiv:2504.15071)](https://arxiv.org/abs/2504.15071) · [loubb/aria-midi](https://huggingface.co/datasets/loubb/aria-midi) | 程式碼 `Apache-2.0` / checkpoint 託管於 `CC BY-NC-SA 4.0` repo（須另行確認權重條款） | Seq2seq note + pedal tokens；需以公開 checkpoint 實測比較 |
| **Score-Informed Velocity Transformer** | 論文（力度後處理） | [arXiv:2508.07757](https://arxiv.org/abs/2508.07757) | 依作者釋出條款 | ~1M 參數；需搭配既有 score 校正 AMT velocity（MAESTRO / SMD / MAPS） |
| **Mel-Band RoFormer** | 論文（音源分離） | [arXiv:2310.01809](https://arxiv.org/abs/2310.01809) · [arXiv:2409.04702](https://arxiv.org/abs/2409.04702) | 依各公開實作與權重條款 | MUSDB18-HQ SDR；Mel 頻帶投影＋RoPE Transformer |
| **MuScriptor** | 模型卡 / 推論碼 | [muscriptor/muscriptor](https://github.com/muscriptor/muscriptor) · [MuScriptor/muscriptor-medium](https://huggingface.co/MuScriptor/muscriptor-medium) · [MuScriptor/muscriptor-large](https://huggingface.co/MuScriptor/muscriptor-large) | 程式碼 `MIT` / 權重與產生之輸出皆受 **`CC BY-NC 4.0`** 約束（gated repo） | 多樂器直轉 MIDI；`medium` ~1.23 GB、`large` F32 ~5.1–5.47 GB |
| **MIROS & YourMT3+** | 競賽論文 / 多軌 AMT | [2025 AMT Challenge (arXiv:2603.27528)](https://arxiv.org/abs/2603.27528) · [YourMT3+ (arXiv:2407.04822)](https://arxiv.org/abs/2407.04822) | 依各專案條款 | 2025 AMT Challenge：MIROS Rank 1（冠軍）、YourMT3+ Rank 2（亞軍） |
| **DuET** | 論文 / 模型（PM2S） | [arXiv:2610.21467](https://arxiv.org/abs/2610.21467) · [wei-zeng98/DuET](https://github.com/wei-zeng98/DuET) | 程式碼 `MIT` / 權重 **`CC BY-NC 4.0`** | Note–Frame Dual Encoding；`Gangqinpu` 明顯改善，`ASAP` MUSTER 誤差 `11.30% → 11.22%` |
| **Etude** | 論文（Piano Cover） | [arXiv:2509.16522](https://arxiv.org/abs/2509.16522) | 依專案條款 | `Extract → strucTUralize → DEcode` 三階段鋼琴獨奏編曲生成 |
| **BOSSA / Cross-Modal Style Q-Former** | 論文（Piano Cover） | [arXiv:2608.03050](https://arxiv.org/abs/2608.03050) | 依專案條款 | 以跨模態 Q-Former 擷取音訊風格條件化鋼琴編曲 |
| **Semi-Supervised BERT Piano Reduction** | 論文（鋼琴縮編） | [arXiv:2512.21324](https://arxiv.org/abs/2512.21324) | 依專案條款 | 半監督 BERT 多軌樂譜縮編為鋼琴譜 |
| **LCM-12 Beat-DP / Harmonic-Metric Denoiser** | 本計畫提案 | 本文件第四節（路線 B） | 專案自有規則演算法 | 非外部已發表模型，屬待建基準與校準之內部設計提案 |
