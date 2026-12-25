(() => {
  const dropZone = document.getElementById("drop-zone");
  const fileInput = document.getElementById("file-input");
  const selectedFilesEl = document.getElementById("selected-files");
  const form = document.getElementById("convert-form");
  const formError = document.getElementById("form-error");
  const submitBtn = document.getElementById("submit-btn");
  const youtubeUrlInput = document.getElementById("youtube-url-input");
  const titleInput = document.getElementById("title-input");
  const sepMode = document.getElementById("sep-mode");
  const vocalOctave = document.getElementById("vocal-octave");
  const forceCheck = document.getElementById("force-check");

  const queueBadge = document.getElementById("queue-badge");
  const jobsContainer = document.getElementById("jobs-container");
  const refreshBtn = document.getElementById("refresh-btn");
  const songStrip = document.getElementById("song-strip");
  const songCount = document.getElementById("song-count");

  const viewerEmpty = document.getElementById("viewer-empty");
  const viewerBody = document.getElementById("viewer-body");
  const viewTitle = document.getElementById("view-title");
  const metaPills = document.getElementById("meta-pills");
  const viewTabs = document.getElementById("view-tabs");
  const variantToolbar = document.getElementById("variant-toolbar");
  const profilePills = document.getElementById("profile-pills");
  const fingeringCheck = document.getElementById("fingering-check");
  const variantStatus = document.getElementById("variant-status");
  const downloadBar = document.getElementById("download-bar");
  const audioPiano = document.getElementById("audio-piano");
  const audioPianoMissing = document.getElementById("audio-piano-missing");
  const audioCompare = document.getElementById("audio-compare");
  const audioCompareMissing = document.getElementById("audio-compare-missing");
  const stemExtractBar = document.getElementById("stem-extract-bar");
  const extractStemsBtn = document.getElementById("extract-stems-btn");
  const stemExtractMsg = document.getElementById("stem-extract-msg");
  const stemMixerBody = document.getElementById("stem-mixer-body");
  const stemDownloads = document.getElementById("stem-downloads");
  const stemPresets = document.getElementById("stem-presets");
  const stemPlayBtn = document.getElementById("stem-play-btn");
  const stemResetBtn = document.getElementById("stem-reset-btn");
  const stemSeek = document.getElementById("stem-seek");
  const stemTime = document.getElementById("stem-time");
  const stemStatus = document.getElementById("stem-status");
  const sliderVocals = document.getElementById("slider-vocals");
  const sliderPiano = document.getElementById("slider-piano");
  const sliderBand = document.getElementById("slider-band");
  const bandSliderRow = document.getElementById("band-slider-row");
  const valVocals = document.getElementById("val-vocals");
  const valPiano = document.getElementById("val-piano");
  const valBand = document.getElementById("val-band");

  const modeOsmdBtn = document.getElementById("mode-osmd-btn");
  const modePdfBtn = document.getElementById("mode-pdf-btn");
  const osmdControls = document.getElementById("osmd-controls");
  const pdfControls = document.getElementById("pdf-controls");
  const osmdWrap = document.getElementById("osmd-wrap");
  const osmdStatus = document.getElementById("osmd-status");
  const osmdContainer = document.getElementById("osmd-container");
  const pdfWrap = document.getElementById("pdf-wrap");
  const pdfFrame = document.getElementById("pdf-frame");
  const pdfLabel = document.getElementById("pdf-label");
  const pdfOpenLink = document.getElementById("pdf-open-link");

  const syncStatus = document.getElementById("sync-status");
  const autoScrollCheck = document.getElementById("auto-scroll-check");
  const zoomSlider = document.getElementById("zoom-slider");
  const zoomVal = document.getElementById("zoom-val");
  const cursorResetBtn = document.getElementById("cursor-reset-btn");

  let pickedFiles = [];
  let songs = [];
  let activeSongId = null;
  let activeViewKey = null; // "a_piano" | "b_piano" | "b_leadsheet"
  let activeProfile = "original"; // original | accomp_novice | accomp_beginner | solo_novice | solo_beginner
  let activeKeyMode = "original"; // original | c_am
  let activeFingering = false;
  let variantBusy = false;
  let pendingVariantRefresh = false;
  let previewMode = "osmd"; // "osmd" | "pdf"
  let prevDoneCount = 0;
  let pollTimer = null;

  // ---- OSMD live follow-along state ----
  let osmd = null;
  let currentXmlKey = "";
  let renderToken = 0;
  let cursorTimeline = []; // whole-note RealValue at each cursor step
  let currentStep = -1;
  let activeHighlightEls = [];
  let currentSyncMap = null;
  let activeAudioMode = "piano"; // "piano" | "compare" | "stems"
  let rafId = null;

  // ---- Web Audio 3-stem practice mixer state ----
  let audioCtx = null;
  const stemBufferCache = {}; // songId -> { vocals, piano, band, duration }
  let stemSources = null;
  let stemGains = null;
  let stemPlaying = false;
  let stemLoading = false;
  let stemStartCtxTime = 0;
  let stemOffsetSec = 0;
  let stemDurationSec = 0;
  let stemRafId = null;

  function fmtSec(sec) {
    const s = Math.max(0, Math.floor(sec || 0));
    const m = Math.floor(s / 60);
    return `${m}:${String(s % 60).padStart(2, "0")}`;
  }

  function applyStemGains() {
    const v = Number(sliderVocals?.value || 0) / 100.0;
    const p = Number(sliderPiano?.value || 0) / 100.0;
    const b = Number(sliderBand?.value || 0) / 100.0;
    if (valVocals) valVocals.textContent = `${Math.round(v * 100)}%`;
    if (valPiano) valPiano.textContent = `${Math.round(p * 100)}%`;
    if (valBand) valBand.textContent = `${Math.round(b * 100)}%`;
    if (stemGains) {
      if (stemGains.vocals) stemGains.vocals.gain.value = v;
      if (stemGains.piano) stemGains.piano.gain.value = p;
      if (stemGains.band) stemGains.band.gain.value = b;
    }
  }

  function stopStemPlayback(keepOffset = true) {
    if (stemRafId !== null) {
      cancelAnimationFrame(stemRafId);
      stemRafId = null;
    }
    if (stemPlaying && audioCtx && keepOffset) {
      stemOffsetSec = Math.max(0, Math.min(stemDurationSec, audioCtx.currentTime - stemStartCtxTime));
    }
    if (stemSources) {
      for (const node of Object.values(stemSources)) {
        if (node) {
          try {
            node.stop();
          } catch {
            /* ignore */
          }
          try {
            node.disconnect();
          } catch {
            /* ignore */
          }
        }
      }
      stemSources = null;
    }
    stemGains = null;
    stemPlaying = false;
    if (stemPlayBtn) stemPlayBtn.textContent = "▶ 播放分軌";
    if (!keepOffset) {
      stemOffsetSec = 0;
      if (stemSeek) stemSeek.value = "0";
      if (stemTime) stemTime.textContent = `0:00 / ${fmtSec(stemDurationSec)}`;
    }
    if (activeAudioMode === "stems" && audioPiano.paused && audioCompare.paused) {
      syncStatus.textContent = "跟隨：已暫停";
    }
  }

  async function ensureStemBuffers(song) {
    if (!song?.stems?.urls) return null;
    if (stemBufferCache[song.song_id]) return stemBufferCache[song.song_id];
    if (!audioCtx) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      audioCtx = new Ctx();
    }
    if (audioCtx.state === "suspended") await audioCtx.resume();
    stemLoading = true;
    if (stemStatus) stemStatus.textContent = "載入分軌音訊中...";
    try {
      const urls = song.stems.urls;
      const keys = ["vocals", "piano", ...(urls.band ? ["band"] : [])];
      const loaded = {};
      let maxDur = 0;
      await Promise.all(
        keys.map(async (k) => {
          const resp = await fetch(urls[k]);
          if (!resp.ok) throw new Error(`${k} HTTP ${resp.status}`);
          const buf = await resp.arrayBuffer();
          const audioBuf = await audioCtx.decodeAudioData(buf);
          loaded[k] = audioBuf;
          if (audioBuf.duration > maxDur) maxDur = audioBuf.duration;
        })
      );
      const entry = {
        vocals: loaded.vocals || null,
        piano: loaded.piano || null,
        band: loaded.band || null,
        duration: maxDur || song.stems.duration_s || 0,
      };
      stemBufferCache[song.song_id] = entry;
      if (stemStatus) stemStatus.textContent = "就緒";
      return entry;
    } catch (err) {
      if (stemStatus) stemStatus.textContent = `分軌載入失敗：${err.message}`;
      return null;
    } finally {
      stemLoading = false;
    }
  }

  function stemTick() {
    if (!stemPlaying || !audioCtx) return;
    const cur = audioCtx.currentTime - stemStartCtxTime;
    if (cur >= stemDurationSec) {
      stopStemPlayback(false);
      return;
    }
    if (stemSeek && stemDurationSec > 0) {
      stemSeek.value = String(Math.round((cur / stemDurationSec) * 1000));
    }
    if (stemTime) stemTime.textContent = `${fmtSec(cur)} / ${fmtSec(stemDurationSec)}`;
    syncCursorToTime(cur, "compare");
    stemRafId = requestAnimationFrame(stemTick);
  }

  async function startStemPlayback(song, offsetSec) {
    if (!song?.stems || stemLoading) return;
    if (!audioPiano.paused) audioPiano.pause();
    if (!audioCompare.paused) audioCompare.pause();
    const bufs = await ensureStemBuffers(song);
    if (!bufs) return;
    stopStemPlayback(false);
    if (audioCtx.state === "suspended") await audioCtx.resume();
    stemDurationSec = bufs.duration;
    const off = Math.max(0, Math.min(stemDurationSec - 0.05, offsetSec || 0));
    const t0 = audioCtx.currentTime + 0.03;
    const sources = {};
    const gains = {};
    for (const k of ["vocals", "piano", "band"]) {
      if (!bufs[k]) continue;
      const src = audioCtx.createBufferSource();
      const gain = audioCtx.createGain();
      src.buffer = bufs[k];
      src.connect(gain);
      gain.connect(audioCtx.destination);
      src.start(t0, off);
      sources[k] = src;
      gains[k] = gain;
    }
    stemSources = sources;
    stemGains = gains;
    stemStartCtxTime = t0 - off;
    stemOffsetSec = off;
    stemPlaying = true;
    activeAudioMode = "stems";
    applyStemGains();
    if (stemPlayBtn) stemPlayBtn.textContent = "⏸ 暫停";
    syncStatus.textContent = "▶ 跟隨分軌混音器";
    if (stemRafId !== null) cancelAnimationFrame(stemRafId);
    stemRafId = requestAnimationFrame(stemTick);
  }

  function renderStemMixer(song) {
    if (!stemExtractBar || !stemMixerBody || !stemDownloads) return;
    const stems = song?.stems;
    if (!stems || !stems.urls) {
      stemExtractBar.classList.remove("hidden");
      stemMixerBody.classList.add("hidden");
      stemDownloads.innerHTML = "";
      return;
    }
    stemExtractBar.classList.add("hidden");
    stemMixerBody.classList.remove("hidden");
    if (bandSliderRow) bandSliderRow.classList.toggle("hidden", !stems.has_band);
    stemDurationSec = stems.duration_s || stemDurationSec || 0;
    if (stemTime && !stemPlaying) {
      stemTime.textContent = `${fmtSec(stemOffsetSec)} / ${fmtSec(stemDurationSec)}`;
    }
    const dl = [
      ["⬇ 去鋼琴 MP3", stems.urls.no_piano],
      ["⬇ 去人聲 MP3", stems.urls.no_vocals],
      ["⬇ 純人聲 MP3", stems.urls.vocals],
    ];
    stemDownloads.innerHTML = dl
      .filter(([, u]) => Boolean(u))
      .map(([lbl, u]) => `<a class="btn small" href="${u}?download=1">${escapeHtml(lbl)}</a>`)
      .join("");
    applyStemGains();
  }

  if (stemPlayBtn) {
    stemPlayBtn.addEventListener("click", () => {
      const song = songs.find((s) => s.song_id === activeSongId);
      if (!song?.stems) return;
      if (stemPlaying) stopStemPlayback(true);
      else startStemPlayback(song, stemOffsetSec);
    });
  }
  if (stemResetBtn) {
    stemResetBtn.addEventListener("click", () => {
      const song = songs.find((s) => s.song_id === activeSongId);
      const wasPlaying = stemPlaying;
      stopStemPlayback(false);
      syncCursorToTime(0, "compare");
      if (wasPlaying && song?.stems) startStemPlayback(song, 0);
    });
  }
  if (stemSeek) {
    stemSeek.addEventListener("change", () => {
      const song = songs.find((s) => s.song_id === activeSongId);
      if (!song?.stems || stemDurationSec <= 0) return;
      const target = (Number(stemSeek.value) / 1000) * stemDurationSec;
      const wasPlaying = stemPlaying;
      stemOffsetSec = target;
      if (stemTime) stemTime.textContent = `${fmtSec(target)} / ${fmtSec(stemDurationSec)}`;
      syncCursorToTime(target, "compare");
      if (wasPlaying) startStemPlayback(song, target);
    });
  }
  [sliderVocals, sliderPiano, sliderBand].forEach((sl) => {
    if (sl) sl.addEventListener("input", applyStemGains);
  });
  if (stemPresets) {
    stemPresets.querySelectorAll("button").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (sliderVocals) sliderVocals.value = btn.dataset.v;
        if (sliderPiano) sliderPiano.value = btn.dataset.p;
        if (sliderBand) sliderBand.value = btn.dataset.b;
        applyStemGains();
      });
    });
  }
  if (extractStemsBtn) {
    extractStemsBtn.addEventListener("click", async () => {
      const song = songs.find((s) => s.song_id === activeSongId);
      if (!song) return;
      extractStemsBtn.disabled = true;
      if (stemExtractMsg) {
        stemExtractMsg.textContent = "已加入佇列，抽取中...";
        stemExtractMsg.classList.remove("hidden");
      }
      try {
        const resp = await fetch("/api/stems/extract", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ song_id: song.song_id, sep_mode: "piano" }),
        });
        const data = await resp.json();
        if (!resp.ok && stemExtractMsg) {
          stemExtractMsg.textContent = data.error || `失敗 (HTTP ${resp.status})`;
        } else {
          await pollJobs();
        }
      } catch (err) {
        if (stemExtractMsg) stemExtractMsg.textContent = `連線失敗：${err.message}`;
      } finally {
        extractStemsBtn.disabled = false;
      }
    });
  }

  function fmtSize(bytes) {
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function renderPickedFiles() {
    selectedFilesEl.innerHTML = pickedFiles
      .map(
        (f) =>
          `<li><span>${escapeHtml(f.name)}</span><span class="muted">${fmtSize(f.size)}</span></li>`
      )
      .join("");
  }

  function showError(msg) {
    if (!msg) {
      formError.classList.add("hidden");
      formError.textContent = "";
    } else {
      formError.textContent = msg;
      formError.classList.remove("hidden");
    }
  }

  dropZone.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    pickedFiles = Array.from(fileInput.files || []);
    renderPickedFiles();
    showError("");
  });
  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("dragover");
  });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    pickedFiles = Array.from(e.dataTransfer?.files || []);
    renderPickedFiles();
    showError("");
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const ytUrl = (youtubeUrlInput?.value || "").trim();
    if (!pickedFiles.length && !ytUrl) {
      showError("請先選擇音檔，或貼上 YouTube 網址。");
      return;
    }
    showError("");
    submitBtn.disabled = true;
    const mode = form.querySelector('input[name="mode"]:checked')?.value || "both";
    const customTitle = titleInput.value.trim();

    try {
      let hadError = false;
      if (pickedFiles.length) {
        const fd = new FormData();
        pickedFiles.forEach((f) => fd.append("files", f));
        fd.append("title", customTitle);
        fd.append("mode", mode);
        fd.append("sep_mode", sepMode.value);
        fd.append("vocal_octave", vocalOctave.value);
        fd.append("force", forceCheck.checked ? "true" : "false");
        const resp = await fetch("/api/convert", { method: "POST", body: fd });
        const data = await resp.json();
        if (!resp.ok) {
          showError(data.error || `上傳失敗 (HTTP ${resp.status})`);
          hadError = true;
        } else {
          pickedFiles = [];
          fileInput.value = "";
          renderPickedFiles();
        }
      }

      if (!hadError && ytUrl) {
        const resp = await fetch("/api/convert-youtube", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            url: ytUrl,
            title: customTitle,
            mode,
            sep_mode: sepMode.value,
            vocal_octave: vocalOctave.value,
            force: forceCheck.checked,
          }),
        });
        const data = await resp.json();
        if (!resp.ok) {
          showError(data.error || `YouTube 匯入失敗 (HTTP ${resp.status})`);
          hadError = true;
        } else if (youtubeUrlInput) {
          youtubeUrlInput.value = "";
        }
      }

      if (!hadError) {
        titleInput.value = "";
        await pollJobs();
      }
    } catch (err) {
      showError(`連線失敗：${err.message}`);
    } finally {
      submitBtn.disabled = false;
    }
  });

  function statusLabel(st) {
    if (st === "queued") return "⏳ 排隊中";
    if (st === "running") return "⚙ 轉換中";
    if (st === "done") return "✅ 完成";
    return "❌ 失敗";
  }

  function renderJobs(data) {
    const busy = Boolean(data.busy);
    queueBadge.textContent = busy ? "佇列：轉換中..." : "佇列：閒置";
    queueBadge.className = `badge ${busy ? "badge-busy" : "badge-idle"}`;

    const jobs = data.jobs || [];
    if (!jobs.length) {
      jobsContainer.innerHTML = `<div class="empty-hint">目前沒有轉換任務</div>`;
      return;
    }
    jobsContainer.innerHTML = jobs
      .map((j) => {
        const logText = (j.logs || []).slice(-6).join("\n");
        const errBlock = j.error ? `<div class="job-logs" style="color:#fecaca">${escapeHtml(j.error)}</div>` : "";
        const logBlock = logText ? `<div class="job-logs">${escapeHtml(logText)}</div>` : "";
        return `
          <div class="job-item">
            <div class="job-top">
              <span class="job-title">${escapeHtml(j.title || j.song_id)}</span>
              <span class="job-status st-${escapeHtml(j.status)}">${statusLabel(j.status)} (${j.elapsed_s || 0}s)</span>
            </div>
            <div class="job-stage">${escapeHtml(j.mode)} · ${escapeHtml(j.stage || "")}</div>
            ${errBlock || logBlock}
          </div>`;
      })
      .join("");
  }

  async function pollJobs() {
    try {
      const resp = await fetch("/api/jobs");
      if (!resp.ok) return;
      const data = await resp.json();
      renderJobs(data);
      const doneCount = (data.jobs || []).filter((j) => j.status === "done").length;
      if (doneCount > prevDoneCount) {
        prevDoneCount = doneCount;
        await loadSongs();
      }
      clearTimeout(pollTimer);
      pollTimer = setTimeout(pollJobs, data.busy ? 2000 : 6000);
    } catch {
      clearTimeout(pollTimer);
      pollTimer = setTimeout(pollJobs, 6000);
    }
  }

  async function loadSongs() {
    try {
      const resp = await fetch("/api/songs");
      if (!resp.ok) return;
      const data = await resp.json();
      songs = data.songs || [];
      songCount.textContent = `${songs.length} 首`;
      if (!activeSongId && songs.length) {
        activeSongId = songs[0].song_id;
      }
      renderSongStrip();
      renderViewer();
    } catch {
      songStrip.innerHTML = `<div class="empty-hint">讀取成品庫失敗</div>`;
    }
  }

  function renderSongStrip() {
    if (!songs.length) {
      songStrip.innerHTML = `<div class="empty-hint">尚無已轉完的曲目</div>`;
      return;
    }
    songStrip.innerHTML = songs
      .map((s) => {
        const active = s.song_id === activeSongId ? "active" : "";
        const tags = [
          s.track_a ? `<span class="tag tag-a">Track A</span>` : "",
          s.track_b ? `<span class="tag tag-b">Track B</span>` : "",
        ].join("");
        return `
          <button type="button" class="song-chip ${active}" data-id="${escapeHtml(s.song_id)}">
            <div class="chip-title">${escapeHtml(s.title)}</div>
            <div class="chip-tags">${tags}</div>
          </button>`;
      })
      .join("");
    songStrip.querySelectorAll(".song-chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        stopStemPlayback(false);
        activeSongId = btn.dataset.id;
        activeViewKey = null;
        activeProfile = "original";
        activeKeyMode = "original";
        activeFingering = false;
        if (stemExtractMsg) stemExtractMsg.classList.add("hidden");
        renderSongStrip();
        renderViewer();
      });
    });
  }

  function setAudio(el, missingEl, url) {
    if (url) {
      if (el.dataset.src !== url) {
        el.src = url;
        el.dataset.src = url;
        el.load();
      }
      el.classList.remove("hidden");
      missingEl.classList.add("hidden");
    } else {
      el.pause();
      el.removeAttribute("src");
      el.dataset.src = "";
      el.classList.add("hidden");
      missingEl.classList.remove("hidden");
    }
  }

  // ---- OSMD Interactive Score & Cursor Highlighting ----
  function clearHighlights() {
    for (const el of activeHighlightEls) {
      el.classList.remove("osmd-note-active");
    }
    activeHighlightEls = [];
  }

  function highlightCurrentNotes() {
    clearHighlights();
    if (!osmd || !osmd.cursor || osmd.cursor.hidden) return;
    let gnotes = [];
    try {
      gnotes = osmd.cursor.GNotesUnderCursor() || [];
    } catch {
      return;
    }
    for (const gn of gnotes) {
      let svgEl = null;
      try {
        if (typeof gn.getSVGGElement === "function") {
          svgEl = gn.getSVGGElement();
        }
      } catch {
        svgEl = null;
      }
      if (!svgEl && gn.vfnote && gn.vfnote[0] && gn.vfnote[0].attrs && gn.vfnote[0].attrs.el) {
        svgEl = gn.vfnote[0].attrs.el;
      }
      if (svgEl) {
        svgEl.classList.add("osmd-note-active");
        activeHighlightEls.push(svgEl);
      }
    }
  }

  function buildCursorTimeline() {
    cursorTimeline = [];
    if (!osmd || !osmd.cursor) return;
    osmd.cursor.reset();
    const maxSteps = 20000;
    for (let i = 0; i < maxSteps && !osmd.cursor.iterator.EndReached; i++) {
      cursorTimeline.push(osmd.cursor.iterator.currentTimeStamp.RealValue);
      osmd.cursor.next();
    }
    osmd.cursor.reset();
    osmd.cursor.show();
    currentStep = 0;
    highlightCurrentNotes();
  }

  function findStepIndex(wn) {
    const n = cursorTimeline.length;
    if (!n) return -1;
    if (wn <= cursorTimeline[0]) return 0;
    if (wn >= cursorTimeline[n - 1]) return n - 1;
    let lo = 0;
    let hi = n - 1;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (cursorTimeline[mid] <= wn + 1e-5) lo = mid;
      else hi = mid - 1;
    }
    return lo;
  }

  function timeToWholeNotes(t, mode) {
    if (!currentSyncMap) return 0;
    if (mode === "piano") {
      const bpm = currentSyncMap.bpm || 120;
      return Math.max(0, t * (bpm / 240.0));
    }
    const ms = currentSyncMap.measures || [];
    if (!ms.length) {
      const bpm = currentSyncMap.bpm || 120;
      return Math.max(0, t * (bpm / 240.0));
    }
    if (t <= ms[0].audio_start_s) return ms[0].active_start_wn;
    for (let i = 0; i < ms.length; i++) {
      const m = ms[i];
      if (t <= m.audio_end_s || i === ms.length - 1) {
        const dur = Math.max(1e-4, m.audio_end_s - m.audio_start_s);
        const frac = Math.max(0, Math.min(1, (t - m.audio_start_s) / dur));
        return m.active_start_wn + frac * (m.active_end_wn - m.active_start_wn);
      }
    }
    return ms[ms.length - 1].active_end_wn;
  }

  function scrollCursorIntoView() {
    if (!autoScrollCheck.checked || !osmd || !osmd.cursor || !osmd.cursor.cursorElement) return;
    const cRect = osmd.cursor.cursorElement.getBoundingClientRect();
    const wRect = osmdWrap.getBoundingClientRect();
    if (cRect.height === 0 && cRect.width === 0) return;
    const relTop = cRect.top - wRect.top;
    const bandTop = wRect.height * 0.22;
    const bandBot = wRect.height * 0.72;
    if (relTop < bandTop || relTop > bandBot) {
      osmdWrap.scrollTop += relTop - wRect.height * 0.35;
    }
  }

  function syncCursorToTime(t, mode) {
    if (!osmd || !osmd.cursor || !cursorTimeline.length) return;
    const wn = timeToWholeNotes(t, mode);
    const target = findStepIndex(wn);
    if (target < 0 || target === currentStep) return;

    if (target === currentStep + 1) {
      osmd.cursor.next();
    } else if (target > currentStep && target - currentStep <= 48) {
      for (let i = currentStep; i < target; i++) osmd.cursor.next();
    } else {
      osmd.cursor.reset();
      for (let i = 0; i < target; i++) osmd.cursor.next();
    }
    currentStep = target;
    osmd.cursor.show();
    highlightCurrentNotes();
    scrollCursorIntoView();
  }

  function tick() {
    const audioEl = activeAudioMode === "compare" ? audioCompare : audioPiano;
    if (!audioEl || audioEl.paused || audioEl.ended) {
      rafId = null;
      return;
    }
    syncCursorToTime(audioEl.currentTime || 0, activeAudioMode);
    rafId = requestAnimationFrame(tick);
  }

  function startSyncLoop(mode) {
    activeAudioMode = mode;
    syncStatus.textContent = mode === "compare" ? "▶ 跟隨 compare.wav" : "▶ 跟隨 piano.wav";
    if (rafId !== null) cancelAnimationFrame(rafId);
    rafId = requestAnimationFrame(tick);
  }

  function stopSyncLoop() {
    if (rafId !== null) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
    if (audioPiano.paused && audioCompare.paused) {
      syncStatus.textContent = "跟隨：已暫停";
    }
  }

  audioPiano.addEventListener("play", () => {
    if (stemPlaying) stopStemPlayback(true);
    if (!audioCompare.paused) audioCompare.pause();
    startSyncLoop("piano");
  });
  audioPiano.addEventListener("pause", stopSyncLoop);
  audioPiano.addEventListener("ended", stopSyncLoop);
  audioPiano.addEventListener("seeked", () => syncCursorToTime(audioPiano.currentTime || 0, "piano"));

  audioCompare.addEventListener("play", () => {
    if (stemPlaying) stopStemPlayback(true);
    if (!audioPiano.paused) audioPiano.pause();
    startSyncLoop("compare");
  });
  audioCompare.addEventListener("pause", stopSyncLoop);
  audioCompare.addEventListener("ended", stopSyncLoop);
  audioCompare.addEventListener("seeked", () => syncCursorToTime(audioCompare.currentTime || 0, "compare"));

  cursorResetBtn.addEventListener("click", () => {
    if (osmd && osmd.cursor && cursorTimeline.length) {
      osmd.cursor.reset();
      osmd.cursor.show();
      currentStep = 0;
      highlightCurrentNotes();
      osmdWrap.scrollTop = 0;
    }
  });

  zoomSlider.addEventListener("input", () => {
    zoomVal.textContent = `${zoomSlider.value}%`;
  });
  zoomSlider.addEventListener("change", () => {
    if (!osmd || !currentXmlKey) return;
    osmd.zoom = Number(zoomSlider.value) / 100.0;
    try {
      osmd.render();
      buildCursorTimeline();
      const audioEl = activeAudioMode === "compare" ? audioCompare : audioPiano;
      if (audioEl && audioEl.currentTime > 0) {
        syncCursorToTime(audioEl.currentTime, activeAudioMode);
      }
    } catch {
      /* ignore re-render errors */
    }
  });

  function applyPreviewMode() {
    const isOsmd = previewMode === "osmd";
    modeOsmdBtn.classList.toggle("active", isOsmd);
    modePdfBtn.classList.toggle("active", !isOsmd);
    osmdWrap.classList.toggle("hidden", !isOsmd);
    osmdControls.classList.toggle("hidden", !isOsmd);
    pdfWrap.classList.toggle("hidden", isOsmd);
    pdfControls.classList.toggle("hidden", isOsmd);
  }

  modeOsmdBtn.addEventListener("click", () => {
    previewMode = "osmd";
    applyPreviewMode();
  });
  modePdfBtn.addEventListener("click", () => {
    previewMode = "pdf";
    applyPreviewMode();
  });

  async function loadOsmdScore(xmlUrl, syncMapUrl, cacheKey) {
    const key = `${cacheKey}:${xmlUrl}`;
    if (key === currentXmlKey) return;
    currentXmlKey = key;
    const token = ++renderToken;
    clearHighlights();
    cursorTimeline = [];
    currentStep = -1;
    syncStatus.textContent = "跟隨：載入中...";

    if (!xmlUrl || typeof opensheetmusicdisplay === "undefined") {
      osmdStatus.textContent = xmlUrl ? "OSMD 引擎未載入" : "此版本無 MusicXML 檔案";
      osmdStatus.classList.remove("hidden");
      osmdContainer.innerHTML = "";
      return;
    }
    osmdStatus.textContent = "正在渲染互動樂譜...";
    osmdStatus.classList.remove("hidden");

    try {
      const [xmlResp, smResp] = await Promise.all([
        fetch(xmlUrl),
        fetch(syncMapUrl),
      ]);
      if (token !== renderToken) return;
      if (!xmlResp.ok) throw new Error(`MusicXML HTTP ${xmlResp.status}`);
      const xmlText = await xmlResp.text();
      currentSyncMap = smResp.ok ? await smResp.json() : null;
      if (token !== renderToken) return;

      osmdContainer.innerHTML = "";
      osmd = new opensheetmusicdisplay.OpenSheetMusicDisplay(osmdContainer, {
        autoResize: true,
        backend: "svg",
        drawTitle: true,
        drawCredits: false,
        followCursor: false,
        drawingParameters: "compacttight",
      });
      await osmd.load(xmlText);
      if (token !== renderToken) return;
      osmd.zoom = Number(zoomSlider.value) / 100.0;
      osmd.render();
      buildCursorTimeline();
      osmdStatus.classList.add("hidden");
      syncStatus.textContent = "跟隨：就緒（按下播放）";
    } catch (err) {
      if (token !== renderToken) return;
      osmdStatus.textContent = `互動樂譜載入失敗：${err.message}`;
      osmdStatus.classList.remove("hidden");
      syncStatus.textContent = "跟隨：載入失敗";
    }
  }

  function makeVariantKey(profile, keyMode, fingering) {
    return `${profile}__${keyMode}__${fingering ? "f1" : "f0"}`;
  }

  function setVariantStatus(msg, isError = false) {
    if (!msg) {
      variantStatus.textContent = "";
      variantStatus.classList.add("hidden");
      variantStatus.style.color = "";
      return;
    }
    variantStatus.textContent = msg;
    variantStatus.style.color = isError ? "#fca5a5" : "#7dd3fc";
    variantStatus.classList.remove("hidden");
  }

  async function ensureAndRenderVariant(song) {
    const vkey = makeVariantKey(activeProfile, activeKeyMode, activeFingering);
    if (vkey === "original__original__f0") {
      setVariantStatus("");
      renderViewer();
      return;
    }
    if (song.variants && song.variants[vkey]) {
      setVariantStatus("");
      renderViewer();
      return;
    }
    if (variantBusy) {
      pendingVariantRefresh = true;
      return;
    }
    variantBusy = true;
    pendingVariantRefresh = false;
    setVariantStatus("正在產生簡化譜 / 指法 (約 5–10 秒)...");
    try {
      const resp = await fetch("/api/variants/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          song_id: song.song_id,
          profile: activeProfile,
          key_mode: activeKeyMode,
          fingering: activeFingering,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        setVariantStatus(data.error || `產生失敗 (HTTP ${resp.status})`, true);
        return;
      }
      song.variants = song.variants || {};
      song.variants[vkey] = data;
      setVariantStatus("");
      renderViewer();
    } catch (err) {
      setVariantStatus(`產生失敗：${err.message}`, true);
    } finally {
      variantBusy = false;
      if (pendingVariantRefresh) {
        pendingVariantRefresh = false;
        const latestSong = songs.find((s) => s.song_id === activeSongId);
        if (latestSong) ensureAndRenderVariant(latestSong);
      }
    }
  }

  if (profilePills) {
    profilePills.querySelectorAll(".vp-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const song = songs.find((s) => s.song_id === activeSongId);
        if (!song || btn.disabled) return;
        activeProfile = btn.dataset.profile;
        activeFingering = activeProfile !== "original";
        activeViewKey = song.has_track_a ? "a_piano" : "variant_solo";
        renderVariantToolbar(song);
        ensureAndRenderVariant(song);
      });
    });
  }
  document.querySelectorAll(".vk-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const song = songs.find((s) => s.song_id === activeSongId);
      if (!song) return;
      activeKeyMode = btn.dataset.key;
      if (!song.has_track_a && song.has_track_b) activeViewKey = "variant_solo";
      renderVariantToolbar(song);
      ensureAndRenderVariant(song);
    });
  });
  if (fingeringCheck) {
    fingeringCheck.addEventListener("change", () => {
      const song = songs.find((s) => s.song_id === activeSongId);
      if (!song) return;
      activeFingering = fingeringCheck.checked;
      if (!song.has_track_a && song.has_track_b) activeViewKey = "variant_solo";
      ensureAndRenderVariant(song);
    });
  }

  function renderVariantToolbar(song) {
    if (!variantToolbar) return;
    const show =
      activeViewKey === "a_piano" ||
      activeViewKey === "variant_solo" ||
      (!song.has_track_a && song.has_track_b);
    variantToolbar.classList.toggle("hidden", !show);
    if (!show) return;
    const needsA = new Set(["original", "accomp_novice", "accomp_beginner"]);
    if (!song.has_track_a && needsA.has(activeProfile)) {
      activeProfile = "solo_novice";
      activeFingering = true;
    }
    profilePills.querySelectorAll(".vp-btn").forEach((btn) => {
      const p = btn.dataset.profile;
      const disabled = !song.has_track_a && needsA.has(p);
      btn.disabled = disabled;
      btn.title = disabled ? "此曲目尚無 Track A 原曲鋼琴分析" : "";
      btn.classList.toggle("active", p === activeProfile);
    });
    document.querySelectorAll(".vk-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.key === activeKeyMode);
    });
    fingeringCheck.checked = activeFingering;
  }

  function renderViewer() {
    const song = songs.find((s) => s.song_id === activeSongId);
    if (!song) {
      viewerEmpty.classList.remove("hidden");
      viewerBody.classList.add("hidden");
      return;
    }
    viewerEmpty.classList.add("hidden");
    viewerBody.classList.remove("hidden");
    viewTitle.textContent = song.title;

    const views = [];
    if (song.track_a) views.push({ key: "a_piano", label: "Track A 原曲鋼琴 / 簡化譜" });
    if (!song.track_a && song.track_b) {
      views.push({ key: "variant_solo", label: "初學者獨奏譜" });
    }
    if (song.track_b) views.push({ key: "b_piano", label: "Track B Piano-Vocal" });
    if (song.track_b && song.track_b.urls.leadsheet_pdf) {
      views.push({ key: "b_leadsheet", label: "Track B Lead Sheet" });
    }
    if (!views.some((v) => v.key === activeViewKey)) {
      activeViewKey = song.track_a ? "a_piano" : "b_piano";
    }

    viewTabs.innerHTML = views
      .map(
        (v) =>
          `<button type="button" class="tab-btn ${v.key === activeViewKey ? "active" : ""}" data-view="${v.key}">${escapeHtml(v.label)}</button>`
      )
      .join("");
    viewTabs.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeViewKey = btn.dataset.view;
        if (activeViewKey === "variant_solo") {
          renderVariantToolbar(song);
          ensureAndRenderVariant(song);
          return;
        }
        renderViewer();
      });
    });

    renderVariantToolbar(song);

    const vkey = makeVariantKey(activeProfile, activeKeyMode, activeFingering);
    const useVariant =
      (activeViewKey === "a_piano" || activeViewKey === "variant_solo") &&
      vkey !== "original__original__f0" &&
      song.variants &&
      song.variants[vkey];

    const isA = activeViewKey === "a_piano";
    const info = useVariant ? song.variants[vkey] : isA ? song.track_a : song.track_b;
    const urls = info?.urls || {};
    const syncMapUrl = useVariant
      ? `/api/sync-map/variants/${encodeURIComponent(song.song_id)}/${encodeURIComponent(vkey)}`
      : `/api/sync-map/${encodeURIComponent(isA ? "track-a" : "track-b")}/${encodeURIComponent(song.song_id)}`;
    const cacheKey = useVariant ? `var:${song.song_id}:${vkey}` : `${isA ? "track-a" : "track-b"}:${song.song_id}`;

    const pills = [
      `<span class="pill">Key: ${escapeHtml(info.key)}</span>`,
      `<span class="pill">${escapeHtml(info.meter)} · ♩=${escapeHtml(info.bpm)}</span>`,
      `<span class="pill ${info.violations_count === 0 ? "pill-ok" : "pill-err"}">Violations: ${info.violations_count}</span>`,
      `<span class="pill ${info.roundtrip_ok ? "pill-ok" : "pill-err"}">Round-trip: ${info.roundtrip_ok ? "PASS" : "FAIL"}</span>`,
    ];
    if (useVariant) {
      if (info.transpose_semitones) {
        pills.push(`<span class="pill">移調: ${info.transpose_semitones > 0 ? "+" : ""}${info.transpose_semitones} 半音</span>`);
      }
      pills.push(`<span class="pill">${info.notes_lh} LH / ${info.notes_rh} RH</span>`);
      pills.push(`<span class="pill">${info.fingering ? "指法: ON" : "指法: OFF"}</span>`);
    } else if (isA && info.rms_ratio != null) {
      pills.push(`<span class="pill">鋼琴軌 RMS 比: ${info.rms_ratio}</span>`);
      pills.push(`<span class="pill">${info.notes_lh} LH / ${info.notes_rh} RH</span>`);
    } else if (!isA) {
      pills.push(`<span class="pill">八度調整: ${info.vocal_octave_shift >= 0 ? "+" : ""}${info.vocal_octave_shift}</span>`);
      pills.push(`<span class="pill">轉位和弦: ${info.n_slash_chords}</span>`);
    }
    metaPills.innerHTML = pills.join("");

    setAudio(audioPiano, audioPianoMissing, urls.piano_wav);
    setAudio(audioCompare, audioCompareMissing, urls.compare_wav);
    renderStemMixer(song);
    if (!urls.compare_wav && useVariant && info.compare_skipped) {
      audioCompareMissing.textContent = "移調版本不產出原曲對照音檔（請試聽 piano.wav）";
    } else {
      audioCompareMissing.textContent = "此版本無 compare.wav";
    }

    // Load interactive OSMD MusicXML score
    const xmlUrl = activeViewKey === "b_leadsheet" ? urls.leadsheet_musicxml : urls.piano_musicxml;
    loadOsmdScore(xmlUrl, syncMapUrl, cacheKey);

    // Also update PDF iframe URL
    const pdfUrl = activeViewKey === "b_leadsheet" ? urls.leadsheet_pdf : urls.piano_pdf;
    if (pdfUrl) {
      if (pdfFrame.dataset.src !== pdfUrl) {
        pdfFrame.src = pdfUrl;
        pdfFrame.dataset.src = pdfUrl;
      }
      pdfOpenLink.href = pdfUrl;
      pdfOpenLink.classList.remove("hidden");
      const pages = activeViewKey === "b_leadsheet" ? info.leadsheet_pages : info.pdf_pages;
      pdfLabel.textContent = `PDF 樂譜預覽${pages ? ` (${pages} 頁)` : ""}`;
    } else {
      pdfFrame.src = "about:blank";
      pdfFrame.dataset.src = "";
      pdfOpenLink.classList.add("hidden");
      pdfLabel.textContent = "無 PDF 檔案";
    }

    const dlItems = useVariant
      ? [
          ["⬇ PDF", urls.piano_pdf],
          ["⬇ MusicXML", urls.piano_musicxml],
          ["⬇ MIDI", urls.piano_mid],
          ["⬇ piano.wav", urls.piano_wav],
          ["⬇ compare.wav", urls.compare_wav],
          ["⬇ proofread.md", urls.proofread_md],
        ]
      : isA
      ? [
          ["⬇ PDF", urls.piano_pdf],
          ["⬇ MusicXML", urls.piano_musicxml],
          ["⬇ MIDI (譜)", urls.piano_mid],
          ["⬇ 原始演奏 MIDI", urls.raw_mid],
          ["⬇ piano.wav", urls.piano_wav],
          ["⬇ compare.wav", urls.compare_wav],
          ["⬇ proofread.md", urls.proofread_md],
        ]
      : [
          ["⬇ Piano-Vocal PDF", urls.piano_pdf],
          ["⬇ Lead Sheet PDF", urls.leadsheet_pdf],
          ["⬇ Piano MusicXML", urls.piano_musicxml],
          ["⬇ Lead Sheet MusicXML", urls.leadsheet_musicxml],
          ["⬇ MIDI", urls.piano_mid],
          ["⬇ piano.wav", urls.piano_wav],
          ["⬇ compare.wav", urls.compare_wav],
          ["⬇ proofread.md", urls.proofread_md],
        ];
    downloadBar.innerHTML = dlItems
      .filter(([, u]) => Boolean(u))
      .map(
        ([label, u]) =>
          `<a class="btn small" href="${u}?download=1">${escapeHtml(label)}</a>`
      )
      .join("");

    applyPreviewMode();
  }

  refreshBtn.addEventListener("click", loadSongs);
  loadSongs();
  pollJobs();
})();
