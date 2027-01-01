# Route B 設計書：Track A 轉錄與記譜品質升級（零新模型）

- **狀態**：`Draft (v3 — 外部 Review 修正完成，Pending User Approval)`
- **日期**：`2026-12-29`
- **分支策略**：於 Route A 合併後的 `main` (`2cfc1eb`) 開立新分支 `feat/route-b-transcription-engraving`
- **前置依據**：`research/solo-piano-algorithm-audit.md`、使用者選定 **方案 1（保留全域 `SLOTS_PER_BEAT = 4` + 拍內局部三連音容器）**

---

## 1. 意圖與背景（Intent & Why）

Route A（`solo_standard` / `solo_concert` 與雙軌融合）已完成並合併至 `main`，但上游 **Track A 原譜轉錄與雕刻層**仍存在四個明確的品質瓶頸：

1. **串音幽靈音（Ghost Notes）過濾過於粗糙**：`transkun_adapter.py` 目前只使用全域固定門檻 `min_velocity=20`、`min_dur_s=0.045`，無法區分 RoFormer 分離後殘留的人聲／伴奏串音與真正的弱拍鋼琴細節或經過音。
2. **剛性 16 分音符量化破壞音樂可讀性**：
   - 琶音／滾奏和弦（rolled chord）被拆成一串雜亂的 16 分音符階梯。
   - 三連音段落被硬塞進 `{0, 0.25, 0.5, 0.75}`，產生大量附點與切分抖動。
   - `build_measures_from_beats` 將 `cand_ts == 6` 硬編碼為 `meter_den = 4`（`6/4`、24 slots/bar），把 `6/8` 複拍子誤標。
3. **無狀態 `split_hands_dp` 忽略持續音（Sustained Notes）**：`hand_split.py::split_hands_dp` 的轉移成本只看前一拍起音質心距離 `abs(lc_b - lc_a)`、`abs(rc_b - rc_a)`，不考量前一拍仍在發聲的音符，導致後續被後處理修剪／丟棄（`trimmed_cross`、`dropped_guard`）過多。
4. **樂譜缺乏演奏標記**：Transkun V2 已經輸出 CC64 踏板區間（`pedal_intervals`），但目前計算完 `pedal_end_s` 就丟棄；雕刻層 `engrave.py` 也尚未輸出 `<pedal>`（`Ped.`）與段落力度記號（`mp` / `mf` / `f`）。

Route B 本次範圍嚴格聚焦於 **Track A 原譜（`pianosheet/track_a.py` 管線）**，在不引入任何新 ML 模型與新套件的前提下，一次解決這四個問題，並透過 opt-in 旗標確保 **Route A（`pianosheet/simplify.py`）輸出完全不受影響**。

---

## 2. 目標、非目標與反目標（Goals / Non-Goals / Anti-Goals）

### Goals
- 零新 ML 模型、零新 pip 套件。
- 完整保留全域 `SLOTS_PER_BEAT = 4` 網格，避免牽動 `ss2_adapter`、`lyrics_*`、`sync_map.json` 與 iPad 曲包。
- **真正隔離 Route A**：所有共用函式（`build_measures_from_beats`、`quantize_piano_notes`、`split_hands_dp`、`build_piano_solo_score`）之新行為一律受預設關閉的 opt-in 旗標控制，確保 `simplify.py` 與既有 11 個 Route A 快取變體位元組級不變、`SOLO_ALGO_VERSION` 維持 `2`。
- 以 **諧波 + 節拍位置感知** 的 Ghost-Note Denoiser 取代 Track A 單純固定門檻，並保障主旋律與經過音不被誤刪。
- 以 **速度正規化** 折疊滾奏和弦為 `<arpeggiate>`，支援 **拍內局部三連音**（`<time-modification>` / `<tuplet>`），並以多線索修正 `6/8` 複拍子判定。
- 在 `split_hands_dp` 新增可選之 **Bounded-Beam Search 持續音記憶模式**，完整追蹤所有仍在發聲的音符，降低跨手修剪與超跨度丟棄。
- 在 `engrave.py` 輸出無警告的 `<pedal>`（`Ped.`，寫入單一鋼琴 `<part>` 並標註 `<staff>2</staff>`）踏板標記與段落 `<dynamics>`（`p` / `mp` / `mf` / `f`），並停用重複的 CC64 音符延長。

