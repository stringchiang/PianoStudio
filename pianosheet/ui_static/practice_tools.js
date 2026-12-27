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

      if (list.length === 0) {
        return [];
      }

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
        path === "stems_wa" || path === "piano_wa" ? 0.03 : 0.08;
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
    createAbLoopState
  };
});
