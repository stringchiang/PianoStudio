(() => {
  const dropZone = document.getElementById("drop-zone");
  const fileInput = document.getElementById("file-input");
  const selectedFilesEl = document.getElementById("selected-files");
  const form = document.getElementById("convert-form");
  const formError = document.getElementById("form-error");
  const submitBtn = document.getElementById("submit-btn");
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
  const downloadBar = document.getElementById("download-bar");
  const audioPiano = document.getElementById("audio-piano");
  const audioPianoMissing = document.getElementById("audio-piano-missing");
  const audioCompare = document.getElementById("audio-compare");
  const audioCompareMissing = document.getElementById("audio-compare-missing");
  const pdfFrame = document.getElementById("pdf-frame");
  const pdfLabel = document.getElementById("pdf-label");
  const pdfOpenLink = document.getElementById("pdf-open-link");

  let pickedFiles = [];
  let songs = [];
  let activeSongId = null;
  let activeViewKey = null; // "a_piano" | "b_piano" | "b_leadsheet"
  let prevDoneCount = 0;
  let pollTimer = null;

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
    if (!pickedFiles.length) {
      showError("請先選擇或拖曳至少一個音檔。");
      return;
    }
    showError("");
    submitBtn.disabled = true;
    const mode = form.querySelector('input[name="mode"]:checked')?.value || "both";
    const fd = new FormData();
    pickedFiles.forEach((f) => fd.append("files", f));
    fd.append("title", titleInput.value.trim());
    fd.append("mode", mode);
    fd.append("sep_mode", sepMode.value);
    fd.append("vocal_octave", vocalOctave.value);
    fd.append("force", forceCheck.checked ? "true" : "false");

    try {
      const resp = await fetch("/api/convert", { method: "POST", body: fd });
      const data = await resp.json();
      if (!resp.ok) {
        showError(data.error || `上傳失敗 (HTTP ${resp.status})`);
      } else {
        pickedFiles = [];
        fileInput.value = "";
        titleInput.value = "";
        renderPickedFiles();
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
        activeSongId = btn.dataset.id;
        activeViewKey = null;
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
    if (song.track_a) views.push({ key: "a_piano", label: "Track A 原曲鋼琴還原" });
    if (song.track_b) views.push({ key: "b_piano", label: "Track B Piano-Vocal" });
    if (song.track_b && song.track_b.urls.leadsheet_pdf) {
      views.push({ key: "b_leadsheet", label: "Track B Lead Sheet" });
    }
    if (!views.some((v) => v.key === activeViewKey)) {
      activeViewKey = views[0]?.key || null;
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
        renderViewer();
      });
    });

    const isA = activeViewKey === "a_piano";
    const info = isA ? song.track_a : song.track_b;
    const urls = info?.urls || {};

    const pills = [
      `<span class="pill">Key: ${escapeHtml(info.key)}</span>`,
      `<span class="pill">${escapeHtml(info.meter)} · ♩=${escapeHtml(info.bpm)}</span>`,
      `<span class="pill ${info.violations_count === 0 ? "pill-ok" : "pill-err"}">Violations: ${info.violations_count}</span>`,
      `<span class="pill ${info.roundtrip_ok ? "pill-ok" : "pill-err"}">Round-trip: ${info.roundtrip_ok ? "PASS" : "FAIL"}</span>`,
    ];
    if (isA && info.rms_ratio != null) {
      pills.push(`<span class="pill">鋼琴軌 RMS 比: ${info.rms_ratio}</span>`);
      pills.push(`<span class="pill">${info.notes_lh} LH / ${info.notes_rh} RH</span>`);
    } else if (!isA) {
      pills.push(`<span class="pill">八度調整: ${info.vocal_octave_shift >= 0 ? "+" : ""}${info.vocal_octave_shift}</span>`);
      pills.push(`<span class="pill">轉位和弦: ${info.n_slash_chords}</span>`);
    }
    metaPills.innerHTML = pills.join("");

    setAudio(audioPiano, audioPianoMissing, urls.piano_wav);
    setAudio(audioCompare, audioCompareMissing, urls.compare_wav);

    const pdfUrl =
      activeViewKey === "b_leadsheet" ? urls.leadsheet_pdf : urls.piano_pdf;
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

    const dlItems = isA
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
  }

  refreshBtn.addEventListener("click", loadSongs);
  loadSongs();
  pollJobs();
})();
