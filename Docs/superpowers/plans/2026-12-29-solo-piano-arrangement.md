# PianoStudio 路線 A：雙軌融合與標準／進階鋼琴獨奏編曲引擎 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> **Basalt Dispatch Note:** 若本機 Basalt (`http://127.0.0.1:8888/v1/status`) 運作中，可每次派工一個獨立檔案給當前載入模型（維持單檔／單任務），由主控負責審核簽名、邊界條件與 TDD RED→GREEN 驗收。

**Goal:** 在零新增模型與零新增套件依賴的前提下，建立雙軌融合與多層次獨奏編曲引擎（`solo_standard`、`solo_concert`），同步修復全部 4 檔 `solo_*` 的前奏／間奏空白與舊快取失效問題，並接通歌詞精確錨點、統一 PDF 快取指紋、`song_pack` 預熱與雙軌 UI `variant_solo` 路由。

**Architecture:** 新增 `pianosheet/solo_arrange.py`（Stage 0–5：共同拍網對齊、前置移調、稀疏友善鋼琴置信度、`numpy.fft.rfft` 低頻包絡、連續旋律縫合、保守同音合併、方案 β 呼吸式雙軌融合、多層次規則織度、全發聲區間 Topline 消毒與 `music21` 10.5.2 雙聲部安全）與 `pianosheet/solo_metrics.py`（Hard Gates 與管線回歸指標）。沿用既有 `simplify.py` Variant 管線並以 `SOLO_ALGO_VERSION = 2` + `staging_dir` 原子發布／Fail-Closed 保護輸出，下游接通 `score_assets.py`、`lyrics_xml.py`、`ui.py`、`song_pack.py` 與 `ui_static/`。

**Tech Stack:** Python 3.11（`.venv`）、`numpy`、`librosa`、`soundfile`、`music21 10.5.2`、MuseScore 4 CLI、Vanilla ES6+ JavaScript（零新增 `pip`／`npm` 套件，零 `scipy`）。

**Spec:** [Docs/superpowers/specs/2026-12-29-solo-piano-arrangement-design.md](../specs/2026-12-29-solo-piano-arrangement-design.md)（Approved v3）

## Global Constraints

- 零新增第三方套件（**不使用 `scipy`**；低頻 `< 180 Hz` 低通濾波採純 `numpy.fft.rfft` / `irfft`）。
- 維持 `SLOTS_PER_BEAT = 4`（16 分音符格點）；所有新增 Python 模組 `< 800` 行（`solo_arrange.py < 800`、`solo_metrics.py < 450`）。
- 維持 `PROFILE_LIMITS` 僅含 `check_playability` 既有 4 個參數（`max_rh_notes`, `max_rh_span`, `max_lh_notes`, `max_lh_span`）；非重疊分解跨度上限放獨立常數 `PROFILE_BROKEN_LH_SPAN`。
- Stage 4 左手寬分解琶音（`1–5–8`／`1–5–10`）為**嚴格非重疊循序音符**（`prev.slot_off <= cur.slot_on`），統一標記 `reason = "solo_lh_arp"`；所有獨奏輸出清除 `pedal_slot_off = None`。
- 當 `ss2_dir` 存在時，`src_bp.measures` 為唯一共同拍網；`key_mode == "c_am"` 一律先移調再做音域鉗制與編曲。
- `SOLO_ALGO_VERSION = 2` 與共用函式 `is_variant_cache_valid(profile, rep_doc)` 同時套用於 `simplify.py::generate_variant` 與 `song_pack.py::prewarm_and_pack_song`。
- `LYRICS_INJECT_VERSION = 2` 與共用函式 `score_assets.lyrics_pdf_cache_filename(...)` 同時套用於 `ui.py` 與 `song_pack.py`；基底 `.musicxml` 磁碟快取保持無 `<lyric>`。
- 所有 `generate_variant` 輸出先寫入同層 `.{variant_key}.staging.{uuid}`，4 項 Hard Gates 全過後原子交換發布；單次安全備援仍失敗則刪除 staging 與任何無效舊 `var_dir` 並拋 `PianoSheetError`。
- 個人／非商業用途；既有 `selftest.py`、`selftest_a.py`、`selftest_simplify.py`、`selftest_ui.py`、`selftest_lyrics.py`、`selftest_pack.py` 與新增 `selftest_solo.py` 須全數 PASS。

## Review Focus

