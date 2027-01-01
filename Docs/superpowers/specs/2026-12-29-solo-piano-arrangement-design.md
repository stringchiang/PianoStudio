# PianoStudio 路線 A：雙軌融合與標準／進階鋼琴獨奏編曲引擎設計規格（Draft v3）

- **Date**: 2026-12-29
- **Status**: Approved (v3)
- **Basis**: [`research/solo-piano-algorithm-audit.md`](../../../research/solo-piano-algorithm-audit.md)（路線 A：零新模型、雙軌融合＋標準／進階獨奏編曲引擎）
- **Scope**: 僅涵蓋路線 A；路線 B（LCM-12 三連音／琶音摺疊、和聲感知去噪、記憶型 `split_hands_dp`、`Ped.` 踏板雕刻）與路線 C（`DuET` / `MuScriptor` / `Aria-AMT` 新模型 Spike）另案規劃。

---

## 1. Intent & Why

[`research/solo-piano-algorithm-audit.md`](../../../research/solo-piano-algorithm-audit.md) 的盤點確認，目前 `PianoStudio` 面對一般流行歌曲時，缺少一份真正「可彈、好聽的雙行鋼琴獨奏譜（2-Staff Grand Staff Piano Solo / Piano Cover）」：

1. **Track A（`pianosheet/track_a.py`）只在純鋼琴獨奏輸入時才是獨奏譜**：遇到有鋼琴的流行歌（如 Adele *Someone Like You*、Rihanna *Stay*），BS-RoFormer 抽出的只有原曲背後的鋼琴伴奏軌，完全沒有人聲主旋律；遇到無鋼琴歌曲時，低於 `NO_PIANO_RMS_GATE = 0.03` 只發警示，仍照常輸出電吉他／合成器串音（bleed）。
2. **Track B（`pianosheet/track_b.py`）產出的是單行 Lead Sheet 與三行彈唱譜（Vocal + Piano Accomp）**：右手只負責彈和弦伴奏（除前奏／間奏外不含主旋律）。
3. **唯一產出「主旋律＋伴奏」雙行獨奏譜的 `simplify_solo`（`pianosheet/simplify.py`）只有極簡入門級，且存在明確 Bug**：
   - `PROFILES` 只有 `solo_novice`（右手單音、左手全小節單根音）與 `solo_beginner`（右手 8 分網格單音、左手四分根五交替），沒有 `solo_standard` / `solo_concert`。
   - **前奏／間奏右手空白 Bug**：在 `simplify_solo` 中只要 `bp.vocal_notes` 非空，`raw_melody` 就只取 `vocal_notes` 而完全丟棄 `bp.ins_notes`，導致前奏、間奏與尾奏的器樂旋律變成整段休止符。
   - **雙軌資訊未融合**：即使 `resolve_song_sources` 同時找得到 Track A 的 `raw_transkun.mid` 與 Track B 的 `ss2_dir`，現行 `generate_variant` 在 `src_bp.vocal_notes` 非空時不會載入 Track A，因此兩者從未被融合為一份「右手唱主旋律＋雙手保留原曲鋼琴伴奏靈魂」的獨奏譜。

本專案目標是在**零新增大型模型與零新增套件依賴**的前提下，透過「雙軌智慧融合（Hybrid Track A+B Fusion）」與「無鋼琴多層次獨奏織度引擎（Rich Multi-Layer Solo Texture Engine）」補齊 `solo_standard` 與 `solo_concert` 兩檔主力獨奏譜，並同步修復所有 `solo_*` 檔位的前奏／間奏空白問題（含舊快取自動失效重算）。

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
1. **新增獨立核心模組 `pianosheet/solo_arrange.py`（< 800 行）與 `pianosheet/solo_metrics.py`（< 450 行）**，沿用既有 Variant 管線（快取、白鍵轉調、自動指法、MusicXML/MIDI/PDF/WAV、歌詞注入與 iPad 曲包）。
2. **新增兩個主力獨奏檔位**：`solo_standard`（獨奏・標準）與 `solo_concert`（獨奏・進階），並完整接通 `simplify.py`、`score_assets.py`、`lyrics_xml.py`、`song_pack.py`（含 `DEFAULT_PREWARM_OPTIONS` / `normalize_prewarm_options` / `resolve_prewarm_targets`）、`ui_static/index.html`、`ui_static/app.js`（含 LAN 分享偏好）與 `ui_static/lyrics_ui.js`。
3. **共用連續主旋律縫合 `build_continuous_melody` 與快取版本控制 `SOLO_ALGO_VERSION = 2`**：修復所有 `solo_*` 檔位（含 `solo_novice`、`solo_beginner`）在前奏、間奏、尾奏與人聲整小節休止時的右手空白問題，並讓既有舊快取自動失效重算。
4. **保守型同音連唱去碎化 `coalesce_repeated_melody_notes` 與歌詞協同**：於 `solo_standard` / `solo_concert` 預設啟用，消除歌手同音密集短音節轉成鋼琴時的「機關槍連敲」，同時透過 `lyric_anchor_slots`、`lyric_coalesce_map`、`vocal_bars`、Chord-Melody `top_pitch_midi` 錨點追蹤、統一歌詞 PDF 注入與快取指紋（`LYRICS_INJECT_VERSION = 2`）確保歌詞不飄移、不遺失。
5. **方案 β（呼吸式對話）雙軌融合**：針對有真實鋼琴的歌曲，在共同拍網（`src_bp.measures`）上逐小節計算分離鋼琴軌置信度；在有目標旋律起音的視窗內以 `nearest_active_melody_onset` 查詢最近旋律頂音，鎖定右手 `Voice 1` 並將衝突伴奏音智慧下移八度／替換／剔除；在人聲長音維持或樂句休止處放行 Track A 原曲高音過門（Fill-in），並強制於下一個目標旋律起音前結束。
6. **無鋼琴曲的多層次獨奏織度引擎**：支援段落能量對比（Intro/Verse/Pre-Chorus/Bridge/Chorus/Outro）、左手**嚴格非重疊循序** `1–5–8`／`1–5–10` 分解琶音（手腕轉指演奏，無需仰賴未標記的 `Ped.`，切片音域跨度 `≤ 16`、同時按住跨度嚴格 `≤ 12`）、右手 `Voice 1` 旋律加 `Voice 2` 和聲內聲部與副歌向下疊低八度加厚，以及可選的 `band` stem／原曲低頻節奏組包絡重拍對齊。
7. **硬性 Gate 的 Fail-Closed 保護與客觀驗收指標**：由 `solo_metrics.py` 計算並寫入 `report.json` 與 `proofread.md`；任何硬性 Gate 失敗時執行一次安全備援重試，仍失敗則拒絕產出並清除殘檔。

### Non-Goals
- 不將 `SLOTS_PER_BEAT = 4` 全域改為 `12`，不實作三連音 DP 量化或琶音滾奏摺疊（屬路線 B）。
- 不實作和聲／拍點感知的 Transkun 去幽靈音層或帶持續音記憶的 Track A `split_hands_dp`（屬路線 B）。
- 不在 `engrave.py` 新增 `Ped.` 踏板記號或 `mp` / `mf` / `f` 強弱記號（屬路線 B；因此本次寬分解琶音改為**不依賴踏板的非重疊循序音符設計**，見 §5.1 與 §5.5）。
- 不引入 `DuET`、`MuScriptor`、`Aria-AMT` 等任何新 PyTorch 模型權重（屬路線 C）。
- 不變更 `.pianosheet.zip` Schema v1 結構，不強制改寫既有 iPad 曲包預設匯出內容。

