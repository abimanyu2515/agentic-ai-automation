// Remembers messages and added text that appear while a script is recorded (spec 0025, AC-21).
// Runs at the start of every document, through message_watcher.py. It only reads.
// `rules` is what page_extractor.js returns, so both use the same idea of "visible",
// "message", and "text", and the same selectors. `binding` names the Python side.
(rules, binding) => {
  const LOOK_MS = 100;
  const READY_MS = 500;
  // After this long, a text that is still there is reported once a second, not every look.
  const FRESH_MS = 3000;
  const MAX_FOLLOWED = 300;
  const MAX_KEPT = 200;
  const LIMITS = { message: 300, text: 200 };
  const LIVE = '[role="alert"], [role="status"], output, [aria-live="polite"], [aria-live="assertive"]';
  const MESSAGE = `${LIVE}, ${rules.MESSAGES}`;
  // A control's caption is not a message, whatever its class says (`btn-success`).
  const NEVER = 'a, button, input, select, textarea, option, summary, script, style, template, noscript';
  const INSIDE = `${NEVER}, label, h1, h2, h3, [role="alert"], [role="status"]`;

  const doc = `${Date.now()}-${Math.random()}`;
  const followed = { message: new Map(), text: new Map() }; // element -> its current sighting, or null
  const kept = new Map(); // id -> sighting, with ended ones
  let nextId = 1;
  let changed = new Set();
  let lastBeat = 0;

  const plain = ({ id, kind, text, url, start, seen, end, ready }) => ({ id, kind, text, url, start, seen, end, ready });
  const live = () => [...followed.message.values(), ...followed.text.values()].filter(Boolean);
  const tell = (report) => {
    try {
      const sent = window[binding]({ doc, ...report });
      if (sent && sent.catch) sent.catch(() => {});
    } catch (e) { /* the page is closing */ }
  };
  const send = () => {
    const now = Date.now();
    const open = live();
    const beat = open.some((one) => now - one.start < FRESH_MS) || (open.length && now - lastBeat >= 1000);
    if (!changed.size && !beat) return;
    lastBeat = now;
    const sightings = [...changed].map(plain);
    changed = new Set();
    tell({ sightings, live: open.map((one) => [one.id, one.seen]) });
  };

  // What the person typed, in a text area or an editable region, is never read.
  const textOf = (el) => {
    const typed = 'textarea, select, script, style, [contenteditable]';
    if (!el.querySelector(typed)) return rules.clean(el.textContent, 301);
    const copy = el.cloneNode(true);
    copy.querySelectorAll(typed).forEach((node) => node.remove());
    return rules.clean(copy.textContent, 301);
  };
  const shownText = (el, kind) => {
    if (!rules.visible(el) || (!el.matches(LIVE) && !rules.ownText(el))) return '';
    const text = textOf(el);
    return text.length > LIMITS[kind] ? '' : text;
  };

  const close = (sighting, noticedNow) => {
    const now = Date.now();
    // A change reports itself at once. Anything else is noticed late, so use the last time it was seen.
    sighting.end = noticedNow && now - sighting.seen <= LOOK_MS * 1.5 ? now : sighting.seen;
    changed.add(sighting);
  };
  const look = (noticedNow) => {
    const now = Date.now();
    for (const kind of ['message', 'text']) {
      for (const [el, current] of followed[kind]) {
        const text = el.isConnected ? shownText(el, kind) : '';
        if (current && current.text === text) {
          current.seen = now;
          if (!current.ready && now - current.start >= READY_MS) {
            current.ready = true;
            changed.add(current);
          }
          continue;
        }
        if (current) close(current, noticedNow);
        let next = null;
        if (text) {
          next = { id: nextId, kind, text, url: location.href, start: now, seen: now, end: null, ready: false, el };
          nextId += 1;
          kept.set(next.id, next);
          if (kept.size > MAX_KEPT) kept.delete(kept.keys().next().value);
          changed.add(next);
        }
        if (el.isConnected) followed[kind].set(el, next);
        else followed[kind].delete(el);
      }
    }
  };

  const follow = (el, kind) => {
    if (followed.message.has(el) || followed.text.has(el)) return;
    if (el.matches(NEVER) || el.isContentEditable || (el.parentElement && el.parentElement.closest(INSIDE))) return;
    const list = followed[kind];
    if (list.size >= MAX_FOLLOWED) list.delete(list.keys().next().value);
    list.set(el, null);
  };
  const followOne = (el) => {
    if (el.matches(MESSAGE)) follow(el, 'message');
    else if (document.readyState === 'complete' && el.matches(rules.TEXT) && rules.ownText(el)) follow(el, 'text');
  };
  const followMessages = () => document.querySelectorAll(MESSAGE).forEach((el) => follow(el, 'message'));

  const guarded = (work) => (...args) => {
    try {
      work(...args);
    } catch (e) {
      tell({ failed: true });
    }
  };
  const onChange = (records) => {
    // While the document loads, only messages count, so one search covers every record.
    if (document.readyState !== 'complete') followMessages();
    else {
      for (const record of records) {
        const target = record.type === 'characterData' ? record.target.parentElement : record.target;
        if (record.type === 'attributes') {
          if (target.matches(MESSAGE)) follow(target, 'message');
          continue;
        }
        if (record.type === 'characterData' && target) followOne(target);
        for (const node of record.addedNodes) {
          if (node.nodeType === 3 && target && target.nodeType === 1) followOne(target);
          if (node.nodeType !== 1 || !node.isConnected) continue;
          followOne(node);
          node.querySelectorAll(`${MESSAGE}, ${rules.TEXT}`).forEach(followOne);
        }
      }
    }
    look(true);
  };
  new MutationObserver(guarded(onChange)).observe(document, {
    childList: true, subtree: true, characterData: true, attributes: true,
    attributeFilter: ['class', 'style', 'hidden', 'role', 'aria-live', 'open'],
  });
  setInterval(guarded(() => {
    look(false);
    send();
  }), LOOK_MS);

  addEventListener('pagehide', guarded(() => {
    live().forEach((sighting) => close(sighting, false));
    followed.message.clear();
    followed.text.clear();
    send();
  }));
  addEventListener('pageshow', guarded((event) => {
    if (!event.persisted) return;
    tell({ hello: true });
    followMessages();
  }));

  const shown = (id) => {
    const sighting = kept.get(id);
    return sighting && sighting.end === null && sighting.el.isConnected ? sighting.el : null;
  };
  Object.defineProperty(window, binding + 'State', {
    value: Object.freeze({
      report: () => {
        look(false);
        return {
          doc,
          sightings: [...kept.values()].map(plain),
          live: live().map((one) => [one.id, one.seen]),
        };
      },
      selectors: (id) => {
        const el = shown(id);
        return el ? rules.selectorsOf(el) : null;
      },
      element: shown,
    }),
  });
  tell({ hello: true });
}