1. **跨小節延續人聲 + 混合曲目新增前奏 `ins_notes`**：發聲區間交集（`slot_on < m.slot_end and slot_off > m.slot_start`）須將延續人聲小節標為 `"vocal"` 不被覆蓋；前奏尾音截短至 `<= first_vocal_slot_on`；vocal-only `med` 與 `min_rh` 確保既有 vocal bar 音高與 v1 完全一致（Task 1、Task 4）。
2. **全曲無人聲之串音音軌 vs 稀疏真鋼琴曲**：分離音軌（`ta_sep_mode != "none"`）在 `global_disabled=True` 時一律封鎖 Track A 進入 topline（無其他旋律則拋 `PianoSheetError`）；`ta_sep_mode="none"` 純鋼琴例外放行；僅統計活躍小節避免誤殺 2 小節稀疏真鋼琴前奏（Task 1）。
3. **跨進下一旋律起音的高音 Fill-in + 復合音程衝突**：Fill-in 強制截短至 `slot_off <= next_active_melody_onset`，`rh_sounding(t)` 全發聲區間檢查與空列表防護不拋 `ValueError`；`b9`（13 st）拒絕、大七度（11 st）放行（Task 2、Task 3）。
4. **磁碟殘留舊版 v1 `solo_novice` 快取**：在正常重跑 `generate_variant(..., force=False)` / `prewarm_and_pack_song` 時自動偵測失效並升級至 `algo_version == 2`；在 Hard Gate 雙重失敗時刪除 `.staging.*` 與舊失效 `var_dir`（Task 4、Task 5）。
5. **雙軌曲目（Adele / Rihanna）的 UI 分頁與 Chord-Melody 歌詞錨點**：`app.js` 讓所有 `solo_*` 進入獨立 `variant_solo` 分頁且 `lyrics_ui.js` 辨識為旋律視圖；`lyrics_xml.py` 僅在 `lyric_anchor_slots`（`voice == "1"` 且追蹤 `top_pitch_midi`）貼 `<lyric>`，透過 `lyric_coalesce_map` 合併同音音節，並跨 `ui.py` / `song_pack.py` 共享 `_s{fp}_l1.pdf` 快取鍵（Task 5、Task 6）。

---

## File Structure

- **Create:** `pianosheet/solo_arrange.py`（< 800 行）— Stage 0–5 獨奏編曲核心（置信度、低頻包絡、旋律縫合、同音合併、方案 β 融合、多層次織度、消毒與安全備援）。
- **Create:** `pianosheet/solo_metrics.py`（< 450 行）— Hard Gates 與管線回歸指標計算及 Markdown 摘要渲染。
- **Create:** `pianosheet/selftest_solo.py` — 路線 A 完整單元測試與突變測試（含 teeth 檢查）。
- **Modify:** `pianosheet/simplify.py` — `SOLO_ALGO_VERSION`、`is_variant_cache_valid`、新 `PROFILES` / `PROFILE_LIMITS` / `PROFILE_BROKEN_LH_SPAN`、`resolve_song_sources` 音訊欄位、統一 Track A 載入、Staging 原子發布與 Fail-Closed。
- **Modify:** `pianosheet/score_assets.py` — `LYRICS_INJECT_VERSION = 2`、共用 `lyrics_pdf_cache_filename`、`_read_variant_lyrics_meta`、放寬 `solo_*` 前綴。
- **Modify:** `pianosheet/lyrics_xml.py` — `top_pitch_midi` 追蹤、`_dedupe_slots_by_onset` 頂音決勝、`lyric_anchor_slots` / `lyric_coalesce_map` 過濾與合併溢出。
- **Modify:** `pianosheet/ui.py` — `render_cached_lyrics_pdf` 統一走共用注入與指紋檔名、更新 `_prune_old_lyrics_pdfs` 正則。
- **Modify:** `pianosheet/song_pack.py` — 新 prewarm 旗標（預設 `False`）、`prewarm_and_pack_song` 共用 `is_variant_cache_valid`、指紋歌詞 PDF 路徑相容。
- **Modify:** `pianosheet/ui_static/index.html`、`pianosheet/ui_static/app.js`、`pianosheet/ui_static/lyrics_ui.js` — 新增兩顆難度按鈕、雙軌 `variant_solo` 分頁與路由、LAN 分享偏好。
- **Modify:** `pianosheet/selftest_simplify.py`、`pianosheet/selftest_lyrics.py`、`pianosheet/selftest_pack.py`、`pianosheet/selftest_ui.py` — 補充對應回歸與契約測試。

---

### Task 1: Stage 0–2 Foundation (`solo_arrange.py` part 1 + `selftest_solo.py`)

**Files:**
- Create: `pianosheet/solo_arrange.py`
- Create: `pianosheet/selftest_solo.py`