### Non-Goals
- 不訓練或引入神經網路量化器／分手機制（屬於 Route C）。
- 不重構為全域 `SLOTS_PER_BEAT = 12`。
- **本次不將 Route B 接入 `pianosheet/simplify.py`（Route A）**，也不為 `solo_standard` / `solo_concert` 預設啟用和弦換踏板或升版 `SOLO_ALGO_VERSION`；後續若欲把 Route B 擴充至 Route A，將作為獨立變更明確升版快取。
- 不推論圓滑線（slur）、呼吸記號或細部表情記號（僅限 `<arpeggiate>`、`<pedal>`、段落 `<dynamics>`）。
- 不修改 `sync_map.json`、`lyrics_*` 或 `song_pack` 檔案格式契約。

### Anti-Goals
- 不可破壞 `verify_roundtrip["ok"] is True` 或 `playability_violations == 0`。
- 不可在純鋼琴錄音（`sep_mode == "none"`）誤刪弱音裝飾音或真實主旋律。
- 不可依賴人工聽感驗收（使用者自述音痴）；驗收必須完全基於客觀自動化指標（含 synthetic ground-truth 基準）與 PDF 視覺抽檢。

---

## 3. 技術路線比較（Approaches Considered）

| 方案 | 說明 | 優點 | 缺點／風險 | 決定 |
|---|---|---|---|---|
| **方案 1（局部三連音容器）** | 保留全域 `SLOTS_PER_BEAT = 4`，以 `ScoreNote` 選填欄位記錄單拍三連音（`tuplet_beat_slot`、`tuplet_sub_on`、`tuplet_sub_dur`、`tuplet_ratio=(3, 2)`） | 對 Route A、`ss2_adapter`、`lyrics_*`、`sync_map.json` 與快取格式零破壞；變更範圍集中於 `piano_quantize.py` / `engrave.py` | 跨拍或跨小節三連音不支援（本規格限定於單拍內） | **使用者已選定** |
| **方案 2（全域 12 格網格）** | 將 `SLOTS_PER_BEAT` 改為 `12`（4 與 3 的最小公倍數） | 理論上可表達任意連音與跨小節三連音 | 爆炸半徑極大，牽動 `common.py`、`arrange.py`、`solo_arrange.py`、`lyrics_xml.py`、`audio_render.py`、`ui.py` 與全部舊快取及測試 | **捨棄** |

---

## 4. 全域約束與相容性（Global Constraints & Compatibility）

- **執行環境**：現有 `.venv`（Python 3.11）。
- **允許套件**：標準庫、`numpy`、`librosa`、`soundfile`、`music21 10.5.2`、`pretty_midi`。**不使用 `scipy`**。
- **模組規模**：新增或修改之單一模組維持 `< 800` 行；輸出須完全具決定性（deterministic）。
- **共用函式 Opt-In 旗標與快取版本控制（Route A 真正隔離）**：
  - 於 `pianosheet/track_a.py` 新增 `TRACK_A_ALGO_VERSION = 2` 並寫入 `report.json["algo_version"]`。
  - 所有共用函式一律保留舊預設值：
    - `build_measures_from_beats(..., note_onsets_s=None, note_durs_s=None, enable_compound_6_8: bool = False)`（並經 `build_measures_for_track_a` 轉傳）
    - `quantize_piano_notes(..., enable_rolled_chords: bool = False, enable_local_triplets: bool = False)`
    - `split_hands_dp(..., enable_sustained_memory: bool = False, enable_pedal_bridge: bool = True)`
    - `build_piano_solo_score(..., emit_section_dynamics: bool = False, velocity_dynamics: list[tuple[int, str]] | None = None)`
  - `track_a.py` 顯式傳入所有 Route B 旗標（啟用 `<pedal>` 時傳 `enable_pedal_bridge=False`）；`simplify.py` 完全不改動、`SOLO_ALGO_VERSION` 維持 `2`。
