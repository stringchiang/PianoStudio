# PianoSheet 唯讀程式碼審查報告

日期：2026-12-31  
工作目錄：`D:\Code\PianoSheet`  
審查性質：唯讀；只建立本報告，不修改來源碼、測試或既有檔案，不 commit。

## 1. 結論

**Verdict：BLOCK（有 blocking issues）。**

本次審查確認多個可重現的高嚴重度問題，包括 Track A/B 與 score_assets/simplify 的輸出路徑越界、PWA builder 的刪除 guard 失效、MIDI round-trip 誤判、Track B leadsheet staff 標記錯誤、多條 resume 快取邏輯會重用舊結果，以及離線曲包的 stored XSS 與 LAN API Host header 防護缺口。這些問題不應以「現有 selftests 多數通過」視為可直接發布的狀態。

沒有確認 CRITICAL 項目。HIGH 項目主要影響輸出正確性、品質門檻、檔案安全與使用者資料；MEDIUM/INFO 項目則列在下方，並標明環境前提與信心。

## 2. Scope 與方法

- 盤點並審查追蹤的 Python、JavaScript 與相關 Windows launcher/setup 腳本；重點檢查 stage0–stage3 pipeline、Track A/B、音訊與轉錄、engraving、UI/LAN/曲包、tools 與 portable packaging。
- 91 個追蹤 Python 檔案先以 AST 解析通過；追蹤 JavaScript 以 `node --check` 通過。另有 19 個音訊/轉錄目標 Python 檔案及 11 個 UI/network/file-pack Python 檔案的 AST 檢查通過。
- 執行輕量合成 selftest、focused Python probes、JS 語法檢查、Windows `pathlib`/drive-relative 行為探針、WSGI probe 與標準 `HTMLParser` 探針；tools/core 審查另使用 temporary directories 與 mocks。
- 不安裝依賴、不下載大型模型、不啟動持久服務，不進行實曲模型推論或完整瀏覽器攻擊測試。
- `research/solo-piano-algorithm-audit.md` 及未追蹤 `Docs/superpowers/` 計畫檔案不視為程式碼缺陷，也不改動。

### 嚴重度與信心

- **CRITICAL**：可直接造成系統性資料損毀或遠端控制；本次未確認。
- **HIGH**：可造成錯誤樂譜/音訊、品質門檻誤判、路徑越界或明顯安全風險。
- **MEDIUM**：明確錯誤但影響範圍較限定，或需要特定環境/前置條件。
- **INFO**：檔案、可用性或維護性問題。
- **CONFIRMED**：由程式邏輯、直接資料流或 focused 重現確認；靜態確認項目會特別註明未執行瀏覽器/實機測試。
- **PLAUSIBLE**：程式邏輯顯示風險存在，但利用或影響取決於特定配置、檔案或環境。

## 3. Findings

### A. stage0–stage3 pipeline

#### P01 — stage1_rwc resume 不綁定 GT/source audio，會重用舊結果

- **Location:** `stage1_rwc.py:493-528`, `stage1_rwc.py:659-703`
- **Severity / Confidence:** **HIGH / CONFIRMED**
- **Scenario:** 先有 stage0 JSON、prediction、staged GT 與 score；再修改 GT 內容。`staging_complete()` 會因 SHA-256 不符而把曲目加入 `need_stage_gt`，但 `score_ok` 只檢查 prediction 是否新於 JSON、score 是否新於 prediction，沒有檢查 staging/GT 是否已更新。後續複製新 GT，卻因 `score_ids` 不包含該曲而重用舊 score。
- **Evidence:** focused `run(args, dry_run=True)` 重現輸出為 `GT staging:已有 0/1 → 需複製 1`，同時 `計分結果:已有 1/1 → 需计計 0`；乾跑 exit 0。另以相同路徑替換 source audio 後乾跑，stage0 仍為 `需跑 0`、score 仍為 `需计計 0`。
- **Impact:** 新 GT 與舊 WCSR/CSR 報表錯置，batch 結果看似成功但實際是舊分數。source audio 變更同樣沒有 content fingerprint 綁定。

#### P02 — stage1_rwc 的 score schema validation 不足，損壞數值會使聚合崩潰

- **Location:** `stage1_rwc.py:287-304`, `stage1_rwc.py:349-373`, `stage1_rwc.py:696-703`
- **Severity / Confidence:** **MEDIUM / CONFIRMED**
- **Scenario:** score JSON 的 `files` rows 只檢查必要 key 與 `vocabulary` 字串；`csr`、`gt_duration_s` 可以是任意字串。resume 會接受它，後面 `aggregate_wcsr()` 直接乘法。
- **Evidence:** `score_json_is_valid()` 對 `csr="bad"`、`gt_duration_s="bad"` 回傳 `(True, True, '1 列')`；`aggregate_wcsr()` 以同一資料拋出 `TypeError: can't multiply sequence by non-int of type 'str'`。
- **Impact:** 一個損壞的 score 檔可使整個 corpus 報表無法產生，而不是觸發重計分。

#### P03 — stage1_smooth resume 只驗 schema，不綁定參數或 baseline

- **Location:** `stage1_smooth.py:427-435`, `stage1_smooth.py:596-619`（另見 `stage1_smooth.py:503-518`, `537-554`）
- **Severity / Confidence:** **HIGH / CONFIRMED**
- **Scenario:** 先用 `p_stay=0.5` 或舊 baseline 產生輸出，再以 `p_stay=0.95`、新 baseline 或新 audio 重跑但不加 `--force`。`output_is_ready()` 只檢查 JSON schema，`run()` 就跳過；內部兩臂寫入也只用同一 schema 判斷。
- **Evidence:** valid schema 但 `smoothing.p_stay=0.5` 與 `meta.smoothed_from=old-baseline.json` 的檔案回傳 `output_is_ready=True`；修改參數 provenance 後仍為 `True`。
- **Impact:** 使用者拿到舊參數/舊輸入的結果，卻顯示為 resume 完成。