**Interfaces:**
- Consumes: `pianosheet.common` (`MeasureInfo`, `ScoreNote`, `SongBlueprint`, `PianoSheetError`, `SLOTS_PER_BEAT`), `pianosheet.chords` (`spell_midi_in_key`).
- Produces:
  - `PROFILE_BROKEN_LH_SPAN: dict[str, int]` = `{"solo_novice": 0, "solo_beginner": 7, "solo_standard": 16, "solo_concert": 16}`
  - `@dataclass(frozen=True) class MeasurePianoConf(measure_index: int, confident: bool, note_count: int, mean_velocity: float, bar_rms_ratio: float | None)`
  - `@dataclass(frozen=True) class LowEndGroove(signal_source: str, peak_slots: frozenset[int], bar_rel_peak_slots: dict[int, list[int]])`
  - `@dataclass(frozen=True) class MelodyBuildResult(notes: list[ScoreNote], active_melody_onsets: set[int], target_topline: dict[int, int], bar_sources: dict[int, str], solo_source: str, vocal_bar_count: int, ins_filled_bar_count: int, vocal_register_anchor: int | None)`
  - `nearest_active_melody_onset(slot: int, active_onsets: set[int], target_topline: dict[int, int], window: int = 1) -> tuple[int, int] | None`
  - `compute_measure_piano_confidence(measures: list[MeasureInfo], track_a_notes: list[ScoreNote], piano_wav_path: Path | None, audio_path: Path | None, ta_rms_ratio: float | None, ta_sep_mode: str | None = None) -> tuple[dict[int, MeasurePianoConf], bool]`
  - `extract_low_end_groove(measures: list[MeasureInfo], band_mp3_path: Path | None, audio_path: Path | None) -> LowEndGroove`
  - `build_continuous_melody(bp: SongBlueprint, track_a_notes: list[ScoreNote] | None, level: str, piano_conf: dict[int, MeasurePianoConf] | None = None, global_disabled: bool = False, ta_sep_mode: str | None = None) -> MelodyBuildResult`
  - `coalesce_repeated_melody_notes(melody_notes: list[ScoreNote], measures: list[MeasureInfo]) -> tuple[list[ScoreNote], int, dict[int, int]]`

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_solo.py`**

建立可執行 CLI 的 `selftest_solo.py`（`run_self_test() -> int`），先寫 Stage 0–2 斷言：
```python
# 1. nearest_active_melody_onset: exact hit, ±1 hit, tie picks lower pitch (stricter ceiling)
assert nearest_active_melody_onset(5, {4, 6}, {4: 72, 6: 69}, window=1) == (6, 69)
assert nearest_active_melody_onset(10, {4, 6}, {4: 72, 6: 69}, window=1) is None

# 2. Cross-barline vocal sustain: bar 1 has no new onset but bar 0 vocal holds [8, 24)
#    bar_sources[1] MUST be "vocal" (NOT overwritten by ins_notes in bar 1)
assert mel.bar_sources[1] == "vocal"
assert all(n.slot_off <= first_vocal_on for n in mel.notes if n.slot_on < first_vocal_on)

# 3. Vocal-only median: adding high intro ins_notes does NOT shift bar 1 vocal octave
assert [n.midi for n in mel_with_intro.notes if n.slot_on >= 16] == [n.midi for n in mel_no_intro.notes]

# 4. Global Bleed Guard:
#    - ta_sep_mode="piano", global_disabled=True, empty vocal_notes -> raises PianoSheetError
#    - ta_sep_mode="none" (pure piano) -> global_disabled is False
#    - piano_wav_path=None -> RMS guard disabled, note-based fallback only
#    - 2-bar strong piano intro (bar_rms=0.35) + 8 silent bars -> global_disabled is False

# 5. extract_low_end_groove: synthetic 80Hz sine bursts at slots 0, 8 -> peak_slots contains 0, 8
#    bar_rel_peak_slots[m] in [0, m.total_slots)

# 6. coalesce_repeated_melody_notes:
#    - weak 16th same-pitch repeat merges into prev, populates coalesce_map={cur_on: prev_on}
#    - strong beat (rel == 0) and cross-barline repeats NEVER merge
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_solo`
Expected: FAIL with `ModuleNotFoundError: No module named 'pianosheet.solo_arrange'`.

- [ ] **Step 3: Implement Stage 0–2 functions in `pianosheet/solo_arrange.py`**

- `compute_measure_piano_confidence`：嚴格依 Spec §5.2 第 3 點實作（`ta_sep_mode == "none"` 例外、`active_bars` 活躍小節均勻低電平防護、`bar_rms_ratio is None` 停用 RMS 閘門）。
- `extract_low_end_groove`：以 `librosa.load(sr=22050, mono=True)` 讀取音訊，採純 `numpy.fft.rfft` / `irfft` `< 180 Hz` 低通遮罩，計算 half-wave rectified RMS flux，對齊各小節 `[start_s, end_s]` 至 16 分音符格點（`peak_slots` 為絕對座標、`bar_rel_peak_slots` 為相對座標）。
- `build_continuous_melody`：以區間交集 `n.slot_on < m.slot_end and n.slot_off > m.slot_start` 判斷 `"vocal"` / `"ins"`，只在 `not global_disabled` 且 `(ta_sep_mode == "none" or piano_conf[m].confident)` 時取 Track A topline；非人聲尾音截短至 `<= first_vocal_slot_on`；無任何旋律音時拋 `PianoSheetError`；`bp.vocal_notes` 非空時僅以 `bp.vocal_notes` 中位音高平移人聲，非人聲連續段落各自獨立鉗制至 `[60, 79]`（novice/beginner）、`[60, 81]`（standard）、`[60, 84]`（concert）。
- `coalesce_repeated_melody_notes`：嚴格依 Spec §5.4 條件合併弱拍同音短音（不跨小節、不吞強拍、總長 `<= 4 slots`），回傳 `(notes, count, coalesce_map)`。

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_solo`
Expected: PASS（Stage 0–2 tests green）。

