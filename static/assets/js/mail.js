// @ts-check
/**
 * mail.js: assembles the contact address at runtime.
 *
 * Why bother: the plain string "contact@domain" never appears in the HTML
 * source, so the dumb scrapers that regex pages for mailto: links and raw
 * addresses come away empty. This is light obfuscation, not real protection:
 * anything that executes JS will still see it. The real defence is that the
 * address is a forwarding alias, not your actual inbox.
 */

const host = document.querySelector('[data-email-user][data-email-domain]');

if (host instanceof HTMLElement) {
  const user = host.dataset.emailUser ?? '';
  const domain = host.dataset.emailDomain ?? '';

  if (user && domain) {
    const address = `${user}@${domain}`;
    const link = document.createElement('a');
    // Built from parts so the literal "mailto:addr" string is never in source.
    link.href = ['mail', 'to:', address].join('');
    link.textContent = address;
    link.rel = 'nofollow';
    host.replaceChildren(link);
  }
}
