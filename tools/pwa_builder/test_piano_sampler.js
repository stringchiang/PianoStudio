"use strict";

const assert = require("assert");
const fs = require("fs");
const path = require("path");

const SAMPLER_PATH = path.resolve(__dirname, "../../pianosheet/ui_static/piano_sampler.js");
const MANIFEST_PATH = path.resolve(__dirname, "../../pianosheet/ui_static/samples/piano/manifest.json");
const BANK_PATH = path.resolve(__dirname, "../../pianosheet/ui_static/samples/piano/piano_bank.bin");

const PianoSampler = require(SAMPLER_PATH);

function approx(actual, expected, eps, label) {
  assert(
    Math.abs(actual - expected) <= eps,
    `${label || "approx"}: expected ${expected} (±${eps}), got ${actual}`
  );
}

// 1. Source hygiene: zero "/static/" literal anywhere in piano_sampler.js
const srcText = fs.readFileSync(SAMPLER_PATH, "utf8");
assert.strictEqual(srcText.includes("/static/"), false, "piano_sampler.js must contain zero '/static/' literals");

// 2. selectNearestSample across all 88 piano keys (MIDI 21..108) with 30 anchors
const anchors = [];
for (let m = 21; m <= 108; m += 3) anchors.push(m);
assert.strictEqual(anchors.length, 30);

for (let midi = 21; midi <= 108; midi++) {
  const picked = PianoSampler.selectNearestSample(midi, anchors);
  assert(
    Math.abs(midi - picked.anchorMidi) <= 1,
    `MIDI ${midi} should be <= 1 semitone from nearest anchor, got ${picked.anchorMidi}`
  );
  const expectedRate = Math.pow(2, (midi - picked.anchorMidi) / 12);
  approx(picked.playbackRate, expectedRate, 1e-9, `playbackRate for MIDI ${midi}`);
}
// Exact anchor -> playbackRate === 1.0
assert.strictEqual(PianoSampler.selectNearestSample(60, anchors).anchorMidi, 60);
assert.strictEqual(PianoSampler.selectNearestSample(60, anchors).playbackRate, 1.0);
// Tie-break prefers higher anchor
assert.strictEqual(PianoSampler.selectNearestSample(61, [60, 62]).anchorMidi, 62);

// 3. filterNotesByHandMode
const sampleNotes = [
  { midi: 48, wnStart: 0.0, wnEnd: 0.25, hand: "LH" },
  { midi: 60, wnStart: 0.0, wnEnd: 0.25, hand: "RH" },
  { midi: 55, wnStart: 0.25, wnEnd: 0.5, hand: "LH" },
  { midi: 64, wnStart: 0.25, wnEnd: 0.5, hand: "RH" },
];
assert.strictEqual(PianoSampler.filterNotesByHandMode(sampleNotes, "both").length, 4);
assert.deepStrictEqual(
  PianoSampler.filterNotesByHandMode(sampleNotes, "lh").map((n) => n.midi),
  [48, 55]
);
assert.deepStrictEqual(
  PianoSampler.filterNotesByHandMode(sampleNotes, "rh").map((n) => n.midi),
  [60, 64]
);

// 4. wnToPianoSec inverse of timeToWholeNotes(t, "piano")
approx(PianoSampler.wnToPianoSec(1.0, 120), 2.0, 1e-9, "wnToPianoSec(1, 120)");
approx(PianoSampler.wnToPianoSec(0.5, 96), 1.25, 1e-9, "wnToPianoSec(0.5, 96)");
const testBpm = 108;
const testSec = 3.75;
const testWn = testSec * (testBpm / 240);
approx(PianoSampler.wnToPianoSec(testWn, testBpm), testSec, 1e-9, "inverse wn <-> sec");