- [ ] **Step 5: Commit (optional checkpoint)**

```bash
git add pianosheet/solo_arrange.py pianosheet/selftest_solo.py
git commit -m "feat(solo): add Stage 0-2 confidence, groove, melody stitching and coalescing"
```

---

### Task 2: Stage 3–5 Solo Arrangement Engine & Sanitizer (`solo_arrange.py` part 2)

**Files:**
- Modify: `pianosheet/solo_arrange.py`
- Modify: `pianosheet/selftest_solo.py`

**Interfaces:**
- Consumes: Task 1 全部函式與型別、`pianosheet.arrange`（`_build_chord_slices`, `check_playability`）。
- Produces:
  - `@dataclass(frozen=True) class SoloArrangeResult(notes: list[ScoreNote], solo_source: str, bar_sources: dict[int, str], vocal_bars: list[int], active_melody_onsets: set[int], effective_vocal_onsets: set[int], target_topline: dict[int, int], lyric_coalesce_map: dict[int, int], coalesced_count: int, hybrid_fused_bars: int, low_end_signal_source: str, low_end_peak_slots: frozenset[int], raw_vocal_onsets: set[int])`
  - `sanitize_solo_notes(notes: list[ScoreNote], measures: list[MeasureInfo], active_melody_onsets: set[int], target_topline: dict[int, int], key_tonic: str, key_mode: str, max_rh_notes: int, max_rh_span: int, max_lh_notes: int, max_lh_span: int) -> list[ScoreNote]`
  - `build_safe_solo_fallback(bp: SongBlueprint, melody: MelodyBuildResult, max_lh_span: int = 12) -> list[ScoreNote]`
  - `arrange_solo_piano(bp: SongBlueprint, track_a_notes: list[ScoreNote] | None, level: str, piano_wav_path: Path | None = None, band_mp3_path: Path | None = None, ta_rms_ratio: float | None = None, ta_sep_mode: str | None = None) -> SoloArrangeResult`

- [ ] **Step 1: Add Stage 3–5 failing tests to `pianosheet/selftest_solo.py`**

覆蓋：
1. **方案 β 雙軌融合**：
   - Active melody window（`±1 slot`）：高音伴奏反覆下移八度直至 `<= top - 3`；
   - **復合小九度（`b9`）衝突**（`top=72, p=59 -> 13 st`）被拒／替換，**大七度**（`top=72, p=61 -> 11 st`）被保留；
   - Breathing Dialogue 高音 Fill-in（於旋律維持拍間起音）**在 `next_active_melody_onset` 前強制截短**，`slot_off <= next_on`。
2. **Stage 4 多層次織度**：
   - Verse/Intro `1–5–8`／`1–5–10` 左手分解琶音標記 `reason == "solo_lh_arp"`、嚴格非重疊（`prev.slot_off <= cur.slot_on`）且單切片跨度 `<= 16`；
   - 支援 `4/4`、`3/4`、`6/8`、`12/8`、`2/4` 拍號不報錯；
   - Chorus `solo_concert` 向下疊低八度 `[melody - 12, melody]`，維持頂音為 `target_topline[t]`。
3. **Stage 5 `sanitize_solo_notes`**：
   - 故意注入 `slot_on < t < slot_off` 且 `midi > target_topline[t]` 的跨 onset 高音與殘留 `pedal_slot_off`，驗證消毒後被截短且 `pedal_slot_off is None`；
   - 驗證 `music21` 10.5.2 雙聲部跨小節連音安全規則：`voice == 2` 不跨小節線、不阻斷 `voice == 1` 連音，且 `verify_roundtrip(...)["ok"] is True`。