- **`ScoreNote` 向後相容擴充與欄位傳遞契約**（`pianosheet/common.py`）：
  ```python
  arpeggiate: bool = False
  arpeggiate_dir: str | None = None  # "normal" (up) | "down" | None
  rolled_group_id: int | None = None  # 同一滾奏和弦群組識別碼
  tuplet_beat_slot: int | None = None  # 拍首全域 slot（4 的倍數）
  tuplet_sub_on: int | None = None     # 0, 1, 2
  tuplet_sub_dur: int | None = None    # 1, 2, 3
  tuplet_ratio: tuple[int, int] | None = None  # (3, 2)
  ```
  - 新增兩個精確時間 `@property`（回傳 `fractions.Fraction`，單位為四分音符拍數 QL）：
    ```python
    @property
    def exact_start_ql(self) -> Fraction:
        if self.tuplet_ratio == (3, 2) and self.tuplet_beat_slot is not None and self.tuplet_sub_on is not None:
            return Fraction(self.tuplet_beat_slot, SLOTS_PER_BEAT) + Fraction(self.tuplet_sub_on, 3)
        return Fraction(self.slot_on, SLOTS_PER_BEAT)

    @property
    def exact_end_ql(self) -> Fraction:
        if (
            self.tuplet_ratio == (3, 2)
            and self.tuplet_beat_slot is not None
            and self.tuplet_sub_on is not None
            and self.tuplet_sub_dur is not None
        ):
            return Fraction(self.tuplet_beat_slot, SLOTS_PER_BEAT) + Fraction(self.tuplet_sub_on + self.tuplet_sub_dur, 3)
        return Fraction(self.slot_off, SLOTS_PER_BEAT)

    @property
    def quarter_length(self) -> float:
        return float(self.exact_end_ql - self.exact_start_ql)
    ```
  - **欄位全程保留（Plumbing）**：以下位置必須顯式複製並保留上述全部 7 個新欄位：
    1. `pianosheet/hand_split.py::split_hands_dp` 重建 LH/RH `ScoreNote` 時。
    2. `pianosheet/engrave.py::NoteFragment` 新增對應選填欄位，並於 `_split_notes_across_measures` 完整複製。
    3. `pianosheet/engrave.py::_emit_single_voice` 使用 `NoteFragment` 的精確 `Fraction` 起止時間與 `rolled_group_id` / `arpeggiate` 屬性。
  - 所有既有呼叫端無需傳入新欄位。
- **`load_transkun_notes` 向後相容**（`pianosheet/transkun_adapter.py`）：
  - 維持回傳 2-tuple `(kept, stats)`，新增 `stats["pedal_intervals"] = [[round(s, 4), round(e, 4)], ...]`（CC64 按下至放開區間，已合併/過濾微秒雜訊）。

---

## 5. 四大支柱演算法契約（Detailed Algorithm Contracts）

### 5.1 支柱一：諧波＋節拍感知 Ghost-Note Denoiser

- **模組**：新增 `pianosheet/piano_denoise.py`（`< 400` 行）。
- **管線位置與前置過濾器 CLI 契約**：
  - 在 `load_transkun_notes` 與 `build_measures_for_track_a` 之後、`quantize_piano_notes` 之前執行（因此已具備 `measures`、`chords`、`key_tonic`、`key_mode`、`sep_mode`）。
  - `load_transkun_notes` 預設參數維持向後相容（`min_velocity=20, min_dur_s=0.045`）。
  - `track_a.py` 之 argparse `--min-velocity` 預設值由 `20` 改為 `None`：
    - 若使用者未指定（`args.min_velocity is None`），`track_a.py` 呼叫 `load_transkun_notes(..., min_velocity=8, min_dur_s=0.025)`，讓 `denoise_piano_notes` 能實際看到弱音／短音並套用主旋律／經過音豁免。
    - 若使用者顯式傳入 `--min-velocity N`，則尊重 `min_velocity=N` 作為前置硬底線。
- **函式介面**：
  ```python
  def denoise_piano_notes(
      raw_notes: list[dict],
      measures: list[MeasureInfo],
      key_tonic: str,
      key_mode: str,
      chords: list[ChordEvent] | None = None,
      sep_mode: str = "piano",
  ) -> tuple[list[dict], dict]:
  ```
- **單音正規化特徵**：
  1. **力度正規化** $\tilde{v}$：取全曲力度第 10 / 第 90 百分位 `p10`, `p90`：
     $$\tilde{v} = \text{clip}\left(\frac{v - p_{10}}{\max(1,\; p_{90} - p_{10})},\; 0,\; 1\right)$$
  2. **對數時值正規化** $\tilde{d}$：
     $$\tilde{d} = \text{clip}\left(\frac{\log_2(\max(\text{dur\_s},\; 0.02)) - \log_2(0.04)}{\log_2(0.50) - \log_2(0.04)},\; 0,\; 1\right)$$
  3. **節拍網格貼合度** $m_{\text{grid}} \in [0, 1]$：計算 `start_s` 對應拍內分數位置距離最近 16 分音符網格 `{0, 0.25, 0.5, 0.75}` **或** 三連音網格 `{0, 1/3, 2/3}` 的最小距離 `dist_beats`，定義 $m_{\text{grid}} = \text{clip}(1 - \text{dist\_beats} / 0.125,\; 0,\; 1)$。
  4. **諧波相容度** $h \in \{1.0, 0.65, 0.25\}$：
     - `1.0`：音級（pitch class）屬於當下作用中的 `ChordEvent` 和弦音（若無 `chords`，退回調內三和弦或自然音階）。
     - `0.65`：屬於調性自然音階但非和弦音。
     - `0.25`：調外半音。
- **綜合置信度分數**：
  $$C = 0.40\,\tilde{v} + 0.25\,\tilde{d} + 0.20\,m_{\text{grid}} + 0.15\,h$$
