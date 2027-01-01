/* Zero-dependency UMD WebAudio sparse-sampled piano engine for PianoStudio.
 * Plays MuseScore-sampled anchor notes (MIDI 21..108, every 3 semitones)
 * for single-hand mute/solo practice at any speed without pitch distortion.
 */
(function (root, factory) {
  var api = factory(root);
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  if (root && typeof root === "object") {
    root.PianoSampler = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  "use strict";

  var capturedScriptBaseUrl = null;
  if (root && root.document && root.document.currentScript && root.document.currentScript.src) {
    capturedScriptBaseUrl = root.document.currentScript.src;
  } else if (root && root.location && root.location.href) {
    capturedScriptBaseUrl = root.location.href;
  }

  function selectNearestSample(targetMidi, anchorMidis) {
    if (!Array.isArray(anchorMidis) || anchorMidis.length === 0) {
      throw new Error("anchorMidis must be a non-empty array");
    }
    var best = anchorMidis[0];
    var bestDistance = Math.abs(targetMidi - best);
    for (var i = 1; i < anchorMidis.length; i++) {
      var anchor = anchorMidis[i];
      var distance = Math.abs(targetMidi - anchor);
      if (distance < bestDistance || (distance === bestDistance && anchor > best)) {
        best = anchor;
        bestDistance = distance;
      }
    }
    return {
      anchorMidi: best,
      playbackRate: Math.pow(2, (targetMidi - best) / 12),
    };
  }

  function filterNotesByHandMode(notes, handMode) {
    var list = Array.isArray(notes) ? notes : [];
    if (handMode === "lh") {
      return list.filter(function (n) {
        return n && n.hand === "LH";
      });
    }
    if (handMode === "rh") {
      return list.filter(function (n) {
        return n && n.hand === "RH";
      });
    }
    return list.slice();
  }

  function wnToPianoSec(wn, bpm) {
    var safeBpm = bpm && Number.isFinite(bpm) && bpm > 0 ? bpm : 120;
    return Math.max(0, (Number(wn) || 0) * (240 / safeBpm));
  }

  function collectNotesInWindow(notes, bpm, fromSec, toSec, startIdx) {
    var list = Array.isArray(notes) ? notes : [];
    var idx = Math.max(0, (startIdx === undefined ? 0 : startIdx) | 0);
    var due = [];

    while (idx < list.length) {
      var s0 = wnToPianoSec(list[idx].wnStart, bpm);
      if (s0 < fromSec - 1e-6) {
        idx++;
        continue;
      }
      break;
    }

    while (idx < list.length) {
      var startSec = wnToPianoSec(list[idx].wnStart, bpm);
      if (!(startSec < toSec)) {
        break;
      }
      due.push({
        note: list[idx],
        startSec: startSec,
        endSec: wnToPianoSec(list[idx].wnEnd, bpm),
      });
      idx++;
    }

    return { due: due, nextIdx: idx };
  }

  function resolveBankUrls(scriptBaseUrl, bankFilename) {
    var fname = bankFilename === undefined ? "piano_bank.bin" : bankFilename;
    var base = scriptBaseUrl || capturedScriptBaseUrl;
    if (!base && root && root.location && root.location.href) {
      base = root.location.href;
    }
    return {
      manifestUrl: new URL("./samples/piano/manifest.json", base).href,
      bankUrl: new URL("./samples/piano/" + fname, base).href,
    };
  }

  function createSamplerPlayer(options) {
    options = options || {};

    var schedulerIntervalMs = options.schedulerIntervalMs === undefined ? 25 : options.schedulerIntervalMs;
    var lookaheadSec = options.lookaheadSec === undefined ? 0.12 : options.lookaheadSec;
    var maxVoices = options.maxVoices === undefined ? 48 : options.maxVoices;
    var fetchFn = options.fetchFn || (root && root.fetch ? root.fetch.bind(root) : null);

    var audioCtx = null;
    var masterGain = null;
    var compressor = null;
    var outputCtx = null;

    var sampleMap = new Map();
    var anchorMidis = [];
    var loaded = false;
    var loadPromise = null;
    var loadGeneration = 0;

    var activeNotes = [];
    var bpm = 120;
    var rate = 1.0;
    var offsetSec = 0;
    var durationSec = 0;
    var startCtxTime = 0;
    var scheduledUpToSec = 0;
    var nextIdx = 0;
    var playing = false;
    var timer = null;
    var onEnded = null;
    var seq = 0;
    var activeVoices = [];

    function buildOutputChain(ctx) {
      if (outputCtx === ctx && masterGain && compressor) {
        return;
      }
      masterGain = ctx.createGain();
      // Match FluidSynth piano.wav perceived loudness (~0.04-0.07 RMS) so switching
      // between 雙手 (piano.wav) and 只聽左/右手 / 主旋律譜 (pianoSampler) has no volume jump.
      masterGain.gain.value = 0.38;

      compressor = ctx.createDynamicsCompressor();
      compressor.threshold.value = -12;
      compressor.knee.value = 12;
      compressor.ratio.value = 4;
      compressor.attack.value = 0.003;
      compressor.release.value = 0.15;

      masterGain.connect(compressor);
      compressor.connect(ctx.destination);
      outputCtx = ctx;
    }

    function getResponseJson(response) {
      if (!response || response.ok === false) {
        throw new Error("Failed to load piano sample manifest: HTTP " + (response ? response.status : "ERR"));
      }
      return response.json();
    }

    function getResponseArrayBuffer(response) {
      if (!response || response.ok === false) {
        throw new Error("Failed to load piano sample bank: HTTP " + (response ? response.status : "ERR"));
      }
      return response.arrayBuffer();
    }

    function ensureLoaded(ctx) {
      if (ctx) {
        audioCtx = ctx;
      }
      if (loaded) {
        if (audioCtx) buildOutputChain(audioCtx);
        return Promise.resolve(true);
      }
      if (loadPromise) {
        return loadPromise;
      }
      if (!audioCtx) {
        return Promise.reject(new Error("An AudioContext is required to load piano samples."));
      }
      if (!fetchFn) {
        return Promise.reject(new Error("Fetch is not available."));
      }

      buildOutputChain(audioCtx);
      var urls = resolveBankUrls(options.scriptBaseUrl);
      var generation = loadGeneration;
      var ctxForLoad = audioCtx;

      loadPromise = Promise.all([
        fetchFn(urls.manifestUrl).then(getResponseJson),
        fetchFn(urls.bankUrl).then(getResponseArrayBuffer),
      ])
        .then(function (results) {
          var manifest = results[0];
          var bankArrayBuffer = results[1];
          var entries = Array.isArray(manifest) ? manifest : manifest.notes || [];

          return Promise.all(
            entries.map(function (entry) {
              var slice = bankArrayBuffer.slice(entry.offset, entry.offset + entry.length);
              return ctxForLoad.decodeAudioData(slice).then(function (buffer) {
                return { midi: entry.midi, buffer: buffer };
              });
            })
          ).then(function (decoded) {
            if (generation !== loadGeneration) {
              return false;
            }
            sampleMap = new Map();
            for (var i = 0; i < decoded.length; i++) {
              sampleMap.set(decoded[i].midi, decoded[i].buffer);
            }
            anchorMidis = Array.from(sampleMap.keys()).sort(function (a, b) {
              return a - b;
            });
            loaded = true;
            return true;
          });
        })
        .then(function (result) {
          if (generation === loadGeneration) {
            loadPromise = null;
          }
          return result;
        })
        .catch(function (error) {
          if (generation === loadGeneration) {
            loadPromise = null;
          }
          throw error;
        });

      return loadPromise;
    }

    function isLoaded() {
      return loaded;
    }

    function isPlaying() {
      return playing;
    }

    function getRate() {
      return rate;
    }

    function getDuration() {
      return durationSec;
    }

    function getActiveVoiceCount() {
      return activeVoices.length;
    }

    function getCurrentTime() {
      if (!playing || !audioCtx) {
        return offsetSec;
      }
      var elapsed = Math.max(0, audioCtx.currentTime - startCtxTime);
      var cap = durationSec > 0 ? durationSec : Infinity;
      return Math.max(0, Math.min(cap, offsetSec + elapsed * rate));
    }

    function removeVoice(voice) {
      var index = activeVoices.indexOf(voice);
      if (index !== -1) {
        activeVoices.splice(index, 1);
      }
    }

    function stopVoice(voice, fadeSec, stopDelaySec) {
      if (!voice || voice.stopped) {
        return;
      }
      voice.stopped = true;
      var now = audioCtx ? audioCtx.currentTime : 0;
      var fadeEnd = now + fadeSec;
      var stopAt = now + stopDelaySec;
      try {
        voice.gain.gain.cancelScheduledValues(now);
        voice.gain.gain.setValueAtTime(Math.max(0.0001, voice.gain.gain.value), now);
        voice.gain.gain.linearRampToValueAtTime(0.0001, fadeEnd);
      } catch (_err) {
        /* ignore */
      }
      try {
        voice.src.stop(stopAt);
        voice.endCtx = stopAt;
      } catch (_err2) {
        removeVoice(voice);
      }
    }

    function _stopAllVoices() {
      var voices = activeVoices.slice();
      for (var i = 0; i < voices.length; i++) {
        stopVoice(voices[i], 0.015, 0.02);
      }
      activeVoices.length = 0;
    }

    function pruneVoices() {
      if (!audioCtx) return;
      var now = audioCtx.currentTime;
      for (var i = activeVoices.length - 1; i >= 0; i--) {
        if (activeVoices[i].endCtx <= now) {
          activeVoices.splice(i, 1);
        }
      }
    }

    function scheduleVoice(item) {
      if (!anchorMidis.length || !audioCtx || !masterGain) return;
      var selection = selectNearestSample(item.note.midi, anchorMidis);
      var buf = sampleMap.get(selection.anchorMidi);
      if (!buf) return;

      var playbackRate = selection.playbackRate;
      var rawWhen = startCtxTime + Math.max(0, (item.startSec - offsetSec) / rate);
      var whenCtx = Math.max(audioCtx.currentTime, rawWhen);
      var holdSec = Math.max(0.05, (item.endSec - item.startSec) / rate);
      var releaseSec = 0.09;
      var sampleDuration = (buf.duration || 2.0) / playbackRate;
      var totalDuration = Math.max(0.04, Math.min(holdSec + releaseSec, sampleDuration));
      var stopStart = whenCtx + Math.max(0.01, totalDuration - releaseSec);
      var stopEnd = Math.max(stopStart + 0.01, whenCtx + totalDuration);

      while (activeVoices.length >= maxVoices) {
        var oldest = activeVoices.shift();
        stopVoice(oldest, 0.015, 0.02);
      }

      var src = audioCtx.createBufferSource();
      var gain = audioCtx.createGain();
      src.buffer = buf;
      src.playbackRate.value = playbackRate;
      src.connect(gain);
      gain.connect(masterGain);

      gain.gain.setValueAtTime(0.85, whenCtx);
      gain.gain.setValueAtTime(0.85, stopStart);
      gain.gain.linearRampToValueAtTime(0.0001, stopEnd);

      var voice = {
        src: src,
        gain: gain,
        endCtx: stopEnd + 0.01,
        stopped: false,
      };
      src.onended = function () {
        removeVoice(voice);
      };

      activeVoices.push(voice);
      src.start(whenCtx);
      src.stop(stopEnd + 0.01);
    }

    function _tick() {
      if (!playing || !audioCtx) {
        return;
      }
      if (durationSec > 0 && getCurrentTime() >= durationSec - 0.02) {
        var endedCallback = onEnded;
        stop(false);
        if (typeof endedCallback === "function") {
          endedCallback();
        }
        return;
      }
      if (!loaded || activeNotes.length === 0) {
        return;
      }

      pruneVoices();

      var curScore = getCurrentTime();
      var horizonSec = curScore + lookaheadSec * rate;
      var windowFromSec = scheduledUpToSec;
      var windowToSec = horizonSec;

      if (audioCtx.currentTime < startCtxTime) {
        windowFromSec = Math.min(windowFromSec, offsetSec);
        windowToSec = Math.max(windowToSec, offsetSec + lookaheadSec * rate);
      }

      var collected = collectNotesInWindow(activeNotes, bpm, windowFromSec, windowToSec, nextIdx);
      scheduledUpToSec = Math.max(scheduledUpToSec, windowToSec);
      nextIdx = collected.nextIdx;

      for (var i = 0; i < collected.due.length; i++) {
        scheduleVoice(collected.due[i]);
      }
    }

    function start(notes, opts) {
      opts = opts || {};
      if (opts.audioCtx) {
        audioCtx = opts.audioCtx;
      }
      if (!audioCtx) {
        throw new Error("start() requires an AudioContext.");
      }

      buildOutputChain(audioCtx);
      stop(false);

      var allNotes = Array.isArray(notes) ? notes : [];
      activeNotes = filterNotesByHandMode(allNotes, opts.handMode === undefined ? "both" : opts.handMode);
      bpm = opts.bpm && Number.isFinite(opts.bpm) && opts.bpm > 0 ? opts.bpm : 120;

      if (typeof opts.durationSec === "number" && Number.isFinite(opts.durationSec) && opts.durationSec > 0) {
        durationSec = opts.durationSec;
      } else {
        durationSec = 0;
        for (var i = 0; i < allNotes.length; i++) {
          durationSec = Math.max(durationSec, wnToPianoSec(allNotes[i].wnEnd, bpm) + 0.5);
        }
      }

      startCtxTime =
        typeof opts.startAtCtxTime === "number" && opts.startAtCtxTime > audioCtx.currentTime + 0.005
          ? opts.startAtCtxTime
          : audioCtx.currentTime + 0.025;

      var cap = durationSec > 0 ? durationSec : Infinity;
      offsetSec = Math.max(0, Math.min(cap, opts.offsetSec || 0));
      rate = opts.rate > 0 ? opts.rate : 1.0;
      scheduledUpToSec = offsetSec;
      nextIdx = 0;
      onEnded = typeof opts.onEnded === "function" ? opts.onEnded : null;
      playing = true;

      _tick();
      timer = setInterval(_tick, schedulerIntervalMs);
    }

    function setRate(newRate) {
      if (!(newRate > 0) || !Number.isFinite(newRate)) {
        return;
      }
      if (!playing || !audioCtx) {
        rate = newRate;
        return;
      }
      var cur = getCurrentTime();
      if (timer !== null) {
        clearInterval(timer);
        timer = null;
      }
      _stopAllVoices();

      offsetSec = cur;
      rate = newRate;
      startCtxTime = audioCtx.currentTime + 0.025;
      scheduledUpToSec = cur;
      nextIdx = 0;

      _tick();
      timer = setInterval(_tick, schedulerIntervalMs);
    }

    function stop(resetOffset) {
      seq += 1;
      if (playing) {
        offsetSec = getCurrentTime();
      }
      if (timer !== null) {
        clearInterval(timer);
        timer = null;
      }
      playing = false;
      _stopAllVoices();
      if (resetOffset) {
        offsetSec = 0;
      }
    }

    function triggerNotes(notes, opts) {
      opts = opts || {};
      if (!loaded || !anchorMidis.length || !Array.isArray(notes) || notes.length === 0) {
        return 0;
      }
      if (opts.audioCtx) {
        audioCtx = opts.audioCtx;
      }
      if (!audioCtx) {
        return 0;
      }
      buildOutputChain(audioCtx);
      pruneVoices();

      var effBpm = opts.bpm && Number.isFinite(opts.bpm) && opts.bpm > 0 ? opts.bpm : 120;
      var effRate = Math.max(0.25, opts.rate && Number.isFinite(opts.rate) && opts.rate > 0 ? opts.rate : 1.0);
      var startAtCtx = typeof opts.startAtCtxTime === "number" && Number.isFinite(opts.startAtCtxTime) ? opts.startAtCtxTime : 0;
      var baseCtxTime = Math.max(audioCtx.currentTime + 0.005, startAtCtx);

      var anchorSec = typeof opts.anchorSec === "number" && Number.isFinite(opts.anchorSec) ? opts.anchorSec : null;
      if (anchorSec === null) {
        for (var a = 0; a < notes.length; a++) {
          if (!notes[a]) continue;
          var s = wnToPianoSec(notes[a].wnStart, effBpm);
          if (anchorSec === null || s < anchorSec) anchorSec = s;
        }
        if (anchorSec === null) anchorSec = 0;
      }

      var scheduled = 0;
      var releaseSec = 0.09;
      for (var i = 0; i < notes.length; i++) {
        var n = notes[i];
        if (!n || !Number.isFinite(n.midi)) continue;
        var selection = selectNearestSample(n.midi, anchorMidis);
        var buf = sampleMap.get(selection.anchorMidi);
        if (!buf) continue;

        var startSec = wnToPianoSec(n.wnStart, effBpm);
        var endSec = wnToPianoSec(n.wnEnd, effBpm);
        var delaySec = Math.max(0, (startSec - anchorSec) / effRate);
        var whenCtx = baseCtxTime + delaySec;
        var holdSec = Math.max(0.08, (endSec - startSec) / effRate);
        var playbackRate = selection.playbackRate;
        var sampleDuration = (buf.duration || 2.0) / playbackRate;
        var totalDuration = Math.max(0.04, Math.min(holdSec + releaseSec, sampleDuration));
        var stopStart = whenCtx + Math.max(0.01, totalDuration - releaseSec);
        var stopEnd = Math.max(stopStart + 0.01, whenCtx + totalDuration);

        while (activeVoices.length >= maxVoices) {
          var oldest = activeVoices.shift();
          stopVoice(oldest, 0.015, 0.02);
        }

        var src = audioCtx.createBufferSource();
        var gain = audioCtx.createGain();
        src.buffer = buf;
        src.playbackRate.value = playbackRate;
        src.connect(gain);
        gain.connect(masterGain);

        gain.gain.setValueAtTime(0.85, whenCtx);
        gain.gain.setValueAtTime(0.85, stopStart);
        gain.gain.linearRampToValueAtTime(0.0001, stopEnd);

        var voice = {
          src: src,
          gain: gain,
          endCtx: stopEnd + 0.01,
          stopped: false,
        };
        src.onended = (function (v) {
          return function () {
            removeVoice(v);
          };
        })(voice);

        activeVoices.push(voice);
        src.start(whenCtx);
        src.stop(stopEnd + 0.01);
        scheduled += 1;
      }
      return scheduled;
    }

    function dispose() {
      stop(true);
      loadGeneration += 1;
      sampleMap.clear();
      anchorMidis = [];
      loaded = false;
      loadPromise = null;
      activeNotes = [];
      onEnded = null;
    }

    return {
      ensureLoaded: ensureLoaded,
      isLoaded: isLoaded,
      isPlaying: isPlaying,
      getRate: getRate,
      getDuration: getDuration,
      getActiveVoiceCount: getActiveVoiceCount,
      getCurrentTime: getCurrentTime,
      start: start,
      setRate: setRate,
      stop: stop,
      triggerNotes: triggerNotes,
      stopAllVoices: _stopAllVoices,
      dispose: dispose,
    };
  }

  return {
    selectNearestSample: selectNearestSample,
    filterNotesByHandMode: filterNotesByHandMode,
    wnToPianoSec: wnToPianoSec,
    collectNotesInWindow: collectNotesInWindow,
    resolveBankUrls: resolveBankUrls,
    createSamplerPlayer: createSamplerPlayer,
  };
});