#### P04 — slash chord 的 `/bass` 未被 stage2/stage3 正確解析

- **Location:** `stage2_chords.py:66-83`, `stage2_pipeline.py:113-137`, `stage3_score.py:44-52`, `stage3_pipeline.py:107-109`
- **Severity / Confidence:** **HIGH / CONFIRMED**
- **Scenario:** 有效的 Harte symbol `C:maj/E` 應為 C major、E bass。stage2 將 `qual` 當成 `maj/E` 查表，找不到後 fallback 成 minor `[0,3,7]`，並以 C 根音建立 LH；stage3 的 `a2_kind()` 同樣回傳 minor/fallback，低音不採用 E。
- **Evidence:** focused probe：stage2 回傳 `root_name=C, quality=maj/E, intervals=(0, 3, 7), fallback=True`；stage3 回傳 `('minor', True)`。end-to-end probe 也得到 LH MIDI 36（C2）而非 E2。
- **Impact:** 和弦品質與低音皆錯， downstream MIDI/MusicXML/PDF 都會反映錯誤和聲。

#### P05 — stage2 resume 不檢查實體產物、輸入或 key/PDF 參數

- **Location:** `stage2_pipeline.py:346-379`, `stage2_arrange.py:103-109`, `stage2_pipeline.py:155-167`, `201-224`
- **Severity / Confidence:** **HIGH / CONFIRMED**
- **Scenario:** 刪除 MIDI/MusicXML/PDF，或改 `--key-signature`/`--no-pdf` 後重跑。`output_is_ready()` 只讀 arrangement JSON 的 schema、pattern/n_policy、violations 與 round-trip 標記，不檢查對應實體檔是否存在，也不比較 key、no-pdf 或 input content；`stage2_arrange.py` 因此跳過。
- **Evidence:** 只建立 valid `arrangement.json` 而不建立 MIDI/XML/PDF，`output_is_ready(..., pattern='p', n_policy='hold')` 回傳 `True`。
- **Impact:** Missing or stale deliverables 被視為完成，後續下游可能讀取不存在或舊檔。

#### P06 — stage3 BP 參數 resume 檢查讀錯欄位

- **Location:** `stage3_pipeline.py:272-303`, `stage3_pipeline.py:337`, `stage3_pipeline.py:566-605`, `stage3_leadsheet.py:109-110`
- **Severity / Confidence:** **HIGH / CONFIRMED**
- **Scenario:** 輸出實際以 `melody.json.bp_params.set`（與 leadsheet 的 `bp_params.set`）記錄 BP 組別，但 resume 讀 `ml.get('bp_param_set')`。欄位不存在時回傳 `None`，而條件明確允許 `None`，所以 P0→P1 切換不會失效。
- **Evidence:** 以完整 required keys、實際 `bp_params={'set':'P0'}` 的合成輸出請求 `bp_set='P1'`，`output_is_ready()` 回傳 `True`。
- **Impact:** 切換 Basic Pitch 參數組後可能靜默重用舊音符與譜面。

#### P07 — stage3 resume 接受舊 key override 與 skipped PDF

- **Location:** `stage3_pipeline.py:599-609`, `stage3_leadsheet.py:109-110`, `stage3_pipeline.py:220-228`, `253-254`
- **Severity / Confidence:** **HIGH / CONFIRMED**
- **Scenario:** (a) 前次使用 `--key C`，下次不指定 key；`key_override is None` 時完全不比較舊 `override_arg`。 (b) 前次使用 `--no-pdf` 或 MuseScore 未安裝而記錄 `pdf.skipped`，下次正常請求 PDF；resume 仍接受 skipped，且不要求 PDF 檔存在。
- **Evidence:** 完整 schema 的合成輸出在 `key.override_arg='C'`、請求 `key_override=None` 時回傳 `True`；`pdf={'skipped':'--no-pdf'}` 且沒有 PDF 檔時也回傳 `True`。
- **Impact:** 舊調號或缺 PDF 的輸出被誤判為當前請求完成。

#### P08 — song_id sanitizer 的截斷與 Windows 大小寫可造成輸出衝突

- **Location:** `stage0_analyze.py:234-253`, `stage2_pipeline.py:65-71`, `stage2_arrange.py:103-113`, `stage3_pipeline.py:184-190`, `246-248`, `631-638`, `stage3_leadsheet.py:107-116`
- **Severity / Confidence:** **HIGH / CONFIRMED**
- **Scenario:** 兩個不同 input stem 在前 80 個 sanitized 字元相同（例如 81 個 `a` 後接不同末尾字元），stage2/stage3 都截成同一 80 字元 `song_id`，共用同一 output directory；collectors 只檢測原始 stem 的精確重複，不檢測 sanitized 後的重複。Windows 上 `Foo`/`foo` 也只差大小寫，stage0 的 JSON 名稱與 stage2/3 目錄會指向同一實體路徑。
- **Evidence:** focused sanitizer probe 兩個 81 字元 stem 都輸出相同的 80 個 `a`；`Foo` 與 `foo` 保留不同大小寫。stage0 輸出名稱同樣直接使用 `audio_path.stem`。
- **Impact:** 後處理的曲可能覆蓋前一首的報告、MIDI、MusicXML 或 PDF。

