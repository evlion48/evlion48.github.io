// @ts-check
/**
 * typed.js: types out the hero terminal lines once.
 *
 * Design rules this follows:
 *  - Progressive enhancement. The real text lives in `data-type-text`
 *    attributes with a <noscript> fallback, so a JS-off visitor sees the
 *    finished output immediately and nothing is hidden from crawlers.
 *  - No layout shift. Each line is its own block element, so an empty
 *    span still occupies one line-height of space before typing starts.
 *  - Respects `prefers-reduced-motion` and plays only once per tab session,
 *    because an animation that replays on every navigation is a toy, not UX.
 *  - Skippable. Any click, keypress or tap fills everything instantly.
 */

/** Milliseconds per character when a line has no explicit speed. */
const DEFAULT_SPEED = 22;
/** Pause between finished lines, in ms. Mimics a human hitting enter. */
const LINE_PAUSE = 190;
/** sessionStorage key so the intro plays once per tab, not per page view. */
const PLAYED_KEY = 'evlion48:hero-typed';

/**
 * @param {number} ms
 * @returns {Promise<void>}
 */
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Writes the full text of every target immediately. Used for reduced motion,
 * repeat visits in the same tab, and when the user skips.
 * @param {HTMLElement[]} targets
 * @returns {void}
 */
function fillInstantly(targets) {
  for (const el of targets) {
    el.textContent = el.dataset.typeText ?? '';
  }
}

/**
 * Types one element character by character.
 * @param {HTMLElement} el
 * @param {HTMLElement|null} cursor Cursor node parked at the active line.
 * @returns {Promise<void>}
 */
async function typeElement(el, cursor) {
  const text = el.dataset.typeText ?? '';
  const speed = Number(el.dataset.typeSpeed ?? DEFAULT_SPEED);

  // Park the cursor at the end of the line currently being typed.
  if (cursor) el.after(cursor);

  el.textContent = '';
  for (const char of text) {
    el.textContent += char;
    // Slight jitter so it reads like a person typing, not a metronome.
    await sleep(speed + Math.random() * speed * 0.5);
  }
}

async function run() {
  const seq = document.querySelector('[data-typed-seq]');
  if (!(seq instanceof HTMLElement)) return;

  /** @type {HTMLElement[]} */
  const targets = Array.from(seq.querySelectorAll('[data-type-text]'));
  if (targets.length === 0) return;

  // The <noscript> fallbacks would duplicate the output once JS runs,
  // so drop them the moment we know we are in charge of rendering.
  for (const tag of seq.querySelectorAll('noscript')) tag.remove();

  const cursor = seq.querySelector('[data-type-cursor]');
  const finalCursor = cursor instanceof HTMLElement ? cursor : null;
  /** Where the cursor belongs when the whole sequence is done. */
  const cursorHome = finalCursor?.parentElement ?? null;

  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const alreadyPlayed = sessionStorage.getItem(PLAYED_KEY) === '1';

  if (reducedMotion || alreadyPlayed) {
    fillInstantly(targets);
    return;
  }

  // Let the visitor bail out of the animation at any time.
  let skipped = false;
  /** @type {() => void} */
  const skip = () => {
    if (skipped) return;
    skipped = true;
    fillInstantly(targets);
    if (finalCursor && cursorHome) cursorHome.append(finalCursor);
  };
  const skipEvents = ['pointerdown', 'keydown', 'wheel'];
  for (const evt of skipEvents) {
    window.addEventListener(evt, skip, { once: true, passive: true });
  }

  for (const target of targets) {
    if (skipped) break;
    await typeElement(target, finalCursor);
    if (skipped) break;
    await sleep(LINE_PAUSE);
  }

  // Return the cursor to the trailing prompt line and clean up listeners.
  if (!skipped && finalCursor && cursorHome) cursorHome.append(finalCursor);
  for (const evt of skipEvents) window.removeEventListener(evt, skip);

  sessionStorage.setItem(PLAYED_KEY, '1');
}

run();