4. **檔案大小檢查**：確認 `solo_arrange.py` 行數 `< 800`。

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_solo`
Expected: FAIL with `ImportError: cannot import name 'arrange_solo_piano'`.

- [ ] **Step 3: Implement Stage 3–5 in `pianosheet/solo_arrange.py`**

- Stage 3（方案 β 融合）：使用 `nearest_active_melody_onset(..., window=1)` 取得最近頂音；拒絕條件採精確復合小九度 `(top - p) >= 13 and (top - p) % 12 == 1`（放行大七度 `11`）；過門音強制 `slot_off <= next_active_melody_onset` 且 `pedal_slot_off = None`；LH 缺音時依 `bp.chords` 補底根音。
- Stage 4（多層次織度）：依 Spec §5.6 實作 `Intro/Outro`、`Verse`、`Pre-Chorus/Bridge`、`Chorus`；LH 循序非重疊 `1–5–8`／`1–5–10` 標記 `reason = "solo_lh_arp"`；Chorus `solo_concert` 優先對齊 `groove.peak_slots`，RH 向下疊低八度。
- Stage 5（消毒器）：清除 `pedal_slot_off` → 全發聲區間 Topline 截短／移除 → 同時按住音數／跨度／不交叉裁切（永不刪 `target_topline[t]`）→ 同聲部不重疊 → `voice == 2` 截於小節線並避開 `voice == 1` 跨小節 tie → `spell_midi_in_key` 重拼排序。
- `build_safe_solo_fallback`：單音 `RH Voice 1` 目標旋律 + 每和弦切片單音 `LH` 根音（`max_lh_notes=1, span<=12`）。

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_solo`
Expected: PASS。

- [ ] **Step 5: Commit (optional checkpoint)**

```bash
git add pianosheet/solo_arrange.py pianosheet/selftest_solo.py
git commit -m "feat(solo): implement Scheme B hybrid fusion, multi-layer texture and sanitizer"
```

---

### Task 3: Objective Metrics & Hard Gate Evaluators (`solo_metrics.py`)

**Files:**
- Create: `pianosheet/solo_metrics.py`
- Modify: `pianosheet/selftest_solo.py`

**Interfaces:**
- Consumes: `pianosheet.arrange` (`_build_chord_slices`, `check_playability`), `pianosheet.common` (`ScoreNote`, `SongBlueprint`), `pianosheet.solo_arrange` (`PROFILE_BROKEN_LH_SPAN`).
- Produces:
  - `compute_solo_metrics(bp: SongBlueprint, final_notes: list[ScoreNote], profile: str, profile_limits: dict[str, int], *, roundtrip_ok: bool, active_melody_onsets: set[int], effective_vocal_onsets: set[int], raw_vocal_onsets: set[int], target_topline: dict[int, int], bar_sources: dict[int, str], coalesced_count: int = 0, hybrid_fused_bars: int = 0, low_end_signal_source: str = "unavailable", low_end_peak_slots: frozenset[int] = frozenset()) -> dict`
  - `solo_hard_gates_ok(metrics: dict) -> tuple[bool, list[str]]`
  - `format_solo_metrics_markdown(metrics: dict) -> list[str]`

- [ ] **Step 1: Add failing metrics & mutation tests to `pianosheet/selftest_solo.py`**

覆蓋：
1. **空 `sounding` 防護**：傳入缺音的 `final_notes=[]` 搭配非空 `active_melody_onsets={0}`，驗證 `topline_invariant_violations == 1` 且不拋 `ValueError`。
2. **`roundtrip_ok` 布林型別**：驗證 `solo_hard_gates_ok` 對 `roundtrip_ok=False` 回傳 `(False, ["roundtrip_failed"])`。
3. **`broken_lh_span_violations` 範圍限定**：`reason="solo_lh_arp"` 跨度 `17` 計違規 `1`；`reason="fused_lh"` 跨度 `19`（非同時）不計入 `broken_lh_span_violations`。
4. **True Recall 分母**：目標 10 個 `effective_vocal_onsets` 只保留 8 個、額外塞入 10 個裝飾音 → `vocal_onset_recall == 0.8`（不可變成 `0.44` 或 `1.0`）。
5. **`isolated_16th_rest_ratio` 重建精確性**：單一小節 `[0, 16)` 含 `RH Voice 1` 音符 `[0, 4)`, `[5, 8)`, `[10, 16)` → 孤立 1-slot 休止符數 `== 1`（僅 `[4, 5)`），總區段 `== 5`（3 notes + 2 rests），比值 `== 0.2`。

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_solo`
Expected: FAIL with `ModuleNotFoundError: No module named 'pianosheet.solo_metrics'`.

- [ ] **Step 3: Implement `pianosheet/solo_metrics.py`**

嚴格依 Spec §6.1–6.2 實作 `compute_solo_metrics`、`solo_hard_gates_ok` 與 `format_solo_metrics_markdown`（確認 `< 450` 行）。

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_solo`
Expected: PASS。

