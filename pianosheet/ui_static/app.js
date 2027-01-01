(() => {
  const OFFLINE_PWA = Boolean(window.PianoStorage?.isOfflinePwa?.());
  if (OFFLINE_PWA && document.body) {
    document.body.classList.add("offline-pwa");
  }

  // ---- Topbar & Collapsible Drawers ----
  const toggleLibraryBtn = document.getElementById("toggle-library-btn");
  const toggleUploadBtn = document.getElementById("toggle-upload-btn");
  const importPackBtn = document.getElementById("import-pack-btn");
  const emptyImportPackBtn = document.getElementById("empty-import-pack-btn");
  const packFileInput = document.getElementById("pack-file-input");
  const pwaStorageUsage = document.getElementById("pwa-storage-usage");
  const pwaInstallBanner = document.getElementById("pwa-install-banner");
  const pwaInstallBannerClose = document.getElementById("pwa-install-banner-close");
  const queueBadge = document.getElementById("queue-badge");
  const hwBadge = document.getElementById("hw-badge");
  const refreshBtn = document.getElementById("refresh-btn");
  const openGuideBtn = document.getElementById("open-guide-btn");
  const drawerLibrary = document.getElementById("drawer-library");
  const drawerUpload = document.getElementById("drawer-upload");
  const drawerQueue = document.getElementById("drawer-queue");
  const drawers = { library: drawerLibrary, upload: drawerUpload, queue: drawerQueue };

  // ---- Upload / YouTube Form ----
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

  // ---- Queue & Library ----
  const jobsContainer = document.getElementById("jobs-container");
  const songStrip = document.getElementById("song-strip");
  const songCount = document.getElementById("song-count");
  const librarySearchInput = document.getElementById("library-search-input");
  const librarySelectAllBtn = document.getElementById("library-select-all-btn");
  const libraryQrShareBtn = document.getElementById("library-qr-share-btn");
  const librarySelCount = document.getElementById("library-sel-count");
  const renameModal = document.getElementById("rename-modal");
  const renameInput = document.getElementById("rename-input");
  const renameError = document.getElementById("rename-error");
  const renameCancelBtn = document.getElementById("rename-cancel-btn");
  const renameConfirmBtn = document.getElementById("rename-confirm-btn");

  // ---- LAN QR Share Modal & Topbar Pill ----
  const lanSharePill = document.getElementById("lan-share-pill");
  const lanShareModal = document.getElementById("lan-share-modal");
  const lanShareSummary = document.getElementById("lan-share-summary");
  const lanModalCloseBtn = document.getElementById("lan-modal-close-btn");
  const lanOptAccompNovice = document.getElementById("lan-opt-accomp-novice");
  const lanOptAccompBeginner = document.getElementById("lan-opt-accomp-beginner");
  const lanOptSolo = document.getElementById("lan-opt-solo");
  const lanOptSoloStandard = document.getElementById("lan-opt-solo-standard");
  const lanOptSoloConcert = document.getElementById("lan-opt-solo-concert");
  const lanOptWhiteKey = document.getElementById("lan-opt-white-key");
  const lanOptLyricsPdf = document.getElementById("lan-opt-lyrics-pdf");
  const lanRepackBtn = document.getElementById("lan-repack-btn");
  const lanIpSelect = document.getElementById("lan-ip-select");
  const lanNoIpHint = document.getElementById("lan-no-ip-hint");
  const lanQrBox = document.getElementById("lan-qr-box");
  const lanShareUrl = document.getElementById("lan-share-url");
  const lanCopyUrlBtn = document.getElementById("lan-copy-url-btn");
  const lanProgressText = document.getElementById("lan-progress-text");
  const lanErrorText = document.getElementById("lan-error-text");
  const lanLocalDlBtn = document.getElementById("lan-local-dl-btn");
  const lanStopShareBtn = document.getElementById("lan-stop-share-btn");

  // ---- Viewer Header, Download Menu & Verify Panel ----
  const songHeaderCard = document.getElementById("song-header-card");
  const toggleSongHeaderBtn = document.getElementById("toggle-song-header-btn");
  const collapseSongHeaderBtn = document.getElementById("collapse-song-header-btn");
  const topbarSongLabel = document.getElementById("topbar-song-label");
  const toggleSongHeaderArrow = document.getElementById("toggle-song-header-arrow");
  const viewerEmpty = document.getElementById("viewer-empty");
  const viewerBody = document.getElementById("viewer-body");
  const viewTitle = document.getElementById("view-title");
  const songMetaBrief = document.getElementById("song-meta-brief");
  const viewTabs = document.getElementById("view-tabs");
  const downloadMenuBtn = document.getElementById("download-menu-btn");
  const downloadMenu = document.getElementById("download-menu");
  const toggleVerifyBtn = document.getElementById("toggle-verify-btn");
  const verifyPanel = document.getElementById("verify-panel");
  const metaPills = document.getElementById("meta-pills");
  const audioPiano = document.getElementById("audio-piano");
  const audioPianoMissing = document.getElementById("audio-piano-missing");
  const audioCompare = document.getElementById("audio-compare");
  const audioCompareMissing = document.getElementById("audio-compare-missing");

  // ---- Variant Toolbar ----
  const variantToolbar = document.getElementById("variant-toolbar");
  const profilePills = document.getElementById("profile-pills");
  const fingeringCheck = document.getElementById("fingering-check");
  const variantStatus = document.getElementById("variant-status");

  // ---- Unified Transport Bar & Stem Mixer ----
  const btnPlay = document.getElementById("btn-play");
  const btnPause = document.getElementById("btn-pause");
  const btnStop = document.getElementById("btn-stop");
  const transportNow = document.getElementById("transport-now");
  const transportTotal = document.getElementById("transport-total");
  const transportSeek = document.getElementById("transport-seek");
  const speedSelect = document.getElementById("speed-select");
  const stemPresets = document.getElementById("stem-presets");
  const stemExtractBar = document.getElementById("stem-extract-bar");
  const extractStemsBtn = document.getElementById("extract-stems-btn");
  const stemExtractMsg = document.getElementById("stem-extract-msg");
  const toggleSlidersBtn = document.getElementById("toggle-sliders-btn");
  const stemSlidersPanel = document.getElementById("stem-sliders-panel");
  const stemStatus = document.getElementById("stem-status");
  const sliderVocals = document.getElementById("slider-vocals");
  const sliderPiano = document.getElementById("slider-piano");
  const sliderBand = document.getElementById("slider-band");
  const bandSliderRow = document.getElementById("band-slider-row");
  const valVocals = document.getElementById("val-vocals");
  const valPiano = document.getElementById("val-piano");
  const valBand = document.getElementById("val-band");

  // ---- Sheet Controls & Stage ----
  const layoutSheetBtn = document.getElementById("layout-sheet-btn");
  const layoutSplitBtn = document.getElementById("layout-split-btn");
  const layoutPianoBtn = document.getElementById("layout-piano-btn");
  const sheetModeGroup = document.getElementById("sheet-mode-group");
  const sheetThemeGroup = document.getElementById("sheet-theme-group");
  const modeOsmdBtn = document.getElementById("mode-osmd-btn");
  const modeJianpuBtn = document.getElementById("mode-jianpu-btn");
  const modePdfBtn = document.getElementById("mode-pdf-btn");
  const jianpuSystemSelect = document.getElementById("jianpu-system-select");
  const jianpuPrintBtn = document.getElementById("jianpu-print-btn");
  const displaySettingsBtn = document.getElementById("display-settings-btn");
  const displaySettingsPopover = document.getElementById("display-settings-popover");
  const headerMoreBtn = document.getElementById("header-more-btn");
  const headerMoreMenu = document.getElementById("header-more-menu");
  const zoomCtlWrap = document.getElementById("zoom-ctl-wrap");
  const sheetLightBtn = document.getElementById("sheet-light-btn");
  const sheetDarkBtn = document.getElementById("sheet-dark-btn");
  const osmdControls = document.getElementById("osmd-controls");
  const pdfControls = document.getElementById("pdf-controls");
  const pianoControls = document.getElementById("piano-controls");
  const pianoRangeSelect = document.getElementById("piano-range-select");
  const pianoBarLabelSelect = document.getElementById("piano-bar-label-select");
  const pianoLabelSelect = document.getElementById("piano-label-select");
  const pianoSolfegeSystemSelect = document.getElementById("piano-solfege-system-select");
  const pianoSolfegeKeyBadge = document.getElementById("piano-solfege-key-badge");
  const handLegendLh = document.getElementById("hand-legend-lh");
  const handLegendRh = document.getElementById("hand-legend-rh");
  const practiceHandGroup = document.getElementById("practice-hand-group");
  const standFocusHandBtn = document.getElementById("stand-focus-hand-btn");
  const stageWorkspace = document.getElementById("stage-workspace");
  const stageSplitter = document.getElementById("stage-splitter");
  const pianoRollCanvas = document.getElementById("piano-roll-canvas");
  const osmdWrap = document.getElementById("osmd-wrap");
  const osmdStageInner = document.getElementById("osmd-stage-inner");
  const osmdStatus = document.getElementById("osmd-status");
  const osmdContainer = document.getElementById("osmd-container");
  const jianpuContainer = document.getElementById("jianpu-container");
  const pdfWrap = document.getElementById("pdf-wrap");
  const pdfFrame = document.getElementById("pdf-frame");
  const pdfLabel = document.getElementById("pdf-label");
  const pdfOpenLink = document.getElementById("pdf-open-link");
  const syncStatus = document.getElementById("sync-status");
  const autoScrollCheck = document.getElementById("auto-scroll-check");
  const zoomSlider = document.getElementById("zoom-slider");
  const zoomVal = document.getElementById("zoom-val");

  // ---- Delete Confirmation Modal ----
  const deleteModal = document.getElementById("delete-modal");
  const delSongName = document.getElementById("del-song-name");
  const delCancelBtn = document.getElementById("del-cancel-btn");
  const delConfirmBtn = document.getElementById("del-confirm-btn");

  // ---- App State ----
  let pickedFiles = [];
  let songs = [];
  let activeSongId = null;
  let activeSongObj = null;
  let activeViewKey = null; // "a_piano" | "variant_solo" | "b_piano" | "b_leadsheet"
  let activeProfile = "original";
  let activeKeyMode = "original";
  let activeFingering = false;
  let variantBusy = false;
  let pendingVariantRefresh = false;
  let previewMode = "osmd"; // "osmd" | "jianpu" | "pdf"
  let jianpuSystem = "movable"; // "movable" | "fixed"
  let sheetTheme = "light"; // "light" | "dark"
  let stageLayout = "split"; // "sheet" | "split" | "piano"
  let pianoRangeMode = "auto"; // "auto" | "88"
  let pianoBarLabelMode = "solfege"; // "solfege" | "note" | "fingering" | "none"
  let pianoLabelMode = "solfege"; // "solfege" | "note" | "none"
  let pianoSolfegeSystem = "fixed"; // "fixed" | "movable"
  let handPracticeMode = "both"; // "both" | "lh" | "rh" (reset to "both" on reload/song switch)
  let tempoWarningShownXmlKey = "";
  let lastRenderedKeyBadge = "";
  let songHeaderCollapsed = false;
  let zoomPct = 95;
  let splitTopPct = 50;
  let autoScrollEnabled = true;
  let preferredTransportSource = "stems"; // "stems" | "piano"
  let savedStemGains = { v: 100, p: 0, b: 100 };
  let songPrefsMap = {};
  let preferredViewKey = null;
  let hydratedSongId = null;
  try {
    const savedTheme = localStorage.getItem("pianosheet_sheet_theme");
    if (savedTheme === "dark" || savedTheme === "light") sheetTheme = savedTheme;
    const savedLayout = localStorage.getItem("pianosheet_stage_layout");
    if (savedLayout === "sheet" || savedLayout === "split" || savedLayout === "piano") stageLayout = savedLayout;
    const savedRange = localStorage.getItem("pianosheet_piano_range");
    if (savedRange === "auto" || savedRange === "88") pianoRangeMode = savedRange;
    const savedBarLabel = localStorage.getItem("pianosheet_piano_bar_label");
    if (["solfege", "note", "fingering", "none"].includes(savedBarLabel)) pianoBarLabelMode = savedBarLabel;
    const savedLabel = localStorage.getItem("pianosheet_piano_label");
    if (savedLabel === "solfege" || savedLabel === "note" || savedLabel === "none") pianoLabelMode = savedLabel;
    const savedSolfegeSys = localStorage.getItem("pianosheet_solfege_system");
    if (savedSolfegeSys === "fixed" || savedSolfegeSys === "movable") pianoSolfegeSystem = savedSolfegeSys;
    const savedPreviewMode = localStorage.getItem("pianosheet_preview_mode");
    if (savedPreviewMode === "osmd" || savedPreviewMode === "jianpu") previewMode = savedPreviewMode;
    const savedJianpuSys = localStorage.getItem("pianosheet_jianpu_system");
    if (savedJianpuSys === "fixed" || savedJianpuSys === "movable") jianpuSystem = savedJianpuSys;
    songHeaderCollapsed = localStorage.getItem("pianosheet_header_collapsed") === "1";
    const savedSongId = localStorage.getItem("pianosheet_last_song_id");
    if (savedSongId) activeSongId = savedSongId;
    const savedZoom = Number(localStorage.getItem("pianosheet_zoom"));
    if (Number.isFinite(savedZoom) && savedZoom >= 65 && savedZoom <= 130) {
      zoomPct = Math.round(savedZoom);
    }
    const savedSplit = Number(localStorage.getItem("pianosheet_split_top"));
    if (Number.isFinite(savedSplit) && savedSplit >= 22 && savedSplit <= 78) {
      splitTopPct = savedSplit;
    }
    const savedAutoScroll = localStorage.getItem("pianosheet_auto_scroll");
    if (savedAutoScroll === "0" || savedAutoScroll === "1") {
      autoScrollEnabled = savedAutoScroll === "1";
    }
    const rawTransport = localStorage.getItem("pianosheet_transport_prefs");
    if (rawTransport) {
      try {
        const tp = JSON.parse(rawTransport);
        if (tp && typeof tp === "object") {
          if (tp.source === "stems" || tp.source === "piano") preferredTransportSource = tp.source;
          const clampGain = (val, fb) => {
            const n = Number(val);
            return Number.isFinite(n) ? Math.max(0, Math.min(100, Math.round(n))) : fb;
          };
          savedStemGains = {
            v: clampGain(tp.v, savedStemGains.v),
            p: clampGain(tp.p, savedStemGains.p),
            b: clampGain(tp.b, savedStemGains.b),
          };
        }
      } catch {
        /* ignore invalid transport prefs */
      }
    }
    const rawSongPrefs = localStorage.getItem("pianosheet_song_prefs");
    if (rawSongPrefs) {
      try {
        const sp = JSON.parse(rawSongPrefs);
        if (sp && typeof sp === "object" && !Array.isArray(sp)) songPrefsMap = sp;
      } catch {
        /* ignore invalid song prefs */
      }
    }
    const savedViewKey = localStorage.getItem("pianosheet_last_view_key");
    if (["a_piano", "variant_solo", "b_piano", "b_leadsheet"].includes(savedViewKey)) {
      preferredViewKey = savedViewKey;
    }
  } catch {
    /* ignore storage errors */
  }
  const pianoRoll =
    typeof window !== "undefined" && window.PianoRollEngine && pianoRollCanvas
      ? new window.PianoRollEngine.PianoRollView(pianoRollCanvas, {
          rangeMode: pianoRangeMode,
          barLabelMode: pianoBarLabelMode,
          keyLabelMode: pianoLabelMode,
          solfegeSystem: pianoSolfegeSystem,
        })
      : null;
  const pianoSampler =
    typeof window !== "undefined" && window.PianoSampler && typeof window.PianoSampler.createSamplerPlayer === "function"
      ? window.PianoSampler.createSamplerPlayer()
      : null;
  if (pianoRangeSelect) pianoRangeSelect.value = pianoRangeMode;
  if (pianoBarLabelSelect) pianoBarLabelSelect.value = pianoBarLabelMode;
  if (pianoLabelSelect) pianoLabelSelect.value = pianoLabelMode;
  if (pianoSolfegeSystemSelect) pianoSolfegeSystemSelect.value = pianoSolfegeSystem;
  if (jianpuSystemSelect) jianpuSystemSelect.value = jianpuSystem;
  const jianpuView =
    typeof window !== "undefined" && window.JianpuRenderer && jianpuContainer
      ? new window.JianpuRenderer.JianpuView(jianpuContainer, {
          system: jianpuSystem,
          zoom: zoomPct / 100,
        })
      : null;
  if (zoomSlider) zoomSlider.value = String(zoomPct);
  if (zoomVal) zoomVal.textContent = `${zoomPct}%`;
  if (autoScrollCheck) autoScrollCheck.checked = autoScrollEnabled;
  if (stageWorkspace) stageWorkspace.style.setProperty("--split-top", `${splitTopPct.toFixed(1)}%`);
  if (sliderVocals) sliderVocals.value = String(savedStemGains.v);
  if (sliderPiano) sliderPiano.value = String(savedStemGains.p);
  if (sliderBand) sliderBand.value = String(savedStemGains.b);
  let pendingOsmdXml = null;
  let currentXmlText = "";
  let osmdRenderedKey = "";
  let jianpuRenderedKey = "";
  let practiceNotifiedXmlKey = "";
  let jianpuLastWidth = 0;
  let pendingSwitchResume = null; // { songId, wn, wasPlaying, source }
  let pendingDeleteId = null;
  let prevDoneCount = 0;
  let pollTimer = null;

  // ---- OSMD State ----
  let osmd = null;
  let currentXmlKey = "";
  let renderToken = 0;
  let cursorTimeline = [];
  let currentStep = -1;
  let activeHighlightEls = [];
  let currentSyncMap = null;
  let rafId = null;
  let lastLyricsSongId = null;

  // ---- Unified Transport & Web Audio 3-Stem State ----
  let transportSource = "piano"; // "stems" | "piano"
  let activeAudioMode = "piano"; // "piano" | "compare" | "stems"
  let audioCtx = null;
  const stemBufferCache = {}; // `${songId}::${cacheKey}` -> { vocals, piano, band, blobUrls, ownedBlobUrls, media, duration }
  let activeTransposeSemitones = 0;
  let activeStemCacheKey = "orig";
  const stemShiftInFlight = new Set(); // `${songId}::${semitones}`
  let samplerOffsetSec = 0;
  let samplerSeq = 0;
  let stemCacheGen = 0;
  let stemSources = null;
  let stemGains = null;
  let stemMediaActive = null; // { vocals?, piano?, band? } -> { el, src, gain } when speed !== 1.0
  let stemMasterEl = null; // master <audio> element for clock & drift guard
  let stemStartSeq = 0; // guards against async start races
  let stemPlaying = false;
  let stemLoading = false;
  let stemStartCtxTime = 0;
  let stemOffsetSec = 0;
  let stemRate = 1.0;
  let stemDurationSec = 0;
  const wakeLock = window.PianoStorage?.createWakeLockController
    ? window.PianoStorage.createWakeLockController(navigator)
    : null;
  let stemMediaFallback = false;
  let stemMediaToastShown = false;
  let stemFallbackTimer = null;
  const pianoWa = {
    buffer: null,
    bufferUrl: "",
    source: null,
    playing: false,
    offsetSec: 0,
    startCtxTime: 0,
    rate: 1.0,
    duration: 0,
    seq: 0,
    fallbackTimer: null,
    useFallback: false,
  };

  function acquireWakeLock() {
    return wakeLock ? wakeLock.acquire() : Promise.resolve(false);
  }
  function releaseWakeLock() {
    return wakeLock ? wakeLock.release() : Promise.resolve(false);
  }
  function unlockAudioContextSync() {
    try {
      if ("audioSession" in navigator && navigator.audioSession) {
        navigator.audioSession.type = "playback";
      }
    } catch {
      /* ignore */
    }
    if (!audioCtx) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (Ctx) audioCtx = new Ctx();
    }
    if (audioCtx && audioCtx.state !== "running") {
      try {
        audioCtx.resume();
      } catch {
        /* ignore */
      }
    }
    if (audioCtx) {
      try {
        const silentBuf = audioCtx.createBuffer(1, 1, 22050);
        const src = audioCtx.createBufferSource();
        src.buffer = silentBuf;
        src.connect(audioCtx.destination);
        src.start(0);
      } catch {
        /* ignore */
      }
    }
    return audioCtx;
  }
  function checkShouldFallbackStemMedia(opts) {
    if (window.PianoStorage && typeof window.PianoStorage.shouldFallbackStemMedia === "function") {
      return window.PianoStorage.shouldFallbackStemMedia(opts);
    }
    if (opts?.playRejected) return true;
    const minAdv = opts?.minAdvanceSec ?? 0.02;
    return (opts?.currentTimeAfterDelay ?? 0) - (opts?.startTime ?? 0) < minAdv;
  }
  function showStemMediaFallbackToastOnce() {
    if (stemMediaToastShown) return;
    stemMediaToastShown = true;
    window.LyricsUI?.showToast?.("已切換相容變速模式（音高可能略微變化）", "info", 5000);
  }

  // ---- Helpers ----
  function fmtSec(sec) {
    const s = Math.max(0, Math.floor(sec || 0));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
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
  function makeVariantKey(profile, keyMode, fingering) {
    return `${profile}__${keyMode}__${fingering ? "f1" : "f0"}`;
  }
  function getActiveSong() {
    if (OFFLINE_PWA && activeSongObj && activeSongObj.song_id === activeSongId) {
      return activeSongObj;
    }
    return songs.find((s) => s.song_id === activeSongId) || null;
  }
  function disposeStemBufferCache(songId) {
    stemCacheGen += 1;
    if (!songId) return;
    if (songId === activeSongId) {
      clearPianoWaCache();
    }
    const prefix = `${songId}::`;
    for (const k of Object.keys(stemBufferCache)) {
      if (k !== songId && !k.startsWith(prefix)) continue;
      const cached = stemBufferCache[k];
      if (!cached) {
        delete stemBufferCache[k];
        continue;
      }
      if (cached.media) {
        for (const n of Object.values(cached.media)) {
          try { n.el.pause(); } catch { /* ignore */ }
          try { n.src.disconnect(); } catch { /* ignore */ }
          try { n.gain.disconnect(); } catch { /* ignore */ }
        }
      }
      if (cached.ownedBlobUrls !== false && cached.blobUrls) {
        for (const u of Object.values(cached.blobUrls)) {
          try { URL.revokeObjectURL(u); } catch { /* ignore */ }
        }
      }
      delete stemBufferCache[k];
    }
  }
  function resolveActiveStemsEntry(song, transposeSemitones = 0) {
    const semi = Number(transposeSemitones) || 0;
    if (!song?.stems?.urls) {
      return { cacheKey: "none", entry: null, shiftSemitones: semi, pendingShift: false };
    }
    if (semi === 0) {
      return { cacheKey: "orig", entry: song.stems, shiftSemitones: 0, pendingShift: false };
    }
    const shiftedEntry = song.stems.shifted?.[String(semi)] || null;
    if (shiftedEntry?.urls?.vocals && shiftedEntry?.urls?.piano) {
      return {
        cacheKey: `shift_${semi}`,
        entry: shiftedEntry,
        shiftSemitones: semi,
        pendingShift: false,
      };
    }
    return {
      cacheKey: `shift_${semi}`,
      entry: null,
      shiftSemitones: semi,
      pendingShift: true,
    };
  }
  function resolveScoreMusicXmlUrl(baseUrl, lyricsUrl, withLyrics, lyricsRev = null) {
    if (window.PianoStorage && typeof window.PianoStorage.resolveMusicXmlUrl === "function") {
      return window.PianoStorage.resolveMusicXmlUrl(baseUrl, lyricsUrl, withLyrics, lyricsRev);
    }
    if (!withLyrics) return baseUrl || null;
    if (lyricsUrl) return lyricsUrl;
    if (baseUrl && baseUrl.startsWith("blob:")) return baseUrl;
    if (!baseUrl) return null;
    const sep = baseUrl.includes("?") ? "&" : "?";
    return `${baseUrl}${sep}lyrics=1${lyricsRev != null && lyricsRev !== "" ? `&lrev=${encodeURIComponent(String(lyricsRev))}` : ""}`;
  }
  function resolveScorePdfUrl(baseUrl, lyricsUrl, withLyrics) {
    if (window.PianoStorage && typeof window.PianoStorage.resolvePdfUrl === "function") {
      return window.PianoStorage.resolvePdfUrl(baseUrl, lyricsUrl, withLyrics);
    }
    return withLyrics && lyricsUrl ? lyricsUrl : (baseUrl || null);
  }
  async function updatePwaStorageUsage() {
    if (!OFFLINE_PWA || !pwaStorageUsage || !window.PianoStorage?.getStorageUsage) return;
    const est = await window.PianoStorage.getStorageUsage();
    if (!est) {
      pwaStorageUsage.classList.add("hidden");
      return;
    }
    const usedMb = (est.usedBytes / (1024 * 1024)).toFixed(1);
    const quotaMb = est.quotaBytes > 0 ? (est.quotaBytes / (1024 * 1024)).toFixed(0) : null;
    pwaStorageUsage.textContent = quotaMb ? `離線空間 ${usedMb} / ${quotaMb} MB` : `離線空間 ${usedMb} MB`;
    pwaStorageUsage.classList.remove("hidden");
  }
  function persistLastSongId(songId) {
    try {
      if (songId) localStorage.setItem("pianosheet_last_song_id", songId);
      else localStorage.removeItem("pianosheet_last_song_id");
    } catch {
      /* ignore */
    }
  }
  function persistTransportPrefs() {
    savedStemGains = {
      v: Number(sliderVocals?.value ?? savedStemGains.v),
      p: Number(sliderPiano?.value ?? savedStemGains.p),
      b: Number(sliderBand?.value ?? savedStemGains.b),
    };
    try {
      localStorage.setItem(
        "pianosheet_transport_prefs",
        JSON.stringify({ source: preferredTransportSource, ...savedStemGains })
      );
    } catch {
      /* ignore */
    }
  }
  function persistSongPrefs(songId) {
    if (!songId) return;
    songPrefsMap[songId] = {
      viewKey: activeViewKey,
      profile: activeProfile,
      keyMode: activeKeyMode,
      fingering: Boolean(activeFingering),
    };
    if (["a_piano", "variant_solo", "b_piano", "b_leadsheet"].includes(activeViewKey)) {
      preferredViewKey = activeViewKey;
    }
    try {
      localStorage.setItem("pianosheet_song_prefs", JSON.stringify(songPrefsMap));
      if (preferredViewKey) localStorage.setItem("pianosheet_last_view_key", preferredViewKey);
    } catch {
      /* ignore */
    }
  }
  function removeSongPrefs(songId) {
    if (!songId || !(songId in songPrefsMap)) return;
    delete songPrefsMap[songId];
    try {
      localStorage.setItem("pianosheet_song_prefs", JSON.stringify(songPrefsMap));
    } catch {
      /* ignore */
    }
  }
  function isSoloProfile(p) {
    return typeof p === "string" && p.startsWith("solo_");
  }

  function hydrateSongPrefs(song) {
    pendingSwitchResume = null;
    practiceCtrl?.onScoreReset?.();
    hydratedSongId = song ? song.song_id : null;
    activeProfile = "original";
    activeKeyMode = "original";
    activeFingering = false;
    activeViewKey = null;
    if (!song) return;

    const validProfiles = new Set(["original", "accomp_novice", "accomp_beginner", "solo_novice", "solo_standard", "solo_concert"]);
    const validViewKeys = new Set(["a_piano", "variant_solo", "b_piano", "b_leadsheet"]);
    const saved = songPrefsMap[song.song_id];
    let restoredExistingVariant = false;
    const savedProfile = saved?.profile === "solo_beginner" ? "solo_novice" : saved?.profile;
    if (saved && typeof saved === "object" && validProfiles.has(savedProfile)) {
      const km = saved.keyMode === "c_am" ? "c_am" : "original";
      const fg = Boolean(saved.fingering);
      const vkey = makeVariantKey(savedProfile, km, fg);
      if (vkey === "original__original__f0" || Boolean(song.variants?.[vkey])) {
        activeProfile = savedProfile;
        activeKeyMode = km;
        activeFingering = fg;
        restoredExistingVariant = vkey !== "original__original__f0";
      }
    }
    const candidateView = saved?.viewKey || preferredViewKey;
    if (
      restoredExistingVariant &&
      isSoloProfile(activeProfile) &&
      (!saved?.viewKey || saved.viewKey === "a_piano" || saved.viewKey === "variant_solo")
    ) {
      activeViewKey = "variant_solo";
    } else if (validViewKeys.has(candidateView)) {
      if (candidateView === "variant_solo" && !restoredExistingVariant) {
        activeViewKey = song.track_a ? "a_piano" : "b_piano";
      } else {
        activeViewKey = candidateView;
      }
    }
  }
  function getSpeed() {
    return Math.max(0.5, Math.min(1.5, Number(speedSelect?.value || 1.0)));
  }

  // ---- Drawers ----
  function closeDrawers() {
    Object.values(drawers).forEach((d) => d && d.classList.add("hidden"));
  }
  function toggleDrawer(name) {
    const target = drawers[name];
    if (!target) return;
    const willOpen = target.classList.contains("hidden");
    closeDrawers();
    if (willOpen) target.classList.remove("hidden");
  }
  toggleLibraryBtn?.addEventListener("click", () => toggleDrawer("library"));
  toggleUploadBtn?.addEventListener("click", () => toggleDrawer("upload"));
  queueBadge?.addEventListener("click", () => toggleDrawer("queue"));
  document.querySelectorAll("[data-close-drawers]").forEach((b) => b.addEventListener("click", closeDrawers));

  // Download dropdown & Verify & Sliders toggles
  downloadMenuBtn?.addEventListener("click", (e) => {
    e.stopPropagation();
    downloadMenu?.classList.toggle("hidden");
  });
  document.addEventListener("click", (e) => {
    if (downloadMenu && !downloadMenu.contains(e.target) && e.target !== downloadMenuBtn) {
      downloadMenu.classList.add("hidden");
    }
  });
  toggleVerifyBtn?.addEventListener("click", () => {
    verifyPanel?.classList.toggle("hidden");
    requestAnimationFrame(() => pianoRoll?.resize());
  });
  toggleSlidersBtn?.addEventListener("click", () => {
    stemSlidersPanel?.classList.toggle("hidden");
    requestAnimationFrame(() => pianoRoll?.resize());
  });

  // ---- Collapsible Song Header Card ----
  function applySongHeaderCollapsed(collapsed, { persist = true } = {}) {
    songHeaderCollapsed = Boolean(collapsed);
    songHeaderCard?.classList.toggle("hidden", songHeaderCollapsed);
    if (songHeaderCollapsed) downloadMenu?.classList.add("hidden");
    if (toggleSongHeaderBtn) {
      toggleSongHeaderBtn.classList.toggle("is-collapsed", songHeaderCollapsed);
      toggleSongHeaderBtn.setAttribute("aria-expanded", songHeaderCollapsed ? "false" : "true");
      toggleSongHeaderBtn.title = songHeaderCollapsed ? "展開曲目標題與難度列" : "收折曲目標題與難度列";
    }
    if (toggleSongHeaderArrow) {
      toggleSongHeaderArrow.textContent = songHeaderCollapsed ? "▾" : "▴";
    }
    if (topbarSongLabel) {
      const title = getActiveSong()?.title;
      topbarSongLabel.textContent = songHeaderCollapsed && title ? title : "曲目設定";
    }
    if (persist) {
      try {
        localStorage.setItem("pianosheet_header_collapsed", songHeaderCollapsed ? "1" : "0");
      } catch {
        /* ignore */
      }
    }
    requestAnimationFrame(() => pianoRoll?.resize());
  }
  toggleSongHeaderBtn?.addEventListener("click", () => applySongHeaderCollapsed(!songHeaderCollapsed));
  collapseSongHeaderBtn?.addEventListener("click", () => applySongHeaderCollapsed(true));

  // ---- Sheet Theme Toggle (Light / Dark) ----
  function applySheetTheme(mode) {
    sheetTheme = mode === "dark" ? "dark" : "light";
    osmdWrap.classList.toggle("sheet-light", sheetTheme === "light");
    osmdWrap.classList.toggle("sheet-dark", sheetTheme === "dark");
    sheetLightBtn?.classList.toggle("active", sheetTheme === "light");
    sheetDarkBtn?.classList.toggle("active", sheetTheme === "dark");
    try {
      localStorage.setItem("pianosheet_sheet_theme", sheetTheme);
    } catch {
      /* ignore */
    }
  }
  sheetLightBtn?.addEventListener("click", () => applySheetTheme("light"));
  sheetDarkBtn?.addEventListener("click", () => applySheetTheme("dark"));
  applySheetTheme(sheetTheme);
  applySongHeaderCollapsed(songHeaderCollapsed, { persist: false });

  // ---- Upload / YouTube Form ----
  function renderPickedFiles() {
    selectedFilesEl.innerHTML = pickedFiles
      .map((f) => `<li><span>${escapeHtml(f.name)}</span><span class="muted">${fmtSize(f.size)}</span></li>`)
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
    if (OFFLINE_PWA) return;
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
        closeDrawers();
        drawerQueue?.classList.remove("hidden");
        await pollJobs();
      }
    } catch (err) {
      showError(`連線失敗：${err.message}`);
    } finally {
      submitBtn.disabled = false;
    }
  });

  // ---- Queue Polling ----
  function statusLabel(st) {
    if (st === "queued") return "⏳ 排隊中";
    if (st === "running") return "⚙ 轉換中";
    if (st === "done") return "✅ 完成";
    return "❌ 失敗";
  }
  function renderJobs(data) {
    const busy = Boolean(data.busy);
    const activeCount = (data.jobs || []).filter((j) => j.status === "queued" || j.status === "running").length;
    queueBadge.textContent = busy ? `佇列：處理中 (${activeCount}) ▾` : "佇列：閒置 ▾";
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
    if (OFFLINE_PWA) return;
    try {
      const resp = await fetch("/api/jobs");
      if (!resp.ok) return;
      const data = await resp.json();
      renderJobs(data);
      window.LyricsUI?.syncJobsSnapshot?.(data.jobs || []);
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

  // ---- Library & Safe Song Deletion ----
  async function activateSongForPlayback(rawSong) {
    if (!rawSong) {
      activeSongObj = null;
      if (OFFLINE_PWA) window.PianoStorage?.revokeActiveSongAssets?.();
      return null;
    }
    if (!OFFLINE_PWA || !window.PianoStorage?.activateSongAssets) {
      activeSongObj = rawSong;
      return rawSong;
    }
    const activated = await window.PianoStorage.activateSongAssets(rawSong);
    if (activated && rawSong.song_id === activeSongId) {
      activeSongObj = activated;
    }
    return activated;
  }

  async function loadSongs() {
    try {
      const prevSongId = activeSongId;
      if (window.PianoStorage && typeof window.PianoStorage.listSongs === "function") {
        songs = await window.PianoStorage.listSongs();
      } else {
        const resp = await fetch("/api/songs");
        if (!resp.ok) return;
        const data = await resp.json();
        songs = data.songs || [];
      }
      songCount.textContent = String(songs.length);
      if (!songs.length) {
        stopAllPlayback(true);
        handPracticeMode = "both";
        tempoWarningShownXmlKey = "";
        activeSongId = null;
        activeSongObj = null;
        hydratedSongId = null;
        persistLastSongId(null);
        if (OFFLINE_PWA) {
          disposeStemBufferCache(prevSongId);
          window.PianoStorage?.revokeActiveSongAssets?.();
        } else {
          drawerUpload?.classList.remove("hidden");
        }
      } else {
        if (!songs.some((s) => s.song_id === activeSongId)) {
          stopAllPlayback(true);
          handPracticeMode = "both";
          tempoWarningShownXmlKey = "";
          if (prevSongId && prevSongId !== songs[0].song_id) {
            disposeStemBufferCache(prevSongId);
          }
          activeSongId = songs[0].song_id;
          persistLastSongId(activeSongId);
        } else if (prevSongId && prevSongId !== activeSongId) {
          stopAllPlayback(true);
          handPracticeMode = "both";
          tempoWarningShownXmlKey = "";
        }
        const rawActive = songs.find((s) => s.song_id === activeSongId) || null;
        if (OFFLINE_PWA) {
          stopAllPlayback(false);
          disposeStemBufferCache(activeSongId);
          await activateSongForPlayback(rawActive);
        } else {
          activeSongObj = rawActive;
        }
        if (activeSongId !== hydratedSongId) {
          hydrateSongPrefs(getActiveSong());
        }
      }
      await updatePwaStorageUsage();
      renderSongStrip();
      renderViewer();
    } catch {
      songStrip.innerHTML = `<div class="empty-hint">讀取成品庫失敗</div>`;
    }
  }

  let libraryQuery = "";
  const selectedSongIds = new Set();
  let pendingRenameId = null;

  function getFilteredSongs() {
    const q = libraryQuery.trim().toLowerCase();
    if (!q) return songs;
    return songs.filter((s) => {
      const hay = [
        s.title,
        s.song_id,
        s.track_b?.key,
        s.track_a?.key,
        s.track_b?.bpm != null ? String(s.track_b.bpm) : "",
        s.track_a?.bpm != null ? String(s.track_a.bpm) : "",
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return hay.includes(q);
    });
  }

  function updateLibrarySelectionUi() {
    const validIds = new Set(songs.map((s) => s.song_id));
    for (const id of Array.from(selectedSongIds)) {
      if (!validIds.has(id)) selectedSongIds.delete(id);
    }
    const filtered = getFilteredSongs();
    const allFilteredSelected =
      filtered.length > 0 && filtered.every((s) => selectedSongIds.has(s.song_id));
    if (librarySelectAllBtn) {
      librarySelectAllBtn.textContent = allFilteredSelected ? "☐ 取消全選" : "☑ 全選";
      librarySelectAllBtn.disabled = filtered.length === 0;
    }
    if (librarySelCount) {
      librarySelCount.textContent = String(selectedSongIds.size);
    }
    if (libraryQrShareBtn) {
      libraryQrShareBtn.disabled = selectedSongIds.size === 0;
    }
  }

  function getSelectedSongIdsForShare() {
    return songs.filter((s) => selectedSongIds.has(s.song_id)).map((s) => s.song_id);
  }

  librarySearchInput?.addEventListener("input", () => {
    libraryQuery = librarySearchInput.value || "";
    renderSongStrip();
  });

  librarySelectAllBtn?.addEventListener("click", () => {
    const filtered = getFilteredSongs();
    const allSelected = filtered.length > 0 && filtered.every((s) => selectedSongIds.has(s.song_id));
    for (const s of filtered) {
      if (allSelected) selectedSongIds.delete(s.song_id);
      else selectedSongIds.add(s.song_id);
    }
    renderSongStrip();
  });

  function closeRenameModal() {
    pendingRenameId = null;
    renameModal?.classList.add("hidden");
    if (renameError) {
      renameError.textContent = "";
      renameError.classList.add("hidden");
    }
  }

  function openRenameModal(song) {
    if (!song || OFFLINE_PWA) return;
    pendingRenameId = song.song_id;
    if (renameInput) {
      renameInput.value = song.title || "";
    }
    if (renameError) {
      renameError.textContent = "";
      renameError.classList.add("hidden");
    }
    renameModal?.classList.remove("hidden");
    setTimeout(() => {
      renameInput?.focus();
      renameInput?.select();
    }, 0);
  }

  async function submitRenameModal() {
    if (!pendingRenameId || !renameInput) return;
    const idToRename = pendingRenameId;
    const newTitle = renameInput.value.trim();
    if (!newTitle) {
      if (renameError) {
        renameError.textContent = "歌名不可為空白";
        renameError.classList.remove("hidden");
      }
      return;
    }
    if (renameConfirmBtn) renameConfirmBtn.disabled = true;
    try {
      const resp = await fetch(`/api/songs/${encodeURIComponent(idToRename)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: newTitle }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        if (renameError) {
          renameError.textContent = data.error || `改名失敗 (HTTP ${resp.status})`;
          renameError.classList.remove("hidden");
        }
        return;
      }
      closeRenameModal();
      if (idToRename === activeSongId) {
        if (viewTitle) viewTitle.textContent = data.title || newTitle;
        currentXmlKey = "";
      }
      await loadSongs();
    } catch (err) {
      if (renameError) {
        renameError.textContent = `改名失敗：${err.message}`;
        renameError.classList.remove("hidden");
      }
    } finally {
      if (renameConfirmBtn) renameConfirmBtn.disabled = false;
    }
  }

  renameCancelBtn?.addEventListener("click", closeRenameModal);
  renameConfirmBtn?.addEventListener("click", submitRenameModal);
  renameInput?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      submitRenameModal();
    } else if (e.key === "Escape") {
      e.preventDefault();
      closeRenameModal();
    }
  });

  function renderSongStrip() {
    updateLibrarySelectionUi();
    if (!songs.length) {
      songStrip.innerHTML = `<div class="empty-hint">尚無已轉完的曲目</div>`;
      return;
    }
    const filtered = getFilteredSongs();
    if (!filtered.length) {
      songStrip.innerHTML = `<div class="empty-hint">找不到符合「${escapeHtml(libraryQuery.trim())}」的曲目</div>`;
      return;
    }
    songStrip.innerHTML = filtered
      .map((s) => {
        const active = s.song_id === activeSongId ? "active" : "";
        const checked = selectedSongIds.has(s.song_id) ? "checked" : "";
        const primaryInfo = s.track_b || s.track_a || null;
        const metaParts = [];
        if (primaryInfo?.key) metaParts.push(primaryInfo.key);
        if (primaryInfo?.meter) metaParts.push(primaryInfo.meter);
        if (primaryInfo?.bpm != null && primaryInfo.bpm !== "") metaParts.push(`♩=${primaryInfo.bpm}`);
        const metaLine = metaParts.length
          ? `<div class="chip-meta">${escapeHtml(metaParts.join(" · "))}</div>`
          : "";
        const tags = [
          s.track_a ? `<span class="tag tag-a">Track A</span>` : "",
          s.track_b ? `<span class="tag tag-b">Track B</span>` : "",
          s.stems ? `<span class="tag tag-s">3軌分軌</span>` : "",
          s.has_lyrics ? `<span class="tag tag-l">歌詞 v${escapeHtml(s.lyrics_revision || 1)}</span>` : "",
        ].join("");
        return `
          <div class="song-card ${active}">
            <input type="checkbox" class="song-sel-check server-only" data-sel-id="${escapeHtml(s.song_id)}" ${checked} aria-label="選取 ${escapeHtml(s.title)}" />
            <button type="button" class="song-card-main" data-id="${escapeHtml(s.song_id)}">
              <div class="chip-title">${escapeHtml(s.title)}</div>
              ${metaLine}
              <div class="chip-tags">${tags}</div>
            </button>
            <div class="song-card-actions">
              <button type="button" class="rename-song-btn server-only" data-rename-id="${escapeHtml(s.song_id)}" title="編輯歌名">✏️</button>
              <button type="button" class="del-song-btn" data-del-id="${escapeHtml(s.song_id)}" title="刪除此歌曲">🗑</button>
            </div>
          </div>`;
      })
      .join("");

    songStrip.querySelectorAll(".song-sel-check").forEach((chk) => {
      chk.addEventListener("click", (e) => e.stopPropagation());
      chk.addEventListener("change", (e) => {
        e.stopPropagation();
        const sid = chk.dataset.selId;
        if (!sid) return;
        if (chk.checked) selectedSongIds.add(sid);
        else selectedSongIds.delete(sid);
        updateLibrarySelectionUi();
      });
    });

    songStrip.querySelectorAll(".song-card-main").forEach((btn) => {
      btn.addEventListener("click", async () => {
        stopAllPlayback(true);
        const prevSongId = activeSongId;
        if (prevSongId) disposeStemBufferCache(prevSongId);
        activeSongId = btn.dataset.id;
        persistLastSongId(activeSongId);
        const rawPicked = songs.find((s) => s.song_id === activeSongId) || null;
        const picked = OFFLINE_PWA ? await activateSongForPlayback(rawPicked) : rawPicked;
        if (!OFFLINE_PWA) activeSongObj = picked;
        handPracticeMode = "both";
        tempoWarningShownXmlKey = "";
        hydrateSongPrefs(picked);
        transportSource = preferredTransportSource === "stems" && picked?.stems ? "stems" : "piano";
        if (stemExtractMsg) stemExtractMsg.classList.add("hidden");
        closeDrawers();
        renderSongStrip();
        renderViewer();
      });
    });

    songStrip.querySelectorAll(".rename-song-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const s = songs.find((x) => x.song_id === btn.dataset.renameId);
        if (s) openRenameModal(s);
      });
    });

    songStrip.querySelectorAll(".del-song-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const s = songs.find((x) => x.song_id === btn.dataset.delId);
        if (!s) return;
        pendingDeleteId = s.song_id;
        delSongName.textContent = s.title;
        deleteModal?.classList.remove("hidden");
      });
    });
  }

  delCancelBtn?.addEventListener("click", () => {
    pendingDeleteId = null;
    deleteModal?.classList.add("hidden");
  });
  delConfirmBtn?.addEventListener("click", async () => {
    if (!pendingDeleteId) return;
    const idToDelete = pendingDeleteId;
    delConfirmBtn.disabled = true;
    try {
      if (activeSongId === idToDelete) {
        stopAllPlayback(true);
        hydratedSongId = null;
      }
      disposeStemBufferCache(idToDelete);
      if (window.PianoStorage && typeof window.PianoStorage.deleteSong === "function") {
        await window.PianoStorage.deleteSong(idToDelete);
      } else {
        const resp = await fetch(`/api/songs/${encodeURIComponent(idToDelete)}`, { method: "DELETE" });
        const data = await resp.json();
        if (!resp.ok) {
          alert(data.error || `刪除失敗 (HTTP ${resp.status})`);
          return;
        }
      }
      removeSongPrefs(idToDelete);
      if (activeSongId === idToDelete && OFFLINE_PWA) {
        activeSongObj = null;
        window.PianoStorage?.revokeActiveSongAssets?.();
      }
      await loadSongs();
    } catch (err) {
      alert(`刪除失敗：${err.message}`);
    } finally {
      delConfirmBtn.disabled = false;
      pendingDeleteId = null;
      deleteModal?.classList.add("hidden");
    }
  });

  // ---- OSMD Interactive Score & Cursor Highlighting ----
  function clearHighlights() {
    for (const el of activeHighlightEls) el.classList.remove("osmd-note-active");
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
        if (typeof gn.getSVGGElement === "function") svgEl = gn.getSVGGElement();
      } catch {
        svgEl = null;
      }
      if (!svgEl && gn.vfnote?.[0]?.attrs?.el) svgEl = gn.vfnote[0].attrs.el;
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
    for (let i = 0; i < 20000 && !osmd.cursor.iterator.EndReached; i++) {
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
    if (!ms.length) return Math.max(0, t * ((currentSyncMap.bpm || 120) / 240.0));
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
  function wnToAudioSeconds(wn) {
    if (!currentSyncMap) return 0;
    const bpm = currentSyncMap.bpm || 120;
    const ms = currentSyncMap.measures || [];
    if (!ms.length) return Math.max(0, wn * (240.0 / bpm));
    if (wn <= ms[0].active_start_wn) return ms[0].audio_start_s;
    for (let i = 0; i < ms.length; i++) {
      const m = ms[i];
      if (wn <= m.active_end_wn || i === ms.length - 1) {
        const span = Math.max(1e-6, m.active_end_wn - m.active_start_wn);
        const frac = Math.max(0, Math.min(1, (wn - m.active_start_wn) / span));
        return m.audio_start_s + frac * (m.audio_end_s - m.audio_start_s);
      }
    }
    return ms[ms.length - 1].audio_end_s;
  }
  function scrollElementIntoViewInWrap(el, opts = {}) {
    if (!autoScrollCheck.checked || !el) return;
    if (practiceCtrl?.isAutoScrollSuppressed?.()) return;
    const cRect = el.getBoundingClientRect();
    const wRect = osmdWrap.getBoundingClientRect();
    if (cRect.height === 0 && cRect.width === 0) return;
    const relTop = cRect.top - wRect.top;
    if (relTop < wRect.height * 0.22 || relTop > wRect.height * 0.72) {
      const delta = relTop - wRect.height * 0.35;
      const targetTop = Math.max(0, osmdWrap.scrollTop + delta);
      const useInstant = Boolean(opts.instant) || Math.abs(delta) > wRect.height * 0.85;
      if (useInstant && typeof osmdWrap.scrollTo === "function") {
        osmdWrap.scrollTo({ top: targetTop, behavior: "instant" });
      } else {
        osmdWrap.scrollTop = targetTop;
      }
    }
  }
  function scrollCursorIntoView(opts = {}) {
    scrollElementIntoViewInWrap(osmd?.cursor?.cursorElement, opts);
  }
  function syncCursorToTime(t, mode, opts = {}) {
    if (previewMode === "jianpu") {
      const wn = timeToWholeNotes(t, mode);
      const prevIdx = jianpuView ? jianpuView.activeIdx : -1;
      const cursorEl = jianpuView?.syncToWn?.(wn);
      if (cursorEl && (opts.forceScroll || (jianpuView && jianpuView.activeIdx !== prevIdx))) {
        scrollElementIntoViewInWrap(cursorEl, opts);
      }
      return;
    }
    if (!osmd?.cursor || !cursorTimeline.length) return;
    const wn = timeToWholeNotes(t, mode);
    const target = findStepIndex(wn);
    if (target < 0) return;
    if (target === currentStep) {
      if (opts.forceScroll) scrollCursorIntoView(opts);
      return;
    }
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
    scrollCursorIntoView(opts);
  }
  function resetCursorToStart() {
    if (previewMode === "jianpu") {
      jianpuView?.resetCursor?.();
      osmdWrap.scrollTop = 0;
      return;
    }
    if (!osmd?.cursor || !cursorTimeline.length) return;
    osmd.cursor.reset();
    osmd.cursor.show();
    currentStep = 0;
    highlightCurrentNotes();
    osmdWrap.scrollTop = 0;
  }

  // ---- Unified Transport Engine (3-Stem Web Audio + Synthesized piano.wav) ----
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
  function updateTransportReadout(cur, dur) {
    const d = Math.max(0, dur || 0);
    const c = Math.max(0, Math.min(d || cur, cur || 0));
    if (transportNow) transportNow.textContent = fmtSec(c);
    if (transportTotal) transportTotal.textContent = fmtSec(d);
    if (transportSeek && d > 0) transportSeek.value = String(Math.round((c / d) * 1000));
    else if (transportSeek) transportSeek.value = "0";
  }
  function getStemCurrentTime() {
    if (!stemPlaying) return stemOffsetSec;
    if (stemMasterEl) {
      return Math.max(0, Math.min(stemDurationSec, stemMasterEl.currentTime || 0));
    }
    if (!audioCtx) return stemOffsetSec;
    return Math.max(0, Math.min(stemDurationSec, stemOffsetSec + (audioCtx.currentTime - stemStartCtxTime) * stemRate));
  }
  function stopStemNodes(resetOffset) {
    stemStartSeq += 1;
    if (stemFallbackTimer !== null) {
      clearTimeout(stemFallbackTimer);
      stemFallbackTimer = null;
    }
    if (stemPlaying) stemOffsetSec = getStemCurrentTime();
    if (stemSources) {
      for (const node of Object.values(stemSources)) {
        if (!node) continue;
        try { node.stop(); } catch { /* ignore */ }
        try { node.disconnect(); } catch { /* ignore */ }
      }
      stemSources = null;
    }
    if (stemMediaActive) {
      for (const n of Object.values(stemMediaActive)) {
        if (!n?.el) continue;
        try { n.el.pause(); } catch { /* ignore */ }
        if (resetOffset) {
          try { n.el.currentTime = 0; } catch { /* ignore */ }
        }
      }
      stemMediaActive = null;
      stemMasterEl = null;
    }
    stemGains = null;
    stemPlaying = false;
    if (resetOffset) stemOffsetSec = 0;
  }
  function stopRaf() {
    if (rafId !== null) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
  }
  function updateSolfegeKeyBadge(wn) {
    if (!pianoSolfegeKeyBadge) return;
    if (pianoSolfegeSystem !== "movable" || !pianoRoll || !window.PianoRollEngine?.formatMovableKeyBadge) {
      if (lastRenderedKeyBadge !== "") {
        lastRenderedKeyBadge = "";
        pianoSolfegeKeyBadge.textContent = "";
      }
      pianoSolfegeKeyBadge.classList.add("hidden");
      return;
    }
    const kInfo = pianoRoll.getCurrentKeyInfo(wn);
    const badge = window.PianoRollEngine.formatMovableKeyBadge(kInfo);
    if (badge !== lastRenderedKeyBadge) {
      lastRenderedKeyBadge = badge;
      pianoSolfegeKeyBadge.textContent = badge;
    }
    pianoSolfegeKeyBadge.classList.remove("hidden");
  }
  function syncVisualsToTime(t, mode, playing) {
    const wn = timeToWholeNotes(t, mode);
    if (stageLayout !== "piano") syncCursorToTime(t, mode);
    if (stageLayout !== "sheet") pianoRoll?.setTime(wn, playing);
    if (pianoSolfegeSystem === "movable") updateSolfegeKeyBadge(wn);
    const audioSec = mode === "piano" ? wnToAudioSeconds(wn) : t;
    window.LyricsUI?.updateKaraokeTime?.(audioSec);
  }
  function getPianoDuration() {
    let audioDur = 0;
    if (pianoSampler?.isPlaying?.() && pianoSampler.getDuration() > 0) {
      audioDur = pianoSampler.getDuration();
    } else if (pianoWa.duration > 0) {
      audioDur = pianoWa.duration;
    } else if (Number.isFinite(audioPiano.duration) && audioPiano.duration > 0) {
      audioDur = audioPiano.duration;
    }
    let notesDur = 0;
    const notes = pianoRoll?.getNotes?.() || [];
    const bpm = currentSyncMap?.bpm || 120;
    if (notes.length && window.PianoSampler?.wnToPianoSec) {
      let maxEnd = 0;
      for (const n of notes) {
        const e = window.PianoSampler.wnToPianoSec(n.wnEnd, bpm);
        if (e > maxEnd) maxEnd = e;
      }
      if (maxEnd > 0) notesDur = maxEnd + 0.5;
    }
    return Math.max(audioDur, notesDur);
  }
  function getSamplerCurrentTime() {
    if (pianoSampler?.isPlaying?.()) return pianoSampler.getCurrentTime();
    return samplerOffsetSec;
  }
  function stopPianoSampler(resetOffset = false) {
    samplerSeq += 1;
    if (pianoSampler?.isPlaying?.()) {
      samplerOffsetSec = pianoSampler.getCurrentTime();
    }
    pianoSampler?.stop?.(resetOffset);
    if (resetOffset) samplerOffsetSec = 0;
  }
  async function startPianoSamplerPlayback(offsetSec, rate, startAtCtxTime = null) {
    if (!pianoSampler) return;
    stopPianoSampler(false);
    const mySeq = samplerSeq;
    const ctx = unlockAudioContextSync();
    if (!ctx) {
      window.LyricsUI?.showToast?.("此瀏覽器不支援 WebAudio 播放", "error", 5000);
      return;
    }
    try {
      if (ctx.state !== "running") await ctx.resume();
      if (mySeq !== samplerSeq) return;
      if (!pianoSampler.isLoaded()) {
        if (stemStatus) stemStatus.textContent = "載入鋼琴取樣中...";
        await pianoSampler.ensureLoaded(ctx);
        if (stemStatus && stemStatus.textContent === "載入鋼琴取樣中...") stemStatus.textContent = "";
      }
      if (mySeq !== samplerSeq) return;
      if (!audioPiano.paused) audioPiano.pause();
      if (!audioCompare.paused) audioCompare.pause();
      stopPianoWa(false);
      stopStemNodes(false);
      const notes = pianoRoll?.getNotes?.() || [];
      const bpm = currentSyncMap?.bpm || 120;
      const dur = getPianoDuration();
      const off = Math.max(0, Math.min(dur > 0 ? Math.max(0, dur - 0.05) : Infinity, offsetSec || 0));
      samplerOffsetSec = off;
      pianoSampler.start(notes, {
        audioCtx: ctx,
        bpm,
        offsetSec: off,
        rate: rate || 1.0,
        handMode: handPracticeMode,
        startAtCtxTime,
        durationSec: dur > 0 ? dur : null,
      });
      activeAudioMode = "piano";
      syncStatus.textContent =
        handPracticeMode === "lh"
          ? "▶ 單手跟練（只聽左手）"
          : handPracticeMode === "rh"
          ? "▶ 單手跟練（只聽右手）"
          : "▶ 跟隨合成音色";
      stopRaf();
      rafId = requestAnimationFrame(transportTick);
      acquireWakeLock();
    } catch (err) {
      if (mySeq === samplerSeq) {
        if (stemStatus && stemStatus.textContent === "載入鋼琴取樣中...") stemStatus.textContent = "";
        window.LyricsUI?.showToast?.(`單手取樣播放失敗：${err?.message || err}`, "error", 5000);
      }
    }
  }
  function canUseSingleHandSplit() {
    return Boolean(pianoSampler && pianoRoll?.getHandSplitMeta?.()?.canSplitHands);
  }
  function shouldUseScoreSampler() {
    return Boolean(pianoSampler && (handPracticeMode !== "both" || activeViewKey === "b_leadsheet"));
  }
  function syncHandPracticeUi() {
    const canSplit = canUseSingleHandSplit();
    if (!canSplit && handPracticeMode !== "both") {
      stopPianoSampler(false);
      handPracticeMode = "both";
      if (waitEngine || followEval) {
        rebuildMidiPracticeEngines({ preserveSec: waitEngine ? waitEngine.getCurrentTime() : 0 });
      }
    }
    const disabledTip = "此樂譜無明確左右手雙譜表分軌，僅支援雙手播放";
    practiceHandGroup?.querySelectorAll("button[data-hand]").forEach((btn) => {
      const m = btn.dataset.hand;
      const isSingle = m === "lh" || m === "rh";
      btn.disabled = isSingle && !canSplit;
      if (isSingle && !canSplit) {
        btn.title = disabledTip;
      } else if (m === "lh") {
        btn.title = "只聽左手，靜音右手（自己練習右手）";
      } else if (m === "rh") {
        btn.title = "只聽右手，靜音左手（自己練習左手）";
      } else {
        btn.title = "雙手播放（完整合成音色）";
      }
      btn.classList.toggle("active", m === handPracticeMode);
    });
    if (standFocusHandBtn) {
      standFocusHandBtn.disabled = !canSplit;
      standFocusHandBtn.title = canSplit ? "切換雙手／只聽左手／只聽右手" : disabledTip;
      standFocusHandBtn.textContent =
        handPracticeMode === "lh" ? "🟣 只聽左手" : handPracticeMode === "rh" ? "🔵 只聽右手" : "🎹 雙手";
    }
    const lhMuted = handPracticeMode === "rh";
    const rhMuted = handPracticeMode === "lh";
    if (handLegendLh) {
      handLegendLh.classList.toggle("is-muted", lhMuted);
      const lbl = handLegendLh.querySelector(".hand-legend-label");
      if (lbl) lbl.textContent = lhMuted ? "左手（靜音）" : "左手";
    }
    if (handLegendRh) {
      handLegendRh.classList.toggle("is-muted", rhMuted);
      const lbl = handLegendRh.querySelector(".hand-legend-label");
      if (lbl) lbl.textContent = rhMuted ? "右手（靜音）" : "右手";
    }
    pianoRoll?.setOptions?.({ mutedHands: { LH: lhMuted, RH: rhMuted } });
  }
  function setHandPracticeMode(nextMode) {
    if (!["both", "lh", "rh"].includes(nextMode)) return;
    if (nextMode !== "both" && !canUseSingleHandSplit()) return;
    if (nextMode === handPracticeMode && (nextMode === "both" || transportSource === "piano")) {
      return;
    }

    if (
      nextMode !== "both" &&
      pianoRoll?.hasMidScoreTempoChange?.() &&
      tempoWarningShownXmlKey !== currentXmlKey
    ) {
      tempoWarningShownXmlKey = currentXmlKey;
      window.LyricsUI?.showToast?.(
        "偵測到曲中速度變化，單手合成採固定 BPM 排程，可能與原音檔略有偏差",
        "info",
        5000
      );
    }

    if (transportSource === "stems" && nextMode !== "both") {
      const wasPlaying = stemPlaying || waitPlaying;
      const curAudioSec = getStemCurrentTime();
      const wn = timeToWholeNotes(curAudioSec, "compare");
      const bpm = currentSyncMap?.bpm || 120;
      const targetPianoSec = window.PianoSampler?.wnToPianoSec
        ? window.PianoSampler.wnToPianoSec(wn, bpm)
        : Math.max(0, wn * (240 / bpm));
      if (waitPlaying) stopMidiWait(false);
      stopStemNodes(false);
      stopRaf();
      transportSource = "piano";
      handPracticeMode = nextMode;
      samplerOffsetSec = targetPianoSec;
      pianoWa.offsetSec = targetPianoSec;
      if (audioPiano.dataset.src) {
        try { audioPiano.currentTime = targetPianoSec; } catch { /* ignore */ }
      }
      syncHandPracticeUi();
      highlightPresetButtons();
      updateTransportReadout(targetPianoSec, getPianoDuration());
      syncVisualsToTime(targetPianoSec, "piano", wasPlaying);
      rebuildMidiPracticeEngines({ preserveSec: targetPianoSec });
      window.LyricsUI?.showToast?.("已切至合成音色單手跟練", "info", 2800);
      practiceCtrl?.notifyExternalSeek?.(targetPianoSec);
      if (wasPlaying) {
        unlockAudioContextSync();
        playActiveTransport();
      }
      return;
    }

    const st = getActivePlaybackState();
    const wasPlaying = (st.playing || transportStarting) && (transportSource === "piano" || st.path === "midi_wait");
    const cur = transportSource === "piano" || st.path === "midi_wait" ? st.t : samplerOffsetSec;

    playRequestGen += 1;
    transportStarting = false;
    if (waitPlaying) stopMidiWait(false);
    stopPianoSampler(false);
    stopPianoWa(false);
    if (!audioPiano.paused) audioPiano.pause();
    if (wasPlaying) stopRaf();

    handPracticeMode = nextMode;
    samplerOffsetSec = cur;
    pianoWa.offsetSec = cur;
    if (audioPiano.dataset.src) {
      try { audioPiano.currentTime = cur; } catch { /* ignore */ }
    }
    syncHandPracticeUi();
    rebuildMidiPracticeEngines({ preserveSec: cur });
    practiceCtrl?.notifyExternalSeek?.(cur);
    if (wasPlaying) {
      unlockAudioContextSync();
      playActiveTransport();
    }
  }
  function getPianoWaCurrentTime() {
    if (!pianoWa.playing) return pianoWa.offsetSec;
    if (!audioCtx) return pianoWa.offsetSec;
    return Math.max(
      0,
      Math.min(
        pianoWa.duration || Infinity,
        pianoWa.offsetSec + (audioCtx.currentTime - pianoWa.startCtxTime) * pianoWa.rate
      )
    );
  }
  function stopPianoWa(resetOffset = false) {
    pianoWa.seq += 1;
    if (pianoWa.fallbackTimer !== null) {
      clearTimeout(pianoWa.fallbackTimer);
      pianoWa.fallbackTimer = null;
    }
    if (pianoWa.playing) pianoWa.offsetSec = getPianoWaCurrentTime();
    if (pianoWa.source) {
      try { pianoWa.source.stop(); } catch { /* ignore */ }
      try { pianoWa.source.disconnect(); } catch { /* ignore */ }
      pianoWa.source = null;
    }
    pianoWa.playing = false;
    if (resetOffset) pianoWa.offsetSec = 0;
  }
  function clearPianoWaCache() {
    stopPianoWa(true);
    pianoWa.buffer = null;
    pianoWa.bufferUrl = "";
    pianoWa.duration = 0;
  }
  async function startPianoWaPlayback(url, offsetSec, rate, startAtCtxTime = null) {
    if (!url) return;
    stopPianoWa(false);
    const seq = pianoWa.seq;
    const ctx = unlockAudioContextSync();
    if (!ctx) {
      window.LyricsUI?.showToast?.("此瀏覽器不支援 WebAudio 播放", "error", 5000);
      return;
    }
    try {
      if (ctx.state !== "running") await ctx.resume();
      if (seq !== pianoWa.seq) return;
      let buf = pianoWa.bufferUrl === url ? pianoWa.buffer : null;
      if (!buf) {
        const resp = await fetch(url);
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const arr = await resp.arrayBuffer();
        if (seq !== pianoWa.seq) return;
        buf = await ctx.decodeAudioData(arr);
        if (seq !== pianoWa.seq) return;
        pianoWa.buffer = buf;
        pianoWa.bufferUrl = url;
        pianoWa.duration = buf.duration || 0;
      }
      if (!audioPiano.paused) audioPiano.pause();
      if (!audioCompare.paused) audioCompare.pause();
      stopStemNodes(false);
      const dur = pianoWa.duration || buf.duration || 0;
      const off = Math.max(0, Math.min(Math.max(0, dur - 0.05), offsetSec || 0));
      const effRate = rate || 1.0;
      const t0 =
        typeof startAtCtxTime === "number" && startAtCtxTime > ctx.currentTime + 0.005
          ? startAtCtxTime
          : ctx.currentTime + 0.02;
      const src = ctx.createBufferSource();
      src.buffer = buf;
      src.playbackRate.value = effRate;
      src.connect(ctx.destination);
      src.start(t0, off);
      pianoWa.source = src;
      pianoWa.offsetSec = off;
      pianoWa.startCtxTime = t0;
      pianoWa.rate = effRate;
      pianoWa.duration = dur;
      pianoWa.playing = true;
      activeAudioMode = "piano";
      syncStatus.textContent = "▶ 跟隨合成音色";
      stopRaf();
      rafId = requestAnimationFrame(transportTick);
      acquireWakeLock();
    } catch (err) {
      if (seq === pianoWa.seq) {
        window.LyricsUI?.showToast?.(`播放失敗：${err?.message || err}`, "error", 5000);
      }
    }
  }
  let playRequestGen = 0;
  let transportStarting = false;
  let practiceCtrl = null;

  // ---- Project 4: USB-MIDI Practice (Wait Mode & Live Follow) ----
  const midiConnectBtn = document.getElementById("midi-connect-btn");
  const midiDeviceSelect = document.getElementById("midi-device-select");
  const midiModeSelect = document.getElementById("midi-mode-select");
  const midiSkipBtn = document.getElementById("midi-skip-btn");
  const midiStatsPill = document.getElementById("midi-stats-pill");
  const standFocusWaitBtn = document.getElementById("stand-focus-wait-btn");
  const standFocusSkipBtn = document.getElementById("stand-focus-skip-btn");

  let midiPracticeMode = "off"; // "off" | "wait" | "follow"
  let waitPlaying = false;
  let waitEngine = null;
  let followEval = null;
  let midiEngineConfigKey = "";
  let waitStartCtxTime = 0;

  function getMidiEngineConfigKey() {
    return `${currentXmlKey}|${handPracticeMode}|${canUseSingleHandSplit() ? 1 : 0}|${getActiveBpm()}`;
  }

  function ensureMidiPracticeEnginesSynced(preserveSec = null) {
    if (!waitEngine || !followEval || midiEngineConfigKey !== getMidiEngineConfigKey()) {
      rebuildMidiPracticeEngines({ preserveSec });
    }
  }
  let lastWaitTickMs = 0;
  let lastAccompTriggerCtxTime = null;
  let midiManager = null;

  function getActiveBpm() {
    if (currentSyncMap && Number.isFinite(currentSyncMap.bpm) && currentSyncMap.bpm > 0) {
      return currentSyncMap.bpm;
    }
    if (pianoRoll && Number.isFinite(pianoRoll.bpm) && pianoRoll.bpm > 0) {
      return pianoRoll.bpm;
    }
    return 120;
  }

  function getUnifiedScoreSec(st) {
    if (!st || !Number.isFinite(st.t)) return null;
    if (st.path === "midi_wait") return st.t;
    const bpm = getActiveBpm();
    const toPianoSec = (wn) =>
      window.PianoSampler?.wnToPianoSec
        ? window.PianoSampler.wnToPianoSec(wn, bpm)
        : Math.max(0, (Number(wn) || 0) * (240 / bpm));
    if (currentSyncMap) {
      return toPianoSec(timeToWholeNotes(st.t, st.mode));
    }
    if (st.mode === "piano") return st.t;
    const fbMap = practiceCtrl?.getEffectiveSyncMap?.();
    if (fbMap && Array.isArray(fbMap.measures) && fbMap.measures.length > 0) {
      const m0 = fbMap.measures[0];
      const mLast = fbMap.measures[fbMap.measures.length - 1];
      const aSpan = (mLast.audio_end_s || 0) - (m0.audio_start_s || 0);
      const wnSpan = (mLast.score_end_wn || 0) - (m0.score_start_wn || 0);
      if (aSpan > 0 && wnSpan > 0) {
        const frac = Math.max(0, (st.t - (m0.audio_start_s || 0)) / aSpan);
        return toPianoSec((m0.score_start_wn || 0) + frac * wnSpan);
      }
    }
    return null;
  }

  function syncMidiOverlayToRoll(explicitWaitingMidis = null) {
    if (!pianoRoll?.setMidiOverlay) return;
    const mgrState = midiManager?.getState?.();
    const waitingMidis =
      explicitWaitingMidis !== null
        ? explicitWaitingMidis
        : midiPracticeMode === "wait" && waitEngine
        ? waitEngine.getState().waitingMidis
        : [];
    pianoRoll.setMidiOverlay({
      pressedMidis: mgrState ? mgrState.pressedMidis : new Set(),
      waitingMidis,
      flashes: mgrState ? mgrState.flashes : new Map(),
    });
  }

  function updateMidiStatsUi() {
    if (!midiStatsPill) return;
    if (midiPracticeMode !== "follow" || !followEval) {
      midiStatsPill.classList.add("hidden");
      midiStatsPill.textContent = "";
      return;
    }
    const stats = followEval.getStats();
    if (!stats || stats.judged === 0) {
      midiStatsPill.classList.add("hidden");
      midiStatsPill.textContent = "";
      return;
    }
    const missOrWrong = stats.wrong + stats.missed;
    midiStatsPill.textContent = `✓ ${stats.hits} · ✗ ${missOrWrong} · ${stats.accuracyPct ?? 0}%`;
    midiStatsPill.classList.remove("hidden");
  }

  function showFollowSummaryToastIfNeeded() {
    if (midiPracticeMode !== "follow" || !followEval) return;
    const stats = followEval.getStats();
    if (stats && stats.judged >= 1) {
      window.LyricsUI?.showToast?.(
        `跟彈結算：命中 ${stats.hits} · 誤觸 ${stats.wrong} · 漏彈 ${stats.missed} · 正確率 ${stats.accuracyPct ?? 0}%`,
        "info",
        4500
      );
    }
  }

  function syncMidiControlsUi() {
    const supported = Boolean(midiManager?.isSupported?.());
    const st = midiManager?.getState?.() || { connected: false, devices: [], selectedDeviceId: null };
    if (midiConnectBtn) {
      if (!supported) {
        midiConnectBtn.textContent = "🎹 MIDI (不支援)";
        midiConnectBtn.classList.remove("is-connected");
      } else if (st.connected) {
        midiConnectBtn.textContent = "🎹 MIDI 已連線";
        midiConnectBtn.classList.add("is-connected");
      } else {
        midiConnectBtn.textContent = "🎹 連接 MIDI";
        midiConnectBtn.classList.remove("is-connected");
      }
    }
    if (midiDeviceSelect) {
      const connectedDevs = (st.devices || []).filter((d) => d.state === "connected");
      if (connectedDevs.length > 0) {
        midiDeviceSelect.innerHTML = "";
        for (const d of connectedDevs) {
          const opt = document.createElement("option");
          opt.value = d.id;
          opt.textContent = d.name || d.id;
          if (d.id === st.selectedDeviceId) opt.selected = true;
          midiDeviceSelect.appendChild(opt);
        }
        midiDeviceSelect.classList.remove("hidden");
      } else {
        midiDeviceSelect.classList.add("hidden");
      }
    }
    if (midiModeSelect) {
      midiModeSelect.disabled = !st.connected;
      midiModeSelect.title = st.connected ? "選擇 USB-MIDI 練習模式" : "請先連接 USB-MIDI 鍵盤";
      midiModeSelect.value = midiPracticeMode;
    }
    const isWait = midiPracticeMode === "wait";
    midiSkipBtn?.classList.toggle("hidden", !isWait);
    standFocusWaitBtn?.classList.toggle("hidden", !st.connected);
    standFocusWaitBtn?.classList.toggle("active", isWait);
    standFocusSkipBtn?.classList.toggle("hidden", !isWait);
    updateMidiStatsUi();
  }

  function stopMidiWait(resetToStart = false) {
    waitPlaying = false;
    waitStartCtxTime = 0;
    if (activeAudioMode === "midi_wait") {
      stopRaf();
    }
    pianoSampler?.stopAllVoices?.();
    if (resetToStart && waitEngine) {
      waitEngine.seekToSec(0);
    }
    syncMidiOverlayToRoll(resetToStart ? [] : null);
  }

  function rebuildMidiPracticeEngines({ preserveSec = null } = {}) {
    if (!window.PianoMidiPractice) {
      waitEngine = null;
      followEval = null;
      midiEngineConfigKey = "";
      return;
    }
    const notes = pianoRoll?.getNotes?.() || [];
    if (!notes.length) {
      waitEngine = null;
      followEval = null;
      midiEngineConfigKey = "";
      syncMidiOverlayToRoll([]);
      updateMidiStatsUi();
      return;
    }
    const bpm = getActiveBpm();
    const canSplit = canUseSingleHandSplit();
    const steps = window.PianoMidiPractice.buildPracticeSteps(notes, bpm, {
      handPracticeMode,
      canSplitHands: canSplit,
    });
    const dur = getPianoDuration();
    waitEngine = window.PianoMidiPractice.createWaitEngine({ steps, durationSec: dur });
    followEval = window.PianoMidiPractice.createFollowEvaluator({
      notes,
      bpm,
      handPracticeMode,
      canSplitHands: canSplit,
    });
    midiEngineConfigKey = getMidiEngineConfigKey();
    if (typeof preserveSec === "number" && Number.isFinite(preserveSec) && preserveSec > 0) {
      waitEngine.seekToSec(preserveSec);
      followEval.reset(preserveSec);
    }
    syncMidiOverlayToRoll();
    updateMidiStatsUi();
  }

  function setMidiPracticeMode(nextMode) {
    if (!["off", "wait", "follow"].includes(nextMode)) return;
    if (nextMode === midiPracticeMode) {
      syncMidiControlsUi();
      return;
    }
    const prevMode = midiPracticeMode;
    if (prevMode === "wait") {
      stopMidiWait(false);
    } else if (prevMode === "follow") {
      showFollowSummaryToastIfNeeded();
    }
    midiPracticeMode = nextMode;
    if (nextMode === "wait") {
      ensureMidiPracticeEnginesSynced(0);
      const st = getActivePlaybackState();
      const targetSec = getUnifiedScoreSec(st);
      if (waitEngine && targetSec !== null) {
        waitEngine.seekToSec(targetSec);
      }
      if (isCurrentlyPlaying()) {
        pauseActiveTransport();
      }
    } else if (nextMode === "follow") {
      ensureMidiPracticeEnginesSynced(0);
      const scoreSec = getUnifiedScoreSec(getActivePlaybackState());
      if (followEval && scoreSec !== null) {
        followEval.reset(scoreSec);
      }
    } else {
      midiManager?.clearOverlay?.();
    }
    syncMidiControlsUi();
    syncMidiOverlayToRoll();
  }

  function skipWaitStep() {
    if (midiPracticeMode !== "wait" || !waitEngine) return false;
    const r = waitEngine.skipCurrentStep();
    if (!r.skipped) return false;
    if (r.triggerAccomp && r.triggerAccomp.length > 0 && pianoSampler?.isLoaded?.()) {
      const ctx = unlockAudioContextSync();
      if (ctx) {
        pianoSampler.triggerNotes(r.triggerAccomp, {
          audioCtx: ctx,
          bpm: getActiveBpm(),
          rate: getSpeed(),
          anchorSec: r.acompAnchorSec,
        });
        lastAccompTriggerCtxTime = ctx.currentTime + 0.005;
      }
    }
    lastWaitTickMs = performance.now();
    syncMidiOverlayToRoll([]);
    return true;
  }

  function isCountInBlockingWait() {
    if (practiceCtrl?.isCountInActive?.()) return true;
    if (waitStartCtxTime > 0 && audioCtx && audioCtx.currentTime < waitStartCtxTime) return true;
    return false;
  }

  function initMidiManager() {
    if (!window.PianoMidiPractice || typeof window.PianoMidiPractice.createMidiManager !== "function") {
      return;
    }
    midiManager = window.PianoMidiPractice.createMidiManager({
      onOverlayChange: () => {
        syncMidiOverlayToRoll();
      },
      onNoteOn: (msg) => {
        if (!msg || !Number.isFinite(msg.midi)) return;
        if (midiPracticeMode === "wait") {
          if (!waitPlaying || !waitEngine || isCountInBlockingWait()) return;
          const r = waitEngine.handleNoteOn(msg.midi, { rate: getSpeed() });
          if (r.status === "partial_hit" || r.status === "hit") {
            midiManager.setFlash(msg.midi, "hit");
            syncMidiOverlayToRoll(r.remainingMidis);
          } else if (r.status === "step_complete") {
            midiManager.setFlash(msg.midi, "hit");
            if (r.triggerAccomp && r.triggerAccomp.length > 0 && pianoSampler?.isLoaded?.()) {
              const ctx = unlockAudioContextSync();
              if (ctx) {
                pianoSampler.triggerNotes(r.triggerAccomp, {
                  audioCtx: ctx,
                  bpm: getActiveBpm(),
                  rate: getSpeed(),
                  anchorSec: r.acompAnchorSec,
                });
                lastAccompTriggerCtxTime = ctx.currentTime + 0.005;
              }
            }
            lastWaitTickMs = performance.now();
            syncMidiOverlayToRoll([]);
          } else if (r.status === "wrong") {
            midiManager.setFlash(msg.midi, "wrong");
            syncMidiOverlayToRoll(r.remainingMidis);
          }
          return;
        }
        if (midiPracticeMode === "follow" && followEval && isCurrentlyPlaying()) {
          const scoreSec = getUnifiedScoreSec(getActivePlaybackState());
          if (scoreSec === null) return;
          const r = followEval.handleNoteOn(msg.midi, scoreSec, getSpeed());
          if (r.status === "hit") {
            midiManager.setFlash(msg.midi, "hit");
          } else if (r.status === "wrong") {
            midiManager.setFlash(msg.midi, "wrong");
          }
          updateMidiStatsUi();
        }
      },
      onDeviceStateChange: (ev) => {
        if (ev && ev.type === "disconnected") {
          if (waitPlaying) {
            stopMidiWait(false);
            syncStatus.textContent = "跟隨：已暫停";
            releaseWakeLock();
          }
          window.LyricsUI?.showToast?.("MIDI 裝置已中斷連線", "info", 3500);
        }
        syncMidiControlsUi();
        syncMidiOverlayToRoll();
      },
      onUnsupported: () => {
        window.LyricsUI?.showToast?.(
          "此瀏覽器不支援 Web MIDI（iPad 請使用 Web MIDI Browser 開啟，或使用電腦版 Chrome / Edge）",
          "info",
          5000
        );
      },
    });

    midiConnectBtn?.addEventListener("click", async () => {
      midiConnectBtn.blur();
      if (!midiManager.isSupported()) {
        window.LyricsUI?.showToast?.(
          "此瀏覽器不支援 Web MIDI（iPad 請使用 Web MIDI Browser 開啟，或使用電腦版 Chrome / Edge）",
          "info",
          5000
        );
        return;
      }
      const res = await midiManager.connect();
      if (!res.ok) {
        if (res.reason === "denied") {
          window.LyricsUI?.showToast?.(
            "MIDI 權限已被拒絕，請於瀏覽器設定允許 MIDI 存取後重試",
            "error",
            4500
          );
        } else if (res.reason === "error") {
          window.LyricsUI?.showToast?.("無法連接 MIDI 裝置，請確認 USB 線材與瀏覽器權限", "error", 4500);
        }
      } else if (!res.selectedId) {
        window.LyricsUI?.showToast?.("已取得 MIDI 權限，但目前未偵測到已連接的鍵盤", "info", 3500);
      }
      syncMidiControlsUi();
    });

    midiDeviceSelect?.addEventListener("change", () => {
      midiManager.selectDevice(midiDeviceSelect.value, true);
      syncMidiControlsUi();
    });

    midiModeSelect?.addEventListener("change", () => {
      setMidiPracticeMode(midiModeSelect.value);
    });

    midiSkipBtn?.addEventListener("click", () => {
      midiSkipBtn.blur();
      skipWaitStep();
    });

    standFocusWaitBtn?.addEventListener("click", () => {
      standFocusWaitBtn.blur();
      setMidiPracticeMode(midiPracticeMode === "wait" ? "off" : "wait");
    });

    standFocusSkipBtn?.addEventListener("click", () => {
      standFocusSkipBtn.blur();
      skipWaitStep();
    });

    window.addEventListener("blur", () => {
      midiManager?.handleWindowBlur?.();
    });

    syncMidiControlsUi();
  }
  initMidiManager();

  function getActivePlaybackState() {
    if (activeAudioMode === "compare" && !audioCompare.paused) {
      return { t: audioCompare.currentTime || 0, mode: "compare", path: "compare_html", playing: true };
    }
    if (midiPracticeMode === "wait" && (waitPlaying || waitEngine)) {
      return {
        t: waitEngine ? waitEngine.getCurrentTime() : 0,
        mode: "piano",
        path: "midi_wait",
        playing: waitPlaying,
      };
    }
    if (transportSource === "stems") {
      const path = stemMediaActive ? "stems_media" : "stems_wa";
      return { t: getStemCurrentTime(), mode: "compare", path, playing: stemPlaying };
    }
    if (!audioPiano.paused && !audioPiano.ended && !pianoSampler?.isPlaying?.() && !pianoWa.playing) {
      return { t: audioPiano.currentTime || 0, mode: "piano", path: "piano_html", playing: true };
    }
    if (pianoSampler?.isPlaying?.() || shouldUseScoreSampler()) {
      return {
        t: getSamplerCurrentTime(),
        mode: "piano",
        path: "piano_sampler",
        playing: Boolean(pianoSampler?.isPlaying?.()),
      };
    }
    if (pianoWa.playing || pianoWa.useFallback) {
      return { t: getPianoWaCurrentTime(), mode: "piano", path: "piano_wa", playing: pianoWa.playing };
    }
    return { t: audioPiano.currentTime || 0, mode: "piano", path: "piano_html", playing: !audioPiano.paused };
  }
  function getActiveTimeAndMode() {
    const st = getActivePlaybackState();
    return { t: st.t, mode: st.mode, playing: st.playing };
  }
  async function prepareActiveTransportForCountIn(expectedGen = null) {
    const song = getActiveSong();
    if (!song) return false;
    const reqGen = expectedGen !== null ? expectedGen : ++playRequestGen;
    if (midiPracticeMode === "wait") {
      ensureMidiPracticeEnginesSynced(waitEngine ? waitEngine.getCurrentTime() : 0);
      const hasNotes = Boolean(waitEngine && (pianoRoll?.getNotes?.()?.length || 0) > 0);
      if (!hasNotes) return false;
      if (handPracticeMode === "both" || !canUseSingleHandSplit()) {
        return true;
      }
      if (!pianoSampler) return false;
      const ctx = unlockAudioContextSync();
      if (!ctx) return false;
      try {
        if (ctx.state !== "running") await ctx.resume();
        if (reqGen !== playRequestGen) return false;
        await pianoSampler.ensureLoaded(ctx);
        if (reqGen !== playRequestGen) return false;
      } catch (_) {
        return false;
      }
      return true;
    }
    if (transportSource === "stems") {
      const resolved = resolveActiveStemsEntry(song, activeTransposeSemitones);
      if (!resolved.entry) return false;
      const bufs = await ensureStemBuffers(song);
      if (reqGen !== playRequestGen) return false;
      if (!bufs) return false;
      const spd = getSpeed();
      if (Math.abs(spd - 1.0) >= 0.001 && !stemMediaFallback) {
        try {
          await ensureStemMediaNodes(bufs);
        } catch (_) {
          // Will gracefully fall back to BufferSource inside startStemPlayback
        }
        if (reqGen !== playRequestGen) return false;
      }
      return true;
    }
    if (shouldUseScoreSampler()) {
      const ctx = unlockAudioContextSync();
      if (!ctx) return false;
      try {
        if (ctx.state !== "running") await ctx.resume();
        if (reqGen !== playRequestGen) return false;
        await pianoSampler.ensureLoaded(ctx);
        if (reqGen !== playRequestGen) return false;
      } catch (_) {
        return false;
      }
      return (pianoRoll?.getNotes?.()?.length || 0) > 0;
    }
    if (audioPiano.dataset.src && (pianoWa.useFallback || audioPiano.error)) {
      const ctx = audioCtx;
      if (!ctx) return false;
      if (pianoWa.bufferUrl !== audioPiano.dataset.src || !pianoWa.buffer) {
        try {
          const resp = await fetch(audioPiano.dataset.src);
          if (!resp.ok) return false;
          const arr = await resp.arrayBuffer();
          if (reqGen !== playRequestGen) return false;
          const buf = await ctx.decodeAudioData(arr);
          if (reqGen !== playRequestGen) return false;
          pianoWa.buffer = buf;
          pianoWa.bufferUrl = audioPiano.dataset.src;
          pianoWa.duration = buf.duration || 0;
        } catch (_) {
          return false;
        }
      }
      return true;
    }
    return Boolean(audioPiano.dataset.src);
  }
  async function requestPlay() {
    unlockAudioContextSync();
    const song = getActiveSong();
    if (!song) return;
    if (practiceCtrl?.isCountInActive?.()) return;
    const reqGen = ++playRequestGen;
    const st = getActivePlaybackState();
    if (st.path === "compare_html" || !practiceCtrl) {
      await playActiveTransport();
      return;
    }
    const prepared = await prepareActiveTransportForCountIn(reqGen);
    if (reqGen !== playRequestGen) return;
    if (!prepared) return;
    practiceCtrl.startCountInThenPlay();
  }
  function stopAllPlayback(resetToStart = false) {
    if (resetToStart) pendingSwitchResume = null;
    // User-initiated stop ALWAYS takes priority over A-B wrapInProgress and Count-in
    if (midiPracticeMode === "follow" && followEval) {
      showFollowSummaryToastIfNeeded();
      if (resetToStart) {
        followEval.reset(0);
        updateMidiStatsUi();
      }
    }
    playRequestGen += 1;
    transportStarting = false;
    practiceCtrl?.cancelCountIn?.();
    practiceCtrl?.setWrapInProgress?.(false);
    stopMidiWait(resetToStart);
    stopRaf();
    stopStemNodes(resetToStart);
    stopPianoSampler(resetToStart);
    stopPianoWa(resetToStart);
    if (!audioPiano.paused) audioPiano.pause();
    if (!audioCompare.paused) audioCompare.pause();
    releaseWakeLock();
    if (resetToStart) {
      if (audioPiano.currentTime) audioPiano.currentTime = 0;
      if (audioCompare.currentTime) audioCompare.currentTime = 0;
      const dur =
        transportSource === "stems"
          ? stemDurationSec
          : getPianoDuration();
      updateTransportReadout(0, dur);
      resetCursorToStart();
      pianoRoll?.setTime(0, false);
      window.LyricsUI?.updateKaraokeTime?.(0);
      syncStatus.textContent = "跟隨：已停止";
    } else {
      const { t, mode } = getActiveTimeAndMode();
      pianoRoll?.setTime(timeToWholeNotes(t, mode), false);
      syncStatus.textContent = "跟隨：已暫停";
    }
  }

  async function ensureStemBuffers(song) {
    const resolved = resolveActiveStemsEntry(song, activeTransposeSemitones);
    if (!resolved.entry?.urls) return null;
    const reqSongId = song.song_id;
    const fullCacheKey = `${reqSongId}::${resolved.cacheKey}`;
    activeStemCacheKey = resolved.cacheKey;
    const reqGen = stemCacheGen;
    if (stemBufferCache[fullCacheKey]) return stemBufferCache[fullCacheKey];
    if (!audioCtx) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      audioCtx = new Ctx();
    }
    if (audioCtx.state !== "running") await audioCtx.resume();
    if (reqSongId !== activeSongId || reqGen !== stemCacheGen || resolved.cacheKey !== activeStemCacheKey) return null;
    stemLoading = true;
    if (stemStatus) stemStatus.textContent = "載入分軌中...";
    const ownedCreatedUrls = [];
    try {
      const urls = resolved.entry.urls;
      const keys = ["vocals", "piano", ...(urls.band ? ["band"] : [])];
      const loaded = {};
      const blobUrls = {};
      let ownsAllBlobUrls = true;
      let maxDur = 0;
      await Promise.all(
        keys.map(async (k) => {
          const resp = await fetch(urls[k]);
          if (!resp.ok) throw new Error(`${k} HTTP ${resp.status}`);
          const buf = await resp.arrayBuffer();
          if (typeof urls[k] === "string" && urls[k].startsWith("blob:")) {
            blobUrls[k] = urls[k];
            ownsAllBlobUrls = false;
          } else {
            const objUrl = URL.createObjectURL(new Blob([buf], { type: "audio/mpeg" }));
            blobUrls[k] = objUrl;
            ownedCreatedUrls.push(objUrl);
          }
          const audioBuf = await audioCtx.decodeAudioData(buf);
          loaded[k] = audioBuf;
          if (audioBuf.duration > maxDur) maxDur = audioBuf.duration;
        })
      );
      if (reqSongId !== activeSongId || reqGen !== stemCacheGen) {
        for (const u of ownedCreatedUrls) {
          try { URL.revokeObjectURL(u); } catch { /* ignore */ }
        }
        return null;
      }
      const entry = {
        vocals: loaded.vocals || null,
        piano: loaded.piano || null,
        band: loaded.band || null,
        blobUrls,
        ownedBlobUrls: ownsAllBlobUrls,
        media: null,
        duration: maxDur || resolved.entry.duration_s || song.stems?.duration_s || 0,
      };
      stemBufferCache[fullCacheKey] = entry;
      if (resolved.cacheKey !== activeStemCacheKey) {
        return null;
      }
      if (stemStatus) stemStatus.textContent = "";
      return entry;
    } catch (err) {
      for (const u of ownedCreatedUrls) {
        try { URL.revokeObjectURL(u); } catch { /* ignore */ }
      }
      if (reqSongId === activeSongId && reqGen === stemCacheGen && stemStatus) {
        stemStatus.textContent = `分軌載入失敗：${err.message}`;
      }
      return null;
    } finally {
      if (reqGen === stemCacheGen) {
        stemLoading = false;
      }
    }
  }

  async function ensureStemMediaNodes(entry) {
    if (entry.media) return entry.media;
    if (!audioCtx) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      audioCtx = new Ctx();
    }
    if (audioCtx.state !== "running") await audioCtx.resume();
    const media = {};
    const keys = ["vocals", "piano", "band"].filter((k) => entry.blobUrls?.[k]);
    await Promise.all(
      keys.map(async (k) => {
        const el = new Audio();
        el.preload = "auto";
        el.src = entry.blobUrls[k];
        el.preservesPitch = true;
        el.mozPreservesPitch = true;
        el.webkitPreservesPitch = true;
        if (el.readyState < 2) {
          await new Promise((resolve) => {
            let done = false;
            const finish = () => {
              if (done) return;
              done = true;
              clearTimeout(timer);
              el.removeEventListener("loadeddata", finish);
              el.removeEventListener("canplay", finish);
              el.removeEventListener("error", finish);
              resolve();
            };
            const timer = setTimeout(finish, 3000);
            el.addEventListener("loadeddata", finish, { once: true });
            el.addEventListener("canplay", finish, { once: true });
            el.addEventListener("error", finish, { once: true });
            el.load();
          });
        }
        const src = audioCtx.createMediaElementSource(el);
        const gain = audioCtx.createGain();
        src.connect(gain);
        gain.connect(audioCtx.destination);
        media[k] = { el, src, gain };
      })
    );
    entry.media = media;
    return media;
  }

  function seekMediaElement(el, targetSec) {
    if (Math.abs((el.currentTime || 0) - targetSec) <= 0.02) return Promise.resolve();
    return new Promise((resolve) => {
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        el.removeEventListener("seeked", finish);
        resolve();
      };
      const timer = setTimeout(finish, 500);
      el.addEventListener("seeked", finish, { once: true });
      el.currentTime = targetSec;
    });
  }

  function transportTick() {
    // Check A-B loop wrap BEFORE any automatic ended/duration stop checks
    if (practiceCtrl?.checkAbLoopWrap?.(getActivePlaybackState())) {
      rafId = requestAnimationFrame(transportTick);
      return;
    }
    if (activeAudioMode === "midi_wait") {
      if (!waitPlaying || !waitEngine) { rafId = null; return; }
      if (isCountInBlockingWait()) {
        // Strictly freeze Wait Engine during Count-in and pre-downbeat tail (never call advance(0))
        lastWaitTickMs = performance.now();
        rafId = requestAnimationFrame(transportTick);
        return;
      }
      const nowMs = performance.now();
      const dtSec = Math.min(0.05, Math.max(0, (nowMs - lastWaitTickMs) / 1000));
      lastWaitTickMs = nowMs;
      const startCtxGuard = waitStartCtxTime;
      waitStartCtxTime = 0;

      const res = waitEngine.advance(dtSec, { rate: getSpeed(), abEndSec: null });
      if (res.triggerAccomp && res.triggerAccomp.length > 0 && pianoSampler?.isLoaded?.()) {
        const ctx = unlockAudioContextSync();
        if (ctx) {
          const effStartCtx = startCtxGuard > 0 ? Math.max(ctx.currentTime + 0.005, startCtxGuard) : ctx.currentTime + 0.005;
          pianoSampler.triggerNotes(res.triggerAccomp, {
            audioCtx: ctx,
            bpm: getActiveBpm(),
            rate: getSpeed(),
            anchorSec: res.acompAnchorSec,
            startAtCtxTime: startCtxGuard > 0 ? startCtxGuard : null,
          });
          lastAccompTriggerCtxTime = effStartCtx;
        }
      }
      const dur = getPianoDuration();
      updateTransportReadout(res.currentSec, dur);
      syncVisualsToTime(res.currentSec, "piano", true);
      syncMidiOverlayToRoll(res.waitingMidis);
      if (!practiceCtrl?.isWrapInProgress?.() && res.ended) {
        if (!practiceCtrl?.handleEndedForLoop?.(getActivePlaybackState())) {
          stopAllPlayback(true);
          return;
        }
      }
      rafId = requestAnimationFrame(transportTick);
      return;
    }
    if (activeAudioMode === "stems") {
      if (!stemPlaying) { rafId = null; return; }
      const cur = getStemCurrentTime();
      if (!practiceCtrl?.isWrapInProgress?.() && (stemMasterEl?.ended || cur >= stemDurationSec - (stemMasterEl ? 0.02 : 0))) {
        if (!practiceCtrl?.handleEndedForLoop?.(getActivePlaybackState())) {
          stopAllPlayback(true);
          return;
        }
      }
      if (stemMediaActive && stemMasterEl) {
        for (const n of Object.values(stemMediaActive)) {
          if (!n?.el || n.el === stemMasterEl || n.el.paused) continue;
          if (Math.abs((n.el.currentTime || 0) - cur) > 0.045) {
            try { n.el.currentTime = cur; } catch { /* ignore */ }
          }
        }
      }
      updateTransportReadout(cur, stemDurationSec);
      syncVisualsToTime(cur, "compare", true);
    } else if (activeAudioMode === "piano" && pianoSampler?.isPlaying?.()) {
      const cur = pianoSampler.getCurrentTime();
      const dur = pianoSampler.getDuration() || getPianoDuration();
      if (!practiceCtrl?.isWrapInProgress?.() && dur > 0 && cur >= dur - 0.02) {
        if (!practiceCtrl?.handleEndedForLoop?.(getActivePlaybackState())) {
          stopAllPlayback(true);
          return;
        }
      }
      updateTransportReadout(cur, dur);
      syncVisualsToTime(cur, "piano", true);
    } else if (activeAudioMode === "piano" && pianoWa.playing) {
      const cur = getPianoWaCurrentTime();
      if (!practiceCtrl?.isWrapInProgress?.() && pianoWa.duration > 0 && cur >= pianoWa.duration - 0.02) {
        if (!practiceCtrl?.handleEndedForLoop?.(getActivePlaybackState())) {
          stopAllPlayback(true);
          return;
        }
      }
      updateTransportReadout(cur, pianoWa.duration || 0);
      syncVisualsToTime(cur, "piano", true);
    } else {
      const el = activeAudioMode === "compare" ? audioCompare : audioPiano;
      if (!el || el.paused || el.ended) { rafId = null; return; }
      const cur = el.currentTime || 0;
      updateTransportReadout(cur, el.duration || 0);
      syncVisualsToTime(cur, activeAudioMode, true);
    }
    if (midiPracticeMode === "follow" && followEval && isCurrentlyPlaying()) {
      const scoreSec = getUnifiedScoreSec(getActivePlaybackState());
      if (scoreSec !== null) {
        followEval.advance(scoreSec, getSpeed());
        updateMidiStatsUi();
      }
    }
    rafId = requestAnimationFrame(transportTick);
  }

  function startStemBufferSources(bufs, off, rate, startAtCtxTime = null) {
    const t0 =
      typeof startAtCtxTime === "number" && startAtCtxTime > audioCtx.currentTime + 0.005
        ? startAtCtxTime
        : audioCtx.currentTime + 0.03;
    const sources = {};
    const gains = {};
    for (const k of ["vocals", "piano", "band"]) {
      if (!bufs[k]) continue;
      const src = audioCtx.createBufferSource();
      const gain = audioCtx.createGain();
      src.buffer = bufs[k];
      src.playbackRate.value = rate;
      src.connect(gain);
      gain.connect(audioCtx.destination);
      src.start(t0, off);
      sources[k] = src;
      gains[k] = gain;
    }
    stemSources = sources;
    stemGains = gains;
    stemOffsetSec = off;
    stemStartCtxTime = t0;
    stemPlaying = true;
    activeAudioMode = "stems";
    applyStemGains();
    syncStatus.textContent = "▶ 跟隨分軌混音";
    stopRaf();
    rafId = requestAnimationFrame(transportTick);
    acquireWakeLock();
  }

  async function startStemPlayback(song, offsetSec, startAtCtxTime = null) {
    if (!song?.stems || stemLoading) return;
    stopStemNodes(false);
    const seq = ++stemStartSeq;
    if (!audioPiano.paused) audioPiano.pause();
    if (!audioCompare.paused) audioCompare.pause();
    const bufs = await ensureStemBuffers(song);
    if (!bufs || seq !== stemStartSeq) return;
    if (audioCtx.state !== "running") await audioCtx.resume();
    if (seq !== stemStartSeq) return;
    stemDurationSec = bufs.duration;
    stemRate = getSpeed();
    const off = Math.max(0, Math.min(Math.max(0, stemDurationSec - 0.05), offsetSec || 0));

    if (Math.abs(stemRate - 1.0) < 0.001 || stemMediaFallback) {
      startStemBufferSources(bufs, off, stemRate, startAtCtxTime);
      return;
    }

    let activeList = [];
    try {
      const media = await ensureStemMediaNodes(bufs);
      if (seq !== stemStartSeq) return;
      activeList = ["vocals", "piano", "band"].map((k) => media[k]).filter(Boolean);
      if (!activeList.length) return;
      for (const n of activeList) {
        n.el.preservesPitch = true;
        n.el.mozPreservesPitch = true;
        n.el.webkitPreservesPitch = true;
        n.el.playbackRate = stemRate;
      }
      await Promise.all(activeList.map((n) => seekMediaElement(n.el, off)));
      if (seq !== stemStartSeq) return;
      stemMediaActive = media;
      stemMasterEl = activeList[0].el;
      stemGains = {
        vocals: media.vocals?.gain || null,
        piano: media.piano?.gain || null,
        band: media.band?.gain || null,
      };
      applyStemGains();
      await Promise.all(activeList.map((n) => n.el.play()));
    } catch (_err) {
      for (const n of activeList) {
        try { n.el.pause(); } catch { /* ignore */ }
      }
      if (seq !== stemStartSeq) return;
      stemMediaActive = null;
      stemMasterEl = null;
      if (checkShouldFallbackStemMedia({ playRejected: true, startTime: off, currentTimeAfterDelay: off })) {
        stemMediaFallback = true;
        showStemMediaFallbackToastOnce();
        startStemBufferSources(bufs, off, stemRate);
      }
      return;
    }

    if (seq !== stemStartSeq) {
      for (const n of activeList) {
        try { n.el.pause(); } catch { /* ignore */ }
      }
      return;
    }
    stemOffsetSec = off;
    stemPlaying = true;
    activeAudioMode = "stems";
    syncStatus.textContent = "▶ 跟隨分軌混音";
    stopRaf();
    rafId = requestAnimationFrame(transportTick);
    acquireWakeLock();

    const checkSeq = stemStartSeq;
    const master = activeList[0].el;
    const startPos = master.currentTime || off;
    stemFallbackTimer = setTimeout(() => {
      stemFallbackTimer = null;
      if (checkSeq !== stemStartSeq || !stemPlaying || stemMediaFallback) return;
      const curAfter = master.currentTime || 0;
      if (
        checkShouldFallbackStemMedia({
          playRejected: false,
          startTime: startPos,
          currentTimeAfterDelay: curAfter,
        })
      ) {
        stemMediaFallback = true;
        showStemMediaFallbackToastOnce();
        stopStemNodes(false);
        stemOffsetSec = off;
        startStemPlayback(song, off);
      }
    }, 300);
  }

  async function playActiveTransport(opts = {}) {
    const startAtCtxTime = opts && typeof opts.startAtCtxTime === "number" ? opts.startAtCtxTime : null;
    unlockAudioContextSync();
    const song = getActiveSong();
    if (!song) return;

    if (midiPracticeMode === "wait") {
      ensureMidiPracticeEnginesSynced(waitEngine ? waitEngine.getCurrentTime() : 0);
      if (!waitEngine) return;
      if (transportSource === "stems") {
        const curAudioSec = getStemCurrentTime();
        const wn = timeToWholeNotes(curAudioSec, "compare");
        const bpm = getActiveBpm();
        const targetPianoSec = window.PianoSampler?.wnToPianoSec
          ? window.PianoSampler.wnToPianoSec(wn, bpm)
          : Math.max(0, wn * (240 / bpm));
        stopStemNodes(false);
        transportSource = "piano";
        highlightPresetButtons();
        waitEngine.seekToSec(targetPianoSec);
      }
      stopPianoSampler(false);
      stopPianoWa(false);
      if (!audioPiano.paused) audioPiano.pause();
      if (!audioCompare.paused) audioCompare.pause();
      if (handPracticeMode !== "both" && canUseSingleHandSplit() && pianoSampler && !pianoSampler.isLoaded()) {
        const ctx = unlockAudioContextSync();
        if (ctx) {
          try {
            if (ctx.state !== "running") await ctx.resume();
            await pianoSampler.ensureLoaded(ctx);
          } catch (_) { /* ignore */ }
        }
      }
      activeAudioMode = "midi_wait";
      waitStartCtxTime = startAtCtxTime || 0;
      waitPlaying = true;
      lastWaitTickMs = performance.now();
      syncStatus.textContent = "⏸ Wait 跟彈中";
      stopRaf();
      rafId = requestAnimationFrame(transportTick);
      acquireWakeLock();
      syncMidiOverlayToRoll();
      return;
    }

    if (midiPracticeMode === "follow" && followEval && !isCurrentlyPlaying()) {
      const startScoreSec = getUnifiedScoreSec(getActivePlaybackState());
      if (startScoreSec !== null) {
        followEval.reset(startScoreSec);
        updateMidiStatsUi();
      }
    }

    const myGen = ++playRequestGen;
    transportStarting = true;
    try {
    const resolvedStems = resolveActiveStemsEntry(song, activeTransposeSemitones);
    if (transportSource === "stems" && resolvedStems.entry) {
      stopPianoSampler(false);
      stopPianoWa(false);
      if (!stemPlaying) await startStemPlayback(song, stemOffsetSec, startAtCtxTime);
    } else if (shouldUseScoreSampler()) {
      stopStemNodes(false);
      stopPianoWa(false);
      if (!audioPiano.paused) audioPiano.pause();
      if (!audioCompare.paused) audioCompare.pause();
      await startPianoSamplerPlayback(samplerOffsetSec, getSpeed(), startAtCtxTime);
    } else if (audioPiano.dataset.src) {
      const url = audioPiano.dataset.src;
      stopStemNodes(false);
      stopPianoSampler(false);
      if (!audioCompare.paused) audioCompare.pause();
      if (pianoWa.useFallback || audioPiano.error) {
        await startPianoWaPlayback(url, pianoWa.offsetSec, getSpeed(), startAtCtxTime);
        return;
      }
      if (pianoWa.fallbackTimer !== null) {
        clearTimeout(pianoWa.fallbackTimer);
        pianoWa.fallbackTimer = null;
      }
      audioPiano.preservesPitch = true;
      audioPiano.playbackRate = getSpeed();
      activeAudioMode = "piano";
      const startPos = audioPiano.currentTime || 0;
      try {
        await audioPiano.play();
      } catch (err) {
        if (myGen !== playRequestGen || err?.name === "AbortError") {
          try { audioPiano.pause(); } catch { /* ignore */ }
          return;
        }
        pianoWa.useFallback = true;
        try { audioPiano.pause(); } catch { /* ignore */ }
        await startPianoWaPlayback(url, startPos, getSpeed());
        return;
      }
      if (myGen !== playRequestGen || shouldUseScoreSampler() || transportSource !== "piano") {
        try { audioPiano.pause(); } catch { /* ignore */ }
        return;
      }
      const checkSeq = pianoWa.seq;
      pianoWa.fallbackTimer = setTimeout(() => {
        pianoWa.fallbackTimer = null;
        if (
          myGen !== playRequestGen ||
          checkSeq !== pianoWa.seq ||
          activeAudioMode !== "piano" ||
          pianoWa.playing ||
          shouldUseScoreSampler() ||
          transportSource !== "piano"
        ) {
          return;
        }
        const curAfter = audioPiano.currentTime || 0;
        if (
          audioPiano.paused ||
          checkShouldFallbackStemMedia({
            playRejected: false,
            startTime: startPos,
            currentTimeAfterDelay: curAfter,
          })
        ) {
          pianoWa.useFallback = true;
          try { audioPiano.pause(); } catch { /* ignore */ }
          startPianoWaPlayback(url, startPos, getSpeed());
        }
      }, 400);
    }
    } finally {
      if (myGen === playRequestGen) transportStarting = false;
    }
  }

  function pauseActiveTransport() {
    playRequestGen += 1;
    transportStarting = false;
    practiceCtrl?.cancelCountIn?.();
    practiceCtrl?.setWrapInProgress?.(false);
    if (waitPlaying) {
      stopMidiWait(false);
      if (waitEngine) {
        pianoRoll?.setTime(timeToWholeNotes(waitEngine.getCurrentTime(), "piano"), false);
      }
      syncStatus.textContent = "跟隨：已暫停";
    } else if (stemPlaying) {
      stopRaf();
      stopStemNodes(false);
      pianoRoll?.setTime(timeToWholeNotes(stemOffsetSec, "compare"), false);
      syncStatus.textContent = "跟隨：已暫停";
    } else if (pianoSampler?.isPlaying?.()) {
      stopRaf();
      stopPianoSampler(false);
      pianoRoll?.setTime(timeToWholeNotes(samplerOffsetSec, "piano"), false);
      syncStatus.textContent = "跟隨：已暫停";
    } else if (pianoWa.playing) {
      stopRaf();
      stopPianoWa(false);
      pianoRoll?.setTime(timeToWholeNotes(pianoWa.offsetSec, "piano"), false);
      syncStatus.textContent = "跟隨：已暫停";
    } else if (!audioPiano.paused) {
      audioPiano.pause();
      pianoRoll?.setTime(timeToWholeNotes(audioPiano.currentTime || 0, "piano"), false);
    } else if (!audioCompare.paused) {
      audioCompare.pause();
      pianoRoll?.setTime(timeToWholeNotes(audioCompare.currentTime || 0, "compare"), false);
    }
    releaseWakeLock();
  }

  function seekActiveTransport(targetSec) {
    const song = getActiveSong();
    if (!song) return;
    if (midiPracticeMode === "wait" && waitEngine) {
      const dur = getPianoDuration();
      const clamped = Math.max(0, Math.min(dur || targetSec, targetSec));
      // Preserve waitPlaying so A-B loop wrap (fromLoop: true) & playing seek continue seamlessly
      waitEngine.seekToSec(clamped);
      pianoSampler?.stopAllVoices?.();
      lastWaitTickMs = performance.now();
      updateTransportReadout(clamped, dur);
      syncVisualsToTime(clamped, "piano", waitPlaying);
      syncMidiOverlayToRoll();
      return;
    }
    const resolvedStems = resolveActiveStemsEntry(song, activeTransposeSemitones);
    if (transportSource === "stems" && resolvedStems.entry) {
      const clamped = Math.max(0, Math.min(stemDurationSec || 0, targetSec));
      stemOffsetSec = clamped;
      updateTransportReadout(clamped, stemDurationSec);
      syncVisualsToTime(clamped, "compare", stemPlaying);
      if (stemPlaying) startStemPlayback(song, clamped);
    } else if (shouldUseScoreSampler()) {
      const dur = getPianoDuration();
      const clamped = Math.max(0, Math.min(dur || targetSec, targetSec));
      const wasPlaying = pianoSampler.isPlaying();
      samplerOffsetSec = clamped;
      pianoWa.offsetSec = clamped;
      if (audioPiano.dataset.src) {
        try { audioPiano.currentTime = clamped; } catch { /* ignore */ }
      }
      updateTransportReadout(clamped, dur);
      syncVisualsToTime(clamped, "piano", wasPlaying);
      if (wasPlaying) startPianoSamplerPlayback(clamped, getSpeed());
    } else if (audioPiano.dataset.src) {
      if (pianoWa.useFallback || pianoWa.playing) {
        const dur = pianoWa.duration || audioPiano.duration || 0;
        const clamped = Math.max(0, Math.min(dur || targetSec, targetSec));
        pianoWa.offsetSec = clamped;
        samplerOffsetSec = clamped;
        updateTransportReadout(clamped, dur);
        syncVisualsToTime(clamped, "piano", pianoWa.playing);
        if (pianoWa.playing) startPianoWaPlayback(audioPiano.dataset.src, clamped, getSpeed());
      } else {
        const dur = audioPiano.duration || 0;
        const clamped = Math.max(0, Math.min(dur || targetSec, targetSec));
        audioPiano.currentTime = clamped;
        samplerOffsetSec = clamped;
        updateTransportReadout(clamped, dur);
        syncVisualsToTime(clamped, "piano", !audioPiano.paused);
      }
    }
    if (midiPracticeMode === "follow" && followEval) {
      const scoreSec = getUnifiedScoreSec({
        t: targetSec,
        mode: transportSource === "stems" ? "compare" : "piano",
        path: "",
      });
      if (scoreSec !== null) {
        followEval.reset(scoreSec);
        updateMidiStatsUi();
      }
    }
  }

  function isCurrentlyPlaying() {
    return (
      waitPlaying ||
      stemPlaying ||
      Boolean(pianoSampler?.isPlaying?.()) ||
      pianoWa.playing ||
      !audioPiano.paused ||
      !audioCompare.paused
    );
  }

  btnPlay?.addEventListener("click", () => {
    btnPlay.blur();
    unlockAudioContextSync();
    requestPlay().catch((err) => {
      window.LyricsUI?.showToast?.(`播放失敗：${err?.message || err}`, "error", 5000);
    });
  });
  btnPause?.addEventListener("click", () => { btnPause.blur(); pauseActiveTransport(); });
  btnStop?.addEventListener("click", () => { btnStop.blur(); stopAllPlayback(true); });
  transportSeek?.addEventListener("change", () => {
    const dur =
      transportSource === "stems"
        ? stemDurationSec
        : getPianoDuration();
    if (dur > 0) {
      const target = (Number(transportSeek.value) / 1000) * dur;
      practiceCtrl?.notifyExternalSeek?.(target);
      seekActiveTransport(target);
    }
  });
  speedSelect?.addEventListener("change", () => {
    const spd = getSpeed();
    practiceCtrl?.notifyExternalSeek?.(getActivePlaybackState().t);
    audioPiano.preservesPitch = true;
    audioCompare.preservesPitch = true;
    audioPiano.playbackRate = spd;
    audioCompare.playbackRate = spd;
    const focusSpd = document.getElementById("stand-focus-speed-select");
    if (focusSpd) focusSpd.value = String(spd);
    if (pianoSampler?.isPlaying?.()) {
      pianoSampler.setRate(spd);
    } else if (pianoWa.playing && audioPiano.dataset.src) {
      startPianoWaPlayback(audioPiano.dataset.src, getPianoWaCurrentTime(), spd);
    } else if (stemPlaying) {
      if (stemMediaActive && Math.abs(spd - 1.0) >= 0.001) {
        stemRate = spd;
        for (const n of Object.values(stemMediaActive)) {
          if (n?.el) n.el.playbackRate = spd;
        }
      } else {
        const song = getActiveSong();
        const cur = getStemCurrentTime();
        if (song) startStemPlayback(song, cur);
      }
    }
  });

  [sliderVocals, sliderPiano, sliderBand].forEach((sl) =>
    sl?.addEventListener("input", () => {
      applyStemGains();
      highlightPresetButtons();
      persistTransportPrefs();
    })
  );

  function highlightPresetButtons() {
    stemPresets?.querySelectorAll("button").forEach((btn) => {
      const mode = btn.dataset.mode;
      const isMatch =
        mode === "piano"
          ? transportSource === "piano"
          : transportSource === "stems" &&
            String(sliderVocals?.value) === btn.dataset.v &&
            String(sliderPiano?.value) === btn.dataset.p &&
            String(sliderBand?.value) === btn.dataset.b;
      btn.classList.toggle("active", isMatch);
    });
  }
  async function requestShiftedStemsOnServer(song, semitones) {
    if (OFFLINE_PWA || !song?.song_id || !semitones) return;
    const inflightKey = `${song.song_id}::${semitones}`;
    if (stemShiftInFlight.has(inflightKey)) return;
    stemShiftInFlight.add(inflightKey);
    if (stemStatus) stemStatus.textContent = "正在產生白鍵變調分軌...";
    try {
      const resp = await fetch("/api/stems/shift", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ song_id: song.song_id, semitones }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        if (song.song_id === activeSongId && stemStatus) {
          stemStatus.textContent = data.error || `白鍵變調分軌失敗 (HTTP ${resp.status})`;
        }
        return;
      }
      if (song.stems) {
        song.stems.shifted = song.stems.shifted || {};
        song.stems.shifted[String(semitones)] = {
          semitones: data.semitones,
          duration_s: data.duration_s,
          has_band: data.has_band,
          urls: data.urls,
        };
      }
      if (song.song_id === activeSongId) {
        if (stemStatus && stemStatus.textContent === "正在產生白鍵變調分軌...") {
          stemStatus.textContent = "";
        }
        if (preferredTransportSource === "stems" && !isCurrentlyPlaying() && handPracticeMode === "both") {
          transportSource = "stems";
        }
        renderTransportBar(song, activeTransposeSemitones);
      }
    } catch (err) {
      if (song.song_id === activeSongId && stemStatus) {
        stemStatus.textContent = `白鍵變調分軌失敗：${err.message}`;
      }
    } finally {
      stemShiftInFlight.delete(inflightKey);
    }
  }
  function renderTransportBar(song, transposeSemitones = 0) {
    const hasOrigStems = Boolean(song?.stems?.urls);
    const resolved = resolveActiveStemsEntry(song, transposeSemitones);
    const canPlayStems = Boolean(resolved.entry?.urls);
    activeStemCacheKey = resolved.cacheKey;
    if (stemExtractBar) stemExtractBar.classList.toggle("hidden", hasOrigStems || !song);
    if (bandSliderRow) bandSliderRow.classList.toggle("hidden", !(resolved.entry?.has_band ?? song?.stems?.has_band));
    if (!canPlayStems && transportSource === "stems") {
      if (stemPlaying) stopStemNodes(false);
      transportSource = "piano";
    }
    stemPresets?.querySelectorAll('button[data-mode="stems"]').forEach((btn) => {
      btn.disabled = !canPlayStems;
      btn.title = !hasOrigStems
        ? "請先點右側「補抽練習分軌」"
        : resolved.pendingShift
        ? OFFLINE_PWA
          ? "此曲包未含白鍵變調分軌（請於電腦版勾選「含白鍵版」後重新匯出）"
          : "正在產生白鍵變調分軌..."
        : "";
    });
    if (hasOrigStems && resolved.pendingShift && !OFFLINE_PWA) {
      requestShiftedStemsOnServer(song, resolved.shiftSemitones);
    }
    if (transportSource === "stems" && canPlayStems) {
      stemDurationSec = resolved.entry.duration_s || song.stems.duration_s || stemDurationSec || 0;
      if (!stemPlaying) updateTransportReadout(stemOffsetSec, stemDurationSec);
    } else if (!isCurrentlyPlaying()) {
      const curP = shouldUseScoreSampler() ? samplerOffsetSec : (audioPiano.currentTime || 0);
      updateTransportReadout(curP, getPianoDuration());
    }
    applyStemGains();
    highlightPresetButtons();
  }

  stemPresets?.querySelectorAll("button").forEach((btn) => {
    btn.addEventListener("click", () => {
      const song = getActiveSong();
      if (!song || btn.disabled) return;
      const mode = btn.dataset.mode;
      if (mode === "piano") {
        const wasPlaying = isCurrentlyPlaying();
        const switchingFromStems = transportSource !== "piano";
        let targetPianoSec = getActivePlaybackState().t;
        if (switchingFromStems) {
          const curAudioSec = getStemCurrentTime();
          const wn = timeToWholeNotes(curAudioSec, "compare");
          const bpm = currentSyncMap?.bpm || 120;
          targetPianoSec = window.PianoSampler?.wnToPianoSec
            ? window.PianoSampler.wnToPianoSec(wn, bpm)
            : Math.max(0, wn * (240 / bpm));
          stopStemNodes(false);
          stopRaf();
          samplerOffsetSec = targetPianoSec;
          pianoWa.offsetSec = targetPianoSec;
          if (audioPiano.dataset.src) {
            try { audioPiano.currentTime = targetPianoSec; } catch { /* ignore */ }
          }
        }
        transportSource = "piano";
        preferredTransportSource = "piano";
        persistTransportPrefs();
        highlightPresetButtons();
        if (switchingFromStems) {
          updateTransportReadout(targetPianoSec, getPianoDuration());
          syncVisualsToTime(targetPianoSec, "piano", wasPlaying);
          practiceCtrl?.notifyExternalSeek?.(targetPianoSec);
          if (wasPlaying) {
            unlockAudioContextSync();
            playActiveTransport();
          }
        }
      } else {
        const wasPlaying = isCurrentlyPlaying();
        const switchingFromPiano = transportSource !== "stems";
        if (switchingFromPiano) {
          const curPianoSec = getActivePlaybackState().t;
          const wn = timeToWholeNotes(curPianoSec, "piano");
          stemOffsetSec = wnToAudioSeconds(wn);
          stopPianoSampler(false);
          stopPianoWa(false);
          if (!audioPiano.paused) audioPiano.pause();
          stopRaf();
          if (handPracticeMode !== "both") {
            handPracticeMode = "both";
            syncHandPracticeUi();
            rebuildMidiPracticeEngines({ preserveSec: curPianoSec });
          }
        }
        if (sliderVocals) sliderVocals.value = btn.dataset.v;
        if (sliderPiano) sliderPiano.value = btn.dataset.p;
        if (sliderBand) sliderBand.value = btn.dataset.b;
        applyStemGains();
        transportSource = "stems";
        preferredTransportSource = "stems";
        persistTransportPrefs();
        highlightPresetButtons();
        if (switchingFromPiano) {
          updateTransportReadout(stemOffsetSec, stemDurationSec || getPianoDuration());
          syncVisualsToTime(stemOffsetSec, "compare", wasPlaying);
          practiceCtrl?.notifyExternalSeek?.(stemOffsetSec);
          if (wasPlaying) {
            unlockAudioContextSync();
            startStemPlayback(song, stemOffsetSec);
          }
        }
      }
    });
  });

  practiceHandGroup?.querySelectorAll("button[data-hand]").forEach((btn) => {
    btn.addEventListener("click", () => {
      btn.blur();
      setHandPracticeMode(btn.dataset.hand);
    });
  });
  standFocusHandBtn?.addEventListener("click", () => {
    standFocusHandBtn.blur();
    const order = ["both", "lh", "rh"];
    const next = order[(order.indexOf(handPracticeMode) + 1) % order.length];
    setHandPracticeMode(next);
  });

  extractStemsBtn?.addEventListener("click", async () => {
    if (OFFLINE_PWA) return;
    const song = getActiveSong();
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
        closeDrawers();
        drawerQueue?.classList.remove("hidden");
        await pollJobs();
      }
    } catch (err) {
      if (stemExtractMsg) stemExtractMsg.textContent = `連線失敗：${err.message}`;
    } finally {
      extractStemsBtn.disabled = false;
    }
  });

  // Native verification audio events (inside collapsed verify panel)
  audioPiano.addEventListener("loadedmetadata", () => {
    if (transportSource === "piano" && !stemPlaying) {
      updateTransportReadout(audioPiano.currentTime || 0, audioPiano.duration || 0);
    }
  });
  audioPiano.addEventListener("play", () => {
    if (shouldUseScoreSampler() && (pianoSampler?.isPlaying?.() || transportStarting)) {
      try { audioPiano.pause(); } catch { /* ignore */ }
      return;
    }
    if (waitPlaying) stopMidiWait(false);
    if (stemPlaying) stopStemNodes(false);
    if (pianoSampler?.isPlaying?.()) stopPianoSampler(false);
    if (handPracticeMode !== "both") {
      handPracticeMode = "both";
      syncHandPracticeUi();
      rebuildMidiPracticeEngines({ preserveSec: audioPiano.currentTime || 0 });
    }
    if (!audioCompare.paused) audioCompare.pause();
    activeAudioMode = "piano";
    syncStatus.textContent = "▶ 跟隨合成音色";
    stopRaf();
    rafId = requestAnimationFrame(transportTick);
    acquireWakeLock();
  });
  audioPiano.addEventListener("pause", () => {
    if (isCurrentlyPlaying() || transportStarting) return;
    if (activeAudioMode === "piano") { stopRaf(); syncStatus.textContent = "跟隨：已暫停"; }
    releaseWakeLock();
  });
  audioPiano.addEventListener("ended", () => {
    if (activeAudioMode === "piano") {
      if (practiceCtrl?.handleEndedForLoop?.(getActivePlaybackState())) return;
      stopAllPlayback(true);
    }
  });
  audioPiano.addEventListener("seeked", () => {
    if (activeAudioMode === "midi_wait") return;
    practiceCtrl?.setWrapInProgress?.(false);
    syncVisualsToTime(audioPiano.currentTime || 0, "piano", !audioPiano.paused);
  });

  audioCompare.addEventListener("play", () => {
    if (waitPlaying) stopMidiWait(false);
    if (stemPlaying) stopStemNodes(false);
    if (pianoSampler?.isPlaying?.()) stopPianoSampler(false);
    if (!audioPiano.paused) audioPiano.pause();
    activeAudioMode = "compare";
    syncStatus.textContent = "▶ 跟隨 compare.wav";
    stopRaf();
    rafId = requestAnimationFrame(transportTick);
    acquireWakeLock();
  });
  audioCompare.addEventListener("pause", () => {
    if (activeAudioMode === "compare") { stopRaf(); syncStatus.textContent = "跟隨：已暫停"; }
    if (!isCurrentlyPlaying()) releaseWakeLock();
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      if (isCurrentlyPlaying()) acquireWakeLock();
    } else {
      releaseWakeLock();
    }
  });
  audioCompare.addEventListener("ended", () => {
    if (activeAudioMode === "compare") stopAllPlayback(true);
  });
  audioCompare.addEventListener("seeked", () => syncVisualsToTime(audioCompare.currentTime || 0, "compare", !audioCompare.paused));

  // Single bubble-phase keyboard & Bluetooth pedal handler
  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const activeEl = document.activeElement;
    if (
      activeEl &&
      (["INPUT", "SELECT", "TEXTAREA"].includes(activeEl.tagName) || activeEl.isContentEditable)
    ) {
      return;
    }
    if (e.code === "Escape") {
      const pop = document.getElementById("lyric-popover");
      const renameM = document.getElementById("rename-modal");
      const lanM = document.getElementById("lan-share-modal");
      if (pop && !pop.classList.contains("hidden")) {
        pop.classList.add("hidden");
      } else if (renameM && !renameM.classList.contains("hidden")) {
        renameM.classList.add("hidden");
      } else if (deleteModal && !deleteModal.classList.contains("hidden")) {
        pendingDeleteId = null;
        deleteModal.classList.add("hidden");
      } else if (lanM && !lanM.classList.contains("hidden")) {
        lanM.classList.add("hidden");
      } else if (downloadMenu && !downloadMenu.classList.contains("hidden")) {
        downloadMenu.classList.add("hidden");
      } else if (practiceCtrl?.isFocusMode?.()) {
        practiceCtrl.exitFocusMode();
      } else {
        stopAllPlayback(true);
      }
      return;
    }
    if (e.code === "Tab" && midiPracticeMode === "wait" && waitPlaying && waitEngine?.getState?.().waiting) {
      e.preventDefault();
      skipWaitStep();
      return;
    }
    if (e.code === "Space") {
      if (activeEl && activeEl.tagName === "BUTTON") return; // Preserve native button Space activation
      e.preventDefault();
      if (isCurrentlyPlaying() || practiceCtrl?.isCountInActive?.()) pauseActiveTransport();
      else requestPlay();
    } else if (e.code === "PageUp" || e.code === "PageDown") {
      if (osmdWrap) {
        e.preventDefault();
        const delta = Math.max(120, Math.round(osmdWrap.clientHeight * 0.8));
        osmdWrap.scrollTop += e.code === "PageDown" ? delta : -delta;
        practiceCtrl?.onManualScroll?.();
      }
    } else if (e.code === "ArrowLeft" || e.code === "ArrowRight") {
      e.preventDefault();
      const cur = getActivePlaybackState().t;
      const target = e.code === "ArrowLeft" ? cur - 5 : cur + 5;
      practiceCtrl?.notifyExternalSeek?.(target);
      seekActiveTransport(target);
    } else if (e.key === "[") {
      practiceCtrl?.handleMeasurePointShortcut?.("A");
    } else if (e.key === "]") {
      practiceCtrl?.handleMeasurePointShortcut?.("B");
    } else if (e.key === "l" || e.key === "L") {
      practiceCtrl?.toggleAbLoop?.();
    } else if (e.key === "c" || e.key === "C") {
      practiceCtrl?.toggleCountIn?.();
    } else if (e.key === "f" || e.key === "F") {
      practiceCtrl?.toggleFocusMode?.();
    }
  });

  // ---- Preview Mode, Stage Layout & Zoom ----
  function applyPreviewMode() {
    const isOsmd = previewMode === "osmd";
    const isJianpu = previewMode === "jianpu";
    const isInteractive = isOsmd || isJianpu;
    const showSheet = stageLayout !== "piano";
    const showPiano = stageLayout !== "sheet";
    modeOsmdBtn.classList.toggle("active", isOsmd);
    modeJianpuBtn?.classList.toggle("active", isJianpu);
    modePdfBtn.classList.toggle("active", !isInteractive);
    osmdWrap.classList.toggle("hidden", !isInteractive);
    pdfWrap.classList.toggle("hidden", isInteractive);
    osmdContainer.classList.toggle("hidden", !isOsmd);
    jianpuContainer?.classList.toggle("hidden", !isJianpu);
    sheetModeGroup?.classList.toggle("hidden", !showSheet);
    sheetThemeGroup?.classList.toggle("hidden", !showSheet || !isInteractive);
    zoomCtlWrap?.classList.toggle("hidden", !showSheet || !isInteractive);
    syncStatus?.classList.toggle("hidden", !showSheet || !isInteractive);
    osmdControls.classList.toggle("hidden", !showSheet || !isInteractive);
    jianpuSystemSelect?.classList.toggle("hidden", !showSheet || !isJianpu);
    jianpuPrintBtn?.classList.toggle("hidden", !showSheet || !isJianpu);
    pdfControls.classList.toggle("hidden", !showSheet || isInteractive);
    pianoControls?.classList.toggle("hidden", !showPiano);
  }
  function renderPendingJianpuIfNeeded() {
    if (!jianpuView || !currentXmlText || stageLayout === "piano" || previewMode !== "jianpu") return;
    const widthNow = jianpuContainer?.clientWidth || 0;
    const targetKey = `${currentXmlKey}|${jianpuSystem}|${zoomPct}|${Math.round(widthNow / 24)}`;
    if (jianpuRenderedKey === targetKey) return;
    const token = renderToken;
    try {
      jianpuView.setOptions({ system: jianpuSystem, zoom: zoomPct / 100 });
      jianpuView.setScore(currentXmlText);
      jianpuView.render();
      jianpuRenderedKey = targetKey;
      jianpuLastWidth = widthNow;
      osmdStatus.classList.add("hidden");
      syncStatus.textContent = "跟隨：就緒";
      if (practiceNotifiedXmlKey !== currentXmlKey) {
        practiceNotifiedXmlKey = currentXmlKey;
        practiceCtrl?.onScoreRendered?.(token, currentXmlText, window.LyricsUI?.getCurrentLyrics?.() || null);
      } else {
        practiceCtrl?.onLayoutChanged?.();
      }
      const { t, mode } = getActiveTimeAndMode();
      if (t > 0) syncCursorToTime(t, mode, { instant: true, forceScroll: true });
    } catch (err) {
      if (token !== renderToken) return;
      osmdStatus.textContent = `數字簡譜載入失敗：${err.message}`;
      osmdStatus.classList.remove("hidden");
      syncStatus.textContent = "跟隨：載入失敗";
    }
  }
  async function renderPendingOsmdIfNeeded() {
    if (!pendingOsmdXml || stageLayout === "piano" || osmdRenderedKey === currentXmlKey) return;
    const xmlText = pendingOsmdXml;
    const keySnap = currentXmlKey;
    const token = renderToken;
    osmdStatus.textContent = "正在渲染互動樂譜...";
    osmdStatus.classList.remove("hidden");
    try {
      practiceCtrl?.onScoreReset?.();
      osmdContainer.innerHTML = "";
      osmd = new opensheetmusicdisplay.OpenSheetMusicDisplay(osmdContainer, {
        autoResize: true,
        backend: "svg",
        drawTitle: true,
        drawCredits: false,
        followCursor: false,
        drawingParameters: "compacttight",
      });
      if (osmd.EngravingRules) {
        osmd.EngravingRules.RenderMultipleRestMeasures = false;
        osmd.EngravingRules.AutoGenerateMultipleRestMeasuresFromRestMeasures = false;
      }
      await osmd.load(xmlText);
      if (token !== renderToken || keySnap !== currentXmlKey) return;
      if (osmd.EngravingRules) {
        osmd.EngravingRules.RenderMultipleRestMeasures = false;
        osmd.EngravingRules.AutoGenerateMultipleRestMeasuresFromRestMeasures = false;
        if (opensheetmusicdisplay.TextAlignmentEnum) {
          osmd.EngravingRules.UnknownExpressionTextAlignment =
            opensheetmusicdisplay.TextAlignmentEnum.LeftBottom;
        }
        osmd.EngravingRules.UnknownTextHeight = 1.35;
      }
      osmd.zoom = Number(zoomSlider.value) / 100.0;
      osmd.render();
      buildCursorTimeline();
      osmdRenderedKey = keySnap;
      pendingOsmdXml = null;
      practiceNotifiedXmlKey = keySnap;
      osmdStatus.classList.add("hidden");
      syncStatus.textContent = "跟隨：就緒";
      notifyLyricsOsmdRendered();
      practiceCtrl?.onScoreRendered?.(token, xmlText, window.LyricsUI?.getCurrentLyrics?.() || null);
      const { t, mode } = getActiveTimeAndMode();
      if (t > 0) syncCursorToTime(t, mode);
    } catch (err) {
      if (token !== renderToken) return;
      osmdStatus.textContent = `互動樂譜載入失敗：${err.message}`;
      osmdStatus.classList.remove("hidden");
      syncStatus.textContent = "跟隨：載入失敗";
    }
  }
  function applyStageLayout(layout) {
    if (layout === "sheet" || layout === "split" || layout === "piano") {
      stageLayout = layout;
      try { localStorage.setItem("pianosheet_stage_layout", stageLayout); } catch { /* ignore */ }
    }
    if (stageWorkspace) {
      stageWorkspace.classList.toggle("layout-sheet", stageLayout === "sheet");
      stageWorkspace.classList.toggle("layout-split", stageLayout === "split");
      stageWorkspace.classList.toggle("layout-piano", stageLayout === "piano");
    }
    layoutSheetBtn?.classList.toggle("active", stageLayout === "sheet");
    layoutSplitBtn?.classList.toggle("active", stageLayout === "split");
    layoutPianoBtn?.classList.toggle("active", stageLayout === "piano");
    applyPreviewMode();

    const { t, mode, playing } = getActiveTimeAndMode();
    if (stageLayout !== "sheet") {
      requestAnimationFrame(() => {
        pianoRoll?.resize();
        pianoRoll?.setTime(timeToWholeNotes(t, mode), playing);
      });
    }
    if (stageLayout !== "piano") {
      if (previewMode === "jianpu") {
        requestAnimationFrame(() => { renderPendingJianpuIfNeeded(); });
      } else if (pendingOsmdXml && osmdRenderedKey !== currentXmlKey) {
        requestAnimationFrame(() => { renderPendingOsmdIfNeeded(); });
      } else if (t > 0) {
        syncCursorToTime(t, mode);
      }
    }
  }
  layoutSheetBtn?.addEventListener("click", () => applyStageLayout("sheet"));
  layoutSplitBtn?.addEventListener("click", () => applyStageLayout("split"));
  layoutPianoBtn?.addEventListener("click", () => applyStageLayout("piano"));
  pianoRangeSelect?.addEventListener("change", () => {
    pianoRangeMode = pianoRangeSelect.value === "88" ? "88" : "auto";
    try { localStorage.setItem("pianosheet_piano_range", pianoRangeMode); } catch { /* ignore */ }
    pianoRoll?.setOptions({ rangeMode: pianoRangeMode });
  });
  pianoBarLabelSelect?.addEventListener("change", () => {
    pianoBarLabelMode = ["solfege", "note", "fingering", "none"].includes(pianoBarLabelSelect.value)
      ? pianoBarLabelSelect.value
      : "solfege";
    try { localStorage.setItem("pianosheet_piano_bar_label", pianoBarLabelMode); } catch { /* ignore */ }
    pianoRoll?.setOptions({ barLabelMode: pianoBarLabelMode });
  });
  pianoLabelSelect?.addEventListener("change", () => {
    pianoLabelMode = ["solfege", "note", "none"].includes(pianoLabelSelect.value) ? pianoLabelSelect.value : "solfege";
    try { localStorage.setItem("pianosheet_piano_label", pianoLabelMode); } catch { /* ignore */ }
    pianoRoll?.setOptions({ keyLabelMode: pianoLabelMode });
  });
  pianoSolfegeSystemSelect?.addEventListener("change", () => {
    pianoSolfegeSystem = pianoSolfegeSystemSelect.value === "movable" ? "movable" : "fixed";
    try { localStorage.setItem("pianosheet_solfege_system", pianoSolfegeSystem); } catch { /* ignore */ }
    pianoRoll?.setOptions({ solfegeSystem: pianoSolfegeSystem });
    updateSolfegeKeyBadge();
  });

  // Draggable splitter between sheet pane and piano roll pane
  if (stageSplitter && stageWorkspace) {
    let dragging = false;
    const onMove = (e) => {
      if (!dragging) return;
      const rect = stageWorkspace.getBoundingClientRect();
      if (rect.height <= 0) return;
      const pct = Math.max(22, Math.min(78, ((e.clientY - rect.top) / rect.height) * 100));
      splitTopPct = pct;
      stageWorkspace.style.setProperty("--split-top", `${pct.toFixed(1)}%`);
    };
    const onUp = () => {
      if (!dragging) return;
      dragging = false;
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
      try { localStorage.setItem("pianosheet_split_top", splitTopPct.toFixed(1)); } catch { /* ignore */ }
      pianoRoll?.resize();
    };
    stageSplitter.addEventListener("pointerdown", (e) => {
      if (stageLayout !== "split") return;
      e.preventDefault();
      dragging = true;
      document.body.style.userSelect = "none";
      document.body.style.cursor = "row-resize";
      stageSplitter.setPointerCapture?.(e.pointerId);
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
      window.addEventListener("pointercancel", onUp);
    });
  }

  modeOsmdBtn.addEventListener("click", () => {
    previewMode = "osmd";
    try { localStorage.setItem("pianosheet_preview_mode", "osmd"); } catch { /* ignore */ }
    applyPreviewMode();
    if (pendingOsmdXml && osmdRenderedKey !== currentXmlKey) {
      requestAnimationFrame(() => { renderPendingOsmdIfNeeded(); });
    } else {
      practiceCtrl?.onLayoutChanged?.();
      const { t, mode } = getActiveTimeAndMode();
      if (t > 0) syncCursorToTime(t, mode, { instant: true, forceScroll: true });
    }
  });
  modeJianpuBtn?.addEventListener("click", () => {
    previewMode = "jianpu";
    try { localStorage.setItem("pianosheet_preview_mode", "jianpu"); } catch { /* ignore */ }
    applyPreviewMode();
    requestAnimationFrame(() => {
      renderPendingJianpuIfNeeded();
      practiceCtrl?.onLayoutChanged?.();
      const { t, mode } = getActiveTimeAndMode();
      if (t > 0) syncCursorToTime(t, mode, { instant: true, forceScroll: true });
    });
  });
  jianpuSystemSelect?.addEventListener("change", () => {
    jianpuSystem = jianpuSystemSelect.value === "fixed" ? "fixed" : "movable";
    try { localStorage.setItem("pianosheet_jianpu_system", jianpuSystem); } catch { /* ignore */ }
    jianpuRenderedKey = "";
    renderPendingJianpuIfNeeded();
  });
  jianpuPrintBtn?.addEventListener("click", () => {
    if (previewMode !== "jianpu") return;
    document.body.classList.add("printing-jianpu");
    let cleaned = false;
    const cleanup = () => {
      if (cleaned) return;
      cleaned = true;
      document.body.classList.remove("printing-jianpu");
      window.removeEventListener("afterprint", cleanup);
    };
    window.addEventListener("afterprint", cleanup);
    setTimeout(cleanup, 2500);
    window.print();
  });
  let jianpuResizeTimer = null;
  window.addEventListener("resize", () => {
    if (previewMode !== "jianpu" || stageLayout === "piano" || !currentXmlText) return;
    if (jianpuResizeTimer !== null) clearTimeout(jianpuResizeTimer);
    jianpuResizeTimer = setTimeout(() => {
      jianpuResizeTimer = null;
      const w = jianpuContainer?.clientWidth || 0;
      if (Math.abs(w - jianpuLastWidth) > 24) {
        jianpuRenderedKey = "";
        renderPendingJianpuIfNeeded();
        practiceCtrl?.onLayoutChanged?.();
      }
    }, 160);
  });
  modePdfBtn.addEventListener("click", () => {
    previewMode = "pdf";
    applyPreviewMode();
    const song = getActiveSong();
    if (song && window.LyricsUI?.isShowLyrics?.() && song.has_lyrics) {
      renderViewer();
    }
  });

  // Popover toggles for Display Settings & Header More menu
  displaySettingsBtn?.addEventListener("click", (e) => {
    e.stopPropagation();
    headerMoreMenu?.classList.add("hidden");
    downloadMenu?.classList.add("hidden");
    displaySettingsPopover?.classList.toggle("hidden");
  });
  displaySettingsPopover?.addEventListener("click", (e) => {
    e.stopPropagation();
  });
  headerMoreBtn?.addEventListener("click", (e) => {
    e.stopPropagation();
    displaySettingsPopover?.classList.add("hidden");
    downloadMenu?.classList.add("hidden");
    headerMoreMenu?.classList.toggle("hidden");
  });
  document.addEventListener("click", () => {
    displaySettingsPopover?.classList.add("hidden");
    headerMoreMenu?.classList.add("hidden");
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      displaySettingsPopover?.classList.add("hidden");
      headerMoreMenu?.classList.add("hidden");
    }
  });
  applyStageLayout(stageLayout);

  autoScrollCheck?.addEventListener("change", () => {
    autoScrollEnabled = Boolean(autoScrollCheck.checked);
    try { localStorage.setItem("pianosheet_auto_scroll", autoScrollEnabled ? "1" : "0"); } catch { /* ignore */ }
  });

  zoomSlider.addEventListener("input", () => {
    zoomPct = Number(zoomSlider.value);
    zoomVal.textContent = `${zoomPct}%`;
    try { localStorage.setItem("pianosheet_zoom", String(zoomPct)); } catch { /* ignore */ }
  });
  zoomSlider.addEventListener("change", () => {
    if (!currentXmlKey || stageLayout === "piano") return;
    if (previewMode === "jianpu") {
      jianpuRenderedKey = "";
      renderPendingJianpuIfNeeded();
      practiceCtrl?.onLayoutChanged?.();
      return;
    }
    if (!osmd) return;
    osmd.zoom = Number(zoomSlider.value) / 100.0;
    try {
      osmd.render();
      buildCursorTimeline();
      practiceCtrl?.onLayoutChanged?.();
      notifyLyricsOsmdRendered();
      const { t, mode } = getActiveTimeAndMode();
      if (t > 0) syncCursorToTime(t, mode);
    } catch { /* ignore */ }
  });

  async function loadOsmdScore(xmlUrl, syncMapUrl, cacheKey) {
    const key = `${cacheKey}:${xmlUrl}`;
    if (key === currentXmlKey) return;
    currentXmlKey = key;
    osmdRenderedKey = "";
    jianpuRenderedKey = "";
    practiceNotifiedXmlKey = "";
    currentXmlText = "";
    pendingOsmdXml = null;
    jianpuView?.clear();
    if (waitPlaying) {
      stopMidiWait(false);
    }
    if (pianoSampler?.isPlaying?.()) {
      stopPianoSampler(false);
      stopRaf();
    }
    if (pianoWa.playing) {
      stopPianoWa(false);
      stopRaf();
    }
    if (!audioPiano.paused) {
      audioPiano.pause();
      stopRaf();
    }
    currentSyncMap = null;
    waitEngine = null;
    followEval = null;
    midiEngineConfigKey = "";
    syncMidiOverlayToRoll([]);
    updateMidiStatsUi();
    practiceCtrl?.onScoreReset?.();
    const token = ++renderToken;
    clearHighlights();
    cursorTimeline = [];
    currentStep = -1;
    syncStatus.textContent = "跟隨：載入中...";
    if (!xmlUrl || typeof opensheetmusicdisplay === "undefined") {
      osmdStatus.textContent = xmlUrl ? "OSMD 引擎未載入" : "此版本無 MusicXML 檔案";
      osmdStatus.classList.remove("hidden");
      osmdContainer.innerHTML = "";
      pianoRoll?.clear();
      syncHandPracticeUi();
      return;
    }
    osmdStatus.textContent = "正在渲染互動樂譜...";
    osmdStatus.classList.remove("hidden");
    try {
      const syncPromise =
        window.PianoStorage && typeof window.PianoStorage.loadSyncMap === "function"
          ? window.PianoStorage.loadSyncMap(syncMapUrl)
          : fetch(syncMapUrl).then((r) => (r.ok ? r.json() : null)).catch(() => null);
      const [xmlResp, syncData] = await Promise.all([fetch(xmlUrl), syncPromise]);
      if (token !== renderToken) return;
      if (!xmlResp.ok) throw new Error(`MusicXML HTTP ${xmlResp.status}`);
      const xmlText = await xmlResp.text();
      currentSyncMap = syncData;
      if (token !== renderToken) return;

      pianoRoll?.setScore(xmlText, currentSyncMap?.bpm || 100);
      syncHandPracticeUi();
      rebuildMidiPracticeEngines({ preserveSec: 0 });
      updateSolfegeKeyBadge(0);
      currentXmlText = xmlText;
      pendingOsmdXml = xmlText;

      if (stageLayout === "piano") {
        // Defer SVG rendering until the sheet pane becomes visible (non-zero width)
        syncStatus.textContent = "跟隨：就緒 (鋼琴模式)";
        applyPendingSwitchResumeIfNeeded(getActiveSong());
        return;
      }
      if (previewMode === "jianpu") {
        renderPendingJianpuIfNeeded();
        applyPendingSwitchResumeIfNeeded(getActiveSong());
        return;
      }
      await renderPendingOsmdIfNeeded();
      applyPendingSwitchResumeIfNeeded(getActiveSong());
    } catch (err) {
      if (token !== renderToken) return;
      currentSyncMap = null;
      practiceCtrl?.onScoreReset?.();
      pianoRoll?.clear();
      syncHandPracticeUi();
      osmdStatus.textContent = `互動樂譜載入失敗：${err.message}`;
      osmdStatus.classList.remove("hidden");
      syncStatus.textContent = "跟隨：載入失敗";
    }
  }

  function seekAudioPianoSafe(sec) {
    const target = Math.max(0, Number(sec) || 0);
    if (!audioPiano.dataset.src) return;
    const apply = () => {
      try {
        const dur = Number.isFinite(audioPiano.duration) && audioPiano.duration > 0 ? audioPiano.duration : target;
        audioPiano.currentTime = Math.max(0, Math.min(dur, target));
      } catch { /* ignore */ }
    };
    if (audioPiano.readyState >= 1) {
      apply();
    } else {
      const srcSnap = audioPiano.dataset.src;
      audioPiano.addEventListener(
        "loadedmetadata",
        () => {
          if (audioPiano.dataset.src === srcSnap) apply();
        },
        { once: true }
      );
      apply();
    }
  }
  function captureInSongPlaybackState(song) {
    if (!song) {
      pendingSwitchResume = null;
      return;
    }
    const { t, mode, playing } = getActiveTimeAndMode();
    if (!playing && (!Number.isFinite(t) || t <= 0.01)) {
      pendingSwitchResume = null;
      return;
    }
    const wn = timeToWholeNotes(t, mode);
    pendingSwitchResume = {
      songId: song.song_id,
      wn: Math.max(0, wn),
      wasPlaying: Boolean(playing),
      source: transportSource,
    };
  }
  function applyPendingSwitchResumeIfNeeded(song) {
    const snap = pendingSwitchResume;
    if (!snap || !song || snap.songId !== song.song_id) return;
    pendingSwitchResume = null;
    const bpm = currentSyncMap?.bpm || 120;
    if (transportSource === "stems") {
      const targetAudioSec = wnToAudioSeconds(snap.wn);
      if (!stemPlaying) {
        stemOffsetSec = targetAudioSec;
        updateTransportReadout(targetAudioSec, stemDurationSec || getPianoDuration());
        syncVisualsToTime(targetAudioSec, "compare", false);
        practiceCtrl?.notifyExternalSeek?.(targetAudioSec);
        if (snap.wasPlaying) {
          unlockAudioContextSync();
          startStemPlayback(song, targetAudioSec);
        }
      } else {
        const liveSec = getStemCurrentTime();
        syncVisualsToTime(liveSec, "compare", true);
      }
      return;
    }
    const targetPianoSec = window.PianoSampler?.wnToPianoSec
      ? window.PianoSampler.wnToPianoSec(snap.wn, bpm)
      : Math.max(0, snap.wn * (240 / bpm));
    samplerOffsetSec = targetPianoSec;
    pianoWa.offsetSec = targetPianoSec;
    seekAudioPianoSafe(targetPianoSec);
    rebuildMidiPracticeEngines({ preserveSec: targetPianoSec });
    updateTransportReadout(targetPianoSec, getPianoDuration());
    syncVisualsToTime(targetPianoSec, "piano", snap.wasPlaying);
    practiceCtrl?.notifyExternalSeek?.(targetPianoSec);
    if (snap.wasPlaying) {
      unlockAudioContextSync();
      playActiveTransport();
    }
  }

  // ---- Variant Generation & Toolbar ----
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
    if (vkey === "original__original__f0" || song.variants?.[vkey]) {
      setVariantStatus("");
      renderViewer();
      return;
    }
    if (OFFLINE_PWA) {
      setVariantStatus("此難度未包含在曲包中", true);
      return;
    }
    if (variantBusy) { pendingVariantRefresh = true; return; }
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
        const latestSong = getActiveSong();
        if (latestSong) ensureAndRenderVariant(latestSong);
      }
    }
  }

  profilePills?.querySelectorAll(".vp-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const song = getActiveSong();
      if (!song || btn.disabled || btn.classList.contains("is-unbundled")) return;
      captureInSongPlaybackState(song);
      activeProfile = btn.dataset.profile;
      if (OFFLINE_PWA && activeProfile !== "original") {
        const hasF1 = Boolean(song.variants?.[makeVariantKey(activeProfile, activeKeyMode, true)]);
        const hasF0 = Boolean(song.variants?.[makeVariantKey(activeProfile, activeKeyMode, false)]);
        activeFingering = hasF1 ? true : hasF0 ? false : true;
      } else {
        activeFingering = activeProfile !== "original";
      }
      activeViewKey = isSoloProfile(activeProfile)
        ? "variant_solo"
        : song.has_track_a
        ? "a_piano"
        : "variant_solo";
      persistSongPrefs(song.song_id);
      renderVariantToolbar(song);
      ensureAndRenderVariant(song);
    });
  });
  document.querySelectorAll(".vk-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const song = getActiveSong();
      if (!song || btn.disabled || btn.classList.contains("is-unbundled")) return;
      captureInSongPlaybackState(song);
      activeKeyMode = btn.dataset.key;
      if (isSoloProfile(activeProfile) || (!song.has_track_a && song.has_track_b)) {
        activeViewKey = "variant_solo";
      }
      persistSongPrefs(song.song_id);
      renderVariantToolbar(song);
      ensureAndRenderVariant(song);
    });
  });
  fingeringCheck?.addEventListener("change", () => {
    const song = getActiveSong();
    if (!song) return;
    captureInSongPlaybackState(song);
    activeFingering = fingeringCheck.checked;
    if (isSoloProfile(activeProfile) || (!song.has_track_a && song.has_track_b)) {
      activeViewKey = "variant_solo";
    }
    persistSongPrefs(song.song_id);
    ensureAndRenderVariant(song);
  });

  function hasBundledVariant(variants, profile, keyMode) {
    if (profile === "original" && keyMode === "original") return true;
    if (!variants) return false;
    if (profile === "original") {
      return Boolean(variants[makeVariantKey(profile, keyMode, false)]);
    }
    return Boolean(
      variants[makeVariantKey(profile, keyMode, true)] ||
      variants[makeVariantKey(profile, keyMode, false)]
    );
  }

  function renderVariantToolbar(song) {
    if (!variantToolbar) return;
    const show = activeViewKey === "a_piano" || activeViewKey === "variant_solo";
    variantToolbar.classList.toggle("hidden", !show);
    if (!show) return;
    const isSoloView = activeViewKey === "variant_solo";
    const needsA = new Set(["original", "accomp_novice", "accomp_beginner"]);
    if (isSoloView && !isSoloProfile(activeProfile)) {
      if (OFFLINE_PWA) {
        const soloOrder = ["solo_standard", "solo_concert", "solo_novice"];
        const picked = soloOrder.find((p) => hasBundledVariant(song.variants, p, activeKeyMode));
        activeProfile = picked || "solo_standard";
      } else {
        activeProfile = "solo_standard";
      }
      activeFingering = true;
    } else if (!isSoloView && isSoloProfile(activeProfile)) {
      activeProfile = "original";
      activeFingering = false;
    }
    if (!song.has_track_a && needsA.has(activeProfile)) {
      activeProfile = "solo_novice";
      activeFingering = true;
    }
    profilePills.querySelectorAll(".vp-btn").forEach((btn) => {
      const p = btn.dataset.profile;
      const pillIsSolo = isSoloProfile(p);
      const hiddenForView = isSoloView ? !pillIsSolo : pillIsSolo;
      btn.classList.toggle("hidden", hiddenForView);
      const missingA = !song.has_track_a && needsA.has(p);
      const unbundled =
        OFFLINE_PWA &&
        !missingA &&
        !hasBundledVariant(song.variants, p, activeKeyMode);
      btn.disabled = missingA || unbundled;
      btn.classList.toggle("is-unbundled", unbundled);
      btn.title = missingA
        ? "此曲目尚無 Track A 原曲鋼琴分析"
        : unbundled
        ? "此難度未包含在曲包中"
        : "";
      btn.classList.toggle("active", p === activeProfile);
    });
    document.querySelectorAll(".vk-btn").forEach((btn) => {
      const k = btn.dataset.key;
      const testVkey = makeVariantKey(activeProfile, k, activeFingering);
      const unbundled =
        OFFLINE_PWA &&
        testVkey !== "original__original__f0" &&
        !song.variants?.[testVkey];
      btn.disabled = unbundled;
      btn.classList.toggle("is-unbundled", unbundled);
      btn.title = unbundled ? "此難度未包含在曲包中" : "";
      btn.classList.toggle("active", k === activeKeyMode);
    });
    fingeringCheck.checked = activeFingering;
  }

  function setAudio(el, missingEl, url) {
    el.playsInline = true;
    el.setAttribute("playsinline", "");
    const clearSources = () => {
      el.querySelectorAll("source").forEach((s) => s.remove());
    };
    if (el === audioPiano && el.dataset.src !== (url || "")) {
      if (pianoWa.bufferUrl && pianoWa.bufferUrl !== (url || "")) {
        clearPianoWaCache();
      } else {
        stopPianoWa(false);
      }
    }
    if (url) {
      if (el.dataset.src !== url) {
        clearSources();
        if (typeof url === "string" && url.startsWith("blob:")) {
          el.removeAttribute("src");
          const srcEl = document.createElement("source");
          srcEl.src = url;
          srcEl.type = "audio/mpeg";
          el.appendChild(srcEl);
        } else {
          el.src = url;
        }
        el.dataset.src = url;
        el.load();
      }
      el.classList.remove("hidden");
      missingEl.classList.add("hidden");
    } else {
      el.pause();
      clearSources();
      el.removeAttribute("src");
      el.dataset.src = "";
      el.classList.add("hidden");
      missingEl.classList.remove("hidden");
    }
  }

  function appendLyricsQuery(url, includeRev = false) {
    if (!url || (typeof url === "string" && url.startsWith("blob:"))) return url;
    const show = window.LyricsUI ? window.LyricsUI.isShowLyrics() : true;
    const sep = url.includes("?") ? "&" : "?";
    let out = `${url}${sep}lyrics=${show ? 1 : 0}`;
    if (includeRev && show) {
      const lyr = window.LyricsUI?.getCurrentLyrics?.();
      const rev = lyr?.revision;
      if (rev != null) out += `&v=${encodeURIComponent(String(rev))}`;
    }
    return out;
  }

  let exportPackBusy = false;
  async function exportSongPack(song, triggerBtn = null) {
    if (OFFLINE_PWA || !song || exportPackBusy) return;
    exportPackBusy = true;
    if (triggerBtn) triggerBtn.disabled = true;
    const encId = encodeURIComponent(song.song_id);
    window.LyricsUI?.showToast?.("📱 正在準備匯出 iPad 曲包…", "info", 0);
    try {
      const postResp = await fetch(`/api/export-pack/${encId}`, { method: "POST" });
      const postData = await postResp.json().catch(() => ({}));
      if (!postResp.ok) {
        throw new Error(postData.error || `HTTP ${postResp.status}`);
      }
      let statusData = postData;
      if (statusData.status !== "done") {
        const deadline = Date.now() + 180000;
        while (Date.now() < deadline) {
          await new Promise((r) => setTimeout(r, 1000));
          const stResp = await fetch(`/api/export-pack/${encId}/status`);
          if (!stResp.ok) continue;
          statusData = await stResp.json().catch(() => ({}));
          if (statusData.status === "done" || statusData.status === "error") break;
        }
      }
      if (statusData.status === "done" && statusData.download_url) {
        const a = document.createElement("a");
        a.href = statusData.download_url;
        a.download = "";
        document.body.appendChild(a);
        a.click();
        a.remove();
        window.LyricsUI?.showToast?.("✅ iPad 曲包匯出完成，已開始下載", "ok", 3500);
      } else {
        throw new Error(statusData.error || "匯出逾時或失敗");
      }
    } catch (err) {
      window.LyricsUI?.showToast?.(`曲包匯出失敗：${err.message}`, "err", 5000);
    } finally {
      exportPackBusy = false;
      if (triggerBtn) triggerBtn.disabled = false;
    }
  }

  async function handlePackFileImport(fileOrList) {
    const files = Array.isArray(fileOrList)
      ? fileOrList
      : fileOrList && typeof fileOrList.length === "number"
        ? Array.from(fileOrList)
        : fileOrList
          ? [fileOrList]
          : [];
    if (!files.length || !window.PianoStorage) return;
    try {
      await window.PianoStorage.requestPersistentStorage?.();
      if (typeof window.PianoStorage.importSongPacks === "function") {
        const res = await window.PianoStorage.importSongPacks(files, {
          onProgress: (msg) => {
            window.LyricsUI?.showToast?.(`📥 ${msg}`, "info", 0);
          },
          onConfirmOverwrite: (title) => {
            return window.confirm(`離線曲庫已存在「${title}」，要覆蓋匯入嗎？`);
          },
          onConfirmBatchOverwrite: (titles) => {
            return window.confirm(`離線曲庫已存在 ${titles.length} 首重複歌曲（${titles.slice(0, 3).join("、")}${titles.length > 3 ? " 等" : ""}），要一次覆蓋更新嗎？`);
          },
        });
        if (res.cancelled && !res.imported.length) {
          window.LyricsUI?.showToast?.("已取消匯入", "info", 2000);
          return;
        }
        if (res.imported.length > 0) {
          stopAllPlayback(true);
          handPracticeMode = "both";
          tempoWarningShownXmlKey = "";
          for (const rec of res.imported) {
            disposeStemBufferCache(rec.song_id);
          }
          const lastRec = res.imported[res.imported.length - 1];
          activeSongId = lastRec.song_id;
          persistLastSongId(activeSongId);
          hydratedSongId = null;
          await loadSongs();
        }
        if (res.imported.length > 0 && res.failed.length === 0) {
          const label = res.imported.length === 1
            ? `✅ 已匯入「${res.imported[0].title || res.imported[0].song_id}」`
            : `✅ 已成功匯入 ${res.imported.length} 首歌曲`;
          window.LyricsUI?.showToast?.(
            `${label}（可於 iPad「檔案 → 下載項目」刪除原壓縮檔釋放空間）`,
            "ok",
            6000
          );
        } else if (res.imported.length > 0 && res.failed.length > 0) {
          window.LyricsUI?.showToast?.(
            `⚠️ 已匯入 ${res.imported.length} 首，失敗 ${res.failed.length} 首（${res.failed[0].name}：${res.failed[0].error}）。可於 iPad「檔案 → 下載項目」刪除原壓縮檔釋放空間`,
            "err",
            7000
          );
        } else if (res.failed.length > 0) {
          window.LyricsUI?.showToast?.(
            `匯入失敗：${res.failed[0].error}`,
            "err",
            6000
          );
        }
        return;
      }
      const imported = await window.PianoStorage.importSongPack(files[0], {
        onProgress: (msg) => {
          window.LyricsUI?.showToast?.(`📥 ${msg}`, "info", 0);
        },
        onConfirmOverwrite: (title) => {
          return window.confirm(`離線曲庫已存在「${title}」，要覆蓋匯入嗎？`);
        },
      });
      if (imported?.song_id) {
        stopAllPlayback(true);
        handPracticeMode = "both";
        tempoWarningShownXmlKey = "";
        disposeStemBufferCache(imported.song_id);
        activeSongId = imported.song_id;
        persistLastSongId(activeSongId);
        hydratedSongId = null;
      }
      await loadSongs();
      window.LyricsUI?.showToast?.(`✅ 已匯入「${imported?.title || files[0].name}」`, "ok", 3500);
    } catch (err) {
      if (err && err.cancelled) {
        window.LyricsUI?.showToast?.("已取消匯入", "info", 2000);
      } else {
        window.LyricsUI?.showToast?.(`匯入失敗：${err.message}`, "err", 6000);
      }
    }
  }

  function getActiveVariantContext(song) {
    const vkey = makeVariantKey(activeProfile, activeKeyMode, activeFingering);
    const useVariant =
      (activeViewKey === "a_piano" || activeViewKey === "variant_solo") &&
      vkey !== "original__original__f0" &&
      Boolean(song?.variants?.[vkey]);
    return { vkey, useVariant, variantInfo: useVariant ? song.variants[vkey] : null };
  }

  function notifyLyricsOsmdRendered() {
    const song = getActiveSong();
    const { variantInfo } = getActiveVariantContext(song);
    window.LyricsUI?.onOsmdRendered?.(osmdContainer, {
      viewKey: activeViewKey,
      variantInfo,
    });
  }

  function pdfTargetForView(viewKey, isA, useVariant) {
    if (useVariant) return "variant";
    if (viewKey === "b_leadsheet") return "b_leadsheet";
    if (isA) return "a_piano";
    return "b_piano";
  }

  function triggerAsyncPdfDownload(song, target, variantKey) {
    if (OFFLINE_PWA) return;
    window.LyricsUI?.requestPdfWithLyrics?.(song, target, variantKey, {
      onReady: (url) => {
        const isBlob = typeof url === "string" && url.startsWith("blob:");
        const sep = url.includes("?") ? "&" : "?";
        const a = document.createElement("a");
        a.href = isBlob ? url : `${url}${sep}download=1`;
        a.download = "";
        document.body.appendChild(a);
        a.click();
        a.remove();
      },
    });
  }

  function renderDownloadMenu(song, urls, isA, useVariant, variantKey = null) {
    if (!downloadMenu) return;
    const showLyrics = window.LyricsUI ? window.LyricsUI.isShowLyrics() : false;
    const useLyricsPdf = Boolean(showLyrics && song?.has_lyrics);
    const lyrRev = song?.lyrics_revision ?? window.LyricsUI?.getCurrentLyrics?.()?.revision ?? null;
    const pianoXmlUrl = resolveScoreMusicXmlUrl(urls.piano_musicxml, urls.piano_musicxml_lyrics, showLyrics, lyrRev);
    const leadXmlUrl = resolveScoreMusicXmlUrl(urls.leadsheet_musicxml, urls.leadsheet_musicxml_lyrics, showLyrics, lyrRev);
    const pianoPdfUrl = resolveScorePdfUrl(urls.piano_pdf, urls.piano_pdf_lyrics, useLyricsPdf);
    const leadPdfUrl = resolveScorePdfUrl(urls.leadsheet_pdf, urls.leadsheet_pdf_lyrics, useLyricsPdf);

    const scoreItems = useVariant
      ? [
          ["📄 下載 PDF 琴譜", pianoPdfUrl, "variant", variantKey],
          ["🎼 下載 MusicXML", pianoXmlUrl],
          ["🎹 下載 MIDI", urls.piano_mid],
          ...(!OFFLINE_PWA ? [["📝 校對報告 (proofread.md)", urls.proofread_md]] : []),
        ]
      : isA
      ? [
          ["📄 下載 PDF 琴譜", pianoPdfUrl, "a_piano", null],
          ["🎼 下載 MusicXML", pianoXmlUrl],
          ["🎹 下載 MIDI (譜)", urls.piano_mid],
          ...(!OFFLINE_PWA
            ? [
                ["🎹 原始演奏 MIDI", urls.raw_mid],
                ["📝 校對報告 (proofread.md)", urls.proofread_md],
              ]
            : []),
        ]
      : [
          ["📄 彈唱總譜 (3行) PDF", pianoPdfUrl, "b_piano", null],
          ["📄 主旋律譜 PDF", leadPdfUrl, "b_leadsheet", null],
          ["🎼 彈唱總譜 MusicXML", pianoXmlUrl],
          ["🎼 主旋律譜 MusicXML", leadXmlUrl],
          ["🎹 下載 MIDI", urls.piano_mid],
          ...(!OFFLINE_PWA ? [["📝 校對報告 (proofread.md)", urls.proofread_md]] : []),
        ];
    const stems = song?.stems?.urls || {};
    const audioItems = [
      ["🎹 去鋼琴伴奏 (no_piano.mp3)", stems.no_piano],
      ["🎶 去人聲伴奏 (no_vocals.mp3)", stems.no_vocals],
      ["🎤 純人聲軌 (vocals.mp3)", stems.vocals],
      ["🔊 合成音色 (piano.wav)", urls.piano_wav],
      ["🎧 左右聲道對照 (compare.wav)", urls.compare_wav],
    ];
    const renderGrp = (title, items) => {
      const valid = items.filter(([, u]) => Boolean(u));
      if (!valid.length) return "";
      return `
        <div class="dl-group">
          <div class="dl-group-title">${escapeHtml(title)}</div>
          ${valid
            .map(([lbl, u, pdfTarget, pdfVk]) => {
              if (!OFFLINE_PWA && pdfTarget && useLyricsPdf) {
                return `<button type="button" class="dl-link dl-lyrics-pdf-btn" data-target="${escapeHtml(pdfTarget)}" data-vkey="${escapeHtml(pdfVk || "")}">${escapeHtml(lbl)}（含歌詞）</button>`;
              }
              const isBlob = typeof u === "string" && u.startsWith("blob:");
              if (OFFLINE_PWA && isBlob && pdfTarget) {
                return `<a class="dl-link dl-blob-pdf-link" href="${escapeHtml(u)}" target="_blank" rel="noopener">${escapeHtml(lbl)}</a>`;
              }
              const sep = u.includes("?") ? "&" : "?";
              const href = isBlob ? u : `${u}${sep}download=1`;
              const dlAttr = isBlob ? ` download` : "";
              return `<a class="dl-link" href="${href}"${dlAttr}>${escapeHtml(lbl)}</a>`;
            })
            .join("")}
        </div>`;
    };
    const packExportGrp = !OFFLINE_PWA
      ? `<div class="dl-group">
          <div class="dl-group-title">離線曲包</div>
          <button type="button" class="dl-link dl-pack-btn" id="export-pack-btn">📱 匯出 iPad 曲包</button>
        </div>`
      : "";
    downloadMenu.innerHTML =
      packExportGrp + renderGrp("樂譜與 MIDI", scoreItems) + renderGrp("練習音檔", audioItems) ||
      `<div class="muted small" style="padding:6px 8px">無可下載檔案</div>`;

    downloadMenu.querySelector("#export-pack-btn")?.addEventListener("click", (e) => {
      e.preventDefault();
      downloadMenu?.classList.add("hidden");
      openLanShareModal([song.song_id]);
    });
    downloadMenu.querySelectorAll(".dl-lyrics-pdf-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        downloadMenu.classList.add("hidden");
        triggerAsyncPdfDownload(song, btn.dataset.target, btn.dataset.vkey || null);
      });
    });
    downloadMenu.querySelectorAll(".dl-blob-pdf-link").forEach((link) => {
      link.addEventListener("click", (e) => {
        e.preventDefault();
        downloadMenu.classList.add("hidden");
        const u = link.getAttribute("href");
        if (u) window.open(u, "_blank");
      });
    });
  }

  pdfOpenLink?.addEventListener("click", (e) => {
    const u = pdfOpenLink.getAttribute("href") || "";
    if (u.startsWith("blob:")) {
      e.preventDefault();
      window.open(u, "_blank");
    }
  });

  function renderViewer() {
    const song = getActiveSong();
    if (!song) {
      viewerEmpty.classList.remove("hidden");
      viewerBody.classList.add("hidden");
      toggleSongHeaderBtn?.classList.add("hidden");
      return;
    }
    viewerEmpty.classList.add("hidden");
    viewerBody.classList.remove("hidden");
    toggleSongHeaderBtn?.classList.remove("hidden");
    viewTitle.textContent = song.title;
    applySongHeaderCollapsed(songHeaderCollapsed, { persist: false });

    const views = [];
    if (song.track_a) views.push({ key: "a_piano", label: "鋼琴譜" });
    if (song.track_b || song.track_a) views.push({ key: "variant_solo", label: "鋼琴獨奏譜" });
    if (song.track_b) views.push({ key: "b_piano", label: "彈唱總譜 (3行)" });
    if (song.track_b?.urls?.leadsheet_pdf) views.push({ key: "b_leadsheet", label: "主旋律譜" });
    if (!views.some((v) => v.key === activeViewKey)) {
      activeViewKey = song.track_a ? "a_piano" : "b_piano";
    }

    viewTabs.innerHTML = views
      .map((v) => `<button type="button" class="tab-btn ${v.key === activeViewKey ? "active" : ""}" data-view="${v.key}">${escapeHtml(v.label)}</button>`)
      .join("");
    viewTabs.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        captureInSongPlaybackState(song);
        activeViewKey = btn.dataset.view;
        if (activeViewKey === "variant_solo" && !isSoloProfile(activeProfile)) {
          if (OFFLINE_PWA) {
            const soloOrder = ["solo_standard", "solo_concert", "solo_novice"];
            const picked = soloOrder.find((p) => hasBundledVariant(song.variants, p, activeKeyMode));
            activeProfile = picked || "solo_standard";
          } else {
            activeProfile = "solo_standard";
          }
          activeFingering = true;
        } else if (activeViewKey === "a_piano" && isSoloProfile(activeProfile)) {
          activeProfile = "original";
          activeFingering = false;
        }
        persistSongPrefs(song.song_id);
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
      song.variants?.[vkey];
    const isA = activeViewKey === "a_piano";
    if (activeViewKey === "variant_solo" && !useVariant) {
      songMetaBrief.textContent = "鋼琴獨奏譜產生中...";
      return;
    }
    const info = useVariant ? song.variants[vkey] : isA ? song.track_a : song.track_b;
    const urls = info?.urls || {};
    const prevTranspose = activeTransposeSemitones;
    const transposeSemitones = useVariant ? Number(info.transpose_semitones) || 0 : 0;
    const isTransposed = transposeSemitones !== 0;
    if (prevTranspose !== transposeSemitones) {
      stopStemNodes(false);
    }
    activeTransposeSemitones = transposeSemitones;
    const resolvedStems = resolveActiveStemsEntry(song, transposeSemitones);
    activeStemCacheKey = resolvedStems.cacheKey;
    const canUseStems = Boolean(resolvedStems.entry?.urls);
    if (!canUseStems && transportSource === "stems") {
      if (stemPlaying) stopStemNodes(false);
      transportSource = "piano";
    } else if (canUseStems && preferredTransportSource === "stems" && !isCurrentlyPlaying() && handPracticeMode === "both") {
      transportSource = "stems";
    } else if (preferredTransportSource === "piano" && !isCurrentlyPlaying()) {
      transportSource = "piano";
    }

    pianoRoll?.setOptions?.({ keyHint: info?.key || null });
    updateSolfegeKeyBadge();
    syncHandPracticeUi();

    songMetaBrief.textContent = `${info.key} · ${info.meter} · ♩=${info.bpm}${isTransposed ? `（已移調 ${info.transpose_semitones > 0 ? "+" : ""}${info.transpose_semitones}）` : ""}`;

    const pills = [
      `<span class="pill">Key: ${escapeHtml(info.key)}</span>`,
      `<span class="pill">${escapeHtml(info.meter)} · ♩=${escapeHtml(info.bpm)}</span>`,
      `<span class="pill ${Number(info.violations_count) === 0 ? "pill-ok" : "pill-err"}">Violations: ${escapeHtml(info.violations_count)}</span>`,
      `<span class="pill ${info.roundtrip_ok ? "pill-ok" : "pill-err"}">Round-trip: ${info.roundtrip_ok ? "PASS" : "FAIL"}</span>`,
    ];
    if (useVariant) {
      pills.push(`<span class="pill">${escapeHtml(info.notes_lh)} LH / ${escapeHtml(info.notes_rh)} RH</span>`);
      pills.push(`<span class="pill">${info.fingering ? "指法: ON" : "指法: OFF"}</span>`);
    } else if (isA && info.rms_ratio != null) {
      pills.push(`<span class="pill">鋼琴軌 RMS 比: ${escapeHtml(info.rms_ratio)}</span>`);
      pills.push(`<span class="pill">${escapeHtml(info.notes_lh)} LH / ${escapeHtml(info.notes_rh)} RH</span>`);
    } else if (!isA) {
      pills.push(`<span class="pill">八度調整: ${Number(info.vocal_octave_shift) >= 0 ? "+" : ""}${escapeHtml(info.vocal_octave_shift)}</span>`);
      pills.push(`<span class="pill">轉位和弦: ${escapeHtml(info.n_slash_chords)}</span>`);
    }
    metaPills.innerHTML = pills.join("");

    setAudio(audioPiano, audioPianoMissing, urls.piano_wav);
    setAudio(audioCompare, audioCompareMissing, urls.compare_wav);
    audioCompareMissing.textContent =
      !urls.compare_wav && useVariant && info.compare_skipped
        ? "移調版本不產出原曲對照音檔（請試聽 piano.wav）"
        : "此版本無 compare.wav";

    renderTransportBar(song, transposeSemitones);
    renderDownloadMenu(song, urls, isA, Boolean(useVariant), useVariant ? vkey : null);

    if (song.song_id !== lastLyricsSongId) {
      lastLyricsSongId = song.song_id;
      window.LyricsUI?.onSongChanged?.(song);
    }

    const syncMapUrl =
      window.PianoStorage && typeof window.PianoStorage.getSyncMapUrl === "function"
        ? window.PianoStorage.getSyncMapUrl(song, isA ? "track-a" : "track-b", useVariant ? vkey : null)
        : useVariant
        ? `/api/sync-map/variants/${encodeURIComponent(song.song_id)}/${encodeURIComponent(vkey)}`
        : `/api/sync-map/${encodeURIComponent(isA ? "track-a" : "track-b")}/${encodeURIComponent(song.song_id)}`;
    const cacheKey = useVariant ? `var:${song.song_id}:${vkey}` : `${isA ? "track-a" : "track-b"}:${song.song_id}`;
    const baseXmlUrl = activeViewKey === "b_leadsheet" ? urls.leadsheet_musicxml : urls.piano_musicxml;
    const lyricsXmlUrl = activeViewKey === "b_leadsheet" ? urls.leadsheet_musicxml_lyrics : urls.piano_musicxml_lyrics;
    const showLyrics = window.LyricsUI ? window.LyricsUI.isShowLyrics() : false;
    const lyrRev = song.lyrics_revision ?? window.LyricsUI?.getCurrentLyrics?.()?.revision ?? null;
    const xmlUrl = resolveScoreMusicXmlUrl(baseXmlUrl, lyricsXmlUrl, showLyrics, lyrRev);
    loadOsmdScore(xmlUrl, syncMapUrl, cacheKey);

    const pdfUrl = activeViewKey === "b_leadsheet" ? urls.leadsheet_pdf : urls.piano_pdf;
    const lyricsPdfUrl = activeViewKey === "b_leadsheet" ? urls.leadsheet_pdf_lyrics : urls.piano_pdf_lyrics;
    if (OFFLINE_PWA) {
      const resolvedPdf = resolveScorePdfUrl(pdfUrl, lyricsPdfUrl, Boolean(showLyrics && song.has_lyrics));
      if (resolvedPdf) {
        if (pdfFrame.dataset.src !== resolvedPdf) {
          pdfFrame.src = resolvedPdf;
          pdfFrame.dataset.src = resolvedPdf;
        }
        pdfOpenLink.href = resolvedPdf;
        pdfOpenLink.classList.remove("hidden");
        const pages = activeViewKey === "b_leadsheet" ? info.leadsheet_pages : info.pdf_pages;
        pdfLabel.textContent = `PDF 樂譜預覽${showLyrics && lyricsPdfUrl ? "（含歌詞）" : pages ? ` (${pages} 頁)` : ""}`;
      } else {
        pdfFrame.src = "about:blank";
        pdfFrame.dataset.src = "";
        pdfOpenLink.classList.add("hidden");
        pdfLabel.textContent = "無 PDF 檔案";
      }
    } else if (pdfUrl && showLyrics && song.has_lyrics && previewMode === "pdf") {
      const target = pdfTargetForView(activeViewKey, isA, Boolean(useVariant));
      pdfLabel.textContent = "PDF 含歌詞準備中...";
      window.LyricsUI?.requestPdfWithLyrics?.(song, target, useVariant ? vkey : null, {
        onReady: (renderedPdfUrl) => {
          if (pdfFrame.dataset.src !== renderedPdfUrl) {
            pdfFrame.src = renderedPdfUrl;
            pdfFrame.dataset.src = renderedPdfUrl;
          }
          pdfOpenLink.href = renderedPdfUrl;
          pdfOpenLink.classList.remove("hidden");
          pdfLabel.textContent = "PDF 樂譜預覽（含歌詞）";
        },
        onError: () => {
          if (pdfFrame.dataset.src !== pdfUrl) {
            pdfFrame.src = pdfUrl;
            pdfFrame.dataset.src = pdfUrl;
          }
          pdfOpenLink.href = pdfUrl;
          pdfOpenLink.classList.remove("hidden");
          pdfLabel.textContent = "PDF 樂譜預覽（原版）";
        },
      });
    } else if (pdfUrl && showLyrics && song.has_lyrics) {
      pdfLabel.textContent = "切換至 PDF 預覽時將產生含歌詞版本";
    } else if (pdfUrl) {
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
    applyPreviewMode();
    if (stageLayout !== "sheet") {
      requestAnimationFrame(() => pianoRoll?.resize());
    }
  }

  // ---- Practice Tools Controller (Tap Measure, Sections, Count-in, A-B Loop, Stand Focus) ----
  if (window.PianoPractice && typeof window.PianoPractice.initPracticeController === "function") {
    practiceCtrl = window.PianoPractice.initPracticeController({
      getSyncMap: () => currentSyncMap,
      getActivePlaybackState,
      getSpeed,
      getSongMeta: () => {
        const song = getActiveSong();
        if (!song) return null;
        const primary = song.track_b || song.track_a || {};
        return {
          meter: primary.meter || null,
          bpm: primary.bpm || null,
          lyrics_grid_source: song.lyrics_grid_source || null,
        };
      },
      getActiveViewKey: () => activeViewKey,
      getAudioCtx: () => audioCtx,
      unlockAudio: unlockAudioContextSync,
      prepareForCountIn: prepareActiveTransportForCountIn,
      requestPlay,
      seekToSec: (sec, opts) => {
        const wasPlaying = isCurrentlyPlaying();
        seekActiveTransport(sec);
        if (opts?.fromLoop && !wasPlaying) {
          playActiveTransport().catch(() => {});
        }
      },
      playDirect: (opts) => playActiveTransport(opts),
      pause: pauseActiveTransport,
      stop: () => stopAllPlayback(true),
      setSpeed: (rate) => {
        if (speedSelect) {
          speedSelect.value = String(rate);
          speedSelect.dispatchEvent(new Event("change"));
        }
      },
      getOsmd: () => osmd,
      getCustomMeasureBoxes: () =>
        previewMode === "jianpu" && jianpuView ? jianpuView.getMeasureBoxes(osmdStageInner) : null,
      getOsmdContainer: () => osmdContainer,
      getOsmdStageInner: () => osmdStageInner,
      getOsmdWrap: () => osmdWrap,
      getCurrentRenderToken: () => renderToken,
      isLyricPopoverOpen: () => {
        const pop = document.getElementById("lyric-popover");
        return Boolean(pop && !pop.classList.contains("hidden"));
      },
      showToast: (msg, type, ms) => window.LyricsUI?.showToast?.(msg, type, ms),
    });

    // Manual scroll detection: wheel & touchmove >= 8px ONLY (never plain pointerdown!)
    let touchStartY = null;
    osmdWrap?.addEventListener(
      "wheel",
      () => {
        practiceCtrl?.onManualScroll?.();
      },
      { passive: true }
    );
    osmdWrap?.addEventListener(
      "touchstart",
      (e) => {
        touchStartY = e.touches && e.touches[0] ? e.touches[0].clientY : null;
      },
      { passive: true }
    );
    osmdWrap?.addEventListener(
      "touchmove",
      (e) => {
        if (touchStartY === null || !e.touches || !e.touches[0]) return;
        if (Math.abs(e.touches[0].clientY - touchStartY) >= 8) {
          practiceCtrl?.onManualScroll?.();
        }
      },
      { passive: true }
    );

    if (typeof ResizeObserver === "function" && osmdWrap) {
      const ro = new ResizeObserver(() => {
        practiceCtrl?.onLayoutChanged?.();
      });
      ro.observe(osmdWrap);
    }
  }

  window.LyricsUI?.init?.({
    getActiveSong,
    getActiveViewKey: () => activeViewKey,
    getActiveProfile: () => activeProfile,
    getActiveVariantKey: () => makeVariantKey(activeProfile, activeKeyMode, activeFingering),
    isUseVariant: () => getActiveVariantContext(getActiveSong()).useVariant,
    getVariantInfo: () => getActiveVariantContext(getActiveSong()).variantInfo,
    ensureStemBuffers,
    getStemBufferCache: () => {
      if (!activeSongId) return {};
      const orig = stemBufferCache[`${activeSongId}::orig`];
      return orig ? { [activeSongId]: orig } : {};
    },
    getAudioCtx: () => audioCtx,
    getCurrentSyncMap: () => currentSyncMap,
    pollJobs,
    openQueueDrawer: () => {
      closeDrawers();
      drawerQueue?.classList.remove("hidden");
    },
    onLyricsPreferenceChanged: () => {
      currentXmlKey = "";
      renderViewer();
    },
    onLyricsLoaded: (songId, lyricsData) => {
      const song = getActiveSong();
      if (!song || song.song_id !== songId) return;
      if (!lyricsData || !window.LyricsUI?.isShowLyrics?.()) return;
      const { useVariant, vkey } = getActiveVariantContext(song);
      const isA = activeViewKey === "a_piano";
      const info = useVariant ? song.variants[vkey] : isA ? song.track_a : song.track_b;
      const urls = info?.urls || {};
      const baseXmlUrl = activeViewKey === "b_leadsheet" ? urls.leadsheet_musicxml : urls.piano_musicxml;
      const lyricsXmlUrl = activeViewKey === "b_leadsheet" ? urls.leadsheet_musicxml_lyrics : urls.piano_musicxml_lyrics;
      if (!baseXmlUrl) return;
      const lyrRev = song.lyrics_revision ?? lyricsData?.revision ?? null;
      const expectedUrl = resolveScoreMusicXmlUrl(baseXmlUrl, lyricsXmlUrl, true, lyrRev);
      if (currentXmlKey && !currentXmlKey.endsWith(`:${expectedUrl}`)) {
        currentXmlKey = "";
        renderViewer();
      } else if (osmdRenderedKey === currentXmlKey) {
        notifyLyricsOsmdRendered();
      }
    },
    reloadScore: ({ forceLyricsReload = false } = {}) => {
      if (forceLyricsReload) currentXmlKey = "";
      renderViewer();
    },
  });

  async function checkHealth(retriesLeft = 10) {
    if (OFFLINE_PWA || !hwBadge) return;
    try {
      const resp = await fetch("/api/health");
      if (!resp.ok) return;
      const data = await resp.json();
      if (data.device === "probing") {
        hwBadge.classList.add("hidden");
        if (retriesLeft > 0) {
          setTimeout(() => checkHealth(retriesLeft - 1), 3000);
        }
        return;
      }
      if (data.device === "cuda") {
        hwBadge.textContent = "GPU 加速";
        hwBadge.title = data.gpu_name ? String(data.gpu_name) : "GPU 加速";
        hwBadge.classList.add("badge-idle");
        hwBadge.classList.remove("badge-cpu", "hidden");
      } else {
        hwBadge.textContent = "CPU 模式";
        hwBadge.title = "目前為 CPU 模式，可完整離線轉譜（運算時間較 GPU 長）";
        hwBadge.classList.remove("badge-idle", "hidden");
        hwBadge.classList.add("badge-cpu");
      }
    } catch (_err) {
      // Non-fatal: keep badge hidden if health check fails
    }
  }

  openGuideBtn?.addEventListener("click", (ev) => {
    if (window.pywebview?.api?.open_guide) {
      ev.preventDefault();
      window.pywebview.api.open_guide();
    }
  });

  // ---- LAN QR Share Controller (PC Server Only) ----
  const LAN_PREFS_KEY = "pianosheet_ipad_pack_prefs";
  let lanShareSongIds = [];
  let lanSharePollTimer = null;
  let lanShareLastStatus = null;

  function loadLanPackPrefs() {
    const defaults = {
      accomp_novice: true,
      accomp_beginner: true,
      solo_simplified: false,
      solo_standard: false,
      solo_concert: false,
      white_key: false,
      lyrics_pdf: true,
    };
    try {
      const raw = localStorage.getItem(LAN_PREFS_KEY);
      if (!raw) return defaults;
      const parsed = JSON.parse(raw);
      return {
        accomp_novice: parsed.accomp_novice !== undefined ? Boolean(parsed.accomp_novice) : defaults.accomp_novice,
        accomp_beginner: parsed.accomp_beginner !== undefined ? Boolean(parsed.accomp_beginner) : defaults.accomp_beginner,
        solo_simplified: parsed.solo_simplified !== undefined ? Boolean(parsed.solo_simplified) : defaults.solo_simplified,
        solo_standard: parsed.solo_standard !== undefined ? Boolean(parsed.solo_standard) : defaults.solo_standard,
        solo_concert: parsed.solo_concert !== undefined ? Boolean(parsed.solo_concert) : defaults.solo_concert,
        white_key: parsed.white_key !== undefined ? Boolean(parsed.white_key) : defaults.white_key,
        lyrics_pdf: parsed.lyrics_pdf !== undefined ? Boolean(parsed.lyrics_pdf) : defaults.lyrics_pdf,
      };
    } catch {
      return defaults;
    }
  }

  function applyLanPackPrefsToUi(prefs) {
    if (lanOptAccompNovice) lanOptAccompNovice.checked = Boolean(prefs.accomp_novice);
    if (lanOptAccompBeginner) lanOptAccompBeginner.checked = Boolean(prefs.accomp_beginner);
    if (lanOptSolo) lanOptSolo.checked = Boolean(prefs.solo_simplified);
    if (lanOptSoloStandard) lanOptSoloStandard.checked = Boolean(prefs.solo_standard);
    if (lanOptSoloConcert) lanOptSoloConcert.checked = Boolean(prefs.solo_concert);
    if (lanOptWhiteKey) lanOptWhiteKey.checked = Boolean(prefs.white_key);
    if (lanOptLyricsPdf) lanOptLyricsPdf.checked = Boolean(prefs.lyrics_pdf);
  }

  function readLanPackPrefsFromUi() {
    const prefs = {
      accomp_novice: Boolean(lanOptAccompNovice?.checked),
      accomp_beginner: Boolean(lanOptAccompBeginner?.checked),
      solo_simplified: Boolean(lanOptSolo?.checked),
      solo_standard: Boolean(lanOptSoloStandard?.checked),
      solo_concert: Boolean(lanOptSoloConcert?.checked),
      white_key: Boolean(lanOptWhiteKey?.checked),
      lyrics_pdf: Boolean(lanOptLyricsPdf?.checked),
    };
    try {
      localStorage.setItem(LAN_PREFS_KEY, JSON.stringify(prefs));
    } catch {
      /* ignore */
    }
    return prefs;
  }

  function syncLanSharePill(st) {
    if (!lanSharePill) return;
    const isActive = st && (st.status === "preparing" || st.status === "ready");
    const modalHidden = lanShareModal?.classList.contains("hidden");
    if (isActive && modalHidden) {
      lanSharePill.classList.remove("hidden");
      lanSharePill.textContent =
        st.status === "preparing"
          ? `📡 區網打包中 (${st.song_count || 0}首)`
          : `📡 區網分享中 (${st.song_count || 0}首)`;
    } else {
      lanSharePill.classList.add("hidden");
    }
  }

  function renderLanShareStatus(st) {
    lanShareLastStatus = st;
    if (!st) return;

    const ips = Array.isArray(st.ips) ? st.ips : [];
    if (lanIpSelect) {
      const prevVal = lanIpSelect.value;
      lanIpSelect.innerHTML = ips.length
        ? ips
            .map(
              (item) =>
                `<option value="${escapeHtml(item.ip)}">${escapeHtml(item.label || item.ip)}</option>`
            )
            .join("")
        : `<option value="">（無可用區網介面）</option>`;
      lanIpSelect.disabled = ips.length === 0;
      if (st.selected_ip && ips.some((x) => x.ip === st.selected_ip)) {
        lanIpSelect.value = st.selected_ip;
      } else if (prevVal && ips.some((x) => x.ip === prevVal)) {
        lanIpSelect.value = prevVal;
      }
    }

    if (!ips.length || !st.share_url) {
      lanNoIpHint?.classList.remove("hidden");
      if (lanQrBox) {
        lanQrBox.innerHTML = "";
        lanQrBox.classList.add("hidden");
      }
      if (lanShareUrl) lanShareUrl.value = "";
    } else {
      lanNoIpHint?.classList.add("hidden");
      if (lanQrBox) {
        lanQrBox.classList.remove("hidden");
        lanQrBox.innerHTML = st.qr_svg || "";
      }
      if (lanShareUrl) lanShareUrl.value = st.share_url;
    }

    if (lanShareSummary) {
      const n = st.song_count || lanShareSongIds.length || 0;
      const sizeStr = st.total_bytes ? ` · ${fmtSize(st.total_bytes)}` : "";
      lanShareSummary.textContent = `已選 ${n} 首歌曲${sizeStr}`;
    }

    if (lanProgressText) {
      if (st.status === "preparing") {
        lanProgressText.textContent = `⏳ ${st.progress || "正在預熱與打包..."}`;
      } else if (st.status === "ready") {
        const dlNote = st.active_downloads > 0 ? `（目前 ${st.active_downloads} 台 iPad 下載中）` : "";
        lanProgressText.textContent = `✅ 就緒，請用 iPad 相機掃描 QR Code 下載${dlNote}`;
      } else if (st.status === "error") {
        lanProgressText.textContent = "❌ 打包失敗";
      } else {
        lanProgressText.textContent = "已停止分享";
      }
    }

    if (lanErrorText) {
      if (st.error) {
        lanErrorText.textContent = st.error;
        lanErrorText.classList.remove("hidden");
      } else {
        lanErrorText.textContent = "";
        lanErrorText.classList.add("hidden");
      }
    }

    if (lanLocalDlBtn) {
      if (st.status === "ready" && st.local_download_url) {
        lanLocalDlBtn.href = st.local_download_url;
        lanLocalDlBtn.classList.remove("disabled");
      } else {
        lanLocalDlBtn.href = "#";
        lanLocalDlBtn.classList.add("disabled");
      }
    }

    syncLanSharePill(st);
  }

  function scheduleLanSharePoll(delayMs = 1500) {
    clearTimeout(lanSharePollTimer);
    lanSharePollTimer = setTimeout(pollLanShareStatus, delayMs);
  }

  async function pollLanShareStatus() {
    if (OFFLINE_PWA) return;
    try {
      const resp = await fetch("/api/lan-share/status");
      if (!resp.ok) return;
      const st = await resp.json();
      renderLanShareStatus(st);
      if (st.status === "preparing") {
        scheduleLanSharePoll(1200);
      } else if (st.status === "ready") {
        scheduleLanSharePoll(4000);
      }
    } catch {
      /* ignore transient errors */
    }
  }

  async function startLanShareSession(songIds) {
    if (OFFLINE_PWA) return;
    const ids = Array.isArray(songIds) && songIds.length ? songIds : lanShareSongIds;
    if (!ids.length) {
      window.LyricsUI?.showToast?.("請先選擇至少一首歌曲", "err", 3000);
      return;
    }
    lanShareSongIds = ids.slice();
    const options = readLanPackPrefsFromUi();
    lanRepackBtn?.classList.add("hidden");
    if (lanProgressText) lanProgressText.textContent = "⏳ 啟動區網分享與預熱中...";
    if (lanErrorText) {
      lanErrorText.textContent = "";
      lanErrorText.classList.add("hidden");
    }
    try {
      const resp = await fetch("/api/lan-share/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          song_ids: lanShareSongIds,
          options,
          ip: lanIpSelect?.value || undefined,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        if (lanErrorText) {
          lanErrorText.textContent = data.error || `啟動分享失敗 (HTTP ${resp.status})`;
          lanErrorText.classList.remove("hidden");
        }
        return;
      }
      renderLanShareStatus(data);
      scheduleLanSharePoll(1000);
    } catch (err) {
      if (lanErrorText) {
        lanErrorText.textContent = `連線失敗：${err.message}`;
        lanErrorText.classList.remove("hidden");
      }
    }
  }

  function openLanShareModal(songIds) {
    if (OFFLINE_PWA || !lanShareModal) return;
    closeDrawers();
    applyLanPackPrefsToUi(loadLanPackPrefs());
    lanShareModal.classList.remove("hidden");
    syncLanSharePill(lanShareLastStatus);
    if (Array.isArray(songIds) && songIds.length) {
      startLanShareSession(songIds);
    } else {
      pollLanShareStatus();
    }
  }

  libraryQrShareBtn?.addEventListener("click", () => {
    const ids = getSelectedSongIdsForShare();
    if (!ids.length) {
      window.LyricsUI?.showToast?.("請先選擇至少一首歌曲", "err", 3000);
      return;
    }
    openLanShareModal(ids);
  });

  lanSharePill?.addEventListener("click", () => {
    lanShareModal?.classList.remove("hidden");
    syncLanSharePill(lanShareLastStatus);
    pollLanShareStatus();
  });

  lanModalCloseBtn?.addEventListener("click", () => {
    lanShareModal?.classList.add("hidden");
    syncLanSharePill(lanShareLastStatus);
  });

  [lanOptAccompNovice, lanOptAccompBeginner, lanOptSolo, lanOptSoloStandard, lanOptSoloConcert, lanOptWhiteKey, lanOptLyricsPdf].forEach(
    (chk) => {
      chk?.addEventListener("change", () => {
        readLanPackPrefsFromUi();
        lanRepackBtn?.classList.remove("hidden");
      });
    }
  );

  lanRepackBtn?.addEventListener("click", () => {
    startLanShareSession(lanShareSongIds);
  });

  lanIpSelect?.addEventListener("change", async () => {
    const newIp = lanIpSelect.value;
    if (!newIp) return;
    try {
      const resp = await fetch("/api/lan-share/switch-ip", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ip: newIp }),
      });
      const data = await resp.json();
      if (resp.ok) {
        renderLanShareStatus(data);
      } else if (lanErrorText) {
        lanErrorText.textContent = data.error || "切換網卡失敗";
        lanErrorText.classList.remove("hidden");
      }
    } catch (err) {
      if (lanErrorText) {
        lanErrorText.textContent = `切換網卡失敗：${err.message}`;
        lanErrorText.classList.remove("hidden");
      }
    }
  });

  lanCopyUrlBtn?.addEventListener("click", async () => {
    const u = lanShareUrl?.value || "";
    if (!u) return;
    try {
      await navigator.clipboard.writeText(u);
      window.LyricsUI?.showToast?.("已複製分享網址", "ok", 2000);
    } catch {
      lanShareUrl?.select();
    }
  });

  lanStopShareBtn?.addEventListener("click", async () => {
    try {
      const resp = await fetch("/api/lan-share/stop", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ force: false }),
      });
      const data = await resp.json();
      if (resp.ok && data.stopped === false && data.active_downloads > 0) {
        if (!window.confirm(data.warning || "目前有 iPad 下載進行中，確定要強制停止嗎？")) {
          return;
        }
        await fetch("/api/lan-share/stop", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ force: true }),
        });
      }
      clearTimeout(lanSharePollTimer);
      lanShareLastStatus = { status: "idle" };
      lanShareModal?.classList.add("hidden");
      syncLanSharePill(lanShareLastStatus);
      window.LyricsUI?.showToast?.("已停止區網分享並清理暫存檔", "info", 2500);
    } catch (err) {
      window.LyricsUI?.showToast?.(`停止分享失敗：${err.message}`, "err", 4000);
    }
  });

  // ---- Offline PWA Pack Import & Install Banner ----
  const triggerPackPicker = () => packFileInput?.click();
  importPackBtn?.addEventListener("click", triggerPackPicker);
  emptyImportPackBtn?.addEventListener("click", triggerPackPicker);
  packFileInput?.addEventListener("change", async () => {
    const files = packFileInput.files ? Array.from(packFileInput.files) : [];
    packFileInput.value = "";
    if (files.length) await handlePackFileImport(files);
  });
  pwaInstallBannerClose?.addEventListener("click", () => {
    pwaInstallBanner?.classList.add("hidden");
  });
  if (OFFLINE_PWA) {
    if (pwaInstallBanner && !window.PianoStorage?.isStandaloneMode?.()) {
      pwaInstallBanner.classList.remove("hidden");
    }
    window.PianoStorage?.requestPersistentStorage?.();
  }

  window.PianoStudioDebug = {
    getPlaybackState: () => {
      const st = getActivePlaybackState();
      return {
        transportSource,
        activeAudioMode,
        handPracticeMode,
        midiPracticeMode,
        waitPlaying: Boolean(waitPlaying),
        canSplitHands: canUseSingleHandSplit(),
        samplerPlaying: Boolean(pianoSampler?.isPlaying?.()),
        samplerRate: pianoSampler?.getRate?.() ?? 1.0,
        samplerVoices: pianoSampler?.getActiveVoiceCount?.() ?? 0,
        stemPlaying: Boolean(stemPlaying),
        pianoHtmlPlaying: Boolean(!audioPiano.paused && !audioPiano.ended),
        pianoWaPlaying: Boolean(pianoWa.playing),
        t: st.t,
        mode: st.mode,
        path: st.path,
        playing: st.playing,
        solfegeSystem: pianoSolfegeSystem,
        activeStemCacheKey,
      };
    },
    getMidiState: () => {
      const ms = midiManager?.getState?.();
      return {
        mode: midiPracticeMode,
        waitPlaying: Boolean(waitPlaying),
        supported: Boolean(ms?.supported),
        connected: Boolean(ms?.connected),
        selectedDeviceId: ms?.selectedDeviceId || null,
        selectedDeviceName: ms?.selectedDeviceName || "",
        pressedMidis: ms ? Array.from(ms.pressedMidis) : [],
        sustainDown: Boolean(ms?.sustainDown),
        rollOverlay: pianoRoll?.getMidiOverlay?.() || null,
      };
    },
    setMidiPracticeMode: (mode) => setMidiPracticeMode(mode),
    getWaitEngineState: () => (waitEngine ? waitEngine.getState() : null),
    getFollowStats: () => (followEval ? followEval.getStats() : null),
    getFollowTargets: () => (followEval ? followEval.getTargets() : []),
    getUnifiedScoreSec: () => getUnifiedScoreSec(getActivePlaybackState()),
    getLastAccompTriggerCtxTime: () => lastAccompTriggerCtxTime,
    getWaitStartCtxTime: () => waitStartCtxTime,
    getAudioCtxCurrentTime: () => (audioCtx ? audioCtx.currentTime : 0),
  };

  // ---- PWA Camera QR Scanner (Option A: scan LAN share QR -> open download page) ----
  const scanQrPackBtn = document.getElementById("scan-qr-pack-btn");
  const emptyScanQrBtn = document.getElementById("empty-scan-qr-btn");
  const qrScanModal = document.getElementById("qr-scan-modal");
  const qrScanCloseBtn = document.getElementById("qr-scan-close-btn");
  const qrScanVideo = document.getElementById("qr-scan-video");
  const qrScanCanvas = document.getElementById("qr-scan-canvas");
  const qrViewfinder = document.getElementById("qr-viewfinder");
  const qrScanStatus = document.getElementById("qr-scan-status");
  const qrScanResult = document.getElementById("qr-scan-result");
  const qrScanUrlText = document.getElementById("qr-scan-url-text");
  const qrScanOpenLink = document.getElementById("qr-scan-open-link");
  const qrScanRetryBtn = document.getElementById("qr-scan-retry-btn");
  const qrPhotoFallbackBtn = document.getElementById("qr-photo-fallback-btn");
  const qrPhotoInput = document.getElementById("qr-photo-input");

  let qrStream = null;
  let qrRafId = null;
  let qrLastDecodeMs = 0;
  let qrScanGen = 0;

  function parseSafeQrHttpUrl(raw) {
    if (typeof raw !== "string") return null;
    const trimmed = raw.trim();
    if (!trimmed) return null;
    try {
      const u = new URL(trimmed);
      if (u.protocol === "http:" || u.protocol === "https:") return u.href;
    } catch { /* ignore */ }
    return null;
  }

  function showScannedQrUrl(safeUrl) {
    stopQrCamera();
    qrViewfinder?.classList.add("hidden");
    let openHref = safeUrl;
    try {
      const u = new URL(safeUrl);
      if (u.pathname.startsWith("/s/") && !u.searchParams.has("return")) {
        const ret = `${window.location.origin}${window.location.pathname}`;
        if (ret.startsWith("http://") || ret.startsWith("https://")) {
          u.searchParams.set("return", ret);
          openHref = u.href;
        }
      }
    } catch { /* ignore */ }
    if (qrScanStatus) qrScanStatus.textContent = "✅ 掃描成功！";
    if (qrScanUrlText) qrScanUrlText.textContent = safeUrl;
    if (qrScanOpenLink) qrScanOpenLink.href = openHref;
    qrScanResult?.classList.remove("hidden");
  }

  function stopQrCamera() {
    qrScanGen += 1;
    if (qrRafId !== null) {
      cancelAnimationFrame(qrRafId);
      qrRafId = null;
    }
    if (qrStream) {
      try {
        for (const tr of qrStream.getTracks()) tr.stop();
      } catch { /* ignore */ }
      qrStream = null;
    }
    if (qrScanVideo) {
      try { qrScanVideo.pause(); } catch { /* ignore */ }
      qrScanVideo.srcObject = null;
    }
  }

  function closeQrScanModal() {
    stopQrCamera();
    qrScanModal?.classList.add("hidden");
  }

  async function startQrScanner() {
    if (!qrScanModal || !qrScanVideo || !qrScanCanvas) return;
    stopQrCamera();
    const myGen = qrScanGen;
    qrScanModal.classList.remove("hidden");
    qrViewfinder?.classList.remove("hidden");
    qrScanResult?.classList.add("hidden");
    if (qrScanStatus) qrScanStatus.textContent = "正在開啟相機…";

    if (typeof window.jsQR !== "function") {
      if (qrScanStatus) qrScanStatus.textContent = "QR 解碼模組尚未載入，請重新整理後再試。";
      return;
    }
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function") {
      if (qrScanStatus) qrScanStatus.textContent = "此瀏覽器不支援即時相機預覽，請點下方「📸 拍照／從相簿辨識 QR」。";
      return;
    }

    try {
      qrScanVideo.setAttribute("playsinline", "");
      qrScanVideo.setAttribute("webkit-playsinline", "");
      qrScanVideo.muted = true;
      let stream = null;
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: "environment" } },
          audio: false,
        });
      } catch (_firstErr) {
        stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
      }
      if (myGen !== qrScanGen) {
        for (const tr of stream.getTracks()) tr.stop();
        return;
      }
      qrStream = stream;
      qrScanVideo.srcObject = stream;
      await qrScanVideo.play();
      if (myGen !== qrScanGen) return;
      if (qrScanStatus) qrScanStatus.textContent = "請將鏡頭對準電腦螢幕上的 PianoStudio QR 碼…";

      const ctx2d = qrScanCanvas.getContext("2d", { willReadFrequently: true });
      const tick = (now) => {
        if (myGen !== qrScanGen || !qrStream) return;
        if (now - qrLastDecodeMs >= 150 && qrScanVideo.readyState >= 2 && qrScanVideo.videoWidth > 0) {
          qrLastDecodeMs = now;
          const scale = Math.min(1, 640 / qrScanVideo.videoWidth);
          const cw = Math.max(1, Math.round(qrScanVideo.videoWidth * scale));
          const ch = Math.max(1, Math.round(qrScanVideo.videoHeight * scale));
          if (qrScanCanvas.width !== cw) qrScanCanvas.width = cw;
          if (qrScanCanvas.height !== ch) qrScanCanvas.height = ch;
          ctx2d.drawImage(qrScanVideo, 0, 0, cw, ch);
          const imgData = ctx2d.getImageData(0, 0, cw, ch);
          const decoded = window.jsQR(imgData.data, cw, ch, { inversionAttempts: "dontInvert" });
          if (decoded && decoded.data) {
            const safeUrl = parseSafeQrHttpUrl(decoded.data);
            if (safeUrl) {
              showScannedQrUrl(safeUrl);
              return;
            }
            if (qrScanStatus) qrScanStatus.textContent = "掃描到的不是有效網址，請繼續對準 PianoStudio QR 碼…";
          }
        }
        qrRafId = requestAnimationFrame(tick);
      };
      qrRafId = requestAnimationFrame(tick);
    } catch (err) {
      if (myGen !== qrScanGen) return;
      const msg =
        err?.name === "NotAllowedError"
          ? "未取得即時相機權限：可點下方「📸 拍照／從相簿辨識 QR」，或至 iPad 設定允許相機。"
          : `無法開啟即時相機（${err?.message || err?.name || "未知錯誤"}），請點下方「📸 拍照／從相簿辨識 QR」。`;
      if (qrScanStatus) qrScanStatus.textContent = msg;
    }
  }

  qrPhotoFallbackBtn?.addEventListener("click", () => {
    qrPhotoInput?.click();
  });
  qrPhotoInput?.addEventListener("change", () => {
    const file = qrPhotoInput.files?.[0];
    qrPhotoInput.value = "";
    if (!file || !qrScanCanvas || typeof window.jsQR !== "function") return;
    if (qrScanStatus) qrScanStatus.textContent = "正在辨識照片中的 QR 碼…";
    const objUrl = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      try {
        const scale = Math.min(1, 1024 / Math.max(1, img.naturalWidth || img.width));
        const cw = Math.max(1, Math.round((img.naturalWidth || img.width) * scale));
        const ch = Math.max(1, Math.round((img.naturalHeight || img.height) * scale));
        qrScanCanvas.width = cw;
        qrScanCanvas.height = ch;
        const ctx2d = qrScanCanvas.getContext("2d", { willReadFrequently: true });
        ctx2d.drawImage(img, 0, 0, cw, ch);
        const imgData = ctx2d.getImageData(0, 0, cw, ch);
        const decoded = window.jsQR(imgData.data, cw, ch, { inversionAttempts: "attemptBoth" });
        const safeUrl = decoded && decoded.data ? parseSafeQrHttpUrl(decoded.data) : null;
        if (safeUrl) {
          showScannedQrUrl(safeUrl);
        } else {
          if (qrScanStatus) qrScanStatus.textContent = "照片中未辨識到有效 QR 碼網址，請對準重拍一次。";
        }
      } catch (err) {
        if (qrScanStatus) qrScanStatus.textContent = `辨識失敗：${err?.message || err}`;
      } finally {
        URL.revokeObjectURL(objUrl);
      }
    };
    img.onerror = () => {
      URL.revokeObjectURL(objUrl);
      if (qrScanStatus) qrScanStatus.textContent = "無法讀取該照片，請重試。";
    };
    img.src = objUrl;
  });

  scanQrPackBtn?.addEventListener("click", startQrScanner);
  emptyScanQrBtn?.addEventListener("click", startQrScanner);
  qrScanCloseBtn?.addEventListener("click", closeQrScanModal);
  qrScanRetryBtn?.addEventListener("click", startQrScanner);
  qrScanModal?.addEventListener("click", (e) => {
    if (e.target === qrScanModal) closeQrScanModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && qrScanModal && !qrScanModal.classList.contains("hidden")) {
      closeQrScanModal();
    }
  });
  window.addEventListener("pagehide", stopQrCamera);

  refreshBtn?.addEventListener("click", loadSongs);
  loadSongs();
  if (!OFFLINE_PWA) {
    pollJobs();
    checkHealth(10);
  }
})();
