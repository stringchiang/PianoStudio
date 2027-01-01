/* Jianpu (Chinese numbered musical notation) parser & SVG renderer for PianoStudio.
 * Zero-dependency browser module (also Node-importable for parser testing).
 */
(function (root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (typeof window !== "undefined") {
    window.JianpuRenderer = api;
  }
})(typeof self !== "undefined" ? self : this, () => {
  const SVG_NS = "http://www.w3.org/2000/svg";
  const STEP_PC = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
  const SHARP_ORDER = ["F", "C", "G", "D", "A", "E", "B"];
  const FLAT_ORDER = ["B", "E", "A", "D", "G", "C", "F"];
  const FLAT_NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"];
  const SHARP_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
  const DIATONIC_MAP = { 0: "1", 2: "2", 4: "3", 5: "4", 7: "5", 9: "6", 11: "7" };
  const SHARP_MAP = { 1: ["1", "♯"], 3: ["2", "♯"], 6: ["4", "♯"], 8: ["5", "♯"], 10: ["6", "♯"] };
  const FLAT_MAP = { 1: ["2", "♭"], 3: ["3", "♭"], 6: ["5", "♭"], 8: ["6", "♭"], 10: ["7", "♭"] };

  const HARMONY_KIND_MAP = {
    major: "",
    minor: "m",
    dominant: "7",
    "major-seventh": "maj7",
    "minor-seventh": "m7",
    diminished: "dim",
    "diminished-seventh": "dim7",
    "half-diminished": "m7b5",
    augmented: "aug",
    "augmented-seventh": "aug7",
    "suspended-fourth": "sus4",
    "suspended-second": "sus2",
    power: "5",
    "major-sixth": "6",
    "minor-sixth": "m6",
    "dominant-ninth": "9",
    "major-ninth": "maj9",
    "minor-ninth": "m9",
    "dominant-11th": "11",
    "dominant-13th": "13",
    "major-minor": "m(maj7)",
    none: "",
  };

  const TYPE_TO_RHYTHM = {
    breve: { underlines: 0, dashes: 7 },
    whole: { underlines: 0, dashes: 3 },
    half: { underlines: 0, dashes: 1 },
    quarter: { underlines: 0, dashes: 0 },
    eighth: { underlines: 1, dashes: 0 },
    "16th": { underlines: 2, dashes: 0 },
    "32nd": { underlines: 3, dashes: 0 },
    "64th": { underlines: 3, dashes: 0 },
  };

  const FIFTHS_TO_MAJOR_PC = [0, 7, 2, 9, 4, 11, 6, 1]; // index = fifths for >= 0
  const NEG_FIFTHS_TO_MAJOR_PC = [0, 5, 10, 3, 8, 1, 6, 11]; // index = -fifths for < 0

  function defaultKeyInfo() {
    return { wnStart: 0, fifths: 0, mode: "major", doPc: 0 };
  }

  function fifthsToDoPc(fifths) {
    const f = Math.max(-7, Math.min(7, Math.round(Number(fifths) || 0)));
    return f >= 0 ? FIFTHS_TO_MAJOR_PC[f] : NEG_FIFTHS_TO_MAJOR_PC[-f];
  }

  function keyAlterForStep(step, fifths) {
    const s = String(step || "").toUpperCase();
    const f = Math.round(Number(fifths) || 0);
    if (f > 0 && SHARP_ORDER.slice(0, f).includes(s)) return 1;
    if (f < 0 && FLAT_ORDER.slice(0, -f).includes(s)) return -1;
    return 0;
  }

  function alterToAscii(alter) {
    const a = Math.round(Number(alter) || 0);
    if (a === 1) return "#";
    if (a === 2) return "##";
    if (a === -1) return "b";
    if (a === -2) return "bb";
    return "";
  }

  function midiToJianpuNote(noteObj, keyInfo, system = "movable") {
    const obj = typeof noteObj === "number" ? { midi: noteObj } : (noteObj || {});
    const midi = Math.round(Number(obj.midi));
    if (!Number.isFinite(midi)) {
      return { digit: "0", accidental: "", octaveShift: 0, midi: 60 };
    }
    const k = keyInfo || defaultKeyInfo();
    const sys = system === "fixed" ? "fixed" : "movable";
    const fifths = Number(k.fifths) || 0;
    const effDoPc = (((Number(k.doPc) || 0) % 12) + 12) % 12;

    const doMidiBase =
      sys === "fixed"
        ? 60
        : effDoPc <= 6
          ? 60 + effDoPc
          : 48 + effDoPc;

    const semis = midi - doMidiBase;
    const octaveShift = Math.floor(semis / 12);
    const relPc = ((semis % 12) + 12) % 12;

    if (DIATONIC_MAP[relPc]) {
      return { digit: DIATONIC_MAP[relPc], accidental: "", octaveShift, midi };
    }

    const alter = Number(obj.alter) || 0;
    const step = String(obj.step || "").toUpperCase();
    let preferFlat = false;
    if (sys === "fixed") {
      if (alter < 0) preferFlat = true;
      else if (alter > 0) preferFlat = false;
      else preferFlat = fifths < 0;
    } else if (step) {
      const relAlter = alter - keyAlterForStep(step, fifths);
      if (relAlter < 0) preferFlat = true;
      else if (relAlter > 0) preferFlat = false;
      else preferFlat = alter < 0 || (alter === 0 && fifths < 0);
    } else {
      preferFlat = alter < 0 || (alter === 0 && fifths < 0);
    }

    const pair = preferFlat ? FLAT_MAP[relPc] : SHARP_MAP[relPc];
    return {
      digit: pair ? pair[0] : "1",
      accidental: pair ? pair[1] : "",
      octaveShift,
      midi,
    };
  }

  function formatKeyHeader(keyInfo, system = "movable") {
    const k = keyInfo || defaultKeyInfo();
    const fifths = Number(k.fifths) || 0;
    const mode = k.mode === "minor" ? "minor" : "major";
    const doPc = (((Number(k.doPc) || 0) % 12) + 12) % 12;
    const names = fifths < 0 ? FLAT_NAMES : SHARP_NAMES;
    const majorName = names[doPc];
    if (system === "fixed") {
      if (doPc === 0 && mode === "major") return "1 = C（固定調）";
      const orig = mode === "minor" ? `${names[(doPc + 9) % 12]}m` : majorName;
      return `1 = C（固定調 · 原調 ${orig}）`;
    }
    if (mode === "minor") {
      const minorName = names[(doPc + 9) % 12];
      return `1 = ${majorName} (${minorName}m)`;
    }
    return `1 = ${majorName}`;
  }

  // ---- Lightweight XML traversal helpers (works in browser DOM and Node simple DOM) ----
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

  function formatHarmonyData(data) {
    if (!data || !data.rootStep) return "";
    const root = String(data.rootStep).toUpperCase() + alterToAscii(data.rootAlter);
    const kindKey = String(data.kind || "").toLowerCase().trim();
    let suffix = "";
    if (Object.prototype.hasOwnProperty.call(HARMONY_KIND_MAP, kindKey)) {
      suffix = HARMONY_KIND_MAP[kindKey];
    } else if (data.kindText) {
      suffix = String(data.kindText).trim();
    } else if (kindKey) {
      suffix = kindKey;
    }
    let bass = "";
    if (data.bassStep) {
      bass = "/" + String(data.bassStep).toUpperCase() + alterToAscii(data.bassAlter);
    }
    return root + suffix + bass;
  }

  function formatHarmonyLabel(harmonyEl) {
    if (!harmonyEl) return "";
    const rootEl = getFirstChildByTag(harmonyEl, "root");
    if (!rootEl) return "";
    const rootStep = getChildText(rootEl, "root-step");
    const rootAlter = Number(getChildText(rootEl, "root-alter")) || 0;
    const kindEl = getFirstChildByTag(harmonyEl, "kind");
    const kind = kindEl ? (kindEl.textContent || "").trim() : "";
    const kindText = kindEl ? getAttr(kindEl, "text") : "";
    const bassEl = getFirstChildByTag(harmonyEl, "bass");
    const bassStep = bassEl ? getChildText(bassEl, "bass-step") : "";
    const bassAlter = bassEl ? Number(getChildText(bassEl, "bass-alter")) || 0 : 0;
    return formatHarmonyData({ rootStep, rootAlter, kind, kindText, bassStep, bassAlter });
  }

  function computeRhythmFromDuration(durationTicks, divisions, typeStr, dotCount, isTuplet) {
    const q = divisions > 0 ? durationTicks / divisions : 1;
    if (typeStr && TYPE_TO_RHYTHM[typeStr]) {
      const base = TYPE_TO_RHYTHM[typeStr];
      if (typeStr === "whole") {
        return {
          underlines: 0,
          dashes: dotCount > 0 ? 5 : 3,
          dots: 0,
        };
      }
      if (typeStr === "half") {
        return {
          underlines: 0,
          dashes: dotCount > 0 ? 2 : 1,
          dots: 0,
        };
      }
      return {
        underlines: base.underlines,
        dashes: base.dashes,
        dots: dotCount > 0 ? 1 : 0,
      };
    }

    if (q >= 3.75) return { underlines: 0, dashes: 3, dots: 0 };
    if (q >= 2.75) return { underlines: 0, dashes: 2, dots: 0 };
    if (q >= 1.875) return { underlines: 0, dashes: 1, dots: 0 };
    if (q >= 1.375) return { underlines: 0, dashes: 0, dots: 1 };
    if (q >= 0.875) return { underlines: 0, dashes: 0, dots: 0 };
    if (q >= 0.625) return { underlines: 1, dashes: 0, dots: 1 };
    if (q >= 0.375 || (isTuplet && q >= 0.29)) return { underlines: 1, dashes: 0, dots: 0 };
    if (q >= 0.28) return { underlines: 2, dashes: 0, dots: 1 };
    if (q >= 0.18) return { underlines: 2, dashes: 0, dots: 0 };
    return { underlines: 3, dashes: 0, dots: 0 };
  }

  function makeBeatRests(beats, beatType, divisions, measureStartWn, measureTicks) {
    const tokens = [];
    const safeBeats = Math.max(1, Number(beats) || 4);
    const safeBeatType = Math.max(1, Number(beatType) || 4);

    if (safeBeatType === 8 && safeBeats % 3 === 0) {
      const groups = safeBeats / 3;
      const gTicks = (1.5 * divisions);
      for (let g = 0; g < groups; g++) {
        const tick = Math.round(g * gTicks);
        const dur = Math.round(gTicks);
        tokens.push({
          kind: "rest",
          tick,
          durationTicks: dur,
          wnStart: measureStartWn + tick / (divisions * 4),
          wnEnd: measureStartWn + Math.min(measureTicks, tick + dur) / (divisions * 4),
          quarterBeats: dur / divisions,
          underlines: 0,
          dashes: 0,
          dots: 1,
          isTriplet: false,
          pitches: [],
          graceNotes: [],
          lyric: null,
          lyricExtend: false,
        });
      }
      return tokens;
    }

    const beatTicks = (4 / safeBeatType) * divisions;
    for (let b = 0; b < safeBeats; b++) {
      const tick = Math.round(b * beatTicks);
      const dur = Math.round(beatTicks);
      const rhythm = computeRhythmFromDuration(dur, divisions, null, 0, false);
      tokens.push({
        kind: "rest",
        tick,
        durationTicks: dur,
        wnStart: measureStartWn + tick / (divisions * 4),
        wnEnd: measureStartWn + Math.min(measureTicks, tick + dur) / (divisions * 4),
        quarterBeats: dur / divisions,
        underlines: rhythm.underlines,
        dashes: rhythm.dashes,
        dots: rhythm.dots,
        isTriplet: false,
        pitches: [],
        graceNotes: [],
        lyric: null,
        lyricExtend: false,
      });
    }
    return tokens;
  }

  function decomposeRestGap(startTick, gapTicks, divisions, measureStartWn) {
    const out = [];
    let cur = startTick;
    let rem = gapTicks;
    // Standard binary durations in quarter beats (largest first)
    const candidates = [4, 2, 1.5, 1, 0.75, 0.5, 0.25, 0.125];
    let guard = 0;
    while (rem > Math.max(1, divisions * 0.04) && guard < 16) {
      guard += 1;
      const remQ = rem / divisions;
      let pickedQ = 0;
      for (const q of candidates) {
        if (q <= remQ + 0.03) {
          pickedQ = q;
          break;
        }
      }
      if (!pickedQ) pickedQ = Math.max(0.125, remQ);
      const dur = Math.min(rem, Math.round(pickedQ * divisions));
      if (dur <= 0) break;
      const r = computeRhythmFromDuration(dur, divisions, null, 0, false);
      out.push({
        kind: "rest",
        tick: cur,
        durationTicks: dur,
        wnStart: measureStartWn + cur / (divisions * 4),
        wnEnd: measureStartWn + (cur + dur) / (divisions * 4),
        quarterBeats: dur / divisions,
        underlines: r.underlines,
        dashes: r.dashes,
        dots: r.dots,
        isTriplet: false,
        pitches: [],
        graceNotes: [],
        lyric: null,
        lyricExtend: false,
      });
      cur += dur;
      rem -= dur;
    }
    return out;
  }

  function buildTrackTokensFromEvents(events, meta) {
    const { divisions, beats, beatType, measureStartWn, measureTicks } = meta;
    const noteEvents = events.filter((ev) => ev.kind === "note");
    if (noteEvents.length === 0) {
      return makeBeatRests(beats, beatType, divisions, measureStartWn, measureTicks);
    }

    const voices = new Set(events.map((ev) => ev.voice || "1"));
    const tickEps = Math.max(1, Math.round(divisions * 0.01));

    if (voices.size <= 1) {
      // Single voice: preserve exact sequence, grouping simultaneous <chord> events
      const sorted = events.slice().sort((a, b) => a.tick - b.tick || (a.isChord ? 1 : 0) - (b.isChord ? 1 : 0));
      const tokens = [];
      for (const ev of sorted) {
        if (ev.isMeasureRest) {
          return makeBeatRests(beats, beatType, divisions, measureStartWn, measureTicks);
        }
        if (ev.kind === "rest") {
          const r = computeRhythmFromDuration(ev.durationTicks, divisions, ev.type, ev.dots, ev.isTriplet);
          tokens.push({
            kind: "rest",
            tick: ev.tick,
            durationTicks: ev.durationTicks,
            wnStart: measureStartWn + ev.tick / (divisions * 4),
            wnEnd: measureStartWn + (ev.tick + ev.durationTicks) / (divisions * 4),
            quarterBeats: ev.durationTicks / divisions,
            underlines: r.underlines,
            dashes: r.dashes,
            dots: r.dots,
            isTriplet: ev.isTriplet,
            pitches: [],
            graceNotes: [],
            lyric: null,
            lyricExtend: false,
          });
          continue;
        }
        const prev = tokens.length ? tokens[tokens.length - 1] : null;
        if (prev && prev.kind === "note" && (ev.isChord || Math.abs(ev.tick - prev.tick) <= tickEps)) {
          if (!prev.pitches.some((p) => p.midi === ev.pitch.midi)) {
            prev.pitches.push(ev.pitch);
            prev.pitches.sort((a, b) => b.midi - a.midi);
          }
          if (!prev.lyric && ev.lyric) prev.lyric = ev.lyric;
          if (!prev.lyricExtend && ev.lyricExtend) prev.lyricExtend = true;
          if (ev.graceNotes && ev.graceNotes.length) {
            prev.graceNotes = prev.graceNotes.concat(ev.graceNotes);
          }
        } else {
          const r = computeRhythmFromDuration(ev.durationTicks, divisions, ev.type, ev.dots, ev.isTriplet);
          tokens.push({
            kind: "note",
            tick: ev.tick,
            durationTicks: ev.durationTicks,
            wnStart: measureStartWn + ev.tick / (divisions * 4),
            wnEnd: measureStartWn + (ev.tick + ev.durationTicks) / (divisions * 4),
            quarterBeats: ev.durationTicks / divisions,
            underlines: r.underlines,
            dashes: r.dashes,
            dots: r.dots,
            isTriplet: ev.isTriplet,
            pitches: [ev.pitch],
            graceNotes: ev.graceNotes ? ev.graceNotes.slice() : [],
            lyric: ev.lyric || null,
            lyricExtend: Boolean(ev.lyricExtend),
          });
        }
      }
      return tokens;
    }

    // Multi-voice polyphonic normalization: merge unique note onsets, stack chords high-to-low (max 4)
    const groups = [];
    const sortedNotes = noteEvents.slice().sort((a, b) => a.tick - b.tick || b.pitch.midi - a.pitch.midi);
    for (const ev of sortedNotes) {
      const last = groups.length ? groups[groups.length - 1] : null;
      if (last && Math.abs(ev.tick - last.tick) <= tickEps) {
        last.events.push(ev);
      } else {
        groups.push({ tick: ev.tick, events: [ev] });
      }
    }

    const tokens = [];
    let cursor = 0;
    for (let i = 0; i < groups.length; i++) {
      const g = groups[i];
      if (g.tick > cursor + tickEps) {
        tokens.push(...decomposeRestGap(cursor, g.tick - cursor, divisions, measureStartWn));
      }
      const nextTick = i + 1 < groups.length ? groups[i + 1].tick : measureTicks;
      const evsByMidi = g.events.slice().sort((a, b) => b.pitch.midi - a.pitch.midi);
      const primary = g.events[0];
      const rawDur = Math.max(1, primary.durationTicks);
      const cappedDur = Math.max(1, Math.min(rawDur, Math.max(1, nextTick - g.tick)));

      const dedupedPitches = [];
      for (const ev of evsByMidi) {
        if (!dedupedPitches.some((p) => p.midi === ev.pitch.midi)) {
          dedupedPitches.push(ev.pitch);
        }
        if (dedupedPitches.length >= 4) break;
      }

      let lyric = null;
      let lyricExtend = false;
      const graceNotes = [];
      for (const ev of g.events) {
        if (!lyric && ev.lyric) lyric = ev.lyric;
        if (!lyricExtend && ev.lyricExtend) lyricExtend = true;
        if (ev.graceNotes && ev.graceNotes.length) graceNotes.push(...ev.graceNotes);
      }
      const isTriplet = g.events.some((ev) => ev.isTriplet);
      const r = computeRhythmFromDuration(cappedDur, divisions, null, 0, isTriplet);

      tokens.push({
        kind: "note",
        tick: g.tick,
        durationTicks: cappedDur,
        wnStart: measureStartWn + g.tick / (divisions * 4),
        wnEnd: measureStartWn + (g.tick + cappedDur) / (divisions * 4),
        quarterBeats: cappedDur / divisions,
        underlines: r.underlines,
        dashes: r.dashes,
        dots: r.dots,
        isTriplet,
        pitches: dedupedPitches,
        graceNotes,
        lyric,
        lyricExtend,
      });
      cursor = g.tick + cappedDur;
    }

    if (cursor < measureTicks - tickEps) {
      tokens.push(...decomposeRestGap(cursor, measureTicks - cursor, divisions, measureStartWn));
    }
    return tokens;
  }

  function parseMusicXmlForJianpu(xmlText, domParserOverride) {
    const ParserCtor = domParserOverride || (typeof DOMParser !== "undefined" ? DOMParser : null);
    if (!ParserCtor) {
      throw new Error("DOMParser is not available in this environment");
    }
    const parser = typeof ParserCtor === "function" ? new ParserCtor() : ParserCtor;
    const doc = parser.parseFromString(xmlText, "application/xml");
    const rootEl = doc && doc.documentElement ? doc.documentElement : doc;

    const workEl = getFirstChildByTag(rootEl, "work");
    const title =
      (workEl ? getChildText(workEl, "work-title") : "") ||
      getChildText(rootEl, "movement-title") ||
      "";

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
        title,
        tracks: [],
        measures: [],
        totalWn: 0,
        keyChanges: [defaultKeyInfo()],
        initialKey: defaultKeyInfo(),
        initialMeter: "4/4",
        initialTempo: 100,
      };
    }

    // Detect staff counts per part
    const partMeasures = parts.map((p) => getDirectChildrenByTag(p, "measure"));
    const numMeasures = partMeasures.reduce((m, arr) => Math.max(m, arr.length), 0);
    const partStaffCounts = parts.map((_, pIdx) => {
      let staves = 1;
      for (const mEl of partMeasures[pIdx]) {
        const attrs = getFirstChildByTag(mEl, "attributes");
        if (attrs) {
          const stText = getChildText(attrs, "staves");
          if (stText) staves = Math.max(staves, Number(stText) || 1);
        }
        for (const nEl of getDirectChildrenByTag(mEl, "note")) {
          const sn = Number(getChildText(nEl, "staff")) || 1;
          if (sn > staves) staves = sn;
        }
      }
      return Math.min(2, staves);
    });

    // Build track list
    const tracks = [];
    if (parts.length === 1 && partStaffCounts[0] === 1) {
      tracks.push({ id: "p0s1", partIdx: 0, staffNum: 1, role: "melody", bracedWithNext: false });
    } else if (parts.length === 1 && partStaffCounts[0] >= 2) {
      tracks.push({ id: "p0s1", partIdx: 0, staffNum: 1, role: "rh", bracedWithNext: true });
      tracks.push({ id: "p0s2", partIdx: 0, staffNum: 2, role: "lh", bracedWithNext: false });
    } else {
      for (let pIdx = 0; pIdx < parts.length; pIdx++) {
        const pid = getAttr(parts[pIdx], "id");
        const pName = partNames.get(pid) || "";
        const isVocal = pName.includes("voice") || pName.includes("vocal") || (pIdx === 0 && partStaffCounts[pIdx] === 1);
        if (partStaffCounts[pIdx] >= 2) {
          tracks.push({ id: `p${pIdx}s1`, partIdx: pIdx, staffNum: 1, role: "rh", bracedWithNext: true });
          tracks.push({ id: `p${pIdx}s2`, partIdx: pIdx, staffNum: 2, role: "lh", bracedWithNext: false });
        } else {
          tracks.push({
            id: `p${pIdx}s1`,
            partIdx: pIdx,
            staffNum: 1,
            role: isVocal ? "vocal" : "melody",
            bracedWithNext: false,
          });
        }
      }
    }

    const partState = parts.map(() => ({
      divisions: 1,
      beats: 4,
      beatType: 4,
      key: { fifths: 0, mode: "major", doPc: 0 },
    }));

    const keyChanges = [];
    let lastKeySig = "";
    let initialTempo = 100;
    let sawTempo = false;
    let measureStartWn = 0;
    const measures = [];

    for (let mIdx = 0; mIdx < numMeasures; mIdx++) {
      let rehearsal = "";
      let measureTempo = null;
      const harmonies = [];
      const harmonySeen = new Set();
      const lyricCues = [];
      const trackEvents = new Map();
      for (const tr of tracks) trackEvents.set(tr.id, []);

      let measureKey = null;
      let measureBeats = partState[0].beats;
      let measureBeatType = partState[0].beatType;
      let measureDivisions = partState[0].divisions;

      for (let pIdx = 0; pIdx < parts.length; pIdx++) {
        const mEl = partMeasures[pIdx][mIdx];
        if (!mEl) continue;
        const st = partState[pIdx];
        let cursorTick = 0;
        let lastNoteStartTick = 0;
        let pendingGraceNotes = [];

        const children = mEl.childNodes || [];
        for (let ci = 0; ci < children.length; ci++) {
          const ch = children[ci];
          if (!ch || ch.nodeType !== 1) continue;
          const tag = (ch.tagName || ch.nodeName || "").toLowerCase();

          if (tag === "attributes") {
            const divTxt = getChildText(ch, "divisions");
            if (divTxt && Number(divTxt) > 0) st.divisions = Number(divTxt);
            const timeEl = getFirstChildByTag(ch, "time");
            if (timeEl) {
              const bTxt = Number(getChildText(timeEl, "beats"));
              const btTxt = Number(getChildText(timeEl, "beat-type"));
              if (bTxt > 0) st.beats = bTxt;
              if (btTxt > 0) st.beatType = btTxt;
            }
            const keyEl = getFirstChildByTag(ch, "key");
            if (keyEl) {
              const fTxt = getChildText(keyEl, "fifths");
              const fifths = fTxt !== "" ? Number(fTxt) || 0 : st.key.fifths;
              const modeTxt = (getChildText(keyEl, "mode") || "major").toLowerCase();
              const mode = modeTxt === "minor" ? "minor" : "major";
              st.key = { fifths, mode, doPc: fifthsToDoPc(fifths) };
            }
            if (pIdx === 0) {
              measureDivisions = st.divisions;
              measureBeats = st.beats;
              measureBeatType = st.beatType;
              measureKey = { ...st.key };
            }
          } else if (tag === "direction") {
            const soundEl = getFirstChildByTag(ch, "sound");
            if (soundEl) {
              const t = Number(getAttr(soundEl, "tempo"));
              if (Number.isFinite(t) && t > 0) {
                measureTempo = t;
                if (!sawTempo) {
                  initialTempo = t;
                  sawTempo = true;
                }
              }
            }
            const dtEl = getFirstChildByTag(ch, "direction-type");
            if (dtEl) {
              const rehEl = getFirstChildByTag(dtEl, "rehearsal");
              if (rehEl && !rehearsal) {
                rehearsal = (rehEl.textContent || "").trim();
              }
              const metEl = getFirstChildByTag(dtEl, "metronome");
              if (metEl) {
                const pm = Number(getChildText(metEl, "per-minute"));
                if (Number.isFinite(pm) && pm > 0 && !measureTempo) {
                  measureTempo = pm;
                  if (!sawTempo) {
                    initialTempo = pm;
                    sawTempo = true;
                  }
                }
              }
              const dirId = getAttr(ch, "id");
              const wordsEls = getDirectChildrenByTag(dtEl, "words");
              for (const wEl of wordsEls) {
                const wid = getAttr(wEl, "id");
                const txt = (wEl.textContent || "").trim();
                if ((dirId.startsWith("ps-lyric-cue-") || wid.startsWith("ps-lyric-cue-")) && txt) {
                  lyricCues.push({ tick: Math.max(0, cursorTick), text: txt });
                }
              }
            }
          } else if (tag === "harmony") {
            const label = formatHarmonyLabel(ch);
            if (label) {
              const offsetEl = getFirstChildByTag(ch, "offset");
              const off = offsetEl ? Number(offsetEl.textContent) || 0 : 0;
              const maxTicks = Math.round(st.divisions * (4 * st.beats / st.beatType));
              const tick = Math.max(0, Math.min(Math.max(0, maxTicks - 1), Math.round(cursorTick + off)));
              const key = `${Math.round(tick * 100 / Math.max(1, st.divisions))}:${label}`;
              if (!harmonySeen.has(key)) {
                harmonySeen.add(key);
                harmonies.push({ tick, wn: measureStartWn + tick / (st.divisions * 4), label });
              }
            }
          } else if (tag === "backup") {
            const dur = Number(getChildText(ch, "duration")) || 0;
            cursorTick = Math.max(0, cursorTick - dur);
          } else if (tag === "forward") {
            const dur = Number(getChildText(ch, "duration")) || 0;
            cursorTick += dur;
          } else if (tag === "note") {
            const isGrace = Boolean(getFirstChildByTag(ch, "grace"));
            const isChord = Boolean(getFirstChildByTag(ch, "chord"));
            const restEl = getFirstChildByTag(ch, "rest");
            const isRest = Boolean(restEl);
            const isMeasureRest = Boolean(restEl && getAttr(restEl, "measure") === "yes");
            const dur = isGrace ? 0 : (Number(getChildText(ch, "duration")) || 0);
            const staffNum = Math.min(partStaffCounts[pIdx], Math.max(1, Number(getChildText(ch, "staff")) || 1));
            const voice = getChildText(ch, "voice") || "1";
            const typeStr = getChildText(ch, "type");
            const dotCount = getDirectChildrenByTag(ch, "dot").length;
            const timeMod = getFirstChildByTag(ch, "time-modification");
            const isTriplet = Boolean(timeMod && Number(getChildText(timeMod, "actual-notes")) === 3);

            if (isGrace) {
              if (!isRest) {
                const pitchEl = getFirstChildByTag(ch, "pitch");
                if (pitchEl) {
                  const step = getChildText(pitchEl, "step").toUpperCase();
                  const alter = Number(getChildText(pitchEl, "alter")) || 0;
                  const octave = Number(getChildText(pitchEl, "octave"));
                  if (STEP_PC[step] !== undefined && Number.isFinite(octave)) {
                    const midi = (octave + 1) * 12 + STEP_PC[step] + Math.round(alter);
                    pendingGraceNotes.push({ midi, step, alter, octave });
                  }
                }
              }
              continue;
            }

            const startTick = isChord ? lastNoteStartTick : cursorTick;
            if (!isChord) {
              lastNoteStartTick = startTick;
              cursorTick += dur;
            }

            const trId = `p${pIdx}s${staffNum}`;
            if (!trackEvents.has(trId)) continue;

            if (isRest) {
              trackEvents.get(trId).push({
                kind: "rest",
                isMeasureRest,
                isChord: false,
                voice,
                tick: startTick,
                durationTicks: dur,
                type: typeStr,
                dots: dotCount,
                isTriplet,
              });
              pendingGraceNotes = [];
              continue;
            }

            const pitchEl = getFirstChildByTag(ch, "pitch");
            if (!pitchEl) continue;
            const step = getChildText(pitchEl, "step").toUpperCase();
            const alter = Number(getChildText(pitchEl, "alter")) || 0;
            const octave = Number(getChildText(pitchEl, "octave"));
            if (STEP_PC[step] === undefined || !Number.isFinite(octave)) continue;
            const midi = (octave + 1) * 12 + STEP_PC[step] + Math.round(alter);

            let tieStart = false;
            let tieStop = false;
            for (const tEl of getDirectChildrenByTag(ch, "tie")) {
              const tt = getAttr(tEl, "type");
              if (tt === "start") tieStart = true;
              if (tt === "stop") tieStop = true;
            }
            const notations = getFirstChildByTag(ch, "notations");
            let fingering = "";
            if (notations) {
              for (const tEl of getDirectChildrenByTag(notations, "tied")) {
                const tt = getAttr(tEl, "type");
                if (tt === "start") tieStart = true;
                if (tt === "stop") tieStop = true;
              }
              const tech = getFirstChildByTag(notations, "technical");
              if (tech) {
                const fingEl = getFirstChildByTag(tech, "fingering");
                if (fingEl) fingering = (fingEl.textContent || "").trim();
              }
            }

            let lyric = null;
            let lyricExtend = false;
            const lyricEl = getFirstChildByTag(ch, "lyric");
            if (lyricEl) {
              const txt = getChildText(lyricEl, "text");
              if (txt) lyric = txt;
              if (getFirstChildByTag(lyricEl, "extend")) lyricExtend = true;
            }

            trackEvents.get(trId).push({
              kind: "note",
              isMeasureRest: false,
              isChord,
              voice,
              tick: startTick,
              durationTicks: dur,
              type: typeStr,
              dots: dotCount,
              isTriplet,
              pitch: { midi, step, alter, octave, tieStart, tieStop, fingering },
              graceNotes: pendingGraceNotes.slice(),
              lyric,
              lyricExtend,
            });
            pendingGraceNotes = [];
          }
        }
      }

      if (!measureKey) measureKey = { ...partState[0].key };
      const keySig = `${measureKey.fifths}:${measureKey.mode}:${measureKey.doPc}`;
      if (keySig !== lastKeySig) {
        lastKeySig = keySig;
        keyChanges.push({ wnStart: measureStartWn, ...measureKey });
      }

      const measureTicks = Math.max(1, Math.round(measureDivisions * (4 * measureBeats / measureBeatType)));
      const measureDurationWn = measureBeats / measureBeatType;
      const trackTokens = {};
      for (const tr of tracks) {
        trackTokens[tr.id] = buildTrackTokensFromEvents(trackEvents.get(tr.id) || [], {
          divisions: measureDivisions,
          beats: measureBeats,
          beatType: measureBeatType,
          measureStartWn,
          measureTicks,
        });
      }

      harmonies.sort((a, b) => a.tick - b.tick);
      const firstM = partMeasures[0][mIdx];
      const measureNumber = (firstM && getAttr(firstM, "number")) || String(mIdx + 1);

      measures.push({
        index: mIdx,
        number: measureNumber,
        divisions: measureDivisions,
        beats: measureBeats,
        beatType: measureBeatType,
        measureTicks,
        wnStart: measureStartWn,
        wnEnd: measureStartWn + measureDurationWn,
        key: measureKey,
        tempo: measureTempo,
        rehearsal,
        harmonies,
        lyricCues,
        tracks: trackTokens,
      });

      measureStartWn += measureDurationWn;
    }

    const initialKey = keyChanges.length ? keyChanges[0] : defaultKeyInfo();
    const initialMeter = measures.length ? `${measures[0].beats}/${measures[0].beatType}` : "4/4";

    return {
      title,
      tracks,
      measures,
      totalWn: measureStartWn,
      keyChanges: keyChanges.length ? keyChanges : [defaultKeyInfo()],
      initialKey,
      initialMeter,
      initialTempo: Math.round(initialTempo),
    };
  }

  // ---- SVG DOM helper ----
  function svgEl(tag, attrs, text) {
    const el = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v !== undefined && v !== null) el.setAttribute(k, String(v));
      }
    }
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function bracePath(x, yTop, yBottom) {
    const h = Math.max(12, yBottom - yTop);
    const mid = (yTop + yBottom) / 2;
    const w = 10;
    return [
      `M ${x + w} ${yTop}`,
      `C ${x + 2} ${yTop}, ${x + 5} ${mid - h * 0.14}, ${x} ${mid}`,
      `C ${x + 5} ${mid + h * 0.14}, ${x + 2} ${yBottom}, ${x + w} ${yBottom}`,
      `C ${x + 4} ${yBottom - 2}, ${x + 7} ${mid + h * 0.16}, ${x + 2} ${mid}`,
      `C ${x + 7} ${mid - h * 0.16}, ${x + 4} ${yTop + 2}, ${x + w} ${yTop}`,
      "Z",
    ].join(" ");
  }

  class JianpuView {
    constructor(containerEl, options = {}) {
      this.containerEl = containerEl;
      this.system = options.system === "fixed" ? "fixed" : "movable";
      this.zoom = Math.max(0.65, Math.min(1.3, Number(options.zoom) || 0.95));
      this.parsedScore = null;
      this.xmlTextCache = "";
      this.timeline = [];
      this.activeIdx = -1;
      this.activeCursorEl = null;
      this.activeNoteEls = [];
    }

    setOptions(opts = {}) {
      if (opts.system === "fixed" || opts.system === "movable") {
        this.system = opts.system;
      }
      if (Number.isFinite(Number(opts.zoom))) {
        this.zoom = Math.max(0.65, Math.min(1.3, Number(opts.zoom)));
      }
    }

    setScore(xmlText) {
      if (xmlText === this.xmlTextCache && this.parsedScore) return;
      this.xmlTextCache = xmlText || "";
      this.parsedScore = xmlText ? parseMusicXmlForJianpu(xmlText) : null;
      this.activeIdx = -1;
      this.activeCursorEl = null;
      this.activeNoteEls = [];
    }

    clear() {
      this.parsedScore = null;
      this.xmlTextCache = "";
      this.timeline = [];
      this.activeIdx = -1;
      this.activeCursorEl = null;
      this.activeNoteEls = [];
      if (this.containerEl) this.containerEl.innerHTML = "";
    }

    _estimateMeasureSlots(m, tracks) {
      const tickSet = new Set([0]);
      for (const tr of tracks) {
        const toks = m.tracks[tr.id] || [];
        for (const t of toks) {
          tickSet.add(t.tick);
          if (t.dashes > 0) {
            const step = t.durationTicks / (t.dashes + 1);
            for (let d = 1; d <= t.dashes; d++) tickSet.add(Math.round(t.tick + d * step));
          }
        }
      }
      return Math.max(4, tickSet.size);
    }

    _partitionSystems(measures, tracks, availW, slotW) {
      const systems = [];
      const padBase = 24 * this.zoom;
      let cur = [];
      let curW = 0;
      const braceMargin = tracks.some((t) => t.bracedWithNext) ? 22 * this.zoom : 10 * this.zoom;
      const usableW = Math.max(260, availW - braceMargin - 8);

      for (const m of measures) {
        const slots = this._estimateMeasureSlots(m, tracks);
        const minW = Math.max(105 * this.zoom, slots * slotW + padBase);
        if (cur.length > 0 && (curW + minW > usableW || cur.length >= 4)) {
          systems.push(cur);
          cur = [{ m, minW }];
          curW = minW;
        } else {
          cur.push({ m, minW });
          curW += minW;
        }
      }
      if (cur.length) systems.push(cur);
      return systems;
    }

    render() {
      if (!this.containerEl) return;
      this.containerEl.innerHTML = "";
      this.timeline = [];
      this.activeIdx = -1;
      this.activeCursorEl = null;
      this.activeNoteEls = [];

      const score = this.parsedScore;
      if (!score || !score.measures.length || !score.tracks.length) {
        const empty = document.createElement("div");
        empty.className = "osmd-status";
        empty.textContent = "無可顯示的數字簡譜資料";
        this.containerEl.appendChild(empty);
        return;
      }

      const z = this.zoom;
      const digitFont = Math.round(17 * z);
      const chordFont = Math.round(12 * z);
      const lyricFont = Math.round(11.5 * z);
      const slotW = 24 * z;
      const stackStep = 19 * z;
      const availW = Math.max(360, (this.containerEl.clientWidth || 880) - 8);
      const hasBrace = score.tracks.some((t) => t.bracedWithNext);
      const leftMargin = hasBrace ? Math.round(20 * z) : Math.round(8 * z);
      const rightMargin = Math.round(6 * z);
      const svgW = availW;

      // Header
      const header = document.createElement("div");
      header.className = "jianpu-header";
      const titleEl = document.createElement("div");
      titleEl.className = "jianpu-title";
      titleEl.textContent = score.title || "未命名樂曲";
      const metaEl = document.createElement("div");
      metaEl.className = "jianpu-meta";
      const keySpan = document.createElement("span");
      keySpan.textContent = formatKeyHeader(score.initialKey, this.system);
      const meterSpan = document.createElement("span");
      meterSpan.textContent = score.initialMeter;
      const tempoSpan = document.createElement("span");
      tempoSpan.textContent = `♩ = ${score.initialTempo}`;
      metaEl.append(keySpan, meterSpan, tempoSpan);
      header.append(titleEl, metaEl);
      this.containerEl.appendChild(header);

      const systems = this._partitionSystems(score.measures, score.tracks, svgW, slotW);
      const timelineMap = new Map(); // `${sysIdx}:${wnRounded}` -> entry

      for (let sysIdx = 0; sysIdx < systems.length; sysIdx++) {
        const sysItems = systems[sysIdx];
        const totalMinW = sysItems.reduce((s, it) => s + it.minW, 0);
        const targetW = svgW - leftMargin - rightMargin;
        const isLastShort = sysIdx === systems.length - 1 && sysItems.length <= 2 && totalMinW < targetW * 0.72;
        const scale = isLastShort ? 1.15 : targetW / Math.max(1, totalMinW);

        // Compute measure x-ranges
        const mLayouts = [];
        let xCur = leftMargin;
        for (const it of sysItems) {
          const w = it.minW * scale;
          mLayouts.push({ m: it.m, x: xCur, w });
          xCur += w;
        }

        // Compute dynamic row heights for this system
        const hasChords = sysItems.some((it) => it.m.harmonies.length > 0 || it.m.lyricCues.length > 0);
        const hasRehearsal = sysItems.some((it) => Boolean(it.m.rehearsal));
        let yCursor = (hasRehearsal ? 22 : 12) * z + (hasChords ? 16 * z : 0) + 8 * z;

        const trackLayouts = [];
        for (let tIdx = 0; tIdx < score.tracks.length; tIdx++) {
          const tr = score.tracks[tIdx];
          let maxStack = 1;
          let maxAboveDots = 0;
          let maxUnderlines = 0;
          let maxBelowDots = 0;
          let hasLyric = false;
          let hasGrace = false;
          let hasTriplet = false;
          let hasTie = false;

          for (const it of sysItems) {
            const toks = it.m.tracks[tr.id] || [];
            for (const tok of toks) {
              if (tok.kind === "note") {
                if (tok.pitches.length > maxStack) maxStack = tok.pitches.length;
                const topJp = midiToJianpuNote(tok.pitches[0], it.m.key, this.system);
                if (topJp.octaveShift > maxAboveDots) maxAboveDots = topJp.octaveShift;
                const botJp = midiToJianpuNote(tok.pitches[tok.pitches.length - 1], it.m.key, this.system);
                if (botJp.octaveShift < 0 && -botJp.octaveShift > maxBelowDots) maxBelowDots = -botJp.octaveShift;
                if (tok.pitches.some((p) => p.tieStart || p.tieStop)) hasTie = true;
                if (tok.lyric) hasLyric = true;
                if (tok.graceNotes && tok.graceNotes.length) hasGrace = true;
              }
              if (tok.underlines > maxUnderlines) maxUnderlines = tok.underlines;
              if (tok.isTriplet) hasTriplet = true;
            }
          }

          const topPad =
            (Math.min(2, maxAboveDots) * 4.5 + (hasTie ? 11 : 0) + (hasTriplet ? 10 : 0) + (hasGrace ? 6 : 0) + 6) * z;
          const bottomPad =
            (maxUnderlines * 3.8 + Math.min(2, maxBelowDots) * 4.5 + (hasLyric ? 18 : 6) + 6) * z;

          const topY = yCursor;
          const topBaseline = topY + topPad + digitFont * 0.85;
          const bottomBaseline = topBaseline + (maxStack - 1) * stackStep;
          const underlineBaseY = bottomBaseline + 4.5 * z;
          const rowBottomY = bottomBaseline + bottomPad;

          trackLayouts.push({
            tr,
            topY,
            topBaseline,
            bottomBaseline,
            underlineBaseY,
            rowBottomY,
            maxUnderlines,
            maxStack,
          });
          yCursor = rowBottomY + (tr.bracedWithNext ? 14 * z : 18 * z);
        }

        const svgH = Math.ceil(yCursor + 4 * z);
        const svg = svgEl("svg", {
          class: "jianpu-system-svg",
          viewBox: `0 0 ${svgW} ${svgH}`,
          width: "100%",
          height: svgH,
        });

        // Cursor bar (behind digits, shown when active)
        const cursorBar = svgEl("rect", {
          class: "jianpu-cursor-bar",
          x: 0,
          y: trackLayouts[0].topY,
          width: Math.max(18 * z, 20),
          height: Math.max(20, trackLayouts[trackLayouts.length - 1].rowBottomY - trackLayouts[0].topY),
          rx: 4,
          visibility: "hidden",
        });
        svg.appendChild(cursorBar);

        // Measure hit layer
        const hitLayer = svgEl("g", { class: "jianpu-hit-layer" });
        const contentLayer = svgEl("g", { class: "jianpu-content-layer" });
        svg.append(hitLayer, contentLayer);

        // Measure number at top-left of system
        contentLayer.appendChild(
          svgEl(
            "text",
            {
              x: leftMargin,
              y: trackLayouts[0].topY - 6 * z,
              "font-size": Math.round(10 * z),
              fill: "var(--jianpu-muted)",
              "font-weight": "600",
            },
            sysItems[0].m.number
          )
        );

        // Curly braces for piano pairs
        for (let tIdx = 0; tIdx < trackLayouts.length - 1; tIdx++) {
          const tl = trackLayouts[tIdx];
          if (tl.tr.bracedWithNext) {
            const nextTl = trackLayouts[tIdx + 1];
            contentLayer.appendChild(
              svgEl("path", {
                d: bracePath(leftMargin - 14 * z, tl.topY + 4 * z, nextTl.rowBottomY - 4 * z),
                fill: "var(--jianpu-barline)",
              })
            );
          }
        }

        // Track open tie starts per track + midi across measures in this system
        const openTieStarts = new Map(); // `${trId}:${midi}` -> { x, y }

        for (let li = 0; li < mLayouts.length; li++) {
          const ml = mLayouts[li];
          const m = ml.m;
          const mPadL = 12 * z;
          const mPadR = 12 * z;
          const innerW = Math.max(40, ml.w - mPadL - mPadR);

          // Invisible measure hit box for tap-to-seek / A-B loop
          const yAllTop = trackLayouts[0].topY;
          const yAllBot = trackLayouts[trackLayouts.length - 1].rowBottomY;
          hitLayer.appendChild(
            svgEl("rect", {
              class: "jianpu-measure-hit",
              "data-measure-index": m.index,
              "data-system-index": sysIdx,
              x: ml.x,
              y: Math.max(0, yAllTop - 8 * z),
              width: ml.w,
              height: Math.max(24, yAllBot - yAllTop + 12 * z),
              fill: "transparent",
            })
          );

          // Unified cross-staff X grid inside this measure
          const tickSet = new Set([0]);
          for (const tl of trackLayouts) {
            for (const tok of m.tracks[tl.tr.id] || []) {
              tickSet.add(tok.tick);
              if (tok.dashes > 0) {
                const step = tok.durationTicks / (tok.dashes + 1);
                for (let d = 1; d <= tok.dashes; d++) {
                  tickSet.add(Math.round(tok.tick + d * step));
                }
              }
            }
          }
          for (const h of m.harmonies) tickSet.add(h.tick);
          const sortedTicks = Array.from(tickSet).sort((a, b) => a - b);
          const tickToX = (tick) => {
            if (sortedTicks.length <= 1) return ml.x + mPadL + innerW * 0.25;
            // Blend slot-index spacing and proportional-tick spacing for balanced, collision-free alignment
            let idx = 0;
            for (let i = 0; i < sortedTicks.length; i++) {
              if (sortedTicks[i] <= tick) idx = i;
              else break;
            }
            const fracIdx = idx / Math.max(1, sortedTicks.length);
            const fracTick = Math.max(0, Math.min(1, tick / Math.max(1, m.measureTicks)));
            const frac = fracIdx * 0.7 + fracTick * 0.3;
            return ml.x + mPadL + frac * innerW;
          };

          // Rehearsal mark badge
          if (m.rehearsal) {
            const rx = ml.x + 2;
            const ry = 4 * z;
            const rw = Math.max(32 * z, m.rehearsal.length * 8 * z + 12 * z);
            contentLayer.appendChild(
              svgEl("rect", {
                x: rx,
                y: ry,
                width: rw,
                height: 15 * z,
                rx: 3,
                fill: "var(--jianpu-badge-bg)",
                stroke: "var(--jianpu-badge-border)",
                "stroke-width": 1,
              })
            );
            contentLayer.appendChild(
              svgEl(
                "text",
                {
                  x: rx + rw / 2,
                  y: ry + 11 * z,
                  "text-anchor": "middle",
                  "font-size": Math.round(10 * z),
                  "font-weight": "700",
                  fill: "var(--jianpu-ink)",
                },
                m.rehearsal
              )
            );
          }

          // Chord symbols above top track
          const chordY = trackLayouts[0].topY - (hasChords ? 10 * z : 4 * z);
          for (const h of m.harmonies) {
            contentLayer.appendChild(
              svgEl(
                "text",
                {
                  x: tickToX(h.tick),
                  y: chordY,
                  "text-anchor": "middle",
                  "font-size": chordFont,
                  "font-weight": "700",
                  fill: "var(--jianpu-chord)",
                },
                h.label
              )
            );
          }

          // Cue-text lyrics above top track (for Track A piano cue lyrics)
          for (const cue of m.lyricCues) {
            contentLayer.appendChild(
              svgEl(
                "text",
                {
                  x: tickToX(cue.tick),
                  y: chordY - 12 * z,
                  "text-anchor": "start",
                  "font-size": lyricFont,
                  fill: "var(--jianpu-lyric)",
                },
                cue.text
              )
            );
          }

          // Left barline on first measure only if single track (braced already has brace)
          if (li === 0 && !hasBrace) {
            contentLayer.appendChild(
              svgEl("line", {
                x1: ml.x,
                y1: yAllTop + 4 * z,
                x2: ml.x,
                y2: yAllBot - 4 * z,
                stroke: "var(--jianpu-barline)",
                "stroke-width": 1.2,
              })
            );
          }

          // Right barline (double barline on final measure of score)
          const isFinalMeasure = m.index === score.measures.length - 1;
          const drawBarline = (bx, strokeW) => {
            if (score.tracks.length === 1) {
              contentLayer.appendChild(
                svgEl("line", {
                  x1: bx,
                  y1: yAllTop + 4 * z,
                  x2: bx,
                  y2: yAllBot - 4 * z,
                  stroke: "var(--jianpu-barline)",
                  "stroke-width": strokeW,
                })
              );
              return;
            }
            for (let tIdx = 0; tIdx < trackLayouts.length; tIdx++) {
              const tl = trackLayouts[tIdx];
              if (tl.tr.bracedWithNext && tIdx + 1 < trackLayouts.length) {
                contentLayer.appendChild(
                  svgEl("line", {
                    x1: bx,
                    y1: tl.topY + 4 * z,
                    x2: bx,
                    y2: trackLayouts[tIdx + 1].rowBottomY - 4 * z,
                    stroke: "var(--jianpu-barline)",
                    "stroke-width": strokeW,
                  })
                );
                tIdx += 1;
              } else {
                contentLayer.appendChild(
                  svgEl("line", {
                    x1: bx,
                    y1: tl.topY + 4 * z,
                    x2: bx,
                    y2: tl.rowBottomY - 4 * z,
                    stroke: "var(--jianpu-barline)",
                    "stroke-width": strokeW,
                  })
                );
              }
            }
          };

          if (isFinalMeasure) {
            drawBarline(ml.x + ml.w - 4, 1.1);
            drawBarline(ml.x + ml.w, 2.8);
          } else {
            drawBarline(ml.x + ml.w, 1.1);
          }

          // Render each track inside this measure
          const beatTicks =
            m.beatType === 8 && m.beats % 3 === 0
              ? Math.round(1.5 * m.divisions)
              : Math.round((4 / m.beatType) * m.divisions);

          for (const tl of trackLayouts) {
            const toks = m.tracks[tl.tr.id] || [];
            const underlineRuns = [[], [], []]; // levels 1, 2, 3
            const tripletRuns = [];

            for (let ti = 0; ti < toks.length; ti++) {
              const tok = toks[ti];
              const x = tickToX(tok.tick);
              const g = svgEl("g", { class: "jianpu-token" });
              contentLayer.appendChild(g);

              // Register in timeline
              const tKey = `${sysIdx}:${Math.round(tok.wnStart * 10000)}`;
              let tEntry = timelineMap.get(tKey);
              if (!tEntry) {
                tEntry = {
                  wnStart: tok.wnStart,
                  wnEnd: tok.wnEnd,
                  measureIdx: m.index,
                  systemIdx: sysIdx,
                  x,
                  yTop: yAllTop,
                  yBottom: yAllBot,
                  cursorEl: cursorBar,
                  noteGroupEls: [],
                };
                timelineMap.set(tKey, tEntry);
              }
              if (tok.kind === "note") tEntry.noteGroupEls.push(g);

              // Track underline runs grouped by beat
              const beatGroup = Math.floor(tok.tick / Math.max(1, beatTicks));
              for (let lvl = 1; lvl <= 3; lvl++) {
                if (tok.underlines >= lvl) {
                  const arr = underlineRuns[lvl - 1];
                  const last = arr.length ? arr[arr.length - 1] : null;
                  if (last && last.beatGroup === beatGroup && last.endIdx === ti - 1) {
                    last.endIdx = ti;
                    last.x2 = x + 6 * z;
                  } else {
                    arr.push({ beatGroup, startIdx: ti, endIdx: ti, x1: x - 6 * z, x2: x + 6 * z });
                  }
                }
              }

              // Track triplet runs
              if (tok.isTriplet) {
                const lastTr = tripletRuns.length ? tripletRuns[tripletRuns.length - 1] : null;
                if (lastTr && lastTr.beatGroup === beatGroup && lastTr.endIdx === ti - 1) {
                  lastTr.endIdx = ti;
                  lastTr.x2 = x + 6 * z;
                } else {
                  tripletRuns.push({ beatGroup, startIdx: ti, endIdx: ti, x1: x - 6 * z, x2: x + 6 * z });
                }
              }

              if (tok.kind === "rest") {
                g.appendChild(
                  svgEl(
                    "text",
                    {
                      x,
                      y: tl.topBaseline,
                      "text-anchor": "middle",
                      "font-size": digitFont,
                      "font-weight": "500",
                      fill: "var(--jianpu-ink)",
                    },
                    "0"
                  )
                );
                if (tok.dots > 0) {
                  g.appendChild(
                    svgEl("circle", {
                      cx: x + 8 * z,
                      cy: tl.topBaseline - 4 * z,
                      r: Math.max(1.3, 1.7 * z),
                      fill: "var(--jianpu-ink)",
                    })
                  );
                }
              } else {
                // Grace notes to upper-left
                if (tok.graceNotes && tok.graceNotes.length) {
                  const gStartX = x - (tok.graceNotes.length * 8 + 4) * z;
                  for (let gi = 0; gi < tok.graceNotes.length; gi++) {
                    const gjp = midiToJianpuNote(tok.graceNotes[gi], m.key, this.system);
                    const gx = gStartX + gi * 7.5 * z;
                    const gy = tl.topBaseline - 7 * z;
                    g.appendChild(
                      svgEl(
                        "text",
                        {
                          x: gx,
                          y: gy,
                          "text-anchor": "middle",
                          "font-size": Math.round(10 * z),
                          fill: "var(--jianpu-ink)",
                        },
                        gjp.accidental + gjp.digit
                      )
                    );
                    if (gjp.octaveShift > 0) {
                      g.appendChild(
                        svgEl("circle", {
                          cx: gx,
                          cy: gy - 9.5 * z,
                          r: Math.max(0.9, 1.1 * z),
                          fill: "var(--jianpu-ink)",
                        })
                      );
                    }
                  }
                  const gx1 = gStartX - 3 * z;
                  const gx2 = gStartX + (tok.graceNotes.length - 1) * 7.5 * z + 3 * z;
                  g.appendChild(
                    svgEl("line", {
                      x1: gx1,
                      y1: tl.topBaseline - 5 * z,
                      x2: gx2,
                      y2: tl.topBaseline - 5 * z,
                      stroke: "var(--jianpu-ink)",
                      "stroke-width": 0.9,
                    })
                  );
                  g.appendChild(
                    svgEl("line", {
                      x1: gx1,
                      y1: tl.topBaseline - 3 * z,
                      x2: gx2,
                      y2: tl.topBaseline - 3 * z,
                      stroke: "var(--jianpu-ink)",
                      "stroke-width": 0.9,
                    })
                  );
                }

                // Render stacked pitches (single note or chord)
                const nPitches = tok.pitches.length;
                for (let pi = 0; pi < nPitches; pi++) {
                  const p = tok.pitches[pi];
                  const jp = midiToJianpuNote(p, m.key, this.system);
                  const py = tl.topBaseline + pi * stackStep;

                  if (jp.accidental) {
                    g.appendChild(
                      svgEl(
                        "text",
                        {
                          x: x - 7.5 * z,
                          y: py - 5 * z,
                          "text-anchor": "middle",
                          "font-size": Math.round(11 * z),
                          fill: "var(--jianpu-ink)",
                        },
                        jp.accidental
                      )
                    );
                  }

                  g.appendChild(
                    svgEl(
                      "text",
                      {
                        x,
                        y: py,
                        "text-anchor": "middle",
                        "font-size": digitFont,
                        "font-weight": "600",
                        fill: "var(--jianpu-ink)",
                      },
                      jp.digit
                    )
                  );

                  // Octave dots
                  if (jp.octaveShift > 0) {
                    const dots = Math.min(3, jp.octaveShift);
                    if (pi === 0) {
                      for (let di = 0; di < dots; di++) {
                        g.appendChild(
                          svgEl("circle", {
                            cx: x,
                            cy: py - digitFont * 0.88 - 2.5 * z - di * 4 * z,
                            r: Math.max(1.2, 1.55 * z),
                            fill: "var(--jianpu-ink)",
                          })
                        );
                      }
                    } else {
                      // Inner chord note: small dot beside upper-right
                      for (let di = 0; di < dots; di++) {
                        g.appendChild(
                          svgEl("circle", {
                            cx: x + 7.5 * z,
                            cy: py - 9 * z + di * 3.5 * z,
                            r: Math.max(1.0, 1.25 * z),
                            fill: "var(--jianpu-ink)",
                          })
                        );
                      }
                    }
                  } else if (jp.octaveShift < 0) {
                    const dots = Math.min(3, -jp.octaveShift);
                    if (pi === nPitches - 1) {
                      const baseDotY = tl.underlineBaseY + tl.maxUnderlines * 3.8 * z + 2.8 * z;
                      for (let di = 0; di < dots; di++) {
                        g.appendChild(
                          svgEl("circle", {
                            cx: x,
                            cy: baseDotY + di * 4 * z,
                            r: Math.max(1.2, 1.55 * z),
                            fill: "var(--jianpu-ink)",
                          })
                        );
                      }
                    } else {
                      for (let di = 0; di < dots; di++) {
                        g.appendChild(
                          svgEl("circle", {
                            cx: x + 7.5 * z,
                            cy: py - 1 * z - di * 3.5 * z,
                            r: Math.max(1.0, 1.25 * z),
                            fill: "var(--jianpu-ink)",
                          })
                        );
                      }
                    }
                  }

                  // Fingering (subtle, top note only)
                  if (pi === 0 && p.fingering) {
                    g.appendChild(
                      svgEl(
                        "text",
                        {
                          x: x + 8.5 * z,
                          y: py - 10 * z,
                          "text-anchor": "start",
                          "font-size": Math.round(9.5 * z),
                          fill: "var(--jianpu-muted)",
                        },
                        p.fingering
                      )
                    );
                  }

                  // Tie arc handling (on outer/top note for clean readability)
                  if (pi === 0) {
                    const tieKey = `${tl.tr.id}:${p.midi}`;
                    if (p.tieStop) {
                      const startPos = openTieStarts.get(tieKey);
                      const arcY = py - digitFont * 0.9 - (jp.octaveShift > 0 ? Math.min(2, jp.octaveShift) * 4 * z + 4 * z : 4 * z);
                      const x1 = startPos ? startPos.x + 4 * z : Math.max(leftMargin + 2, x - 18 * z);
                      const x2 = x - 4 * z;
                      const ctrlY = arcY - 9 * z;
                      contentLayer.appendChild(
                        svgEl("path", {
                          d: `M ${x1} ${arcY} Q ${(x1 + x2) / 2} ${ctrlY} ${x2} ${arcY}`,
                          fill: "none",
                          stroke: "var(--jianpu-ink)",
                          "stroke-width": 1.1,
                        })
                      );
                      openTieStarts.delete(tieKey);
                    }
                    if (p.tieStart) {
                      const arcY = py - digitFont * 0.9 - (jp.octaveShift > 0 ? Math.min(2, jp.octaveShift) * 4 * z + 4 * z : 4 * z);
                      openTieStarts.set(tieKey, { x, y: arcY });
                    }
                  }
                }

                // Augmentation dot on note
                if (tok.dots > 0) {
                  g.appendChild(
                    svgEl("circle", {
                      cx: x + 8.5 * z,
                      cy: tl.topBaseline - 4 * z,
                      r: Math.max(1.3, 1.7 * z),
                      fill: "var(--jianpu-ink)",
                    })
                  );
                }

                // Lyrics beneath melody/vocal track
                if (tok.lyric) {
                  const lyY =
                    tl.underlineBaseY +
                    tl.maxUnderlines * 3.8 * z +
                    15 * z;
                  contentLayer.appendChild(
                    svgEl(
                      "text",
                      {
                        x,
                        y: lyY,
                        "text-anchor": "middle",
                        "font-size": lyricFont,
                        fill: "var(--jianpu-lyric)",
                      },
                      tok.lyric + (tok.lyricExtend ? " —" : "")
                    )
                  );
                }
              }

              // Sustain dashes
              if (tok.dashes > 0) {
                const step = tok.durationTicks / (tok.dashes + 1);
                for (let d = 1; d <= tok.dashes; d++) {
                  const dx = tickToX(Math.round(tok.tick + d * step));
                  g.appendChild(
                    svgEl("line", {
                      x1: dx - 5.5 * z,
                      y1: tl.topBaseline - 5.5 * z,
                      x2: dx + 5.5 * z,
                      y2: tl.topBaseline - 5.5 * z,
                      stroke: "var(--jianpu-ink)",
                      "stroke-width": Math.max(1.2, 1.5 * z),
                    })
                  );
                }
              }
            }

            // Draw continuous beat-grouped underlines
            for (let lvl = 1; lvl <= 3; lvl++) {
              const uy = tl.underlineBaseY + (lvl - 1) * 3.6 * z;
              for (const run of underlineRuns[lvl - 1]) {
                contentLayer.appendChild(
                  svgEl("line", {
                    x1: run.x1,
                    y1: uy,
                    x2: run.x2,
                    y2: uy,
                    stroke: "var(--jianpu-ink)",
                    "stroke-width": Math.max(1.0, 1.25 * z),
                  })
                );
              }
            }

            // Draw triplet brackets
            for (const run of tripletRuns) {
              const ty = tl.topBaseline - digitFont * 0.9 - 12 * z;
              const midX = (run.x1 + run.x2) / 2;
              contentLayer.appendChild(
                svgEl(
                  "text",
                  {
                    x: midX,
                    y: ty,
                    "text-anchor": "middle",
                    "font-size": Math.round(9.5 * z),
                    "font-weight": "700",
                    fill: "var(--jianpu-muted)",
                  },
                  "3"
                )
              );
            }
          }
        }

        // Draw trailing open tie arcs that continue onto the next system
        for (const [tieKey, pos] of openTieStarts.entries()) {
          const x2 = Math.min(svgW - rightMargin, pos.x + 18 * z);
          contentLayer.appendChild(
            svgEl("path", {
              d: `M ${pos.x + 4 * z} ${pos.y} Q ${(pos.x + x2) / 2} ${pos.y - 8 * z} ${x2} ${pos.y}`,
              fill: "none",
              stroke: "var(--jianpu-ink)",
              "stroke-width": 1.1,
            })
          );
          openTieStarts.delete(tieKey);
        }

        this.containerEl.appendChild(svg);
      }

      this.timeline = Array.from(timelineMap.values()).sort((a, b) => a.wnStart - b.wnStart);
      if (this.timeline.length > 0) {
        this._applyActiveIndex(0);
      }
    }

    _applyActiveIndex(idx) {
      if (this.activeCursorEl) {
        this.activeCursorEl.setAttribute("visibility", "hidden");
      }
      for (const el of this.activeNoteEls) {
        el.classList.remove("jianpu-note-active");
      }
      this.activeNoteEls = [];
      this.activeCursorEl = null;
      this.activeIdx = idx;

      if (idx < 0 || idx >= this.timeline.length) return null;
      const entry = this.timeline[idx];
      if (entry.cursorEl) {
        const w = Math.max(16 * this.zoom, 18);
        entry.cursorEl.setAttribute("x", String(entry.x - w / 2));
        entry.cursorEl.setAttribute("y", String(entry.yTop));
        entry.cursorEl.setAttribute("width", String(w));
        entry.cursorEl.setAttribute("height", String(Math.max(20, entry.yBottom - entry.yTop)));
        entry.cursorEl.setAttribute("visibility", "visible");
        this.activeCursorEl = entry.cursorEl;
      }
      for (const el of entry.noteGroupEls) {
        el.classList.add("jianpu-note-active");
        this.activeNoteEls.push(el);
      }
      return this.activeCursorEl;
    }

    syncToWn(wn) {
      const n = this.timeline.length;
      if (!n) return null;
      let target = 0;
      if (wn >= this.timeline[n - 1].wnStart) {
        target = n - 1;
      } else if (wn > this.timeline[0].wnStart) {
        let lo = 0;
        let hi = n - 1;
        while (lo < hi) {
          const mid = (lo + hi + 1) >> 1;
          if (this.timeline[mid].wnStart <= wn + 1e-5) lo = mid;
          else hi = mid - 1;
        }
        target = lo;
      }
      if (target === this.activeIdx) return this.activeCursorEl;
      return this._applyActiveIndex(target);
    }

    resetCursor() {
      if (!this.timeline.length) return null;
      return this._applyActiveIndex(0);
    }

    getMeasureBoxes(stageInnerEl) {
      if (!this.containerEl || !stageInnerEl) return [];
      const stageRect = stageInnerEl.getBoundingClientRect();
      const hits = this.containerEl.querySelectorAll(".jianpu-measure-hit");
      const boxes = [];
      for (const el of hits) {
        const r = el.getBoundingClientRect();
        if (!r || r.width <= 0 || r.height <= 0) continue;
        boxes.push({
          measureIndex: Number(el.getAttribute("data-measure-index")),
          systemIndex: Number(el.getAttribute("data-system-index")),
          x: r.left - stageRect.left,
          y: r.top - stageRect.top,
          width: r.width,
          height: r.height,
        });
      }
      boxes.sort((a, b) => a.measureIndex - b.measureIndex);
      return boxes;
    }
  }

  return {
    midiToJianpuNote,
    formatHarmonyLabel,
    formatHarmonyData,
    formatKeyHeader,
    parseMusicXmlForJianpu,
    JianpuView,
  };
});