- [ ] **Step 5: Commit (optional checkpoint)**

```bash
git add pianosheet/solo_metrics.py pianosheet/selftest_solo.py
git commit -m "feat(solo): add solo_metrics Hard Gates and pipeline regression evaluators"
```

---

### Task 4: Variant Pipeline Integration (`simplify.py` — Cache Version, Staging Atomic Publish & Fail-Closed)

**Files:**
- Modify: `pianosheet/simplify.py`
- Modify: `pianosheet/selftest_simplify.py`
- Modify: `pianosheet/selftest_solo.py`

**Interfaces:**
- Consumes: Tasks 1–3 (`solo_arrange.py`, `solo_metrics.py`).
- Produces:
  - `SOLO_ALGO_VERSION: int = 2`
  - `is_variant_cache_valid(profile: str, rep_doc: dict | None) -> bool`
  - `PROFILES` 含 `"solo_standard"`, `"solo_concert"`
  - `PROFILE_LIMITS` 僅含 `check_playability` 4 參數（新增 `solo_standard`, `solo_concert` 列）
  - `PROFILE_LABELS` 含 `"solo_standard": "Standard Solo"`, `"solo_concert": "Concert Solo"`
  - `resolve_song_sources(...)` 額外回傳 `piano_wav`, `band_mp3`, `ta_rms_ratio`, `ta_sep_mode`
  - Variant `report.json`（所有 `solo_*`）新增 `"algo_version"`, `"vocal_bars"`, `"lyric_anchor_slots"`, `"lyric_coalesce_map"`, `"fallback_reason"`, `"solo_metrics"`

- [ ] **Step 1: Add failing integration tests in `pianosheet/selftest_solo.py`**

覆蓋：
1. **舊快取自動失效**：預寫無 `algo_version` 的舊版 `solo_novice__original__f1` 目錄（含空白前奏 MusicXML），呼叫 `generate_variant(..., force=False, no_pdf=True, no_wav=True)`，驗證自動重算並寫入 `algo_version == 2` 且前奏非空。
2. **混合曲目 `solo_novice` 載入 Track A**：有 `vocal_notes` + 無 `ins_notes` 的可信鋼琴前奏 + `raw_transkun.mid`，驗證 `solo_novice` 與 `solo_standard` 皆補齊前奏而 vocal bar 音高不變。
3. **Staging 原子發布 & Fail-Closed**：模擬 Hard Gate 雙重失敗時，確認 `.staging.*` 與舊失效 `var_dir` 皆被刪除且拋出 `PianoSheetError`。

- [ ] **Step 2: Run tests to verify failure**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_solo`
Expected: FAIL。

- [ ] **Step 3: Update `pianosheet/simplify.py`**

- 新增 `SOLO_ALGO_VERSION = 2` 與 `is_variant_cache_valid`。
- 擴充 `PROFILES` / `PROFILE_LIMITS` / `PROFILE_LABELS`。
- `resolve_song_sources` 補讀 `piano_wav`, `band_mp3`, `ta_rms_ratio`, `ta_sep_mode`。
- 所有 4 檔 `solo_*` 只要 `raw_mid is not None` 皆載入並對齊至 `src_bp.measures`（有 `ss2` 時）；移除二元 `novice/beginner` 分派，對 `solo_standard` / `solo_concert` 派發 `arrange_solo_piano`。
- `generate_variant` 改寫入同層 `.{variant_key}.staging.{uuid}`；`solo_*` 驗證 `solo_hard_gates_ok`（`roundtrip_ok = bool(rt["ok"])`），失敗時單次退回 `build_safe_solo_fallback` 複驗；仍失敗則刪除 `staging_dir` 與不合規舊 `var_dir` 並拋 `PianoSheetError`；通過後原子交換發布。
- `report.json` 寫入 `algo_version`, `vocal_bars`, `lyric_anchor_slots`, `lyric_coalesce_map`, `fallback_reason`, `solo_metrics`，並於 `proofread.md` 附加 `format_solo_metrics_markdown`。

- [ ] **Step 4: Run `selftest_simplify` and `selftest_solo`**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_simplify; .\.venv\Scripts\python.exe -m pianosheet.selftest_solo`
Expected: 兩套皆 100% PASS。

- [ ] **Step 5: Commit (optional checkpoint)**

```bash
git add pianosheet/simplify.py pianosheet/selftest_solo.py pianosheet/selftest_simplify.py
git commit -m "feat(simplify): integrate solo_standard/concert with versioning, staging publish and fail-closed"
```

---

### Task 5: Anchor-Locked Lyrics XML, Unified PDF Fingerprint Cache & `song_pack.py` Prewarm

