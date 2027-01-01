/* Dual-mode storage adapter for PianoStudio (Server HTTP / Offline PWA IndexedDB). */
(function (root) {
  "use strict";

  var DB_NAME = "PianoStudioOfflineDB";
  var DB_VERSION = 1;
  var STORE_SONGS = "songs";
  var STORE_ASSETS = "assets";

  var _dbPromise = null;
  var _activeBlobUrls = [];
  var _activeBlobUrlSet = new Set();
  var _activateSeq = 0;

  function isOfflinePwa() {
    return Boolean(root && root.PIANOSTUDIO_OFFLINE_PWA === true);
  }

  function isStandaloneMode() {
    if (!root) return false;
    try {
      if (root.navigator && root.navigator.standalone === true) return true;
      if (root.matchMedia && root.matchMedia("(display-mode: standalone)").matches) return true;
    } catch (_err) {
      // Ignore matchMedia errors in restricted environments
    }
    return false;
  }

  function isSafeRelativeZipPath(p) {
    if (typeof p !== "string" || p.length === 0) return false;
    if (p.indexOf("\0") !== -1) return false;
    if (p.indexOf("\\") !== -1) return false;
    if (p.charAt(0) === "/") return false;
    if (/^[A-Za-z]:/.test(p)) return false;
    var segments = p.split("/");
    for (var i = 0; i < segments.length; i++) {
      var seg = segments[i];
      if (!seg || seg === "." || seg === "..") return false;
    }
    return true;
  }

  function isSafeSongId(songId) {
    if (typeof songId !== "string" || songId.trim().length === 0) return false;
    if (songId === "." || songId === "..") return false;
    if (songId.indexOf("\0") !== -1) return false;
    if (songId.indexOf("/") !== -1 || songId.indexOf("\\") !== -1) return false;
    if (songId.indexOf("..") !== -1) return false;
    if (songId.indexOf("::") !== -1) return false;
    for (var i = 0; i < songId.length; i++) {
      var code = songId.charCodeAt(i);
      if (code < 32 || code === 127) return false;
    }
    return true;
  }

  function hasZipEntry(zipEntries, relPath) {
    if (!zipEntries) return false;
    if (typeof zipEntries.has === "function") return zipEntries.has(relPath);
    return Object.prototype.hasOwnProperty.call(zipEntries, relPath);
  }

  function _collectDeclaredPaths(song) {
    var out = [];
    function pushMap(filesMap) {
      if (!filesMap || typeof filesMap !== "object") return;
      var keys = Object.keys(filesMap);
      for (var i = 0; i < keys.length; i++) {
        var val = filesMap[keys[i]];
        if (val !== null && val !== undefined && val !== "") {
          out.push(val);
        }
      }
    }
    if (song.track_a && song.track_a.files) pushMap(song.track_a.files);
    if (song.track_b && song.track_b.files) pushMap(song.track_b.files);
    if (song.variants && typeof song.variants === "object") {
      var vkeys = Object.keys(song.variants);
      for (var i = 0; i < vkeys.length; i++) {
        var v = song.variants[vkeys[i]];
        if (v && v.files) pushMap(v.files);
      }
    }
    if (song.stems && song.stems.files) pushMap(song.stems.files);
    if (song.stems && song.stems.shifted && typeof song.stems.shifted === "object") {
      var skeys = Object.keys(song.stems.shifted);
      for (var j = 0; j < skeys.length; j++) {
        var se = song.stems.shifted[skeys[j]];
        if (se && se.files) pushMap(se.files);
      }
    }
    if (song.lyrics_file !== null && song.lyrics_file !== undefined && song.lyrics_file !== "") {
      out.push(song.lyrics_file);
    }
    return out;
  }

  function validateManifest(manifest, zipEntries) {
    if (!manifest || typeof manifest !== "object") {
      throw new Error("曲包 manifest.json 格式無效。");
    }
    if (manifest.schema_version !== 1) {
      throw new Error("不支援的曲包版本（schema_version=" + String(manifest.schema_version) + "）。");
    }
    var song = manifest.song;
    if (!song || typeof song !== "object") {
      throw new Error("曲包缺少 song 資訊。");
    }
    if (!isSafeSongId(song.song_id)) {
      throw new Error("曲包中的 song_id 不合法。");
    }
    var declared = _collectDeclaredPaths(song);
    var seen = new Set();
    var uniquePaths = [];
    for (var i = 0; i < declared.length; i++) {
      var rel = declared[i];
      if (!isSafeRelativeZipPath(rel)) {
        throw new Error("曲包包含不安全的檔案路徑：" + String(rel));
      }
      if (!hasZipEntry(zipEntries, rel)) {
        throw new Error("曲包缺少宣告的檔案：" + rel);
      }
      if (!seen.has(rel)) {
        seen.add(rel);
        uniquePaths.push(rel);
      }
    }
    return { ok: true, songId: song.song_id, declaredPaths: uniquePaths };
  }

  function resolveMusicXmlUrl(baseUrl, lyricsUrl, withLyrics, lyricsRev) {
    if (lyricsRev === undefined) lyricsRev = null;
    if (!withLyrics) return baseUrl || null;

    var baseStr = typeof baseUrl === "string" ? baseUrl : "";
    var lyrStr = typeof lyricsUrl === "string" ? lyricsUrl : "";

    if (
      isOfflinePwa() ||
      baseStr.indexOf("blob:") === 0 ||
      lyrStr.indexOf("blob:") === 0
    ) {
      return lyrStr || baseStr || null;
    }

    if (lyrStr) return lyrStr;
    if (!baseStr) return null;

    var sep = baseStr.indexOf("?") === -1 ? "?" : "&";
    var url = baseStr + sep + "lyrics=1";
    if (lyricsRev !== null && lyricsRev !== undefined && lyricsRev !== "") {
      url += "&lrev=" + encodeURIComponent(String(lyricsRev));
    }
    return url;
  }

  function resolvePdfUrl(baseUrl, lyricsUrl, withLyrics) {
    if (withLyrics && lyricsUrl) return lyricsUrl;
    return baseUrl || null;
  }

  var MAX_SINGLE_PACK_ZIP_BYTES = 512 * 1024 * 1024;
  var MAX_UNZIP_TOTAL_BYTES = 1024 * 1024 * 1024;
  var MAX_ZIP_ENTRIES = 500;
  var MAX_ZIP_COMPRESSION_RATIO = 100;
  var MAX_BUNDLE_ITEMS = 50;

  function _sanitizeSectionMeta(copy) {
    var zeroDefaultNums = ["violations_count", "vocal_octave_shift", "n_slash_chords"];
    var nullDefaultNums = ["notes_lh", "notes_rh", "rms_ratio", "bpm", "transpose_semitones", "pdf_pages", "leadsheet_pages"];
    zeroDefaultNums.forEach(function (k) {
      if (copy[k] !== undefined && copy[k] !== null) {
        var n = Number(copy[k]);
        copy[k] = Number.isFinite(n) ? n : 0;
      }
    });
    nullDefaultNums.forEach(function (k) {
      if (copy[k] !== undefined && copy[k] !== null) {
        var n = Number(copy[k]);
        copy[k] = Number.isFinite(n) ? n : null;
      }
    });
    ["key", "meter", "title"].forEach(function (k) {
      if (copy[k] !== undefined && copy[k] !== null) {
        copy[k] = String(copy[k]);
      }
    });
    return copy;
  }

  function _mapSectionWithUrls(section, urlForRelPath) {
    if (!section || typeof section !== "object") return null;
    var copy = _sanitizeSectionMeta(Object.assign({}, section));
    var urls = {};
    if (section.files && typeof section.files === "object") {
      var keys = Object.keys(section.files);
      for (var i = 0; i < keys.length; i++) {
        var k = keys[i];
        var rel = section.files[k];
        if (typeof rel === "string" && rel) {
          var mapped = urlForRelPath(rel);
          if (mapped) urls[k] = mapped;
        }
      }
    }
    copy.urls = urls;
    return copy;
  }

  function buildOfflineSongObject(songMeta, urlForRelPath) {
    var resolver = typeof urlForRelPath === "function" ? urlForRelPath : function () { return null; };
    var song = {
      song_id: songMeta.song_id,
      title: songMeta.title,
      updated_ts: songMeta.updated_ts,
      has_track_a: Boolean(songMeta.has_track_a),
      has_track_b: Boolean(songMeta.has_track_b),
      has_lyrics: Boolean(songMeta.has_lyrics),
      lyrics_revision: songMeta.lyrics_revision !== undefined ? songMeta.lyrics_revision : null,
      lyrics_grid_source: songMeta.lyrics_grid_source !== undefined ? songMeta.lyrics_grid_source : null,
      track_a: _mapSectionWithUrls(songMeta.track_a, resolver),
      track_b: _mapSectionWithUrls(songMeta.track_b, resolver),
      variants: {},
      stems: _mapSectionWithUrls(songMeta.stems, resolver),
      lyrics_file: songMeta.lyrics_file !== undefined ? songMeta.lyrics_file : null,
    };

    if (song.stems) {
      var mappedShifted = {};
      if (songMeta.stems && songMeta.stems.shifted && typeof songMeta.stems.shifted === "object") {
        var skeys = Object.keys(songMeta.stems.shifted);
        for (var j = 0; j < skeys.length; j++) {
          var sk = skeys[j];
          var mappedEntry = _mapSectionWithUrls(songMeta.stems.shifted[sk], resolver);
          if (mappedEntry) mappedShifted[sk] = mappedEntry;
        }
      }
      song.stems.shifted = mappedShifted;
    }

    if (songMeta.variants && typeof songMeta.variants === "object") {
      var vkeys = Object.keys(songMeta.variants);
      for (var i = 0; i < vkeys.length; i++) {
        var vk = vkeys[i];
        song.variants[vk] = _mapSectionWithUrls(songMeta.variants[vk], resolver);
      }
    }
    return song;
  }

  function _guessMimeType(relPath) {
    var lower = String(relPath || "").toLowerCase();
    if (lower.endsWith(".mp3")) return "audio/mpeg";
    if (lower.endsWith(".wav")) return "audio/wav";
    if (lower.endsWith(".musicxml") || lower.endsWith(".xml")) return "application/xml";
    if (lower.endsWith(".pdf")) return "application/pdf";
    if (lower.endsWith(".json")) return "application/json";
    if (lower.endsWith(".mid") || lower.endsWith(".midi")) return "audio/midi";
    return "application/octet-stream";
  }

  function _assetKey(songId, relPath) {
    return songId + "::" + relPath;
  }

  function _openDb() {
    if (_dbPromise) return _dbPromise;
    _dbPromise = new Promise(function (resolve, reject) {
      if (!root || !root.indexedDB) {
        reject(new Error("此瀏覽器不支援 IndexedDB 離線儲存。"));
        return;
      }
      var req = root.indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = function (evt) {
        var db = evt.target.result;
        if (!db.objectStoreNames.contains(STORE_SONGS)) {
          db.createObjectStore(STORE_SONGS, { keyPath: "song_id" });
        }
        if (!db.objectStoreNames.contains(STORE_ASSETS)) {
          db.createObjectStore(STORE_ASSETS);
        }
      };
      req.onsuccess = function () {
        resolve(req.result);
      };
      req.onerror = function () {
        _dbPromise = null;
        reject(req.error || new Error("無法開啟離線資料庫。"));
      };
    });
    return _dbPromise;
  }

  function _reqToPromise(req) {
    return new Promise(function (resolve, reject) {
      req.onsuccess = function () { resolve(req.result); };
      req.onerror = function () { reject(req.error || new Error("IndexedDB 操作失敗。")); };
    });
  }

  function _deleteAssetsForSongInTx(assetStore, songId) {
    return new Promise(function (resolve, reject) {
      var prefix = songId + "::";
      var range = root.IDBKeyRange.bound(prefix, prefix + "\uffff");
      var req = assetStore.delete(range);
      req.onsuccess = function () { resolve(); };
      req.onerror = function () { reject(req.error || new Error("清理舊檔案失敗。")); };
    });
  }

  function requestPersistentStorage() {
    if (!root || !root.navigator || !root.navigator.storage || !root.navigator.storage.persist) {
      return Promise.resolve(false);
    }
    return root.navigator.storage.persist().catch(function () { return false; });
  }

  function getStorageUsage() {
    if (!root || !root.navigator || !root.navigator.storage || !root.navigator.storage.estimate) {
      return Promise.resolve(null);
    }
    return root.navigator.storage.estimate().then(function (est) {
      return {
        usedBytes: typeof est.usage === "number" ? est.usage : 0,
        quotaBytes: typeof est.quota === "number" ? est.quota : 0,
      };
    }).catch(function () {
      return null;
    });
  }

  function listSongs() {
    if (!isOfflinePwa()) {
      return root.fetch("/api/songs").then(function (resp) {
        if (!resp.ok) throw new Error("無法取得曲庫列表。");
        return resp.json();
      }).then(function (data) {
        return Array.isArray(data && data.songs) ? data.songs : [];
      });
    }
    return _openDb().then(function (db) {
      var tx = db.transaction(STORE_SONGS, "readonly");
      return _reqToPromise(tx.objectStore(STORE_SONGS).getAll());
    }).then(function (songs) {
      songs.sort(function (a, b) {
        return (Number(b && b.updated_ts) || 0) - (Number(a && a.updated_ts) || 0);
      });
      return songs;
    });
  }

  function deleteSong(songId) {
    if (!isOfflinePwa()) {
      return root.fetch("/api/songs/" + encodeURIComponent(songId), { method: "DELETE" }).then(function (resp) {
        if (!resp.ok) throw new Error("刪除歌曲失敗。");
      });
    }
    return _openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction([STORE_SONGS, STORE_ASSETS], "readwrite");
        var songStore = tx.objectStore(STORE_SONGS);
        var assetStore = tx.objectStore(STORE_ASSETS);
        songStore.delete(songId);
        _deleteAssetsForSongInTx(assetStore, songId).catch(function (err) {
          try { tx.abort(); } catch (_e) {}
          reject(err);
        });
        tx.oncomplete = function () { resolve(); };
        tx.onerror = function () { reject(tx.error || new Error("刪除離線歌曲失敗。")); };
        tx.onabort = function () { reject(tx.error || new Error("刪除離線歌曲已中止。")); };
      });
    });
  }

  function revokeActiveSongAssets() {
    _activateSeq += 1;
    for (var i = 0; i < _activeBlobUrls.length; i++) {
      var u = _activeBlobUrls[i];
      if (_activeBlobUrlSet.has(u)) {
        try {
          if (root && root.URL && root.URL.revokeObjectURL) {
            root.URL.revokeObjectURL(u);
          }
        } catch (_err) {
          // Ignore revoke errors
        }
        _activeBlobUrlSet.delete(u);
      }
    }
    _activeBlobUrls = [];
    _activeBlobUrlSet.clear();
  }

  function getActiveBlobUrlSet() {
    return new Set(_activeBlobUrlSet);
  }

  function activateSongAssets(song) {
    revokeActiveSongAssets();
    if (!song || !isOfflinePwa()) {
      return Promise.resolve(song);
    }
    var seq = _activateSeq;
    var songId = song.song_id;
    var paths = _collectDeclaredPaths(song);
    var seen = new Set();
    var uniquePaths = [];
    for (var i = 0; i < paths.length; i++) {
      if (!seen.has(paths[i])) {
        seen.add(paths[i]);
        uniquePaths.push(paths[i]);
      }
    }

    return _openDb().then(function (db) {
      var tx = db.transaction(STORE_ASSETS, "readonly");
      var store = tx.objectStore(STORE_ASSETS);
      var urlMap = {};
      var created = [];

      var promises = uniquePaths.map(function (rel) {
        return _reqToPromise(store.get(_assetKey(songId, rel))).then(function (blob) {
          if (blob instanceof Blob) {
            var typedBlob = blob.type ? blob : new Blob([blob], { type: _guessMimeType(rel) });
            var objUrl = root.URL.createObjectURL(typedBlob);
            urlMap[rel] = objUrl;
            created.push(objUrl);
          }
        });
      });

      return Promise.all(promises).then(function () {
        if (seq !== _activateSeq) {
          for (var j = 0; j < created.length; j++) {
            try {
              if (root && root.URL && root.URL.revokeObjectURL) {
                root.URL.revokeObjectURL(created[j]);
              }
            } catch (_err) {
              // Ignore revoke errors
            }
          }
          return null;
        }
        _activeBlobUrls = created;
        _activeBlobUrlSet = new Set(created);
        return buildOfflineSongObject(song, function (rel) {
          return urlMap[rel] || null;
        });
      });
    });
  }

  function getSyncMapUrl(song, trackKey, variantKey) {
    if (!song) return null;
    if (isOfflinePwa()) {
      if (variantKey && song.variants && song.variants[variantKey] && song.variants[variantKey].urls) {
        return song.variants[variantKey].urls.sync_map || null;
      }
      if (trackKey === "track-b" || trackKey === "track_b") {
        return (song.track_b && song.track_b.urls && song.track_b.urls.sync_map) || null;
      }
      return (song.track_a && song.track_a.urls && song.track_a.urls.sync_map) || null;
    }

    if (variantKey) {
      return "/api/sync-map/variants/" + encodeURIComponent(song.song_id) + "/" + encodeURIComponent(variantKey);
    }
    var seg = trackKey === "track_b" || trackKey === "track-b" ? "track-b" : "track-a";
    return "/api/sync-map/" + seg + "/" + encodeURIComponent(song.song_id);
  }

  function loadSyncMap(url) {
    if (!url) return Promise.resolve(null);
    return root.fetch(url).then(function (resp) {
      if (!resp.ok) return null;
      return resp.json();
    }).catch(function () {
      return null;
    });
  }

  function loadLyrics(songId) {
    if (!songId) return Promise.resolve(null);
    if (!isOfflinePwa()) {
      return root.fetch("/api/lyrics/" + encodeURIComponent(songId)).then(function (resp) {
        if (!resp.ok) return null;
        return resp.json();
      }).catch(function () {
        return null;
      });
    }
    return _openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction([STORE_SONGS, STORE_ASSETS], "readonly");
        var settled = false;
        var fail = function (err) {
          if (settled) return;
          settled = true;
          reject(err || new Error("讀取離線歌詞失敗。"));
        };
        tx.onerror = function () { fail(tx.error); };
        tx.onabort = function () { fail(tx.error); };
        var songReq = tx.objectStore(STORE_SONGS).get(songId);
        songReq.onerror = function () { fail(songReq.error); };
        songReq.onsuccess = function () {
          var song = songReq.result;
          if (!song || !song.lyrics_file) {
            if (!settled) {
              settled = true;
              resolve(null);
            }
            return;
          }
          var assetReq = tx.objectStore(STORE_ASSETS).get(_assetKey(songId, song.lyrics_file));
          assetReq.onerror = function () { fail(assetReq.error); };
          assetReq.onsuccess = function () {
            if (!settled) {
              settled = true;
              resolve(assetReq.result || null);
            }
          };
        };
      });
    }).then(function (blob) {
      if (!blob) return null;
      return blob.text().then(function (txt) {
        return JSON.parse(txt);
      });
    });
  }

  function _unzipBuffer(uint8) {
    return new Promise(function (resolve, reject) {
      if (!root || !root.fflate || typeof root.fflate.unzip !== "function") {
        reject(new Error("缺少解壓縮元件（fflate），請重新整理頁面。"));
        return;
      }
      var entryCount = 0;
      var totalUncompressed = 0;
      var limitErr = null;
      root.fflate.unzip(
        uint8,
        {
          filter: function (file) {
            if (limitErr) return false;
            entryCount += 1;
            if (entryCount > MAX_ZIP_ENTRIES) {
              limitErr = new Error("曲包檔案數量超過安全上限。");
              return false;
            }
            var origSize = Number(file && file.originalSize) || 0;
            var compSize = Number(file && file.size) || 0;
            if (origSize > 1024 * 1024 && (compSize === 0 || origSize / compSize > MAX_ZIP_COMPRESSION_RATIO)) {
              limitErr = new Error("曲包壓縮比率異常，已拒絕解壓。");
              return false;
            }
            totalUncompressed += origSize;
            if (totalUncompressed > MAX_UNZIP_TOTAL_BYTES) {
              limitErr = new Error("曲包解壓後總大小超過安全上限。");
              return false;
            }
            return true;
          },
        },
        function (err, data) {
          if (limitErr) {
            reject(limitErr);
            return;
          }
          if (err) {
            reject(new Error("曲包檔案損毀或無法解壓縮。"));
            return;
          }
          var out = data || {};
          var keys = Object.keys(out);
          if (keys.length > MAX_ZIP_ENTRIES) {
            reject(new Error("曲包檔案數量超過安全上限。"));
            return;
          }
          var actualBytes = 0;
          for (var i = 0; i < keys.length; i++) {
            actualBytes += (out[keys[i]] && out[keys[i]].byteLength) || 0;
            if (actualBytes > MAX_UNZIP_TOTAL_BYTES) {
              reject(new Error("曲包解壓後總大小超過安全上限。"));
              return;
            }
          }
          resolve(out);
        }
      );
    });
  }

  function _decodeUtf8(bytes) {
    return new TextDecoder("utf-8").decode(bytes);
  }

  function _importSingleSongPack(file, opts) {
    opts = opts || {};
    var onProgress = typeof opts.onProgress === "function" ? opts.onProgress : function () {};
    var onConfirmOverwrite = typeof opts.onConfirmOverwrite === "function" ? opts.onConfirmOverwrite : null;
    var expectedSongId = opts.expectedSongId ? String(opts.expectedSongId) : null;
    var skipOverwriteCheck = Boolean(opts.skipOverwriteCheck);

    if (!file || typeof file.arrayBuffer !== "function") {
      return Promise.reject(new Error("請選擇有效的 .pianosheet.zip 曲包檔案。"));
    }
    if ((Number(file.size) || 0) > MAX_SINGLE_PACK_ZIP_BYTES) {
      return Promise.reject(new Error("曲包檔案超過單檔大小上限。"));
    }

    onProgress("讀取曲包檔案…", 10);
    return file.arrayBuffer().then(function (buf) {
      onProgress("解壓縮曲包內容…", 30);
      return _unzipBuffer(new Uint8Array(buf));
    }).then(function (entries) {
      var manifestBytes = entries["manifest.json"];
      if (!manifestBytes) {
        throw new Error("曲包缺少 manifest.json，無法匯入。");
      }
      var manifest;
      try {
        manifest = JSON.parse(_decodeUtf8(manifestBytes));
      } catch (_err) {
        throw new Error("曲包 manifest.json JSON 格式錯誤。");
      }
      var validated = validateManifest(manifest, entries);
      var songMeta = manifest.song;
      var songId = validated.songId;
      if (expectedSongId && songId !== expectedSongId) {
        throw new Error("合輯項目曲目 ID（" + expectedSongId + "）與內部 manifest（" + songId + "）不一致。");
      }

      onProgress("檢查本機曲庫…", 50);
      return _openDb().then(function (db) {
        if (skipOverwriteCheck && (!expectedSongId || songId === expectedSongId)) {
          return { db: db, songMeta: songMeta, declaredPaths: validated.declaredPaths, entries: entries };
        }
        var checkTx = db.transaction(STORE_SONGS, "readonly");
        return _reqToPromise(checkTx.objectStore(STORE_SONGS).get(songId)).then(function (existing) {
          if (existing && onConfirmOverwrite) {
            return Promise.resolve(onConfirmOverwrite(songMeta.title || songId)).then(function (ok) {
              if (!ok) {
                var cancelErr = new Error("已取消覆蓋匯入。");
                cancelErr.cancelled = true;
                throw cancelErr;
              }
              return { db: db, songMeta: songMeta, declaredPaths: validated.declaredPaths, entries: entries };
            });
          }
          return { db: db, songMeta: songMeta, declaredPaths: validated.declaredPaths, entries: entries };
        });
      });
    }).then(function (ctx) {
      onProgress("寫入離線曲庫…", 75);
      var songRecord = buildOfflineSongObject(ctx.songMeta, function () { return null; });
      // Keep raw `files` maps in IndexedDB so activateSongAssets can recreate Blob URLs later.
      if (songRecord.track_a) delete songRecord.track_a.urls;
      if (songRecord.track_b) delete songRecord.track_b.urls;
      if (songRecord.stems) {
        delete songRecord.stems.urls;
        if (songRecord.stems.shifted && typeof songRecord.stems.shifted === "object") {
          Object.keys(songRecord.stems.shifted).forEach(function (sk) {
            if (songRecord.stems.shifted[sk]) delete songRecord.stems.shifted[sk].urls;
          });
        }
      }
      if (songRecord.variants) {
        Object.keys(songRecord.variants).forEach(function (vk) {
          if (songRecord.variants[vk]) delete songRecord.variants[vk].urls;
        });
      }

      return new Promise(function (resolve, reject) {
        var tx = ctx.db.transaction([STORE_SONGS, STORE_ASSETS], "readwrite");
        var songStore = tx.objectStore(STORE_SONGS);
        var assetStore = tx.objectStore(STORE_ASSETS);
        var songId = songRecord.song_id;

        var prefix = songId + "::";
        var range = root.IDBKeyRange.bound(prefix, prefix + "\uffff");
        var delReq = assetStore.delete(range);
        delReq.onsuccess = function () {
          try {
            for (var i = 0; i < ctx.declaredPaths.length; i++) {
              var rel = ctx.declaredPaths[i];
              var bytes = ctx.entries[rel];
              var blob = new Blob([bytes], { type: _guessMimeType(rel) });
              assetStore.put(blob, _assetKey(songId, rel));
            }
            songStore.put(songRecord);
          } catch (err) {
            try { tx.abort(); } catch (_e) {}
            reject(err);
          }
        };
        delReq.onerror = function () {
          try { tx.abort(); } catch (_e) {}
          reject(delReq.error || new Error("清理舊檔案失敗。"));
        };

        tx.oncomplete = function () {
          onProgress("匯入完成", 100);
          resolve(songRecord);
        };
        tx.onerror = function () {
          reject(tx.error || new Error("寫入離線資料庫失敗，可能儲存空間不足。"));
        };
        tx.onabort = function () {
          reject(tx.error || new Error("寫入離線資料庫已中止。"));
        };
      });
    });
  }

  function _invalidPackZipError() {
    return new Error("無法解析曲包檔案結尾（非有效的 ZIP 檔案）。");
  }

  function parseEocd32(tailBytes, fileSize) {
    if (!tailBytes || tailBytes.length < 22) {
      throw _invalidPackZipError();
    }
    var dv = new DataView(tailBytes.buffer, tailBytes.byteOffset, tailBytes.byteLength);
    for (var i = tailBytes.length - 22; i >= 0; i--) {
      if (
        tailBytes[i] !== 0x50 ||
        tailBytes[i + 1] !== 0x4b ||
        tailBytes[i + 2] !== 0x05 ||
        tailBytes[i + 3] !== 0x06
      ) {
        continue;
      }
      var commentLen = dv.getUint16(i + 20, true);
      if (i + 22 + commentLen !== tailBytes.length) {
        continue;
      }
      var diskEntries = dv.getUint16(i + 8, true);
      var entryCount = dv.getUint16(i + 10, true);
      var cdSize = dv.getUint32(i + 12, true);
      var cdOffset = dv.getUint32(i + 16, true);
      if (
        diskEntries === 0xffff ||
        entryCount === 0xffff ||
        cdSize === 0xffffffff ||
        cdOffset === 0xffffffff
      ) {
        throw new Error("此合輯檔超過單檔上限，請在電腦端分批傳送。");
      }
      if (cdOffset + cdSize > fileSize) {
        throw _invalidPackZipError();
      }
      return {
        entryCount: entryCount,
        cdSize: cdSize,
        cdOffset: cdOffset,
      };
    }
    throw _invalidPackZipError();
  }

  function parseCentralDirectory32(cdBytes, expectedEntries) {
    var entries = [];
    var dv = new DataView(cdBytes.buffer, cdBytes.byteOffset, cdBytes.byteLength);
    var pos = 0;
    while (entries.length < expectedEntries && pos + 46 <= cdBytes.length) {
      if (dv.getUint32(pos, true) !== 0x02014b50) {
        throw _invalidPackZipError();
      }
      var method = dv.getUint16(pos + 10, true);
      var compressedSize = dv.getUint32(pos + 20, true);
      var uncompressedSize = dv.getUint32(pos + 24, true);
      var fnLen = dv.getUint16(pos + 28, true);
      var extraLen = dv.getUint16(pos + 30, true);
      var commentLen = dv.getUint16(pos + 32, true);
      var localHeaderOffset = dv.getUint32(pos + 42, true);
      if (
        compressedSize === 0xffffffff ||
        uncompressedSize === 0xffffffff ||
        localHeaderOffset === 0xffffffff
      ) {
        throw new Error("此合輯檔超過單檔上限，請在電腦端分批傳送。");
      }
      if (pos + 46 + fnLen + extraLen + commentLen > cdBytes.length) {
        throw _invalidPackZipError();
      }
      var name = _decodeUtf8(cdBytes.subarray(pos + 46, pos + 46 + fnLen));
      entries.push({
        name: name,
        method: method,
        compressedSize: compressedSize,
        uncompressedSize: uncompressedSize,
        localHeaderOffset: localHeaderOffset,
      });
      pos += 46 + fnLen + extraLen + commentLen;
    }
    return entries;
  }

  function parseLocalHeaderDataOffset(lhBytes, localHeaderOffset) {
    if (!lhBytes || lhBytes.length < 30) {
      throw new Error("曲包內部標頭損毀。");
    }
    var dv = new DataView(lhBytes.buffer, lhBytes.byteOffset, lhBytes.byteLength);
    if (dv.getUint32(0, true) !== 0x04034b50) {
      throw new Error("曲包內部標頭損毀。");
    }
    var fnLen = dv.getUint16(26, true);
    var extraLen = dv.getUint16(28, true);
    return localHeaderOffset + 30 + fnLen + extraLen;
  }

  async function inspectPackZip(blob) {
    var fileSize = Number(blob && blob.size) || 0;
    if (fileSize < 22) {
      throw _invalidPackZipError();
    }
    var tailStart = Math.max(0, fileSize - 65557);
    var tailBuf = await blob.slice(tailStart, fileSize).arrayBuffer();
    var eocd = parseEocd32(new Uint8Array(tailBuf), fileSize);
    var cdBuf = await blob.slice(eocd.cdOffset, eocd.cdOffset + eocd.cdSize).arrayBuffer();
    var entries = parseCentralDirectory32(new Uint8Array(cdBuf), eocd.entryCount);
    if (entries.length > MAX_ZIP_ENTRIES) {
      throw new Error("曲包檔案數量超過安全上限。");
    }

    var bmEntry = null;
    for (var k = 0; k < entries.length; k++) {
      if (entries[k].name === "bundle_manifest.json") {
        bmEntry = entries[k];
        break;
      }
    }
    if (!bmEntry) {
      var totalUncomp = 0;
      for (var u = 0; u < entries.length; u++) {
        var ent = entries[u];
        var origSz = Number(ent.uncompressedSize) || 0;
        var compSz = Number(ent.compressedSize) || 0;
        if (origSz > 1024 * 1024 && (compSz === 0 || origSz / compSz > MAX_ZIP_COMPRESSION_RATIO)) {
          throw new Error("曲包壓縮比率異常，已拒絕匯入。");
        }
        totalUncomp += origSz;
        if (totalUncomp > MAX_UNZIP_TOTAL_BYTES) {
          throw new Error("曲包解壓後總大小超過安全上限。");
        }
      }
      var hasSingleManifest = entries.some(function (entry) {
        return entry.name === "manifest.json";
      });
      if (hasSingleManifest) {
        return { kind: "single" };
      }
      throw new Error("曲包缺少 manifest.json 或 bundle_manifest.json，無法匯入。");
    }
    if (bmEntry.method !== 0 || bmEntry.compressedSize !== bmEntry.uncompressedSize) {
      throw new Error("bundle_manifest.json 必須以未壓縮格式儲存。");
    }
    var lhBuf = await blob.slice(bmEntry.localHeaderOffset, bmEntry.localHeaderOffset + 30).arrayBuffer();
    var dataOff = parseLocalHeaderDataOffset(new Uint8Array(lhBuf), bmEntry.localHeaderOffset);
    var manifestBuf = await blob.slice(dataOff, dataOff + bmEntry.compressedSize).arrayBuffer();
    var manifest = JSON.parse(_decodeUtf8(new Uint8Array(manifestBuf)));
    if (
      !manifest ||
      manifest.kind !== "pianosheet_bundle" ||
      manifest.bundle_schema_version !== 1 ||
      !Array.isArray(manifest.songs)
    ) {
      throw new Error("合輯 manifest 格式無效。");
    }
    if (manifest.songs.length > MAX_BUNDLE_ITEMS) {
      throw new Error("合輯曲目數量超過上限。");
    }
    var entryMap = Object.create(null);
    entries.forEach(function (entry) {
      entryMap[entry.name] = entry;
    });
    var resolvedEntries = [];
    for (var i = 0; i < manifest.songs.length; i++) {
      var item = manifest.songs[i];
      var cdEntry = item && entryMap[item.arcname];
      if (!cdEntry || cdEntry.method !== 0 || cdEntry.compressedSize !== cdEntry.uncompressedSize) {
        throw new Error("合輯中缺少曲包或曲包格式不受支援。");
      }
      resolvedEntries.push({
        songId: item.song_id,
        title: item.title || item.song_id,
        arcname: item.arcname,
        sizeBytes: cdEntry.compressedSize,
        localHeaderOffset: cdEntry.localHeaderOffset,
        compressedSize: cdEntry.compressedSize,
      });
    }
    return {
      kind: "bundle",
      manifest: manifest,
      entries: resolvedEntries,
    };
  }

  function _makeSingleGetter(targetFile) {
    return async function () {
      return targetFile;
    };
  }

  function _makeBundleSliceGetter(outerFile, entry) {
    return async function () {
      var lhBuf = await outerFile.slice(entry.localHeaderOffset, entry.localHeaderOffset + 30).arrayBuffer();
      var dataOff = parseLocalHeaderDataOffset(new Uint8Array(lhBuf), entry.localHeaderOffset);
      return outerFile.slice(dataOff, dataOff + entry.compressedSize, "application/zip");
    };
  }

  async function importSongPacks(fileList, opts) {
    opts = opts || {};
    var files;
    if (!fileList) {
      files = [];
    } else if (Array.isArray(fileList)) {
      files = fileList.slice();
    } else if (typeof fileList.length === "number") {
      files = Array.prototype.slice.call(fileList);
    } else {
      files = [fileList];
    }

    var queue = [];
    var failed = [];
    var imported = [];
    var existingIds = new Set();

    for (var f = 0; f < files.length; f++) {
      var file = files[f];
      try {
        var info = await inspectPackZip(file);
        if (info.kind === "single") {
          queue.push({
            kind: "single",
            name: file.name || "曲包",
            songId: null,
            title: file.name || "曲包",
            getBlob: _makeSingleGetter(file),
          });
        } else if (info.kind === "bundle") {
          for (var j = 0; j < info.entries.length; j++) {
            var entry = info.entries[j];
            queue.push({
              kind: "bundle_item",
              name: entry.title || entry.songId,
              songId: entry.songId,
              title: entry.title || entry.songId,
              getBlob: _makeBundleSliceGetter(file, entry),
            });
          }
        }
      } catch (err) {
        failed.push({
          name: file && file.name ? file.name : "曲包",
          error: err && err.message ? err.message : String(err),
        });
      }
    }

    if (queue.length > 0) {
      try {
        var db = await _openDb();
        var store = db.transaction(STORE_SONGS, "readonly").objectStore(STORE_SONGS);
        var existingRecords = await _reqToPromise(store.getAll());
        (existingRecords || []).forEach(function (record) {
          if (record && record.song_id) existingIds.add(String(record.song_id));
        });
      } catch (_err) {
        // Individual imports remain responsible for reporting IndexedDB errors.
      }

      var dupTitles = [];
      var duplicateIds = new Set();
      queue.forEach(function (item) {
        if (item.songId && existingIds.has(String(item.songId))) {
          duplicateIds.add(String(item.songId));
          var title = item.title || item.name || String(item.songId);
          if (dupTitles.indexOf(title) === -1) dupTitles.push(title);
        }
      });

      var batchOverwriteApproved = false;
      if (dupTitles.length >= 2) {
        var confirmBatch =
          typeof opts.onConfirmBatchOverwrite === "function"
            ? opts.onConfirmBatchOverwrite
            : opts.onConfirmOverwrite;
        var approved = typeof confirmBatch === "function" ? await confirmBatch(dupTitles) : true;
        if (!approved) {
          return { imported: [], failed: failed, cancelled: true };
        }
        batchOverwriteApproved = true;
      }

      for (var i = 0; i < queue.length; i++) {
        var item = queue[i];
        if (typeof opts.onProgress === "function") {
          opts.onProgress(
            "正在匯入 (" + (i + 1) + "/" + queue.length + ")：" + item.title + "…",
            Math.round((i / queue.length) * 100)
          );
        }
        try {
          var subBlob = await item.getBlob();
          var rec = await _importSingleSongPack(subBlob, {
            onProgress: function () {},
            onConfirmOverwrite: opts.onConfirmOverwrite,
            expectedSongId: item.songId || null,
            skipOverwriteCheck: Boolean(batchOverwriteApproved && item.songId && duplicateIds.has(String(item.songId))),
          });
          imported.push(rec);
        } catch (err) {
          if (err && err.cancelled) {
            if (queue.length === 1) {
              return { imported: imported, failed: failed, cancelled: true };
            }
            continue;
          }
          failed.push({
            name: item.title || item.name,
            error: err && err.message ? err.message : String(err),
          });
        }
      }
    }

    return {
      imported: imported,
      failed: failed,
      cancelled: false,
    };
  }

  async function importSongPack(file, opts) {
    var info = await inspectPackZip(file);
    if (info.kind === "bundle") {
      return importSongPacks([file], opts);
    }
    return _importSingleSongPack(file, opts);
  }

  function createWakeLockController(nav) {
    var sentinel = null;
    var pending = null;
    var generation = 0;

    function isSupported() {
      return Boolean(nav && nav.wakeLock && typeof nav.wakeLock.request === "function");
    }

    function isActive() {
      return Boolean(sentinel && !sentinel.released);
    }

    function acquire() {
      if (!isSupported()) return Promise.resolve(false);
      if (isActive()) return Promise.resolve(true);
      if (pending) return pending;
      var myGen = generation;
      try {
        pending = Promise.resolve(nav.wakeLock.request("screen")).then(
          function (s) {
            pending = null;
            if (!s) return false;
            if (myGen !== generation) {
              if (typeof s.release === "function") {
                try {
                  Promise.resolve(s.release()).catch(function () {});
                } catch (_e) {}
              }
              return false;
            }
            sentinel = s;
            if (typeof s.addEventListener === "function") {
              s.addEventListener("release", function () {
                if (sentinel === s) sentinel = null;
              });
            }
            return true;
          },
          function () {
            pending = null;
            sentinel = null;
            return false;
          }
        );
        return pending;
      } catch (_err) {
        pending = null;
        sentinel = null;
        return Promise.resolve(false);
      }
    }

    function release() {
      generation += 1;
      pending = null;
      var s = sentinel;
      sentinel = null;
      if (!s || typeof s.release !== "function") {
        return Promise.resolve(false);
      }
      try {
        return Promise.resolve(s.release()).then(
          function () {
            return true;
          },
          function () {
            return false;
          }
        );
      } catch (_err) {
        return Promise.resolve(false);
      }
    }

    return {
      isSupported: isSupported,
      isActive: isActive,
      acquire: acquire,
      release: release,
    };
  }

  function shouldFallbackStemMedia(opts) {
    if (!opts || typeof opts !== "object") return true;
    if (opts.playRejected) return true;
    var minAdv =
      typeof opts.minAdvanceSec === "number" && Number.isFinite(opts.minAdvanceSec)
        ? opts.minAdvanceSec
        : 0.02;
    var start = Number(opts.startTime);
    var cur = Number(opts.currentTimeAfterDelay);
    if (!Number.isFinite(start) || !Number.isFinite(cur)) return true;
    return cur - start < minAdv;
  }

  var api = {
    isOfflinePwa: isOfflinePwa,
    isStandaloneMode: isStandaloneMode,
    requestPersistentStorage: requestPersistentStorage,
    getStorageUsage: getStorageUsage,
    listSongs: listSongs,
    deleteSong: deleteSong,
    activateSongAssets: activateSongAssets,
    revokeActiveSongAssets: revokeActiveSongAssets,
    getActiveBlobUrlSet: getActiveBlobUrlSet,
    getSyncMapUrl: getSyncMapUrl,
    loadSyncMap: loadSyncMap,
    loadLyrics: loadLyrics,
    resolveMusicXmlUrl: resolveMusicXmlUrl,
    resolvePdfUrl: resolvePdfUrl,
    parseEocd32: parseEocd32,
    parseCentralDirectory32: parseCentralDirectory32,
    parseLocalHeaderDataOffset: parseLocalHeaderDataOffset,
    inspectPackZip: inspectPackZip,
    importSongPack: importSongPack,
    importSongPacks: importSongPacks,
    createWakeLockController: createWakeLockController,
    shouldFallbackStemMedia: shouldFallbackStemMedia,
  };

  if (root) {
    root.PianoStorage = api;
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      isSafeRelativeZipPath: isSafeRelativeZipPath,
      validateManifest: validateManifest,
      resolveMusicXmlUrl: resolveMusicXmlUrl,
      resolvePdfUrl: resolvePdfUrl,
      buildOfflineSongObject: buildOfflineSongObject,
      parseEocd32: parseEocd32,
      parseCentralDirectory32: parseCentralDirectory32,
      parseLocalHeaderDataOffset: parseLocalHeaderDataOffset,
      inspectPackZip: inspectPackZip,
      importSongPack: importSongPack,
      importSongPacks: importSongPacks,
      createWakeLockController: createWakeLockController,
      shouldFallbackStemMedia: shouldFallbackStemMedia,
    };
  }
})(typeof window !== "undefined" ? window : globalThis);