### Anti-Goals
- **不可掩蓋主旋律**：在任何存在目標旋律起音的時刻 `t ∈ active_melody_onsets`，**所有發聲中的右手音符（`slot_on <= t < effective_off`）**皆不可高於 `target_topline[t]`（包含先起音但跨越至 `t` 的高音過門）。
- **不可破壞可彈性邊界**：不可產出任何 `playability_violations`（同時按住跨度 `> 12`、超音數上限、左右手交叉 `LH >= min(RH)`、非正時值或 MIDI 越界）。
- **不可破壞 `music21` 10.5.2 往返一致性**：不可因雙聲部跨小節連音衝突導致 `verify_roundtrip` 失敗。
- **不可污染磁碟快取**：基底 `.musicxml` 必須保持無 `<lyric>` 標籤，歌詞僅於動態注入時附著在 `lyric_anchor_slots`（或舊版 fallback 之 `vocal_bars`）內的 `RH Voice 1`。
- **不可引入非確定性**：同一組輸入重複執行必須產出完全相同的 `ScoreNote` 序列與量化指標（MusicXML UUID / PDF 時戳等既有工具鏈特性不在此限）。

---

## 3. Approaches Considered

| 方案 | 做法摘要 | 優缺點取捨 | 結論 |
|---|---|---|---|
| **方案 1：獨立 `solo_arrange.py` + `solo_metrics.py`，沿用現有 Variant 管線** | 新增兩個單一職責模組，由 `simplify.py` 統一協調共同拍網、快取版本、白鍵轉調（`c_am`）、指法、雕刻與輸出；最小幅更新 profile 清單與歌詞／曲包接線。 | 優點：零破壞既有 UI／快取結構／iPad 曲包；單檔好測、易於控制 `< 800` 行。<br>缺點：需同步更新 `score_assets.py`、`lyrics_xml.py`、`song_pack.py`、`index.html`、`app.js`、`lyrics_ui.js`。 | **已採用（使用者核准）** |
| **方案 2：直接擴充 `simplify.py` 與 `arrange.py`** | 把雙軌融合與多層次織度塞進既有 `simplify_solo` 與 `arrange_accompaniment`。 | `simplify.py` 已 1,030 行，再加入雙軌融合、低頻包絡與後處理消毒會嚴重膨脹，回歸風險高。 | 駁回 |
| **方案 3：另開獨立 Track C CLI（`results/v2-track-c/`）** | 平行建立第三條管線與輸出目錄。 | 與現有 UI 難度切換列、白鍵轉調、自動指法、歌詞 DP 與 `song_pack` 匯出完全脫鉤，接線成本翻倍。 | 駁回 |

---

## 4. Global Constraints & Backward Compatibility

- **執行環境**：Python 3.11（`.venv`），**零新增 pip 套件**（僅使用標準庫與既有 `numpy`、`librosa`、`soundfile`、`music21`；**不使用 `scipy`**，低通濾波明確採用純 `numpy.fft.rfft` 實作）。
- **拍網基準**：維持 `SLOTS_PER_BEAT = 4`（16 分音符格點）。
- **檔案大小**：所有新增模組維持 `< 800` 行（`solo_arrange.py < 800`、`solo_metrics.py < 450`）。
- **授權與使用邊界**：延續 `Docs/project-state.md` 決議，本專案為**個人／非商業用途**；路線 A 不引入任何新模型權重。
- **既有回歸測試零退化**：完成後 `selftest.py`、`selftest_a.py`、`selftest_simplify.py`、`selftest_ui.py`、`selftest_lyrics.py`、`selftest_pack.py` 及新增的 `selftest_solo.py` 必須全數 PASS。
- **`solo_novice` / `solo_beginner` 向後相容**：
  - `build_continuous_melody` **只在該小節與 `bp.vocal_notes` 無任何發聲區間交集（`n.slot_on < m.slot_end and n.slot_off > m.slot_start`）時**才補入 `bp.ins_notes`（或可信的 Track A RH topline）。
  - **人聲參考錨點**：當 `bp.vocal_notes` 非空時，全曲八度平移的基準中位音高 `med` **僅由 `bp.vocal_notes` 計算**（各段 `"ins"` / `"track_a"` 非人聲連續區段各自以區段中位音高獨立鉗制），且 `simplify_solo` 中人聲小節的 `bass_ceiling` 僅以人聲小節的 `min_rh` 計算（非人聲前奏／間奏小節各自使用該小節 `min_rh` 並通過 `_resolve_cross_hand`），確保含有人聲小節的輸出音高與 v1 完全一致。
- **快取版本控制與自動失效（統一由 `is_variant_cache_valid` 把關）**：
  - 於 `pianosheet/simplify.py` 定義 `SOLO_ALGO_VERSION: int = 2` 及共用驗證函式：
    ```python
    def is_variant_cache_valid(profile: str, rep_doc: dict | None) -> bool:
        if not isinstance(rep_doc, dict):
            return False
        if profile.startswith("solo_"):
            return rep_doc.get("algo_version") == SOLO_ALGO_VERSION
        return True
    ```
  - 所有 `solo_*` 變體寫入 `report.json["algo_version"] = SOLO_ALGO_VERSION`。
  - **`generate_variant` 與 `song_pack.py::prewarm_and_pack_song` 兩者皆須呼叫 `is_variant_cache_valid(profile, rep_doc)`**：缺少欄位或版本 `< 2` 的舊快取自動視為失效（預熱路徑直接傳 `force=True` 給 `run_variant_fn`），不需使用者手動 `--force`。
- **決策歸屬標記**：本文件內凡標註 **[使用者核准]** 者來自使用者拍板或直接對齊建議；凡標註 **[設計者決定]** 者為本規格補齊之實作細節，供審查確認。

---

## 5. Detailed Algorithm & Module Contracts

管線執行順序：**Stage 0 → Stage 1 → Stage 2 → Stage 3 → Stage 4 → Stage 5**。

### 5.1 Profile 矩陣、分派規則與跨度契約（`pianosheet/simplify.py`）

- **`PROFILES`**：
  ```python
  PROFILES: tuple[str, ...] = (
      "original",
      "accomp_novice",
      "accomp_beginner",
      "solo_novice",
      "solo_beginner",
      "solo_standard",
      "solo_concert",
  )
  ```
- **`PROFILE_LABELS` & UI 按鈕文案**：
  - `"solo_standard": "Standard Solo"`（UI：`獨奏・標準`）
  - `"solo_concert": "Concert Solo"`（UI：`獨奏・進階`）
- **`PROFILE_LIMITS`（手指實際同時按住的硬性上限，欄位與 `pianosheet/arrange.py::check_playability` 參數完全一致，不修改 `check_playability` 簽名）**：

| Profile | `max_rh_notes` | `max_rh_span` | `max_lh_notes` | `max_lh_span` | 預設指法 **[設計者決定]** |
|---|---:|---:|---:|---:|---|
| `solo_novice` | 1 | 0 | 1 | 0 | `True` |
| `solo_beginner` | 1 | 0 | 2 | 7 | `True` |
| `solo_standard` | 3 | 10 | 2 | 12 | `True` |
| `solo_concert` | 4 | 12 | 3 | 12 | `True` |