**Files:**
- Modify: `pianosheet/score_assets.py`
- Modify: `pianosheet/lyrics_xml.py`
- Modify: `pianosheet/ui.py`
- Modify: `pianosheet/song_pack.py`
- Modify: `pianosheet/selftest_lyrics.py`
- Modify: `pianosheet/selftest_pack.py`

**Interfaces:**
- Consumes: `pianosheet.simplify.is_variant_cache_valid`, `report.json` 內的 `solo_source`, `vocal_bars`, `lyric_anchor_slots`, `lyric_coalesce_map`。
- Produces:
  - `score_assets.LYRICS_INJECT_VERSION: int = 2`
  - `score_assets.lyrics_pdf_cache_filename(cache_prefix: str, revision: int, xml_path: Path, sync_map: dict | None = None, solo_meta: dict | None = None) -> str`
  - `score_assets._read_variant_lyrics_meta(song_id: str, variant_key: str, results_root: Path) -> dict`
  - `lyrics_xml.inject_lyrics_into_musicxml(..., vocal_bars: set[int] | None = None, lyric_anchor_slots: set[int] | None = None, lyric_coalesce_map: dict[int, int] | None = None) -> bytes`
  - `song_pack.DEFAULT_PREWARM_OPTIONS` 新增 `"solo_standard": False`, `"solo_concert": False`

- [ ] **Step 1: Add failing tests to `selftest_lyrics.py` and `selftest_pack.py`**

- `selftest_lyrics.py`：
  1. Chord-Melody `RH Voice 1` 和弦柱（含低音與目標頂音）＋同小節非目標 `Voice 1` 填音＋`Voice 2` 內聲部：傳入 `solo_source="hybrid_fusion"` 與 `lyric_anchor_slots` / `lyric_coalesce_map`，斷言 `<lyric>` **只**掛在 `lyric_anchor_slots` 對應的 `Voice 1` 和弦柱主 `<note>`、`top_pitch_midi == target_topline`，且被合併音節文字已正確串接。
- `selftest_pack.py`：
  1. `prewarm_and_pack_song` 遇到完整但缺少 `algo_version` 的舊 `solo_novice` 快取時，**仍呼叫 `run_variant_fn(..., force=True)`**。
  2. `resolve_prewarm_targets` 在 `solo_standard=True` / `solo_concert=True`（含 `white_key=True`）時正確產生目標變體。
  3. `_lyrics_pdf_cache_path` 正確找到 `ui.py` 產生的 `_s{score_fp}_l1.pdf` 指紋檔名，且保留舊格式 `_r{rev}_l1.pdf` 相容。

- [ ] **Step 2: Run tests to verify failure**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics; .\.venv\Scripts\python.exe -m pianosheet.selftest_pack`
Expected: FAIL（新參數／新行為尚未實作）。

- [ ] **Step 3: Implement updates in `score_assets.py`, `lyrics_xml.py`, `ui.py`, `song_pack.py`**

依 Spec §7 逐檔實作：
- `score_assets.py`：新增 `LYRICS_INJECT_VERSION = 2`、共用 `lyrics_pdf_cache_filename`、`_read_variant_lyrics_meta`，放寬 `_resolve_xml_view_kind` 至全部 4 檔 `solo_*`。
- `lyrics_xml.py`：追蹤 `top_pitch_midi`、`_dedupe_slots_by_onset` 優先 `voice == "1"` + 最高 `top_pitch_midi`、`use_lyric_tags` 接受 `hybrid_fusion`、`variant_solo` 過濾 `lyric_anchor_slots`（舊快取退回 `vocal_bars`）與 `lyric_coalesce_map` / `[slot_on, slot_off)` 合併規則。
- `ui.py`：`render_cached_lyrics_pdf` 統一走 `score_assets.lyrics_pdf_cache_filename` 與 `score_assets.inject_lyrics_for_score`（或完整 `_read_variant_lyrics_meta`），`_prune_old_lyrics_pdfs` 正則支援 `(?:_s[0-9a-f]+)?` 並清除舊revision與同revision過期 `score_fp`。
- `song_pack.py`：擴充 `DEFAULT_PREWARM_OPTIONS` / `resolve_prewarm_targets`；`prewarm_and_pack_song` 呼叫 `is_variant_cache_valid`；`_lyrics_pdf_cache_path` 與預熱檢查優先比對 `lyrics_pdf_cache_filename` 並退回相容舊格式。

- [ ] **Step 4: Run `selftest_lyrics` and `selftest_pack`**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics; .\.venv\Scripts\python.exe -m pianosheet.selftest_pack`
Expected: 兩套皆 100% PASS。

- [ ] **Step 5: Commit (optional checkpoint)**

