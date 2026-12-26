"use strict";

const assert = require("assert");
const {
  isSafeRelativeZipPath,
  validateManifest,
  resolveMusicXmlUrl,
  resolvePdfUrl,
  buildOfflineSongObject,
} = require("../../pianosheet/ui_static/storage_adapter.js");

function makeFullManifest() {
  return {
    schema_version: 1,
    app_version: "1.0.0",
    exported_at: "2026-12-26T10:00:00Z",
    song: {
      song_id: "demo-song",
      title: "Demo Song",
      updated_ts: 1700000000,
      has_track_a: true,
      has_track_b: true,
      has_lyrics: true,
      lyrics_revision: 3,
      lyrics_grid_source: "track_b",
      track_a: {
        key: "A major",
        bpm: 67,
        meter: "2/4",
        violations_count: 0,
        roundtrip_ok: true,
        rms_ratio: 0.42,
        sep_mode: "piano",
        grid_source: "sheetsage2",
        notes_lh: 120,
        notes_rh: 240,
        pdf_pages: 2,
        files: {
          piano_wav: "track_a/piano.mp3",
          compare_wav: "track_a/compare.mp3",
          piano_musicxml: "track_a/piano.musicxml",
          piano_musicxml_lyrics: "track_a/piano_lyrics.musicxml",
          piano_pdf: "track_a/piano.pdf",
          piano_pdf_lyrics: "track_a/piano_lyrics.pdf",
          piano_mid: "track_a/piano.mid",
          sync_map: "track_a/sync_map.json",
        },
      },
      track_b: {
        key: "A major",
        bpm: 67,
        meter: "2/4",
        violations_count: 1,
        roundtrip_ok: true,
        vocal_octave_shift: -12,
        n_slash_chords: 4,
        sections: ["Intro", "Verse"],
        pdf_pages: 2,
        leadsheet_pages: 1,
        files: {
          piano_wav: "track_b/piano.mp3",
          compare_wav: "track_b/compare.mp3",
          piano_musicxml: "track_b/piano.musicxml",
          piano_musicxml_lyrics: "track_b/piano_lyrics.musicxml",
          leadsheet_musicxml: "track_b/leadsheet.musicxml",
          leadsheet_musicxml_lyrics: "track_b/leadsheet_lyrics.musicxml",
          piano_pdf: "track_b/piano.pdf",
          leadsheet_pdf: "track_b/leadsheet.pdf",
          leadsheet_pdf_lyrics: "track_b/leadsheet_lyrics.pdf",
          piano_mid: "track_b/piano.mid",
          leadsheet_mid: "track_b/leadsheet.mid",
          sync_map: "track_b/sync_map.json",
        },
      },
      variants: {
        solo_novice__original__f1: {
          variant_key: "solo_novice__original__f1",
          profile: "solo_novice",
          key_mode: "original",
          fingering: true,
          key: "A major",
          original_key: "A major",
          transpose_semitones: 0,
          meter: "2/4",
          bpm: 67,
          solo_source: "track_b_vocal",
          notes_lh: 30,
          notes_rh: 60,
          violations_count: 0,
          roundtrip_ok: true,
          pdf_pages: 1,
          compare_skipped: true,
          aliased_track_a: false,
          files: {
            piano_wav: "variants/solo_novice__original__f1/piano.mp3",
            piano_musicxml: "variants/solo_novice__original__f1/piano.musicxml",
            piano_pdf: "variants/solo_novice__original__f1/piano.pdf",
            sync_map: "variants/solo_novice__original__f1/sync_map.json",
          },
        },
      },
      stems: {
        mode: "piano",
        duration_s: 185.5,
        has_band: true,
        files: {
          vocals: "stems/vocals.mp3",
          piano: "stems/piano.mp3",
          band: "stems/band.mp3",
        },
      },
      lyrics_file: "lyrics/lyrics.json",
    },
  };
}

function collectDeclaredPaths(manifest) {
  const s = manifest.song;
  const out = new Set(["manifest.json"]);
  if (s.track_a && s.track_a.files) {
    Object.values(s.track_a.files).forEach((p) => out.add(p));
  }
  if (s.track_b && s.track_b.files) {
    Object.values(s.track_b.files).forEach((p) => out.add(p));
  }
  if (s.variants) {
    Object.values(s.variants).forEach((v) => {
      if (v && v.files) Object.values(v.files).forEach((p) => out.add(p));
    });
  }
  if (s.stems && s.stems.files) {
    Object.values(s.stems.files).forEach((p) => out.add(p));
  }
  if (s.lyrics_file) out.add(s.lyrics_file);
  return out;
}

