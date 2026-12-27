"use strict";

const assert = require("assert");
const fs = require("fs");
const path = require("path");

const MIDI_PATH = path.resolve(__dirname, "../../pianosheet/ui_static/midi_practice.js");
const MidiPractice = require(MIDI_PATH);

function approx(actual, expected, eps, label) {
  assert(
    Math.abs(actual - expected) <= eps,
    `${label || "approx"}: expected ${expected} (±${eps}), got ${actual}`
  );
}

// 1. Source hygiene: zero "/static/" literal
const srcText = fs.readFileSync(MIDI_PATH, "utf8");
assert.strictEqual(srcText.includes("/static/"), false, "midi_practice.js must contain zero '/static/' literals");

// 2. parseMidiMessage
assert.deepStrictEqual(MidiPractice.parseMidiMessage(new Uint8Array([0x90, 60, 80])), {
  type: "noteOn",
  midi: 60,
  velocity: 80,
  channel: 0,
});
assert.deepStrictEqual(MidiPractice.parseMidiMessage([0x92, 64, 0]), {
  type: "noteOff",
  midi: 64,
  velocity: 0,
  channel: 2,
});
assert.deepStrictEqual(MidiPractice.parseMidiMessage([0x80, 60, 64]), {
  type: "noteOff",
  midi: 60,
  velocity: 64,
  channel: 0,
});
assert.deepStrictEqual(MidiPractice.parseMidiMessage([0xb0, 64, 127]), {
  type: "sustain",
  down: true,
  value: 127,
  channel: 0,
});
assert.deepStrictEqual(MidiPractice.parseMidiMessage([0xb0, 64, 0]), {
  type: "sustain",
  down: false,
  value: 0,
  channel: 0,
});
assert.strictEqual(MidiPractice.parseMidiMessage([0xfe]), null, "Active Sensing ignored");
assert.strictEqual(MidiPractice.parseMidiMessage([0xf8]), null, "Timing Clock ignored");
assert.strictEqual(MidiPractice.parseMidiMessage([0xf0, 0x7e, 0xf7]), null, "SysEx ignored");
assert.strictEqual(MidiPractice.parseMidiMessage([0x90, 20, 80]), null, "Below MIDI 21 ignored");
assert.strictEqual(MidiPractice.parseMidiMessage([0x90, 109, 80]), null, "Above MIDI 108 ignored");
assert.deepStrictEqual(MidiPractice.parseMidiMessage([0x90, 21, 50]).midi, 21);
assert.deepStrictEqual(MidiPractice.parseMidiMessage([0x90, 108, 50]).midi, 108);

// 3. pickPreferredMidiInput
const mockInputs = [
  { id: "d1", name: "USB Audio Interface", state: "connected" },
  { id: "d2", name: "CASIO GP-310", state: "connected" },
  { id: "d3", name: "Saved Synth", state: "disconnected" },
  { id: "d4", name: "Roland FP-30", state: "connected" },
];
assert.strictEqual(MidiPractice.pickPreferredMidiInput(mockInputs, "Roland FP-30"), "d4");
assert.strictEqual(MidiPractice.pickPreferredMidiInput(mockInputs, "Saved Synth"), "d2");
assert.strictEqual(MidiPractice.pickPreferredMidiInput(mockInputs, null), "d2");
assert.strictEqual(
  MidiPractice.pickPreferredMidiInput([{ id: "x", name: "Generic", state: "connected" }], null),
  "x"
);
assert.strictEqual(
  MidiPractice.pickPreferredMidiInput([{ id: "x", name: "CASIO GP-310", state: "disconnected" }], null),
  null
);

// 4. resolveHandRoles & buildPracticeSteps
assert.deepStrictEqual(MidiPractice.resolveHandRoles("both", true), {
  userHands: ["LH", "RH"],
  accompHands: [],
});
assert.deepStrictEqual(MidiPractice.resolveHandRoles("lh", true), {
  userHands: ["RH"],
  accompHands: ["LH"],
});
assert.deepStrictEqual(MidiPractice.resolveHandRoles("rh", true), {
  userHands: ["LH"],
  accompHands: ["RH"],
});
assert.deepStrictEqual(MidiPractice.resolveHandRoles("lh", false), {
  userHands: ["LH", "RH"],
  accompHands: [],
});

