"use strict";

const assert = require("assert");
const fs = require("fs");
const path = require("path");

const JIANPU_PATH = path.resolve(__dirname, "../../pianosheet/ui_static/jianpu_renderer.js");
const Jianpu = require(JIANPU_PATH);

// 0. Source hygiene: zero "/static/" literal
const srcText = fs.readFileSync(JIANPU_PATH, "utf8");
assert.strictEqual(srcText.includes("/static/"), false, "jianpu_renderer.js must contain zero '/static/' literals");

// Minimal XML DOMParser for Node unit tests (supports both double and single attribute quotes)
function createSimpleDomParser() {
  function parseAttrs(attrStr) {
    const attrs = {};
    const re = /([A-Za-z0-9_:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')/g;
    let m;
    while ((m = re.exec(attrStr)) !== null) {
      attrs[m[1]] = m[2] !== undefined ? m[2] : m[3];
    }
    return attrs;
  }
  function makeNode(tagName, attrs) {
    return {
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
          for (let i = stack.length - 1; i >= 1; i--) {
            if (stack[i].tagName === tag) {
              stack.length = i;
              break;
            }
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

const parser = createSimpleDomParser();

// 1. midiToJianpuNote — movable do
{
  const cMaj = { fifths: 0, mode: "major", doPc: 0 };
  assert.deepStrictEqual(
    { d: Jianpu.midiToJianpuNote({ midi: 60, step: "C", alter: 0 }, cMaj, "movable").digit, o: Jianpu.midiToJianpuNote({ midi: 60, step: "C", alter: 0 }, cMaj, "movable").octaveShift },
    { d: "1", o: 0 }
  );
  assert.strictEqual(Jianpu.midiToJianpuNote({ midi: 72, step: "C", alter: 0 }, cMaj, "movable").octaveShift, 1);
  assert.strictEqual(Jianpu.midiToJianpuNote({ midi: 59, step: "B", alter: 0 }, cMaj, "movable").digit, "7");
  assert.strictEqual(Jianpu.midiToJianpuNote({ midi: 59, step: "B", alter: 0 }, cMaj, "movable").octaveShift, -1);

  const bbMaj = { fifths: -2, mode: "major", doPc: 10 }; // Bb3 = 58
  const bb3 = Jianpu.midiToJianpuNote({ midi: 58, step: "B", alter: -1 }, bbMaj, "movable");
  assert.strictEqual(bb3.digit, "1");
  assert.strictEqual(bb3.octaveShift, 0);
  assert.strictEqual(bb3.accidental, "");
  assert.strictEqual(Jianpu.midiToJianpuNote({ midi: 62, step: "D", alter: 0 }, bbMaj, "movable").digit, "3");
  assert.strictEqual(Jianpu.midiToJianpuNote({ midi: 65, step: "F", alter: 0 }, bbMaj, "movable").digit, "5");
  const bb4 = Jianpu.midiToJianpuNote({ midi: 70, step: "B", alter: -1 }, bbMaj, "movable");
  assert.strictEqual(bb4.digit, "1");
  assert.strictEqual(bb4.octaveShift, 1);
  const f3 = Jianpu.midiToJianpuNote({ midi: 53, step: "F", alter: 0 }, bbMaj, "movable");
  assert.strictEqual(f3.digit, "5");
  assert.strictEqual(f3.octaveShift, -1);
  const e4 = Jianpu.midiToJianpuNote({ midi: 64, step: "E", alter: 0 }, bbMaj, "movable");
  assert.strictEqual(e4.digit, "4");
  assert.strictEqual(e4.accidental, "♯");

  const aMaj = { fifths: 3, mode: "major", doPc: 9 }; // A3 = 57
  assert.strictEqual(Jianpu.midiToJianpuNote({ midi: 57, step: "A", alter: 0 }, aMaj, "movable").digit, "1");
  assert.strictEqual(Jianpu.midiToJianpuNote({ midi: 61, step: "C", alter: 1 }, aMaj, "movable").digit, "3");
  assert.strictEqual(Jianpu.midiToJianpuNote({ midi: 64, step: "E", alter: 0 }, aMaj, "movable").digit, "5");

  const aMin = { fifths: 0, mode: "minor", doPc: 0 };
  const a3m = Jianpu.midiToJianpuNote({ midi: 57, step: "A", alter: 0 }, aMin, "movable");
  assert.strictEqual(a3m.digit, "6");
  assert.strictEqual(a3m.octaveShift, -1);
  assert.strictEqual(Jianpu.midiToJianpuNote({ midi: 60, step: "C", alter: 0 }, aMin, "movable").digit, "1");

  const gMaj = { fifths: 1, mode: "major", doPc: 7 }; // G3 = 55
  assert.strictEqual(Jianpu.midiToJianpuNote({ midi: 55, step: "G", alter: 0 }, gMaj, "movable").digit, "1");
  assert.strictEqual(Jianpu.midiToJianpuNote({ midi: 60, step: "C", alter: 0 }, gMaj, "movable").digit, "4");
  assert.strictEqual(Jianpu.midiToJianpuNote({ midi: 66, step: "F", alter: 1 }, gMaj, "movable").digit, "7");
  console.log("[PASS] 1. midiToJianpuNote movable do");
}

// 2. midiToJianpuNote — fixed do
{
  const bbMaj = { fifths: -2, mode: "major", doPc: 10 };
  const c4 = Jianpu.midiToJianpuNote({ midi: 60, step: "C", alter: 0 }, bbMaj, "fixed");
  assert.deepStrictEqual({ d: c4.digit, a: c4.accidental, o: c4.octaveShift }, { d: "1", a: "", o: 0 });
  const bb4 = Jianpu.midiToJianpuNote({ midi: 70, step: "B", alter: -1 }, bbMaj, "fixed");
  assert.deepStrictEqual({ d: bb4.digit, a: bb4.accidental, o: bb4.octaveShift }, { d: "7", a: "♭", o: 0 });
  const cs5 = Jianpu.midiToJianpuNote({ midi: 73, step: "C", alter: 1 }, { fifths: 3, mode: "major", doPc: 9 }, "fixed");
  assert.deepStrictEqual({ d: cs5.digit, a: cs5.accidental, o: cs5.octaveShift }, { d: "1", a: "♯", o: 1 });
  const g3 = Jianpu.midiToJianpuNote({ midi: 55, step: "G", alter: 0 }, bbMaj, "fixed");
  assert.deepStrictEqual({ d: g3.digit, a: g3.accidental, o: g3.octaveShift }, { d: "5", a: "", o: -1 });
  console.log("[PASS] 2. midiToJianpuNote fixed do");
}

// 3. formatHarmonyLabel
{
  const mkH = (xml) => parser.parseFromString(xml).documentElement;
  assert.strictEqual(Jianpu.formatHarmonyLabel(mkH("<harmony><root><root-step>G</root-step></root><kind>minor</kind></harmony>")), "Gm");
  assert.strictEqual(Jianpu.formatHarmonyLabel(mkH("<harmony><root><root-step>D</root-step></root><kind>minor</kind><bass><bass-step>F</bass-step></bass></harmony>")), "Dm/F");
  assert.strictEqual(Jianpu.formatHarmonyLabel(mkH("<harmony><root><root-step>C</root-step><root-alter>1</root-alter></root><kind>minor</kind><bass><bass-step>G</bass-step><bass-alter>1</bass-alter></bass></harmony>")), "C#m/G#");
  assert.strictEqual(Jianpu.formatHarmonyLabel(mkH("<harmony><root><root-step>C</root-step></root><kind>minor-seventh</kind></harmony>")), "Cm7");
  assert.strictEqual(Jianpu.formatHarmonyLabel(mkH("<harmony><root><root-step>B</root-step><root-alter>-1</root-alter></root><kind>major-seventh</kind></harmony>")), "Bbmaj7");
  assert.strictEqual(Jianpu.formatHarmonyLabel(mkH("<harmony><root><root-step>F</root-step></root><kind>major</kind></harmony>")), "F");
  assert.strictEqual(Jianpu.formatHarmonyLabel(mkH("<harmony><root><root-step>G</root-step></root><kind>suspended-fourth</kind></harmony>")), "Gsus4");
  console.log("[PASS] 3. formatHarmonyLabel");
}

// 4. Synthetic 1-staff leadsheet (chords, lyrics, ties, dots, triplets, grace notes, measure rest)
{
  const xml = `<?xml version="1.0" encoding="utf-8"?>
  <score-partwise version="4.0">
    <work><work-title>Test Lead</work-title></work>
    <part-list><score-part id="P1"><part-name>Melody</part-name></score-part></part-list>
    <part id="P1">
      <measure number="1">
        <attributes><divisions>6</divisions><key><fifths>-2</fifths><mode>major</mode></key><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
        <direction><direction-type><rehearsal>Verse</rehearsal></direction-type><sound tempo="76"/></direction>
        <direction id="ps-lyric-cue-ln_0_0" placement="above"><direction-type><words>我想我愛的是</words></direction-type><staff>1</staff></direction>
        <harmony><root><root-step>B</root-step><root-alter>-1</root-alter></root><kind>major</kind></harmony>
        <note><rest measure="yes"/><duration>24</duration></note>
      </measure>
      <measure number="2">
        <note><grace/><pitch><step>F</step><octave>4</octave></pitch><type>16th</type></note>
        <note><pitch><step>G</step><octave>4</octave></pitch><duration>9</duration><type>quarter</type><dot/><tie type="start"/><lyric><text>我</text></lyric></note>
        <note><pitch><step>G</step><octave>4</octave></pitch><duration>3</duration><type>eighth</type><tie type="stop"/></note>
        <note><pitch><step>A</step><octave>4</octave></pitch><duration>4</duration><type>eighth</type><time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification><lyric><text>愛</text></lyric></note>
        <note><pitch><step>B</step><alter>-1</alter><octave>4</octave></pitch><duration>4</duration><type>eighth</type><time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification><lyric><text>的</text></lyric></note>
        <note><pitch><step>C</step><octave>5</octave></pitch><duration>4</duration><type>eighth</type><time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification><lyric><text>你</text></lyric></note>
      </measure>
    </part>
  </score-partwise>`;
  const parsed = Jianpu.parseMusicXmlForJianpu(xml, parser);
  assert.strictEqual(parsed.title, "Test Lead");
  assert.strictEqual(parsed.tracks.length, 1);
  assert.strictEqual(parsed.measures.length, 2);
  assert.strictEqual(parsed.initialTempo, 76);
  assert.strictEqual(parsed.measures[0].rehearsal, "Verse");
  assert.strictEqual(parsed.measures[0].lyricCues.length, 1);
  assert.strictEqual(parsed.measures[0].lyricCues[0].text, "我想我愛的是");
  assert.strictEqual(parsed.measures[0].harmonies[0].label, "Bb");
  assert.strictEqual(parsed.measures[0].tracks.p0s1.length, 4); // 4 quarter rests in 4/4
  const m2 = parsed.measures[1].tracks.p0s1;
  assert.strictEqual(m2[0].graceNotes.length, 1);
  assert.strictEqual(m2[0].dots, 1);
  assert.strictEqual(m2[0].lyric, "我");
  assert.strictEqual(m2[0].pitches[0].tieStart, true);
  assert.strictEqual(m2[1].pitches[0].tieStop, true);
  assert.strictEqual(m2[2].isTriplet, true);
  assert.strictEqual(m2[2].underlines, 1);
  console.log("[PASS] 4. Synthetic 1-staff leadsheet");
}

// 5. Synthetic 2-staff piano with multi-voice <backup> polyphony
{
  const xml = `<?xml version='1.0' encoding='utf-8'?>
  <score-partwise version="4.0">
    <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
    <part id="P1">
      <measure number="1">
        <attributes><divisions>4</divisions><key><fifths>0</fifths><mode>major</mode></key><time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves></attributes>
        <note><pitch><step>C</step><octave>5</octave></pitch><duration>8</duration><voice>1</voice><type>half</type><staff>1</staff></note>
        <note><pitch><step>E</step><octave>5</octave></pitch><duration>8</duration><voice>1</voice><type>half</type><staff>1</staff></note>
        <backup><duration>16</duration></backup>
        <note><pitch><step>E</step><octave>4</octave></pitch><duration>16</duration><voice>2</voice><type>whole</type><staff>1</staff></note>
        <backup><duration>16</duration></backup>
        <note><pitch><step>C</step><octave>3</octave></pitch><duration>16</duration><voice>3</voice><type>whole</type><staff>2</staff></note>
      </measure>
    </part>
  </score-partwise>`;
  const parsed = Jianpu.parseMusicXmlForJianpu(xml, parser);
  assert.strictEqual(parsed.tracks.length, 2);
  assert.strictEqual(parsed.tracks[0].bracedWithNext, true);
  assert.strictEqual(parsed.tracks[1].bracedWithNext, false);
  const rh = parsed.measures[0].tracks.p0s1;
  assert.strictEqual(rh.length, 2);
  assert.strictEqual(rh[0].pitches.length, 2); // C5 + E4 stacked high-to-low
  assert.strictEqual(rh[0].pitches[0].midi, 72);
  assert.strictEqual(rh[0].pitches[1].midi, 64);
  const lh = parsed.measures[0].tracks.p0s2;
  assert.strictEqual(lh.length, 1);
  assert.strictEqual(lh[0].dashes, 3);
  console.log("[PASS] 5. Synthetic 2-staff piano polyphony");
}

// 6. Synthetic 3-staff vocal + piano
{
  const xml = `<?xml version="1.0" encoding="utf-8"?>
  <score-partwise version="4.0">
    <part-list>
      <score-part id="PV"><part-name>Voice</part-name></score-part>
      <score-part id="PP"><part-name>Piano</part-name></score-part>
    </part-list>
    <part id="PV">
      <measure number="1">
        <attributes><divisions>4</divisions><time><beats>2</beats><beat-type>4</beat-type></time></attributes>
        <note><pitch><step>E</step><octave>4</octave></pitch><duration>4</duration><type>quarter</type><lyric><text>Hi</text></lyric></note>
        <note><rest/><duration>4</duration><type>quarter</type></note>
      </measure>
    </part>
    <part id="PP">
      <measure number="1">
        <attributes><divisions>4</divisions><time><beats>2</beats><beat-type>4</beat-type></time><staves>2</staves></attributes>
        <note><pitch><step>C</step><octave>4</octave></pitch><duration>8</duration><voice>1</voice><type>half</type><staff>1</staff></note>
        <backup><duration>8</duration></backup>
        <note><pitch><step>C</step><octave>3</octave></pitch><duration>8</duration><voice>2</voice><type>half</type><staff>2</staff></note>
      </measure>
    </part>
  </score-partwise>`;
  const parsed = Jianpu.parseMusicXmlForJianpu(xml, parser);
  assert.strictEqual(parsed.tracks.length, 3);
  assert.strictEqual(parsed.tracks[0].role, "vocal");
  assert.strictEqual(parsed.tracks[0].bracedWithNext, false);
  assert.strictEqual(parsed.tracks[1].role, "rh");
  assert.strictEqual(parsed.tracks[1].bracedWithNext, true);
  assert.strictEqual(parsed.tracks[2].role, "lh");
  assert.strictEqual(parsed.measures[0].tracks.p0s1[0].lyric, "Hi");
  console.log("[PASS] 6. Synthetic 3-staff vocal + piano");
}

// 7. Real MusicXML fixtures (if present in results/)
const realCases = [
  {
    rel: "results/v2-track-b/adele-someone-like-you/adele-someone-like-you.leadsheet.musicxml",
    expectTracks: 1,
    expectBraced: false,
  },
  {
    rel: "results/v2-track-a/我愛的是愛我的你/我愛的是愛我的你.piano.musicxml",
    expectTracks: 2,
    expectBraced: true,
  },
  {
    rel: "results/v2-track-b/adele-someone-like-you/adele-someone-like-you.piano.musicxml",
    expectTracks: 3,
    expectBraced: true,
  },
];

let realTested = 0;
for (const rc of realCases) {
  const full = path.resolve(__dirname, "../..", rc.rel);
  if (!fs.existsSync(full)) continue;
  const xmlText = fs.readFileSync(full, "utf8");
  const parsed = Jianpu.parseMusicXmlForJianpu(xmlText, parser);
  assert.strictEqual(parsed.tracks.length, rc.expectTracks, `${rc.rel}: track count mismatch`);
  assert.strictEqual(parsed.tracks.some((t) => t.bracedWithNext), rc.expectBraced, `${rc.rel}: brace flag mismatch`);
  assert.ok(parsed.measures.length > 0, `${rc.rel}: expected measures > 0`);
  assert.ok(parsed.totalWn > 0, `${rc.rel}: expected totalWn > 0`);
  realTested += 1;
  console.log(`[PASS] 7. Real XML: ${rc.rel} (${parsed.tracks.length} tracks, ${parsed.measures.length} measures)`);
}
console.log(`\ntest_jianpu_renderer: ALL PASSED (real fixtures tested: ${realTested}/${realCases.length})`);