#### P09 — `--stab-every 0` 造成 modulo zero

- **Location:** `stage0_render.py:137-140`, `stage0_render.py:237-240`, `stage0_render.py:263`
- **Severity / Confidence:** **MEDIUM / CONFIRMED**
- **Scenario:** CLI 接受任意 int，沒有要求 `stab_every >= 1`；`build_notes(..., stab_every=0)` 在 beat filter 中執行 `i % stab_every`。
- **Evidence:** focused probe 拋出 `ZeroDivisionError: integer modulo by zero`。
- **Impact:** 無效參數使 render CLI 直接崩潰，而不是給出 可操作的驗證錯誤。

#### P10 — stage0_render 對 valid slash chord 誤報未知品質

- **Location:** `stage0_render.py:77-95`, `stage0_render.py:153-154`
- **Severity / Confidence:** **MEDIUM / CONFIRMED**
- **Scenario:** `parse_chord()` 已把 `qual` 的 `/bass` 分離，但 warnings 檢查卻使用完整 `symbol.partition(':')[2]`。在 stabs 有 beat 的路徑，`C:maj/E` 的 `maj/E` 不在 `QUALITIES`，因此被記為未知品質。
- **Evidence:** `build_notes([{'chord':'C:maj/E',...}], beats=[0.0,0.5], stabs=True)` 回傳 `warnings=['C:maj/E']`。
- **Impact:** 合法輸入產生不正確警告；若呼叫端期待 slash bass，目前預覽 也固定以根音低音（C2）輸出，應一併明確規格。

### B. Track A/B、音訊與 engraving

#### T01 — Track A/B 的 `song_id` 可直接造成 output directory traversal

- **Location:** `pianosheet/track_a.py:168-169`, `215-216`, `279-287`, `305-310`; `pianosheet/track_b.py:123-124`, `131-134`, `191-199`; 上游 `pianosheet/ss2_adapter.py:421-434`
- **Severity / Confidence:** **HIGH / CONFIRMED**
- **Scenario:** CLI `--song-id ../escaped` 或其他 caller 傳入含 `..`/path separator 的 ID，直接執行 `out_dir / bp.song_id` 與 `out_dir / song_id`，沒有 containment check 或 sanitizer。MusicXML/MIDI、report、sync_map、proofread 與 separation 暫存都可能寫到 `out_dir` 外。
- **Evidence:** 音訊審查的合成 CLI 測試以 `--song-id ../escaped` 確認在 out_dir 外寫入報告與 MusicXML/MIDI。
- **Impact:** 本機未受信任的 song_id 可覆蓋任意可寫路徑；UI 上傳 sanitizer 不代表 CLI 或其他 caller 已防護。

#### T02 — MIDI round-trip 只比對 pitch class、音數與總時長，會錯誤通過

- **Location:** `pianosheet/engrave.py:971`, `1004-1012`
- **Severity / Confidence:** **HIGH / CONFIRMED**
- **Scenario:** 將所有 MIDI pitch +12，或所有 onset/end 整體偏移 0.25 秒。pitch class collection、note count 與總 duration 都不變，因此 `midi_ok=True`；XML 若未一併改動，整體 round-trip 可仍為 true。
- **Evidence:** 音訊審查的合成 mutation 測試確認 +12 與 +0.25s 兩種錯誤 MIDI 都回傳 `ok=True`。
- **Impact:** 硬體品質 gate 無法偵測 octave 錯誤與時間軸偏移，錯誤 MIDI 可通過驗收。

#### T03 — Track B leadsheet 的 Melody part 被標成 Vocal，round-trip 誤判失敗

- **Location:** `pianosheet/engrave.py:306-358`, `622-629`, `962-989`; `pianosheet/track_b.py:130-135`
- **Severity / Confidence:** **HIGH / CONFIRMED**
- **Scenario:** `build_leadsheet_score()` 建立單一 `partName='Melody'`、`partAbbreviation='Mel.'` part；`_part_staff_tag()` 見到 `melody` 就回傳 `Vocal`。leadsheet 的 logical notes（含 intro/interlude RH cue）與 parsed staff tag 不一致，staff-aware Counter 比對失敗。
- **Evidence:** `pianosheet.track_b --self-test` 重複為 **6/7、exit code 1**；失敗 diff 包含 `unclosed=0` 與 RH/Vocal staff 不符。音訊審查亦確認含 intro cue 的 blueprint 會使 `leadsheet.ok=False`。
- **Impact:** Track B 的 leadsheet 品質 gate 誤判，可能拒絕 其他正確的輸出。

#### T04 — Sustain pedal CC64 只注入一個 MIDI instrument/channel

- **Location:** `pianosheet/engrave_markup.py:408-458`; `pianosheet/engrave.py:877-895`
- **Severity / Confidence:** **HIGH / CONFIRMED**
- **Scenario:** Track A 的 RH/LH 被建立為不同 `pretty_midi.Instrument`；`inject_pedal_cc64_midi()` 只選第一個符合 piano/LH 名稱的 instrument，並將所有 CC64 加到該 instrument。LH 的獨立 channel 沒有 sustain pedal。
- **Evidence:** 合成 RH+LH MIDI 測試只在 channel 0 找到 CC64，LH channel 1 沒有 pedal message。
- **Impact:** 左手 sustained notes 在實際 MIDI playback 中會提前釋放，音樂表現與 XML pedal.markup 不一致。

#### T05 — 混合小節長度時 duration cap 使用第一小節，靜默縮短持續音