- **`PROFILE_BROKEN_LH_SPAN`（獨立常數，供 `solo_arrange.py` 與 `solo_metrics.py` 讀取，不塞入 `PROFILE_LIMITS`）**[設計者決定]**：
  ```python
  PROFILE_BROKEN_LH_SPAN: dict[str, int] = {
      "solo_novice": 0,
      "solo_beginner": 7,
      "solo_standard": 16,
      "solo_concert": 16,
  }
  ```
- **非重疊循序分解跨度契約（無需依賴未標記的 `Ped.`）**[設計者決定]：
  - 由於 `engrave.py` 在路線 A 不輸出 `Ped.` 踏板記號，Stage 4 生成的左手寬分解琶音（`1–5–8`、`1–5–10`，如 `C2 → G2 → E3`）一律設計為**嚴格非重疊的循序音符（`prev.slot_off <= cur.slot_on`）**，靠鋼琴標準手腕轉指（`5–2–1`／`5–3–1`）即可彈奏，**不依賴延音踏板重疊**。
  - 所有進入 `arrange_solo_piano` 產出的最終 `ScoreNote` 一律清除 `pedal_slot_off = None`，確保 `slot_off` 是唯一發聲結束時間。
  - Stage 4 生成的左手分解琶音音符統一標記既有欄位 `ScoreNote.reason = "solo_lh_arp"`，供 `solo_metrics.py` 精準按 `ChordSlice` 分組驗證 `broken_lh_span_violations`。
- **`generate_variant` 統一 Track A 載入與獨立分派規則**：
  - **所有 4 檔 `solo_*` profile**（含 `solo_novice`、`solo_beginner`、`solo_standard`、`solo_concert`）只要 `raw_mid is not None`，**不論 `src_bp.vocal_notes` 是否為空，皆須載入 `raw_transkun.mid`** 並對齊至共同拍網，再執行 Stage 0 `compute_measure_piano_confidence`；讓「有人聲但某段前奏／間奏無 `ins_notes` 的混合曲目」也能在全部 4 檔補齊可信的 Track A topline，同時維持人聲小節不變。
  - 移除舊有 `lvl = "novice" if profile == "solo_novice" else "beginner"` 二元判斷，改為明確分派：
    - `solo_novice` / `solo_beginner` → `simplify_solo(...)`（內部接入 `build_continuous_melody` 修復前奏／間奏空白，含人聲小節保持 v1 輸出）。
    - `solo_standard` / `solo_concert` → 派發給 `arrange_solo_piano(...)`（執行 Stage 0–5 完整雙軌融合與多層次織度編曲）。

### 5.2 Stage 0：共同拍網對齊、前置移調與音訊特徵萃取

1. **共同拍網規則（Canonical Measure / Slot Grid）**[設計者決定]：
   - 當 Track B `res_ss2 is not None` 時，以 **`src_bp.measures` 作為唯一共同拍網**；載入 `raw_transkun.mid` 後，直接呼叫 `quantize_piano_notes(raw_notes, src_bp.measures)` 與 `split_hands_dp(q_notes, src_bp.key_tonic, src_bp.key_mode, measures=src_bp.measures)`，使 Track A 與 Track B 擁有完全一致的 `slot_on` / `slot_off` 座標。
   - 僅在 `res_ss2 is None`（純鋼琴無 `ss2`）時，才呼叫 `build_measures_for_track_a(...)` 建立 `measures`。
2. **轉調順序不變量**：若 `key_mode == "c_am"`，一律**先**對 `bp.vocal_notes`、`bp.ins_notes`、已對齊的 `track_a_notes` 與 `bp.chords` 完成移調與重拼（`transpose_notes_and_chords`），**再**進入 Stage 0 置信度與後續音域鉗制、融合、編曲。
3. **逐小節鋼琴置信度 `compute_measure_piano_confidence`**（前置至 Stage 0，供 Stage 1 與 Stage 3 共用）：
   ```python
   @dataclass(frozen=True)
   class MeasurePianoConf:
       measure_index: int
       confident: bool
       note_count: int
       mean_velocity: float
       bar_rms_ratio: float | None  # None 表示無音訊可用（例如單元測試）

   def compute_measure_piano_confidence(
       measures: list[MeasureInfo],
       track_a_notes: list[ScoreNote],
       piano_wav_path: Path | None,
       audio_path: Path | None,
       ta_rms_ratio: float | None,
       ta_sep_mode: str | None = None,
   ) -> tuple[dict[int, MeasurePianoConf], bool]:  # (per_bar, global_disabled)
   ```
   - `ta_rms_ratio` 讀取自 Track A `report.json["separation"]["rms_ratio"]`；`ta_sep_mode` 讀取自 `report.json["separation"]["mode"]`（`"none"` | `"piano"` | `"instrumental"` | `None`）。
   - **純鋼琴直轉例外**：若 `ta_sep_mode == "none"`（明確未做音源分離的純鋼琴獨奏錄音），直接設定 `global_disabled = False`；對所有經過分離的音軌（`ta_sep_mode != "none"`），一旦判定 `global_disabled == True`，即**同時禁止 Track A 進入 Stage 1 topline 與 Stage 3 融合**（即使全曲 `bp.vocal_notes` 為空亦然）。
   - **有音訊模式**（`piano_wav_path` 與 `audio_path` 皆存在且可讀）：計算各小節 `bar_rms_ratio = rms(piano[start_s:end_s]) / max(1e-6, rms(orig[start_s:end_s]))`。
     - 單一小節判定通過：`note_count >= 2` 且 `mean_velocity >= 32.0` 且（`bar_rms_ratio >= 0.08` 或（`note_count >= 4` 且 `bar_rms_ratio >= 0.045`））。
     - **稀疏友善型全曲串音防護閘門（Sparse-Aware Global Bleed Guard）**[設計者決定]：僅在符合下列任一條件時設定 `global_disabled = True`（整曲關閉融合、改走 Stage 4），避免誤殺「只在少數段落彈鋼琴」的稀疏真鋼琴曲：
       1. `ta_rms_ratio is not None and ta_rms_ratio < 0.03` **且**全曲沒有任何小節達到 `bar_rms_ratio >= 0.15`；或
       2. 取**活躍鋼琴小節集合** `active_bars = [c for c in confs.values() if c.note_count >= 2 and c.bar_rms_ratio is not None]`（排除空白／無鋼琴段落）：若 `active_bars` 非空，且 `mean(c.bar_rms_ratio for c in active_bars) < 0.12` **且** `max(c.bar_rms_ratio for c in active_bars) < 0.18`（代表活躍小節均勻偏低，屬全曲低電平串音）。
   - **無音訊模式**（任一音訊路徑缺失或不可讀，`bar_rms_ratio = None`）：
     - **明確停用**所有基於 `bar_rms_ratio` 的全曲閘門（上述條件 1 的 `bar_rms_ratio` 與條件 2 皆略過）；
     - 僅依 `note_count >= 2 and mean_velocity >= 32.0` 判定單一小節 `confident`；若呼叫端明確傳入 `ta_rms_ratio is not None and ta_rms_ratio < 0.03`，才設 `global_disabled = True`。