- **強制保留豁免（任一成立即不得刪除）**：
  1. **頂聲／主旋律豁免**：在 `[start_s - 0.08, start_s + 0.08]` 視窗內為最高音，且 `pitch_midi >= 55`、`velocity >= 28`。
  2. **級進經過音豁免**：前後 `<= 0.35s` 各存在至少一個保留音，且該音與前後音音高差均為 `1` 或 `2` 半音（向上／向下級進皆算）。
- **分模式判定門檻**：
  - `sep_mode == "none"`（純鋼琴錄音，保守模式）：僅在 `C < 0.18 and velocity < 28 and dur_s < 0.08` 時丟棄，保護古典弱音與裝飾音。
  - `sep_mode in ("piano", "instrumental")`（分離人聲／伴奏後 Pop 鋼琴）：當 `C < 0.34`，或 `(h == 0.25 and velocity < 38 and dur_s < 0.12)` 時丟棄。
- **統計回傳**：`stats` 包含 `input_notes`、`kept_notes`、`dropped_total`、`dropped_low_conf`、`dropped_chromatic_weak`、`exempted_melody`、`exempted_passing`、`sep_mode`，寫入 `report.json["denoise"]`。

---

### 5.2 支柱二：速度正規化滾奏折疊、拍內局部三連音與 `6/8` 複拍子修正

集中於 `pianosheet/piano_quantize.py`、`pianosheet/arrange.py` 與 `pianosheet/engrave.py`。

#### 5.2A `6/8` 複拍子修正（多線索判定）
- 僅在 `enable_compound_6_8=True` 時啟用。
- **優先來源**：若 SS2 metadata 已明確給定 `6/8` 拍號，直接採用 `6/8`。
- 當 Beat This! downbeat 分組得出 `cand_ts == 6`（`match_ratio >= 0.7`）：
  - **禁止單靠 `med_ibi <= 0.38s` 判斷**（避免把快速 `6/4` 誤判為 `6/8`）。
  - 改採**多線索條件**：同時滿足 `med_ibi <= 0.38s` **AND** 明確的複二拍子重音證據（自 `note_onsets_s` 統計 6 拍小節內起音分佈，要求樣本 `>= 6` 音且 `(c[0] + c[3]) / 2.0 > 1.25 * (c[0] + c[2] + c[4]) / 3.0` 且 `c[3] > c[2]` 且 `c[3] > c[4]`）；**移除**寬鬆的 `OR median_dur <= 1.5 * med_ibi` 條件，避免短音快速 `6/4` 誤判為 `6/8`。
  - 若條件成立：
    - `meter_num = 6`、`meter_den = 8`。
    - **`piano_quantize.py::build_measures_from_beats` 必須同步更新全部 4 處 slot 計算**：
      1. `slots_per_beat_unit = 2 if meter_den == 8 else SLOTS_PER_BEAT`
      2. `bar_slots = meter_num * slots_per_beat_unit`（`6/8` 為 `12` slots = `3.0` QL）
      3. `pickup_slots = max(1, pickup_beats * slots_per_beat_unit)`
      4. `MeasureInfo(..., meter_num=meter_num, meter_den=meter_den)` 及函式回傳值 `meter_den`。
    - **BPM 契約**：回傳**四分音符 BPM** `bpm = max(30.0, min(260.0, round(30.0 / med_ibi, 1)))`（而非八分音符 `60.0 / med_ibi`），確保與 `MeasureInfo.local_bpm`、`music21.tempo.MetronomeMark`、`build_synced_playback_score` 及 `verify_roundtrip` 完全一致，避免 2 倍速播放。
  - 否則維持 `6/4`（`meter_den = 4`、每拍 4 slots、一小節 24 slots、`bpm = 60.0 / med_ibi`）。

#### 5.2B 速度正規化滾奏和弦折疊（Rolled-Chord Folding）
- 僅在 `enable_rolled_chords=True` 時啟用。
- 於每小節計算局部拍長 `T_beat = max(0.2, (m.end_s - m.start_s) / m.active_ql)`。
- 動態門檻（避免快板吞掉正常 16 分音符）：
  - `rolled_step_thresh = min(0.085, 0.16 * T_beat)`（相鄰起音間隔上限）
  - `rolled_span_max = min(0.240, 0.45 * T_beat)`（整組掃弦總時間上限）