// 1. isSafeRelativeZipPath
assert.strictEqual(isSafeRelativeZipPath("track_a/piano.mp3"), true);
assert.strictEqual(isSafeRelativeZipPath("variants/solo_novice__c_am__f1/sync_map.json"), true);
assert.strictEqual(isSafeRelativeZipPath(""), false);
assert.strictEqual(isSafeRelativeZipPath("../evil.mp3"), false);
assert.strictEqual(isSafeRelativeZipPath("track_a/../../evil.mp3"), false);
assert.strictEqual(isSafeRelativeZipPath("/etc/passwd"), false);
assert.strictEqual(isSafeRelativeZipPath("C:\\Windows\\foo"), false);
assert.strictEqual(isSafeRelativeZipPath("C:/Windows/foo"), false);
assert.strictEqual(isSafeRelativeZipPath("track_a\\piano.mp3"), false);
assert.strictEqual(isSafeRelativeZipPath("track_a/bad\0.mp3"), false);

// 2. validateManifest accepts full Schema v1 manifest
{
  const manifest = makeFullManifest();
  const entries = collectDeclaredPaths(manifest);
  const res = validateManifest(manifest, entries);
  assert.strictEqual(res.ok, true, `Expected valid manifest, got: ${JSON.stringify(res)}`);
}

// 3. validateManifest rejects wrong schema_version
{
  const manifest = makeFullManifest();
  manifest.schema_version = 2;
  const entries = collectDeclaredPaths(manifest);
  assert.throws(() => validateManifest(manifest, entries), /schema|版本/i);
}

// 4. validateManifest rejects missing declared file
{
  const manifest = makeFullManifest();
  const entries = collectDeclaredPaths(manifest);
  entries.delete("stems/band.mp3");
  assert.throws(() => validateManifest(manifest, entries), /missing|缺少|band\.mp3/i);
}

// 5. validateManifest rejects zip-slip paths
for (const badPath of ["../evil.mp3", "/etc/passwd", "C:\\Windows\\foo"]) {
  const manifest = makeFullManifest();
  manifest.song.track_a.files.piano_wav = badPath;
  const entries = collectDeclaredPaths(manifest);
  assert.throws(
    () => validateManifest(manifest, entries),
    /unsafe|path|路徑|不安全/i,
    `Expected rejection for path: ${badPath}`
  );
}

// 6. resolveMusicXmlUrl and resolvePdfUrl
{
  const blobBase = "blob:https://example.com/base-xml";
  const blobLyrics = "blob:https://example.com/lyrics-xml";
  assert.strictEqual(resolveMusicXmlUrl(blobBase, blobLyrics, true, 5), blobLyrics);
  assert.strictEqual(resolveMusicXmlUrl(blobBase, null, true, 5), blobBase);
  assert.strictEqual(resolveMusicXmlUrl(blobBase, blobLyrics, false, 5), blobBase);
  assert.strictEqual(resolveMusicXmlUrl(null, blobLyrics, true, 5), blobLyrics);
  assert.strictEqual(resolveMusicXmlUrl(null, null, true, 5), null);

  // Never appends ?lyrics=1 or &lrev= to blob: URLs
  const resolvedBlob = resolveMusicXmlUrl(blobBase, blobLyrics, true, 5);
  assert.strictEqual(resolvedBlob.includes("lyrics=1"), false);
  assert.strictEqual(resolvedBlob.includes("lrev="), false);

  // Server mode appends lyrics=1 (and lrev=<rev> when provided)
  const serverBase = "/files/track-b/demo-song/demo-song.leadsheet.musicxml";
  assert.strictEqual(resolveMusicXmlUrl(serverBase, null, false, 5), serverBase);
  assert.strictEqual(resolveMusicXmlUrl(serverBase, null, true), `${serverBase}?lyrics=1`);
  assert.strictEqual(resolveMusicXmlUrl(serverBase, null, true, 7), `${serverBase}?lyrics=1&lrev=7`);
  assert.strictEqual(
    resolveMusicXmlUrl(`${serverBase}?v=2`, null, true, 7),
    `${serverBase}?v=2&lyrics=1&lrev=7`
  );

  // resolvePdfUrl picks *_lyrics URL when withLyrics === true, never modifies blob: URLs
  const blobPdfBase = "blob:https://example.com/base-pdf";
  const blobPdfLyrics = "blob:https://example.com/lyrics-pdf";
  assert.strictEqual(resolvePdfUrl(blobPdfBase, blobPdfLyrics, true), blobPdfLyrics);
  assert.strictEqual(resolvePdfUrl(blobPdfBase, null, true), blobPdfBase);
  assert.strictEqual(resolvePdfUrl(blobPdfBase, blobPdfLyrics, false), blobPdfBase);
  assert.strictEqual(resolvePdfUrl("/files/a.pdf", "/files/a_lyrics.pdf", true), "/files/a_lyrics.pdf");
  assert.strictEqual(resolvePdfUrl("/files/a.pdf", null, true), "/files/a.pdf");
}