// At 120 BPM, 1 wn = 2.0 sec -> 0.01 wn = 0.02 sec <= 25ms chord tolerance
const scoreNotes = [
  { midi: 48, wnStart: 0.0, wnEnd: 0.25, hand: "LH" }, // 0.0s
  { midi: 60, wnStart: 0.0, wnEnd: 0.25, hand: "RH" }, // 0.0s
  { midi: 64, wnStart: 0.005, wnEnd: 0.25, hand: "RH" }, // 0.01s -> same chord
  { midi: 55, wnStart: 0.25, wnEnd: 0.5, hand: "LH" }, // 0.5s (LH-only)
  { midi: 52, wnStart: 0.375, wnEnd: 0.5, hand: "LH" }, // 0.75s (LH-only)
  { midi: 67, wnStart: 0.5, wnEnd: 0.75, hand: "RH" }, // 1.0s
  { midi: 67, wnStart: 0.75, wnEnd: 1.0, hand: "RH" }, // 1.5s (repeated pitch)
];

const stepsBoth = MidiPractice.buildPracticeSteps(scoreNotes, 120, {
  handPracticeMode: "both",
  canSplitHands: true,
});
assert.strictEqual(stepsBoth.length, 5);
assert.deepStrictEqual(stepsBoth[0].userMidis, [48, 60, 64]);
assert.strictEqual(stepsBoth[0].accompNotes.length, 0);

const stepsLh = MidiPractice.buildPracticeSteps(scoreNotes, 120, {
  handPracticeMode: "lh",
  canSplitHands: true,
});
assert.strictEqual(stepsLh.length, 5);
assert.deepStrictEqual(stepsLh[0].userMidis, [60, 64]);
assert.deepStrictEqual(stepsLh[0].accompNotes.map((n) => n.midi), [48]);
assert.deepStrictEqual(stepsLh[1].userMidis, []);
assert.deepStrictEqual(stepsLh[1].accompNotes.map((n) => n.midi), [55]);
assert.deepStrictEqual(stepsLh[2].userMidis, []);
assert.deepStrictEqual(stepsLh[2].accompNotes.map((n) => n.midi), [52]);
assert.deepStrictEqual(stepsLh[3].userMidis, [67]);
assert.deepStrictEqual(stepsLh[4].userMidis, [67]);