- **成組條件（全部同時滿足）**：
  1. 音數 `>= 3`，音高全跨度 `<= 16` 半音。
  2. 相鄰起音間隔皆滿足 `notes[j + 1]["start_s"] - notes[j]["start_s"] <= rolled_step_thresh`。
  3. 整組掃弦總跨度滿足 `notes[-1]["start_s"] - notes[0]["start_s"] <= rolled_span_max`。
  4. 依時間排序後音高**嚴格單調遞增**（`arpeggiate_dir = "normal"`）或**嚴格單調遞減**（`arpeggiate_dir = "down"`）。
  5. 所有音符發聲區間皆互相重疊，或尾端距離群組最晚釋音 `<= 0.10s`。
- **群組對齊與和弦分組契約**：
  - 為每個折疊群組指派唯一遞增整數 `rolled_group_id`。
  - **同時統一 `start_s`/`slot_on` 與 `slot_off`**：`anchor_on` 取最高音起音（若貼近 16 分拍點）否則最早起音；`unified_off = max(anchor_on + 1, min(n.slot_off for n in group))`，確保同組音符共用 `(slot_on, slot_off)` 以便 `engrave.py::_emit_single_voice` 將它們正確放入同一個 `Chord`。
  - **跨手保護（`hand_split.py`）**：在 `split_hands_dp` / Beam Search 中，若拆分同一個 `rolled_group_id`（且該群組音數 `<= 5`、音高跨度 `<= 12`），加 `+10.0` 懲罰以優先留在同一隻手；若超寬滾奏和弦（`13..16` 半音）不得不拆至雙手，任何一側音數 `< 2` 時自動清除該側 `arpeggiate = False`、`arpeggiate_dir = None`（`music21.expressions.ArpeggioMark` 只附加於多音 `Chord`）。
  - 雕刻輸出：在 `engrave.py::_make_m21_element` 對 `len(ordered) >= 2` 且含 `arpeggiate=True` 的和弦附加 `ArpeggioMark(dir)`（`"normal"` 或 `"down"`）。

#### 5.2C 拍內局部三連音量化（Local Beat Triplets）
- 僅在 `enable_local_triplets=True` 時啟用。
- 適用範圍：僅限單拍為四分音符的拍號（`4/4`、`3/4`、`2/4`）。**跳過 `6/8`**。
- 對每個四分音符拍 `[b_start, b_start + 4)`（對應時間 `[t0, t1)`）：
  1. 收集所有起音落於該拍內的 raw notes，計算拍內正規化位置 $u_k = (\text{start\_s}_k - t_0) / (t_1 - t_0) \in [0, 1)$。
  2. **跨拍持續音保護（Cross-Beat Guard）**：若該拍內有任何 raw note 的原始時值 `> 1.25 * T_beat`，**拒絕將該拍標為三連音**，避免截短真正的跨拍長音。對於 `<= 1.25 * T_beat` 的音符，則明確接受拍內截斷／對齊（`tuplet_sub_on + tuplet_sub_dur <= 3`），不產生跨拍分數 tie。
  3. **觸發前提**：至少有 2 個不同起音（間距 `> 0.04` 拍），且至少有 1 個起音落在 `1/3` 或 `2/3` 附近（距離 `<= 0.12` 拍）。
  4. **誤差比較（均方誤差 MSE，單位為拍²）**：
     - 16 分網格 `{0, 0.25, 0.5, 0.75, 1.0}` 之 `mse_4`。
     - 三連音網格 `{0, 1/3, 2/3, 1.0}` 之 `mse_3` 與最大單音誤差 `max_err_3`。
  5. **採用條件**：`mse_3 < 0.45 * mse_4` 且 `max_err_3 <= 0.10` 拍，且不將起音落至下拍 `1.0` 的音納入該拍三連音。
  6. **向後相容整數槽位**：同步寫入整數近似 `slot_on = b_start + round(sub_on * 4 / 3)` 與 `slot_off = max(slot_on + 1, min(b_start + 4, b_start + round((sub_on + sub_dur) * 4 / 3)))`。
- **精確可彈性檢查（`pianosheet/arrange.py::check_playability`）**：
  - 檢查同時按住音數、跨度與跨手重疊時，改用 `ScoreNote.exact_start_ql` 與 `exact_end_ql`（`Fraction` 精確區間）而非近似整數 `slot_on`/`slot_off`：
    - 對所有非三連音音符，行為與原本數學等價。
    - 對三連音音符，確保 `playability_violations == 0` 嚴格對應實際譜面發聲時間。
- **三連音凍結契約（`hand_split.py::allocate_two_voices_per_hand`）**：
  - 凡 `tuplet_ratio == (3, 2)` 的音符一律凍結時值與聲部（不套用 Pass 1 CC64 延長、Pass 2 和弦等長化／截斷、或同拍跨 Voice 拆分），避免整數槽位與 `tuplet_sub_dur` 分叉。
