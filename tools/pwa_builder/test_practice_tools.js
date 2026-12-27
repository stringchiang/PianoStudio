"use strict";

const assert = require("assert");
const path = require("path");

const {
  parseMeterBeats,
  resolveMeterForMeasure,
  computeBeatDurationSec,
  measureToTransportSec,
  transportSecToMeasureIndex,
  parseMusicXmlMeta,
  extractSections,
  synthesizeFallbackSyncMap,
  hitTestMeasureBoxes,
  createAbLoopState,
} = require(path.join(__dirname, "../../pianosheet/ui_static/practice_tools.js"));

// 1. parseMeterBeats
{
  const m44 = parseMeterBeats("4/4");
  assert.strictEqual(m44.valid, true);
  assert.strictEqual(m44.beats, 4);
  assert.strictEqual(m44.beatUnit, 4);
  assert.strictEqual(m44.beatWn, 0.25);
  assert.deepStrictEqual(m44.accentBeats, [1]);

  const m34 = parseMeterBeats("3/4");
  assert.strictEqual(m34.valid, true);
  assert.strictEqual(m34.beats, 3);
  assert.deepStrictEqual(m34.accentBeats, [1]);

  const m24 = parseMeterBeats("2/4");
  assert.strictEqual(m24.valid, true);
  assert.strictEqual(m24.beats, 2);
  assert.deepStrictEqual(m24.accentBeats, [1]);

  const m68 = parseMeterBeats("6/8");
  assert.strictEqual(m68.valid, true);
  assert.strictEqual(m68.beats, 6);
  assert.strictEqual(m68.beatUnit, 8);
  assert.strictEqual(m68.beatWn, 0.125);
  assert.deepStrictEqual(m68.accentBeats, [1, 4]);

  const m98 = parseMeterBeats("9/8");
  assert.strictEqual(m98.valid, true);
  assert.deepStrictEqual(m98.accentBeats, [1, 4, 7]);

  const m54 = parseMeterBeats("5/4");
  assert.strictEqual(m54.valid, true);
  assert.strictEqual(m54.beats, 5);
  assert.deepStrictEqual(m54.accentBeats, [1]);

  const mEmpty = parseMeterBeats("");
  assert.strictEqual(mEmpty.valid, true);
  assert.strictEqual(mEmpty.beats, 4);
  assert.strictEqual(mEmpty.beatUnit, 4);

  for (const bad of ["bad/meter", "0/4", "4/3", "17/4", "4/0"]) {
    const r = parseMeterBeats(bad);
    assert.strictEqual(r.valid, false, `Expected invalid meter for ${bad}`);
  }
}

// 2. computeBeatDurationSec
{
  const syncMap = {
    bpm: 120,
    bpm_raw: 120.5,
    measures: [
      // Pickup with leading_rest=0.875 (activeSpanWn=0.125 < 0.25) -> MUST fall back to baseBpm, NOT clamp to 260
      {
        index: 0,
        score_start_wn: 0,
        score_end_wn: 1,
        active_start_wn: 0.875,
        active_end_wn: 1,
        audio_start_s: 0.01,
        audio_end_s: 0.27,
      },
      // Normal measure: activeSpanWn=1.0, audioSpan=2.4 -> localBpm = 240/2.4 = 100
      {
        index: 1,
        score_start_wn: 1,
        score_end_wn: 2,
        active_start_wn: 1,
        active_end_wn: 2,
        audio_start_s: 0.27,
        audio_end_s: 2.67,
      },
    ],
  };

  // Piano mode uses syncMap.bpm (120) -> 0.5s at 1.0x
  const dPiano = computeBeatDurationSec({ syncMap, measureIdx: 1, mode: "piano", beatWn: 0.25, speed: 1.0 });
  assert.ok(Math.abs(dPiano - 0.5) < 1e-6, `Expected 0.5s, got ${dPiano}`);

  // Compare mode normal measure -> localBpm=100 -> 0.6s at 1.0x
  const dCompNormal = computeBeatDurationSec({ syncMap, measureIdx: 1, mode: "compare", beatWn: 0.25, speed: 1.0 });
  assert.ok(Math.abs(dCompNormal - 0.6) < 1e-6, `Expected 0.6s, got ${dCompNormal}`);

  // Compare mode at 0.6x speed -> 0.6 / 0.6 = 1.0s
  const dCompSlow = computeBeatDurationSec({ syncMap, measureIdx: 1, mode: "compare", beatWn: 0.25, speed: 0.6 });
  assert.ok(Math.abs(dCompSlow - 1.0) < 1e-6, `Expected 1.0s, got ${dCompSlow}`);

  // Pickup fallback to baseBpm (120.5) -> NOT ~0.23s (260 BPM)
  const dPickup = computeBeatDurationSec({ syncMap, measureIdx: 0, mode: "compare", beatWn: 0.25, speed: 1.0 });
  assert.ok(dPickup > 0.45 && dPickup < 0.55, `Pickup beat duration must fall back to baseBpm, got ${dPickup}`);
}

