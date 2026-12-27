"use strict";

const assert = require("assert");
const fs = require("fs");
const path = require("path");

const PIANO_ROLL_PATH = path.resolve(__dirname, "../../pianosheet/ui_static/piano_roll.js");
const PianoRoll = require(PIANO_ROLL_PATH);

// 0. Source hygiene: zero "/static/" literal
const srcText = fs.readFileSync(PIANO_ROLL_PATH, "utf8");
assert.strictEqual(srcText.includes("/static/"), false, "piano_roll.js must contain zero '/static/' literals");

// Minimal XML DOMParser for Node unit tests (supports tags, attributes, self-closing tags, text)
function createSimpleDomParser() {
  function parseAttrs(attrStr) {
    const attrs = {};
    const re = /([A-Za-z0-9_:-]+)\s*=\s*"([^"]*)"/g;
    let m;
    while ((m = re.exec(attrStr)) !== null) {
      attrs[m[1]] = m[2];
    }
    return attrs;
  }
  function makeNode(tagName, attrs) {
    const node = {
      nodeType: 1,
      tagName,
      nodeName: tagName,
      attrs: attrs || {},
      childNodes: [],
      getAttribute(name) {
        return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : "";
      },
      get textContent() {
        return this.childNodes.map((c) => (c.nodeType === 3 ? c.data : c.textContent)).join("");
      },
    };
    return node;
  }
  return {
    parseFromString(xmlText) {
      const cleaned = String(xmlText || "")
        .replace(/<\?[\s\S]*?\?>/g, "")
        .replace(/<!DOCTYPE[\s\S]*?>/gi, "")
        .replace(/<!--[\s\S]*?-->/g, "");
      const root = makeNode("#doc", {});
      const stack = [root];
      const tokenRe = /<(\/?)([A-Za-z0-9_:-]+)([^>]*?)(\/?)>|([^<]+)/g;
      let m;
      while ((m = tokenRe.exec(cleaned)) !== null) {
        const parent = stack[stack.length - 1];
        if (m[5] !== undefined) {
          parent.childNodes.push({ nodeType: 3, data: m[5] });
          continue;
        }
        const isClose = m[1] === "/";
        const tag = m[2];
        const attrStr = m[3] || "";
        const selfClosing = m[4] === "/";
        if (isClose) {
          while (stack.length > 1) {
            const popped = stack.pop();
            if (popped.tagName === tag) break;
          }
        } else {
          const el = makeNode(tag, parseAttrs(attrStr));
          parent.childNodes.push(el);
          if (!selfClosing) stack.push(el);
        }
      }
      const docEl = root.childNodes.find((c) => c.nodeType === 1) || root;
      return { documentElement: docEl };
    },
  };
}

const domParser = createSimpleDomParser();

function wrapScore(measuresXml) {
  return `<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1">
  <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
  <part id="P1">${measuresXml}</part>
</score-partwise>`;
}