// 5. createWaitEngine: multi-frame advance, waiting, partial_hit, wrong, step_complete, 0.6x early window, multi-step accomp, skip, A-B, seek, ended
{
  const engine = MidiPractice.createWaitEngine({ steps: stepsLh, durationSec: 2.2 });
  assert.strictEqual(engine.getCurrentTime(), 0);

  // Advance hits step 0 at t=0.0 -> waiting for [60, 64]
  let adv = engine.advance(0.016, { rate: 1.0 });
  assert.strictEqual(adv.waiting, true);
  assert.deepStrictEqual(adv.waitingMidis, [60, 64]);
  assert.strictEqual(engine.getCurrentTime(), 0);

  // Partial chord hit: press 60
  let r = engine.handleNoteOn(60, { rate: 1.0 });
  assert.strictEqual(r.status, "partial_hit");
  assert.deepStrictEqual(r.remainingMidis, [64]);
  assert.strictEqual(engine.getState().waiting, true);

  // Wrong key while waiting: press 62
  r = engine.handleNoteOn(62, { rate: 1.0 });
  assert.strictEqual(r.status, "wrong");
  assert.deepStrictEqual(r.remainingMidis, [64]);
  assert.strictEqual(engine.getState().wrongCount, 1);
  assert.strictEqual(engine.getState().waiting, true);

  // Complete chord: press 64 -> step_complete + LH accomp [48]
  r = engine.handleNoteOn(64, { rate: 1.0 });
  assert.strictEqual(r.status, "step_complete");
  assert.deepStrictEqual(r.remainingMidis, []);
  assert.deepStrictEqual(r.triggerAccomp.map((n) => n.midi), [48]);
  assert.strictEqual(r.acompAnchorSec, 0);
  assert.strictEqual(engine.getState().waiting, false);
  assert.strictEqual(engine.getState().completedSteps, 1);

  // Advance across BOTH LH-only steps (0.5s & 0.75s) in one step (e.g. 0.0 -> 0.85)
  adv = engine.advance(0.85, { rate: 1.0 });
  assert.strictEqual(adv.waiting, false);
  approx(adv.currentSec, 0.85, 1e-6);
  approx(engine.getCurrentTime(), 0.85, 1e-6);
  assert.deepStrictEqual(adv.triggerAccomp.map((n) => n.midi), [55, 52]);
  assert.strictEqual(adv.triggerAccomp[0].wnStart, 0.25);
  assert.strictEqual(adv.triggerAccomp[1].wnStart, 0.375);
  approx(adv.acompAnchorSec, 0.0, 1e-6);

  // Early window at 0.6x: step 3 is at 1.0s. earlyScoreSec = 0.15 * 0.6 = 0.09s.
  // At 0.85s, diff = 0.15 > 0.09 -> neutral!
  r = engine.handleNoteOn(67, { rate: 0.6 });
  assert.strictEqual(r.status, "neutral");
  assert.strictEqual(engine.getState().wrongCount, 1);

  // Advance to 0.92s (diff = 0.08 <= 0.09) -> early hit latched!
  adv = engine.advance(0.07 / 0.6, { rate: 0.6 });
  approx(engine.getCurrentTime(), 0.92, 1e-4);
  r = engine.handleNoteOn(67, { rate: 0.6 });
  assert.strictEqual(r.status, "hit");
  assert.deepStrictEqual(r.remainingMidis, []);

  // Advance past 1.0s -> auto-passes step 3 because already matchedInStep, does NOT wait until step 4 (1.5s)
  adv = engine.advance(0.2, { rate: 1.0 });
  assert.strictEqual(adv.waiting, false);
  approx(engine.getCurrentTime(), 1.12, 1e-4);
  assert.strictEqual(engine.getState().completedSteps, 2);

  // Repeated pitch step 4 at 1.5s requires a fresh noteOn (must pause at 1.5s)
  adv = engine.advance(0.5, { rate: 1.0 });
  assert.strictEqual(adv.waiting, true);
  approx(engine.getCurrentTime(), 1.5, 1e-6);
  assert.deepStrictEqual(adv.waitingMidis, [67]);

  // skipCurrentStep()
  const sk = engine.skipCurrentStep();
  assert.strictEqual(sk.skipped, true);
  assert.strictEqual(engine.getState().skippedCount, 1);
  assert.strictEqual(engine.getState().waiting, false);

  // Multi-frame advance to durationSec=2.2 -> ended: true
  for (let i = 0; i < 6; i++) {
    adv = engine.advance(0.1, { rate: 1.0 });
    assert.strictEqual(adv.ended, false);
  }
  adv = engine.advance(0.2, { rate: 1.0 });
  assert.strictEqual(adv.ended, true);
  approx(engine.getCurrentTime(), 2.2, 1e-6);

  // seekToSec & A-B reachedAbEnd
  engine.seekToSec(1.1);
  approx(engine.getCurrentTime(), 1.1, 1e-6);
  assert.strictEqual(engine.getState().stepIdx, 4);
  adv = engine.advance(0.5, { rate: 1.0, abEndSec: 1.4 });
  assert.strictEqual(adv.reachedAbEnd, true);
  approx(engine.getCurrentTime(), 1.4, 1e-6);
}