- **雕刻與精確 Round-Trip 契約（`pianosheet/engrave.py`）**：
  - `_emit_single_voice` 以 `NoteFragment` 的精確 `Fraction` 起止時間排布音符、和弦與休止符；三連音片段建立 `m21.duration.Duration(Fraction(sub_dur, 3))` 寫入對應偏移（已於本機 `music21 10.5.2` 實測可正確匯出 `<time-modification>` 與 `<tuplet>`，且重新 parse 回來精確保持 `Fraction(1, 3)`）。
  - **多速度分段 `verify_roundtrip`**：
    1. 從 parsed MusicXML 擷取實際 `MetronomeMark`（含 `build_synced_playback_score` 之逐小節速度變化，無標記時退回 `bp.bpm`）建立速度分段表，逐音符沿 `[n.exact_start_ql, n.exact_end_ql)` 積分換算 `want_dur_s`，支援變速曲目精確驗證。
    2. XML 比對除了 `(midi, round(dur_ql, 4))` 之外，**新增起音位置驗證**：比對 `(round(float(start_ql), 4), round(float(dur_ql), 4), midi)` Counter。
    3. 新增 `verify_route_b_xml_integrity(xml_path, expect_pedal, expect_dynamics, expect_tuplet, expect_arpeggiate)` 結構驗證：檢查 `<time-modification>` / `<tuplet>`、`<arpeggiate`、單一鋼琴 `<part>` 內 `<staff>2</staff>` 之 `<pedal`、`<dynamics>`，並斷言 `converter.parse` 期間**零 `MusicXMLWarning`**。
- **統計回傳**：於 `quant_stats` 新增 `rolled_chords`、`rolled_notes`、`triplet_beats`、`triplet_notes`。

---

### 5.3 支柱三：具持續音記憶的 Bounded-Beam Search 分手演算法

- **模組**：`pianosheet/hand_split.py`（維持 `< 800` 行）。
- **定位修正**：因轉移成本依賴「所有仍在發聲的歷史音符集合」，原本只存最佳單一路徑前驅的 DP 不再具最優子結構。因此在 `enable_sustained_memory=True` 時，**明確採用 Bounded-Beam Search（`BEAM_WIDTH = 8`）** 而非宣稱完整 DP（`enable_sustained_memory=False` 時保留原 DP 行為給 `simplify.py`）。
- **狀態定義（每個 Beam 候選）**：
  ```python
  # (cum_cost, cand_idx, active_lh, active_rh, parent_beam_idx)
  # active_lh / active_rh: frozenset[tuple[int, Fraction]]  -> (midi, exact_end_ql)
  ```
  - 每次進入起音群組 `k`（精確起音 `cur_start_ql = nt.exact_start_ql`），從前一步的 `active_lh`、`active_rh` 直接過濾保留 **所有** 仍滿足 `exact_end_ql > cur_start_ql` 的音符（**無 `MAX_LOOKBACK` 上限、無提早停止漏音問題**）。
  - 對新候選拆分 `b = (lh_b, rh_b)` 計算：
    - `all_lh = {m for m, _ in held_lh} ∪ {n.midi for n in lh_b}`
    - `all_rh = {m for m, _ in held_rh} ∪ {n.midi for n in rh_b}`
    - 三項持續音懲罰：
      1. **持續跨度懲罰**：`max(all_lh) - min(all_lh) > 12` 時加 `+3.5 * (span - 12)`；右手同規則。
      2. **持續交叉懲罰（與 `check_playability` 一致）**：`all_lh` 與 `all_rh` 皆非空且 `max(all_lh) >= min(all_rh)` 時，加 `+6.0 * (max(all_lh) - min(all_rh) + 1)`。
      3. **持續音數超限懲罰**：`len(all_lh) > 5` 加 `+4.0 * (len(all_lh) - 5)`；右手同規則。
    - 加上 §5.2B 的 `rolled_group_id` 拆分懲罰（`+10.0`）。
  - 保留 `cum_cost` 最低的前 `BEAM_WIDTH = 8` 個狀態（若 `cand_idx` 相同但 `active_lh/active_rh` 不同視為不同狀態）。
- **不變量保護**：保留所有既有後處理硬性護欄（`trimmed_cross`、`dropped_guard`、`allocate_two_voices_per_hand` Pass 3 barline cap），確保 `playability_violations == 0`。

---

### 5.4 支柱四：`Ped.` 踏板標記與段落力度記號（無重複延留）