// 1. handSplitMeta boundaries
{
  // 1a. Standard 2-staff piano with explicit staff 1 & staff 2 -> canSplitHands === true
  const xml2Staff = wrapScore(`
    <measure number="1">
      <attributes>
        <divisions>4</divisions>
        <key><fifths>0</fifths><mode>major</mode></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <staves>2</staves>
      </attributes>
      <note><pitch><step>C</step><octave>5</octave></pitch><duration>4</duration><voice>1</voice><staff>1</staff></note>
      <backup><duration>4</duration></backup>
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>4</duration><voice>2</voice><staff>2</staff></note>
    </measure>
  `);
  const parsed = PianoRoll.parseMusicXml(xml2Staff, domParser);
  assert.strictEqual(parsed.handSplitMeta.staves, 2);
  assert.strictEqual(parsed.handSplitMeta.hasExplicitStaff1, true);
  assert.strictEqual(parsed.handSplitMeta.hasExplicitStaff2, true);
  assert.strictEqual(parsed.handSplitMeta.rhCount, 1);
  assert.strictEqual(parsed.handSplitMeta.lhCount, 1);
  assert.strictEqual(parsed.handSplitMeta.canSplitHands, true);
  assert.strictEqual(parsed.notes[0].step, "C");
  assert.strictEqual(parsed.notes[0].alter, 0);

  // 1b. Single-staff leadsheet -> canSplitHands === false
  const xmlSingle = wrapScore(`
    <measure number="1">
      <attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
      <note><pitch><step>G</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice></note>
    </measure>
  `);
  const pSingle = PianoRoll.parseMusicXml(xmlSingle, domParser);
  assert.strictEqual(pSingle.handSplitMeta.staves, 1);
  assert.strictEqual(pSingle.handSplitMeta.canSplitHands, false);

  // 1c. 2-staff with ONLY <staff>2</staff> and unmarked notes defaulting to RH -> hasExplicitStaff1 === false -> canSplitHands === false!
  const xmlNoStaff1 = wrapScore(`
    <measure number="1">
      <attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves></attributes>
      <note><pitch><step>E</step><octave>5</octave></pitch><duration>4</duration><voice>1</voice></note>
      <backup><duration>4</duration></backup>
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>4</duration><voice>2</voice><staff>2</staff></note>
    </measure>
  `);
  const pNoStaff1 = PianoRoll.parseMusicXml(xmlNoStaff1, domParser);
  assert.strictEqual(pNoStaff1.handSplitMeta.rhCount, 1);
  assert.strictEqual(pNoStaff1.handSplitMeta.lhCount, 1);
  assert.strictEqual(pNoStaff1.handSplitMeta.hasExplicitStaff2, true);
  assert.strictEqual(pNoStaff1.handSplitMeta.hasExplicitStaff1, false, "Default fallback to RH must NOT set hasExplicitStaff1=true");
  assert.strictEqual(pNoStaff1.handSplitMeta.canSplitHands, false, "canSplitHands MUST require explicit staff 1 AND staff 2");

  // 1d. 2-staff with explicit staff 1 & 2 PLUS one unmarked note in LH voice -> inherits LH via voice map
  const xmlInherit = wrapScore(`
    <measure number="1">
      <attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves></attributes>
      <note><pitch><step>C</step><octave>5</octave></pitch><duration>4</duration><voice>1</voice><staff>1</staff></note>
      <backup><duration>4</duration></backup>
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>2</duration><voice>2</voice><staff>2</staff></note>
      <note><pitch><step>G</step><octave>3</octave></pitch><duration>2</duration><voice>2</voice></note>
    </measure>
  `);
  const pInherit = PianoRoll.parseMusicXml(xmlInherit, domParser);
  assert.strictEqual(pInherit.handSplitMeta.canSplitHands, true);
  assert.strictEqual(pInherit.handSplitMeta.lhCount, 2, "Unmarked note in voice 2 must inherit LH");
  assert.strictEqual(pInherit.handSplitMeta.rhCount, 1);

  // 1e. 2-staff with only RH notes (lhCount === 0) -> canSplitHands === false
  const xmlRhOnly = wrapScore(`
    <measure number="1">
      <attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves></attributes>
      <note><pitch><step>C</step><octave>5</octave></pitch><duration>4</duration><voice>1</voice><staff>1</staff></note>
    </measure>
  `);
  const pRhOnly = PianoRoll.parseMusicXml(xmlRhOnly, domParser);
  assert.strictEqual(pRhOnly.handSplitMeta.canSplitHands, false);
}