- **Location:** `pianosheet/piano_quantize.py:613-630`
- **Severity / Confidence:** **HIGH / CONFIRMED**
- **Scenario:** 第一小節是 pickup（1/4），後續是 4/4。`bar_slots` 與 `dur_cap` 只依 `measures[0].total_slots`，後續小節的長持續音被過度截斷。審查合成案例中 0.6–3.0s note 應映射至 slots 4–20，實際輸出 4–12。
- **Evidence:** 混合 meter synthetic quantize probe 確認上述 slot 結果。
- **Impact:** pickup 後的長音被縮短，影響 Track A 量化與樂譜正確性。

#### T06 — 同音高三連音重疊清理只改 slot_off，不更新 tuplet metadata

- **Location:** `pianosheet/piano_quantize.py:705-728`; `pianosheet/common.py:339-359`
- **Severity / Confidence:** **HIGH / CONFIRMED**
- **Scenario:** 兩個相同 pitch 的 tuplet notes 重疊時，清理只將前一個 `slot_off` 縮短；`tuplet_ratio/sub_on/sub_dur` 保留。`exact_end_ql` 仍根據舊 metadata 計算，使精確結束時間與 slot grid 不一致。
- **Evidence:** 兩個 C4 notes 於 0–0.333s、0.167–0.317s 的合成案例，完整 Track A 路徑回傳 `verify_roundtrip.ok=False`。
- **Impact:** 三連音時值與 round-trip 不一致，可能產生錯誤樂譜或被 gate 拒絕。

#### T07 — Practice stems 混用不同 sampling rate

- **Location:** `pianosheet/piano_sep.py:185-205`, `230-245`
- **Severity / Confidence:** **HIGH / CONFIRMED**
- **Scenario:** vocals 與 piano（以及 band）可能有不同 sample rate。程式丟棄 piano 的 `_sr2`，只按 sample count 取最小長度，再全部以 vocals 的 `sr` 編碼，沒有 resample。
- **Evidence:** 48kHz/1s vocals 與 44.1kHz/1s piano 的合成測試，輸出 piano 為 48kHz/0.91875s。
- **Impact:** piano 長度、音高與分軌相位都會錯，practice mix 不可信。

#### T08 — Separation/Transkun 快取不依賴輸入音訊

- **Location:** `pianosheet/piano_sep.py:256-302`; `pianosheet/transkun_adapter.py:32-46`
- **Severity / Confidence:** **HIGH / CONFIRMED**
- **Scenario:** 同一 output path 替換輸入音訊後重跑但不加 `force`。`separate_piano()` 只檢查 `piano.wav` 是否存在；`run_transkun()` 只檢查 `raw_transkun.mid` 是否非空，甚至在輸入檔缺失時也先回傳既有 MIDI。
- **Evidence:** 音訊審查的合成 cache 測試確認舊 `piano.wav`/`raw_transkun.mid` 會被重用；existing MIDI 的 early return 位於輸入 existence check 之前。
- **Impact:** 新音訊卻產生/顯示舊分離與轉錄結果，可能造成嚴重的結果混淆。

#### T09 — 唯讀 portable fallback 的 HF/Torch 快取仍指向唯讀 app 目錄

- **Location:** `pianosheet/desktop.py:84-110`, `114-145`
- **Severity / Confidence:** **MEDIUM / PLAUSIBLE**
- **Scenario:** portable root 不可寫時，Data/logs/cache 已 fallback 到 `%LOCALAPPDATA%`，但 `HF_HOME` 與 `TORCH_HOME` 仍設為 `app/models/...`。若模型 library 需要寫入快取，仍可能因唯讀安裝權限失敗。
- **Evidence:** 靜態路徑追蹤；`HF_MODULES_CACHE` 才正確使用 `roots.cache_dir`。
- **Impact:** 唯讀 portable 安裝在 cold cache 或更新模型時可能無法啟動。

#### T10 — MuseScore/ renderer 的 skipped 被品質 gate 當成成功

- **Location:** `pianosheet/audio_render.py:22-31`, `94-100`, `153-168`; `pianosheet/track_a.py:356-357`, `432-437`; `pianosheet/track_b.py:225-226`, `283-288`
- **Severity / Confidence:** **MEDIUM / PLAUSIBLE**
- **Scenario:** 未明確傳 `--no-pdf`/`--no-wav` 時，MuseScore 缺失會讓 renderer 回傳 `{'skipped': ...}`；`_status_ok()` 將任何 skipped 視為通過。PDF/WAV 缺失可能不被 gate 攔截。
- **Evidence:** 靜態控制流確認 skipped 與 ok 共用同一成功條件；需確認專案是否故意將 missing dependency 視為非阻斷。
- **Impact:** 使用者以為 audit 全過，但實際缺少可下載的 PDF/WAV。

#### T11 — README 的 Track B 單曲指令缺少必要 `--ss2-dir`

- **Location:** `README.md:151-157`; `pianosheet/track_b.py:258-263`
- **Severity / Confidence:** **INFO / CONFIRMED**
- **Scenario:** README 的 `--audio ... --out-dir ...` 指令沒有 `--ss2-dir`，而 CLI 只在同時提供 audio 與 ss2-dir 時建立 single-song job。
- **Evidence:** 音訊審查執行文件中的指令回傳 exit code 2。
- **Impact:** 文件使用者無法直接照 README 執行 Track B。

### C. UI、LAN 與 offline song packs

#### U01 — 離線曲包 metadata 可觸發 stored XSS

