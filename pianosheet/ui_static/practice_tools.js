(function (root, factory) {
  "use strict";

  const api = factory();

  if (typeof module === "object" && module && module.exports) {
    module.exports = api;
  }

  if (root) {
    root.PianoPractice = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  function invalidMeterResult() {
    return {
      valid: false,
      beats: 4,
      beatUnit: 4,
      beatWn: 0.25,
      accentBeats: [1]
    };
  }

  function parseMeterBeats(meterStr) {
    if (meterStr == null || String(meterStr).trim() === "") {
      return {
        valid: true,
        beats: 4,
        beatUnit: 4,
        beatWn: 0.25,
        accentBeats: [1]
      };
    }

    const match = String(meterStr).match(/^\s*(\d+)\s*\/\s*(\d+)\s*$/);
    if (!match) {
      return invalidMeterResult();
    }

    const beats = parseInt(match[1], 10);
    const beatUnit = parseInt(match[2], 10);
    const valid = beats >= 1 && beats <= 16 && [1, 2, 4, 8, 16].includes(beatUnit);

    if (!valid) {
      return invalidMeterResult();
    }

    const beatWn = 1 / beatUnit;
    let accentBeats = [1];

    if (beatUnit === 8 && beats >= 6 && beats % 3 === 0) {
      accentBeats = [];
      for (let beat = 1; beat <= beats; beat += 3) {
        accentBeats.push(beat);
      }
    }

    return { valid: true, beats, beatUnit, beatWn, accentBeats };
  }

  function resolveMeterForMeasure(measureIdx, timeSignatures, fallbackMeterStr) {
    if (Array.isArray(timeSignatures) && timeSignatures.length > 0) {
      const sorted = timeSignatures
        .filter((ts) => ts && Number.isFinite(Number(ts.measureIndex)))
        .slice()
        .sort((a, b) => Number(a.measureIndex) - Number(b.measureIndex));

      let found = null;
      for (const ts of sorted) {
        if (Number(ts.measureIndex) <= Number(measureIdx)) {
          found = ts;
        } else {
          break;
        }
      }

      if (found) {
        return `${found.beats}/${found.beatType}`;
      }
    }

    if (
      typeof fallbackMeterStr === "string" &&
      fallbackMeterStr.trim() !== ""
    ) {
      return fallbackMeterStr.trim();
    }

    return "4/4";
  }

  function computeBeatDurationSec({ syncMap, measureIdx, mode, beatWn, speed }) {
    const effSpeed = Math.max(0.25, Number(speed) || 1.0);
    const effBeatWn = Number(beatWn) > 0 ? Number(beatWn) : 0.25;
    const baseBpm =
      Number(syncMap && (syncMap.bpm_raw || syncMap.bpm)) || 120;

    let localBpm = Number(syncMap && syncMap.bpm) || 120;

    if (mode === "compare") {
      localBpm = baseBpm;

      if (
        syncMap &&
        Array.isArray(syncMap.measures) &&
        syncMap.measures[measureIdx]
      ) {
        const m = syncMap.measures[measureIdx];
        const activeSpanWn =
          Number(m.active_end_wn) - Number(m.active_start_wn);
        const audioSpan =
          Number(m.audio_end_s) - Number(m.audio_start_s);

        if (
          Number.isFinite(activeSpanWn) &&
          Number.isFinite(audioSpan) &&
          activeSpanWn >= 0.25 &&
          audioSpan >= 0.1
        ) {
          localBpm = Math.max(
            30,
            Math.min(260, (activeSpanWn * 240.0) / audioSpan)
          );
        }
      }
    }

    return (effBeatWn * (240.0 / localBpm)) / effSpeed;
  }

  function measureToTransportSec(syncMap, measureIdx, mode, edge = "start") {
    if (
      !syncMap ||
      !Array.isArray(syncMap.measures) ||
      syncMap.measures.length === 0
    ) {
      return null;
    }

    const idx = Math.max(
      0,
      Math.min(
        syncMap.measures.length - 1,
        Math.floor(Number(measureIdx) || 0)
      )
    );
    const m = syncMap.measures[idx];

    if (mode === "piano") {
      const bpm = Number(syncMap.bpm) || 120;
      const wn =
        edge === "end"
          ? Number(m.score_end_wn)
          : Number(m.score_start_wn);
      return wn * (240.0 / bpm);
    }

    return edge === "end"
      ? Number(m.audio_end_s)
      : Number(m.audio_start_s);
  }

  function transportSecToMeasureIndex(syncMap, sec, mode, boundary = "start") {
    if (
      !syncMap ||
      !Array.isArray(syncMap.measures) ||
      syncMap.measures.length === 0
    ) {
      return -1;
    }

    const t = Number(sec);
    if (!Number.isFinite(t)) {
      return -1;
    }

    const ms = syncMap.measures;
    const bpm = Number(syncMap.bpm) || 120;

    const getRange = (m) => {
      if (mode === "piano") {
        return [
          Number(m.score_start_wn) * (240.0 / bpm),
          Number(m.score_end_wn) * (240.0 / bpm)
        ];
      }

      return [Number(m.audio_start_s), Number(m.audio_end_s)];
    };

    if (t <= getRange(ms[0])[0]) {
      return 0;
    }

    for (let i = 0; i < ms.length; i += 1) {
      const end = getRange(ms[i])[1];

      if (boundary === "end") {
        if (t <= end + 1e-4) {
          return i;
        }
      } else if (t < end - 1e-4) {
        return i;
      }
    }

    return ms.length - 1;
  }

  function synthesizeFallbackSyncMap(
    measureCount,
    bpm = 120,
    meterStr = "4/4"
  ) {
    const n = Math.max(0, Math.floor(Number(measureCount) || 0));
    const effBpm = Number(bpm) > 0 ? Number(bpm) : 120;
    const parsed = parseMeterBeats(meterStr);
    const barWn = parsed.beats * parsed.beatWn;
    const barSec = barWn * (240.0 / effBpm);
    const measures = [];

    for (let i = 0; i < n; i += 1) {
      measures.push({
        index: i,
        score_start_wn: i * barWn,
        score_end_wn: (i + 1) * barWn,
        active_start_wn: i * barWn,
        active_end_wn: (i + 1) * barWn,
        audio_start_s: i * barSec,
        audio_end_s: (i + 1) * barSec
      });
    }

    return {
      bpm: effBpm,
      bpm_raw: effBpm,
      measures
    };
  }

  function decodeXmlEntities(s) {
    return String(s)
      .replace(/&lt;/g, "<")
      .replace(/&gt;/g, ">")
      .replace(/&quot;/g, '"')
      .replace(/&apos;/g, "'")
      .replace(/&amp;/g, "&");
  }

  function extractBlocks(text, regex) {
    const blocks = [];
    let match;
    regex.lastIndex = 0;

    while ((match = regex.exec(text)) !== null) {
      blocks.push(match[1]);
    }

    return blocks;
  }

  function parseMusicXmlMeta(xmlText) {
    const xml = String(xmlText || "");
    const parts = extractBlocks(xml, /<part\b[^>]*>([\s\S]*?)<\/part>/g);
    const timeSignaturesByMeasure = new Map();
    const rehearsals = [];

    const timePart = parts.find((part) => /<time\b/.test(part));
    if (timePart !== undefined) {
      const measures = extractBlocks(
        timePart,
        /<measure\b[^>]*>([\s\S]*?)<\/measure>/g
      );

      for (let measureIdx = 0; measureIdx < measures.length; measureIdx += 1) {
        const timeRegex =
          /<time\b[^>]*>[\s\S]*?<beats>\s*(\d+)\s*<\/beats>[\s\S]*?<beat-type>\s*(\d+)\s*<\/beat-type>/g;
        let match;

        timeRegex.lastIndex = 0;
        while ((match = timeRegex.exec(measures[measureIdx])) !== null) {
          timeSignaturesByMeasure.set(measureIdx, {
            measureIndex: measureIdx,
            beats: parseInt(match[1], 10),
            beatType: parseInt(match[2], 10)
          });
        }
      }
    }

    const rehearsalPart = parts.find((part) => /<rehearsal\b/.test(part));
    if (rehearsalPart !== undefined) {
      const measures = extractBlocks(
        rehearsalPart,
        /<measure\b[^>]*>([\s\S]*?)<\/measure>/g
      );

      for (let measureIdx = 0; measureIdx < measures.length; measureIdx += 1) {
        const measureText = measures[measureIdx];
        const rehearsalByMeasure = new Map();
        const directionRegex =
          /<direction\b[\s\S]*?<direction-type\b[\s\S]*?<rehearsal\b[^>]*>([\s\S]*?)<\/rehearsal>/g;
        let match;

        directionRegex.lastIndex = 0;
        while ((match = directionRegex.exec(measureText)) !== null) {
          const label = decodeXmlEntities(match[1]).trim();
          if (label !== "" && !rehearsalByMeasure.has(measureIdx)) {
            rehearsalByMeasure.set(measureIdx, label);
          }
        }

        if (!rehearsalByMeasure.has(measureIdx)) {
          const directRegex =
            /<rehearsal\b[^>]*>([\s\S]*?)<\/rehearsal>/g;
          directRegex.lastIndex = 0;

          while ((match = directRegex.exec(measureText)) !== null) {
            const label = decodeXmlEntities(match[1]).trim();
            if (label !== "") {
              rehearsalByMeasure.set(measureIdx, label);
              break;
            }
          }
        }

        if (rehearsalByMeasure.has(measureIdx)) {
          rehearsals.push({
            measureIndex: measureIdx,
            label: rehearsalByMeasure.get(measureIdx)
          });
        }
      }
    }

    const timeSignatures = Array.from(timeSignaturesByMeasure.values()).sort(
      (a, b) => a.measureIndex - b.measureIndex
    );

    return { timeSignatures, rehearsals };
  }

  function extractSections({
    xmlText,
    syncMap,
    lyricsData,
    totalMeasures,
    lyricsGridMatches
  } = {}) {
    const nMeasures = Math.max(
      0,
      Math.floor(
        Number(
          totalMeasures ||
            (syncMap && syncMap.measures && syncMap.measures.length)
        ) || 0
      )
    );

    if (nMeasures <= 0) {
      return [];
    }

    const meta = parseMusicXmlMeta(xmlText || "");

    if (meta.rehearsals.length > 0) {
      const sorted = meta.rehearsals
        .filter(
          (r) => r.measureIndex >= 0 && r.measureIndex < nMeasures
        )
        .sort((a, b) => a.measureIndex - b.measureIndex);

      const list = [];
      const seenMeasures = new Set();

      for (const r of sorted) {
        if (!seenMeasures.has(r.measureIndex)) {
          seenMeasures.add(r.measureIndex);
          list.push(r);
        }
      }

      if (list.length > 0) {
        const sections = [];
        const first = list[0];

        if (first.measureIndex > 0) {
          sections.push({
            id: "rehearsal_intro_0",
            label: "Intro",
            startMeasure: 0,
            endMeasure: first.measureIndex - 1,
            source: "rehearsal"
          });
        }

        for (let i = 0; i < list.length; i += 1) {
          const r = list[i];
          const endMeasure =
            i + 1 < list.length
              ? Math.max(
                  r.measureIndex,
                  list[i + 1].measureIndex - 1
                )
              : nMeasures - 1;

          sections.push({
            id: `rehearsal_${r.measureIndex}_${i}`,
            label: r.label,
            startMeasure: r.measureIndex,
            endMeasure,
            source: "rehearsal"
          });
        }

        return sections;
      }
    }

    if (
      lyricsData &&
      Array.isArray(lyricsData.stanzas) &&
      lyricsData.stanzas.length > 0
    ) {
      const mapped = [];

      for (let idx = 0; idx < lyricsData.stanzas.length; idx += 1) {
        const st = lyricsData.stanzas[idx];

        if (!st || st.is_unmatched === true) {
          continue;
        }

        let startM;
        let endM;

        if (
          syncMap &&
          Array.isArray(syncMap.measures) &&
          syncMap.measures.length > 0 &&
          Number.isFinite(st.audio_start_s)
        ) {
          startM = transportSecToMeasureIndex(
            syncMap,
            st.audio_start_s,
            "compare",
            "start"
          );
          endM = Number.isFinite(st.audio_end_s)
            ? transportSecToMeasureIndex(
                syncMap,
                st.audio_end_s,
                "compare",
                "end"
              )
            : startM;
        } else if (
          lyricsGridMatches === true &&
          Number.isFinite(st.measure_start)
        ) {
          startM = Math.floor(st.measure_start);
          endM = Number.isFinite(st.measure_end)
            ? Math.floor(st.measure_end)
            : startM;
        } else {
          continue;
        }

        startM = Math.max(0, Math.min(nMeasures - 1, startM));
        endM = Math.max(0, Math.min(nMeasures - 1, endM));
        endM = Math.max(startM, endM);

        mapped.push({
          id: `stanza_${st.id || idx}`,
          label: String(st.label || `段落 ${idx + 1}`),
          startMeasure: startM,
          endMeasure: endM,
          source: "lyrics"
        });
      }

      if (mapped.length > 0) {
        mapped.sort(
          (a, b) =>
            a.startMeasure - b.startMeasure ||
            a.endMeasure - b.endMeasure
        );

        const resolved = [];

        for (const section of mapped) {
          const prev = resolved[resolved.length - 1];

          if (prev && section.startMeasure === prev.startMeasure) {
            continue;
          }

          if (prev && section.startMeasure <= prev.endMeasure) {
            prev.endMeasure = section.startMeasure - 1;
          }

          resolved.push(section);
        }

        return resolved;
      }
    }

    const sections = [];
    for (let start = 0; start < nMeasures; start += 8) {
      sections.push({
        id: `bars_${start}`,
        label: `m.${start + 1}`,
        startMeasure: start,
        endMeasure: Math.min(nMeasures - 1, start + 7),
        source: "bars"
      });
    }

    return sections;
  }

  function hitTestMeasureBoxes(boxes, x, y, tolerancePx = 8) {
    if (!Array.isArray(boxes) || boxes.length === 0) {
      return -1;
    }

    for (const b of boxes) {
      if (
        x >= b.x &&
        x <= b.x + b.width &&
        y >= b.y &&
        y <= b.y + b.height
      ) {
        return b.measureIndex;
      }
    }

    if (tolerancePx > 0) {
      let closestIndex = -1;
      let closestDistance = Infinity;

      for (const b of boxes) {
        const clampedX = Math.max(b.x, Math.min(x, b.x + b.width));
        const clampedY = Math.max(b.y, Math.min(y, b.y + b.height));
        const dx = x - clampedX;
        const dy = y - clampedY;
        const distance = Math.sqrt(dx * dx + dy * dy);

        if (
          distance <= tolerancePx &&
          distance < closestDistance
        ) {
          closestDistance = distance;
          closestIndex = b.measureIndex;
        }
      }

      return closestIndex;
    }

    return -1;
  }

  function createAbLoopState() {
    const state = {
      startMeasure: null,
      endMeasure: null,
      enabled: false,
      pickMode: "none",
      wrapInProgress: false
    };

    function normalizePair() {
      if (
        state.startMeasure !== null &&
        state.endMeasure !== null &&
        state.endMeasure < state.startMeasure
      ) {
        const tmp = state.startMeasure;
        state.startMeasure = state.endMeasure;
        state.endMeasure = tmp;
      }
    }

    function getState() {
      return { ...state };
    }

    function beginPickA() {
      state.pickMode = "pickA";
    }

    function beginPickB() {
      state.pickMode = "pickB";
    }

    function applyMeasurePick(mIdx) {
      if (state.pickMode === "pickA") {
        state.startMeasure = mIdx;
        state.pickMode = "pickB";
        state.enabled = false;
      } else if (state.pickMode === "pickB") {
        state.endMeasure = mIdx;
        normalizePair();
        state.enabled = true;
        state.pickMode = "none";
      }

      return getState();
    }

    function setPointFromMeasure(which, mIdx) {
      if (which === "A") {
        state.startMeasure = mIdx;
      } else if (which === "B") {
        state.endMeasure = mIdx;
      }

      normalizePair();
      return getState();
    }

    function setRange(startIdx, endIdx, enable = true) {
      state.startMeasure = startIdx;
      state.endMeasure = endIdx;
      normalizePair();
      state.enabled = Boolean(enable);
      state.pickMode = "none";
      return getState();
    }

    function toggleEnabled() {
      if (state.startMeasure !== null && state.endMeasure !== null) {
        state.enabled = !state.enabled;
      }
      return getState();
    }

    function clear() {
      state.startMeasure = null;
      state.endMeasure = null;
      state.enabled = false;
      state.pickMode = "none";
      state.wrapInProgress = false;
      return getState();
    }

    function setWrapInProgress(val) {
      state.wrapInProgress = Boolean(val);
    }

    function isWrapInProgress() {
      return state.wrapInProgress;
    }

    function shouldWrap({
      currentSec,
      syncMap,
      mode,
      path,
      speed = 1.0
    }) {
      if (
        !state.enabled ||
        state.wrapInProgress ||
        path === "compare_html"
      ) {
        return { wrap: false, targetSec: 0 };
      }

      if (
        state.startMeasure === null ||
        state.endMeasure === null
      ) {
        return { wrap: false, targetSec: 0 };
      }

      if (
        typeof currentSec !== "number" ||
        !Number.isFinite(currentSec)
      ) {
        return { wrap: false, targetSec: 0 };
      }

      const startSec = measureToTransportSec(
        syncMap,
        state.startMeasure,
        mode,
        "start"
      );
      const endSec = measureToTransportSec(
        syncMap,
        state.endMeasure,
        mode,
        "end"
      );

      if (
        startSec === null ||
        endSec === null ||
        !Number.isFinite(startSec) ||
        !Number.isFinite(endSec) ||
        endSec <= startSec
      ) {
        return { wrap: false, targetSec: 0 };
      }

      if (currentSec < startSec - 0.25) {
        return { wrap: false, targetSec: 0 };
      }

      const leadWallSec =
        path === "stems_wa" || path === "piano_wa" || path === "piano_sampler" || path === "midi_wait" ? 0.03 : 0.08;
      const sourceLead = Math.max(
        0.015,
        leadWallSec * Math.max(0.25, Number(speed) || 1.0)
      );

      if (currentSec >= endSec - sourceLead) {
        return { wrap: true, targetSec: startSec };
      }

      return { wrap: false, targetSec: 0 };
    }

    return {
      beginPickA,
      beginPickB,
      applyMeasurePick,
      setPointFromMeasure,
      setRange,
      toggleEnabled,
      clear,
      setWrapInProgress,
      isWrapInProgress,
      getState,
      shouldWrap
    };
  }

  function extractOsmdMeasureBoxes(osmd, stageInnerEl) {
    if (
      !osmd ||
      !osmd.GraphicSheet ||
      !Array.isArray(osmd.GraphicSheet.MeasureList) ||
      !stageInnerEl
    ) {
      return [];
    }

    const stageRect = stageInnerEl.getBoundingClientRect();
    const graphicSheet = osmd.GraphicSheet;
    const systems = Array.isArray(graphicSheet.MusicSystems) ? graphicSheet.MusicSystems : [];
    const systemMap = new Map();
    const boxesByKey = new Map();
    let nextSystemIndex = 0;

    function assignSystemIndex(sys) {
      if (!sys) return 0;
      if (typeof sys.idInMusicSheet === "number") return sys.idInMusicSheet;
      const systemIdx = systems.indexOf(sys);
      if (systemIdx >= 0) return systemIdx;
      if (!systemMap.has(sys)) {
        systemMap.set(sys, nextSystemIndex);
        nextSystemIndex += 1;
      }
      return systemMap.get(sys);
    }

    function positiveRect(rect) {
      return (
        rect &&
        Number.isFinite(rect.left) &&
        Number.isFinite(rect.top) &&
        Number.isFinite(rect.width) &&
        Number.isFinite(rect.height) &&
        rect.width > 0 &&
        rect.height > 0
      );
    }

    function firstSvg() {
      return typeof stageInnerEl.querySelector === "function" ? stageInnerEl.querySelector("svg") : null;
    }

    function svgScale(svg) {
      if (!svg || typeof svg.getBoundingClientRect !== "function") return null;
      const rect = svg.getBoundingClientRect();
      if (!positiveRect(rect)) return null;
      const viewBox =
        svg.viewBox && svg.viewBox.baseVal && svg.viewBox.baseVal.width > 0 && svg.viewBox.baseVal.height > 0
          ? svg.viewBox.baseVal
          : null;
      const page =
        graphicSheet.MusicPages &&
        graphicSheet.MusicPages[0] &&
        graphicSheet.MusicPages[0].PositionAndShape &&
        graphicSheet.MusicPages[0].PositionAndShape.Size;
      const pageWidth = page && Number(page.width) > 0 ? Number(page.width) : 0;
      const unitScale = pageWidth > 0 ? rect.width / pageWidth : viewBox ? rect.width / viewBox.width / 10 : 1;
      return {
        left: rect.left - stageRect.left,
        top: rect.top - stageRect.top,
        sx: viewBox ? rect.width / viewBox.width : 1,
        sy: viewBox ? rect.height / viewBox.height : 1,
        unitScale,
      };
    }

    function vexFlowBox(stave) {
      let bbox = null;
      try {
        if (stave && typeof stave.getBoundingBox === "function") bbox = stave.getBoundingBox();
      } catch (_) {
        bbox = null;
      }
      if (!bbox || !Number.isFinite(bbox.x) || !Number.isFinite(bbox.y) || !(bbox.w > 0) || !(bbox.h > 0)) {
        return null;
      }
      const scale = svgScale(firstSvg());
      if (!scale) return null;
      return {
        x: scale.left + bbox.x * scale.sx,
        y: scale.top + bbox.y * scale.sy,
        width: bbox.w * scale.sx,
        height: bbox.h * scale.sy,
      };
    }

    function osmdMeasureBox(gm) {
      const shape = gm.PositionAndShape;
      const absolute = shape && shape.AbsolutePosition;
      const size = shape && shape.Size;
      if (
        !absolute ||
        !size ||
        !Number.isFinite(absolute.x) ||
        !Number.isFinite(absolute.y) ||
        !(size.width > 0) ||
        !(size.height > 0)
      ) {
        return null;
      }
      const scale = svgScale(firstSvg());
      if (!scale) return null;
      return {
        x: scale.left + absolute.x * scale.unitScale,
        y: scale.top + absolute.y * scale.unitScale,
        width: size.width * scale.unitScale,
        height: size.height * scale.unitScale,
      };
    }

    function measureRect(gm) {
      let stave = gm.stave || gm.vfstave;
      try {
        if (typeof gm.getVFStave === "function") stave = gm.getVFStave() || stave;
      } catch (_) {}

      let el = null;
      try {
        if (typeof gm.getSVGGElement === "function") el = gm.getSVGGElement();
      } catch (_) {
        el = null;
      }
      if (!el && stave) {
        el = stave.el || null;
        if (!el && typeof stave.getAttrs === "function") {
          try {
            const attrs = stave.getAttrs();
            el = attrs && attrs.el;
          } catch (_) {
            el = null;
          }
        }
      }

      if (el && typeof el.getBoundingClientRect === "function") {
        const rect = el.getBoundingClientRect();
        if (positiveRect(rect)) {
          return {
            x: rect.left - stageRect.left,
            y: rect.top - stageRect.top,
            width: rect.width,
            height: rect.height,
          };
        }
      }
      return vexFlowBox(stave) || osmdMeasureBox(gm);
    }

    function mergeBox(key, measureIndex, systemIndex, rect) {
      if (!rect || !(rect.width > 0) || !(rect.height > 0)) return;
      const prev = boxesByKey.get(key);
      if (!prev) {
        boxesByKey.set(key, { measureIndex, systemIndex, x: rect.x, y: rect.y, width: rect.width, height: rect.height });
        return;
      }
      const left = Math.min(prev.x, rect.x);
      const top = Math.min(prev.y, rect.y);
      const right = Math.max(prev.x + prev.width, rect.x + rect.width);
      const bottom = Math.max(prev.y + prev.height, rect.y + rect.height);
      prev.x = left;
      prev.y = top;
      prev.width = right - left;
      prev.height = bottom - top;
    }

    const measureList = graphicSheet.MeasureList;
    for (let measureIdx = 0; measureIdx < measureList.length; measureIdx += 1) {
      const row = measureList[measureIdx];
      if (!Array.isArray(row)) continue;
      for (const gm of row) {
        if (!gm) continue;
        const systemIndex = assignSystemIndex(gm.ParentMusicSystem);
        mergeBox(measureIdx + ":" + systemIndex, measureIdx, systemIndex, measureRect(gm));
      }
    }

    return Array.from(boxesByKey.values()).sort(
      (a, b) => a.measureIndex - b.measureIndex || a.systemIndex - b.systemIndex
    );
  }

  function createCountInScheduler(getAudioCtxFn) {
    let gen = 0;
    let active = false;
    let timers = [];
    let oscillators = [];
    let activeCancelCb = null;

    function clearTimers() {
      for (const id of timers) clearTimeout(id);
      timers = [];
    }

    function stopOscillators() {
      for (const osc of oscillators) {
        try { osc.stop(); } catch (_) {}
        try { osc.disconnect(); } catch (_) {}
      }
      oscillators = [];
    }

    function cancel() {
      if (!active && timers.length === 0 && oscillators.length === 0) return;
      gen += 1;
      active = false;
      clearTimers();
      stopOscillators();
      const cb = activeCancelCb;
      activeCancelCb = null;
      if (typeof cb === "function") cb();
    }

    function isActive() {
      return active;
    }

    function start({ beats, beatDurationSec, accentBeats, onTick, onDone, onCancel }) {
      if (active || timers.length || oscillators.length) cancel();

      const myGen = ++gen;
      active = true;
      activeCancelCb = typeof onCancel === "function" ? onCancel : null;

      const nBeats = Math.max(1, Math.floor(Number(beats) || 4));
      const durSec = Math.max(0.02, Number(beatDurationSec) || 0.5);
      const accents = Array.isArray(accentBeats) && accentBeats.length ? accentBeats : [1];
      let committed = false;

      function scheduleVisualFallback() {
        if (committed || myGen !== gen) return;
        committed = true;

        for (let b = 0; b < nBeats; b += 1) {
          const timer = setTimeout(() => {
            if (myGen === gen && typeof onTick === "function") {
              onTick(b + 1, nBeats, { degraded: true });
            }
          }, b * durSec * 1000);
          timers.push(timer);
        }

        const doneTimer = setTimeout(() => {
          if (myGen !== gen) return;
          active = false;
          activeCancelCb = null;
          clearTimers();
          if (typeof onDone === "function") onDone(null, { degraded: true });
        }, nBeats * durSec * 1000);
        timers.push(doneTimer);
      }

      function scheduleWebAudio(ctx) {
        if (committed || myGen !== gen) return;
        committed = true;

        const now = Number(ctx.currentTime || 0);
        const t0 = now + 0.02;

        for (let b = 0; b < nBeats; b += 1) {
          const beatNum = b + 1;
          const isStrong = beatNum === 1;
          const isSecondary = !isStrong && accents.includes(beatNum);
          const freq = isStrong ? 1000 : isSecondary ? 860 : 720;
          const tBeat = t0 + b * durSec;
          const osc = ctx.createOscillator();
          const gain = ctx.createGain();

          osc.type = "sine";
          osc.frequency.value = freq;
          gain.gain.setValueAtTime(isStrong ? 0.35 : isSecondary ? 0.26 : 0.18, tBeat);
          gain.gain.exponentialRampToValueAtTime(0.001, tBeat + 0.04);
          osc.connect(gain);
          gain.connect(ctx.destination);
          osc.start(tBeat);
          osc.stop(tBeat + 0.045);
          oscillators.push(osc);

          const tickTimer = setTimeout(() => {
            if (myGen === gen && typeof onTick === "function") {
              onTick(beatNum, nBeats, { degraded: false });
            }
          }, Math.max(0, (tBeat - ctx.currentTime) * 1000));
          timers.push(tickTimer);
        }

        const startAtCtxTime = t0 + nBeats * durSec;
        const doneTimer = setTimeout(() => {
          if (myGen !== gen) return;
          active = false;
          activeCancelCb = null;
          oscillators = [];
          clearTimers();
          if (typeof onDone === "function") onDone(startAtCtxTime, { degraded: false });
        }, Math.max(0, (startAtCtxTime - ctx.currentTime - 0.025) * 1000));
        timers.push(doneTimer);
      }

      let ctx = null;
      try {
        ctx = typeof getAudioCtxFn === "function" ? getAudioCtxFn() : null;
      } catch (_) {
        ctx = null;
      }

      if (!ctx) {
        scheduleVisualFallback();
        return;
      }

      if (ctx.state === "running") {
        try {
          scheduleWebAudio(ctx);
        } catch (_) {
          stopOscillators();
          scheduleVisualFallback();
        }
        return;
      }

      const raceTimer = setTimeout(() => {
        if (myGen === gen && !committed) scheduleVisualFallback();
      }, 120);
      timers.push(raceTimer);

      try {
        Promise.resolve(ctx.resume()).then(
          () => {
            clearTimeout(raceTimer);
            if (myGen === gen && !committed && ctx.state === "running") {
              try {
                scheduleWebAudio(ctx);
              } catch (_) {
                stopOscillators();
                scheduleVisualFallback();
              }
            } else if (myGen === gen && !committed) {
              scheduleVisualFallback();
            }
          },
          () => {
            clearTimeout(raceTimer);
            if (myGen === gen && !committed) scheduleVisualFallback();
          }
        );
      } catch (_) {
        clearTimeout(raceTimer);
        if (myGen === gen && !committed) scheduleVisualFallback();
      }
    }

    return { start, cancel, isActive };
  }

  function initPracticeController(bridge) {
    const prefsKey = "pianosheet_practice_prefs";
    let countInEnabled = false;
    try {
      if (typeof localStorage !== "undefined") {
        const saved = JSON.parse(localStorage.getItem(prefsKey) || "null");
        if (saved && typeof saved === "object") {
          countInEnabled = saved.countInEnabled === true;
        }
      }
    } catch (_) {}

    function savePrefs() {
      try {
        if (typeof localStorage !== "undefined") {
          localStorage.setItem(prefsKey, JSON.stringify({ countInEnabled }));
        }
      } catch (_) {}
    }

    let scoreGen = 0;
    let timeSignatures = [];
    let sections = [];
    let measureBoxes = [];
    let fallbackSyncMap = null;
    let manualScrollUntil = 0;
    let focusMode = false;
    let wrapClearTimer = null;

    const ab = createAbLoopState();
    const scheduler = createCountInScheduler(() => bridge.getAudioCtx());
    const hasDocument = typeof document !== "undefined";

    function byId(id) {
      return hasDocument ? document.getElementById(id) : null;
    }

    const els = {
      countInBtn: byId("practice-countin-btn"),
      abABtn: byId("practice-ab-a-btn"),
      abBBtn: byId("practice-ab-b-btn"),
      abToggleBtn: byId("practice-ab-toggle-btn"),
      abClearBtn: byId("practice-ab-clear-btn"),
      abLabel: byId("practice-ab-label"),
      sectionsBar: byId("practice-sections-bar"),
      focusBtn: byId("stand-focus-btn"),
      focusBar: byId("stand-focus-bar"),
      focusPlayBtn: byId("stand-focus-play-btn"),
      focusStopBtn: byId("stand-focus-stop-btn"),
      focusSpeedSelect: byId("stand-focus-speed-select"),
      focusCountInBtn: byId("stand-focus-countin-btn"),
      focusAbToggleBtn: byId("stand-focus-ab-toggle-btn"),
      sectionSelect: byId("stand-section-select"),
      focusExitBtn: byId("stand-focus-exit-btn"),
      abOverlay: byId("practice-ab-overlay"),
      countInOverlay: byId("practice-countin-overlay"),
    };

    function getEffectiveSyncMap() {
      let sm = null;
      try {
        sm = bridge.getSyncMap();
      } catch (_) {
        sm = null;
      }
      return sm && Array.isArray(sm.measures) && sm.measures.length > 0 ? sm : fallbackSyncMap;
    }

    function getPlaybackState() {
      const s = typeof bridge.getActivePlaybackState === "function" ? bridge.getActivePlaybackState() : null;
      return s || { t: 0, mode: "piano", path: "piano_html", playing: false };
    }

    function getAbSecBounds(mode) {
      const st = ab.getState();
      if (st.startMeasure === null || st.endMeasure === null) return null;
      const sm = getEffectiveSyncMap();
      const startSec = measureToTransportSec(sm, st.startMeasure, mode, "start");
      const endSec = measureToTransportSec(sm, st.endMeasure, mode, "end");
      if (startSec === null || endSec === null || !Number.isFinite(startSec) || !Number.isFinite(endSec)) {
        return null;
      }
      return { startSec, endSec };
    }

    function showCountInText(num) {
      if (!els.countInOverlay) return;
      els.countInOverlay.textContent = String(num);
      els.countInOverlay.classList.remove("hidden");
    }

    function hideCountInOverlay() {
      if (!els.countInOverlay) return;
      els.countInOverlay.textContent = "";
      els.countInOverlay.classList.add("hidden");
    }

    function renderAbOverlay() {
      if (!els.abOverlay || !hasDocument) return;
      els.abOverlay.innerHTML = "";
      const st = ab.getState();
      if (st.startMeasure === null && st.endMeasure === null) return;
      const lo = st.startMeasure !== null ? st.startMeasure : st.endMeasure;
      const hi = st.endMeasure !== null ? st.endMeasure : st.startMeasure;
      const activeLo = Math.min(lo, hi);
      const activeHi = Math.max(lo, hi);

      for (const b of measureBoxes) {
        if (b.measureIndex < activeLo || b.measureIndex > activeHi) continue;
        const rect = document.createElement("div");
        rect.className = st.enabled ? "practice-ab-rect" : "practice-ab-rect practice-ab-paused";
        rect.style.left = `${b.x}px`;
        rect.style.top = `${b.y}px`;
        rect.style.width = `${b.width}px`;
        rect.style.height = `${b.height}px`;
        els.abOverlay.appendChild(rect);
      }
    }

    function syncButtonsUi() {
      const st = ab.getState();
      const hasBoth = st.startMeasure !== null && st.endMeasure !== null;
      const hasAny = st.startMeasure !== null || st.endMeasure !== null;

      if (els.countInBtn) {
        els.countInBtn.classList.toggle("active", countInEnabled);
        els.countInBtn.setAttribute("aria-pressed", countInEnabled ? "true" : "false");
      }
      if (els.focusCountInBtn) {
        els.focusCountInBtn.classList.toggle("active", countInEnabled);
        els.focusCountInBtn.setAttribute("aria-pressed", countInEnabled ? "true" : "false");
      }
      if (els.abABtn) els.abABtn.classList.toggle("active", st.pickMode === "pickA");
      if (els.abBBtn) els.abBBtn.classList.toggle("active", st.pickMode === "pickB");
      if (els.abToggleBtn) {
        els.abToggleBtn.classList.toggle("active", st.enabled);
        els.abToggleBtn.disabled = !hasBoth;
      }
      if (els.focusAbToggleBtn) {
        els.focusAbToggleBtn.classList.toggle("active", st.enabled);
        els.focusAbToggleBtn.disabled = !hasBoth;
      }
      if (els.abClearBtn) els.abClearBtn.disabled = !hasAny && st.pickMode === "none";

      if (els.abLabel) {
        if (st.pickMode === "pickA") {
          els.abLabel.textContent = "點樂譜選起點 A…";
        } else if (st.pickMode === "pickB") {
          els.abLabel.textContent = "點樂譜選終點 B…";
        } else if (hasBoth) {
          els.abLabel.textContent = `m.${st.startMeasure + 1}–m.${st.endMeasure + 1}${st.enabled ? "" : " (已暫停)"}`;
        } else if (st.startMeasure !== null) {
          els.abLabel.textContent = `A: m.${st.startMeasure + 1}`;
        } else if (st.endMeasure !== null) {
          els.abLabel.textContent = `B: m.${st.endMeasure + 1}`;
        } else {
          els.abLabel.textContent = "";
        }
      }

      if (hasDocument) {
        document.body.classList.toggle("stand-focus-mode", focusMode);
      }
      if (els.focusBar) els.focusBar.classList.toggle("hidden", !focusMode);
      if (els.focusBtn) els.focusBtn.classList.toggle("active", focusMode);
      if (els.focusSpeedSelect && typeof bridge.getSpeed === "function") {
        els.focusSpeedSelect.value = String(bridge.getSpeed());
      }
    }

    function cancelCountIn() {
      if (scheduler.isActive()) {
        scheduler.cancel();
      }
      hideCountInOverlay();
    }

    function notifyExternalSeek(targetSec) {
      cancelCountIn();
      const st = ab.getState();
      if (!st.enabled) return;
      const pb = getPlaybackState();
      const bounds = getAbSecBounds(pb.mode);
      if (!bounds) return;
      if (Number.isFinite(targetSec) && (targetSec < bounds.startSec - 0.1 || targetSec > bounds.endSec + 0.1)) {
        ab.setRange(st.startMeasure, st.endMeasure, false);
        renderAbOverlay();
        syncButtonsUi();
      }
    }

    function jumpToMeasure(measureIdx) {
      const sm = getEffectiveSyncMap();
      const pb = getPlaybackState();
      const sec = measureToTransportSec(sm, measureIdx, pb.mode, "start");
      if (sec === null || !Number.isFinite(sec)) return;
      notifyExternalSeek(sec);
      bridge.seekToSec(sec, { fromLoop: false });
    }

    function renderSectionsUi() {
      if (!hasDocument) return;
      if (els.sectionsBar) {
        els.sectionsBar.innerHTML = "";
        for (const secItem of sections) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "vp-btn practice-sec-btn";
          btn.dataset.sectionId = secItem.id;
          btn.dataset.startMeasure = String(secItem.startMeasure);
          btn.dataset.endMeasure = String(secItem.endMeasure);
          btn.textContent = secItem.label;
          btn.title = `跳至 m.${secItem.startMeasure + 1}–m.${secItem.endMeasure + 1}`;
          btn.addEventListener("click", () => {
            btn.blur();
            jumpToMeasure(secItem.startMeasure);
          });
          els.sectionsBar.appendChild(btn);
        }
      }

      if (els.sectionSelect) {
        els.sectionSelect.innerHTML = "";
        const ph = document.createElement("option");
        ph.value = "";
        ph.textContent = sections.length ? "段落跳轉…" : "無段落";
        els.sectionSelect.appendChild(ph);
        sections.forEach((secItem, i) => {
          const opt = document.createElement("option");
          opt.value = String(i);
          opt.textContent = `${secItem.label} (m.${secItem.startMeasure + 1})`;
          els.sectionSelect.appendChild(opt);
        });
      }
    }

    function onStageClick(e) {
      if (typeof bridge.isLyricPopoverOpen === "function" && bridge.isLyricPopoverOpen()) return;
      if (measureBoxes.length === 0) return;
      const stageInner = bridge.getOsmdStageInner();
      if (!stageInner) return;
      const rect = stageInner.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      const isCoarse =
        typeof window !== "undefined" &&
        typeof window.matchMedia === "function" &&
        window.matchMedia("(pointer: coarse)").matches;
      const mIdx = hitTestMeasureBoxes(measureBoxes, x, y, isCoarse ? 14 : 8);
      if (mIdx < 0) return;

      if (ab.getState().pickMode !== "none") {
        ab.applyMeasurePick(mIdx);
        renderAbOverlay();
        syncButtonsUi();
        const st = ab.getState();
        if (st.enabled) {
          const pb = getPlaybackState();
          const bounds = getAbSecBounds(pb.mode);
          if (bounds && (pb.t < bounds.startSec || pb.t > bounds.endSec)) {
            bridge.seekToSec(bounds.startSec, { fromLoop: false });
          }
        }
        return;
      }

      jumpToMeasure(mIdx);
    }

    function clearWrapTimer() {
      if (wrapClearTimer !== null) {
        clearTimeout(wrapClearTimer);
        wrapClearTimer = null;
      }
    }

    function setWrapInProgress(val) {
      ab.setWrapInProgress(val);
      if (!val) clearWrapTimer();
    }

    function checkAbLoopWrap(state) {
      const res = ab.shouldWrap({
        currentSec: state.t,
        syncMap: getEffectiveSyncMap(),
        mode: state.mode,
        path: state.path,
        speed: bridge.getSpeed(),
      });
      if (!res.wrap) return false;
      ab.setWrapInProgress(true);
      clearWrapTimer();
      wrapClearTimer = setTimeout(() => {
        wrapClearTimer = null;
        ab.setWrapInProgress(false);
      }, 600);
      bridge.seekToSec(res.targetSec, { fromLoop: true });
      return true;
    }

    function handleEndedForLoop(state) {
      if (ab.isWrapInProgress()) return true;
      if (ab.getState().enabled && state.path !== "compare_html") {
        const bounds = getAbSecBounds(state.mode);
        if (bounds) {
          ab.setWrapInProgress(true);
          clearWrapTimer();
          wrapClearTimer = setTimeout(() => {
            wrapClearTimer = null;
            ab.setWrapInProgress(false);
          }, 600);
          bridge.seekToSec(bounds.startSec, { fromLoop: true });
          return true;
        }
      }
      return false;
    }

    function toggleCountIn() {
      countInEnabled = !countInEnabled;
      savePrefs();
      syncButtonsUi();
      return countInEnabled;
    }

    function toggleAbLoop() {
      ab.toggleEnabled();
      renderAbOverlay();
      syncButtonsUi();
    }

    function handleMeasurePointShortcut(which) {
      const sm = getEffectiveSyncMap();
      const pb = getPlaybackState();
      const mIdx = transportSecToMeasureIndex(sm, pb.t, pb.mode, "start");
      if (mIdx < 0) return;
      ab.setPointFromMeasure(which, mIdx);
      renderAbOverlay();
      syncButtonsUi();
    }

    function startCountInThenPlay(targetMeasureIdxOverride) {
      const pb = getPlaybackState();
      if (!countInEnabled || pb.path === "compare_html") {
        return bridge.playDirect({ startAtCtxTime: null });
      }
      const sm = getEffectiveSyncMap();
      const targetMeasure = Number.isFinite(targetMeasureIdxOverride)
        ? targetMeasureIdxOverride
        : Math.max(0, transportSecToMeasureIndex(sm, pb.t, pb.mode, "start"));
      const meta = bridge.getSongMeta ? bridge.getSongMeta() : null;
      const meterStr = resolveMeterForMeasure(targetMeasure, timeSignatures, meta && meta.meter);
      const parsed = parseMeterBeats(meterStr);
      if (!parsed.valid) {
        if (bridge.showToast) bridge.showToast(`不支援的拍號 ${meterStr}，已直接播放`, "info", 3000);
        return bridge.playDirect({ startAtCtxTime: null });
      }
      const beatDurationSec = computeBeatDurationSec({
        syncMap: sm,
        measureIdx: targetMeasure,
        mode: pb.mode,
        beatWn: parsed.beatWn,
        speed: bridge.getSpeed(),
      });
      const myScoreGen = scoreGen;
      showCountInText(parsed.beats);
      let degradedShown = false;
      scheduler.start({
        beats: parsed.beats,
        beatDurationSec,
        accentBeats: parsed.accentBeats,
        onTick: (beatNum, total, info) => {
          if (myScoreGen !== scoreGen) return;
          showCountInText(total - beatNum + 1);
          if (info && info.degraded && !degradedShown) {
            degradedShown = true;
            if (bridge.showToast) bridge.showToast("已改用靜音視覺倒數", "info", 2000);
          }
        },
        onDone: (startAtCtxTime) => {
          hideCountInOverlay();
          if (myScoreGen !== scoreGen) return;
          bridge.playDirect({ startAtCtxTime });
        },
        onCancel: () => {
          hideCountInOverlay();
        },
      });
    }

    function toggleFocusMode() {
      focusMode = !focusMode;
      syncButtonsUi();
      setTimeout(() => onLayoutChanged(), 60);
    }

    function exitFocusMode() {
      if (!focusMode) return;
      focusMode = false;
      syncButtonsUi();
      setTimeout(() => onLayoutChanged(), 60);
    }

    function onScoreReset() {
      scoreGen += 1;
      cancelCountIn();
      clearWrapTimer();
      ab.clear();
      measureBoxes = [];
      sections = [];
      timeSignatures = [];
      fallbackSyncMap = null;
      renderAbOverlay();
      renderSectionsUi();
      syncButtonsUi();
    }

    function onScoreRendered(expectedToken, xmlText, lyricsData) {
      if (expectedToken !== bridge.getCurrentRenderToken()) return;
      const parsedMeta = parseMusicXmlMeta(xmlText || "");
      timeSignatures = parsedMeta.timeSignatures;
      const customBoxes = typeof bridge.getCustomMeasureBoxes === "function" ? bridge.getCustomMeasureBoxes() : null;
      measureBoxes = Array.isArray(customBoxes)
        ? customBoxes
        : extractOsmdMeasureBoxes(bridge.getOsmd(), bridge.getOsmdStageInner());

      const bridgeSm = bridge.getSyncMap();
      const hasBridgeSm = Boolean(bridgeSm && Array.isArray(bridgeSm.measures) && bridgeSm.measures.length > 0);
      if (!hasBridgeSm && measureBoxes.length > 0) {
        let maxIdx = 0;
        for (const b of measureBoxes) {
          if (b.measureIndex > maxIdx) maxIdx = b.measureIndex;
        }
        const meta = bridge.getSongMeta ? bridge.getSongMeta() : null;
        fallbackSyncMap = synthesizeFallbackSyncMap(
          maxIdx + 1,
          (meta && meta.bpm) || 120,
          resolveMeterForMeasure(0, timeSignatures, meta && meta.meter)
        );
      } else {
        fallbackSyncMap = null;
      }

      const effSm = getEffectiveSyncMap();
      const maxMeasures = effSm && Array.isArray(effSm.measures) ? effSm.measures.length : measureBoxes.length;
      const songMeta = bridge.getSongMeta ? bridge.getSongMeta() : null;
      const viewKey = bridge.getActiveViewKey ? bridge.getActiveViewKey() : "";
      const lyricsGridMatches = Boolean(
        songMeta &&
          songMeta.lyrics_grid_source &&
          ((songMeta.lyrics_grid_source === "track_b" && (viewKey === "b_piano" || viewKey === "b_leadsheet")) ||
            (songMeta.lyrics_grid_source === "track_a" && viewKey === "a_piano"))
      );
      sections = extractSections({
        xmlText: xmlText || "",
        syncMap: effSm,
        lyricsData: lyricsData || null,
        totalMeasures: maxMeasures,
        lyricsGridMatches,
      });
      renderSectionsUi();
      renderAbOverlay();
      syncButtonsUi();
    }

    function onLayoutChanged() {
      const stageInner = bridge.getOsmdStageInner();
      if (!stageInner) return;
      const customBoxes = typeof bridge.getCustomMeasureBoxes === "function" ? bridge.getCustomMeasureBoxes() : null;
      if (Array.isArray(customBoxes)) {
        measureBoxes = customBoxes;
        renderAbOverlay();
        return;
      }
      const osmdObj = bridge.getOsmd();
      if (!osmdObj) return;
      measureBoxes = extractOsmdMeasureBoxes(osmdObj, stageInner);
      renderAbOverlay();
    }

    // Bind DOM event listeners once
    if (hasDocument) {
      const stageInner = bridge.getOsmdStageInner();
      stageInner?.addEventListener("click", onStageClick);

      els.countInBtn?.addEventListener("click", () => { els.countInBtn.blur(); toggleCountIn(); });
      els.focusCountInBtn?.addEventListener("click", () => { els.focusCountInBtn.blur(); toggleCountIn(); });
      els.abABtn?.addEventListener("click", () => {
        els.abABtn.blur();
        const pb = getPlaybackState();
        if (pb.playing) handleMeasurePointShortcut("A");
        else { ab.beginPickA(); syncButtonsUi(); }
      });
      els.abBBtn?.addEventListener("click", () => {
        els.abBBtn.blur();
        const pb = getPlaybackState();
        if (pb.playing) handleMeasurePointShortcut("B");
        else { ab.beginPickB(); syncButtonsUi(); }
      });
      els.abToggleBtn?.addEventListener("click", () => { els.abToggleBtn.blur(); toggleAbLoop(); });
      els.focusAbToggleBtn?.addEventListener("click", () => { els.focusAbToggleBtn.blur(); toggleAbLoop(); });
      els.abClearBtn?.addEventListener("click", () => {
        els.abClearBtn.blur();
        ab.clear();
        renderAbOverlay();
        syncButtonsUi();
      });
      els.focusBtn?.addEventListener("click", () => { els.focusBtn.blur(); toggleFocusMode(); });
      els.focusExitBtn?.addEventListener("click", () => { els.focusExitBtn.blur(); exitFocusMode(); });
      els.focusPlayBtn?.addEventListener("click", () => {
        els.focusPlayBtn.blur();
        const pb = getPlaybackState();
        if (pb.playing || scheduler.isActive()) bridge.pause();
        else if (typeof bridge.requestPlay === "function") bridge.requestPlay();
        else startCountInThenPlay();
      });
      els.focusStopBtn?.addEventListener("click", () => { els.focusStopBtn.blur(); bridge.stop(); });
      els.focusSpeedSelect?.addEventListener("change", () => {
        bridge.setSpeed(Number(els.focusSpeedSelect.value) || 1.0);
      });
      els.sectionSelect?.addEventListener("change", () => {
        const idx = parseInt(els.sectionSelect.value, 10);
        if (Number.isFinite(idx) && sections[idx]) {
          jumpToMeasure(sections[idx].startMeasure);
        }
        els.sectionSelect.value = "";
        els.sectionSelect.blur();
      });
      syncButtonsUi();
    }

    let lastActiveController = null;

    const controller = {
      onScoreReset,
      onScoreRendered,
      onLayoutChanged,
      onManualScroll: () => { manualScrollUntil = Date.now() + 4000; },
      isAutoScrollSuppressed: () => Date.now() < manualScrollUntil,
      checkAbLoopWrap,
      handleEndedForLoop,
      setWrapInProgress,
      isWrapInProgress: () => ab.isWrapInProgress(),
      isCountInActive: () => scheduler.isActive(),
      cancelCountIn,
      startCountInThenPlay,
      notifyExternalSeek,
      toggleFocusMode,
      isFocusMode: () => focusMode,
      exitFocusMode,
      handleMeasurePointShortcut,
      toggleAbLoop,
      toggleCountIn,
      getEffectiveSyncMap,
      getMeasureBoxes: () => measureBoxes.slice(),
    };
    _activePracticeController = controller;
    return controller;
  }

  let _activePracticeController = null;
  function getActiveController() {
    return _activePracticeController;
  }

  return {
    parseMeterBeats,
    resolveMeterForMeasure,
    computeBeatDurationSec,
    measureToTransportSec,
    transportSecToMeasureIndex,
    synthesizeFallbackSyncMap,
    parseMusicXmlMeta,
    extractSections,
    hitTestMeasureBoxes,
    createAbLoopState,
    extractOsmdMeasureBoxes,
    createCountInScheduler,
    initPracticeController,
    getActiveController,
  };
});
