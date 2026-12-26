"use strict";

const assert = require("assert");
const {
  createWakeLockController,
  shouldFallbackStemMedia,
} = require("../../pianosheet/ui_static/storage_adapter.js");

async function runTests() {
  assert.strictEqual(typeof createWakeLockController, "function");
  assert.strictEqual(typeof shouldFallbackStemMedia, "function");

  // 1. createWakeLockController: graceful no-op when wakeLock is unsupported
  {
    const cNull = createWakeLockController(null);
    assert.strictEqual(cNull.isSupported(), false);
    assert.strictEqual(cNull.isActive(), false);
    assert.strictEqual(await cNull.acquire(), false);
    assert.strictEqual(await cNull.release(), false);

    const cMissing = createWakeLockController({});
    assert.strictEqual(cMissing.isSupported(), false);
    assert.strictEqual(await cMissing.acquire(), false);
    assert.strictEqual(await cMissing.release(), false);
  }

  // 2. createWakeLockController: acquires and releases sentinel cleanly
  {
    let requestCalls = 0;
    let releaseCalls = 0;
    let releaseListener = null;
    const fakeSentinel = {
      released: false,
      addEventListener(evt, fn) {
        if (evt === "release") releaseListener = fn;
      },
      async release() {
        releaseCalls += 1;
        this.released = true;
        if (releaseListener) releaseListener();
      },
    };
    const nav = {
      wakeLock: {
        async request(kind) {
          assert.strictEqual(kind, "screen");
          requestCalls += 1;
          return fakeSentinel;
        },
      },
    };
    const ctrl = createWakeLockController(nav);
    assert.strictEqual(ctrl.isSupported(), true);
    assert.strictEqual(ctrl.isActive(), false);

    assert.strictEqual(await ctrl.acquire(), true);
    assert.strictEqual(requestCalls, 1);
    assert.strictEqual(ctrl.isActive(), true);

    // Calling acquire again while active should not request a duplicate sentinel
    assert.strictEqual(await ctrl.acquire(), true);
    assert.strictEqual(requestCalls, 1);

    assert.strictEqual(await ctrl.release(), true);
    assert.strictEqual(releaseCalls, 1);
    assert.strictEqual(ctrl.isActive(), false);

    // Releasing again when inactive is a safe no-op
    assert.strictEqual(await ctrl.release(), false);
    assert.strictEqual(releaseCalls, 1);
  }

  // 3. createWakeLockController: handles rejected request() and release() without throwing
  {
    const navRejectReq = {
      wakeLock: {
        async request() {
          throw new Error("NotAllowedError: battery saver");
        },
      },
    };
    const ctrl1 = createWakeLockController(navRejectReq);
    assert.strictEqual(await ctrl1.acquire(), false);
    assert.strictEqual(ctrl1.isActive(), false);

    const navRejectRel = {
      wakeLock: {
        async request() {
          return {
            released: false,
            async release() {
              throw new Error("release failed");
            },
          };
        },
      },
    };
    const ctrl2 = createWakeLockController(navRejectRel);
    assert.strictEqual(await ctrl2.acquire(), true);
    assert.strictEqual(await ctrl2.release(), false);
    assert.strictEqual(ctrl2.isActive(), false);
  }

  // 4. createWakeLockController: release() called while acquire() is still pending cancels cleanly
  {
    let resolveReq = null;
    let sentinelReleased = false;
    const navSlow = {
      wakeLock: {
        request() {
          return new Promise((resolve) => {
            resolveReq = resolve;
          });
        },
      },
    };
    const ctrl = createWakeLockController(navSlow);
    const acqPromise = ctrl.acquire();
    await ctrl.release();
    resolveReq({
      released: false,
      async release() {
        sentinelReleased = true;
        this.released = true;
      },
    });
    assert.strictEqual(await acqPromise, false);
    assert.strictEqual(sentinelReleased, true);
    assert.strictEqual(ctrl.isActive(), false);
  }

  // 5. shouldFallbackStemMedia behavior
  assert.strictEqual(
    shouldFallbackStemMedia({
      playRejected: true,
      startTime: 0,
      currentTimeAfterDelay: 0.5,
    }),
    true
  );
  assert.strictEqual(
    shouldFallbackStemMedia({
      playRejected: false,
      startTime: 1.0,
      currentTimeAfterDelay: 1.0,
    }),
    true
  );
  assert.strictEqual(
    shouldFallbackStemMedia({
      playRejected: false,
      startTime: 1.0,
      currentTimeAfterDelay: 1.01,
    }),
    true
  );
  assert.strictEqual(
    shouldFallbackStemMedia({
      playRejected: false,
      startTime: 1.0,
      currentTimeAfterDelay: 1.02,
    }),
    false
  );
  assert.strictEqual(
    shouldFallbackStemMedia({
      playRejected: false,
      startTime: 2.0,
      currentTimeAfterDelay: 2.25,
    }),
    false
  );
  assert.strictEqual(
    shouldFallbackStemMedia({
      playRejected: false,
      startTime: 0.0,
      currentTimeAfterDelay: 0.04,
      minAdvanceSec: 0.05,
    }),
    true
  );
  assert.strictEqual(
    shouldFallbackStemMedia({
      playRejected: false,
      startTime: 0.0,
      currentTimeAfterDelay: 0.06,
      minAdvanceSec: 0.05,
    }),
    false
  );
  assert.strictEqual(
    shouldFallbackStemMedia({
      playRejected: false,
      startTime: 0,
      currentTimeAfterDelay: Number.NaN,
    }),
    true
  );

  console.log("test_ipad_polish.js: ALL ASSERTIONS PASSED");
}

runTests().catch((err) => {
  console.error(err);
  process.exit(1);
});