// 6. createFollowEvaluator: 1.0x & 0.6x tolerance, chronological repeated pitch, consumed anti-double-penalize, neutral exclusions, reset(15.0)
{
  const followNotes = [
    { midi: 60, wnStart: 0.5, wnEnd: 0.75, hand: "RH" }, // 1.00s
    { midi: 60, wnStart: 0.575, wnEnd: 0.75, hand: "RH" }, // 1.15s (repeated C4, 0.15s apart)
    { midi: 48, wnStart: 0.5, wnEnd: 0.75, hand: "LH" }, // 1.00s (accomp in lh mode)
    { midi: 64, wnStart: 1.5, wnEnd: 1.75, hand: "RH" }, // 3.00s
    { midi: 67, wnStart: 2.5, wnEnd: 2.75, hand: "RH" }, // 5.00s
  ];
  const ev = MidiPractice.createFollowEvaluator({
    notes: followNotes,
    bpm: 120,
    handPracticeMode: "lh",
    canSplitHands: true,
  });

  // Pre-first neutral
  assert.strictEqual(ev.handleNoteOn(62, 0.2, 1.0).status, "neutral");
  // Accomp hand neutral (MIDI 48 at 1.00s)
  assert.strictEqual(ev.handleNoteOn(48, 1.0, 1.0).status, "neutral");

  // Chronological repeated-pitch matching: press C4 at 1.10s -> must hit 1.00s first, NOT steal 1.15s
  let r1 = ev.handleNoteOn(60, 1.1, 1.0);
  assert.strictEqual(r1.status, "hit");
  assert.strictEqual(r1.deltaMs, 100); // 1.10 - 1.00 = +100ms
  let r2 = ev.handleNoteOn(60, 1.2, 1.0);
  assert.strictEqual(r2.status, "hit");
  assert.strictEqual(r2.deltaMs, 50); // 1.20 - 1.15 = +50ms
  assert.strictEqual(ev.getStats().hits, 2);
  assert.strictEqual(ev.getStats().missed, 0);
  assert.strictEqual(ev.getStats().wrong, 0);

  // 0.6x tolerance window: tolWallSec = 0.22, tolScoreSec = 0.22 * 0.6 = 0.132s
  // Note at 3.00s: press at 3.00 - 0.15 = 2.85s (diff 0.15 > 0.132, <= 0.132 * 2.2 = 0.2904) -> wrong + consumed!
  let rLate = ev.handleNoteOn(64, 2.85, 0.6);
  assert.strictEqual(rLate.status, "wrong");
  // Advance past 3.00s -> consumed note must NOT be double-counted as miss!
  ev.advance(4.0, 0.6);
  assert.strictEqual(ev.getStats().wrong, 1);
  assert.strictEqual(ev.getStats().missed, 0);

  // 0.6x boundary hit: note at 5.00s, press at 5.12s (diff 0.12 <= 0.132) -> hit
  let rSlowHit = ev.handleNoteOn(67, 5.12, 0.6);
  assert.strictEqual(rSlowHit.status, "hit");

  // Post-last neutral
  assert.strictEqual(ev.handleNoteOn(72, 6.0, 1.0).status, "neutral");
  assert.strictEqual(ev.getStats().hits, 3);
  assert.strictEqual(ev.getStats().wrong, 1);
  assert.strictEqual(ev.getStats().missed, 0);
  assert.strictEqual(ev.getStats().accuracyPct, 75);
}

// 6b. Mid-song hand-switch reset(15.0) test with explicit note positions
{
  const longNotes = [
    { midi: 60, wnStart: 0.5, wnEnd: 0.75, hand: "RH" }, // 1.0s
    { midi: 62, wnStart: 2.5, wnEnd: 2.75, hand: "RH" }, // 5.0s
    { midi: 64, wnStart: 5.0, wnEnd: 5.25, hand: "RH" }, // 10.0s
    { midi: 65, wnStart: 7.25, wnEnd: 7.5, hand: "RH" }, // 14.5s
    { midi: 67, wnStart: 8.0, wnEnd: 8.25, hand: "RH" }, // 16.0s
  ];
  const ev = MidiPractice.createFollowEvaluator({
    notes: longNotes,
    bpm: 120,
    handPracticeMode: "lh",
    canSplitHands: true,
  });
  ev.reset(15.0);
  ev.advance(15.2, 1.0);
  assert.strictEqual(ev.getStats().missed, 0, "notes before 15.0s must be skipped, not missed");
  const hitFuture = ev.handleNoteOn(67, 16.0, 1.0);
  assert.strictEqual(hitFuture.status, "hit", "future note at 16.0s must remain pending and matchable");
  assert.strictEqual(ev.getStats().hits, 1);
  assert.strictEqual(ev.getStats().missed, 0);
  assert.strictEqual(ev.getTargets().length, 5);
}