- **Location:** `pianosheet/ui_static/storage_adapter.js:99-129`, `182-220`, `525-580`; `pianosheet/ui_static/app.js:4062-4105`
- **Severity / Confidence:** **HIGH / CONFIRMED（靜態資料流；未執行瀏覽器 PoC）**
- **Scenario:** 匯入 malicious pack，其 `manifest.song.track_a.violations_count`（或 notes_lh/rh、rms_ratio、vocal_octave_shift、n_slash_chords）為 `<img src=x onerror=...>`。`validateManifest()` 只檢查 schema/song_id/declared paths，`buildOfflineSongObject()` 保留這些欄位；開啟曲目時 `metaPills.innerHTML` 直接插入未 escape 的值。
- **Evidence:** `app.js` 對 key/meter/bpm 使用 `escapeHtml()`，但對上述欄位直接模板化；`storage_adapter.js` 沒有 metadata type/schema validation。
- **Impact:** 使用者匯入並開啟惡意曲包後，script 可在 PWA origin 執行，存取離線曲庫與 assets。

#### U02 — 非 loopback bind 時 LAN 用戶可偽造 Host 呼叫一般 API

- **Location:** `pianosheet/ui.py:1548-1563`, `1682-1683`, `1755-1781`, `2263-2265`, `2407-2427`
- **Severity / Confidence:** **HIGH / CONFIRMED（需 `--host 0.0.0.0` 等非 loopback bind）**
- **Scenario:** 一般 `/api/*` 只檢查 Host 是否為 loopback，不檢查 `REMOTE_ADDR`。區網攻擊者 可送 `Host: 127.0.0.1:7860` 並呼叫 DELETE/export/upload；只有 LAN control routes 才要求 loopback remote address。
- **Evidence:** 對 `remote_addr='192.168.1.20'`、`host='127.0.0.1:7860'` 的 probe，`_is_trusted_host=True`、`_is_trusted_local_control=False`。
- **Impact:** 在非 loopback bind 配置下，區網使用者可刪除曲目或觸發其他控制 API。預設 `127.0.0.1` bind 會降低直接暴露。

#### U03 — `/files/*` 未套用 DNS rebinding Host 防護

- **Location:** `pianosheet/ui.py:1682-1683`, `2308-2399`
- **Severity / Confidence:** **MEDIUM / PLAUSIBLE**
- **Scenario:** Host guard 只套用 `/api/`。攻擊網域 rebinding 到 127.0.0.1 後，若攻擊者知道/猜中 asset path，可讀取 `/files/track-a/...`、`/files/packs/...` 等回應。
- **Evidence:** `/files/*` routes 沒有 `_is_trusted_host` 或 `_is_trusted_local_control` 檢查；需要猜中路徑，因此標為 plausible。
- **Impact:** DNS rebinding 情境下可能讀取本機樂譜、音訊或曲包。

#### U04 — ZIP import 沒有解壓大小、entry 數或比率上限

- **Location:** `pianosheet/ui_static/storage_adapter.js:505-540`, `609-614`, `737-803`, `820-942`
- **Severity / Confidence:** **MEDIUM / PLAUSIBLE**
- **Scenario:** 使用者匯入小型但高壓縮的 malicious ZIP。`file.arrayBuffer()` 與 `fflate.unzip` 會完整讀取/解壓，沒有 application-layer total uncompressed bytes、entry count、compression ratio 或 bundle item 上限。
- **Evidence:** 靜態檢查上述路徑沒有資源限制；實際記憶體/CPU 爆炸取決於瀏覽器與 ZIP 內容。
- **Impact:** 可能耗盡 瀏覽器 memory/CPU，使 PWA 無響應。

#### U05 — 單曲 export 可產生 ZIP64，但 importer 明確拒絕 ZIP64

- **Location:** `pianosheet/song_pack.py:414-422`, `759-761`, `1088-1092`; `pianosheet/ui_static/storage_adapter.js:650-673`
- **Severity / Confidence:** **MEDIUM / CONFIRMED**
- **Scenario:** 單曲 export 使用預設 `allowZip64=True`，且沒有 single-pack 大小上限；importer 的 `parseEocd32` 明確拒絕 `0xffff`/`0xffffffff` sentinel。超過 4 GiB 或 65,535 entries 的單曲 pack 可能 export 成功但無法在離線 PWA 匯入。
- **Evidence:** 靜態比較 export/importer 設定；bundle 路徑有 `allowZip64=False` 與 3.5 GiB 上限，單曲路徑沒有對等限制。
- **Impact:** 大型曲庫/長音訊 pack 的跨裝置相容性問題。

#### U06 — LAN 手機頁的 song_id 可注入 HTML attribute

- **Location:** `pianosheet/lan_share.py:268-278`, `450-454`; `pianosheet/score_assets.py:17-18`
- **Severity / Confidence:** **MEDIUM / PLAUSIBLE**
- **Scenario:** `_is_valid_segment()`允許雙引號，而 `json.dumps()` 不是 HTML attribute escaping；`safe_id` 被計算但 URL 實際使用原始 `song_id`。對兩首曲分享使用 `x" onmouseover=alert(1) x=` 的 ID，HTML parser 會產生額外 event attribute。
- **Evidence:** 標準 `HTMLParser` 探針確認 `onmouseover='alert(1)'` 被解析為 independent attribute。一般 upload sanitizer 會移除引號，因此端到端利用需要惡意既有目錄或其他 caller。
- **Impact:** 特定 song_id 下可能在手機分享頁執行 script。

#### U07 — 簡單 POST 缺少 CSRF/Origin 檢查