// 3. measureToTransportSec & transportSecToMeasureIndex
{
  assert.strictEqual(measureToTransportSec(null, 0, "piano"), null);
  assert.strictEqual(measureToTransportSec({ bpm: 120, measures: [] }, 0, "compare"), null);
  assert.strictEqual(transportSecToMeasureIndex(null, 1.0, "piano"), -1);
  assert.strictEqual(transportSecToMeasureIndex({ bpm: 120, measures: [] }, 1.0, "compare"), -1);

  const sm = {
    bpm: 72,
    bpm_raw: 71.9, // piano mode MUST use bpm (72), not bpm_raw!
    measures: [
      { index: 0, score_start_wn: 0, score_end_wn: 1, audio_start_s: 0.0, audio_end_s: 2.5 },
      { index: 1, score_start_wn: 1, score_end_wn: 2, audio_start_s: 2.5, audio_end_s: 5.0 },
    ],
  };

  const t1Start = measureToTransportSec(sm, 1, "piano", "start");
  assert.ok(Math.abs(t1Start - 240.0 / 72.0) < 1e-6, `Expected 240/72, got ${t1Start}`);
  // Strictly inverse to app.js timeToWholeNotes(t, "piano"): t * (bpm / 240)
  assert.ok(Math.abs(t1Start * (sm.bpm / 240.0) - 1.0) < 1e-6);

  // Shared boundary time 2.5: start -> m.1, end -> m.0
  assert.strictEqual(transportSecToMeasureIndex(sm, 2.5, "compare", "start"), 1);
  assert.strictEqual(transportSecToMeasureIndex(sm, 2.5, "compare", "end"), 0);
}

// 4. synthesizeFallbackSyncMap
{
  const fb = synthesizeFallbackSyncMap(4, 96, "3/4");
  assert.strictEqual(fb.bpm, 96);
  assert.strictEqual(fb.measures.length, 4);
  assert.ok(Math.abs((fb.measures[0].score_end_wn - fb.measures[0].score_start_wn) - 0.75) < 1e-6);
  assert.ok(Math.abs((fb.measures[0].audio_end_s - fb.measures[0].audio_start_s) - 1.875) < 1e-6);

  const fbEmpty = synthesizeFallbackSyncMap(0, 120, "4/4");
  assert.strictEqual(fbEmpty.measures.length, 0);
}

// 5. parseMusicXmlMeta & resolveMeterForMeasure
{
  const xml = `<?xml version="1.0" encoding="utf-8"?>
<score-partwise version="3.1">
  <part-list>
    <score-part id="P1"><part-name>RH</part-name></score-part>
    <score-part id="P2"><part-name>LH</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1"><attributes><time><beats>4</beats><beat-type>4</beat-type></time></attributes></measure>
    ${Array.from({ length: 59 }, (_, i) => `<measure number="${i + 2}"></measure>`).join("")}
    <measure number="61"><attributes><time><beats>2</beats><beat-type>4</beat-type></time></attributes></measure>
    <measure number="62"><attributes><time><beats>4</beats><beat-type>4</beat-type></time></attributes></measure>
  </part>
  <part id="P2">
    <measure number="1"></measure>
    <measure number="2"><direction><direction-type><rehearsal>Verse &amp; Hook</rehearsal></direction-type></direction></measure>
  </part>
</score-partwise>`;

  const meta = parseMusicXmlMeta(xml);
  assert.strictEqual(meta.timeSignatures.length, 3);
  assert.strictEqual(resolveMeterForMeasure(0, meta.timeSignatures, "3/4"), "4/4");
  assert.strictEqual(resolveMeterForMeasure(60, meta.timeSignatures, "4/4"), "2/4");
  assert.strictEqual(resolveMeterForMeasure(61, meta.timeSignatures, "4/4"), "4/4");
  assert.strictEqual(meta.rehearsals.length, 1);
  assert.strictEqual(meta.rehearsals[0].measureIndex, 1);
  assert.strictEqual(meta.rehearsals[0].label, "Verse & Hook");
}

