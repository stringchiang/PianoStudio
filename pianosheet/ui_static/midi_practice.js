(function (root, factory) {
  "use strict";

  var api = factory(root);

  if (typeof module === "object" && module && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.PianoMidiPractice = api;
  }
}(typeof globalThis !== "undefined" ? globalThis :
  (typeof self !== "undefined" ? self :
    (typeof window !== "undefined" ? window :
      (typeof global !== "undefined" ? global : null))), function (root) {
  "use strict";

  var STORAGE_KEY = "pianosheet_midi_device_name";
  var DEVICE_NAME_PATTERN = /casio|gp-?310|digital piano|piano|keyboard/i;

  function wnToPianoSec(wn, bpm) {
    if (root && root.PianoSampler && typeof root.PianoSampler.wnToPianoSec === "function") {
      return root.PianoSampler.wnToPianoSec(wn, bpm);
    }
    var safeBpm = bpm && Number.isFinite(bpm) && bpm > 0 ? bpm : 120;
    return Math.max(0, (Number(wn) || 0) * (240 / safeBpm));
  }

  function parseMidiMessage(data) {
    if (!data || data.length < 1) {
      return null;
    }

    var status = data[0] & 0xFF;
    if (status >= 0xF0) {
      return null;
    }

    var cmd = status & 0xF0;
    var channel = status & 0x0F;
    var d1 = data.length > 1 ? data[1] & 0x7F : 0;
    var d2 = data.length > 2 ? data[2] & 0x7F : 0;

    if (cmd === 0x90 && d2 > 0) {
      if (d1 < 21 || d1 > 108) {
        return null;
      }
      return { type: "noteOn", midi: d1, velocity: d2, channel: channel };
    }

    if (cmd === 0x80 || (cmd === 0x90 && d2 === 0)) {
      if (d1 < 21 || d1 > 108) {
        return null;
      }
      return { type: "noteOff", midi: d1, velocity: d2, channel: channel };
    }

    if (cmd === 0xB0 && d1 === 64) {
      return {
        type: "sustain",
        down: d2 >= 64,
        value: d2,
        channel: channel
      };
    }

    return null;
  }

  function resolveHandRoles(handPracticeMode, canSplitHands) {
    if (!canSplitHands || handPracticeMode === "both") {
      return { userHands: ["LH", "RH"], accompHands: [] };
    }
    if (handPracticeMode === "lh") {
      return { userHands: ["RH"], accompHands: ["LH"] };
    }
    if (handPracticeMode === "rh") {
      return { userHands: ["LH"], accompHands: ["RH"] };
    }
    return { userHands: ["LH", "RH"], accompHands: [] };
  }

  function buildPracticeSteps(notes, bpm, opts) {
    opts = opts || {};
    var handPracticeMode = opts.handPracticeMode === undefined ? "both" : opts.handPracticeMode;
    var canSplitHands = opts.canSplitHands === undefined ? false : opts.canSplitHands;
    var chordToleranceSec = opts.chordToleranceSec === undefined ? 0.025 : opts.chordToleranceSec;
    var roles = resolveHandRoles(handPracticeMode, canSplitHands);

    var validNotes = (Array.isArray(notes) ? notes : []).filter(function (note) {
      return note &&
        Number.isFinite(note.midi) &&
        note.midi >= 21 &&
        note.midi <= 108 &&
        Number.isFinite(note.wnStart);
    }).slice();

    validNotes.sort(function (a, b) {
      return a.wnStart - b.wnStart;
    });

    var groups = [];
    var currentGroup = null;
    var groupAnchorSec = 0;

    validNotes.forEach(function (note) {
      var noteSec = wnToPianoSec(note.wnStart, bpm);

      if (!currentGroup || noteSec - groupAnchorSec > chordToleranceSec) {
        currentGroup = {
          wnStart: note.wnStart,
          sec: noteSec,
          notes: []
        };
        groups.push(currentGroup);
        groupAnchorSec = noteSec;
      }

      currentGroup.notes.push(note);
    });

    return groups.map(function (group, index) {
      var userMidiSet = new Set();
      var accompNotes = [];

      group.notes.forEach(function (note) {
        if (roles.userHands.indexOf(note.hand) !== -1) {
          userMidiSet.add(note.midi);
        } else if (roles.accompHands.indexOf(note.hand) !== -1) {
          accompNotes.push(note);
        }
      });

      return {
        index: index,
        wnStart: group.wnStart,
        sec: group.sec,
        userMidis: Array.from(userMidiSet).sort(function (a, b) {
          return a - b;
        }),
        accompNotes: accompNotes
      };
    });
  }

  function createWaitEngine(config) {
    config = config || {};
    var steps = Array.isArray(config.steps) ? config.steps : [];
    var durationSec = Number.isFinite(config.durationSec) && config.durationSec > 0 ?
      config.durationSec : 0;

    var currentSec = 0;
    var stepIdx = 0;
    var waiting = false;
    var matchedInStep = new Set();
    var completedSteps = 0;
    var wrongCount = 0;
    var skippedCount = 0;

    function getWaitingMidis() {
      if (!waiting || !steps[stepIdx]) {
        return [];
      }
      return steps[stepIdx].userMidis.filter(function (midi) {
        return !matchedInStep.has(midi);
      });
    }

    function getCurrentTime() {
      return currentSec;
    }

    function getState() {
      return {
        currentSec: currentSec,
        stepIdx: stepIdx,
        waiting: waiting,
        waitingMidis: getWaitingMidis(),
        completedSteps: completedSteps,
        wrongCount: wrongCount,
        skippedCount: skippedCount
      };
    }

    function seekToSec(targetSec) {
      var numericTarget = Number(targetSec);
      if (!Number.isFinite(numericTarget)) {
        numericTarget = 0;
      }
      var upperBound = durationSec > 0 ? durationSec : Infinity;
      currentSec = Math.min(upperBound, Math.max(0, numericTarget));

      stepIdx = steps.length;
      for (var i = 0; i < steps.length; i += 1) {
        if (steps[i].sec >= currentSec - 0.02) {
          stepIdx = i;
          break;
        }
      }

      matchedInStep.clear();
      waiting = false;
    }

    function advance(dtSec, opts) {
      opts = opts || {};
      var rate = opts.rate === undefined ? 1.0 : opts.rate;
      var abEndSec = opts.abEndSec === undefined ? null : opts.abEndSec;

      if (waiting) {
        return {
          currentSec: currentSec,
          waiting: true,
          waitingMidis: getWaitingMidis(),
          triggerAccomp: [],
          acompAnchorSec: null,
          reachedAbEnd: false,
          ended: false
        };
      }

      var prevSec = currentSec;
      var effRate = Math.max(0.25, Number(rate) || 1.0);
      var nextSec = currentSec + Math.max(0, Number(dtSec) || 0) * effRate;
      var triggerAccomp = [];
      var acompAnchorSec = null;

      while (stepIdx < steps.length) {
        var step = steps[stepIdx];

        if (!(step.sec <= nextSec + 1e-4)) {
          break;
        }
        if (abEndSec !== null && !(step.sec < abEndSec - 1e-4)) {
          break;
        }

        if (step.userMidis.length === 0) {
          if (step.accompNotes.length > 0) {
            if (acompAnchorSec === null) {
              acompAnchorSec = prevSec;
            }
            Array.prototype.push.apply(triggerAccomp, step.accompNotes);
          }
          stepIdx += 1;
          continue;
        }

        var allMatched = step.userMidis.every(function (midi) {
          return matchedInStep.has(midi);
        });

        if (allMatched) {
          if (step.accompNotes.length > 0) {
            if (acompAnchorSec === null) {
              acompAnchorSec = prevSec;
            }
            Array.prototype.push.apply(triggerAccomp, step.accompNotes);
          }
          completedSteps += 1;
          matchedInStep.clear();
          stepIdx += 1;
          continue;
        }

        currentSec = step.sec;
        waiting = true;
        return {
          currentSec: currentSec,
          waiting: true,
          waitingMidis: getWaitingMidis(),
          triggerAccomp: triggerAccomp,
          acompAnchorSec: acompAnchorSec,
          reachedAbEnd: false,
          ended: false
        };
      }

      if (abEndSec !== null && nextSec >= abEndSec) {
        currentSec = abEndSec;
        return {
          currentSec: currentSec,
          waiting: false,
          waitingMidis: [],
          triggerAccomp: triggerAccomp,
          acompAnchorSec: acompAnchorSec,
          reachedAbEnd: true,
          ended: false
        };
      }

      currentSec = durationSec > 0 ? Math.min(durationSec, nextSec) : nextSec;
      var ended = durationSec > 0 &&
        currentSec >= durationSec - 0.02 &&
        stepIdx >= steps.length;

      return {
        currentSec: currentSec,
        waiting: false,
        waitingMidis: [],
        triggerAccomp: triggerAccomp,
        acompAnchorSec: acompAnchorSec,
        reachedAbEnd: false,
        ended: ended
      };
    }

    function handleNoteOn(midi, opts) {
      opts = opts || {};
      var rate = opts.rate === undefined ? 1.0 : opts.rate;
      var effRate = Math.max(0.25, Number(rate) || 1.0);
      var earlyScoreSec = 0.15 * effRate;
      var step = steps[stepIdx];

      var inWindow = Boolean(step && step.userMidis.length > 0 &&
        (waiting ||
          (step.sec - currentSec <= earlyScoreSec &&
            step.sec >= currentSec - 0.02)));

      if (!inWindow) {
        return { status: "neutral", remainingMidis: [] };
      }

      if (step.userMidis.indexOf(midi) !== -1) {
        matchedInStep.add(midi);
        var remainingMidis = step.userMidis.filter(function (candidate) {
          return !matchedInStep.has(candidate);
        });

        if (remainingMidis.length === 0) {
          if (waiting) {
            waiting = false;
            completedSteps += 1;
            var accomp = step.accompNotes.slice();
            var anchor = step.sec;
            matchedInStep.clear();
            stepIdx += 1;
            return {
              status: "step_complete",
              triggerAccomp: accomp,
              acompAnchorSec: anchor,
              remainingMidis: []
            };
          }
          return { status: "hit", remainingMidis: [] };
        }

        return { status: "partial_hit", remainingMidis: remainingMidis };
      }

      wrongCount += 1;
      return {
        status: "wrong",
        remainingMidis: step.userMidis.filter(function (candidate) {
          return !matchedInStep.has(candidate);
        })
      };
    }

    function skipCurrentStep() {
      if (!waiting || !steps[stepIdx]) {
        return { skipped: false, triggerAccomp: [], acompAnchorSec: null };
      }

      var step = steps[stepIdx];
      skippedCount += 1;
      waiting = false;
      matchedInStep.clear();
      stepIdx += 1;

      return {
        skipped: true,
        triggerAccomp: step.accompNotes.slice(),
        acompAnchorSec: step.sec
      };
    }

    return {
      getWaitingMidis: getWaitingMidis,
      getCurrentTime: getCurrentTime,
      getState: getState,
      seekToSec: seekToSec,
      advance: advance,
      handleNoteOn: handleNoteOn,
      skipCurrentStep: skipCurrentStep
    };
  }

  function createFollowEvaluator(config) {
    config = config || {};
    var bpm = config.bpm;
    var roles = resolveHandRoles(config.handPracticeMode, config.canSplitHands);

    var targets = (Array.isArray(config.notes) ? config.notes : []).filter(function (note) {
      return note &&
        Number.isFinite(note.midi) &&
        Number.isFinite(note.wnStart) &&
        roles.userHands.indexOf(note.hand) !== -1;
    }).map(function (note) {
      return {
        midi: note.midi,
        sec: wnToPianoSec(note.wnStart, bpm),
        status: "pending"
      };
    }).sort(function (a, b) {
      return a.sec - b.sec;
    });

    var accompEvents = (Array.isArray(config.notes) ? config.notes : []).filter(function (note) {
      return note &&
        Number.isFinite(note.midi) &&
        Number.isFinite(note.wnStart) &&
        roles.accompHands.indexOf(note.hand) !== -1;
    }).map(function (note) {
      return {
        midi: note.midi,
        sec: wnToPianoSec(note.wnStart, bpm)
      };
    });

    var firstTargetSec = targets.length > 0 ? targets[0].sec : 0;
    var lastTargetSec = targets.length > 0 ? targets[targets.length - 1].sec : 0;
    var hits = 0;
    var missed = 0;
    var wrong = 0;

    function tolForRate(rate) {
      var effRate = Math.max(0.25, Number(rate) || 1.0);
      var tolWallSec = Math.min(0.24, 0.18 + Math.max(0, 1 - effRate) * 0.10);
      return {
        effRate: effRate,
        tolWallSec: tolWallSec,
        tolScoreSec: tolWallSec * effRate
      };
    }

    function reset(fromSec) {
      if (fromSec === undefined) {
        fromSec = 0;
      }
      hits = 0;
      missed = 0;
      wrong = 0;
      targets.forEach(function (target) {
        target.status = target.sec < fromSec - 0.02 ? "skipped" : "pending";
      });
    }

    function handleNoteOn(midi, nowScoreSec, rate) {
      if (rate === undefined) {
        rate = 1.0;
      }
      var timing = tolForRate(rate);
      var effRate = timing.effRate;
      var tolScoreSec = timing.tolScoreSec;

      if (targets.length === 0 ||
          nowScoreSec < firstTargetSec - tolScoreSec ||
          nowScoreSec > lastTargetSec + tolScoreSec) {
        return { status: "neutral" };
      }

      for (var i = 0; i < targets.length; i += 1) {
        var target = targets[i];
        if (target.status === "pending" &&
            target.midi === midi &&
            Math.abs(target.sec - nowScoreSec) <= tolScoreSec) {
          target.status = "hit";
          hits += 1;
          return {
            status: "hit",
            deltaMs: Math.round(((nowScoreSec - target.sec) / effRate) * 1000)
          };
        }
      }

      for (var j = 0; j < accompEvents.length; j += 1) {
        var accomp = accompEvents[j];
        if (accomp.midi === midi &&
            Math.abs(accomp.sec - nowScoreSec) <= tolScoreSec) {
          return { status: "neutral" };
        }
      }

      for (var k = 0; k < targets.length; k += 1) {
        var looseTarget = targets[k];
        if (looseTarget.status === "pending" &&
            looseTarget.midi === midi &&
            Math.abs(looseTarget.sec - nowScoreSec) <= tolScoreSec * 2.2) {
          looseTarget.status = "consumed";
          wrong += 1;
          return { status: "wrong" };
        }
      }

      wrong += 1;
      return { status: "wrong" };
    }

    function advance(nowScoreSec, rate) {
      if (rate === undefined) {
        rate = 1.0;
      }
      var tolScoreSec = tolForRate(rate).tolScoreSec;

      targets.forEach(function (target) {
        if (target.status === "pending" && target.sec < nowScoreSec - tolScoreSec) {
          target.status = "miss";
          missed += 1;
        }
      });
    }

    function getStats() {
      var judged = hits + missed + wrong;
      var accuracyPct = judged > 0 ? Math.round((100 * hits) / judged) : null;
      return {
        hits: hits,
        missed: missed,
        wrong: wrong,
        judged: judged,
        accuracyPct: accuracyPct
      };
    }

    function getTargets() {
      return targets.map(function (target) {
        return {
          midi: target.midi,
          sec: target.sec,
          status: target.status
        };
      });
    }

    reset(0);

    return {
      reset: reset,
      handleNoteOn: handleNoteOn,
      advance: advance,
      getStats: getStats,
      getTargets: getTargets
    };
  }

  function pickPreferredMidiInput(inputs, savedName) {
    if (!inputs) {
      return null;
    }

    var values;
    try {
      if (typeof inputs.values === "function") {
        values = Array.from(inputs.values());
      } else {
        values = Array.from(inputs);
      }
    } catch (err) {
      return null;
    }

    var connected = values.filter(function (input) {
      return input && input.state === "connected";
    });

    if (savedName) {
      for (var i = 0; i < connected.length; i += 1) {
        if (connected[i].name === savedName) {
          return connected[i].id;
        }
      }
    }

    for (var j = 0; j < connected.length; j += 1) {
      if (DEVICE_NAME_PATTERN.test(connected[j].name || "")) {
        return connected[j].id;
      }
    }

    return connected.length > 0 ? connected[0].id : null;
  }

  function createMidiManager(opts) {
    opts = opts || {};

    var defaultRequest = null;
    if (root && root.navigator && typeof root.navigator.requestMIDIAccess === "function") {
      defaultRequest = root.navigator.requestMIDIAccess.bind(root.navigator);
    }

    var requestMIDIAccessFn = opts.requestMIDIAccessFn === undefined ?
      defaultRequest : opts.requestMIDIAccessFn;

    var storage = opts.storage;
    if (storage === undefined) {
      storage = null;
      if (root) {
        try {
          storage = root.localStorage || null;
        } catch (err) {
          storage = null;
        }
      }
    }

    var nowFn = opts.nowFn || function () {
      return root && root.performance ? root.performance.now() : Date.now();
    };

    var onNoteOn = opts.onNoteOn;
    var onNoteOff = opts.onNoteOff;
    var onOverlayChange = opts.onOverlayChange;
    var onDeviceStateChange = opts.onDeviceStateChange;
    var onUnsupported = opts.onUnsupported;

    var pressedMidis = new Set();
    var flashes = new Map();
    var sustainDown = false;
    var flashTimer = null;
    var midiAccess = null;
    var selectedInput = null;

    function isSupported() {
      return typeof requestMIDIAccessFn === "function";
    }

    function pruneFlashes() {
      var nowMs = nowFn();
      flashes.forEach(function (entry, midi) {
        if (entry.untilMs <= nowMs) {
          flashes.delete(midi);
        }
      });
    }

    function emitOverlay() {
      pruneFlashes();
      if (onOverlayChange) {
        onOverlayChange({
          pressedMidis: new Set(pressedMidis),
          flashes: new Map(flashes),
          sustainDown: sustainDown
        });
      }
    }

    function cancelFlashTimer() {
      if (flashTimer) {
        clearTimeout(flashTimer);
        flashTimer = null;
      }
    }

    function clearOverlay() {
      pressedMidis.clear();
      flashes.clear();
      sustainDown = false;
      cancelFlashTimer();
      emitOverlay();
    }

    function setFlash(midi, kind) {
      flashes.set(midi, { kind: kind, untilMs: nowFn() + 280 });
      emitOverlay();

      cancelFlashTimer();
      flashTimer = setTimeout(function () {
        flashTimer = null;
        pruneFlashes();
        emitOverlay();
      }, 290);
    }

    function unbindSelected() {
      if (selectedInput) {
        selectedInput.onmidimessage = null;
        selectedInput = null;
      }
    }

    function handleMidiMessage(ev) {
      var msg = ev && parseMidiMessage(ev.data);
      if (!msg) {
        return;
      }

      if (msg.type === "noteOn") {
        pressedMidis.add(msg.midi);
        emitOverlay();
        if (onNoteOn) {
          onNoteOn(msg);
        }
      } else if (msg.type === "noteOff") {
        pressedMidis.delete(msg.midi);
        emitOverlay();
        if (onNoteOff) {
          onNoteOff(msg);
        }
      } else if (msg.type === "sustain") {
        sustainDown = msg.down;
        emitOverlay();
      }
    }

    function getDevices() {
      if (!midiAccess || !midiAccess.inputs || typeof midiAccess.inputs.values !== "function") {
        return [];
      }

      var devices = [];
      midiAccess.inputs.values().forEach(function (input) {
        if (!input) {
          return;
        }
        devices.push({
          id: input.id,
          name: input.name || "",
          state: input.state,
          manufacturer: input.manufacturer || ""
        });
      });
      return devices;
    }

    function storageGetItem() {
      if (!storage || typeof storage.getItem !== "function") {
        return null;
      }
      try {
        return storage.getItem(STORAGE_KEY);
      } catch (err) {
        return null;
      }
    }

    function storageSetItem(value) {
      if (!storage || typeof storage.setItem !== "function") {
        return;
      }
      try {
        storage.setItem(STORAGE_KEY, value);
      } catch (err) {
        // Storage can be unavailable in privacy-restricted browser contexts.
      }
    }

    function notifyDeviceState(type, port) {
      if (onDeviceStateChange) {
        onDeviceStateChange({
          type: type,
          port: port || null,
          devices: getDevices(),
          selectedId: selectedInput ? selectedInput.id : null
        });
      }
    }

    function selectDevice(deviceId, save) {
      if (save === undefined) {
        save = true;
      }

      unbindSelected();
      pressedMidis.clear();
      flashes.clear();
      sustainDown = false;
      cancelFlashTimer();
      emitOverlay();

      var selected = null;
      if (deviceId !== null && deviceId !== undefined && midiAccess && midiAccess.inputs) {
        var inputs = midiAccess.inputs.values();
        for (var input = inputs.next(); !input.done; input = inputs.next()) {
          var candidate = input.value;
          if (candidate &&
              candidate.id === deviceId &&
              candidate.state === "connected") {
            selected = candidate;
            break;
          }
        }
      }

      if (selected) {
        selected.onmidimessage = handleMidiMessage;
        selectedInput = selected;
        if (save) {
          storageSetItem(selected.name || "");
        }
      }

      notifyDeviceState(selected ? "selected" : "none", selected);
    }

    async function connect() {
      if (!isSupported()) {
        if (onUnsupported) {
          onUnsupported();
        }
        return { ok: false, reason: "unsupported" };
      }

      try {
        midiAccess = await requestMIDIAccessFn({ sysex: false });
      } catch (err) {
        if (err && (err.name === "SecurityError" ||
            /denied|permission/i.test(String(err.message || "")))) {
          return { ok: false, reason: "denied", error: err };
        }
        return { ok: false, reason: "error", error: err };
      }

      midiAccess.onstatechange = function (ev) {
        if (selectedInput &&
            ev &&
            ev.port &&
            ev.port.id === selectedInput.id &&
            ev.port.state === "disconnected") {
          unbindSelected();
          clearOverlay();
          notifyDeviceState("disconnected", ev.port);
        } else if (!selectedInput) {
          var picked = pickPreferredMidiInput(midiAccess.inputs, storageGetItem());
          selectDevice(picked === null ? null : picked, false);
        } else {
          notifyDeviceState("changed", ev && ev.port);
        }
      };

      var initialPick = pickPreferredMidiInput(midiAccess.inputs, storageGetItem());
      selectDevice(initialPick === null ? null : initialPick, false);

      return {
        ok: true,
        devices: getDevices(),
        selectedId: selectedInput ? selectedInput.id : null
      };
    }

    function disconnect() {
      unbindSelected();
      if (midiAccess) {
        midiAccess.onstatechange = null;
      }
      clearOverlay();
    }

    function handleWindowBlur() {
      clearOverlay();
    }

    function getState() {
      pruneFlashes();
      return {
        supported: isSupported(),
        connected: Boolean(selectedInput),
        selectedDeviceId: selectedInput ? selectedInput.id : null,
        selectedDeviceName: selectedInput ? (selectedInput.name || "") : "",
        devices: getDevices(),
        pressedMidis: new Set(pressedMidis),
        flashes: new Map(flashes),
        sustainDown: sustainDown
      };
    }

    function getSelectedDeviceId() {
      return selectedInput ? selectedInput.id : null;
    }

    return {
      isSupported: isSupported,
      connect: connect,
      disconnect: disconnect,
      selectDevice: selectDevice,
      getDevices: getDevices,
      getSelectedDeviceId: getSelectedDeviceId,
      getState: getState,
      handleMidiMessage: handleMidiMessage,
      handleWindowBlur: handleWindowBlur,
      setFlash: setFlash,
      clearOverlay: clearOverlay
    };
  }

  return {
    wnToPianoSec: wnToPianoSec,
    parseMidiMessage: parseMidiMessage,
    resolveHandRoles: resolveHandRoles,
    buildPracticeSteps: buildPracticeSteps,
    createWaitEngine: createWaitEngine,
    createFollowEvaluator: createFollowEvaluator,
    pickPreferredMidiInput: pickPreferredMidiInput,
    createMidiManager: createMidiManager
  };
}));