// 7. createMidiManager: connect, noteOn/Off/vel=0, CC64 non-latching, blur, disconnect/reconnect, permission denied
async function runManagerTests() {
  const input1 = {
    id: "gp310",
    name: "CASIO GP-310",
    state: "connected",
    onmidimessage: null,
  };
  const inputsMap = new Map([[input1.id, input1]]);
  const mockAccess = {
    inputs: inputsMap,
    onstatechange: null,
  };

  let fakeNow = 1000;
  const events = [];
  const store = {};
  const mockStorage = {
    getItem: (k) => (Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null),
    setItem: (k, v) => { store[k] = String(v); },
  };

  const mgr = MidiPractice.createMidiManager({
    requestMIDIAccessFn: async () => mockAccess,
    storage: mockStorage,
    nowFn: () => fakeNow,
    onNoteOn: (ev) => events.push(["on", ev.midi]),
    onNoteOff: (ev) => events.push(["off", ev.midi]),
  });

  assert.strictEqual(mgr.isSupported(), true);
  const conn = await mgr.connect();
  assert.strictEqual(conn.ok, true);
  assert.strictEqual(mgr.getSelectedDeviceId(), "gp310");

  // NoteOn + CC64 down + NoteOff -> sustainDown true, pressedMidis does NOT keep 60 latched
  input1.onmidimessage({ data: new Uint8Array([0xb0, 64, 127]) });
  input1.onmidimessage({ data: new Uint8Array([0x90, 60, 90]) });
  assert.strictEqual(mgr.getState().sustainDown, true);
  assert.strictEqual(mgr.getState().pressedMidis.has(60), true);

  input1.onmidimessage({ data: new Uint8Array([0x90, 60, 0]) }); // vel=0 -> noteOff
  assert.strictEqual(mgr.getState().sustainDown, true);
  assert.strictEqual(mgr.getState().pressedMidis.has(60), false, "CC64 must NOT keep pressedMidis latched");

  // Hold key + flash -> window.blur clears all
  input1.onmidimessage({ data: new Uint8Array([0x90, 64, 80]) });
  mgr.setFlash(64, "hit");
  assert.strictEqual(mgr.getState().pressedMidis.has(64), true);
  assert.strictEqual(mgr.getState().flashes.has(64), true);
  mgr.handleWindowBlur();
  assert.strictEqual(mgr.getState().pressedMidis.size, 0);
  assert.strictEqual(mgr.getState().flashes.size, 0);
  assert.strictEqual(mgr.getState().sustainDown, false);

  // Hot-plug disconnect clears overlay & reconnect rebinds GP-310
  input1.onmidimessage({ data: new Uint8Array([0x90, 67, 80]) });
  input1.state = "disconnected";
  mockAccess.onstatechange({ port: input1 });
  assert.strictEqual(mgr.getState().pressedMidis.size, 0);
  assert.strictEqual(mgr.getSelectedDeviceId(), null);

  input1.state = "connected";
  mockAccess.onstatechange({ port: input1 });
  assert.strictEqual(mgr.getSelectedDeviceId(), "gp310");
  input1.onmidimessage({ data: new Uint8Array([0x90, 72, 85]) });
  assert.strictEqual(events[events.length - 1][1], 72);

  // Permission denied
  const deniedMgr = MidiPractice.createMidiManager({
    requestMIDIAccessFn: async () => {
      const e = new Error("Permission denied");
      e.name = "SecurityError";
      throw e;
    },
    storage: mockStorage,
  });
  const deniedRes = await deniedMgr.connect();
  assert.strictEqual(deniedRes.ok, false);
  assert.strictEqual(deniedRes.reason, "denied");

  console.log("ALL MIDI PRACTICE ASSERTIONS PASSED");
}

runManagerTests().catch((err) => {
  console.error(err);
  process.exit(1);
});