// 5. collectNotesInWindow
const denseNotes = [
  { midi: 60, wnStart: 0.0, wnEnd: 0.25, hand: "RH" }, // 0.0s .. 0.5s at 120 BPM
  { midi: 64, wnStart: 0.25, wnEnd: 0.5, hand: "RH" }, // 0.5s .. 1.0s
  { midi: 67, wnStart: 0.5, wnEnd: 0.75, hand: "RH" }, // 1.0s .. 1.5s
  { midi: 72, wnStart: 1.0, wnEnd: 1.25, hand: "RH" }, // 2.0s .. 2.5s
];
const w1 = PianoSampler.collectNotesInWindow(denseNotes, 120, 0.0, 0.6, 0);
assert.deepStrictEqual(w1.due.map((d) => d.note.midi), [60, 64]);
assert.strictEqual(w1.nextIdx, 2);
const w2 = PianoSampler.collectNotesInWindow(denseNotes, 120, 0.6, 1.2, w1.nextIdx);
assert.deepStrictEqual(w2.due.map((d) => d.note.midi), [67]);
assert.strictEqual(w2.nextIdx, 3);
// Skipping notes before fromSec when starting at 0
const wSkip = PianoSampler.collectNotesInWindow(denseNotes, 120, 0.9, 1.2, 0);
assert.deepStrictEqual(wSkip.due.map((d) => d.note.midi), [67]);
assert.strictEqual(wSkip.nextIdx, 3);
// Empty array
const wEmpty = PianoSampler.collectNotesInWindow([], 120, 0, 1, 0);
assert.deepStrictEqual(wEmpty, { due: [], nextIdx: 0 });

// 6. resolveBankUrls (server /static/ and subpath PWA /pianostudio/)
const serverUrls = PianoSampler.resolveBankUrls("http://127.0.0.1:8765/static/piano_sampler.js");
assert.strictEqual(serverUrls.manifestUrl, "http://127.0.0.1:8765/static/samples/piano/manifest.json");
assert.strictEqual(serverUrls.bankUrl, "http://127.0.0.1:8765/static/samples/piano/piano_bank.bin");

const pwaUrls = PianoSampler.resolveBankUrls("https://example.github.io/pianostudio/piano_sampler.js");
assert.strictEqual(pwaUrls.manifestUrl, "https://example.github.io/pianostudio/samples/piano/manifest.json");
assert.strictEqual(pwaUrls.bankUrl, "https://example.github.io/pianostudio/samples/piano/piano_bank.bin");

// 7. Mock AudioContext runtime tests (ensureLoaded, start, setRate, MAX_VOICES, stop, Count-in clamp)
function createMockAudioCtx() {
  const scheduledSources = [];
  let decodeCalls = 0;
  const ctx = {
    currentTime: 10.0,
    state: "running",
    destination: { kind: "dest" },
    scheduledSources,
    getDecodeCalls: () => decodeCalls,
    async resume() {},
    async decodeAudioData(arrBuf) {
      decodeCalls += 1;
      return { duration: 2.5, byteLength: arrBuf.byteLength, sampleRate: 44100 };
    },
    createDynamicsCompressor() {
      return {
        threshold: { value: 0 },
        knee: { value: 0 },
        ratio: { value: 1 },
        attack: { value: 0 },
        release: { value: 0 },
        connect() {},
        disconnect() {},
      };
    },
    createGain() {
      return {
        gain: {
          value: 1,
          setValueAtTime(v) { this.value = v; },
          cancelScheduledValues() {},
          linearRampToValueAtTime(v) { this.value = v; },
        },
        connect() {},
        disconnect() {},
      };
    },
    createBufferSource() {
      const node = {
        buffer: null,
        playbackRate: { value: 1 },
        startedAt: null,
        stoppedAt: null,
        ended: false,
        onended: null,
        connect() {},
        disconnect() {},
        start(when) { this.startedAt = when; },
        stop(when) {
          this.stoppedAt = when;
          this.ended = true;
        },
      };
      scheduledSources.push(node);
      return node;
    },
  };
  return ctx;
}

