/*
 * FireScout press-and-hold driving.
 *
 * Any element with data-hold="FORWARD|BACKWARD|LEFT|RIGHT|STOP" becomes a
 * hold-to-drive control:
 *
 *   - while it is pressed (mouse, finger or pen) the command is re-sent every
 *     150 ms to POST /robot/command
 *   - the moment it is released, STOP is sent (three times, to survive a
 *     dropped packet)
 *   - if the page loses focus, the tab is hidden or the page closes, STOP is
 *     sent as well
 *   - arrow keys / WASD work the same way (hold = drive, release = stop,
 *     Space = stop), but ONLY while an element with data-hold-keys is on
 *     screen and not disabled (e.g. the D-pad on the Robot tab), so the
 *     arrow keys still scroll the page everywhere else
 *   - controls inside a ".disabled" container (or a disabled button) are
 *     ignored, so the D-pad stays locked while the robot is in AUTO mode
 *
 * The robot-side dead-man switch (web_bridge.py) is the last line of defence:
 * if the commands stop arriving for any reason, the bridge stops the robot.
 *
 * Optional: an element with data-hold-status shows what is happening.
 */
(function () {
  'use strict';

  var COMMAND_URL = '/robot/command';
  var SEND_EVERY_MS = 150;
  var STOP_BURST_MS = [0, 120, 350];

  var KEYS = {
    ArrowUp: 'FORWARD', KeyW: 'FORWARD',
    ArrowDown: 'BACKWARD', KeyS: 'BACKWARD',
    ArrowLeft: 'LEFT', KeyA: 'LEFT',
    ArrowRight: 'RIGHT', KeyD: 'RIGHT'
  };

  var held = null;        // command being held right now, e.g. "FORWARD"
  var heldBy = null;      // "pointer:<id>" or "key"
  var pressedEl = null;   // button element currently shown as pressed
  var ticker = null;
  var inflight = false;
  var keyStack = [];

  // ---------------------------------------------------------------- UI

  function setStatus(text, state) {
    var els = document.querySelectorAll('[data-hold-status]');
    for (var i = 0; i < els.length; i++) {
      els[i].textContent = text;
      els[i].setAttribute('data-state', state || 'ok');
    }
  }

  function setPressed(el) {
    if (pressedEl && pressedEl !== el) pressedEl.classList.remove('is-held');
    pressedEl = el || null;
    if (pressedEl) pressedEl.classList.add('is-held');
  }

  function injectStyle() {
    // Touch settings only - no colours, so your own CSS decides the look.
    // touch-action:none stops the page scrolling or zooming while a finger
    // is on a drive button; the rest stops text selection and the long-press
    // menu on phones.
    var css =
      '[data-hold]{touch-action:none;-webkit-user-select:none;user-select:none;' +
      '-webkit-touch-callout:none;-webkit-tap-highlight-color:transparent;cursor:pointer;}';
    var style = document.createElement('style');
    style.textContent = css;
    document.head.appendChild(style);
  }

  // ----------------------------------------------------------- network

  function post(command) {
    return fetch(COMMAND_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
      body: JSON.stringify({ command: command }),
      credentials: 'same-origin',
      keepalive: true,
      redirect: 'manual'          // an expired login redirects to /login: don't follow it
    }).then(function (res) {
      if (res.type === 'opaqueredirect' || res.status === 401 || res.status === 302) {
        throw { fatal: true, message: 'Session expired - log in again' };
      }
      return res.json().then(function (b) { return b; }, function () { return {}; })
        .then(function (body) {
          if (!res.ok || body.success === false) {
            // 4xx = the server refused on purpose (AUTO mode, bad command): stop trying.
            // 5xx = bridge/robot temporarily unreachable: keep trying while held.
            throw {
              fatal: res.status >= 400 && res.status < 500,
              message: body.error || ('Request failed (HTTP ' + res.status + ')')
            };
          }
          return body;
        });
    });
  }

  function tick() {
    if (!held) return;

    // The D-pad was hidden or locked (tab switched, mode changed to AUTO)
    // while a key was down: stop right away instead of waiting for keyup.
    if (heldBy === 'key' && !keysEnabled()) { endHold(true); return; }

    if (inflight) return;

    var command = held;
    inflight = true;

    post(command).then(function () {
      if (held === command) setStatus('Driving ' + command, 'ok');
    }).catch(function (err) {
      if (err && err.fatal) {
        endHold(false);
        setStatus(err.message, 'error');
      } else if (held) {
        // Network blip or bridge unreachable. The robot's dead-man switch
        // stops it if this lasts; we keep sending while the button is held.
        setStatus('Connection problem - robot stops if this continues', 'warn');
      }
    }).then(function () {
      inflight = false;
    });
  }

  function sendStopBurst() {
    STOP_BURST_MS.forEach(function (delay) {
      function go() {
        if (held) return;               // a new press started - don't cancel it
        post('STOP').catch(function () { /* the dead-man switch covers failures */ });
      }
      if (delay === 0) go(); else setTimeout(go, delay);
    });
  }

  // -------------------------------------------------------- hold logic

  function startHold(command, source, el) {
    if (held) return false;             // one control at a time
    held = command;
    heldBy = source;
    setPressed(el);
    setStatus('Driving ' + command, 'ok');
    ticker = setInterval(tick, SEND_EVERY_MS);
    tick();
    return true;
  }

  function endHold(sendStop) {
    var wasHeld = held !== null;
    held = null;
    heldBy = null;
    keyStack = [];
    if (ticker) { clearInterval(ticker); ticker = null; }
    setPressed(null);
    if (wasHeld) setStatus('Stopped', 'ok');
    if (sendStop) sendStopBurst();
  }

  function emergencyStop() {
    endHold(false);
    sendStopBurst();
    setStatus('Stopped', 'ok');
  }

  // -------------------------------------------------------- gating

  function isDisabled(el) {
    return !!(el.disabled || (el.closest && el.closest('.disabled, [disabled]')));
  }

  function isVisible(el) {
    return !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  }

  // Keyboard driving is opt-in: it only works while a [data-hold-keys]
  // element (the D-pad) is visible and enabled.
  function keysEnabled() {
    var zone = document.querySelector('[data-hold-keys]');
    return !!(zone && !isDisabled(zone) && isVisible(zone));
  }

  // ----------------------------------------------------- pointer input

  function holdTarget(e) {
    var t = e.target;
    return t && t.closest ? t.closest('[data-hold]') : null;
  }

  document.addEventListener('pointerdown', function (e) {
    var el = holdTarget(e);
    if (!el) return;
    if (e.pointerType === 'mouse' && e.button !== 0) return;   // left button only

    e.preventDefault();

    var command = (el.getAttribute('data-hold') || '').toUpperCase();
    if (command === 'STOP') { emergencyStop(); return; }
    if (!command || isDisabled(el)) return;

    // Capture the pointer so the release is still reported if the finger or
    // mouse slides off the button while held.
    try { el.setPointerCapture(e.pointerId); } catch (err) { /* older browsers */ }

    startHold(command, 'pointer:' + e.pointerId, el);
  });

  ['pointerup', 'pointercancel', 'lostpointercapture', 'pointerleave'].forEach(function (type) {
    document.addEventListener(type, function (e) {
      if (heldBy === 'pointer:' + e.pointerId) endHold(true);
    }, true);
  });

  // The old one-shot onclick handlers would fire AFTER release and send a
  // drive command following our STOP. Swallow clicks on hold controls.
  document.addEventListener('click', function (e) {
    if (holdTarget(e)) { e.preventDefault(); e.stopPropagation(); }
  }, true);

  document.addEventListener('contextmenu', function (e) {
    if (holdTarget(e)) e.preventDefault();
  });

  // ---------------------------------------------------- keyboard input

  function typing(el) {
    if (!el || !el.tagName) return false;
    var tag = el.tagName.toLowerCase();
    return tag === 'input' || tag === 'textarea' || tag === 'select' || el.isContentEditable;
  }

  document.addEventListener('keydown', function (e) {
    if (e.repeat || e.ctrlKey || e.metaKey || e.altKey || typing(e.target)) return;
    if (!keysEnabled()) return;

    if (e.code === 'Space') { e.preventDefault(); emergencyStop(); return; }

    var command = KEYS[e.code];
    if (!command) return;
    e.preventDefault();

    if (heldBy && heldBy.indexOf('pointer:') === 0) return;   // a button is already held

    if (keyStack.indexOf(e.code) === -1) keyStack.push(e.code);

    if (!held) {
      startHold(command, 'key', null);
    } else {
      held = command;                  // newest key wins while several are down
      setStatus('Driving ' + command, 'ok');
    }
  });

  document.addEventListener('keyup', function (e) {
    var i = keyStack.indexOf(e.code);
    if (i === -1) return;
    keyStack.splice(i, 1);

    if (heldBy !== 'key') return;

    if (keyStack.length === 0) {
      endHold(true);
    } else {
      held = KEYS[keyStack[keyStack.length - 1]];   // fall back to the key still down
      setStatus('Driving ' + held, 'ok');
    }
  });

  // ------------------------------------------------- safety net events

  window.addEventListener('blur', function () { if (held) endHold(true); });
  window.addEventListener('pagehide', function () { if (held) endHold(true); });
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'hidden' && held) endHold(true);
  });

  // ------------------------------------------------------------- start

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', injectStyle);
  } else {
    injectStyle();
  }

  // For debugging in the browser console: window.FireScoutHold.stop()
  window.FireScoutHold = { stop: emergencyStop };
})();