// 2. tempoEvents deduplication & hasMidScoreTempoChange
{
  // 2a. Opening measure with BOTH <metronome> AND <sound tempo="100"/> -> deduplicated to 1 event, hasMidScoreTempoChange === false
  const xmlDupOpening = wrapScore(`
    <measure number="1">
      <attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
      <direction>
        <direction-type><metronome><beat-unit>quarter</beat-unit><per-minute>100</per-minute></metronome></direction-type>
        <sound tempo="100"/>
      </direction>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice></note>
    </measure>
  `);
  const pDup = PianoRoll.parseMusicXml(xmlDupOpening, domParser);
  assert.strictEqual(pDup.tempoEvents.length, 1, "Duplicate opening metronome + sound must deduplicate");
  assert.strictEqual(pDup.tempoEvents[0].bpm, 100);
  assert.strictEqual(pDup.hasMidScoreTempoChange, false);

  // 2b. Dotted-quarter = 80 metronome -> 120 quarter-BPM
  const xmlDotted = wrapScore(`
    <measure number="1">
      <attributes><divisions>4</divisions><time><beats>6</beats><beat-type>8</beat-type></time></attributes>
      <direction>
        <direction-type><metronome><beat-unit>quarter</beat-unit><beat-unit-dot/><per-minute>80</per-minute></metronome></direction-type>
      </direction>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice></note>
    </measure>
  `);
  const pDot = PianoRoll.parseMusicXml(xmlDotted, domParser);
  assert.strictEqual(pDot.tempoEvents.length, 1);
  assert.strictEqual(pDot.tempoEvents[0].bpm, 120);
  assert.strictEqual(pDot.hasMidScoreTempoChange, false);

  // 2c. Single tempo event at measure 2 (mid-score, after first note, no opening tempo) -> hasMidScoreTempoChange === true
  const xmlSingleMid = wrapScore(`
    <measure number="1">
      <attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>16</duration><voice>1</voice></note>
    </measure>
    <measure number="2">
      <direction><sound tempo="118"/></direction>
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>16</duration><voice>1</voice></note>
    </measure>
  `);
  const pSingleMid = PianoRoll.parseMusicXml(xmlSingleMid, domParser);
  assert.strictEqual(pSingleMid.tempoEvents.length, 1);
  assert.strictEqual(pSingleMid.hasMidScoreTempoChange, true, "Single mid-score tempo event must trigger hasMidScoreTempoChange");

  // 2d. Two tempo events (100 -> 120) -> hasMidScoreTempoChange === true
  const xmlTwoTempos = wrapScore(`
    <measure number="1">
      <attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
      <direction><sound tempo="100"/></direction>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>16</duration><voice>1</voice></note>
    </measure>
    <measure number="2">
      <direction><sound tempo="120"/></direction>
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>16</duration><voice>1</voice></note>
    </measure>
  `);
  const pTwo = PianoRoll.parseMusicXml(xmlTwoTempos, domParser);
  assert.strictEqual(pTwo.tempoEvents.length, 2);
  assert.strictEqual(pTwo.hasMidScoreTempoChange, true);
}