// 6. extractSections
{
  // 6a. Rehearsal at index 4 and index 24 -> auto-prepend Intro (0..3), mid-song gap stays rehearsal-only
  const xmlReh = `<score-partwise><part id="P1">
    ${Array.from({ length: 32 }, (_, i) => {
      if (i === 4) return `<measure number="${i + 1}"><direction><direction-type><rehearsal>Verse</rehearsal></direction-type></direction></measure>`;
      if (i === 24) return `<measure number="${i + 1}"><direction><direction-type><rehearsal>Chorus</rehearsal></direction-type></direction></measure>`;
      return `<measure number="${i + 1}"></measure>`;
    }).join("")}
  </part></score-partwise>`;
  const secsReh = extractSections({
    xmlText: xmlReh,
    totalMeasures: 32,
    lyricsData: { stanzas: [{ id: "st_should_ignore", label: "Ignored", measure_start: 10, measure_end: 18 }] },
  });
  assert.strictEqual(secsReh.length, 3);
  assert.strictEqual(secsReh[0].label, "Intro");
  assert.strictEqual(secsReh[0].startMeasure, 0);
  assert.strictEqual(secsReh[0].endMeasure, 3);
  assert.strictEqual(secsReh[1].label, "Verse");
  assert.strictEqual(secsReh[1].startMeasure, 4);
  assert.strictEqual(secsReh[1].endMeasure, 23);
  assert.strictEqual(secsReh[2].label, "Chorus");
  assert.strictEqual(secsReh[2].startMeasure, 24);
  assert.strictEqual(secsReh[2].endMeasure, 31);
  assert.ok(secsReh.every((s) => s.source === "rehearsal" && Boolean(s.id)));

  // 6b. Lyrics stanzas fallback with unmatched, null audio_end_s, same-start, adjacent & nested overlap
  const sm32 = synthesizeFallbackSyncMap(36, 120, "4/4"); // 2.0s per measure
  const secsLyr = extractSections({
    xmlText: "<score-partwise><part id='P1'></part></score-partwise>",
    syncMap: sm32,
    totalMeasures: 36,
    lyricsData: {
      stanzas: [
        { id: "st_bad", label: "Unmatched", is_unmatched: true, audio_start_s: 0.0, audio_end_s: 4.0 },
        { id: "st_null_end", label: "PickupLine", audio_start_s: 4.0, audio_end_s: null },
        { id: "st_outer", label: "Outer", audio_start_s: 20.0, audio_end_s: 60.0 },
        { id: "st_inner", label: "Inner", audio_start_s: 30.0, audio_end_s: 40.0 },
        { id: "st_4", label: "S4", audio_start_s: 40.0, audio_end_s: 50.0 },
        { id: "st_5", label: "S5", audio_start_s: 48.0, audio_end_s: 56.0 },
      ],
    },
  });
  assert.ok(secsLyr.every((s) => s.label !== "Unmatched" && s.source === "lyrics" && Boolean(s.id)));
  for (let i = 1; i < secsLyr.length; i++) {
    assert.ok(
      secsLyr[i].startMeasure >= secsLyr[i - 1].startMeasure,
      `Sections must be ordered by startMeasure: ${JSON.stringify(secsLyr)}`
    );
    assert.ok(
      secsLyr[i - 1].endMeasure < secsLyr[i].startMeasure,
      `Overlapping sections detected: ${JSON.stringify(secsLyr[i - 1])} vs ${JSON.stringify(secsLyr[i])}`
    );
  }

  // 6c. Missing audio_start_s + lyricsGridMatches=false -> 8-bar fallback
  const secsBars = extractSections({
    xmlText: "<score-partwise><part id='P1'></part></score-partwise>",
    totalMeasures: 20,
    lyricsGridMatches: false,
    lyricsData: { stanzas: [{ id: "st_no_audio", label: "NoAudio", measure_start: 2, measure_end: 5 }] },
  });
  assert.strictEqual(secsBars.length, 3);
  assert.deepStrictEqual(secsBars.map((s) => s.label), ["m.1", "m.9", "m.17"]);
  assert.ok(secsBars.every((s) => s.source === "bars"));
}