4. **低頻節奏組包絡萃取 `extract_low_end_groove`**：
   ```python
   @dataclass(frozen=True)
   class LowEndGroove:
       signal_source: str                      # "band_stem_lowpass_180hz" | "orig_audio_lowpass_180hz" | "unavailable"
       peak_slots: frozenset[int]              # 全曲絕對 16 分音符格點（與 ScoreNote.slot_on 同座標系）
       bar_rel_peak_slots: dict[int, list[int]]  # measure_index -> 小節內相對格點 [0, m.total_slots)
   ```
   - 來源優先序：`stems/band.mp3`（標記 `"band_stem_lowpass_180hz"`）→ `bp.audio_path`（標記 `"orig_audio_lowpass_180hz"`）→ 無音訊（標記 `"unavailable"`，兩集合皆空）。
   - 訊號處理 **[設計者決定]**：以 `librosa` 讀取 `sr=22050` mono，使用純 **`numpy.fft.rfft` / `irfft` `< 180 Hz` 零相位頻域遮罩**低通濾波（**零 `scipy` 依賴**），計算 frame RMS 能量包絡的一階正差分（half-wave rectified flux），按各小節 `[start_s, end_s]` 投影到 16 分音符格點，取小節內高於 `mean + 0.8 * std` 且為局部極大值的格點。

### 5.3 Stage 1：全曲連續主旋律縫合 `build_continuous_melody`

```python
@dataclass(frozen=True)
class MelodyBuildResult:
    notes: list[ScoreNote]              # RH voice=1, non-overlapping, clamped
    active_melody_onsets: set[int]      # 所有目標旋律音的起音 slot
    target_topline: dict[int, int]      # slot_on -> 目標頂音 MIDI (僅定義於 active_melody_onsets)
    bar_sources: dict[int, str]         # measure_index -> "vocal" | "ins" | "track_a" | "empty"
    solo_source: str                    # "hybrid_fusion" | "track_b_vocal" | "track_a_topline"
    vocal_bar_count: int
    ins_filled_bar_count: int
```

- **查詢最近旋律起音輔助函式**（禁止對非旋律起音直接索引 `target_topline[slot]`）：
  ```python
  def nearest_active_melody_onset(
      slot: int,
      active_onsets: set[int],
      target_topline: dict[int, int],
      window: int = 1,
  ) -> tuple[int, int] | None:
      """Return (nearest_onset, topline_midi) within ±window; ties pick lower pitch (stricter ceiling)."""
  ```
  - 優先精確匹配 `slot in active_onsets`；否則檢查 `{s for s in range(slot - window, slot + window + 1) if s in active_onsets}`，依 `(abs(s - slot), target_topline[s], s)` 取最小者（同距離時取較低音高作為更嚴格天花板，確保不遮蔽任一側旋律）。
- **逐小節來源優先序（修復前奏／間奏空白 Bug，且保護跨小節延續人聲）**：
  1. **發聲區間交集判定 `"vocal"`**：只要有任何 `n in bp.vocal_notes` 與小節 `m` 有發聲區間交集（`n.slot_on < m.slot_end and n.slot_off > m.slot_start`），即將該小節標記為 `bar_sources[m.index] = "vocal"`（即使該小節沒有新的人聲起音、僅有前一小節跨小節延續進來的人聲長音，亦不可誤判為休止）。僅取 `vocal_notes` 填入 `RH Voice 1`，絕不混入 `ins_notes` 或 Track A 音符（長音維持期間的鋼琴對話留給 Stage 3 的 `RH Voice 2`）。
  2. 否則若該小節內有任何 `bp.ins_notes`（`n.slot_on < m.slot_end and n.slot_off > m.slot_start`）：取該小節 `ins_notes`（`"ins"`，涵蓋 Intro / Interlude / Outro 與人聲整小節休止）。
  3. 否則若 `track_a_notes` 在該小節有 RH 音符，**且 `not global_disabled` 且（`ta_sep_mode == "none"` 或 `piano_conf[m.index].confident`）**：取每個 `slot_on` 最高 RH 音（`"track_a"`）。對分離音軌而言，一旦 `global_disabled == True`，**即使全曲無人聲亦不得取用 Track A**。
  4. 否則標記 `"empty"`。
  - **非人聲段落接回人聲的尾端裁切**：若某 `"ins"` 或 `"track_a"` 旋律音的 `slot_off` 越過後續第一個 `"vocal"` 音符的 `first_vocal_slot_on`，須截短至 `<= first_vocal_slot_on`，避免器樂填音蓋進人聲入口。
  - **無可用旋律時 Fail-Closed**：若全曲縫合後 `not melody.notes`（例如無 `vocal_notes`、無 `ins_notes` 且 Track A 被 `global_disabled` 封鎖），拋出 `PianoSheetError("No valid vocal, instrumental, or confident piano melody source available for solo arrangement")`。
- **去重與不重疊化**：同一 `slot_on` 多音時保留最高音（同音高取較長／較強者）；相鄰音若 `prev.slot_off > cur.slot_on` 則將 `prev.slot_off` 截短至 `cur.slot_on`。
- **樂句級八度鉗制（保護人聲小節不漂移）**[設計者決定]：
  - 若 `bp.vocal_notes` 非空：**全曲八度平移的基準中位音高 `med` 僅由 `bp.vocal_notes` 計算**並套用至人聲段落；非人聲連續段落（`"ins"` / `"track_a"`）則各自以區段中位音高獨立鉗制進目標音域 `[lo, hi]`，避免新增前奏／間奏拉動全曲 `med` 而改變既有 vocal bar 八度。
  - 若全曲無 `bp.vocal_notes`，則依整體旋律中位音高平移後逐音鉗制離群值。
  - 目標音域：`solo_novice` / `solo_beginner` 為 `[60, 79]`（C4–G5）；`solo_standard` 為 `[60, 81]`（C4–A5）；`solo_concert` 為 `[60, 84]`（C4–C6）。
- **`solo_source` 定義（對齊歌詞系統）**：
  - 全曲無 `vocal_notes` 且採用 `track_a_notes` topline → `"track_a_topline"`。
  - 有 `vocal_notes` 且至少 1 個小節成功執行雙軌融合 → `"hybrid_fusion"`。
  - 其餘（有 `vocal_notes`、無雙軌融合，或純 Track B）→ `"track_b_vocal"`。

### 5.4 Stage 2：保守型同音連唱去碎化 `coalesce_repeated_melody_notes`

僅套用於 `solo_standard` 與 `solo_concert`（`solo_novice` / `solo_beginner` 維持既有 `_simplify_melody_monophonic`）。

```python
def coalesce_repeated_melody_notes(
    melody_notes: list[ScoreNote],
    measures: list[MeasureInfo],
) -> tuple[list[ScoreNote], int, dict[int, int]]:  # (notes, count, coalesce_map)
```

- **合併條件（全部成立才合併 `prev` 與 `cur`）**[設計者決定]：
  1. 兩音屬於**同一小節**（絕不跨小節線合併）。
  2. 音高完全相同（`prev.midi == cur.midi`）。
  3. 間隔極短（`0 <= cur.slot_on - prev.slot_off <= 1`）。
  4. `cur` 位於弱拍細分格：令 `rel = cur.slot_on - m.active_slot_start`，須符合 `rel % 2 == 1`（奇數 16 分音符），**或**為同拍第 3 個以上同音短敲且位於弱八分 `rel % 4 == 2`。
  5. `cur.dur_slots <= 2` 且合併後 `cur.slot_off - prev.slot_on <= 4`（最長合併為一拍四分音符，避免吞掉主幹長音）。
- **保留原則**：`rel == 0`（小節首拍）與半小節強拍永不作為被吞併的 `cur`。
- 合併完成後重新計算 `active_melody_onsets` 與 `target_topline`，並同步輸出：
  - `effective_vocal_onsets`（屬於 `bar_sources[m] == "vocal"` 的目標起音集合，持久化為 `report.json["lyric_anchor_slots"]`）；
  - `coalesce_map: dict[int, int]`（被合併掉的 `cur.slot_on -> 存活主音 prev.slot_on`，持久化為 `report.json["lyric_coalesce_map"]`）。

