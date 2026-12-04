/* Two-step sign-in setup (#1037), shared by the sign-in page (an admin who must set it
 * up) and Settings → Admin → Security → Two-step sign-in. Plain JS, no framework.
 * Results stay in the panel; it never closes itself: the caller's onDone runs only when
 * the person has saved the recovery codes and pressed Done. */
(function () {
  'use strict';
  function el(tag, attrs, kids) {
    const e = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => {
      if (k === 'style') e.style.cssText = v;
      else if (k === 'text') e.textContent = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v);
    });
    (kids || []).forEach(c => c && e.appendChild(typeof c === 'string' ? document.createTextNode(c) : c));
    return e;
  }
  async function call(url, body) {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || ('failed (' + r.status + ')'));
    return d;
  }
  function note(box, kind, text) {
    box.textContent = text;
    box.style.color = 'var(--' + kind + ')';
    box.style.borderColor = 'var(--' + kind + ')';
    box.classList.remove('hidden');
  }
  function copy(text, box) {
    const done = () => note(box, 'ok', 'Copied.');
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(done, () => note(box, 'warn', 'Copy was blocked; select the text and copy it.'));
    } else note(box, 'warn', 'Copy needs the HTTPS page; select the text and copy it.');
  }

  /** Run setup inside ``root``. ``opts.onDone()`` after the recovery codes are saved;
   *  ``opts.base`` prefixes the API paths (default ``api/``). */
  function setup(root, opts) {
    opts = opts || {};
    const base = opts.base || 'api/';
    root.innerHTML = '';
    const msg = el('div', { role: 'alert', 'aria-live': 'polite', 'data-testid': 'two-step-msg',
      class: 'text-xs rounded px-3 py-2 border hidden' });
    const body = el('div', { class: 'space-y-3' });
    root.appendChild(body); root.appendChild(msg);
    body.appendChild(el('div', { class: 'text-xs text-slate-500', text: 'Starting…' }));

    call(base + 'auth/two-step/setup').then(s => {
      body.innerHTML = '';
      const qr = el('div', { 'data-testid': 'two-step-qr', class: 'rounded-lg p-2 mx-auto',
        style: 'background:#fff;width:max-content;max-width:100%' });
      qr.innerHTML = s.qr_svg;          // made by the bridge (segno), not user input
      const svg = qr.querySelector('svg');
      if (svg) { svg.style.maxWidth = '100%'; svg.style.height = 'auto'; svg.setAttribute('role', 'img'); svg.setAttribute('aria-label', 'QR code for your authenticator app'); }
      const grouped = s.secret.match(/.{1,4}/g).join(' ');
      const code = el('input', { class: 'form-control w-full mt-1 font-mono', inputmode: 'numeric',
        autocomplete: 'one-time-code', maxlength: '7', placeholder: '6-digit code', 'data-testid': 'two-step-code' });
      const ok = el('button', { type: 'button', class: 'btn btn-primary btn-sm', text: 'Turn on',
        'data-testid': 'two-step-confirm' });
      body.append(
        el('p', { class: 'text-xs', style: 'color:var(--text-secondary)',
          text: '1. Scan this with your authenticator app (Google Authenticator, Microsoft Authenticator, 1Password, Bitwarden, …).' }),
        qr,
        el('div', { class: 'text-xs text-slate-500' }, ['Or enter this key by hand (time-based, 6 digits, 30 seconds):']),
        el('div', { class: 'flex items-center gap-2 flex-wrap' }, [
          el('span', { class: 'font-mono text-sm select-all break-all', style: 'color:var(--text-primary)',
            'data-testid': 'two-step-secret', text: grouped }),
          el('button', { type: 'button', class: 'btn btn-secondary btn-sm', text: 'Copy',
            onclick: () => copy(s.secret, msg) })]),
        el('label', { class: 'block text-xs', style: 'color:var(--text-secondary)' },
          ['2. Enter the code the app shows now', code]),
        el('div', { class: 'flex justify-end' }, [ok]));
      const confirm = async () => {
        ok.disabled = true; msg.classList.add('hidden');
        try {
          const d = await call(base + 'auth/two-step/confirm', { code: code.value.trim() });
          showCodes(d.recovery_codes);
        } catch (e) { note(msg, 'danger', 'Not turned on: ' + e.message); ok.disabled = false; }
      };
      ok.addEventListener('click', confirm);
      code.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); confirm(); } });
      code.focus();
    }).catch(e => { body.innerHTML = ''; note(msg, 'danger', 'Can\'t start: ' + e.message); });

    function showCodes(codes) {
      body.innerHTML = '';
      msg.classList.add('hidden');
      const text = 'FranklinWH Direct Connect Bridge: two-step sign-in recovery codes\n'
        + 'Each works once, in place of a code from the app.\n\n' + codes.join('\n') + '\n';
      const ack = el('input', { type: 'checkbox', 'data-testid': 'two-step-ack' });
      const done = el('button', { type: 'button', class: 'btn btn-primary btn-sm disabled:opacity-40 disabled:cursor-not-allowed', text: 'Done',
        disabled: '', 'data-testid': 'two-step-done' });
      ack.addEventListener('change', () => { done.disabled = !ack.checked; });
      done.addEventListener('click', () => opts.onDone && opts.onDone());
      body.append(
        el('div', { class: 'text-sm', style: 'color:var(--ok)', text: 'Two-step sign-in is on.' }),
        el('p', { class: 'text-xs', style: 'color:var(--text-secondary)',
          text: 'Save these recovery codes. Each signs you in once without your phone. They are shown only now.' }),
        el('div', { 'data-testid': 'two-step-recovery', class: 'grid grid-cols-2 gap-x-4 gap-y-1 font-mono text-sm rounded-lg border p-3 select-all',
          style: 'color:var(--text-primary);border-color:var(--border)' }, codes.map(c => el('span', { text: c }))),
        el('div', { class: 'flex gap-2 flex-wrap' }, [
          el('button', { type: 'button', class: 'btn btn-secondary btn-sm', text: 'Copy', onclick: () => copy(codes.join('\n'), msg) }),
          el('button', { type: 'button', class: 'btn btn-secondary btn-sm', text: 'Download .txt', onclick: () => {
            const a = el('a', { href: URL.createObjectURL(new Blob([text], { type: 'text/plain' })),
              download: 'fwh-bridge-recovery-codes.txt' });
            document.body.appendChild(a); a.click(); a.remove();
            note(msg, 'ok', 'Downloaded fwh-bridge-recovery-codes.txt.');
          } })]),
        el('label', { class: 'flex items-center gap-2 text-xs', style: 'color:var(--text-secondary)' },
          [ack, 'I have saved my recovery codes']),
        el('div', { class: 'flex justify-end' }, [done]));
    }
  }
  window.FwhTwoStep = { setup };
})();