// 7. hitTestMeasureBoxes
{
  const boxes = [
    { measureIndex: 0, systemIndex: 0, x: 10, y: 10, width: 100, height: 60 },
    { measureIndex: 1, systemIndex: 0, x: 120, y: 10, width: 100, height: 60 },
    { measureIndex: 2, systemIndex: 1, x: 10, y: 160, width: 100, height: 60 },
  ];
  assert.strictEqual(hitTestMeasureBoxes(boxes, 50, 40, 8), 0); // pickup index 0
  assert.strictEqual(hitTestMeasureBoxes(boxes, 50, 110, 8), -1); // cross-system gap
  assert.strictEqual(hitTestMeasureBoxes(boxes, 11, 82, 8), -1); // 12px away > fine 8px
  assert.strictEqual(hitTestMeasureBoxes(boxes, 11, 82, 14), 0); // 12px away <= coarse 14px
}

// 8. createAbLoopState
{
  const ab = createAbLoopState();
  const sm = synthesizeFallbackSyncMap(10, 120, "4/4"); // 2.0s/measure: m0=0..2, m1=2..4, m2=4..6, m3=6..8
  assert.strictEqual(ab.getState().enabled, false);

  ab.beginPickA();
  assert.strictEqual(ab.getState().pickMode, "pickA");
  ab.applyMeasurePick(5);
  assert.strictEqual(ab.getState().startMeasure, 5);
  assert.strictEqual(ab.getState().pickMode, "pickB");
  assert.strictEqual(ab.getState().enabled, false); // single point must NOT enable

  // B < A auto-swaps and enables
  ab.applyMeasurePick(2);
  assert.strictEqual(ab.getState().startMeasure, 2);
  assert.strictEqual(ab.getState().endMeasure, 5);
  assert.strictEqual(ab.getState().enabled, true);
  assert.strictEqual(ab.getState().pickMode, "none");

  // setPointFromMeasure also auto-swaps
  ab.setPointFromMeasure("A", 7);
  assert.strictEqual(ab.getState().startMeasure, 5);
  assert.strictEqual(ab.getState().endMeasure, 7);

  // shouldWrap checks (m5..m7 => 10.0s .. 16.0s)
  assert.strictEqual(ab.shouldWrap({ currentSec: 9.0, syncMap: sm, mode: "piano", path: "piano_wa", speed: 1.0 }).wrap, false); // before startSec - 0.25
  assert.strictEqual(ab.shouldWrap({ currentSec: 16.2, syncMap: sm, mode: "piano", path: "piano_wa", speed: 1.0 }).wrap, true); // past endSec
  assert.strictEqual(ab.shouldWrap({ currentSec: NaN, syncMap: sm, mode: "piano", path: "piano_wa", speed: 1.0 }).wrap, false);
  assert.strictEqual(ab.shouldWrap({ currentSec: null, syncMap: sm, mode: "piano", path: "piano_wa", speed: 1.0 }).wrap, false);
  assert.strictEqual(ab.shouldWrap({ currentSec: 15.98, syncMap: sm, mode: "piano", path: "piano_wa", speed: 1.0 }).wrap, true); // within 0.03s
  assert.strictEqual(ab.shouldWrap({ currentSec: 15.95, syncMap: sm, mode: "piano", path: "piano_wa", speed: 1.0 }).wrap, false); // outside 0.03s
  assert.strictEqual(ab.shouldWrap({ currentSec: 15.95, syncMap: sm, mode: "piano", path: "piano_html", speed: 1.0 }).wrap, true); // within 0.08s
  assert.strictEqual(ab.shouldWrap({ currentSec: 15.95, syncMap: sm, mode: "compare", path: "stems_media", speed: 1.0 }).wrap, true); // within 0.08s
  assert.strictEqual(ab.shouldWrap({ currentSec: 15.99, syncMap: sm, mode: "compare", path: "compare_html", speed: 1.0 }).wrap, false);

  // midi_wait uses leadWallSec=0.03 at both 1.0x and 0.6x (sourceLead = max(0.015, 0.03 * 0.6) = 0.018)
  assert.strictEqual(ab.shouldWrap({ currentSec: 15.975, syncMap: sm, mode: "piano", path: "midi_wait", speed: 1.0 }).wrap, true);
  assert.strictEqual(ab.shouldWrap({ currentSec: 15.95, syncMap: sm, mode: "piano", path: "midi_wait", speed: 1.0 }).wrap, false);
  assert.strictEqual(ab.shouldWrap({ currentSec: 15.985, syncMap: sm, mode: "piano", path: "midi_wait", speed: 0.6 }).wrap, true);
  assert.strictEqual(ab.shouldWrap({ currentSec: 15.975, syncMap: sm, mode: "piano", path: "midi_wait", speed: 0.6 }).wrap, false);

  // wrapInProgress suppresses wrap
  ab.setWrapInProgress(true);
  assert.strictEqual(ab.shouldWrap({ currentSec: 15.99, syncMap: sm, mode: "piano", path: "piano_wa", speed: 1.0 }).wrap, false);
  ab.setWrapInProgress(false);

  // endSec <= startSec returns false
  const badSm = { bpm: 120, measures: [{ index: 0, score_start_wn: 1, score_end_wn: 1, audio_start_s: 2, audio_end_s: 2 }] };
  ab.setRange(0, 0, true);
  assert.strictEqual(ab.shouldWrap({ currentSec: 2, syncMap: badSm, mode: "compare", path: "stems_wa", speed: 1.0 }).wrap, false);
}