### 5.5 Stage 3：方案 β（呼吸式對話）雙軌融合

對每個滿足 `not global_disabled and piano_conf[m.index].confident` 的小節（其餘小節交由 Stage 4 生成）：

1. **主動旋律視窗（Active Melody Window）**：使用 `hit = nearest_active_melody_onset(nt.slot_on, active_melody_onsets, target_topline, window=1)` 判定；當 `hit is not None`（記 `t_near, top = hit`）：
   - `RH Voice 1` 強制鎖定為 `target_topline[t_near]`。
   - 衝突判定：任何 Track A 伴奏音若 `p > top - 3`：
     - 優先反覆下移八度 `p -= 12` 直到 `p <= top - 3`；
     - **拒絕條件**（符合任一即不可直接採用該下移音）：① `p < 36`（過低混濁）；② 當下小節有確定和弦低音且 `p < bass_midi` 且 `p < 48`（破壞轉位與聲部走向）；③ 與同時刻已保留音音級重複且不屬低音八度；④ **復合小九度（`b9`）衝突**——因已滿足 `p <= top - 3`，故精確判定為 `(top - p) >= 13 and (top - p) % 12 == 1`（例如低 `13`、`25` 半音），**明確放行大七度（`top - p == 11`）**。
     - 若下移被拒，改搜尋最近合法和弦內音 `c ∈ [max(48, bass_midi + 5), top - 3]`（須符合當下和弦 `chord_pcs`、不與已選音重複，且**套用相同的復合小九度衝突檢查**）；仍無合法候選則直接剔除。
2. **人聲長音維持／樂句休止視窗（Breathing Dialogue Window）**：當 `nearest_active_melody_onset(nt.slot_on, ..., window=1) is None`，且滿足以下任一條件：(a) 該時刻無旋律音發聲；或 (b) 當前旋律音已持續發聲 `>= 4 slots`（一拍以上）：
   - 允許保留 Track A 的原曲過門填音（Fill-in）。
   - **結束邊界硬規則**：任何高於下一目標旋律音的 Fill-in 音符，**必須截短至 `slot_off <= next_active_melody_onset`**（絕不可跨越進下一個目標旋律起音），並清除 `pedal_slot_off = None`。
   - 在 `solo_standard` 中，過門音仍置於安全音域且不超越該樂句主旋律高點；
   - 在 `solo_concert` 中，允許高音過門 `p >= held_melody + 3` 浮上 `RH Voice 1`（或 `Voice 2`），但僅限同時刻 `RH` 音數 `<= max_rh_notes` 且總跨度 `<= max_rh_span`；超出跨度則摺疊至 `<= held_melody - 3`。
3. **聲部配置與低音補底**：
   - `LH (voice=1)`：從過濾後的 Track A 低音區挑選 `1–2` 音（`solo_standard`）或 `1–3` 音（`solo_concert`），遵守同時按住跨度 `<= 12` 與 `LH < min(RH)`。若某小節／和弦切片 Track A 完全沒有左手音，依 `bp.chords` 補入對應根音／轉位低音，避免出現「懸空右手」。
   - `RH (voice=2)`：從過濾後的 Track A 中音區挑選和弦內填音，每起音最多 `1` 音（`solo_standard`）或 `2` 音（`solo_concert`），且嚴格遵守與 `Voice 1` 合併後的 `max_rh_notes` 與 `max_rh_span` 上限。

### 5.6 Stage 4：無鋼琴／非融合小節的多層次獨奏織度引擎

支援 `4/4`、`3/4`、`6/8`、`12/8`、`2/4`（其他拍號依 `bar_slots` 自動對齊半小節與拍點步長）。所有左手音符一律檢查 `LH < min(RH)`、同時按住跨度 `<= 12`，且分解琶音為**嚴格非重疊循序音符**（`prev.slot_off <= cur.slot_on`），並標記 `reason = "solo_lh_arp"`：

| 段落 | `solo_standard`（右手 `≤3` 音 / 跨度 `≤10`；左手 `≤2` 音） | `solo_concert`（右手 `≤4` 音 / 跨度 `≤12`；左手 `≤3` 音） |
|---|---|---|
| **Intro / Outro** | LH：`1–5–8` 循序非重疊分解琶音（8 分步長，可跨至 `1–5–10` ≤16）<br>RH：連續主旋律單音（小節首拍長音可加 6 度／3 度雙音） | LH：`1–5–8–10` 寬循序分解琶音（≤16，非重疊轉指）<br>RH：主旋律＋`Voice 2` 和弦內持續音（長音尾補輕巧經過音） |
| **Verse** | LH：`1–5–8` 或 `1–5–10` 循序分解琶音（`4/4` 每拍 2 個 8 分音；`6/8`、`12/8` 依 3 個 8 分一組）<br>RH：旋律為主，小節強拍偶加 3/6 度內聲部雙音 | LH：`1–5–10` 循序分解琶音＋弱拍內聲部延留（不跨拍重疊超 12）<br>RH：`Voice 1` 旋律＋`Voice 2` 拍點和弦內音 |
| **Pre-Chorus / Bridge** | LH：八分音符推進低音（根–五–八–五交替）<br>RH：旋律＋`Voice 2` 拍點內聲部和弦音交替 | LH：八分推進低音＋反拍根五雙音<br>RH：`Voice 1` 旋律＋`Voice 2` 推進式內聲部；樂句長音拍尾自動補 1–2 音經過音 Fill-in（絕不跨越進下一個目標旋律起音） |
| **Chorus** | LH：切分八度／五度低音律動（`4/4`：`6+2+8` 或對齊 `low_end_groove.peak_slots`）<br>RH：強拍旋律向下加厚 3/6 度或柱式和弦（2–3 音） | LH：八度重低音 `[bass - 12, bass]` 切分律動（優先對齊 `low_end_groove.peak_slots`，無音訊退回 `4/4` 切分模板）<br>RH：Chord-Melody 柱式和弦頂音＋**向下疊低八度** `[melody - 12, melody]`（嚴格維持 `max(RH_sounding(t)) == target_topline[t]`） |

- **Chord-Melody 與八度加厚不變量**：所有副歌加厚音一律**向下**疊加（`p <= top - 3`，八度加厚為 `top - 12`）；若 `top - 12` 低於或撞到左手音高，則改疊最近和弦內音或放棄八度加厚（優先保住旋律頂音與不交叉）。
- **無和弦／純 Track A 備援**：若某小節缺乏 `bp.chords`，從 Track A 左手最低音萃取根音或沿用前一合法和弦。

### 5.7 Stage 5：後處理消毒器、`music21` 10.5.2 雙聲部安全與 Fail-Closed 備援

所有由 Stage 3 與 Stage 4 產出的音符合併後，一律通過單一確定性消毒函式 `sanitize_solo_notes`：

1. **清除殘留踏板元資料**：將所有音符的 `pedal_slot_off = None`，確保 `slot_off` 為唯一發聲結束座標。
2. **全發聲區間 Topline 不變量強制修正（`slot_on <= t < slot_off`）**：
   - 對每個 `t ∈ active_melody_onsets`，記 `top = target_topline[t]`：
     - 確認 `RH Voice 1` 存在 `slot_on == t` 且 `midi == top` 的音符；
     - 凡 `RH` 音符滿足 `slot_on == t` 且 `midi > top` → 直接移除；
     - 凡 `RH` 音符滿足 `slot_on < t < slot_off` 且 `midi > top`（含先起的高音 Fill-in 跨過 `t`）→ 將 `slot_off` 截短至 `t`（若 `slot_off <= slot_on` 則移除）。