- **Location:** `pianosheet/ui.py:1559-1563`, `2239-2260`, `2302-2305`
- **Severity / Confidence:** **MEDIUM / PLAUSIBLE**
- **Scenario:** `/api/export-pack/<song_id>` 允許空 body；`/api/lan-share/stop` 在 JSON 解析失敗時仍繼續 stop。跨站表單可嘗試 POST 到 loopback API，loopback Host/remote address 檢查不等於 Origin/CSRF 防護。
- **Evidence:** 靜態路由檢查；瀏覽器 Private Network Access 可能降低部分情境的可利用性。
- **Impact:** 可能觸發 export 或停止 LAN sharing。

#### U08 — 單一損壞的 report.json 可使整個曲庫掃描失敗

- **Location:** `pianosheet/ui.py:523-530`, `561-605`; `pianosheet/song_pack.py:361-365`, `407-411`
- **Severity / Confidence:** **MEDIUM / CONFIRMED**
- **Scenario:** `results/v2-track-a/foo/report.json` 含 `"sort_ts": "bad"`。`scan_songs()` 只捕捉 JSON/OSError，`float('bad')` 的 `ValueError` 未處理，導致 `/api/songs` 與曲庫掃描失敗；export 路徑也有類似未驗證轉換。
- **Evidence:** focused `scan_songs()` probe 拋出 `ValueError: could not convert string to float: 'bad'`。
- **Impact:** 一個損壞報告使整個曲庫不可用。

#### U09 — LAN teardown 會刪除其他 session 的 bundles

- **Location:** `pianosheet/lan_share.py:475-476`, `681-725`
- **Severity / Confidence:** **MEDIUM / PLAUSIBLE**
- **Scenario:** `start`、`stop`、`close` 與 TTL teardown 都會刪除 `v2-packs/_bundles` 下所有 `*.zip`，不只刪除自己建立的 bundle。多個 manager 或既有 bundle 共用此目錄時，其中一個 session 啟動/停止會讓其他下載變 404。
- **Evidence:** 靜態檢查 `_teardown_locked()` 的 glob/unlink 邏輯；需要多 session/shared directory 前提。
- **Impact:** 其他使用者或 session 的下載檔被意外刪除。

### D. tools、核心模組與 portable packaging

D01–D03 與 T01 同類的路徑驗證缺口，但入口、呼叫方式與影響範圍不同，因此保留為獨立 findings。

#### D01 — score_assets 的 Windows drive-relative song_id 可逃離 results 目錄

- **Location:** `pianosheet/score_assets.py:17-18`, `426-499`; caller-only `pianosheet/ui.py:1714-1753`
- **Severity / Confidence:** **HIGH / CONFIRMED（Windows 路徑行為依 cwd/drive）**
- **Scenario:** `_is_valid_segment()` 允許 Windows drive-relative ID `C:external`。WSGI PATCH 使用此 ID 時，路徑可解析到 results 外，並修改外部 `report.json` 的 `title`。
- **Evidence:** Windows rename caller 的 WSGI probe 回傳 `STATUS 200`，並實際修改外部 `report.json`；probe 使用 temporary C-drive cwd 與 D-drive results root。
- **Impact:** 可在 results 外寫入或修改可寫的 JSON 報表；與 U06 共用 segment validator，但這是不同的 filesystem 影響。

#### D02 — simplify variant 的 song_id 可造成 results 外的 XML/MIDI 寫入

- **Location:** `pianosheet/simplify.py:648-663`, `802-865`, `1162-1177`, `1326-1333`; caller-only `pianosheet/ui.py:1808-1832`
- **Severity / Confidence:** **HIGH / CONFIRMED（write mocked）**
- **Scenario:** 直接呼叫 `generate_variant("C:external", ...)` 時，variant 路徑未先限制在 results 內；mock engrave 會把 XML/MIDI 寫到 results 外。HTTP variant route 會轉交此呼叫，但完整 HTTP exploit 未執行。
- **Evidence:** 直接 API/CLI 的 drive-relative probe 以 mock engrave 確認外部寫入路徑。
- **Impact:** 直接 caller 或被轉交的 route 可能覆寫 results 外的輸出檔。

#### D03 — lyrics path flow 在拒絕前將外部 song_out 傳給 practice-stems

- **Location:** `pianosheet/lyrics_align.py:505-506`, `327-346`; `pianosheet/simplify.py:659-663`; 一般 UI route 另見 `pianosheet/ui.py:2055-2056`
- **Severity / Confidence:** **HIGH / CONFIRMED（path flow；write mocked）**
- **Scenario:** 直接 API/CLI 以 `song_id="../../outside"` 呼叫時，後續 lyrics path 拒絕 `..` 之前，已把外部 `song_out` 傳給 `extract_practice_stems`。一般 UI route 已拒絕 `..`，但直接 caller 不受此防護。
- **Evidence:** mock `extract_practice_stems` 確認收到外部路徑；未執行真實模型或音訊管線。
- **Impact:** 直接 caller 可能使後續練琴 stem 處理涉及 results 外的路徑。

#### D04 — audio timeline 的 song_id 可讓 ffmpeg/read 路徑逃離 results

- **Location:** `tools/guide_builder/audio_mixer.py:25-53`, `56-76`, `129-156`, `306-322`
- **Severity / Confidence:** **MEDIUM / CONFIRMED（direct timeline input；ffmpeg/read mocked）**
- **Scenario:** crafted `scene_timeline.json` 的 `song_id="../../outside"` 使 ffmpeg/audio read 路徑逃出 results。普通 guide 使用固定 demo song ID，因此一般 caller 的利用性未證明。
- **Evidence:** 直接 timeline probe 回傳 `OUTSIDE_RESULTS True` 與 `TIMELINE_OUTSIDE_RESULTS [True]`；ffmpeg/read 均以 mock 執行。
- **Impact:** 若 timeline 可由不受信任輸入產生，可能讀取或處理 results 外的音訊路徑。