#### 5.4A `<pedal>`（`Ped.`）踏板標記
- **資料來源**：由 `transkun_adapter.load_transkun_notes` 新增回傳 `stats["pedal_intervals"]`（原始 CC64 秒數區間 `[[start_s, end_s], ...]`）。
- **去重延留契約（Single Source of Truth）**：
  - 當 `track_a.py` 啟用 `<pedal>` 記號輸出時，呼叫 `split_hands_dp(..., enable_pedal_bridge=False)`，**停用 Pass 1 的 `pedal_slot_off` 音符延長**，讓音符時值保持真實按鍵持續時間，踏板延留統一由 `<pedal>` 標記表達，避免同一踏板重複出現在音符時值與標記中。
  - 若停用 `<pedal>` 記號輸出（包含 `simplify.py`），維持 `enable_pedal_bridge=True` 的既有行為。
- **踏板區間清理規則**（`normalize_pedal_events(pedal_intervals, measures)`）：
  - 透過 `measures` 線性時間→拍數映射轉換為 `(start_ql, end_ql)`。
  - 過濾微短踏板：`end_ql - start_ql < 0.5` 拍者丟棄。
  - 合併極短間隙：相鄰區間間距 `< 0.25` 拍者，轉化為無縫換踏板（前一區間尾端不插 `stop`，後一區間起點改為 `type="change"`）。
  - 單段最長上限：單一連續踩踏（無 `change`/`stop`）不得超過 `2` 個小節；若超過，於小節線處切為 `change`。
- **MusicXML 輸出方式（對齊單一鋼琴 `<part>` + `<staff>2</staff>`）**：
  - `build_piano_solo_score` 使用兩個 `PartStaff`，`music21 10.5.2` 實際會匯出成**單一 `<part>`（內含 `<staff>1</staff>` 與 `<staff>2</staff>`）**，而非兩個獨立 `<part>`。
  - 寫檔後透過 `inject_pedal_directions_xml(xml_path, pedal_events)` 對該單一鋼琴 `<part>` 對應 `<measure>` 插入：
    ```xml
    <direction placement="below">
      <direction-type>
        <pedal type="start|change|stop" line="yes" sign="yes"/>
      </direction-type>
      <offset>{offset_divs}</offset> <!-- offset_divs == 0 時省略 -->
      <staff>2</staff>
    </direction>
    ```
  - 確保不修改任何 `<note>` 節點，且經 `converter.parse` 無 `MusicXMLWarning`。

#### 5.4B 段落力度記號（Section Dynamics）
- **映射規則**（大小寫不敏感子字串匹配 `SectionMarker.label`）：
  - `intro`、`outro`、`verse`、`soft`、`quiet` → `mp`
  - `pre-chorus`、`prechorus`、`bridge`、`interlude` → `mf`
  - `chorus`、`climax`、`solo`、`drop` → `f`
  - 連續相同力度記號一律抑制重複，只輸出變化點。
- **Track A 無段落標記時之備援**（`derive_velocity_dynamics(hand_notes, measures)`）：
  - 僅在全曲 LH+RH 音符力度 `p90 - p10 >= 25` 時啟用。
  - 以每 4 小節為視窗計算中位力度，對應 `< 50` → `p`、`50..69` → `mp`、`70..89` → `mf`、`>= 90` → `f`，並抑制連續重複力度（且要求新力度至少維持 1 個視窗避免抖動）。
- **雕刻輸出**：透過 `music21.dynamics.Dynamic(mark)` 插入於 RH 對應小節 offset `0.0`（僅在 `emit_section_dynamics=True` 或傳入 `velocity_dynamics` 時執行）。

---

## 6. 客觀評估與驗收標準（Evaluation & Acceptance Gates）

### 6.1 硬性 Gate（全部必過）
- 所有既有與新增自測通過：
  - `selftest`、`selftest_a`、`selftest_simplify`、`selftest_solo`、`selftest_lyrics`、`selftest_pack`、`selftest_ui`
  - 新增 `pianosheet/selftest_route_b.py`（涵蓋 Denoiser 標註 fixture、滾奏門檻與拆分保護、`6/8` 多線索偵測、拍內三連音跨拍保護與精確 `Fraction` round-trip、Bounded-Beam 持續音記憶、`<pedal>` 單 `<part>` `<staff>2</staff>` 注入、多速度 `verify_roundtrip` 與 Route A 隔離驗證）。
- Track A 4 首 benchmark（`kevin_macleod-heartbreaking`、`beethoven-sonata-28-op101-mvt1`、`adele-someone-like-you`、`rihanna-stay`）全部滿足：
  - `playability_violations == 0`（以精確 `Fraction` 區間計算）
  - `roundtrip["piano"]["ok"] is True`（含 onset + duration + 多速度積分 + 零 `MusicXMLWarning`）
  - `verify_route_b_xml_integrity` 全數通過。
- **Route A 零回歸確認**：既有 5 首實曲與 `selftest_solo` 維持位元組／結構一致（證明 opt-in 旗標確實隔離）。

