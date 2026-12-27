/* Synthesia-style falling-notes piano roll engine for PianoStudio.
 * Zero-dependency browser module (also Node-importable for parser testing).
 */
(function (root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (typeof window !== "undefined") {
    window.PianoRollEngine = api;
  }
})(typeof self !== "undefined" ? self : this, () => {
  const STEP_PC = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
  const BLACK_PCS = new Set([1, 3, 6, 8, 10]);
  const NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
  const SOLFEGE_MAP = { 0: "1", 2: "2", 4: "3", 5: "4", 7: "5", 9: "6", 11: "7" };
  const SOLFEGE_BAR_LABELS = ["1", "#1", "2", "#2", "3", "4", "#4", "5", "#5", "6", "#6", "7"];
  const SHARP_ORDER = ["F", "C", "G", "D", "A", "E", "B"];
  const FLAT_ORDER = ["B", "E", "A", "D", "G", "C", "F"];
  const SHARP_CHROM = { 1: "#1", 3: "#2", 6: "#4", 8: "#5", 10: "#6" };
  const FLAT_CHROM = { 1: "b2", 3: "b3", 6: "b5", 8: "b6", 10: "b7" };
  const FLAT_NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"];
  const SHARP_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
  const NATURAL_MAJOR_FIFTHS = { C: 0, D: 2, E: 4, F: -1, G: 1, A: 3, B: 5 };
  const METRONOME_BEAT_FACTORS = {
    whole: 4,
    half: 2,
    quarter: 1,
    eighth: 0.5,
    "16th": 0.25,
  };
  // Offset ratio of black key left edge relative to the boundary between adjacent white keys.
  const BLACK_OFFSET_RATIO = { 1: 0.60, 3: 0.40, 6: 0.62, 8: 0.50, 10: 0.38 };

  const COLORS = {
    LH: { white: "#f08cf8", black: "#c85ad8", border: "#ffd6ff", glow: "rgba(240, 140, 248, 0.72)", activeKeyBlack: "#e879f9" },
    RH: { white: "#79b8ff", black: "#3b82f6", border: "#dbeafe", glow: "rgba(121, 184, 255, 0.72)", activeKeyBlack: "#60a5fa" },
  };

  function defaultKeyInfo() {
    return { wnStart: 0, fifths: 0, mode: "major", doPc: 0 };
  }

  function defaultHandSplitMeta() {
    return {
      staves: 1,
      hasExplicitStaff1: false,
      hasExplicitStaff2: false,
      rhCount: 0,
      lhCount: 0,
      canSplitHands: false,
    };
  }

  function keyAlterForStep(step, fifths) {
    const s = String(step || "").toUpperCase();
    const f = Number(fifths) || 0;
    if (f > 0 && SHARP_ORDER.slice(0, f).includes(s)) return 1;
    if (f < 0 && FLAT_ORDER.slice(0, -f).includes(s)) return -1;
    return 0;
  }

  function parseKeyStringToInfo(keyStr) {
    if (typeof keyStr !== "string") return null;
    const match = keyStr.trim().match(/^([A-Ga-g])([#b]?)(?:\s*(major|minor|m))?$/i);
    if (!match) return null;

    const letter = match[1].toUpperCase();
    const accidental = match[2];
    const modeTxt = (match[3] || "major").toLowerCase();
    const mode = modeTxt === "minor" || modeTxt === "m" ? "minor" : "major";

    let tonicPc = STEP_PC[letter];
    if (accidental === "#") tonicPc += 1;
    else if (accidental === "b") tonicPc -= 1;
    tonicPc = ((tonicPc % 12) + 12) % 12;

    let fifths = NATURAL_MAJOR_FIFTHS[letter];
    if (accidental === "#") fifths += 7;
    else if (accidental === "b") fifths -= 7;
    if (mode === "minor") fifths -= 3;

    return {
      fifths,
      mode,
      doPc: mode === "minor" ? (tonicPc + 3) % 12 : tonicPc,
    };
  }

  function formatSolfegeLabel(midi, opts = {}) {
    const system = opts.system || "fixed";
    if (system !== "movable") {
      return SOLFEGE_BAR_LABELS[((midi % 12) + 12) % 12];
    }

    const effDoPc = (((Number(opts.doPc) || 0) % 12) + 12) % 12;
    const relPc = (((midi - effDoPc) % 12) + 12) % 12;
    if (SOLFEGE_MAP[relPc]) return SOLFEGE_MAP[relPc];

    const alter = Number(opts.alter) || 0;
    const fifths = Number(opts.fifths) || 0;
    const step = String(opts.step || "").toUpperCase();
    if (step) {
      const relAlter = alter - keyAlterForStep(step, fifths);
      if (relAlter < 0) return FLAT_CHROM[relPc];
      if (relAlter > 0) return SHARP_CHROM[relPc];
    }

    if (alter < 0 || (alter === 0 && fifths < 0)) {
      return FLAT_CHROM[relPc];
    }
    return SHARP_CHROM[relPc];
  }

  function formatMovableKeyBadge(keyInfo = {}) {
    const fifths = Number(keyInfo.fifths) || 0;
    const mode = keyInfo.mode === "minor" ? "minor" : "major";
    const doPc = (((Number(keyInfo.doPc) || 0) % 12) + 12) % 12;
    const names = fifths < 0 ? FLAT_NAMES : SHARP_NAMES;
    const majorName = names[doPc];

    if (mode === "minor") {
      const minorName = names[(doPc + 9) % 12];
      return "1=" + majorName + " (" + minorName + "m)";
    }
    return "1=" + majorName;
  }

  function getKeyInfoAtWn(keyChanges, wn) {
    const fallback = defaultKeyInfo();
    if (!Array.isArray(keyChanges) || keyChanges.length === 0) return fallback;
    let current = keyChanges[0] || fallback;
    const position = Number(wn) || 0;
    for (const entry of keyChanges) {
      if (entry && Number(entry.wnStart) <= position + 1e-6) current = entry;
    }
    return current;
  }

  function getDirectChildrenByTag(el, tagName) {
    const out = [];
    if (!el || !el.childNodes) return out;
    const target = tagName.toLowerCase();
    for (let i = 0; i < el.childNodes.length; i++) {
      const ch = el.childNodes[i];
      if (ch.nodeType === 1 && (ch.tagName || ch.nodeName || "").toLowerCase() === target) {
        out.push(ch);
      }
    }
    return out;
  }

  function getFirstChildByTag(el, tagName) {
    if (!el || !el.childNodes) return null;
    const target = tagName.toLowerCase();
    for (let i = 0; i < el.childNodes.length; i++) {
      const ch = el.childNodes[i];
      if (ch.nodeType === 1 && (ch.tagName || ch.nodeName || "").toLowerCase() === target) {
        return ch;
      }
    }
    return null;
  }

  function getChildText(el, tagName) {
    const ch = getFirstChildByTag(el, tagName);
    return ch && typeof ch.textContent === "string" ? ch.textContent.trim() : "";
  }

  function getAttr(el, name) {
    if (!el || typeof el.getAttribute !== "function") return "";
    return el.getAttribute(name) || "";
  }

  function parseMusicXml(xmlText, domParserOverride) {
    const ParserCtor = domParserOverride || (typeof DOMParser !== "undefined" ? DOMParser : null);
    if (!ParserCtor) {
      throw new Error("DOMParser is not available in this environment");
    }
    const parser = typeof ParserCtor === "function" ? new ParserCtor() : ParserCtor;
    const doc = parser.parseFromString(xmlText, "application/xml");
    const rootEl = doc && doc.documentElement ? doc.documentElement : doc;

    // Build part-id -> lowercased part-name map
    const partNames = new Map();
    const partList = getFirstChildByTag(rootEl, "part-list");
    if (partList) {
      for (const sp of getDirectChildrenByTag(partList, "score-part")) {
        const pid = getAttr(sp, "id");
        const name = getChildText(sp, "part-name").toLowerCase();
        if (pid) partNames.set(pid, name);
      }
    }

    const parts = getDirectChildrenByTag(rootEl, "part");
    if (!parts.length) {
      return {
        notes: [],
        measureStartsWn: [],
        minMidi: 48,
        maxMidi: 83,
        totalWn: 0,
        keyChanges: [defaultKeyInfo()],
        tempoEvents: [],
        hasMidScoreTempoChange: false,
        handSplitMeta: defaultHandSplitMeta(),
      };
    }

    // Prefer the Piano part on 3-staff Piano-Vocal scores
    let targetPart = parts[0];
    for (const p of parts) {
      const pid = getAttr(p, "id");
      if ((partNames.get(pid) || "").includes("piano")) {
        targetPart = p;
        break;
      }
    }

    const notes = [];
    const measureStartsWn = [];
    const openTies = new Map(); // `${hand}:${voice}:${midi}` -> noteObj
    let divisions = 1;
    let beats = 4;
    let beatType = 4;
    let measureStartWn = 0;
    let maxWnSeen = 0;
    let maxStaves = 1;
    const voiceLastStaff = new Map();
    let hasExplicitStaff1 = false;
    let hasExplicitStaff2 = false;
    let rhCount = 0;
    let lhCount = 0;
    let firstNoteWn = null;
    let keyChanges = [];
    const tempoEvents = [];
    const tempoEventKeys = new Set();

    const recordTempoEvent = (bpm, wn) => {
      bpm = Number(bpm);
      if (!Number.isFinite(bpm) || bpm <= 0 || !Number.isFinite(wn)) return;
      const dedupeKey = `${Math.round(wn * 1000)}:${Math.round(bpm * 10)}`;
      if (tempoEventKeys.has(dedupeKey)) return;
      tempoEventKeys.add(dedupeKey);
      tempoEvents.push({ wnStart: wn, bpm });
    };

    const parseDirectionTempos = (direction, wn) => {
      const soundEl = getFirstChildByTag(direction, "sound");
      if (soundEl) recordTempoEvent(getAttr(soundEl, "tempo"), wn);

      for (const directionType of getDirectChildrenByTag(direction, "direction-type")) {
        const metronome = getFirstChildByTag(directionType, "metronome");
        if (!metronome) continue;
        const beatUnit = getChildText(metronome, "beat-unit").toLowerCase();
        const perMinute = Number(getChildText(metronome, "per-minute"));
        const factor = METRONOME_BEAT_FACTORS[beatUnit];
        if (!factor || !Number.isFinite(perMinute) || perMinute <= 0) continue;
        const hasDot = Boolean(getFirstChildByTag(metronome, "beat-unit-dot"));
        recordTempoEvent(factor * (hasDot ? 1.5 : 1) * perMinute, wn);
      }
    };

    for (const measure of getDirectChildrenByTag(targetPart, "measure")) {
      measureStartsWn.push(measureStartWn);
      let curTicks = 0;
      let maxEndTicks = 0;
      let lastNoteStartTicks = 0;

      const children = measure.childNodes || [];
      for (let i = 0; i < children.length; i++) {
        const el = children[i];
        if (!el || el.nodeType !== 1) continue;
        const tag = (el.tagName || el.nodeName || "").toLowerCase();

        if (tag === "attributes") {
          const divTxt = getChildText(el, "divisions");
          if (divTxt) {
            const parsed = Number(divTxt);
            if (Number.isFinite(parsed) && parsed > 0) divisions = parsed;
          }
          const stavesTxt = getChildText(el, "staves");
          if (stavesTxt) {
            const parsedStaves = Number(stavesTxt);
            if (Number.isFinite(parsedStaves) && parsedStaves > 0) {
              maxStaves = Math.max(maxStaves, Math.floor(parsedStaves));
            }
          }
          const timeEl = getFirstChildByTag(el, "time");
          if (timeEl) {
            const bTxt = getChildText(timeEl, "beats");
            const btTxt = getChildText(timeEl, "beat-type");
            if (bTxt && Number(bTxt) > 0) beats = Number(bTxt);
            if (btTxt && Number(btTxt) > 0) beatType = Number(btTxt);
          }

          const keyEl = getFirstChildByTag(el, "key");
          if (keyEl) {
            const fifths = parseInt(getChildText(keyEl, "fifths"), 10) || 0;
            const mode = getChildText(keyEl, "mode").toLowerCase() === "minor" ? "minor" : "major";
            const doPc = (((fifths * 7) % 12) + 12) % 12;
            const wnStart = measureStartWn + curTicks / (divisions * 4);
            const entry = { wnStart, fifths, mode, doPc };
            const existingIndex = keyChanges.findIndex((k) => Math.abs(k.wnStart - wnStart) < 1e-9);
            if (existingIndex >= 0) keyChanges[existingIndex] = entry;
            else keyChanges.push(entry);
          }
          continue;
        }

        if (tag === "backup") {
          const dur = Number(getChildText(el, "duration")) || 0;
          curTicks = Math.max(0, curTicks - dur);
          continue;
        }

        if (tag === "forward") {
          const dur = Number(getChildText(el, "duration")) || 0;
          curTicks += dur;
          if (curTicks > maxEndTicks) maxEndTicks = curTicks;
          continue;
        }

        if (tag === "sound") {
          recordTempoEvent(getAttr(el, "tempo"), measureStartWn + curTicks / (divisions * 4));
          continue;
        }

        if (tag === "direction") {
          parseDirectionTempos(el, measureStartWn + curTicks / (divisions * 4));
          continue;
        }

        if (tag !== "note") continue;
        if (getFirstChildByTag(el, "grace")) continue;

        const isChord = Boolean(getFirstChildByTag(el, "chord"));
        const isRest = Boolean(getFirstChildByTag(el, "rest"));
        const dur = Math.max(0, Number(getChildText(el, "duration")) || 0);
        const startTicks = isChord ? lastNoteStartTicks : curTicks;
        const endTicks = startTicks + dur;

        if (!isChord) {
          lastNoteStartTicks = startTicks;
          curTicks = endTicks;
          if (endTicks > maxEndTicks) maxEndTicks = endTicks;
        }

        if (isRest || dur <= 0) continue;

        const pitchEl = getFirstChildByTag(el, "pitch");
        if (!pitchEl) continue;
        const step = getChildText(pitchEl, "step").toUpperCase();
        const octaveTxt = getChildText(pitchEl, "octave");
        if (!(step in STEP_PC) || octaveTxt === "") continue;
        const alter = Number(getChildText(pitchEl, "alter")) || 0;
        const octave = Number(octaveTxt);
        const midi = Math.round((octave + 1) * 12 + STEP_PC[step] + alter);
        if (midi < 21 || midi > 108) continue;

        const staffTxt = getChildText(el, "staff");
        const voice = getChildText(el, "voice") || "1";
        let hand;
        if (staffTxt === "1") {
          hand = "RH";
          hasExplicitStaff1 = true;
          voiceLastStaff.set(voice, "RH");
        } else if (staffTxt === "2") {
          hand = "LH";
          hasExplicitStaff2 = true;
          voiceLastStaff.set(voice, "LH");
        } else if (maxStaves >= 2 && voiceLastStaff.has(voice)) {
          hand = voiceLastStaff.get(voice);
        } else {
          hand = "RH";
        }

        let fingering = null;
        const notationsEl = getFirstChildByTag(el, "notations");
        if (notationsEl) {
          for (const techEl of getDirectChildrenByTag(notationsEl, "technical")) {
            const fTxt = getChildText(techEl, "fingering");
            if (fTxt) {
              const fNum = parseInt(fTxt, 10);
              if (fNum >= 1 && fNum <= 5) {
                fingering = fNum;
                break;
              }
            }
          }
        }

        let hasTieStart = false;
        let hasTieStop = false;
        for (const tEl of getDirectChildrenByTag(el, "tie")) {
          const tType = getAttr(tEl, "type").toLowerCase();
          if (tType === "start") hasTieStart = true;
          else if (tType === "stop") hasTieStop = true;
        }

        const wnStart = measureStartWn + startTicks / (divisions * 4);
        const wnEnd = measureStartWn + endTicks / (divisions * 4);
        if (wnEnd > maxWnSeen) maxWnSeen = wnEnd;

        const exactKey = `${hand}:${voice}:${midi}`;
        let matchedKey = null;
        let openNote = null;

        if (hasTieStop) {
          const cand = openTies.get(exactKey);
          if (cand && Math.abs(cand.wnEnd - wnStart) < 1e-3) {
            matchedKey = exactKey;
            openNote = cand;
          } else {
            // Fallback when voice ID changes across barlines
            for (const [k, n] of openTies.entries()) {
              if (n.hand === hand && n.midi === midi && Math.abs(n.wnEnd - wnStart) < 1e-3) {
                matchedKey = k;
                openNote = n;
                break;
              }
            }
          }
        }

        if (openNote) {
          openNote.wnEnd = wnEnd;
          if (matchedKey !== exactKey) {
            openTies.delete(matchedKey);
            if (hasTieStart) openTies.set(exactKey, openNote);
          } else if (!hasTieStart) {
            openTies.delete(exactKey);
          }
        } else {
          const nt = { midi, wnStart, wnEnd, hand, fingering, step, alter };
          notes.push(nt);
          firstNoteWn = firstNoteWn === null ? wnStart : Math.min(firstNoteWn, wnStart);
          if (hand === "LH") lhCount++;
          else rhCount++;
          if (hasTieStart) openTies.set(exactKey, nt);
        }
      }

      const nominalMeasureWn = beats / beatType;
      const measuredWn = maxEndTicks > 0 ? maxEndTicks / (divisions * 4) : 0;
      measureStartWn += Math.max(measuredWn, nominalMeasureWn);
    }

    notes.sort((a, b) => a.wnStart - b.wnStart || a.midi - b.midi);
    if (keyChanges.length === 0) keyChanges = [defaultKeyInfo()];
    tempoEvents.sort((a, b) => a.wnStart - b.wnStart);

    let hasMidScoreTempoChange = false;
    if (tempoEvents.length > 0) {
      let minBpm = Infinity;
      let maxBpm = -Infinity;
      for (const event of tempoEvents) {
        minBpm = Math.min(minBpm, event.bpm);
        maxBpm = Math.max(maxBpm, event.bpm);
      }
      hasMidScoreTempoChange =
        maxBpm - minBpm > 0.5 ||
        (tempoEvents.length === 1 &&
          firstNoteWn !== null &&
          tempoEvents[0].wnStart > firstNoteWn + 1e-3);
    }

    let minMidi = Infinity;
    let maxMidi = -Infinity;
    for (const n of notes) {
      if (n.midi < minMidi) minMidi = n.midi;
      if (n.midi > maxMidi) maxMidi = n.midi;
    }
    if (!Number.isFinite(minMidi) || !Number.isFinite(maxMidi)) {
      minMidi = 48;
      maxMidi = 83;
    }

    return {
      notes,
      measureStartsWn,
      minMidi,
      maxMidi,
      totalWn: Math.max(measureStartWn, maxWnSeen),
      keyChanges,
      tempoEvents,
      hasMidScoreTempoChange,
      handSplitMeta: {
        staves: maxStaves,
        hasExplicitStaff1,
        hasExplicitStaff2,
        rhCount,
        lhCount,
        canSplitHands: Boolean(
          maxStaves >= 2 && hasExplicitStaff1 && hasExplicitStaff2 && rhCount > 0 && lhCount > 0
        ),
      },
    };
  }

  function computeKeyRange(minMidi, maxMidi, rangeMode) {
    if (rangeMode === "88") return { minKey: 21, maxKey: 108 };
    let lo = Math.max(21, minMidi - 4);
    let hi = Math.min(108, maxMidi + 4);
    if (hi - lo < 36) {
      const mid = Math.round((lo + hi) / 2);
      lo = Math.max(21, mid - 18);
      hi = Math.min(108, lo + 36);
      if (hi === 108) lo = Math.max(21, 108 - 36);
    }
    // Snap down to white key C or F (or A0=21)
    while (lo > 21) {
      const pc = lo % 12;
      if (!BLACK_PCS.has(pc) && (pc === 0 || pc === 5)) break;
      lo--;
    }
    // Snap up to white key B or E (or C8=108)
    while (hi < 108) {
      const pc = hi % 12;
      if (!BLACK_PCS.has(pc) && (pc === 11 || pc === 4)) break;
      hi++;
    }
    return { minKey: lo, maxKey: hi };
  }

  function drawRoundedRect(ctx, x, y, w, h, r) {
    const rad = Math.max(0, Math.min(r, w / 2, h / 2));
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.lineTo(x + w - rad, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
    ctx.lineTo(x + w, y + h - rad);
    ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
    ctx.lineTo(x + rad, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
    ctx.lineTo(x, y + rad);
    ctx.quadraticCurveTo(x, y, x + rad, y);
    ctx.closePath();
  }

  class PianoRollView {
    constructor(canvas, options = {}) {
      this.canvas = canvas;
      this.ctx = canvas ? canvas.getContext("2d") : null;
      this.notes = [];
      this.measureStartsWn = [];
      this.minMidi = 48;
      this.maxMidi = 83;
      this.bpm = options.bpm || 100;
      this.currentWn = 0;
      this.isPlaying = false;
      this.rangeMode = options.rangeMode || "auto";
      this.keyLabelMode = options.keyLabelMode || "solfege";
      this.barLabelMode = options.barLabelMode || "solfege";
      this.lookaheadSec = options.lookaheadSec || 2.8;
      this.solfegeSystem = options.solfegeSystem || "fixed";
      this.mutedHands = { LH: false, RH: false };
      this.keyChanges = [defaultKeyInfo()];
      this.hasExplicitKeyInXml = false;
      this.keyHintInfo = null;
      this.tempoEvents = [];
      this._hasMidScoreTempoChange = false;
      this.handSplitMeta = defaultHandSplitMeta();
      this.midiOverlay = {
        pressedMidis: new Set(),
        waitingMidis: new Set(),
        flashes: new Map(),
      };

      this.cssWidth = 0;
      this.cssHeight = 0;
      this.dpr = 1;
      this.minKey = 48;
      this.maxKey = 83;
      this.whiteW = 24;
      this.blackW = 15;
      this.kbH = 110;
      this.waterfallH = 200;
      this.hitY = 200;
      this.keyRects = {};

      if (typeof ResizeObserver !== "undefined" && canvas && canvas.parentElement) {
        this._ro = new ResizeObserver(() => this.resize());
        this._ro.observe(canvas.parentElement);
      }
      this.resize();
    }

    _recomputeGeometry() {
      const range = computeKeyRange(this.minMidi, this.maxMidi, this.rangeMode);
      this.minKey = range.minKey;
      this.maxKey = range.maxKey;
      this.keyRects = {};
      if (this.cssWidth <= 0 || this.cssHeight <= 0) return;

      this.kbH = Math.round(Math.max(66, Math.min(150, this.cssHeight * 0.32)));
      this.kbH = Math.min(this.kbH, Math.max(48, this.cssHeight - 50));
      this.waterfallH = Math.max(40, this.cssHeight - this.kbH);
      this.hitY = this.waterfallH;

      let whiteCount = 0;
      for (let m = this.minKey; m <= this.maxKey; m++) {
        if (!BLACK_PCS.has(m % 12)) whiteCount++;
      }
      whiteCount = Math.max(1, whiteCount);
      this.whiteW = this.cssWidth / whiteCount;
      this.blackW = this.whiteW * 0.62;

      let wIdx = 0;
      for (let m = this.minKey; m <= this.maxKey; m++) {
        const pc = m % 12;
        const octave = Math.floor(m / 12) - 1;
        if (!BLACK_PCS.has(pc)) {
          this.keyRects[m] = { x: wIdx * this.whiteW, w: this.whiteW, isBlack: false, pc, octave };
          wIdx++;
        } else {
          const boundaryX = wIdx * this.whiteW;
          const ratio = BLACK_OFFSET_RATIO[pc] ?? 0.5;
          this.keyRects[m] = { x: boundaryX - this.blackW * ratio, w: this.blackW, isBlack: true, pc, octave };
        }
      }
    }

    resize() {
      if (!this.canvas || !this.canvas.parentElement) return;
      const parent = this.canvas.parentElement;
      const w = Math.max(0, Math.floor(parent.clientWidth || 0));
      const h = Math.max(0, Math.floor(parent.clientHeight || 0));
      if (w === 0 || h === 0) return;
      const dpr = Math.min(2, (typeof window !== "undefined" && window.devicePixelRatio) || 1);
      if (w === this.cssWidth && h === this.cssHeight && dpr === this.dpr) return;
      this.cssWidth = w;
      this.cssHeight = h;
      this.dpr = dpr;
      this.canvas.width = Math.round(w * dpr);
      this.canvas.height = Math.round(h * dpr);
      this._recomputeGeometry();
      this.render();
    }

    setScore(xmlText, bpm) {
      if (!xmlText) {
        this.clear();
        return;
      }
      try {
        const parsed = parseMusicXml(xmlText);
        this.notes = parsed.notes;
        this.measureStartsWn = parsed.measureStartsWn;
        this.minMidi = parsed.minMidi;
        this.maxMidi = parsed.maxMidi;
        this.keyChanges = parsed.keyChanges;
        this.hasExplicitKeyInXml = xmlText.includes("<key");
        this.tempoEvents = parsed.tempoEvents;
        this._hasMidScoreTempoChange = Boolean(parsed.hasMidScoreTempoChange);
        this.handSplitMeta = parsed.handSplitMeta;
      } catch {
        this.notes = [];
        this.measureStartsWn = [];
        this.minMidi = 48;
        this.maxMidi = 83;
        this.keyChanges = [defaultKeyInfo()];
        this.hasExplicitKeyInXml = false;
        this.tempoEvents = [];
        this._hasMidScoreTempoChange = false;
        this.handSplitMeta = defaultHandSplitMeta();
      }
      if (bpm && Number.isFinite(bpm) && bpm > 0) this.bpm = bpm;
      this.currentWn = 0;
      if (this.cssWidth <= 0 || this.cssHeight <= 0) this.resize();
      this._recomputeGeometry();
      this.render();
    }

    clear() {
      this.notes = [];
      this.measureStartsWn = [];
      this.minMidi = 48;
      this.maxMidi = 83;
      this.currentWn = 0;
      this.mutedHands = { LH: false, RH: false };
      this.keyChanges = [defaultKeyInfo()];
      this.hasExplicitKeyInXml = false;
      this.keyHintInfo = null;
      this.tempoEvents = [];
      this._hasMidScoreTempoChange = false;
      this.handSplitMeta = defaultHandSplitMeta();
      this.midiOverlay = {
        pressedMidis: new Set(),
        waitingMidis: new Set(),
        flashes: new Map(),
      };
      this._recomputeGeometry();
      this.render();
    }

    setTime(wn, playing = false) {
      this.currentWn = Math.max(0, wn || 0);
      this.isPlaying = Boolean(playing);
      this.render();
    }

    getNotes() {
      return this.notes;
    }

    getHandSplitMeta() {
      return this.handSplitMeta;
    }

    hasMidScoreTempoChange() {
      return this._hasMidScoreTempoChange;
    }

    getCurrentKeyInfo(wn) {
      const pos = wn === undefined ? this.currentWn : wn;
      if (this.hasExplicitKeyInXml) return getKeyInfoAtWn(this.keyChanges, pos);
      return this.keyHintInfo || this.keyChanges[0] || defaultKeyInfo();
    }

    setOptions(opts = {}) {
      let needGeom = false;
      if (opts.rangeMode && opts.rangeMode !== this.rangeMode) {
        this.rangeMode = opts.rangeMode;
        needGeom = true;
      }
      if (opts.keyLabelMode && opts.keyLabelMode !== this.keyLabelMode) {
        this.keyLabelMode = opts.keyLabelMode;
      }
      if (opts.barLabelMode && opts.barLabelMode !== this.barLabelMode) {
        this.barLabelMode = opts.barLabelMode;
      }
      if (opts.bpm && Number.isFinite(opts.bpm) && opts.bpm > 0) {
        this.bpm = opts.bpm;
      }
      if (opts.solfegeSystem === "fixed" || opts.solfegeSystem === "movable") {
        this.solfegeSystem = opts.solfegeSystem;
      }
      if (opts.mutedHands) {
        this.mutedHands = {
          LH: Boolean(opts.mutedHands.LH),
          RH: Boolean(opts.mutedHands.RH),
        };
      }
      if (Object.prototype.hasOwnProperty.call(opts, "keyHint")) {
        this.keyHintInfo = typeof opts.keyHint === "string"
          ? parseKeyStringToInfo(opts.keyHint)
          : null;
      }
      if (this.cssWidth <= 0 || this.cssHeight <= 0) this.resize();
      if (needGeom) this._recomputeGeometry();
      this.render();
    }

    setMidiOverlay(overlay) {
      const ov = overlay && typeof overlay === "object" ? overlay : {};
      const pressed = new Set();
      if (ov.pressedMidis) {
        for (const m of ov.pressedMidis) {
          if (Number.isFinite(Number(m))) pressed.add(Number(m));
        }
      }
      const waiting = new Set();
      if (ov.waitingMidis) {
        for (const m of ov.waitingMidis) {
          if (Number.isFinite(Number(m))) waiting.add(Number(m));
        }
      }
      const flashes = new Map();
      if (ov.flashes instanceof Map) {
        for (const [m, info] of ov.flashes.entries()) {
          if (Number.isFinite(Number(m)) && info && (info.kind === "hit" || info.kind === "wrong")) {
            flashes.set(Number(m), {
              kind: info.kind,
              untilMs: Number.isFinite(info.untilMs) ? info.untilMs : Infinity,
            });
          }
        }
      } else if (Array.isArray(ov.flashes)) {
        for (const item of ov.flashes) {
          if (item && Number.isFinite(Number(item.midi)) && (item.kind === "hit" || item.kind === "wrong")) {
            flashes.set(Number(item.midi), {
              kind: item.kind,
              untilMs: Number.isFinite(item.untilMs) ? item.untilMs : Infinity,
            });
          }
        }
      } else if (ov.flashes && typeof ov.flashes === "object") {
        for (const k of Object.keys(ov.flashes)) {
          const m = Number(k);
          const info = ov.flashes[k];
          if (Number.isFinite(m) && info) {
            const kind = typeof info === "string" ? info : info.kind;
            if (kind === "hit" || kind === "wrong") {
              flashes.set(m, {
                kind,
                untilMs: typeof info === "object" && Number.isFinite(info.untilMs) ? info.untilMs : Infinity,
              });
            }
          }
        }
      }
      this.midiOverlay = { pressedMidis: pressed, waitingMidis: waiting, flashes };
      this.render();
    }

    getMidiOverlay() {
      const nowMs = typeof performance !== "undefined" && performance.now ? performance.now() : Date.now();
      const flashList = [];
      for (const [midi, info] of this.midiOverlay.flashes.entries()) {
        if (info.untilMs > nowMs) {
          flashList.push({ midi, kind: info.kind, untilMs: info.untilMs });
        }
      }
      return {
        pressedMidis: Array.from(this.midiOverlay.pressedMidis),
        waitingMidis: Array.from(this.midiOverlay.waitingMidis),
        flashes: flashList,
      };
    }

    render() {
      if (!this.ctx || this.cssWidth <= 0 || this.cssHeight <= 0) return;
      const ctx = this.ctx;
      const w = this.cssWidth;
      const hitY = this.hitY;
      const wfH = this.waterfallH;
      const kbH = this.kbH;
      const lookaheadWn = Math.max(0.05, this.lookaheadSec * (this.bpm / 240));
      const wnNow = this.currentWn;
      const wnMax = wnNow + lookaheadWn;

      ctx.save();
      ctx.scale(this.dpr, this.dpr);

      // 1. Waterfall background
      ctx.fillStyle = "#0a0c12";
      ctx.fillRect(0, 0, w, wfH);

      // Subtle black-key lane shading + octave gridlines
      for (let m = this.minKey; m <= this.maxKey; m++) {
        const kr = this.keyRects[m];
        if (!kr) continue;
        if (kr.isBlack) {
          ctx.fillStyle = "rgba(0, 0, 0, 0.28)";
          ctx.fillRect(kr.x, 0, kr.w, wfH);
        } else if (kr.pc === 0) {
          ctx.fillStyle = "rgba(255, 255, 255, 0.10)";
          ctx.fillRect(kr.x, 0, 1, wfH);
        } else if (kr.pc === 5) {
          ctx.fillStyle = "rgba(255, 255, 255, 0.04)";
          ctx.fillRect(kr.x, 0, 1, wfH);
        }
      }

      // Moving horizontal measure gridlines
      ctx.strokeStyle = "rgba(255, 255, 255, 0.07)";
      ctx.lineWidth = 1;
      for (let i = 0; i < this.measureStartsWn.length; i++) {
        const mWn = this.measureStartsWn[i];
        if (mWn < wnNow) continue;
        if (mWn > wnMax) break;
        const y = Math.round(hitY - ((mWn - wnNow) / lookaheadWn) * wfH) + 0.5;
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(w, y);
        ctx.stroke();
      }

      // Collect visible falling notes & currently active keys
      const releaseBaseWn = 0.065 * (this.bpm / 240);
      const activeHands = new Map(); // midi -> { hand: "LH" | "RH", elapsedWn: number }
      const whiteBars = [];
      const blackBars = [];

      for (let i = 0; i < this.notes.length; i++) {
        const nt = this.notes[i];
        if (nt.wnStart > wnMax) break; // sorted by wnStart
        if (nt.wnEnd < wnNow) continue;
        const kr = this.keyRects[nt.midi];
        if (!kr) continue;
        const durWn = Math.max(0, nt.wnEnd - nt.wnStart);
        const effEndWn = nt.wnEnd - Math.min(durWn * 0.25, releaseBaseWn);
        if (nt.wnStart <= wnNow && wnNow < effEndWn) {
          const elapsedWn = wnNow - nt.wnStart;
          const prev = activeHands.get(nt.midi);
          if (!prev || elapsedWn < prev.elapsedWn) {
            activeHands.set(nt.midi, { hand: nt.hand, elapsedWn });
          }
        }
        if (kr.isBlack) blackBars.push({ nt, kr, effEndWn });
        else whiteBars.push({ nt, kr, effEndWn });
      }

      // 2. Falling note bars (white-key bars first, black-key bars on top)
      const drawBars = (list) => {
        for (const { nt, kr, effEndWn } of list) {
          const rawBottom = hitY - ((nt.wnStart - wnNow) / lookaheadWn) * wfH;
          const rawTop = hitY - ((effEndWn - wnNow) / lookaheadWn) * wfH;
          const rawH = rawBottom - rawTop;
          if (rawBottom <= 0 || rawTop >= hitY || rawH <= 1) continue;
          const yTop = Math.max(-8, rawTop);
          const yBottom = Math.min(hitY + 12, rawBottom);
          const barH = yBottom - yTop;
          if (barH <= 1) continue;
          const pad = kr.isBlack ? 0.5 : 1.0;
          const bx = kr.x + pad;
          const bw = Math.max(3, kr.w - pad * 2);
          const pal = COLORS[nt.hand] || COLORS.RH;
          const rad = Math.min(5, bw * 0.3, barH * 0.35);
          const isMuted = Boolean(this.mutedHands && this.mutedHands[nt.hand]);

          drawRoundedRect(ctx, bx, yTop, bw, barH, rad);
          ctx.fillStyle = kr.isBlack ? pal.black : pal.white;
          if (isMuted) {
            ctx.save();
            ctx.globalAlpha = 0.38;
            ctx.fill();
            ctx.restore();
          } else {
            ctx.fill();
          }

          ctx.strokeStyle = pal.border;
          ctx.lineWidth = 0.8;
          if (isMuted) {
            ctx.save();
            ctx.globalAlpha = 0.85;
            ctx.setLineDash([4, 3]);
            ctx.stroke();
            ctx.restore();
          } else {
            ctx.stroke();
          }

          // Note label (solfege / note name / fingering) sinks naturally with the bar bottom
          let barText = "";
          if (this.barLabelMode === "solfege") {
            const kInfo = this.getCurrentKeyInfo(nt.wnStart);
            barText = formatSolfegeLabel(nt.midi, {
              system: this.solfegeSystem,
              doPc: kInfo.doPc,
              alter: nt.alter,
              fifths: kInfo.fifths,
              step: nt.step,
            });
          } else if (this.barLabelMode === "note") {
            barText = NOTE_NAMES[kr.pc] || "";
          } else if (this.barLabelMode === "fingering" && nt.fingering) {
            barText = String(nt.fingering);
          }
          if (barText && rawH >= 14 && bw >= (barText.length > 1 ? 12 : 10)) {
            const fontSize =
              barText.length > 1
                ? Math.max(8, Math.min(11, Math.floor(bw * 0.52)))
                : Math.max(9, Math.min(13, Math.floor(bw * 0.65)));
            const ty = rawBottom - 3;
            if (ty > 0 && ty - fontSize < hitY) {
              ctx.save();
              ctx.globalAlpha = isMuted ? 0.92 : 1.0;
              ctx.font = `700 ${fontSize}px system-ui, -apple-system, sans-serif`;
              ctx.textAlign = "center";
              ctx.textBaseline = "bottom";
              ctx.lineWidth = 3;
              ctx.setLineDash([]);
              ctx.strokeStyle = "rgba(10, 12, 18, 0.88)";
              ctx.strokeText(barText, bx + bw / 2, ty);
              ctx.fillStyle = "#ffffff";
              ctx.fillText(barText, bx + bw / 2, ty);
              ctx.restore();
            }
          }
        }
      };

      // Clip waterfall so bars and labels sink naturally behind the keyboard felt line
      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, w, hitY);
      ctx.clip();
      drawBars(whiteBars);
      drawBars(blackBars);
      ctx.restore();

      // 3. Red felt strip along keyboard top edge
      const feltGrad = ctx.createLinearGradient(0, hitY - 2, 0, hitY + 2);
      feltGrad.addColorStop(0, "#7f1d1d");
      feltGrad.addColorStop(0.5, "#ef4444");
      feltGrad.addColorStop(1, "#450a0a");
      ctx.fillStyle = feltGrad;
      ctx.fillRect(0, hitY - 2, w, 4);

      // 4. Piano keyboard (white keys first, black keys on top)
      const midiOv = this.midiOverlay || { pressedMidis: new Set(), waitingMidis: new Set(), flashes: new Map() };
      const nowOverlayMs = typeof performance !== "undefined" && performance.now ? performance.now() : Date.now();
      const getMidiFlashKind = (midi) => {
        const f = midiOv.flashes.get(midi);
        return f && f.untilMs > nowOverlayMs ? f.kind : null;
      };
      const whiteFontSize = Math.max(8, Math.min(16, Math.floor(this.whiteW * 0.50)));
      const activeKeyInfo = this.getCurrentKeyInfo(wnNow);
      for (let m = this.minKey; m <= this.maxKey; m++) {
        const kr = this.keyRects[m];
        if (!kr || kr.isBlack) continue;
        const hand = activeHands.get(m)?.hand;
        const isMuted = Boolean(hand && this.mutedHands && this.mutedHands[hand]);

        const baseGrad = ctx.createLinearGradient(0, hitY + 1, 0, hitY + kbH);
        baseGrad.addColorStop(0, "#f8fafc");
        baseGrad.addColorStop(0.85, "#ffffff");
        baseGrad.addColorStop(1, "#e2e8f0");
        ctx.fillStyle = baseGrad;
        ctx.fillRect(kr.x, hitY + 1, kr.w, kbH - 1);

        if (hand) {
          const pal = COLORS[hand];
          const kg = ctx.createLinearGradient(0, hitY + 1, 0, hitY + kbH);
          kg.addColorStop(0, "#ffffff");
          kg.addColorStop(0.18, pal.white);
          kg.addColorStop(1, pal.black);
          ctx.save();
          if (isMuted) ctx.globalAlpha = 0.42;
          ctx.fillStyle = kg;
          ctx.fillRect(kr.x, hitY + 1, kr.w, kbH - 1);
          ctx.restore();
        }

        // White-key MIDI overlay (drawn BEFORE black keys so it never covers black keys)
        const flashKind = getMidiFlashKind(m);
        const isPressed = midiOv.pressedMidis.has(m);
        const isWaiting = midiOv.waitingMidis.has(m);
        if (flashKind || isPressed) {
          ctx.save();
          ctx.fillStyle =
            flashKind === "hit"
              ? "rgba(34, 197, 94, 0.46)"
              : flashKind === "wrong"
              ? "rgba(239, 68, 68, 0.48)"
              : "rgba(245, 158, 11, 0.40)";
          ctx.fillRect(kr.x + 0.5, hitY + 1, Math.max(1, kr.w - 1), kbH - 2);
          ctx.strokeStyle =
            flashKind === "hit" ? "#16a34a" : flashKind === "wrong" ? "#dc2626" : "#d97706";
          ctx.lineWidth = 2;
          ctx.strokeRect(kr.x + 1, hitY + 2, Math.max(1, kr.w - 2), kbH - 4);
          ctx.restore();
        }
        if (isWaiting) {
          ctx.save();
          ctx.fillStyle = "rgba(56, 189, 248, 0.24)";
          ctx.fillRect(kr.x + 1, hitY + 2, Math.max(1, kr.w - 2), kbH - 4);
          ctx.strokeStyle = "#38bdf8";
          ctx.lineWidth = 2.4;
          ctx.strokeRect(kr.x + 1.5, hitY + 2.5, Math.max(1, kr.w - 3), kbH - 5);
          ctx.fillStyle = "#facc15";
          ctx.beginPath();
          ctx.arc(kr.x + kr.w / 2, hitY + Math.min(16, kbH * 0.16), Math.max(3, Math.min(5.5, kr.w * 0.2)), 0, Math.PI * 2);
          ctx.fill();
          ctx.restore();
        }

        ctx.strokeStyle = "#334155";
        ctx.lineWidth = 0.75;
        ctx.strokeRect(kr.x, hitY + 1, kr.w, kbH - 1);

        // Key labels
        const cx = kr.x + kr.w / 2;
        if (this.keyLabelMode === "solfege" && this.whiteW >= 8) {
          let lbl = SOLFEGE_MAP[kr.pc] || "";
          let movableDiatonic = true;
          if (this.solfegeSystem === "movable") {
            const relPc = (((m - activeKeyInfo.doPc) % 12) + 12) % 12;
            lbl = SOLFEGE_MAP[relPc] || "";
            movableDiatonic = Boolean(lbl);
          }
          ctx.font = `700 ${whiteFontSize}px system-ui, -apple-system, sans-serif`;
          ctx.textAlign = "center";
          ctx.textBaseline = "bottom";
          ctx.fillStyle = "#0f172a";
          if (lbl) {
            ctx.fillText(lbl, cx, hitY + kbH - 6);
          }
          if (m === 60 && this.whiteW >= 14) {
            ctx.font = `700 ${Math.max(8, Math.floor(whiteFontSize * 0.68))}px system-ui, sans-serif`;
            ctx.fillStyle = hand ? "#0f172a" : "#0284c7";
            if (this.solfegeSystem !== "movable" || movableDiatonic) {
              ctx.fillText("C4", cx, hitY + kbH - whiteFontSize - 8);
            } else {
              ctx.fillText("C4", cx, hitY + kbH - 6);
            }
          }
        } else if (this.keyLabelMode === "note" && this.whiteW >= 8) {
          const lbl = kr.pc === 0 ? `C${kr.octave}` : NOTE_NAMES[kr.pc];
          ctx.font = `700 ${Math.max(8, whiteFontSize - (kr.pc === 0 ? 1 : 0))}px system-ui, sans-serif`;
          ctx.textAlign = "center";
          ctx.textBaseline = "bottom";
          ctx.fillStyle = hand ? "#0f172a" : kr.pc === 0 ? "#0284c7" : "#0f172a";
          ctx.fillText(lbl, cx, hitY + kbH - 6);
        }
      }

      // Black keys on top
      const blackH = Math.round(kbH * 0.62);
      for (let m = this.minKey; m <= this.maxKey; m++) {
        const kr = this.keyRects[m];
        if (!kr || !kr.isBlack) continue;
        const hand = activeHands.get(m)?.hand;
        const isMuted = Boolean(hand && this.mutedHands && this.mutedHands[hand]);

        const idleBg = ctx.createLinearGradient(0, hitY + 1, 0, hitY + blackH);
        idleBg.addColorStop(0, "#27272a");
        idleBg.addColorStop(0.82, "#09090b");
        idleBg.addColorStop(1, "#18181b");
        ctx.fillStyle = idleBg;
        drawRoundedRect(ctx, kr.x, hitY + 1, kr.w, blackH, 3);
        ctx.fill();

        if (hand) {
          const pal = COLORS[hand];
          const bg = ctx.createLinearGradient(0, hitY + 1, 0, hitY + blackH);
          bg.addColorStop(0, pal.white);
          bg.addColorStop(0.35, pal.activeKeyBlack);
          bg.addColorStop(1, pal.black);
          ctx.save();
          if (isMuted) ctx.globalAlpha = 0.42;
          ctx.fillStyle = bg;
          drawRoundedRect(ctx, kr.x, hitY + 1, kr.w, blackH, 3);
          ctx.fill();
          ctx.strokeStyle = pal.border;
          ctx.lineWidth = 1;
          ctx.stroke();
          ctx.restore();
        } else {
          ctx.strokeStyle = "#000000";
          ctx.lineWidth = 0.8;
          ctx.stroke();
          // Glossy inner edge highlight
          ctx.fillStyle = "rgba(255, 255, 255, 0.14)";
          ctx.fillRect(kr.x + 2, hitY + 2, Math.max(1, kr.w - 4), Math.max(4, blackH - 12));
        }

        // Black-key MIDI overlay (drawn on top of black key)
        const flashKindB = getMidiFlashKind(m);
        const isPressedB = midiOv.pressedMidis.has(m);
        const isWaitingB = midiOv.waitingMidis.has(m);
        if (flashKindB || isPressedB) {
          ctx.save();
          ctx.fillStyle =
            flashKindB === "hit"
              ? "rgba(34, 197, 94, 0.62)"
              : flashKindB === "wrong"
              ? "rgba(239, 68, 68, 0.65)"
              : "rgba(245, 158, 11, 0.56)";
          drawRoundedRect(ctx, kr.x + 0.5, hitY + 1, Math.max(1, kr.w - 1), blackH - 1, 3);
          ctx.fill();
          ctx.strokeStyle =
            flashKindB === "hit" ? "#4ade80" : flashKindB === "wrong" ? "#f87171" : "#fbbf24";
          ctx.lineWidth = 1.6;
          ctx.stroke();
          ctx.restore();
        }
        if (isWaitingB) {
          ctx.save();
          ctx.strokeStyle = "#38bdf8";
          ctx.lineWidth = 2.2;
          drawRoundedRect(ctx, kr.x + 1, hitY + 2, Math.max(1, kr.w - 2), blackH - 3, 3);
          ctx.stroke();
          ctx.fillStyle = "#facc15";
          ctx.beginPath();
          ctx.arc(kr.x + kr.w / 2, hitY + Math.min(13, blackH * 0.22), Math.max(2.5, Math.min(4.5, kr.w * 0.24)), 0, Math.PI * 2);
          ctx.fill();
          ctx.restore();
        }

        if (
          this.keyLabelMode === "solfege" &&
          this.solfegeSystem === "movable" &&
          this.blackW >= 9
        ) {
          const relPc = (((m - activeKeyInfo.doPc) % 12) + 12) % 12;
          const lbl = SOLFEGE_MAP[relPc];
          if (lbl) {
            ctx.save();
            ctx.font = `700 ${Math.max(8, Math.min(12, Math.floor(this.blackW * 0.58)))}px system-ui, sans-serif`;
            ctx.textAlign = "center";
            ctx.textBaseline = "bottom";
            ctx.lineWidth = 3;
            ctx.strokeStyle = "rgba(0, 0, 0, 0.92)";
            ctx.strokeText(lbl, kr.x + kr.w / 2, hitY + blackH - 5);
            ctx.fillStyle = "#ffffff";
            ctx.fillText(lbl, kr.x + kr.w / 2, hitY + blackH - 5);
            ctx.restore();
          }
        }
      }

      // 5. Active note hit glow burst at keyboard contact edge (attack-to-sustain envelope)
      if (activeHands.size > 0) {
        ctx.save();
        ctx.globalCompositeOperation = "screen";
        const baseR = Math.max(14, this.whiteW * 1.1);
        const secPerWn = 240 / Math.max(30, this.bpm);
        for (const [m, info] of activeHands.entries()) {
          const kr = this.keyRects[m];
          if (!kr) continue;
          const pal = COLORS[info.hand] || COLORS.RH;
          const elapsedSec = info.elapsedWn * secPerWn;
          const intensity = elapsedSec < 0.14 ? 1.0 - 0.35 * (elapsedSec / 0.14) : 0.65;
          const r = baseR * (0.85 + 0.25 * intensity);
          const gx = kr.x + kr.w / 2;
          const grad = ctx.createRadialGradient(gx, hitY, 1, gx, hitY, r);
          grad.addColorStop(0, `rgba(255, 255, 255, ${(0.95 * intensity).toFixed(3)})`);
          grad.addColorStop(0.32, pal.glow);
          ctx.globalAlpha = intensity * (this.mutedHands && this.mutedHands[info.hand] ? 0.42 : 1);
          grad.addColorStop(1, "rgba(0, 0, 0, 0)");
          ctx.fillStyle = grad;
          ctx.fillRect(gx - r, hitY - r, r * 2, r * 2);
        }
        ctx.restore();
      }

      ctx.restore();
    }
  }

  return {
    parseMusicXml,
    computeKeyRange,
    PianoRollView,
    keyAlterForStep,
    parseKeyStringToInfo,
    formatSolfegeLabel,
    formatMovableKeyBadge,
    getKeyInfoAtWn,
  };
});