#### D05 — PWA builder 的非空目錄 guard 可在未指定 --force 時刪除

- **Location:** `tools/pwa_builder/build_pwa.py:223-231`
- **Severity / Confidence:** **HIGH / CONFIRMED（rmtree mocked；未實際刪除檔案）**
- **Scenario:** 非空 output directory 只要含有 `sw.js` 與 `manifest.webmanifest`，即使還有 `important.txt` 且未指定 `--force`，仍會呼叫 `rmtree`。
- **Evidence:** 直接 API/CLI probe 以 mock 確認一次 `rmtree` 呼叫；檔案僅因 mock 未實際刪除。
- **Impact:** 建置工具可能在誤判 guard 後刪除使用者輸出目錄中的其他檔案。

#### D06 — PWA dist verifier 接受外部 asset 參照

- **Location:** `tools/pwa_builder/build_pwa.py:430-436`, `452-457`
- **Severity / Confidence:** **MEDIUM / CONFIRMED（tampered-dist verifier）**
- **Scenario:** `index.html` 與 manifest icon 使用 `./../outside.txt` 等外部 asset 參照時被接受，`verify_dist()` 回傳空錯誤清單。一般 builder 的參照固定，利用需 tampered dist。
- **Evidence:** 直接 tampered-dist verifier probe 回傳 `[]`。
- **Impact:** 損壞或手動修改的 dist 可通過 verification，卻引用輸出目錄外的 asset。

#### D07 — portable manifest validator 接受外部 required_files

- **Location:** `tools/windows_pkg/build_portable.py:295-336`
- **Severity / Confidence:** **MEDIUM / CONFIRMED（tampered-manifest API）**
- **Scenario:** `required_files` 加入 `../outside.txt` 且 launcher 缺失時，`validate_manifest(dist)` 仍回傳 `[]`。正常 writer 的清單固定於 `build_portable.py:962-976`。
- **Evidence:** 直接 tampered-manifest API probe 回傳 `[]`。
- **Impact:** 篡改 manifest 可讓封裝驗證略過缺失的 launcher 或其他必要檔案。

#### D08 — WebView2/Roformer 下載未傳 expected_sha256

- **Location:** `tools/windows_pkg/build_portable.py:85-86`, `490-528`, `807`, `927`; `tools/windows_pkg/launcher/PianoStudioLauncher.cs:419-444`
- **Severity / Confidence:** **HIGH / PLAUSIBLE**
- **Scenario:** `_download_file()` 支援 `expected_sha256`，但 WebView2 與 Roformer 呼叫都省略。launcher 可在使用者確認後執行下載的 WebView2 installer，缺少端到端 hash 驗證。
- **Evidence:** 靜態呼叫鏈與簽名檢查；未執行下載或 installer，因此供應鏈利用未確認。
- **Impact:** 若下載通道或檔案被篡改，可能執行未驗證的 installer。

#### D09 — chord parser 對未知品質與不完整和弦靜默 fallback

- **Location:** `pianosheet/chords.py:219-249`; caller-only `pianosheet/ss2_adapter.py:389`
- **Severity / Confidence:** **MEDIUM / CONFIRMED**
- **Scenario:** `C:foo` 靜默 fallback 成 major `(0,4,7)`；`C:7b13`、`C:maj7b9`、`C:min7b5` 也得到不完整 intervals，而不是明確拒絕或完整解析。
- **Evidence:** 直接 parser probe 已重現；SS2 只作 caller 證據。
- **Impact:** 和弦品質與音高被靜默改寫，downstream leadsheet/MIDI 可能錯誤。

#### D10 — qr_svg 的 dark_color 可注入 SVG attribute

- **Location:** `pianosheet/qr_svg.py:340-346`, `373-376`; caller-only `pianosheet/lan_share.py:663`
- **Severity / Confidence:** **MEDIUM / CONFIRMED（attribute injection；未測 browser 執行）**
- **Scenario:** 直接 API 以 `dark_color="red onload=alert(1) x="` 產生 script-bearing SVG attribute。一般 LAN caller 使用預設 colors。
- **Evidence:** 直接 API probe 回傳 `SCRIPT_PRESENT True`；未測 browser 執行。
- **Impact:** 若 caller 允許不受信任 color，生成的 SVG 可能在檢視時執行 script。

#### D11 — ab_compare 的 all_pass 只檢查數量，不檢查 song ID

- **Location:** `tools/ab_compare.py:143-144`, `234-278`, `333-350`, `454`
- **Severity / Confidence:** **MEDIUM / CONFIRMED**
- **Scenario:** 合成 2-song fixture 的 summary 使用 `UNKNOWN1/UNKNOWN2`，而非 expected IDs，仍回傳 `all_pass=True`、RC 0，且 per-song deltas 為 `None`。
- **Evidence:** 直接 fixture probe 確認程式只檢查數量，不檢查 ID 集合。
- **Impact:** 比對結果缺少對應曲目時仍可能被標為通過。

#### D12 — sample-bank 與 PWA verifier 不驗證 MPEG payload/frame decode

- **Location:** `tools/gen_piano_samples.py:331-365`; `tools/pwa_builder/build_pwa.py:367-392`
- **Severity / Confidence:** **MEDIUM / CONFIRMED（direct bank/dist fixture）**
- **Scenario:** 將每個 sample 的 MPEG payload 在 valid header 後歸零，兩個 verifier 都回傳 `[]`（`BANK_ZEROED_PAYLOAD`、`PWA_ZEROED_PAYLOAD`）。它們只驗證結構與 header，不驗證 payload/frame decode。
- **Evidence:** 直接 bank/dist fixture probe 確認零 payload 仍通過。
- **Impact:** 損壞的音訊 sample 或 PWA asset 可通過驗證但無法正確播放。