### 6.2 定量基準與改善指標（Ground-Truth & Before/After）
- **Synthetic Ground-Truth Denoiser Fixture**（明確標註真音、弱主旋律、經過音與合成幽靈音）：
  - Pop 分離模式（`sep_mode="piano"`）：
    - Ghost-note Precision `>= 0.85`
    - Ghost-note Recall `>= 0.80`
    - True-note False-Drop Rate `<= 0.02`
    - 頂聲弱主旋律與級進經過音保留率 `== 100%`
  - 純鋼琴模式（`sep_mode="none"`）：
    - True-note False-Drop Rate `<= 0.005`
    - 弱音裝飾音／經過音保留率 `== 100%`
- **Track A 4 首實曲 Before vs After 對照表**（寫入驗證報告，不以「多刪音」當作成功條件）：
  - 記錄 `raw_notes`、`denoised_kept`、`dropped_low_conf`、`dropped_chromatic_weak`、`exempted_melody`、`exempted_passing`、`rolled_chords`、`triplet_beats`、`trimmed_cross`、`dropped_guard`、`pedal_events`、`dynamics_events`。
  - 確認有被採用的三連音拍皆滿足 `mse_3 < 0.45 * mse_4`（降低超過 55% 量化誤差）。
  - 以 MuseScore 渲染並透過 `read_file` 進行 **PDF 視覺抽檢**（首頁 + 含三連音／滾奏／踏板之代表頁面）。

---

## 7. 檔案異動範圍（File-Level Integration Map）

| 檔案 | 類型 | 異動內容 |
|---|---|---|
| `pianosheet/common.py` | 修改 | `ScoreNote` 新增 7 個選填欄位（含 `rolled_group_id`）、`exact_start_ql`、`exact_end_ql`、`quarter_length` 精確計算 |
| `pianosheet/transkun_adapter.py` | 修改 | `load_transkun_notes` 的 `stats` 新增 `"pedal_intervals"` |
| `pianosheet/piano_denoise.py` | 新增 | 支柱一：諧波＋節拍感知 Ghost-Note Denoiser（`< 400` 行） |
| `pianosheet/piano_quantize.py` | 修改 | 支柱二：opt-in `6/8` 多線索修正（全部 4 處 slot + 四分音符 BPM）、速度正規化滾奏折疊（含時間門檻與 `rolled_group_id`）、拍內局部三連音（含跨拍保護） |
| `pianosheet/hand_split.py` | 修改 | 支柱三：opt-in Bounded-Beam Search 持續音記憶（完整 `active_lh`/`active_rh`、`>=` 跨手規則、`rolled_group_id` 保護）、opt-in `enable_pedal_bridge`、三連音凍結與新欄位保留 |
| `pianosheet/arrange.py` | 修改 | `check_playability` 改用 `exact_start_ql`/`exact_end_ql` 精確 `Fraction` 區間 |
| `pianosheet/engrave.py` | 修改 | `NoteFragment` 精確 `Fraction` 起止時間與新欄位傳遞、`_split_notes_across_measures` / `_emit_single_voice` 全程 `Fraction` 雕刻 + `<arpeggiate>`、opt-in `<dynamics>`、staff-aware 多速度 `verify_roundtrip`（保持 `< 800` 行） |
| `pianosheet/engrave_markup.py` | 新增 | `normalize_pedal_events`、`derive_velocity_dynamics`、單一 `<part>` `<staff>2</staff>` `<pedal>` XML 游標注入、`inject_pedal_cc64_midi`、`verify_route_b_xml_integrity`（`< 350` 行） |
| `pianosheet/track_a.py` | 修改 | `--min-velocity` 預設改 `None`（未指定時套用 `8`、`min_dur_s=0.025`）、串接 `denoise_piano_notes`、顯式開啟全部 Route B 旗標並設 `enable_pedal_bridge=False`、`TRACK_A_ALGO_VERSION = 2` |
| `pianosheet/selftest_route_b.py` | 新增 | 覆蓋四大支柱單元測試、Synthetic Ground-Truth Denoiser 基準、多速度 round-trip 與 Route A 隔離驗證 |

---

## 8. 交由實作者決定之細節（Left to Builder）

- `piano_denoise.py` 內各項權重與門檻於合理區間微調（須通過 §6.2 Synthetic Ground-Truth 門檻）。
- `verify_route_b_xml_integrity` 檢查 `<pedal>` 時如何解析 `<part>` 與 `<divisions>` 變化。
- 拍內三連音同拍內混有休止符時的具體休止符拆分方式（僅須保證通過 `music21` parse、零 `MusicXMLWarning` 且小節總拍數精確）。
- `selftest_route_b.py` fixture 的具體音高與節奏設計。