// 3. Movable-do, La-based minor, key-signature-relative accidentals, modulations, badges
{
  // keyAlterForStep
  assert.strictEqual(PianoRoll.keyAlterForStep("F", 1), 1);
  assert.strictEqual(PianoRoll.keyAlterForStep("C", 1), 0);
  assert.strictEqual(PianoRoll.keyAlterForStep("B", -1), -1);
  assert.strictEqual(PianoRoll.keyAlterForStep("E", -1), 0);
  assert.strictEqual(PianoRoll.keyAlterForStep("E", -2), -1);
  assert.strictEqual(PianoRoll.keyAlterForStep("F", 0), 0);

  // C major (fifths=0, doPc=0)
  assert.strictEqual(PianoRoll.formatSolfegeLabel(60, { system: "movable", doPc: 0, fifths: 0, step: "C", alter: 0 }), "1");
  assert.strictEqual(PianoRoll.formatSolfegeLabel(66, { system: "movable", doPc: 0, fifths: 0, step: "F", alter: 1 }), "#4");

  // G major (fifths=1, doPc=7): G=1, F#=7, F♮ (step="F", alter=0) -> "b7" (NOT "#6"!)
  assert.strictEqual(PianoRoll.formatSolfegeLabel(67, { system: "movable", doPc: 7, fifths: 1, step: "G", alter: 0 }), "1");
  assert.strictEqual(PianoRoll.formatSolfegeLabel(66, { system: "movable", doPc: 7, fifths: 1, step: "F", alter: 1 }), "7");
  assert.strictEqual(
    PianoRoll.formatSolfegeLabel(65, { system: "movable", doPc: 7, fifths: 1, step: "F", alter: 0 }),
    "b7",
    "F natural in G major must be labeled b7, not #6"
  );

  // F major (fifths=-1, doPc=5): F=1, Bb=4, B♮ (step="B", alter=0) -> "#4" (NOT "b5"!)
  assert.strictEqual(PianoRoll.formatSolfegeLabel(65, { system: "movable", doPc: 5, fifths: -1, step: "F", alter: 0 }), "1");
  assert.strictEqual(PianoRoll.formatSolfegeLabel(70, { system: "movable", doPc: 5, fifths: -1, step: "B", alter: -1 }), "4");
  assert.strictEqual(
    PianoRoll.formatSolfegeLabel(71, { system: "movable", doPc: 5, fifths: -1, step: "B", alter: 0 }),
    "#4",
    "B natural in F major must be labeled #4, not b5"
  );

  // La-based minor: A minor (fifths=0, mode=minor, doPc=0) -> A=6, C=1; badge "1=C (Am)"
  const amInfo = PianoRoll.parseKeyStringToInfo("A minor");
  assert.strictEqual(amInfo.doPc, 0);
  assert.strictEqual(amInfo.fifths, 0);
  assert.strictEqual(amInfo.mode, "minor");
  assert.strictEqual(PianoRoll.formatSolfegeLabel(69, { system: "movable", doPc: amInfo.doPc, fifths: amInfo.fifths, step: "A", alter: 0 }), "6");
  assert.strictEqual(PianoRoll.formatSolfegeLabel(60, { system: "movable", doPc: amInfo.doPc, fifths: amInfo.fifths, step: "C", alter: 0 }), "1");
  assert.strictEqual(PianoRoll.formatMovableKeyBadge(amInfo), "1=C (Am)");

  // E minor (fifths=1, mode=minor, doPc=7) -> E=6, G=1, F#=7; badge "1=G (Em)"
  const emInfo = PianoRoll.parseKeyStringToInfo("E minor");
  assert.strictEqual(emInfo.doPc, 7);
  assert.strictEqual(emInfo.fifths, 1);
  assert.strictEqual(PianoRoll.formatSolfegeLabel(64, { system: "movable", doPc: emInfo.doPc, fifths: emInfo.fifths, step: "E", alter: 0 }), "6");
  assert.strictEqual(PianoRoll.formatSolfegeLabel(67, { system: "movable", doPc: emInfo.doPc, fifths: emInfo.fifths, step: "G", alter: 0 }), "1");
  assert.strictEqual(PianoRoll.formatSolfegeLabel(66, { system: "movable", doPc: emInfo.doPc, fifths: emInfo.fifths, step: "F", alter: 1 }), "7");
  assert.strictEqual(PianoRoll.formatMovableKeyBadge(emInfo), "1=G (Em)");

  // C minor (fifths=-3, mode=minor, doPc=3) -> C=6, Eb=1; badge "1=Eb (Cm)"
  const cmInfo = PianoRoll.parseKeyStringToInfo("C minor");
  assert.strictEqual(cmInfo.doPc, 3);
  assert.strictEqual(cmInfo.fifths, -3);
  assert.strictEqual(PianoRoll.formatMovableKeyBadge(cmInfo), "1=Eb (Cm)");

  // F# minor & Bb major
  const fsmInfo = PianoRoll.parseKeyStringToInfo("F# minor");
  assert.strictEqual(fsmInfo.doPc, 9);
  assert.strictEqual(fsmInfo.fifths, 3);
  assert.strictEqual(PianoRoll.formatMovableKeyBadge(fsmInfo), "1=A (F#m)");
  const bbInfo = PianoRoll.parseKeyStringToInfo("Bb major");
  assert.strictEqual(bbInfo.doPc, 10);
  assert.strictEqual(bbInfo.fifths, -2);
  assert.strictEqual(PianoRoll.formatMovableKeyBadge(bbInfo), "1=Bb");
  assert.strictEqual(PianoRoll.parseKeyStringToInfo("not a key"), null);

  // Fixed-do preserves exact legacy labels
  const legacyExpected = ["1", "#1", "2", "#2", "3", "4", "#4", "5", "#5", "6", "#6", "7"];
  for (let pc = 0; pc < 12; pc++) {
    assert.strictEqual(
      PianoRoll.formatSolfegeLabel(60 + pc, { system: "fixed", doPc: 7, fifths: 1, step: "F", alter: 0 }),
      legacyExpected[pc],
      `Fixed-do pc=${pc} must stay legacy label`
    );
  }

  // Mid-song modulation (measure 1 C major -> measure 2 D major)
  const xmlMod = wrapScore(`
    <measure number="1">
      <attributes>
        <divisions>4</divisions>
        <key><fifths>0</fifths><mode>major</mode></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
      </attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>16</duration><voice>1</voice></note>
    </measure>
    <measure number="2">
      <attributes><key><fifths>2</fifths><mode>major</mode></key></attributes>
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>16</duration><voice>1</voice></note>
    </measure>
  `);
  const pMod = PianoRoll.parseMusicXml(xmlMod, domParser);
  assert.strictEqual(pMod.keyChanges.length, 2);
  assert.strictEqual(pMod.keyChanges[0].doPc, 0);
  assert.strictEqual(pMod.keyChanges[0].wnStart, 0);
  assert.strictEqual(pMod.keyChanges[1].doPc, 2);
  assert.strictEqual(pMod.keyChanges[1].wnStart, 1);
  assert.strictEqual(PianoRoll.getKeyInfoAtWn(pMod.keyChanges, 0.5).doPc, 0);
  assert.strictEqual(PianoRoll.getKeyInfoAtWn(pMod.keyChanges, 1.0).doPc, 2);
}