```bash
git add pianosheet/score_assets.py pianosheet/lyrics_xml.py pianosheet/ui.py pianosheet/song_pack.py pianosheet/selftest_lyrics.py pianosheet/selftest_pack.py
git commit -m "feat(lyrics,pack): anchor-lock solo lyrics, unify PDF cache fingerprint and prewarm validation"
```

---

### Task 6: Dual-Track `variant_solo` Web UI Routing & 5-Song Real-Corpus Verification

**Files:**
- Modify: `pianosheet/ui_static/index.html`
- Modify: `pianosheet/ui_static/app.js`
- Modify: `pianosheet/ui_static/lyrics_ui.js`
- Modify: `pianosheet/selftest_ui.py`

**Interfaces:**
- Consumes: Task 4 `/api/variants/generate`（支援 `solo_standard`, `solo_concert` 與 `solo_source: "hybrid_fusion"`）與 Task 5 `/api/lyrics/render-pdf`。
- Produces: 雙軌曲目獨立「鋼琴獨奏譜」(`variant_solo`) 分頁、兩顆新難度按鈕、LAN 分享新預熱勾選框（預設 `false`）、5 首實曲端到端驗證報告。

- [ ] **Step 1: Add failing UI wiring checks to `pianosheet/selftest_ui.py`**

驗證：
- `GET /` 包含 `data-profile="solo_standard"` 與 `data-profile="solo_concert"` 及 LAN 預熱對應勾選框；
- `GET /static/app.js` 含 `isSoloProfile`、`solo_standard`、`solo_concert` 與雙軌 `variant_solo` 路由；
- `GET /static/lyrics_ui.js` 接受 `hybrid_fusion`；
- `POST /api/variants/generate` 接受 `solo_standard` / `solo_concert`（非法 profile 仍回 400）。

- [ ] **Step 2: Run `selftest_ui` to verify failure**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_ui`
Expected: FAIL。

- [ ] **Step 3: Update `index.html`, `app.js`, `lyrics_ui.js`**

嚴格依 Spec §7 實作：
- `index.html`：`#profile-pills` 新增 `獨奏・標準` / `獨奏・進階`；LAN 分享視窗新增對應 `solo_standard`、`solo_concert` checkbox（預設不勾選）。
- `app.js`：新增 `isSoloProfile(p)`；擴充 `validProfiles`、`hydrateSongPrefs`、`loadLanPackPrefs` / `applyLanPackPrefsToUi` / `readLanPackPrefsFromUi`；雙軌曲目同時建立 `a_piano`（「鋼琴譜」）與 `variant_solo`（「鋼琴獨奏譜」）；所有 `solo_*` 事件皆路由至 `variant_solo`；`variant_solo` 載入中保持 `isA = false` 不誤渲染 3 行彈唱總譜。
- `lyrics_ui.js`：`isMelodyBearingView` 確認 `vk === "variant_solo"` 且 `solo_source` 為 `"track_b_vocal"` 或 `"hybrid_fusion"`。

- [ ] **Step 4: Run JS syntax check & ALL Python self-test suites**

Run:
```powershell
node --check pianosheet/ui_static/app.js; node --check pianosheet/ui_static/lyrics_ui.js
.\.venv\Scripts\python.exe -m pianosheet.selftest_solo
.\.venv\Scripts\python.exe -m pianosheet.selftest_simplify
.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics
.\.venv\Scripts\python.exe -m pianosheet.selftest_pack
.\.venv\Scripts\python.exe -m pianosheet.selftest_ui
.\.venv\Scripts\python.exe -m pianosheet.selftest
.\.venv\Scripts\python.exe -m pianosheet.selftest_a
```
Expected: 全部 0 errors、100% PASS。

- [ ] **Step 5: Run 5-song real-corpus verification & inspect outputs**

在 `adele-someone-like-you`、`rihanna-stay`、`Good_Without`、`RWC_P041`、`RWC_P079` 跑 `solo_standard` 與 `solo_concert`（`python -m pianosheet.simplify --song-id <id> --profile <p> --force`），彙整每首 `report.json["solo_metrics"]`（確認 4 項 Hard Gates 全過、`vocal_onset_recall >= 0.98`、`intro_interlude_coverage == 1.00`、`isolated_16th_rest_ratio <= 0.08`、`hybrid_fused_bars` 符合有／無鋼琴預期），並以 `read_file` 抽檢至少 1 份 `adele-someone-like-you` 與 1 份 `RWC_P041` 的 PDF 首頁確認前奏非空、雙聲部可讀性與 Chord-Melody 排版乾淨。

- [ ] **Step 6: Commit (optional checkpoint)**

```bash
git add pianosheet/ui_static/index.html pianosheet/ui_static/app.js pianosheet/ui_static/lyrics_ui.js pianosheet/selftest_ui.py
git commit -m "feat(ui): add solo_standard/concert controls and dual-track variant_solo routing"
```
