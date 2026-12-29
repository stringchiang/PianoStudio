/* PianoStudio — Lyrics Editor Drawer, Inline OSMD Popover & Karaoke Highlight */
(() => {
  const LS_KEY = "pianosheet_show_lyrics";
  const OFFLINE_PWA = Boolean(window.PianoStorage?.isOfflinePwa?.());

  // ---- Module State ----
  let ctx = null;
  let currentSong = null;
  let currentLyrics = null; // parsed lyrics.json or null
  let activeDrawerTab = "input"; // "input" | "structure"
  let dirty = false;
  let alignBusy = false;
  let conflictMsg = "";
  let showLyrics = true;
  try {
    const saved = localStorage.getItem(LS_KEY);
    if (saved === "0" || saved === "false") showLyrics = false;
    else if (saved === "1" || saved === "true") showLyrics = true;
  } catch {
    /* ignore storage errors */
  }

  // Popover state
  let popoverSyllableId = null;
  let popoverSvgEls = new Map(); // syllableId -> Element
  let activeKaraokeId = null;

  // Piano Roll KTV Karaoke Bar state
  let ktvLines = []; // [{ start_s, end_s, text, syllables: [{ start_s, end_s, text, lang, syllabic }] }]
  let ktvCurIdx = -1;
  let ktvNextIdx = -1;
  let ktvSyllSpans = []; // [{ el, start_s, end_s }]

  // Standalone vocals buffer cache (fallback when stems object is absent or single-file fetch needed)
  const localVocalsCache = new Map(); // songId -> AudioBuffer
  let localAudioCtx = null;
  let snippetSource = null;
  let toastTimer = null;

  // ---- DOM Refs (resolved in init) ----
  let toggleCheck = null;
  let toggleWrap = null;
  let togglePanelBtn = null;
  let drawer = null;
  let drawerCloseBtn = null;
  let drawerStatus = null;
  let drawerBusyBanner = null;
  let drawerConflictBanner = null;
  let drawerConflictText = null;
  let drawerReloadBtn = null;
  let tabInputBtn = null;
  let tabStructureBtn = null;
  let panelInput = null;
  let panelStructure = null;
  let upgradeBanner = null;
  let upgradeBtn = null;
  let dropZone = null;
  let fileInput = null;
  let langSelect = null;
  let bilingualSelect = null;
  let deviceSelect = null;
  let rawTextarea = null;
  let alignBtn = null;
  let stanzaList = null;
  let realignUnlockedBtn = null;
  let saveBtn = null;
  let deleteBtn = null;
  let popover = null;
  let popTitle = null;
  let popConf = null;
  let popInput = null;
  let popListenBtn = null;
  let popLockBtn = null;
  let popLeftBtn = null;
  let popRightBtn = null;
  let popExtendBtn = null;
  let popSaveBtn = null;
  let popCloseBtn = null;
  let popError = null;
  let toastEl = null;
  let ktvBar = null;
  let ktvLineCur = null;
  let ktvLineNext = null;
  let ktvFontSizeSelect = null;
  const KTV_FONT_LS_KEY = "pianosheet_ktv_font_size";
  const KTV_FONT_SIZES = new Set([16, 22, 28, 34]);

  // ---- Helpers ----
  function escapeHtml(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function fmtSec(sec) {
    const s = Math.max(0, Math.floor(sec || 0));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }

  function showToast(msg, kind = "info", durationMs = 4000) {
    if (!toastEl) return;
    toastEl.textContent = msg;
    toastEl.className = `lyrics-toast toast-${kind}`;
    toastEl.classList.remove("hidden");
    clearTimeout(toastTimer);
    if (durationMs > 0) {
      toastTimer = setTimeout(() => {
        toastEl?.classList.add("hidden");
      }, durationMs);
    }
  }

  function getSyllables() {
    return Array.isArray(currentLyrics?.syllables) ? currentLyrics.syllables : [];
  }

  function getStanzas() {
    return Array.isArray(currentLyrics?.stanzas) ? currentLyrics.stanzas : [];
  }

  function getLines() {
    return Array.isArray(currentLyrics?.lines) ? currentLyrics.lines : [];
  }

  function getGridSource(lyr) {
    return lyr?.grid_source || lyr?.mode || "";
  }

  function isMelodyBearingView(viewMeta) {
    if (getGridSource(currentLyrics) !== "track_b") return false;
    const vk = viewMeta?.viewKey || ctx?.getActiveViewKey?.() || "";
    if (vk === "b_leadsheet" || vk === "b_piano") return true;
    if (vk === "variant_solo") {
      const vInfo = viewMeta?.variantInfo || ctx?.getVariantInfo?.();
      return vInfo?.solo_source === "track_b_vocal" || vInfo?.solo_source === "hybrid_fusion";
    }
    return false;
  }

  function canShiftInView(viewMeta) {
    const vk = viewMeta?.viewKey || ctx?.getActiveViewKey?.() || "";
    return vk === "b_leadsheet" || vk === "b_piano";
  }

  function setDirty(flag) {
    dirty = Boolean(flag);
    updateDrawerHeader();
  }

  function updateToggleUI() {
    const hasLyrics = Boolean(currentLyrics);
    if (toggleCheck) {
      toggleCheck.checked = showLyrics;
      toggleCheck.disabled = !hasLyrics;
    }
    if (toggleWrap) {
      // Do NOT mutate localStorage preference when song has no lyrics; simply hide toggle UI.
      toggleWrap.classList.toggle("hidden", !currentSong || !hasLyrics);
    }
    if (togglePanelBtn) {
      togglePanelBtn.classList.toggle("hidden", OFFLINE_PWA || !currentSong);
      const revBadge = hasLyrics ? ` (v${currentLyrics.revision || 1})` : "";
      togglePanelBtn.textContent = `✏️ 歌詞${revBadge}`;
    }
  }

  function updateDrawerHeader() {
    if (!drawerStatus) return;
    if (!currentSong) {
      drawerStatus.textContent = "未選取歌曲";
    } else if (!currentLyrics) {
      drawerStatus.textContent = "尚未對齊歌詞";
    } else {
      const gs = getGridSource(currentLyrics);
      const gsLabel = gs === "track_b" ? "Track B" : gs.startsWith("track_a") ? "Track A" : gs || "未知";
      drawerStatus.textContent = `rev ${currentLyrics.revision || 1} · ${gsLabel}${dirty ? " · 未儲存" : ""}`;
    }

    const disableEdit = alignBusy || !currentLyrics;
    if (saveBtn) {
      saveBtn.disabled = disableEdit || !dirty;
    }
    if (deleteBtn) {
      deleteBtn.disabled = disableEdit;
    }
    if (alignBtn) {
      alignBtn.disabled = alignBusy || !currentSong;
    }
    if (realignUnlockedBtn) {
      realignUnlockedBtn.disabled = alignBusy || !currentLyrics;
    }
    if (rawTextarea) {
      rawTextarea.disabled = alignBusy;
    }
    if (drawerBusyBanner) {
      drawerBusyBanner.classList.toggle("hidden", !alignBusy);
    }
    if (drawerConflictBanner) {
      drawerConflictBanner.classList.toggle("hidden", !conflictMsg);
    }
    if (drawerConflictText) {
      drawerConflictText.textContent = conflictMsg;
    }
    if (upgradeBanner) {
      const showUpgrade =
        Boolean(currentSong?.has_track_b) &&
        Boolean(currentLyrics) &&
        getGridSource(currentLyrics).startsWith("track_a");
      upgradeBanner.classList.toggle("hidden", !showUpgrade);
    }
  }

  function switchDrawerTab(tab) {
    activeDrawerTab = tab === "structure" ? "structure" : "input";
    tabInputBtn?.classList.toggle("active", activeDrawerTab === "input");
    tabStructureBtn?.classList.toggle("active", activeDrawerTab === "structure");
    panelInput?.classList.toggle("hidden", activeDrawerTab !== "input");
    panelStructure?.classList.toggle("hidden", activeDrawerTab !== "structure");
    if (activeDrawerTab === "structure") renderStructureTab();
  }

  function openDrawer() {
    if (!drawer) return;
    drawer.classList.remove("hidden");
    updateDrawerHeader();
    if (activeDrawerTab === "structure") renderStructureTab();
  }

  function closeDrawer() {
    drawer?.classList.add("hidden");
  }

  function toggleDrawer() {
    if (OFFLINE_PWA || !drawer) return;
    if (drawer.classList.contains("hidden")) {
      // Close other topbar drawers if open
      document.querySelectorAll("header.topbar .drawer").forEach((d) => {
        if (d !== drawer) d.classList.add("hidden");
      });
      openDrawer();
    } else {
      closeDrawer();
    }
  }

  // ---- Audio Snippet Playback (lazy vocals.mp3) ----
  let snippetReqSeq = 0;

  function stopSnippet() {
    snippetReqSeq += 1;
    if (snippetSource) {
      try { snippetSource.stop(); } catch { /* ignore */ }
      try { snippetSource.disconnect(); } catch { /* ignore */ }
      snippetSource = null;
    }
  }

  function ensureAudioContext() {
    const shared = ctx?.getAudioCtx?.();
    if (shared) return shared;
    if (!localAudioCtx) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      localAudioCtx = new Ctx();
    }
    return localAudioCtx;
  }

  async function getVocalsBuffer(song) {
    if (!song) return null;
    const cache = ctx?.getStemBufferCache?.();
    if (cache?.[song.song_id]?.vocals) return cache[song.song_id].vocals;
    if (localVocalsCache.has(song.song_id)) return localVocalsCache.get(song.song_id);

    const vocalsUrl = song?.stems?.urls?.vocals;
    if (vocalsUrl) {
      const audioCtx = ensureAudioContext();
      if (audioCtx.state === "suspended") await audioCtx.resume();
      const resp = await fetch(vocalsUrl);
      if (!resp.ok) throw new Error(`vocals.mp3 HTTP ${resp.status}`);
      const ab = await resp.arrayBuffer();
      const decoded = await audioCtx.decodeAudioData(ab);
      localVocalsCache.set(song.song_id, decoded);
      return decoded;
    }
    if (ctx?.ensureStemBuffers) {
      const entry = await ctx.ensureStemBuffers(song);
      if (entry?.vocals) return entry.vocals;
    }
    return null;
  }

  async function playVocalsSnippet(startS, endS) {
    const song = currentSong || ctx?.getActiveSong?.();
    if (!song) return;
    const reqSongId = song.song_id;
    const reqSeq = ++snippetReqSeq;
    try {
      const buf = await getVocalsBuffer(song);
      if (reqSeq !== snippetReqSeq || (currentSong && currentSong.song_id !== reqSongId)) return;
      if (!buf) {
        showToast("此歌曲尚無乾聲軌 (vocals.mp3)，請先補抽練習分軌", "warn");
        return;
      }
      const audioCtx = ensureAudioContext();
      if (audioCtx.state === "suspended") await audioCtx.resume();
      if (reqSeq !== snippetReqSeq || (currentSong && currentSong.song_id !== reqSongId)) return;
      if (snippetSource) {
        try { snippetSource.stop(); } catch { /* ignore */ }
        try { snippetSource.disconnect(); } catch { /* ignore */ }
        snippetSource = null;
      }
      const s0 = Math.max(0, Math.min(buf.duration - 0.1, Number(startS) || 0));
      const rawDur = (Number(endS) > s0 ? Number(endS) - s0 : 2.5);
      const dur = Math.max(0.4, Math.min(buf.duration - s0, rawDur));
      const src = audioCtx.createBufferSource();
      src.buffer = buf;
      src.connect(audioCtx.destination);
      src.onended = () => {
        if (snippetSource === src) snippetSource = null;
      };
      src.start(0, s0, dur);
      snippetSource = src;
    } catch (err) {
      showToast(`乾聲試聽失敗：${err.message}`, "err");
    }
  }

  // ---- Structure Tab Rendering ----
  function getStanzaLines(stanza) {
    const lines = getLines();
    const lineIds = Array.isArray(stanza.line_ids) ? new Set(stanza.line_ids) : null;
    if (lineIds) {
      return lines.filter((ln) => lineIds.has(ln.id));
    }
    return lines.filter((ln) => ln.stanza_id === stanza.id);
  }

  function stanzaHasLockedSyllable(stanza) {
    if (stanza.locked) return true;
    const stanzaLines = getStanzaLines(stanza);
    const lineIdSet = new Set(stanzaLines.map((l) => l.id));
    return getSyllables().some(
      (sy) => sy.locked && (sy.stanza_id === stanza.id || lineIdSet.has(sy.line_id))
    );
  }

  function renderStructureTab() {
    if (!stanzaList) return;
    if (!currentLyrics) {
      stanzaList.innerHTML = `<div class="empty-hint">尚未對齊歌詞。請先到「輸入」分頁貼上或匯入歌詞後點選「開始對齊」。</div>`;
      return;
    }
    const stanzas = getStanzas();
    if (!stanzas.length) {
      stanzaList.innerHTML = `<div class="empty-hint">歌詞資料沒有段落資訊。</div>`;
      return;
    }

    stanzaList.innerHTML = stanzas
      .map((st, idx) => {
        const sLines = getStanzaLines(st);
        const textVal = sLines.map((l) => l.text || "").join("\n");
        const hasLocked = stanzaHasLockedSyllable(st);
        const badges = [];
        if (st.is_auto_repeat) badges.push(`<span class="lyr-badge lyr-badge-repeat">🔁 自動補回重複</span>`);
        if (st.is_unmatched) badges.push(`<span class="lyr-badge lyr-badge-warn">⚠️ 未配對人聲</span>`);
        if (hasLocked) badges.push(`<span class="lyr-badge lyr-badge-lock">含鎖定字</span>`);
        if (typeof st.confidence === "number" && st.confidence < 0.7) {
          badges.push(`<span class="lyr-badge lyr-badge-warn">信心 ${Math.round(st.confidence * 100)}%</span>`);
        }

        const timeMeta =
          st.audio_start_s != null && st.audio_end_s != null
            ? `${fmtSec(st.audio_start_s)}–${fmtSec(st.audio_end_s)}`
            : st.measure_start != null && st.measure_end != null
            ? `m.${st.measure_start + 1}–${st.measure_end + 1}`
            : "";

        return `
          <div class="lyr-stanza-card ${st.locked ? "is-locked" : ""}" data-stanza-idx="${idx}">
            <div class="lyr-stanza-head">
              <div class="lyr-stanza-title">
                <strong>${escapeHtml(st.label || `段落 ${idx + 1}`)}</strong>
                ${timeMeta ? `<span class="muted small">${escapeHtml(timeMeta)}</span>` : ""}
                <div class="lyr-badges">${badges.join("")}</div>
              </div>
              <div class="lyr-stanza-actions">
                <button type="button" class="btn btn-ghost small" data-action="listen" ${alignBusy ? "disabled" : ""}>▶ 聽乾聲</button>
                <button type="button" class="btn btn-ghost small ${st.locked ? "active" : ""}" data-action="lock" ${alignBusy ? "disabled" : ""}>${st.locked ? "🔒 已鎖定" : "🔓 鎖定"}</button>
                <button type="button" class="btn btn-ghost small" data-action="duplicate" ${alignBusy ? "disabled" : ""}>複製</button>
                <button type="button" class="btn btn-ghost small" data-action="delete" ${alignBusy ? "disabled" : ""}>刪除</button>
              </div>
            </div>
            <textarea class="lyr-stanza-text" rows="${Math.max(2, sLines.length || 2)}" data-action="text" ${alignBusy ? "disabled" : ""}>${escapeHtml(textVal)}</textarea>
          </div>`;
      })
      .join("");

    stanzaList.querySelectorAll(".lyr-stanza-card").forEach((card) => {
      const idx = Number(card.dataset.stanzaIdx);
      const st = currentLyrics.stanzas[idx];
      if (!st) return;

      card.querySelector('[data-action="listen"]')?.addEventListener("click", () => {
        playVocalsSnippet(st.audio_start_s ?? 0, st.audio_end_s ?? ((st.audio_start_s ?? 0) + 4));
      });
      card.querySelector('[data-action="lock"]')?.addEventListener("click", () => {
        if (alignBusy) return;
        st.locked = !st.locked;
        setDirty(true);
        renderStructureTab();
      });
      card.querySelector('[data-action="duplicate"]')?.addEventListener("click", () => {
        if (alignBusy) return;
        const newId = `st_dup_${Date.now().toString(36)}_${Math.floor(Math.random() * 1000)}`;
        const origLines = getStanzaLines(st);
        const newLineIds = [];
        const clonedLines = origLines.map((ln, i) => {
          const lid = `ln_dup_${Date.now().toString(36)}_${i}`;
          newLineIds.push(lid);
          return { ...ln, id: lid, stanza_id: newId, syllable_ids: [] };
        });
        const copySt = {
          ...st,
          id: newId,
          label: `${st.label || "段落"} (複製)`,
          is_auto_repeat: false,
          locked: false,
          line_ids: newLineIds,
        };
        currentLyrics.stanzas.splice(idx + 1, 0, copySt);
        currentLyrics.lines = [...getLines(), ...clonedLines];
        setDirty(true);
        renderStructureTab();
      });
      card.querySelector('[data-action="delete"]')?.addEventListener("click", () => {
        if (alignBusy) return;
        const delLines = getStanzaLines(st);
        const delLineIds = new Set(delLines.map((l) => l.id));
        currentLyrics.stanzas.splice(idx, 1);
        currentLyrics.lines = getLines().filter((l) => !delLineIds.has(l.id));
        currentLyrics.syllables = getSyllables().filter(
          (sy) => sy.stanza_id !== st.id && !delLineIds.has(sy.line_id)
        );
        setDirty(true);
        renderStructureTab();
      });
      card.querySelector('[data-action="text"]')?.addEventListener("input", (e) => {
        if (alignBusy) return;
        const newLinesText = String(e.target.value || "").split(/\r?\n/);
        const origLines = getStanzaLines(st);
        if (origLines.length) {
          for (let i = 0; i < origLines.length; i++) {
            origLines[i].text = newLinesText[i] ?? "";
          }
          if (newLinesText.length > origLines.length) {
            const extra = newLinesText.slice(origLines.length).filter((t) => t.trim());
            const addedIds = [];
            extra.forEach((t, j) => {
              const lid = `ln_ed_${Date.now().toString(36)}_${j}`;
              currentLyrics.lines.push({
                id: lid,
                stanza_id: st.id,
                text: t,
                syllable_ids: [],
              });
              addedIds.push(lid);
            });
            if (Array.isArray(st.line_ids)) st.line_ids.push(...addedIds);
          }
        } else {
          const lid = `ln_ed_${Date.now().toString(36)}`;
          currentLyrics.lines.push({
            id: lid,
            stanza_id: st.id,
            text: e.target.value,
            syllable_ids: [],
          });
          st.line_ids = [lid];
        }
        setDirty(true);
      });
    });
  }

  // ---- API Operations ----
  async function fetchLyrics(songId, { notifyLoaded = false } = {}) {
    if (!songId) {
      currentLyrics = null;
      conflictMsg = "";
      setDirty(false);
      updateToggleUI();
      updateDrawerHeader();
      return;
    }
    let nextLyrics = null;
    try {
      if (window.PianoStorage && typeof window.PianoStorage.loadLyrics === "function") {
        const data = await window.PianoStorage.loadLyrics(songId);
        nextLyrics = data && data.exists === false ? null : (data || null);
      } else if (!OFFLINE_PWA) {
        const resp = await fetch(`/api/lyrics/${encodeURIComponent(songId)}`);
        if (resp.ok) {
          const data = await resp.json();
          nextLyrics = data && data.exists === false ? null : data;
        }
      }
    } catch {
      nextLyrics = null;
    }
    // Guard against out-of-order responses when the user switches songs rapidly.
    if (currentSong?.song_id !== songId) return;

    currentLyrics = nextLyrics;
    buildKtvIndex();
    conflictMsg = "";
    setDirty(false);
    if (rawTextarea) {
      rawTextarea.value = currentLyrics?.raw_text || "";
    }
    if (langSelect && currentLyrics?.language_hint) {
      langSelect.value = currentLyrics.language_hint;
    }
    if (bilingualSelect && currentLyrics?.bilingual_mode) {
      bilingualSelect.value = currentLyrics.bilingual_mode;
    }
    if (currentSong) {
      currentSong.has_lyrics = Boolean(currentLyrics);
      currentSong.lyrics_revision = currentLyrics?.revision ?? null;
      currentSong.lyrics_grid_source = getGridSource(currentLyrics) || null;
    }
    updateToggleUI();
    updateDrawerHeader();
    if (activeDrawerTab === "structure") renderStructureTab();
    if (notifyLoaded) {
      ctx?.onLyricsLoaded?.(songId, currentLyrics);
    }
  }

  async function saveLyricsChanges({ reloadAfter = true } = {}) {
    if (OFFLINE_PWA) return false;
    if (!currentSong || !currentLyrics) return false;
    if (alignBusy) {
      showToast("歌詞對齊進行中，請稍候再儲存", "warn");
      return false;
    }
    const baseRevision = Number(currentLyrics.revision || 1);
    const payload = {
      ...currentLyrics,
      base_revision: baseRevision,
    };
    if (rawTextarea && activeDrawerTab === "input") {
      payload.raw_text = rawTextarea.value;
    }
    try {
      const resp = await fetch(`/api/lyrics/${encodeURIComponent(currentSong.song_id)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await resp.json().catch(() => ({}));
      if (resp.status === 409) {
        conflictMsg = data.error || "歌詞版本已更新或對齊工作進行中，請重新載入後再儲存（您的輸入已保留）。";
        updateDrawerHeader();
        if (popError && !popover?.classList.contains("hidden")) {
          popError.textContent = conflictMsg;
          popError.classList.remove("hidden");
        }
        showToast(conflictMsg, "warn", 6000);
        return false;
      }
      if (!resp.ok) {
        showToast(data.error || `儲存失敗 (HTTP ${resp.status})`, "err");
        return false;
      }
      currentLyrics = data;
      buildKtvIndex();
      conflictMsg = "";
      currentSong.has_lyrics = true;
      currentSong.lyrics_revision = data.revision;
      currentSong.lyrics_grid_source = getGridSource(data) || null;
      setDirty(false);
      updateToggleUI();
      updateDrawerHeader();
      if (activeDrawerTab === "structure") renderStructureTab();
      showToast(`已儲存歌詞 (rev ${data.revision})`, "ok", 2500);
      if (reloadAfter && showLyrics) {
        ctx?.reloadScore?.({ forceLyricsReload: true });
      }
      return true;
    } catch (err) {
      showToast(`儲存失敗：${err.message}`, "err");
      return false;
    }
  }

  async function triggerAlign({ preserveLocked = true } = {}) {
    if (OFFLINE_PWA) return;
    const song = currentSong || ctx?.getActiveSong?.();
    if (!song) return;
    const rawText = (rawTextarea?.value || currentLyrics?.raw_text || "").trim();
    if (!rawText) {
      showToast("請先輸入或匯入歌詞內容", "warn");
      return;
    }
    const sourceFormat = rawText.includes("[") && /\[\d{1,2}:\d{2}/.test(rawText) ? "lrc" : "paste";
    const languageHint = langSelect?.value || "auto";
    const bilingualMode = bilingualSelect?.value || "auto";
    const device = deviceSelect?.value || "auto";
    try {
      const resp = await fetch("/api/lyrics/align", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          song_id: song.song_id,
          raw_text: rawText,
          source_format: sourceFormat,
          language_hint: languageHint,
          bilingual_mode: bilingualMode,
          device,
          preserve_locked: preserveLocked,
        }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        showToast(data.error || `加入對齊佇列失敗 (HTTP ${resp.status})`, "err");
        return;
      }
      alignBusy = true;
      updateDrawerHeader();
      showToast("已加入歌詞對齊佇列…", "info", 3500);
      ctx?.openQueueDrawer?.();
      ctx?.pollJobs?.();
    } catch (err) {
      showToast(`連線失敗：${err.message}`, "err");
    }
  }

  async function deleteLyrics() {
    if (OFFLINE_PWA) return;
    if (!currentSong || !currentLyrics) return;
    if (alignBusy) return;
    try {
      const resp = await fetch(`/api/lyrics/${encodeURIComponent(currentSong.song_id)}`, {
        method: "DELETE",
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        showToast(data.error || `刪除歌詞失敗 (HTTP ${resp.status})`, "err");
        return;
      }
      currentLyrics = null;
      invalidateKtvIndex();
      currentSong.has_lyrics = false;
      currentSong.lyrics_revision = null;
      currentSong.lyrics_grid_source = null;
      conflictMsg = "";
      setDirty(false);
      closePopover();
      updateToggleUI();
      updateDrawerHeader();
      renderStructureTab();
      showToast("已清除歌詞", "ok", 2500);
      ctx?.reloadScore?.({ forceLyricsReload: true });
    } catch (err) {
      showToast(`刪除失敗：${err.message}`, "err");
    }
  }

  // ---- OSMD SVG Annotation, Karaoke & Popover ----
  function closePopover() {
    popoverSyllableId = null;
    if (popover) popover.classList.add("hidden");
    if (popError) {
      popError.textContent = "";
      popError.classList.add("hidden");
    }
  }

  function positionPopoverNear(el) {
    if (!popover || !el) return;
    const rect = el.getBoundingClientRect();
    popover.classList.remove("hidden");
    const pw = popover.offsetWidth || 290;
    const ph = popover.offsetHeight || 150;
    let left = rect.left + rect.width / 2 - pw / 2;
    let top = rect.bottom + 8;
    if (top + ph > window.innerHeight - 12) {
      top = Math.max(12, rect.top - ph - 8);
    }
    left = Math.max(12, Math.min(window.innerWidth - pw - 12, left));
    popover.style.left = `${Math.round(left)}px`;
    popover.style.top = `${Math.round(top)}px`;
  }

  function openPopoverForSyllable(syllableId, anchorEl, viewMeta) {
    if (OFFLINE_PWA || !popover || !currentLyrics) return;
    if (!isMelodyBearingView(viewMeta)) {
      // Cue-text views are read-only
      return;
    }
    const sy = getSyllables().find((s) => s.id === syllableId);
    if (!sy) return;
    popoverSyllableId = sy.id;

    const allowShift = canShiftInView(viewMeta);
    const lowConf = typeof sy.confidence === "number" && sy.confidence < 0.7 && !sy.edited;
    if (popTitle) {
      popTitle.textContent = `m.${(sy.measure_index ?? 0) + 1}`;
    }
    if (popConf) {
      if (typeof sy.confidence === "number") {
        popConf.textContent = `${Math.round(sy.confidence * 100)}%${sy.edited ? " · 已編輯" : ""}`;
        popConf.className = `pop-conf-badge ${lowConf ? "is-low" : ""}`;
      } else {
        popConf.textContent = sy.edited ? "已編輯" : "";
        popConf.className = "pop-conf-badge";
      }
    }
    if (popInput) {
      popInput.value = sy.text || "";
      popInput.disabled = alignBusy;
    }
    if (popLockBtn) {
      popLockBtn.textContent = sy.locked ? "🔒 已鎖定" : "🔓 鎖定";
      popLockBtn.classList.toggle("active", Boolean(sy.locked));
      popLockBtn.disabled = alignBusy;
    }
    if (popListenBtn) {
      popListenBtn.disabled = false;
    }
    const shiftTip = "獨奏簡化譜不支援音符移位，請切換至主旋律簡譜或彈唱總譜";
    [popLeftBtn, popRightBtn, popExtendBtn].forEach((b) => {
      if (!b) return;
      b.disabled = alignBusy || !allowShift;
      b.title = !allowShift ? shiftTip : b.dataset.defaultTitle || "";
    });
    if (popExtendBtn) {
      popExtendBtn.classList.toggle("active", Boolean(sy.extend));
    }
    if (popSaveBtn) popSaveBtn.disabled = alignBusy;
    if (popError) {
      popError.textContent = "";
      popError.classList.add("hidden");
    }

    positionPopoverNear(anchorEl);
    requestAnimationFrame(() => {
      popInput?.focus();
      popInput?.select();
    });
  }

  function stepPopoverSyllable(dir) {
    const sylls = getSyllables();
    const idx = sylls.findIndex((s) => s.id === popoverSyllableId);
    if (idx < 0) return;
    const nextIdx = idx + dir;
    if (nextIdx < 0 || nextIdx >= sylls.length) return;
    const nextSy = sylls[nextIdx];
    const anchorEl = popoverSvgEls.get(nextSy.id);
    if (anchorEl) {
      anchorEl.scrollIntoView({ block: "nearest", inline: "nearest" });
      openPopoverForSyllable(nextSy.id, anchorEl, { viewKey: ctx?.getActiveViewKey?.(), variantInfo: ctx?.getVariantInfo?.() });
    }
  }

  async function commitPopoverEdit(nextAction = "close") {
    if (!popoverSyllableId || !currentLyrics || alignBusy) return;
    const sy = getSyllables().find((s) => s.id === popoverSyllableId);
    if (!sy) return;
    const newText = popInput ? popInput.value : sy.text;
    const changed = newText !== sy.text;
    if (changed) {
      sy.text = newText;
      sy.edited = true;
      setDirty(true);
    }
    if (dirty) {
      const ok = await saveLyricsChanges({ reloadAfter: nextAction === "close" });
      if (!ok) return; // keep popover open with typed value on 409/error
    }
    if (nextAction === "next") stepPopoverSyllable(1);
    else if (nextAction === "prev") stepPopoverSyllable(-1);
    else closePopover();
  }

  function measureIndexForSlotOn(slotOn) {
    const ms = ctx?.getCurrentSyncMap?.()?.measures;
    if (!Array.isArray(ms) || !ms.length) return null;
    const wn = Number(slotOn) / 16.0;
    for (let i = 0; i < ms.length; i++) {
      const m = ms[i];
      const s = Number(m.score_start_wn ?? m.active_start_wn);
      const e = Number(m.score_end_wn ?? m.active_end_wn);
      if (Number.isFinite(s) && Number.isFinite(e) && wn >= s - 1e-6 && wn < e - 1e-6) {
        return Number(m.index ?? i);
      }
    }
    const last = ms[ms.length - 1];
    return Number(last.index ?? ms.length - 1);
  }

  async function shiftActiveSyllable(deltaSlot) {
    if (!popoverSyllableId || !currentLyrics || alignBusy) return;
    const viewMeta = { viewKey: ctx?.getActiveViewKey?.(), variantInfo: ctx?.getVariantInfo?.() };
    if (!canShiftInView(viewMeta)) return;
    const sy = getSyllables().find((s) => s.id === popoverSyllableId);
    if (!sy) return;
    const prev = {
      slot_on: sy.slot_on,
      measure_index: sy.measure_index,
      edited: sy.edited,
    };
    const nextSlot = Math.max(0, Number(sy.slot_on || 0) + deltaSlot);
    sy.slot_on = nextSlot;
    const nextMeasure = measureIndexForSlotOn(nextSlot);
    if (nextMeasure != null && Number.isFinite(nextMeasure)) {
      sy.measure_index = nextMeasure;
    }
    sy.edited = true;
    setDirty(true);
    const ok = await saveLyricsChanges({ reloadAfter: true });
    if (!ok) {
      sy.slot_on = prev.slot_on;
      sy.measure_index = prev.measure_index;
      sy.edited = prev.edited;
      if (popTitle) popTitle.textContent = `m.${(sy.measure_index ?? 0) + 1}`;
      setDirty(false);
    }
  }

  function onOsmdRendered(osmdContainer, viewMeta) {
    popoverSvgEls = new Map();
    activeKaraokeId = null;
    closePopover();
    if (!osmdContainer || !currentLyrics || !showLyrics) return;

    const sylls = getSyllables();
    if (!sylls.length) return;

    const melodyEditable = isMelodyBearingView(viewMeta);
    // Cue-text views (a_piano / accomp_* / track_a_*) have no <lyric> SVG nodes;
    // never fall back to scanning chord symbols or rehearsal labels.
    if (!melodyEditable) return;

    // Collect lyric SVG elements rendered by OSMD / VexFlow
    const CHORD_RE = /^[A-G][#b♯♭]?(m|maj|min|dim|aug|sus|add)?\d*(\/[A-G][#b♯♭]?)?$/;
    const REHEARSAL_SET = new Set([
      "intro", "verse", "chorus", "bridge", "outro", "pre-chorus", "post-chorus", "interlude", "solo",
    ]);
    const candidates = Array.from(
      osmdContainer.querySelectorAll("g.vf-lyrics text, g[class*='lyric'] text")
    );
    const nodes = candidates.length
      ? candidates
      : Array.from(osmdContainer.querySelectorAll("svg text")).filter((el) => {
          const t = (el.textContent || "").trim();
          if (!t || /^\d+$/.test(t)) return false;
          if (CHORD_RE.test(t)) return false;
          if (REHEARSAL_SET.has(t.toLowerCase())) return false;
          if (el.closest?.("g.vf-chordsymbol, g[class*='chord'], g[class*='rehearsal'], g[class*='title']")) {
            return false;
          }
          return true;
        });

    let syIdx = 0;
    for (const el of nodes) {
      if (syIdx >= sylls.length) break;
      const txt = (el.textContent || "").trim();
      if (!txt) continue;

      // Best-effort sequential matching by normalized text
      let matchedIdx = -1;
      const normEl = txt.replace(/[-–—\s]+/g, "").toLowerCase();
      const lookahead = Math.min(sylls.length, syIdx + 8);
      for (let j = syIdx; j < lookahead; j++) {
        const normSy = String(sylls[j].text || "").replace(/[-–—\s]+/g, "").toLowerCase();
        if (normSy && normSy === normEl) {
          matchedIdx = j;
          break;
        }
      }
      if (matchedIdx < 0) continue;

      const sy = sylls[matchedIdx];
      syIdx = matchedIdx + 1;

      el.setAttribute("data-syllable-id", sy.id);
      el.classList.add("osmd-lyric-node");
      if (melodyEditable && !OFFLINE_PWA) el.classList.add("osmd-lyric-editable");
      if (typeof sy.confidence === "number" && sy.confidence < 0.7 && !sy.edited) {
        el.classList.add("lyric-low-conf");
      }
      if (sy.locked) el.classList.add("lyric-locked");
      if (sy.edited) el.classList.add("lyric-edited");

      popoverSvgEls.set(sy.id, el);
      if (melodyEditable && !OFFLINE_PWA) {
        el.addEventListener("click", (e) => {
          e.stopPropagation();
          openPopoverForSyllable(sy.id, el, viewMeta);
        });
      }
    }
  }

  function invalidateKtvIndex() {
    ktvLines = [];
    ktvCurIdx = -1;
    ktvNextIdx = -1;
    ktvSyllSpans = [];
    if (ktvBar) ktvBar.classList.add("hidden");
    if (ktvLineCur) ktvLineCur.textContent = "";
    if (ktvLineNext) ktvLineNext.textContent = "";
  }

  function buildKtvIndex() {
    ktvLines = [];
    ktvCurIdx = -1;
    ktvNextIdx = -1;
    ktvSyllSpans = [];
    if (!currentLyrics) return;
    const syllById = new Map();
    const syllByLine = new Map();
    for (const sy of getSyllables()) {
      syllById.set(sy.id, sy);
      const lid = sy.line_id || "";
      if (!syllByLine.has(lid)) syllByLine.set(lid, []);
      syllByLine.get(lid).push(sy);
    }
    const built = [];
    for (const ln of getLines()) {
      let rawSylls = [];
      if (Array.isArray(ln.syllable_ids) && ln.syllable_ids.length) {
        rawSylls = ln.syllable_ids.map((id) => syllById.get(id)).filter(Boolean);
      } else {
        rawSylls = syllByLine.get(ln.id) || [];
      }
      const hasNum = (v) => v != null && v !== "" && typeof v !== "boolean" && Number.isFinite(Number(v));
      const timed = rawSylls
        .filter((s) => hasNum(s.start_s) && hasNum(s.end_s))
        .map((s) => ({
          id: s.id,
          text: String(s.text ?? ""),
          lang: s.lang || "",
          syllabic: s.syllabic || "",
          start_s: Number(s.start_s),
          end_s: Number(s.end_s),
        }))
        .sort((a, b) => a.start_s - b.start_s);
      if (!timed.length) continue;
      const startS = timed[0].start_s;
      const endS = timed.reduce((mx, s) => Math.max(mx, s.end_s), timed[0].end_s);
      built.push({
        start_s: startS,
        end_s: endS,
        text: String(ln.text || timed.map((s) => s.text).join("")).trim(),
        translation: String(ln.translation || "").trim(),
        syllables: timed,
      });
    }
    built.sort((a, b) => a.start_s - b.start_s);
    ktvLines = built;
  }

  function renderKtvLineElements(curIdx, nextIdx) {
    if (!ktvLineCur || !ktvLineNext) return;
    ktvCurIdx = curIdx;
    ktvNextIdx = nextIdx;
    ktvSyllSpans = [];
    ktvLineCur.innerHTML = "";
    if (curIdx >= 0 && curIdx < ktvLines.length) {
      const ln = ktvLines[curIdx];
      const frag = document.createDocumentFragment();
      for (let i = 0; i < ln.syllables.length; i++) {
        const sy = ln.syllables[i];
        const span = document.createElement("span");
        span.className = "ktv-syll";
        span.textContent = sy.text;
        const nextSy = ln.syllables[i + 1];
        const isMidWord = sy.syllabic === "begin" || sy.syllabic === "middle" || sy.text.endsWith("-");
        if (nextSy && !isMidWord && (sy.lang === "en" || /^[A-Za-z0-9'’.,!?]+$/.test(sy.text))) {
          span.classList.add("ktv-syll-gap");
        }
        frag.appendChild(span);
        ktvSyllSpans.push({ el: span, start_s: sy.start_s, end_s: sy.end_s });
      }
      ktvLineCur.appendChild(frag);
    }
    const curTrans =
      curIdx >= 0 && curIdx < ktvLines.length ? ktvLines[curIdx].translation || "" : "";
    if (curTrans) {
      ktvLineNext.textContent = curTrans;
      ktvLineNext.classList.add("ktv-line-trans");
    } else if (nextIdx >= 0 && nextIdx < ktvLines.length) {
      ktvLineNext.textContent = ktvLines[nextIdx].text;
      ktvLineNext.classList.remove("ktv-line-trans");
    } else {
      ktvLineNext.textContent = "";
      ktvLineNext.classList.remove("ktv-line-trans");
    }
  }

  function updateKaraokeTime(audioSec) {
    const validTime =
      audioSec != null && audioSec !== "" && typeof audioSec !== "boolean" && Number.isFinite(Number(audioSec));
    const t = validTime ? Number(audioSec) : NaN;
    if (!showLyrics || !currentLyrics || !validTime) {
      if (activeKaraokeId) {
        popoverSvgEls.get(activeKaraokeId)?.classList.remove("lyric-active");
        activeKaraokeId = null;
      }
      if (ktvBar) ktvBar.classList.add("hidden");
      return;
    }

    // 1. Update OSMD inline SVG karaoke highlight
    if (popoverSvgEls.size) {
      const sylls = getSyllables();
      let hitId = null;
      for (let i = 0; i < sylls.length; i++) {
        const sy = sylls[i];
        if (sy.start_s != null && sy.end_s != null && t >= sy.start_s && t < sy.end_s) {
          hitId = sy.id;
          break;
        }
      }
      if (hitId !== activeKaraokeId) {
        if (activeKaraokeId) {
          popoverSvgEls.get(activeKaraokeId)?.classList.remove("lyric-active");
        }
        if (hitId) {
          popoverSvgEls.get(hitId)?.classList.add("lyric-active");
        }
        activeKaraokeId = hitId;
      }
    }

    // 2. Update Piano Roll KTV Karaoke Subtitle Bar
    if (!ktvBar) return;
    if (!ktvLines.length) {
      ktvBar.classList.add("hidden");
      return;
    }
    const firstStart = ktvLines[0].start_s;
    const lastEnd = ktvLines[ktvLines.length - 1].end_s;
    if (t < firstStart - 4.0 || t > lastEnd + 1.5) {
      ktvBar.classList.add("hidden");
      return;
    }

    let curIdx = -1;
    let nextIdx = -1;
    for (let i = 0; i < ktvLines.length; i++) {
      const ln = ktvLines[i];
      if (t >= ln.start_s && t < ln.end_s) {
        curIdx = i;
        nextIdx = i + 1 < ktvLines.length ? i + 1 : -1;
        break;
      }
      if (t < ln.start_s) {
        nextIdx = i;
        // Brief hold of the previous line right after it ends to prevent flicker
        if (i > 0 && t <= ktvLines[i - 1].end_s + 0.6) {
          curIdx = i - 1;
        }
        break;
      }
    }
    if (curIdx === -1 && nextIdx === -1 && t >= lastEnd && t <= lastEnd + 1.5) {
      curIdx = ktvLines.length - 1;
    }

    if (curIdx === -1 && nextIdx === -1) {
      ktvBar.classList.add("hidden");
      return;
    }

    ktvBar.classList.remove("hidden");
    if (curIdx !== ktvCurIdx || nextIdx !== ktvNextIdx) {
      renderKtvLineElements(curIdx, nextIdx);
    }
    for (let i = 0; i < ktvSyllSpans.length; i++) {
      const item = ktvSyllSpans[i];
      const isActive = t >= item.start_s && t < item.end_s;
      const isSung = t >= item.end_s;
      item.el.classList.toggle("ktv-syll-active", isActive);
      item.el.classList.toggle("ktv-syll-sung", isSung);
    }
  }

  // ---- Async PDF Render Helper ----
  async function requestPdfWithLyrics(song, target, variantKey, { onReady, onError } = {}) {
    if (OFFLINE_PWA || !song) return null;
    try {
      const resp = await fetch("/api/lyrics/render-pdf", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          song_id: song.song_id,
          target,
          variant_key: variantKey || null,
        }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        const msg = data.error || `PDF 匯出失敗 (HTTP ${resp.status})`;
        showToast(msg, "err");
        onError?.(msg);
        return null;
      }
      if (data.ready && data.url) {
        onReady?.(data.url);
        return data.url;
      }
      const jobId = data.job_id;
      const expectedUrl = data.url;
      showToast("正在匯出含歌詞 PDF，完成後自動開啟…", "info", 0);
      const deadline = Date.now() + 180000;
      while (Date.now() < deadline) {
        await new Promise((r) => setTimeout(r, 1200));
        const jr = await fetch("/api/jobs");
        if (!jr.ok) continue;
        const jdata = await jr.json();
        const job = (jdata.jobs || []).find((j) => j.id === jobId);
        if (!job) continue;
        if (job.status === "done") {
          showToast("含歌詞 PDF 匯出完成", "ok", 2500);
          onReady?.(expectedUrl);
          return expectedUrl;
        }
        if (job.status === "error") {
          const msg = job.error || "PDF 匯出失敗";
          showToast(msg, "err", 5000);
          onError?.(msg);
          return null;
        }
      }
      showToast("PDF 匯出逾時，請稍後重試", "warn");
      return null;
    } catch (err) {
      showToast(`PDF 匯出失敗：${err.message}`, "err");
      onError?.(err.message);
      return null;
    }
  }

  // ---- Lifecycle & Job Sync ----
  async function onSongChanged(song) {
    stopSnippet();
    closePopover();
    const changed = currentSong?.song_id !== song?.song_id;
    currentSong = song || null;
    if (changed) {
      // Synchronously clear previous song's lyrics so appendLyricsQuery()/onOsmdRendered() never leak stale data.
      currentLyrics = null;
      invalidateKtvIndex();
      alignBusy = false;
      conflictMsg = "";
      setDirty(false);
      if (rawTextarea) rawTextarea.value = "";
      updateToggleUI();
      updateDrawerHeader();
      if (activeDrawerTab === "structure") renderStructureTab();
    }
    await fetchLyrics(currentSong?.song_id || null, { notifyLoaded: true });
  }

  function syncJobsSnapshot(jobs) {
    if (!currentSong || !Array.isArray(jobs)) return;
    const matching = jobs.filter(
      (j) => j.source_type === "lyrics_align" && j.song_id === currentSong.song_id
    );
    const isBusyNow = matching.some((j) => j.status === "queued" || j.status === "running");
    if (alignBusy && !isBusyNow) {
      alignBusy = false;
      const latest = matching.reduce((best, j) => {
        if (!best) return j;
        const tsJ = Number(j.finished_ts || j.created_ts || 0);
        const tsB = Number(best.finished_ts || best.created_ts || 0);
        return tsJ >= tsB ? j : best;
      }, null);
      updateDrawerHeader();
      if (activeDrawerTab === "structure") renderStructureTab();
      if (latest && latest.status === "error") {
        showToast(latest.error || "歌詞對齊失敗", "err", 5000);
        return;
      }
      const targetSongId = currentSong.song_id;
      fetchLyrics(targetSongId, { notifyLoaded: false }).then(() => {
        if (currentSong?.song_id !== targetSongId) return;
        showToast("歌詞對齊完成", "ok", 3000);
        if (showLyrics) ctx?.reloadScore?.({ forceLyricsReload: true });
      });
    } else if (alignBusy !== isBusyNow) {
      alignBusy = isBusyNow;
      updateDrawerHeader();
      if (activeDrawerTab === "structure") renderStructureTab();
    }
  }

  // ---- Init & Event Binding ----
  function init(options) {
    ctx = options || {};
    toggleCheck = document.getElementById("toggle-lyrics-check");
    toggleWrap = document.getElementById("toggle-lyrics-wrap");
    togglePanelBtn = document.getElementById("toggle-lyrics-panel-btn");
    drawer = document.getElementById("lyrics-drawer");
    drawerCloseBtn = document.getElementById("lyrics-drawer-close-btn");
    drawerStatus = document.getElementById("lyrics-drawer-status");
    drawerBusyBanner = document.getElementById("lyrics-busy-banner");
    drawerConflictBanner = document.getElementById("lyrics-conflict-banner");
    drawerConflictText = document.getElementById("lyrics-conflict-text");
    drawerReloadBtn = document.getElementById("lyrics-reload-btn");
    tabInputBtn = document.getElementById("lyrics-tab-input");
    tabStructureBtn = document.getElementById("lyrics-tab-structure");
    panelInput = document.getElementById("lyrics-panel-input");
    panelStructure = document.getElementById("lyrics-panel-structure");
    upgradeBanner = document.getElementById("lyrics-upgrade-banner");
    upgradeBtn = document.getElementById("lyrics-upgrade-btn");
    dropZone = document.getElementById("lyrics-drop-zone");
    fileInput = document.getElementById("lyrics-file-input");
    langSelect = document.getElementById("lyrics-lang-select");
    bilingualSelect = document.getElementById("lyrics-bilingual-select");
    deviceSelect = document.getElementById("lyrics-device-select");
    rawTextarea = document.getElementById("lyrics-raw-textarea");
    alignBtn = document.getElementById("lyrics-align-btn");
    stanzaList = document.getElementById("lyrics-stanza-list");
    realignUnlockedBtn = document.getElementById("lyrics-realign-unlocked-btn");
    saveBtn = document.getElementById("lyrics-save-btn");
    deleteBtn = document.getElementById("lyrics-delete-btn");
    popover = document.getElementById("lyric-popover");
    popTitle = document.getElementById("lyric-pop-title");
    popConf = document.getElementById("lyric-pop-conf");
    popInput = document.getElementById("lyric-pop-input");
    popListenBtn = document.getElementById("lyric-pop-listen");
    popLockBtn = document.getElementById("lyric-pop-lock");
    popLeftBtn = document.getElementById("lyric-pop-left");
    popRightBtn = document.getElementById("lyric-pop-right");
    popExtendBtn = document.getElementById("lyric-pop-extend");
    popSaveBtn = document.getElementById("lyric-pop-save");
    popCloseBtn = document.getElementById("lyric-pop-close");
    popError = document.getElementById("lyric-pop-error");
    toastEl = document.getElementById("lyrics-toast");
    ktvBar = document.getElementById("piano-karaoke-bar");
    ktvLineCur = document.getElementById("ktv-line-current");
    ktvLineNext = document.getElementById("ktv-line-next");
    ktvFontSizeSelect = document.getElementById("ktv-font-size-select");

    const applyKtvFontSize = (rawVal) => {
      const n = Number(rawVal);
      const px = KTV_FONT_SIZES.has(n) ? n : 22;
      if (ktvBar) ktvBar.style.setProperty("--ktv-font-size", `${px}px`);
      if (ktvFontSizeSelect) ktvFontSizeSelect.value = String(px);
      return px;
    };
    let savedKtvPx = 22;
    try {
      const raw = Number(localStorage.getItem(KTV_FONT_LS_KEY));
      if (KTV_FONT_SIZES.has(raw)) savedKtvPx = raw;
    } catch { /* ignore */ }
    applyKtvFontSize(savedKtvPx);
    ktvFontSizeSelect?.addEventListener("change", () => {
      const px = applyKtvFontSize(ktvFontSizeSelect.value);
      try { localStorage.setItem(KTV_FONT_LS_KEY, String(px)); } catch { /* ignore */ }
    });

    if (toggleCheck) {
      toggleCheck.checked = showLyrics;
      toggleCheck.addEventListener("change", () => {
        showLyrics = Boolean(toggleCheck.checked);
        try { localStorage.setItem(LS_KEY, showLyrics ? "1" : "0"); } catch { /* ignore */ }
        if (!showLyrics) {
          closePopover();
          if (ktvBar) ktvBar.classList.add("hidden");
        }
        ctx?.onLyricsPreferenceChanged?.(showLyrics);
      });
    }

    togglePanelBtn?.addEventListener("click", toggleDrawer);
    drawerCloseBtn?.addEventListener("click", closeDrawer);
    tabInputBtn?.addEventListener("click", () => switchDrawerTab("input"));
    tabStructureBtn?.addEventListener("click", () => switchDrawerTab("structure"));
    drawerReloadBtn?.addEventListener("click", async () => {
      if (currentSong) await fetchLyrics(currentSong.song_id);
    });
    saveBtn?.addEventListener("click", () => saveLyricsChanges({ reloadAfter: true }));
    deleteBtn?.addEventListener("click", deleteLyrics);
    alignBtn?.addEventListener("click", () => triggerAlign({ preserveLocked: true }));
    realignUnlockedBtn?.addEventListener("click", () => triggerAlign({ preserveLocked: true }));
    upgradeBtn?.addEventListener("click", () => triggerAlign({ preserveLocked: true }));

    // File import / drag-and-drop (.txt / .lrc)
    const loadTextFile = (file) => {
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        if (rawTextarea) rawTextarea.value = String(reader.result || "");
        showToast(`已載入 ${file.name}`, "ok", 2200);
      };
      reader.readAsText(file, "utf-8");
    };
    dropZone?.addEventListener("click", () => fileInput?.click());
    fileInput?.addEventListener("change", () => {
      const f = fileInput.files?.[0];
      loadTextFile(f);
      fileInput.value = "";
    });
    dropZone?.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropZone.classList.add("dragover");
    });
    dropZone?.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
    dropZone?.addEventListener("drop", (e) => {
      e.preventDefault();
      dropZone.classList.remove("dragover");
      loadTextFile(e.dataTransfer?.files?.[0]);
    });

    // Popover controls
    popCloseBtn?.addEventListener("click", closePopover);
    popSaveBtn?.addEventListener("click", () => commitPopoverEdit("close"));
    popListenBtn?.addEventListener("click", () => {
      const sy = getSyllables().find((s) => s.id === popoverSyllableId);
      if (!sy) return;
      const smap = ctx?.getCurrentSyncMap?.();
      const ms = smap?.measures || [];
      const m = ms[sy.measure_index];
      if (m) playVocalsSnippet(m.audio_start_s, m.audio_end_s);
      else playVocalsSnippet(sy.start_s ?? 0, (sy.end_s ?? (sy.start_s ?? 0) + 2));
    });
    popLockBtn?.addEventListener("click", async () => {
      if (alignBusy) return;
      const sy = getSyllables().find((s) => s.id === popoverSyllableId);
      if (!sy) return;
      const prevLocked = Boolean(sy.locked);
      sy.locked = !prevLocked;
      popLockBtn.textContent = sy.locked ? "🔒 已鎖定" : "🔓 鎖定";
      popLockBtn.classList.toggle("active", Boolean(sy.locked));
      setDirty(true);
      const ok = await saveLyricsChanges({ reloadAfter: false });
      if (!ok) {
        sy.locked = prevLocked;
        popLockBtn.textContent = prevLocked ? "🔒 已鎖定" : "🔓 鎖定";
        popLockBtn.classList.toggle("active", prevLocked);
        setDirty(false);
      }
    });
    popLeftBtn?.addEventListener("click", () => shiftActiveSyllable(-1));
    popRightBtn?.addEventListener("click", () => shiftActiveSyllable(1));
    popExtendBtn?.addEventListener("click", async () => {
      if (alignBusy) return;
      const viewMeta = { viewKey: ctx?.getActiveViewKey?.(), variantInfo: ctx?.getVariantInfo?.() };
      if (!canShiftInView(viewMeta)) return;
      const sy = getSyllables().find((s) => s.id === popoverSyllableId);
      if (!sy) return;
      const prevExtend = Boolean(sy.extend);
      const prevEdited = sy.edited;
      sy.extend = !prevExtend;
      sy.edited = true;
      popExtendBtn.classList.toggle("active", Boolean(sy.extend));
      setDirty(true);
      const ok = await saveLyricsChanges({ reloadAfter: true });
      if (!ok) {
        sy.extend = prevExtend;
        sy.edited = prevEdited;
        popExtendBtn.classList.toggle("active", prevExtend);
        setDirty(false);
      }
    });
    popInput?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        e.stopPropagation();
        commitPopoverEdit("close");
      } else if (e.key === "Tab") {
        e.preventDefault();
        e.stopPropagation();
        commitPopoverEdit(e.shiftKey ? "prev" : "next");
      } else if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        closePopover();
      }
    });

    // Click outside popover closes it
    document.addEventListener("click", (e) => {
      if (popover && !popover.classList.contains("hidden")) {
        if (!popover.contains(e.target) && !e.target.closest?.(".osmd-lyric-node")) {
          closePopover();
        }
      }
    });

    updateToggleUI();
    updateDrawerHeader();
  }

  window.LyricsUI = {
    init,
    onSongChanged,
    onOsmdRendered,
    isShowLyrics: () => showLyrics,
    getCurrentLyrics: () => currentLyrics,
    updateKaraokeTime,
    syncJobsSnapshot,
    requestPdfWithLyrics,
    showToast,
  };
})();