// 4. PianoRollView MIDI overlay (setMidiOverlay, getMidiOverlay, out-of-range safety, draw order)
{
  const noopGrad = () => ({ addColorStop() {} });
  const mockCtx = {
    fillStyle: "",
    strokeStyle: "",
    lineWidth: 1,
    globalAlpha: 1,
    globalCompositeOperation: "source-over",
    font: "",
    textAlign: "left",
    textBaseline: "alphabetic",
    save() {},
    restore() {},
    scale() {},
    fillRect() {},
    strokeRect() {},
    beginPath() {},
    moveTo() {},
    lineTo() {},
    quadraticCurveTo() {},
    closePath() {},
    arc() {},
    fill() {},
    stroke() {},
    clip() {},
    rect() {},
    setLineDash() {},
    strokeText() {},
    fillText() {},
    createLinearGradient: noopGrad,
    createRadialGradient: noopGrad,
  };
  const mockCanvas = {
    width: 600,
    height: 300,
    parentElement: { clientWidth: 600, clientHeight: 300 },
    getBoundingClientRect: () => ({ width: 600, height: 300 }),
    getContext: () => mockCtx,
  };
  const view = new PianoRoll.PianoRollView(mockCanvas, {});
  view.cssWidth = 600;
  view.cssHeight = 300;
  view._recomputeGeometry();

  assert.strictEqual(typeof view.setMidiOverlay, "function", "setMidiOverlay must exist");
  assert.strictEqual(typeof view.getMidiOverlay, "function", "getMidiOverlay must exist");

  // Includes MIDI 21 which is outside default 48..83 keyRects -> must not throw
  view.setMidiOverlay({
    pressedMidis: new Set([60, 21]),
    waitingMidis: [64, 67, 61],
    flashes: new Map([[60, { kind: "hit", untilMs: Infinity }]]),
  });
  const ov = view.getMidiOverlay();
  assert.deepStrictEqual(ov.pressedMidis.slice().sort((a, b) => a - b), [21, 60]);
  assert.deepStrictEqual(ov.waitingMidis.slice().sort((a, b) => a - b), [61, 64, 67]);
  assert.strictEqual(Array.isArray(ov.flashes), true);
  assert.strictEqual(ov.flashes.length, 1);
  assert.strictEqual(ov.flashes[0].midi, 60);
  assert.strictEqual(ov.flashes[0].kind, "hit");

  // Clear overlay
  view.setMidiOverlay({});
  const ovCleared = view.getMidiOverlay();
  assert.deepStrictEqual(ovCleared.pressedMidis, []);
  assert.deepStrictEqual(ovCleared.waitingMidis, []);
  assert.deepStrictEqual(ovCleared.flashes, []);
}

console.log("ALL ASSERTIONS PASSED");