// 9. CountInScheduler async race-condition & cancellation tests (Task 2)
(async () => {
  const { createCountInScheduler } = require(path.join(__dirname, "../../pianosheet/ui_static/practice_tools.js"));
  assert.strictEqual(typeof createCountInScheduler, "function", "createCountInScheduler must be exported");

  function makeFakeAudioCtx({ state = "running", resumeDelayMs = 10, hangResume = false } = {}) {
    const oscillators = [];
    let resumeCalls = 0;
    const ctx = {
      state,
      currentTime: 10.0,
      destination: {},
      resume() {
        resumeCalls += 1;
        if (hangResume) return new Promise(() => {});
        return new Promise((resolve) => {
          setTimeout(() => {
            ctx.state = "running";
            resolve();
          }, resumeDelayMs);
        });
      },
      createOscillator() {
        const osc = {
          type: "sine",
          frequency: { value: 0 },
          connected: false,
          startedAt: null,
          scheduledStopAt: null,
          stoppedImmediately: false,
          disconnected: false,
          connect() { osc.connected = true; },
          disconnect() { osc.disconnected = true; },
          start(t) { osc.startedAt = t; },
          stop(t) {
            if (t === undefined) osc.stoppedImmediately = true;
            else osc.scheduledStopAt = t;
          },
        };
        oscillators.push(osc);
        return osc;
      },
      createGain() {
        return {
          gain: {
            value: 0,
            setValueAtTime() {},
            exponentialRampToValueAtTime() {},
          },
          connect() {},
          disconnect() {},
        };
      },
      _oscillators: oscillators,
      _getResumeCalls: () => resumeCalls,
    };
    return ctx;
  }

  // 9a. Fast resume (10ms) -> WebAudio mode, accent frequencies (1000/860/720), exact onDone(audioStartCtxTime)
  {
    const ctx = makeFakeAudioCtx({ state: "suspended", resumeDelayMs: 10 });
    const sched = createCountInScheduler(() => ctx);
    const ticks = [];
    let doneCount = 0;
    let doneTime = null;

    await new Promise((resolve) => {
      sched.start({
        beats: 6,
        beatDurationSec: 0.05,
        accentBeats: [1, 4],
        onTick: (beat, total, info) => ticks.push({ beat, total, degraded: Boolean(info && info.degraded) }),
        onDone: (startAtCtxTime, info) => {
          doneCount += 1;
          doneTime = startAtCtxTime;
          assert.strictEqual(Boolean(info && info.degraded), false, "Fast resume must NOT degrade");
          resolve();
        },
      });
    });

    assert.strictEqual(doneCount, 1);
    assert.strictEqual(ctx._oscillators.length, 6, "Expected 6 oscillators for 6/8");
    assert.strictEqual(ctx._oscillators[0].frequency.value, 1000); // beat 1 strong
    assert.strictEqual(ctx._oscillators[1].frequency.value, 720);  // beat 2 weak
    assert.strictEqual(ctx._oscillators[3].frequency.value, 860);  // beat 4 secondary accent
    const expectedDone = ctx._oscillators[0].startedAt + 6 * 0.05;
    assert.ok(Math.abs(doneTime - expectedDone) < 1e-6, `Expected doneTime=${expectedDone}, got ${doneTime}`);
    assert.ok(ticks.every((t) => !t.degraded));
  }

  // 9b. Slow resume (>120ms, resolves at 160ms) -> single-commit visual fallback, no double onDone
  {
    const ctx = makeFakeAudioCtx({ state: "suspended", resumeDelayMs: 160 });
    const sched = createCountInScheduler(() => ctx);
    const ticks = [];
    let doneCount = 0;

    await new Promise((resolve) => {
      sched.start({
        beats: 2,
        beatDurationSec: 0.04,
        accentBeats: [1],
        onTick: (beat, total, info) => ticks.push({ beat, total, degraded: Boolean(info && info.degraded) }),
        onDone: (_t, info) => {
          doneCount += 1;
          assert.strictEqual(Boolean(info && info.degraded), true, "Slow resume must degrade cleanly");
          setTimeout(resolve, 120); // Wait past late resume() resolution
        },
      });
    });

    assert.strictEqual(doneCount, 1, "Late resume must NOT double-trigger onDone");
    assert.strictEqual(ctx._oscillators.length, 0, "Degraded visual mode must NOT schedule WebAudio oscillators");
    assert.ok(ticks.length >= 2 && ticks.every((t) => t.degraded));
  }

  // 9c. Cancel mid-countdown after oscillators scheduled -> stop() called on every oscillator, onDone never called
  {
    const ctx = makeFakeAudioCtx({ state: "running" });
    const sched = createCountInScheduler(() => ctx);
    let cancelCalls = 0;
    let doneCalls = 0;

    sched.start({
      beats: 4,
      beatDurationSec: 0.2,
      accentBeats: [1],
      onTick: () => {},
      onDone: () => { doneCalls += 1; },
      onCancel: () => { cancelCalls += 1; },
    });

    assert.strictEqual(sched.isActive(), true);
    assert.strictEqual(ctx._oscillators.length, 4);
    sched.cancel();
    assert.strictEqual(sched.isActive(), false);
    assert.strictEqual(cancelCalls, 1);
    assert.ok(ctx._oscillators.every((o) => o.stoppedImmediately === true), "All scheduled oscillators must be stopped immediately");
    await new Promise((r) => setTimeout(r, 900));
    assert.strictEqual(doneCalls, 0, "onDone must never fire after cancel()");
  }

  // 9d. Back-to-back start() -> first cancelled via gen, only second completes onDone
  {
    const ctx = makeFakeAudioCtx({ state: "running" });
    const sched = createCountInScheduler(() => ctx);
    let doneCalls = 0;
    let firstCancelled = 0;

    sched.start({
      beats: 4,
      beatDurationSec: 0.15,
      accentBeats: [1],
      onTick: () => {},
      onDone: () => { doneCalls += 1; },
      onCancel: () => { firstCancelled += 1; },
    });
    const firstOscs = ctx._oscillators.slice();

    await new Promise((resolve) => {
      sched.start({
        beats: 2,
        beatDurationSec: 0.04,
        accentBeats: [1],
        onTick: () => {},
        onDone: () => {
          doneCalls += 1;
          setTimeout(resolve, 200);
        },
      });
    });

    assert.strictEqual(firstCancelled, 1, "First schedule must be cancelled by second start()");
    assert.ok(firstOscs.every((o) => o.stoppedImmediately === true), "First oscillators must be stopped");
    assert.strictEqual(doneCalls, 1, "Only the second schedule should call onDone");
  }

  console.log("test_practice_tools.js: ALL ASSERTIONS PASSED");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