async function runAsyncTests() {
  const realManifestJson = fs.readFileSync(MANIFEST_PATH, "utf8");
  const realBankBuf = fs.readFileSync(BANK_PATH);
  let fetchCalls = 0;

  const mockFetch = async (url) => {
    fetchCalls += 1;
    if (String(url).endsWith("manifest.json")) {
      return { ok: true, status: 200, json: async () => JSON.parse(realManifestJson) };
    }
    if (String(url).endsWith("piano_bank.bin")) {
      const ab = realBankBuf.buffer.slice(realBankBuf.byteOffset, realBankBuf.byteOffset + realBankBuf.byteLength);
      return { ok: true, status: 200, arrayBuffer: async () => ab };
    }
    return { ok: false, status: 404 };
  };

  const ctx = createMockAudioCtx();
  const player = PianoSampler.createSamplerPlayer({
    scriptBaseUrl: "https://example.github.io/pianostudio/piano_sampler.js",
    fetchFn: mockFetch,
    schedulerIntervalMs: 10,
  });

  // 7a. Concurrent ensureLoaded shares single fetch/decode
  await Promise.all([player.ensureLoaded(ctx), player.ensureLoaded(ctx)]);
  assert.strictEqual(player.isLoaded(), true);
  assert.strictEqual(fetchCalls, 2, "manifest + bank should only be fetched once");
  assert.strictEqual(ctx.getDecodeCalls(), 30, "all 30 anchor slices must decode");

  // 7b. Start with Count-in startAtCtxTime in future -> getCurrentTime clamps at offsetSec (no backward jump)
  const testPiece = [];
  for (let i = 0; i < 12; i++) {
    testPiece.push({ midi: 61, wnStart: i * 0.1, wnEnd: i * 0.1 + 0.08, hand: "RH" }); // every 0.2s at 120 BPM
    testPiece.push({ midi: 48, wnStart: i * 0.1, wnEnd: i * 0.1 + 0.08, hand: "LH" });
  }
  const futureT0 = ctx.currentTime + 1.0; // 11.0
  player.start(testPiece, {
    audioCtx: ctx,
    bpm: 120,
    offsetSec: 0.0,
    rate: 1.0,
    handMode: "rh",
    startAtCtxTime: futureT0,
    durationSec: 4.0,
  });
  assert.strictEqual(player.isPlaying(), true);
  assert.strictEqual(player.getRate(), 1.0);
  approx(player.getCurrentTime(), 0.0, 1e-6, "clamped before future startAtCtxTime");

  // 7c. Advance to futureT0 + 0.50s -> cur ≈ 0.50s, then setRate(0.75) and advance 0.80s -> cur ≈ 1.10s
  ctx.currentTime = futureT0 + 0.50;
  approx(player.getCurrentTime(), 0.50, 0.02, "cur at 1.0x after 0.50s");
  // Expected pitch rate for MIDI 61 (nearest anchor is 60 or 63 -> 60 -> +1 st)
  const expectedPitch61 = PianoSampler.selectNearestSample(61, anchors).playbackRate;

  const beforeRateCount = ctx.scheduledSources.length;
  player.setRate(0.75);
  assert.strictEqual(player.getRate(), 0.75);
  // Every previously scheduled voice must have been stopped when setRate re-anchored
  for (let i = 0; i < beforeRateCount; i++) {
    assert.strictEqual(ctx.scheduledSources[i].ended, true, `old voice[${i}] should be stopped on setRate`);
  }

  // Re-anchor t0 is ctx.currentTime + 0.025 (= 11.525)
  const reAnchorT0 = ctx.currentTime + 0.025;
  ctx.currentTime = reAnchorT0 + 0.80;
  approx(player.getCurrentTime(), 0.50 + 0.80 * 0.75, 0.03, "cur after 0.80s at 0.75x must be ~1.10s");

  // Trigger scheduler tick manually via short wait so new-rate notes get scheduled
  await new Promise((r) => setTimeout(r, 30));
  const afterRateSources = ctx.scheduledSources.slice(beforeRateCount);
  assert(afterRateSources.length >= 1, "Expected newly scheduled notes after setRate(0.75)");
  for (const s of afterRateSources) {
    approx(s.playbackRate.value, expectedPitch61, 1e-6, "sample pitch must stay constant at 0.75x speed");
  }

  // 7d. stop() clears all voices cleanly
  player.stop(false);
  assert.strictEqual(player.isPlaying(), false);
  assert.strictEqual(player.getActiveVoiceCount(), 0, "active voice count must be 0 after stop()");
  for (const s of ctx.scheduledSources) {
    assert.strictEqual(s.ended, true, "every scheduled source must be stopped after stop()");
  }

  // 7e. MAX_VOICES (48) voice cap on a massive simultaneous chord
  const hugeChord = [];
  for (let m = 21; m < 21 + 60; m++) {
    hugeChord.push({ midi: m, wnStart: 0.0, wnEnd: 1.0, hand: "RH" });
  }
  ctx.currentTime = 20.0;
  player.start(hugeChord, {
    audioCtx: ctx,
    bpm: 120,
    offsetSec: 0.0,
    rate: 1.0,
    handMode: "rh",
    durationSec: 3.0,
  });
  await new Promise((r) => setTimeout(r, 30));
  assert(player.getActiveVoiceCount() <= 48, `Expected <= 48 active voices, got ${player.getActiveVoiceCount()}`);
  player.stop(true);
  assert.strictEqual(player.getActiveVoiceCount(), 0);
  assert.strictEqual(player.getCurrentTime(), 0);

  // 8. triggerNotes relative scheduling, startAtCtxTime, maxVoices, sampleDuration cap, and public stopAllVoices
  ctx.currentTime = 30.0;
  const beforeTrig = ctx.scheduledSources.length;
  const trigCount = player.triggerNotes(
    [
      { midi: 48, wnStart: 0.0, wnEnd: 0.25, hand: "LH" }, // 0.0s
      { midi: 55, wnStart: 0.25, wnEnd: 0.5, hand: "LH" }, // 0.5s at 120 BPM
    ],
    { audioCtx: ctx, bpm: 120, rate: 0.5, anchorSec: 0.0 }
  );
  assert.strictEqual(trigCount, 2, "triggerNotes should schedule 2 notes");
  assert.strictEqual(player.isPlaying(), false, "triggerNotes must not start continuous playback");
  assert.strictEqual(player.getActiveVoiceCount(), 2);
  const trigSources = ctx.scheduledSources.slice(beforeTrig);
  assert.strictEqual(trigSources.length, 2);
  approx(trigSources[0].startedAt, 30.005, 1e-6, "first triggered note starts at currentTime + 0.005");
  approx(
    trigSources[1].startedAt - trigSources[0].startedAt,
    1.0,
    1e-6,
    "second triggered note delayed by (0.5 - 0) / 0.5 = 1.0s"
  );
  // sampleDuration cap: long note (wnEnd = 10 -> 20s) capped to buffer duration (2.5s) / playbackRate
  const beforeLong = ctx.scheduledSources.length;
  player.triggerNotes([{ midi: 60, wnStart: 0.0, wnEnd: 10.0, hand: "LH" }], {
    audioCtx: ctx,
    bpm: 120,
    rate: 1.0,
    anchorSec: 0.0,
    startAtCtxTime: 32.5,
  });
  const longSrc = ctx.scheduledSources[beforeLong];
  approx(longSrc.startedAt, 32.5, 1e-6, "startAtCtxTime in future must be respected");
  assert(
    longSrc.stoppedAt <= 32.5 + 2.52,
    `triggerNotes must cap voice length to sampleDuration (~2.5s), got stop=${longSrc.stoppedAt}`
  );
  // Public stopAllVoices()
  player.stopAllVoices();
  assert.strictEqual(player.getActiveVoiceCount(), 0, "stopAllVoices() must clear all active voices");

  // maxVoices cap on triggerNotes
  const smallPlayer = PianoSampler.createSamplerPlayer({
    scriptBaseUrl: "https://example.github.io/pianostudio/piano_sampler.js",
    fetchFn: mockFetch,
    maxVoices: 3,
  });
  await smallPlayer.ensureLoaded(ctx);
  ctx.currentTime = 40.0;
  smallPlayer.triggerNotes(
    [
      { midi: 48, wnStart: 0, wnEnd: 0.5, hand: "LH" },
      { midi: 52, wnStart: 0, wnEnd: 0.5, hand: "LH" },
      { midi: 55, wnStart: 0, wnEnd: 0.5, hand: "LH" },
      { midi: 60, wnStart: 0, wnEnd: 0.5, hand: "LH" },
      { midi: 64, wnStart: 0, wnEnd: 0.5, hand: "LH" },
    ],
    { audioCtx: ctx, bpm: 120, rate: 1.0 }
  );
  assert(
    smallPlayer.getActiveVoiceCount() <= 3,
    `triggerNotes must enforce maxVoices=3, got ${smallPlayer.getActiveVoiceCount()}`
  );
  smallPlayer.stopAllVoices();
  assert.strictEqual(smallPlayer.getActiveVoiceCount(), 0);

  console.log("ALL ASSERTIONS PASSED");
}

runAsyncTests().catch((err) => {
  console.error(err);
  process.exit(1);
});
