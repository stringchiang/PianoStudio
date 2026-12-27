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

// 8. 32-bit ZIP_STORED EOCD / Central Directory / Local Header / Anti-OOM / Corrupt-song tests
(async () => {
  const adapter = require("../../pianosheet/ui_static/storage_adapter.js");
  const {
    parseEocd32,
    parseCentralDirectory32,
    parseLocalHeaderDataOffset,
    inspectPackZip,
    importSongPacks,
  } = adapter;

  assert.strictEqual(typeof parseEocd32, "function", "parseEocd32 must be exported");
  assert.strictEqual(typeof parseCentralDirectory32, "function", "parseCentralDirectory32 must be exported");
  assert.strictEqual(typeof parseLocalHeaderDataOffset, "function", "parseLocalHeaderDataOffset must be exported");
  assert.strictEqual(typeof inspectPackZip, "function", "inspectPackZip must be exported");
  assert.strictEqual(typeof importSongPacks, "function", "importSongPacks must be exported");

  // Helper: build a real 32-bit ZIP_STORED Buffer in memory (with optional extra field)
  function buildStoredZip(files) {
    const localParts = [];
    const cdParts = [];
    let offset = 0;
    for (const f of files) {
      const nameBuf = Buffer.from(f.name, "utf8");
      const dataBuf = Buffer.isBuffer(f.data) ? f.data : Buffer.from(f.data, "utf8");
      const extraBuf = f.extra ? Buffer.from(f.extra) : Buffer.alloc(0);

      const lh = Buffer.alloc(30);
      lh.writeUInt32LE(0x04034b50, 0); // local file header sig
      lh.writeUInt16LE(20, 4); // version needed
      lh.writeUInt16LE(0x0800, 6); // UTF-8 flag
      lh.writeUInt16LE(0, 8); // method 0 = STORED
      lh.writeUInt32LE(0, 14); // crc32 (unused by stored parser)
      lh.writeUInt32LE(dataBuf.length, 18); // compressed size
      lh.writeUInt32LE(dataBuf.length, 22); // uncompressed size
      lh.writeUInt16LE(nameBuf.length, 26);
      lh.writeUInt16LE(extraBuf.length, 28);

      localParts.push(lh, nameBuf, extraBuf, dataBuf);

      const cd = Buffer.alloc(46);
      cd.writeUInt32LE(0x02014b50, 0); // CD header sig
      cd.writeUInt16LE(20, 4);
      cd.writeUInt16LE(20, 6);
      cd.writeUInt16LE(0x0800, 8);
      cd.writeUInt16LE(0, 10); // method 0 = STORED
      cd.writeUInt32LE(0, 16);
      cd.writeUInt32LE(dataBuf.length, 20); // compressed size
      cd.writeUInt32LE(dataBuf.length, 24); // uncompressed size
      cd.writeUInt16LE(nameBuf.length, 28);
      cd.writeUInt16LE(0, 30); // extra len
      cd.writeUInt16LE(0, 32); // comment len
      cd.writeUInt32LE(offset, 42); // local header offset
      cdParts.push(cd, nameBuf);

      offset += lh.length + nameBuf.length + extraBuf.length + dataBuf.length;
    }

    const cdBuf = Buffer.concat(cdParts);
    const eocd = Buffer.alloc(22);
    eocd.writeUInt32LE(0x06054b50, 0);
    eocd.writeUInt16LE(files.length, 8);
    eocd.writeUInt16LE(files.length, 10);
    eocd.writeUInt32LE(cdBuf.length, 12);
    eocd.writeUInt32LE(offset, 16);
    eocd.writeUInt16LE(0, 20);

    return Buffer.concat([...localParts, cdBuf, eocd]);
  }

  function makeMinimalSongZip(songId, title) {
    const manifest = {
      schema_version: 1,
      app_version: "2.0.0",
      exported_at: "2026-12-27T10:00:00Z",
      song: {
        song_id: songId,
        title,
        updated_ts: 1700000000,
        has_track_a: true,
        has_track_b: false,
        has_lyrics: false,
        track_a: {
          key: "C major",
          bpm: 120,
          meter: "4/4",
          files: { piano_musicxml: "track_a/piano.musicxml" },
        },
        track_b: null,
        variants: {},
        stems: null,
        lyrics_file: null,
      },
    };
    return buildStoredZip([
      { name: "manifest.json", data: JSON.stringify(manifest) },
      { name: "track_a/piano.musicxml", data: "<score-partwise/>" },
    ]);
  }

  // 8a. Low-level EOCD + CD + Local Header offset parsing (including UTF-8 name + extra field)
  const song1Zip = makeMinimalSongZip("song-1", "安靜");
  const song2Zip = makeMinimalSongZip("song-2", "晴天");
  const bundleManifest = {
    bundle_schema_version: 1,
    kind: "pianosheet_bundle",
    app_version: "2.0.0",
    exported_at: "2026-12-27T10:00:00Z",
    song_count: 2,
    songs: [
      { song_id: "song-1", title: "安靜", arcname: "packs/song-1.pianosheet.zip", size_bytes: song1Zip.length },
      { song_id: "song-2", title: "晴天", arcname: "packs/song-2.pianosheet.zip", size_bytes: song2Zip.length },
    ],
  };
  const bundleBuf = buildStoredZip([
    { name: "bundle_manifest.json", data: JSON.stringify(bundleManifest), extra: Buffer.from([1, 2, 3, 4]) },
    { name: "packs/song-1.pianosheet.zip", data: song1Zip, extra: Buffer.from([9, 8]) },
    { name: "packs/song-2.pianosheet.zip", data: song2Zip },
  ]);

  const eocd = parseEocd32(new Uint8Array(bundleBuf), bundleBuf.length);
  assert.strictEqual(eocd.entryCount, 3);
  const cdBytes = new Uint8Array(bundleBuf.subarray(eocd.cdOffset, eocd.cdOffset + eocd.cdSize));
  const cdEntries = parseCentralDirectory32(cdBytes, eocd.entryCount);
  assert.strictEqual(cdEntries.length, 3);
  assert.strictEqual(cdEntries[1].name, "packs/song-1.pianosheet.zip");
  assert.strictEqual(cdEntries[1].compressedSize, song1Zip.length);
  assert.strictEqual(cdEntries[1].uncompressedSize, song1Zip.length);

  const lh1 = new Uint8Array(bundleBuf.subarray(cdEntries[1].localHeaderOffset, cdEntries[1].localHeaderOffset + 30));
  const dataOff1 = parseLocalHeaderDataOffset(lh1, cdEntries[1].localHeaderOffset);
  const sliced1 = bundleBuf.subarray(dataOff1, dataOff1 + cdEntries[1].compressedSize);
  assert.strictEqual(Buffer.compare(sliced1, song1Zip), 0, "Sliced inner song1 ZIP must be byte-identical");

  // 8b. ZIP64 marker produces friendly Traditional Chinese error
  const fakeZip64Tail = Buffer.alloc(22);
  fakeZip64Tail.writeUInt32LE(0x06054b50, 0);
  fakeZip64Tail.writeUInt16LE(1, 8);
  fakeZip64Tail.writeUInt16LE(1, 10);
  fakeZip64Tail.writeUInt32LE(0xffffffff, 12); // ZIP64 marker
  fakeZip64Tail.writeUInt32LE(0, 16);
  assert.throws(
    () => parseEocd32(new Uint8Array(fakeZip64Tail), 100),
    /超過單檔上限|分批/,
    "ZIP64 marker must throw friendly error"
  );

  // 8c. Anti-OOM Teeth Test: outer Blob.arrayBuffer() MUST NEVER be called
  const outerBlob = new Blob([bundleBuf], { type: "application/zip" });
  let outerArrayBufferCalls = 0;
  outerBlob.arrayBuffer = () => {
    outerArrayBufferCalls += 1;
    throw new Error("OOM: outer arrayBuffer must never be called");
  };
  const inspected = await inspectPackZip(outerBlob);
  assert.strictEqual(outerArrayBufferCalls, 0, "Outer arrayBuffer must never be called");
  assert.strictEqual(inspected.kind, "bundle");
  assert.strictEqual(inspected.manifest.song_count, 2);
  assert.strictEqual(inspected.entries.length, 2);
  assert.strictEqual(inspected.entries[0].songId, "song-1");
  assert.strictEqual(inspected.entries[1].songId, "song-2");

  // 8d. 3-song bundle with 1 corrupt song -> imported.length === 2, failed.length === 1
  const song3Zip = makeMinimalSongZip("song-3", "夜曲");
  const corruptBuf = Buffer.from("NOT_A_VALID_ZIP_DATA_1234567890", "utf8");
  const bundle3Manifest = {
    bundle_schema_version: 1,
    kind: "pianosheet_bundle",
    app_version: "2.0.0",
    exported_at: "2026-12-27T10:00:00Z",
    song_count: 3,
    songs: [
      { song_id: "song-1", title: "安靜", arcname: "packs/song-1.pianosheet.zip", size_bytes: song1Zip.length },
      { song_id: "song-bad", title: "損毀曲", arcname: "packs/song-bad.pianosheet.zip", size_bytes: corruptBuf.length },
      { song_id: "song-3", title: "夜曲", arcname: "packs/song-3.pianosheet.zip", size_bytes: song3Zip.length },
    ],
  };
  const bundle3Buf = buildStoredZip([
    { name: "bundle_manifest.json", data: JSON.stringify(bundle3Manifest) },
    { name: "packs/song-1.pianosheet.zip", data: song1Zip },
    { name: "packs/song-bad.pianosheet.zip", data: corruptBuf },
    { name: "packs/song-3.pianosheet.zip", data: song3Zip },
  ]);
  const bundle3Blob = new Blob([bundle3Buf], { type: "application/zip" });
  bundle3Blob.arrayBuffer = () => {
    throw new Error("OOM: outer arrayBuffer must never be called during importSongPacks");
  };

  // Load real fflate + fake IndexedDB on globalThis for Node test
  globalThis.fflate = require("../../pianosheet/ui_static/vendor/fflate.min.js");
  const fakeSongs = new Map();
  const fakeAssets = new Map();
  globalThis.IDBKeyRange = { bound: (a, b) => ({ lower: a, upper: b }) };
  globalThis.indexedDB = {
    open() {
      const req = {};
      setTimeout(() => {
        req.result = {
          objectStoreNames: { contains: () => true },
          transaction(_stores, _mode) {
            const tx = {
              oncomplete: null,
              onerror: null,
              onabort: null,
              abort() {},
              objectStore(name) {
                const map = name === "songs" ? fakeSongs : fakeAssets;
                return {
                  get(k) {
                    const r = {};
                    setTimeout(() => { r.result = map.get(k); r.onsuccess && r.onsuccess(); }, 0);
                    return r;
                  },
                  getAll() {
                    const r = {};
                    setTimeout(() => { r.result = Array.from(map.values()); r.onsuccess && r.onsuccess(); }, 0);
                    return r;
                  },
                  put(val, k) {
                    const key = name === "songs" ? val.song_id : k;
                    map.set(key, val);
                    return {};
                  },
                  delete(keyOrRange) {
                    if (keyOrRange && typeof keyOrRange === "object" && "lower" in keyOrRange) {
                      for (const k of Array.from(map.keys())) {
                        if (k >= keyOrRange.lower && k <= keyOrRange.upper) map.delete(k);
                      }
                    } else {
                      map.delete(keyOrRange);
                    }
                    const r = {};
                    setTimeout(() => { r.onsuccess && r.onsuccess(); }, 0);
                    return r;
                  },
                };
              },
            };
            setTimeout(() => { tx.oncomplete && tx.oncomplete(); }, 5);
            return tx;
          },
        };
        req.onsuccess && req.onsuccess();
      }, 0);
      return req;
    },
  };

  const res3 = await importSongPacks([bundle3Blob], {});
  assert.strictEqual(res3.cancelled, false);
  assert.strictEqual(res3.imported.length, 2, `Expected 2 imported, got ${JSON.stringify(res3)}`);
  assert.strictEqual(res3.failed.length, 1, `Expected 1 failed, got ${JSON.stringify(res3)}`);
  assert.strictEqual(fakeSongs.size, 2);

  // 9. Schema v1 backward-compatible stems.shifted validation + blob URL mapping
  const shiftedManifest = {
    schema_version: 1,
    song: {
      song_id: "shifted-song",
      title: "Shifted Song",
      updated_ts: 1700000000,
      has_track_a: true,
      has_track_b: false,
      has_lyrics: false,
      track_a: { key: "Eb major", files: { piano_musicxml: "track_a/piano.musicxml" } },
      stems: {
        mode: "piano",
        duration_s: 120.5,
        has_band: true,
        files: {
          vocals: "stems/vocals.mp3",
          piano: "stems/piano.mp3",
          band: "stems/band.mp3",
        },
        shifted: {
          "-3": {
            semitones: -3,
            duration_s: 120.5,
            has_band: true,
            files: {
              vocals: "stems/shift_m3/vocals.mp3",
              piano: "stems/shift_m3/piano.mp3",
              band: "stems/shift_m3/band.mp3",
            },
          },
        },
      },
    },
  };
  const validZipSet = new Set([
    "track_a/piano.musicxml",
    "stems/vocals.mp3",
    "stems/piano.mp3",
    "stems/band.mp3",
    "stems/shift_m3/vocals.mp3",
    "stems/shift_m3/piano.mp3",
    "stems/shift_m3/band.mp3",
  ]);
  const vShifted = validateManifest(shiftedManifest, validZipSet);
  assert.strictEqual(vShifted.ok, true);
  assert(vShifted.declaredPaths.includes("stems/shift_m3/vocals.mp3"), "shifted vocals must be in declaredPaths");

  // Missing shifted file must fail validation
  const missingShiftSet = new Set(Array.from(validZipSet).filter((p) => p !== "stems/shift_m3/band.mp3"));
  assert.throws(
    () => validateManifest(shiftedManifest, missingShiftSet),
    /缺少宣告的檔案/
  );

  // Path traversal inside stems.shifted must fail validation
  const badShiftManifest = JSON.parse(JSON.stringify(shiftedManifest));
  badShiftManifest.song.stems.shifted["-3"].files.vocals = "../evil.mp3";
  assert.throws(
    () => validateManifest(badShiftManifest, new Set([...validZipSet, "../evil.mp3"])),
    /不安全的檔案路徑/
  );

  // buildOfflineSongObject maps stems.shifted["-3"].urls
  const offlineShifted = buildOfflineSongObject(shiftedManifest.song, (rel) => `blob:test/${rel}`);
  assert.strictEqual(offlineShifted.stems.urls.vocals, "blob:test/stems/vocals.mp3");
  assert(offlineShifted.stems.shifted && offlineShifted.stems.shifted["-3"], "offline song must preserve stems.shifted");
  assert.strictEqual(offlineShifted.stems.shifted["-3"].urls.vocals, "blob:test/stems/shift_m3/vocals.mp3");
  assert.strictEqual(offlineShifted.stems.shifted["-3"].urls.piano, "blob:test/stems/shift_m3/piano.mp3");
  assert.strictEqual(offlineShifted.stems.shifted["-3"].urls.band, "blob:test/stems/shift_m3/band.mp3");

  // Legacy manifest without stems.shifted continues working cleanly
  const legacyManifest = JSON.parse(JSON.stringify(shiftedManifest));
  delete legacyManifest.song.stems.shifted;
  const offlineLegacy = buildOfflineSongObject(legacyManifest.song, (rel) => `blob:test/${rel}`);
  assert.strictEqual(offlineLegacy.stems.urls.vocals, "blob:test/stems/vocals.mp3");
  assert.deepStrictEqual(offlineLegacy.stems.shifted, {});

  // 10. Bundle outer/inner song_id mismatch must be rejected (cannot bypass overwrite confirmation)
  const mismatchInnerZip = makeMinimalSongZip("song-1", "Inner Song 1");
  const mismatchBundleManifest = {
    bundle_schema_version: 1,
    kind: "pianosheet_bundle",
    app_version: "2.0.0",
    exported_at: "2026-12-27T10:00:00Z",
    song_count: 1,
    songs: [
      { song_id: "spoofed-outer-id", title: "Spoofed", arcname: "packs/spoofed.pianosheet.zip", size_bytes: mismatchInnerZip.length },
    ],
  };
  const mismatchBundleBuf = buildStoredZip([
    { name: "bundle_manifest.json", data: JSON.stringify(mismatchBundleManifest) },
    { name: "packs/spoofed.pianosheet.zip", data: mismatchInnerZip },
  ]);
  const mismatchRes = await importSongPacks([new Blob([mismatchBundleBuf], { type: "application/zip" })], {});
  assert.strictEqual(mismatchRes.imported.length, 0, "Mismatched outer/inner song_id must not import");
  assert.strictEqual(mismatchRes.failed.length, 1, "Mismatched outer/inner song_id must be reported as failed");
  assert(/不一致/.test(mismatchRes.failed[0].error), `Expected mismatch error, got ${mismatchRes.failed[0].error}`);

  console.log("test_storage_adapter.js: ALL ASSERTIONS PASSED");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