// 7. buildOfflineSongObject preserves all metadata fields and maps files.* -> urls.*
{
  const manifest = makeFullManifest();
  const fakeUrlFor = (rel) => `blob:offline/${rel}`;
  const song = buildOfflineSongObject(manifest.song, fakeUrlFor);

  assert.strictEqual(song.song_id, "demo-song");
  assert.strictEqual(song.title, "Demo Song");
  assert.strictEqual(song.updated_ts, 1700000000);
  assert.strictEqual(song.has_track_a, true);
  assert.strictEqual(song.has_track_b, true);
  assert.strictEqual(song.has_lyrics, true);
  assert.strictEqual(song.lyrics_revision, 3);
  assert.strictEqual(song.lyrics_grid_source, "track_b");
  assert.strictEqual(song.lyrics_file, "lyrics/lyrics.json");

  // track_a metadata + urls
  assert.strictEqual(song.track_a.rms_ratio, 0.42);
  assert.strictEqual(song.track_a.sep_mode, "piano");
  assert.strictEqual(song.track_a.grid_source, "sheetsage2");
  assert.strictEqual(song.track_a.notes_lh, 120);
  assert.strictEqual(song.track_a.notes_rh, 240);
  assert.strictEqual(song.track_a.pdf_pages, 2);
  assert.strictEqual(song.track_a.urls.piano_wav, "blob:offline/track_a/piano.mp3");
  assert.strictEqual(song.track_a.urls.piano_musicxml_lyrics, "blob:offline/track_a/piano_lyrics.musicxml");
  assert.strictEqual(song.track_a.urls.sync_map, "blob:offline/track_a/sync_map.json");

  // track_b metadata + urls
  assert.strictEqual(song.track_b.vocal_octave_shift, -12);
  assert.strictEqual(song.track_b.n_slash_chords, 4);
  assert.deepStrictEqual(song.track_b.sections, ["Intro", "Verse"]);
  assert.strictEqual(song.track_b.leadsheet_pages, 1);
  assert.strictEqual(song.track_b.urls.leadsheet_pdf_lyrics, "blob:offline/track_b/leadsheet_lyrics.pdf");

  // variants metadata + urls
  const v = song.variants.solo_novice__original__f1;
  assert.strictEqual(v.variant_key, "solo_novice__original__f1");
  assert.strictEqual(v.compare_skipped, true);
  assert.strictEqual(v.aliased_track_a, false);
  assert.strictEqual(v.solo_source, "track_b_vocal");
  assert.strictEqual(v.transpose_semitones, 0);
  assert.strictEqual(v.urls.sync_map, "blob:offline/variants/solo_novice__original__f1/sync_map.json");

  // stems metadata + urls
  assert.strictEqual(song.stems.mode, "piano");
  assert.strictEqual(song.stems.duration_s, 185.5);
  assert.strictEqual(song.stems.has_band, true);
  assert.strictEqual(song.stems.urls.vocals, "blob:offline/stems/vocals.mp3");
  assert.strictEqual(song.stems.urls.piano, "blob:offline/stems/piano.mp3");
  assert.strictEqual(song.stems.urls.band, "blob:offline/stems/band.mp3");
}

console.log("test_storage_adapter.js: ALL ASSERTIONS PASSED");