3. **Profile 同時按住上限與不交叉裁切**：依 `PROFILE_LIMITS[profile]` 逐起音檢查同時發聲音數、同時按住跨度與 `LH < min(RH)`；衝突時依優先序「先移除 `RH Voice 2` / 過門 → 再移除 `RH` 和聲加厚音（保留 `target_topline[t]`）→ 最後將 `LH` 下移八度或減音」裁切，**永不刪除 `target_topline[t]`**。
4. **同聲部不重疊**：同一 `(staff, voice)` 內相鄰起音若 `prev.slot_off > cur.slot_on`，將 `prev.slot_off` 截短至 `cur.slot_on`；移除 `slot_off <= slot_on` 的退化音。
5. **`music21` 10.5.2 雙聲部跨小節連音安全規則**（對齊 `pianosheet/hand_split.py` L259–297）：
   - 將所有 `voice == 2` 的音符強制截斷在小節線內（`slot_off <= m.slot_end`），確保 `Voice 2` 不跨小節線。
   - 若某 `voice == 1` 旋律長音跨越小節線 `b_end`（`s_on < b_end < slot_off`），檢查同譜表是否存在 `s_on < o < b_end` 的其他起音：若干擾起音來自 `voice == 2`，優先截斷／移除該 `voice == 2` 起音讓 `Voice 1` 保留跨小節連音；若無法避免（同一 `Voice 1` 內部），則將長音截斷至 `b_end`，確保 `verify_roundtrip` 100% 通過。
6. **重拼與排序**：以 `spell_midi_in_key(midi, tonic, mode)` 更新所有 `spelling`，依 `(slot_on, staff, voice, midi)` 排序。
7. **Staging 暫存目錄原子發布、Fail-Closed 與單次安全備援（`generate_variant` 執行期契約）**：
   - 所有輸出檔案（`.musicxml`、`.mid`、Hard Gate 檢驗、`.pdf`、`.piano.wav`、`.compare.wav`、`report.json`、`sync_map.json`、`proofread.md`）一律先寫入同層暫存目錄 `staging_dir = v_base / song_id / f".{variant_key}.staging.{uuid4_hex}"`。
   - **單次安全備援重試**：若 `solo_standard` 或 `solo_concert` 有任一 Hard Gate 失敗，清空 `staging_dir` 內嘗試產物，記錄 `report["fallback_reason"]`，退回**極簡安全編曲**（單音 `RH Voice 1` 目標旋律＋每和弦切片單音 `LH` 根音，`max_lh_notes=1, span<=12`），重新消毒、雕刻並複驗全部 4 項 Hard Gates。
   - **通過後原子發布**：全部 4 項 Hard Gates 皆通過且 PDF/WAV 完成後，以目錄交換（若既有 `var_dir` 存在則先改名為 `.{variant_key}.old.{uuid4_hex}`，再將 `staging_dir` 原子改名為 `var_dir`，最後刪除 `.old`）發布。
   - **Fail-Closed（含舊快取清除）**：若單次備援後仍有任一 Hard Gate 失敗，`shutil.rmtree(staging_dir, ignore_errors=True)`；且若磁碟上原本已存在不合規／過期的舊 `var_dir`（`not is_variant_cache_valid(profile, old_rep)`），一併 `shutil.rmtree(var_dir, ignore_errors=True)`，再拋出 `PianoSheetError(...)`，保證無論新檔或舊違規快取都不會留在 UI 可讀路徑上。

---

## 6. Objective Evaluation & Automated Quality Gates (`pianosheet/solo_metrics.py`)

`compute_solo_metrics(...) -> dict` 的結果寫入 `report.json["solo_metrics"]` 並渲染至 `proofread.md` 的專屬區段：

### 6.1 硬性通過門檻（Hard Gates — 觸發 §5.7 Fail-Closed / Fallback）
| 指標 | 定義 | 門檻 |
|---|---|---|
| `playability_violations` | `check_playability(final_notes, **PROFILE_LIMITS[profile])` 長度 | `== 0` |
| `topline_invariant_violations` | 對所有 `t ∈ active_melody_onsets`，定義 `eff_off(n) = max(n.slot_off, n.pedal_slot_off or n.slot_off)`、`has_v1_target = any(n.staff == "RH" and n.voice == 1 and n.slot_on == t and n.midi == target_topline[t] for n in final_notes)` 與 `sounding = [n.midi for n in final_notes if n.staff == "RH" and n.slot_on <= t < eff_off(n)]`；若 **`(not has_v1_target) or (not sounding) or (max(sounding) != target_topline[t])`**（顯式防護空列表不呼叫 `max()`）則計 `1` 次違規 | `== 0` |
| `broken_lh_span_violations` | **僅針對 Stage 4 生成且標記 `reason == "solo_lh_arp"` 的左手音符**，依 `ChordSlice`（`_build_chord_slices`）分組，計算 `max(midi) - min(midi) > PROFILE_BROKEN_LH_SPAN[profile]`（16）的切片數（`hybrid_fusion` 小節略過，其左手仍須過 `check_playability` 的同時按住 `<= 12`） | `== 0` |
| `roundtrip_ok` | `bool(verify_roundtrip(xml_path, mid_path, logical, bp.bpm)["ok"])`（`verify_roundtrip` 回傳 `dict`，須取 `["ok"]` 欄位） | `is True` |

### 6.2 品質與回歸指標（Pipeline Regression Metrics）
| 指標 | 明確分子／分母定義 | 參考目標／解讀 |
|---|---|---|
| `vocal_onset_recall` | **Recall 定義**：分子 = `effective_vocal_onsets`（Stage 2 合併後且屬於 `bar_sources[m] == "vocal"` 的目標旋律起音）中，在 `final_notes` 的 `RH Voice 1` 內有 `±1 slot` 且同音高（`midi == target_topline[t]`）命中的數量；分母 = `len(effective_vocal_onsets)`（若為 0 則回傳 `null`） | `>= 0.98`（管線內保留率回歸，非絕對轉錄準確度） |
| `raw_vocal_onset_recall` | 同上，分母 = 原始未合併 `bp.vocal_notes` 起音數（搭配 `coalesced_count` 解讀合併影響） | 監控指標 |
| `intro_interlude_coverage` | 在含有 `bp.ins_notes`（或純 Track A topline）且無 `vocal_notes` 的小節中，編曲後 `RH` 非空小節數 ÷ 此類小節總數 | `== 1.00`（驗證前奏／間奏空白 Bug 已根除） |
| `isolated_16th_rest_ratio` | **自 `final_notes`（`RH Voice 1`）與 `bp.measures` 確定性重建**：將 `RH Voice 1` 音符裁切進各小節 `[m.slot_start, m.slot_end]` 並合併排序，枚舉小節內所有間隙區間 `[a, b]` 為 `rest_intervals`；孤立 16 分休止符為滿足 `b - a == 1 and a > m.slot_start and b < m.slot_end` 的間隙。公式 = 孤立 16 分休止符數 ÷ `max(1, rh_v1_note_segments + rest_intervals)` | `<= 0.08` |
| `micro_note_ratio` | `RH Voice 1` 中長度 `== 1 slot` 的音符數 ÷ `max(1, RH Voice 1 音符總數)` | 監控指標 |
| `coalesced_count` | `coalesce_repeated_melody_notes` 合併的同音短音次數 | 監控指標 |
| `hybrid_fused_bars` / `total_bars` | 成功執行雙軌融合的小節數與總小節數 | 區分有鋼琴與無鋼琴曲目行為 |
| `chorus_verse_density_ratio` | （Chorus 每拍平均音符數）÷（Verse 每拍平均音符數）；兩段落皆存在時計算，否則 `null` | `>= 1.15` |
| `chorus_verse_register_span_delta` | （Chorus 平均同時音域寬度 − Verse 平均同時音域寬度）；兩段落皆存在時計算 | `>= 0` |
| `low_end_alignment_rate` | 在 `low_end_groove.peak_slots` 有峰值的 Chorus/Bridge 小節中，左手起音命中 `peak_slots` `±1 slot` 的比例（必附 `low_end_signal_source`） | 監控指標（低頻節奏組包絡，非純 bass GT） |