#### D13 — diagnose/scan_rwc_gt 的空輸入造成未處理例外

- **Location:** `tools/diagnose.py:92-127`; `tools/scan_rwc_gt.py:139-147`, `219-240`
- **Severity / Confidence:** **INFO / CONFIRMED**
- **Scenario:** 空 `chords` 於 `diagnose.py:127` 造成 `ZeroDivisionError`；空 GT corpus 於 `scan_rwc_gt.py:145-146` 造成 `ZeroDivisionError`；配對成功但雙方皆為空時，於 `scan_rwc_gt.py:239` 造成 `IndexError`。
- **Evidence:** 直接空輸入 probe 已重現三種例外。
- **Impact:** 空語料或空和弦輸入使診斷工具崩潰，而非給出空結果說明。

#### D14 — worker/ffmpeg subprocess.run 缺少 timeout

- **Location:** `pianosheet/lyrics_align.py:463-469`; `pianosheet/lyrics_worker.py:64`; `tools/pwa_builder/verify_pwa.py:291`; `tools/guide_builder/audio_mixer.py:67`, `260-278`, `296-302`, `353`, `408`, `443`
- **Severity / Confidence:** **MEDIUM / PLAUSIBLE**
- **Scenario:** worker/ffmpeg 若永不結束，這些 `subprocess.run` 沒有 timeout，可能讓 job 無限期卡住。單一 worker caller `ui.py:1132-1246` 在 mock probe 中讓第二個 job 維持 `queued`。
- **Evidence:** 靜態 subprocess 呼叫檢查與 mock probe；未做真實 hung subprocess 測試，因此未升格為 CONFIRMED。
- **Impact:** 單一 hung worker 可阻塞 lyrics/PWA/guide 處理流程。

## 4. 測試摘要

### 既有 selftests（本次審查過程執行）

- stage2: **9/9 PASS**；stage3: **9/9 PASS**。
- stage1_evaluate: **37/0**；stage1_smooth: **28/0**；stage1_rwc: **32/0**。
- track_a: **7/7**；solo: **13/13**；simplify: **8/8**；route_b: **21/21**；lyrics: **11/11**。
- pack: **16 tests OK**；desktop: **21/21**；UI: **25/25**；LAN: **7 tests OK**；stems_shift: **3 tests OK**。
- **track_b: 6/7、exit code 1**，失敗與 T03 staff tag/round-trip 問題一致。

### 本次新增 focused probes

- slash chord：stage2 fallback minor、stage3 `('minor', True)`；stage0_render valid slash chord warning。
- stage2 missing MIDI/XML/PDF：`output_is_ready=True`。
- stage3 P0 output requested P1：`output_is_ready=True`；old key override requested None：`True`；skipped PDF/no PDF file：`True`。
- stage1_smooth schema-only output with old p_stay/baseline：`True`。
- stage1_rwc GT changed dry-run：需要複製 GT 1 首，但需要計分 0 首；同路徑替換 audio 後 stage0/score 均為 0 需跑。
- stage1_rwc malformed score values：validator 接受，aggregate 拋 `TypeError`。
- stage0_render `--stab-every 0`：`ZeroDivisionError`。
- sanitizer truncation：兩個不同 long stem 產生相同 output ID。
- UI scan malformed `sort_ts`：`ValueError`；LAN Host probe：trusted host `True`、local control `False`；LAN HTML attribute probe 產生額外 `onmouseover`。

### 靜態/語法檢查

- Python AST、JS `node --check` 均通過（見 Scope）。
- 音訊審查另以合成測試確認 T01–T08；UI 審查另以本地 probes 確認部分 U02/U06/U08。
- tools/core 獨立審查：67 個目標 Python AST errors 0、8 個 JavaScript `node --check` errors 0；`QrSvgTests` 2/2、guide 選定 5/5、TTS 選定 2/2。未執行完整 test suite。
- D01–D14 focused probes 包括 Windows rename WSGI、variant/lyrics path flow、audio timeline、PWA deletion/containment、manifest bypass、chord/QR、AB gate、sample payload 與空輸入；write/rmtree/ffmpeg 等操作以 mocks 或 path-flow probe 驗證，限制見各 finding。

## 5. 阻礙與限制

- 未執行完整瀏覽器攻擊 PoC、實機 Windows GUI、實曲模型推論或大型模型下載；部分安全 finding 因此標為 PLAUSIBLE。
- 未安裝依賴或啟動持久服務；部分 renderer/CLI 路徑只能以靜態控制流與輕量合成測試檢查。
- tools/core 審查未執行完整 `/api/variants/generate` HTTP exploit、真實 ffmpeg/model/audio pipeline、GUI/browser、downloader/installer；相關 write/rmtree/ffmpeg 操作以 mocks 或 path-flow probe 驗證，未實際破壞檔案。
- Windows drive-relative 行為依 cwd/drive 而定；probes 使用 temporary C-drive cwd 與 D-drive results root，寫入限於 `C:\Temp\opencode` 或 mocks。
- 未執行完整 test suite；僅列出既有 selftests 與選定 tools tests。
- 初始工作區已有 `M research/solo-piano-algorithm-audit.md` 及多個未追蹤 `Docs/superpowers/` 文件，均維持原狀，不視為本次缺陷。

## 6. 工作樹狀態

本報告為唯一有意新建立的檔案；不 commit。最終以 `git status --short` 確認沒有來源碼、測試或既有檔案被本次審查修改。
