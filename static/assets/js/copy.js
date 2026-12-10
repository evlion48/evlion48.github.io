// @ts-check
/**
 * copy.js: adds a copy button to every code block on a post page.
 *
 * Writeups are half commands, so making them one-click copyable is the single
 * highest-value interaction on the site. Pure progressive enhancement: with JS
 * off you still select and copy by hand, nothing is hidden.
 */

/**
 * Copies text using the async Clipboard API, with a fallback for
 * non-secure contexts (plain http://localhost previews, older browsers).
 * @param {string} text
 * @returns {Promise<boolean>} whether the copy succeeded
 */
async function copyText(text) {
  // navigator.clipboard only exists in secure contexts (https or localhost).
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // fall through to the legacy path below
    }
  }

  // Legacy path: a throwaway textarea plus document.execCommand.
  const scratch = document.createElement('textarea');
  scratch.value = text;
  scratch.setAttribute('readonly', '');
  scratch.style.position = 'fixed';
  scratch.style.opacity = '0';
  document.body.append(scratch);
  scratch.select();
  let ok = false;
  try {
    ok = document.execCommand('copy');
  } catch {
    ok = false;
  }
  scratch.remove();
  return ok;
}

/**
 * @param {HTMLElement} block The <pre> or .codehilite container.
 * @returns {void}
 */
function decorate(block) {
  // Wrap so the button can be absolutely positioned against the code box.
  const wrap = document.createElement('div');
  wrap.className = 'code-wrap';
  block.replaceWith(wrap);
  wrap.append(block);

  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'copy-btn';
  btn.textContent = 'copy';
  btn.setAttribute('aria-label', 'Copy code to clipboard');

  btn.addEventListener('click', async () => {
    const code = block.querySelector('code') ?? block;
    const ok = await copyText(code.textContent ?? '');
    btn.textContent = ok ? 'copied' : 'failed';
    btn.dataset.copied = ok ? '1' : '0';
    setTimeout(() => {
      btn.textContent = 'copy';
      delete btn.dataset.copied;
    }, 1400);
  });

  wrap.append(btn);
}

// .codehilite is what Pygments wraps highlighted blocks in; the bare <pre>
// selector catches any block that was not highlighted.
const blocks = document.querySelectorAll('.prose .codehilite, .prose pre:not(.codehilite pre)');
for (const block of blocks) {
  if (block instanceof HTMLElement && !block.closest('.code-wrap')) decorate(block);
}