> [!NOTE]
> **驗收口徑說明**：上述自動指標主要衡量**管線回歸與結構可彈性**，不可替代對「絕對轉錄準確度」或「主觀好聽度」的評估。本專案（路線 A）不含外部人工標註旋律集，因此 5 首實曲驗收採「**Hard Gates 全過 + Pipeline Metrics 報告 + PDF 譜面目視抽檢（確認前奏非空、雙聲部可讀性、Chord-Melody 排版乾淨）**」並行，必要時輔以輸出 WAV 試聽確認。

### 6.3 本機 5 首實曲驗證基準集（皆已存在於 `results/`）
1. `adele-someone-like-you`（`separation.rms_ratio = 0.3886` → 驗證 `hybrid_fusion` 融合＋主旋律不被掩蓋）
2. `rihanna-stay`（`separation.rms_ratio = 0.6005` → 驗證慢歌雙軌融合＋前奏／間奏覆蓋）
3. `Good_Without`（`separation.rms_ratio = 0.107` → 驗證稀疏友善逐小節置信度／全曲串音防護行為＋`band` stem 低頻包絡織度引擎）
4. `RWC_P041`（僅 Track B `ss2` → 驗證無 Track A 情況下規則織度引擎＋段落對比）
5. `RWC_P079`（僅 Track B `ss2` → 驗證跨拍號／轉調 `c_am` 與歌詞動態注入相容）

---

## 7. File-Level Integration Map

### 新增檔案
- `pianosheet/solo_arrange.py`（< 800 行）：`MelodyBuildResult`、`MeasurePianoConf`、`LowEndGroove`、`nearest_active_melody_onset`、`compute_measure_piano_confidence`、`extract_low_end_groove`、`build_continuous_melody`、`coalesce_repeated_melody_notes`、`arrange_solo_piano`、`sanitize_solo_notes`。
- `pianosheet/solo_metrics.py`（< 450 行）：`compute_solo_metrics`、`format_solo_metrics_markdown`。
- `pianosheet/selftest_solo.py`：單元與突變測試，涵蓋：
  - 前奏／間奏空白修復、跨小節延續人聲不被覆蓋、`solo_novice` / `solo_beginner` 舊快取（無 `algo_version`）自動失效重算（含 `prewarm_and_pack_song` 路徑）；
  - `global_disabled=True` 在全曲無人聲且分離音軌時封鎖 Track A topline（`ta_sep_mode="none"` 純鋼琴例外）；
  - 人聲小節 `med` / `bass_ceiling` 錨定於原始 `bp.vocal_notes`，不因新增前奏而改變八度；
  - `nearest_active_melody_onset`（`±1 slot` 同距離取較低天花板）；
  - 稀疏真鋼琴曲不被 Global Bleed Guard 誤殺＋`bar_rms_ratio=None` 停用 RMS 閘門；
  - 同音合併＋`lyric_anchor_slots` / `lyric_coalesce_map` 歌詞不飄移＋合併音節溢出；
  - 方案 β 融合下移八度、精確復合小九度（`b9`）衝突（放行大七度 `11` 半音）、高音 Fill-in 跨進下個旋律起音時被截短；
  - 全發聲區間 Topline 不變量（`slot_on <= t < slot_off`）＋空 `sounding` 列表計違規不拋例外；
  - Chorus 向下疊八度不變量；
  - 非重疊 `1–5–10` 分解跨度（`reason="solo_lh_arp"`, `<= 16`）與同時按住 `<= 12`；
  - `music21` 雙聲部跨小節連音 round-trip（`["ok"] is True`）、Staging 原子發布與 Fail-Closed 清除舊失效快取；
  - `solo_metrics` Recall 分母與 `isolated_16th_rest_ratio` 精確性；
  - `lyrics_xml.py` Chord-Melody `top_pitch_midi`、`lyric_anchor_slots` 過濾與 `ui.py` / `song_pack.py` 統一歌詞 PDF 快取檔名；
  - 雙軌曲目 `variant_solo` 分頁與 `lyrics_ui.js` 旋律視圖判斷。

### 修改檔案
- `pianosheet/simplify.py`：
  - 新增 `SOLO_ALGO_VERSION: int = 2` 與共用函式 `is_variant_cache_valid(profile, rep_doc)`；`generate_variant` 快取檢查呼叫之。
  - 擴充 `PROFILES`、`PROFILE_LIMITS`（僅含 `check_playability` 參數）、`PROFILE_BROKEN_LH_SPAN`、`PROFILE_LABELS` 加入 `solo_standard`、`solo_concert`。
  - `resolve_song_sources` 額外回傳 `piano_wav`（`v2-track-a/<id>/piano.wav`）、`band_mp3`（`v2-track-a/<id>/stems/band.mp3`）、`ta_rms_ratio`（`report.json["separation"]["rms_ratio"]`）與 `ta_sep_mode`（`report.json["separation"]["mode"]`）。
  - `generate_variant` 對**所有 4 檔 `solo_*`** 只要 `raw_mid is not None` 皆載入 `raw_transkun.mid` 並對齊至 `src_bp.measures`（若有 `ss2`）；移除舊有二元 `novice/beginner` 分派，對 `solo_standard` / `solo_concert` 派發至 `arrange_solo_piano(...)`；全程於 `staging_dir` 內執行雕刻、Gate 驗證與單次安全備援，通過後原子發布，Fail-Closed 時刪除 `staging_dir` 與舊失效 `var_dir`。
  - 在 variant `report.json` 寫入 `"algo_version"`、`"vocal_bars"`、`"lyric_anchor_slots"`（`sorted(effective_vocal_onsets)`）、`"lyric_coalesce_map"`（`{str(raw_on): anchor_on}`）、`"fallback_reason"`（若觸發）、`"solo_metrics"`，並於 `proofread.md` 渲染指標摘要。
- `pianosheet/score_assets.py`（L60–102、L224–250）：
  - 新增 `LYRICS_INJECT_VERSION: int = 2` 與共用檔名計算函式 `lyrics_pdf_cache_filename(cache_prefix, revision, xml_path, sync_map=None, solo_meta=None) -> str`（哈希 `(LYRICS_INJECT_VERSION, xml_bytes, sync_map, solo_meta)`，產生 `{cache_prefix}_r{rev}_s{fp}_l1.pdf`）。
  - `_resolve_xml_view_kind` 將前綴放寬為 `("solo_novice__", "solo_beginner__", "solo_standard__", "solo_concert__")`。
  - 新增 `_read_variant_lyrics_meta` 讀取 `{solo_source, vocal_bars, lyric_anchor_slots, lyric_coalesce_map}` 並傳入 `inject_lyrics_into_musicxml`（供 `inject_lyrics_for_score` 與 `ui.py` 共用）。
- `pianosheet/lyrics_xml.py`（L80–240、L585–636）：
  - `extract_xml_note_slots` 在讀取 `<chord/>` 子音時同步更新該主音槽的 `slot["top_pitch_midi"] = max(slot["top_pitch_midi"], chord_midi)`（`<lyric>` 仍依 MusicXML 規範掛載於該和弦柱主 `<note>`）。
  - `_dedupe_slots_by_onset` 優先保留 `voice == "1"`，同為 `voice == "1"` 時以最高 `top_pitch_midi` 決勝。
  - `inject_lyrics_into_musicxml` 接受選配 `vocal_bars: set[int] | None = None`、`lyric_anchor_slots: set[int] | None = None`、`lyric_coalesce_map: dict[int, int] | None = None`；`use_lyric_tags` 接受 `solo_source in {"track_b_vocal", "hybrid_fusion"}`。
  - `variant_solo` 分支：若 `lyric_anchor_slots` 存在（v2 獨奏譜），嚴格過濾候選音槽為 `s["voice"] == "1" and s["slot_on"] in lyric_anchor_slots`（排除同小節內的非目標 Voice 1 音）；舊版無該欄位時退回 `vocal_bars`（若存在）與 `voice == "1"`。
  - **合併音節映射與溢出規則**：DP 匹配前，若音節的 `slot_on` 出現於 `lyric_coalesce_map`，直接映射至 `surviving_anchor_slot_on`；多個音節映射到同一錨點時依時間順序串接至 `<lyric><text>`（CJK 或 `syllabic in {"middle", "end"}` 直接串接；獨立拉丁詞以空白串接）。未命中 `lyric_coalesce_map` 但落於前一已匹配槽位 `[slot_on, slot_off)` 內的未匹配音節，亦依相同規則併入前一槽位。
- `pianosheet/ui.py`（L359–409、L752–819）：
  - `render_cached_lyrics_pdf` 改為共用 `score_assets.lyrics_pdf_cache_filename`（納入 `LYRICS_INJECT_VERSION` 與 `solo_meta`）及 `score_assets.inject_lyrics_for_score`（或傳入完整 `_read_variant_lyrics_meta`），消除漏傳獨奏錨點的獨立呼叫路徑。
  - `_prune_old_lyrics_pdfs` 正則更新為 `rf"^{re.escape(cache_prefix)}_r(\d+)(?:_s[0-9a-f]+)?_l1\.pdf$"`，同時清除舊 revision 與同 revision 過期 `score_fp` 的快取 PDF。
- `pianosheet/song_pack.py`（L75–79、L167–180、L733–805、L916–970）：
  - `DEFAULT_PREWARM_OPTIONS` 新增 `"solo_standard": False`、`"solo_concert": False`（`normalize_prewarm_options` 會自動沿用）。
  - `resolve_prewarm_targets` 在 `opts["solo_standard"]` / `opts["solo_concert"]` 為 `True` 且（`has_raw_mid` 或 `has_ss2`）時加入 `(profile, "original", True)`（若 `opts["white_key"]` 則另加 `(profile, "c_am", True)`）。
  - `prewarm_and_pack_song` 改為呼叫 `is_variant_cache_valid(profile, rep_doc)`；舊版 `solo_*` 快取即使檔案齊全亦強制傳 `force=True` 重算。
  - `_lyrics_pdf_cache_path` 與 `prewarm_and_pack_song` 優先以 `score_assets.lyrics_pdf_cache_filename(...)` 尋找／檢查 `_s{fp}_l1.pdf` 檔名，僅在不存在指紋檔時才退回相容舊格式 `{prefix}_r{rev}_l1.pdf`。
- `pianosheet/ui_static/index.html`：
  - 於 `#profile-pills`（L280–281）新增 `獨奏・標準`（`data-profile="solo_standard"`）與 `獨奏・進階`（`data-profile="solo_concert"`）兩顆按鈕。
  - 於 LAN 分享預熱選項視窗新增對應的 `solo_standard`、`solo_concert` 勾選框（預設不勾選）。
- `pianosheet/ui_static/app.js`：
  - 新增 `isSoloProfile(p)`（`typeof p === "string" && p.startsWith("solo_")`）。
  - `validProfiles`（L562）加入 `solo_standard`、`solo_concert`；`hydrateSongPrefs`（L562–586）若還原出 `solo_*` 變體則切至 `activeViewKey = "variant_solo"`，若 `candidateView === "variant_solo"` 但無可用 `solo_*` 變體則退回 `song.track_a ? "a_piano" : "b_piano"`。
  - **雙軌分頁建立（L3991–4015）**：有 `song.track_a` 時建立 `a_piano`（「鋼琴譜」），**只要 `Boolean(song.track_b || song.track_a)` 即建立 `variant_solo`（「鋼琴獨奏譜」）**，讓 Adele、Rihanna 等雙軌曲目也有獨立獨奏譜分頁。
  - **分頁點擊（L4003–4013）**：點選 `variant_solo` 時若目前非 `solo_*` profile，自動切至 `solo_standard`（離線 PWA 則取首個已打包的 `solo_*`）並設 `activeFingering = true` 後呼叫 `ensureAndRenderVariant`；點選 `a_piano` 時若目前為 `solo_*` profile，切回 `activeProfile = "original"`、`activeFingering = false`。
  - **難度／調性／指法事件（L3550–3588）**：點選 `.vp-btn` 時 `activeViewKey = isSoloProfile(activeProfile) ? "variant_solo" : (song.has_track_a ? "a_piano" : "variant_solo")`；`.vk-btn` 與 `fingeringCheck` 在 `isSoloProfile(activeProfile) || (!song.has_track_a && song.has_track_b)` 時保持 `activeViewKey = "variant_solo"`。
  - **渲染防護（L4020–4030）**：當 `activeViewKey === "variant_solo"` 且尚未有 `useVariant` 時，保持 `isA = false` 並顯示載入狀態，避免暫時誤渲染 Track B 3 行彈唱總譜。
  - LAN 分享偏好函式 `loadLanPackPrefs` / `applyLanPackPrefsToUi` / `readLanPackPrefsFromUi`（L4340–4379）加入 `solo_standard`、`solo_concert`（預設 `false`）。
- `pianosheet/ui_static/lyrics_ui.js`（L131–139）：
  - `isMelodyBearingView` 確認 `vk === "variant_solo"` 且 `vInfo?.solo_source === "track_b_vocal" || vInfo?.solo_source === "hybrid_fusion"`（因上方 `app.js` 已確保雙軌獨奏譜一律使用 `variant_solo`，此判斷即可正確覆蓋 Adele / Rihanna）。

---

## 8. Left to Builder

以下細節保留給實作者於規劃與開發階段決定（不改變外部契約與驗收門檻）：
- `solo_arrange.py` 內部輔助函式命名與資料結構拆分（維持單檔 `< 800` 行）。
- 雙軌融合時下移八度與和弦內音替換的細部打分權重（只要滿足 `<= top - 3`、不低於 `36`、不破壞低音轉位、不形成小二度衝突）。
- 低頻 `numpy.fft.rfft` 低通濾波的視窗函式／FFT padding 細節（零 `scipy` 依賴並保持確定性輸出）。
- UI `#profile-pills` 與 LAN 分享選項新增兩項後的換行／間距 CSS 微調。
