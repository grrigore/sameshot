/* The parts of SameShot made to be shown to someone.

   Presentation mode: full screen, nothing but the shot. Each result is revealed by a curtain
   that sweeps across the original, then its score fills a ring. Arrows step through results,
   space plays the reveal again, D lays the red/green diff over it, S saves a share card.

   Share card: the original and the result side by side, with the change, the score and the
   cost, drawn on a canvas - copied to the clipboard to paste into Slack, or saved as PNG.

   Uses app.js's globals (state, el, $, api, allRenders, money, toast); loaded after it. */
const Present = (() => {
  let slides = [];
  let index = 0;
  let diffOn = false;
  let runs = [];          // animations of the current slide, cancelled when it changes
  let returnFocus = null; // where focus goes back to when the presentation closes

  const root = () => $('present');
  const label = (variant) => variant.label || 'Original';
  const keptOf = (render) => (render.fidelity && render.fidelity.kept !== undefined ? Number(render.fidelity.kept) : null);

  /* What each side of a slide shows: a still or a clip, and the URL. */
  function sides(pair) {
    const project = state.project;
    const before = project.kind === 'image'
      ? { kind: 'image', url: project.source_url }
      : { kind: 'video', url: project.source_url, poster: project.poster };
    const after = pair.render.kind === 'image'
      ? { kind: 'image', url: pair.render.url }
      : { kind: 'video', url: pair.render.url, poster: pair.render.poster };
    return { before, after };
  }

  function media(side, className, alt = '') {
    if (side.kind === 'image') return el('img', { className, src: side.url, alt });
    const video = el('video', { className, src: side.url, muted: true, loop: true, playsInline: true, autoplay: true });
    if (side.poster) video.poster = side.poster;
    return video;
  }

  /* The ring: an SVG circle whose stroke fills to the score, with the number counting up. */
  function ring(value) {
    const r = 34;
    const length = 2 * Math.PI * r;
    const svg = `<svg viewBox="0 0 80 80" aria-hidden="true">
      <circle cx="40" cy="40" r="${r}" class="track"/>
      <circle cx="40" cy="40" r="${r}" class="fill" stroke-dasharray="${length.toFixed(1)}" stroke-dashoffset="${length.toFixed(1)}"/>
    </svg>`;
    const node = el('div', { className: 'pr-ring' + (value === null ? ' none' : '') });
    node.innerHTML = svg;
    node.appendChild(el('div', { className: 'pr-ring-num' }, [
      el('b', { textContent: value === null ? '—' : '0' }),
      el('span', { textContent: value === null ? 'no score' : '% kept' }),
    ]));
    node.fill = () => {
      if (value === null) return;
      const fill = node.querySelector('.fill');
      runs.push(fill.animate(
        [{ strokeDashoffset: length }, { strokeDashoffset: length * (1 - value / 100) }],
        { duration: 1100, delay: 900, easing: 'cubic-bezier(.22,1,.36,1)', fill: 'forwards' }));
      countUp(node.querySelector('b'), value, 1100, 900);
    };
    return node;
  }

  function countUp(node, value, duration = 900, delay = 0) {
    const decimals = value % 1 ? 1 : 0;
    const start = performance.now() + delay;
    const step = (now) => {
      if (!node.isConnected) return;
      const t = Math.min(1, Math.max(0, (now - start) / duration));
      const eased = 1 - Math.pow(1 - t, 3);
      node.textContent = (value * eased).toFixed(decimals);
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  /* The curtain: the result is uncovered left to right over the original, its edge glowing. */
  function reveal() {
    runs.forEach((run) => run.cancel());
    runs = [];
    const after = root().querySelector('.pr-after');
    const edge = root().querySelector('.pr-edge');
    if (!after) return;
    const easing = 'cubic-bezier(.65,0,.35,1)';
    runs.push(after.animate([{ clipPath: 'inset(0 100% 0 0)' }, { clipPath: 'inset(0 0% 0 0)' }],
      { duration: 1500, delay: 350, easing, fill: 'both' }));
    runs.push(edge.animate([{ left: '0%', opacity: 1 }, { left: '100%', opacity: 1 }, { left: '100%', opacity: 0 }],
      { duration: 1800, delay: 350, easing, fill: 'both' }));
    const ringNode = root().querySelector('.pr-ring');
    if (ringNode && ringNode.fill) ringNode.fill();
  }

  async function loadDiff(pair) {
    const count = pair.render.kind === 'image' ? 1 : 8;
    try {
      const data = await api(`/api/projects/${state.project.id}/framediff/${pair.render.id}?count=${count}`);
      const ranked = data.rows.slice().sort((a, b) => (a.area || 0) - (b.area || 0));
      return ranked[Math.floor(ranked.length / 2)] || null;
    } catch (error) {
      return null;     // not compared yet: the D key just has nothing to show
    }
  }

  async function show() {
    const pair = slides[index];
    const { before, after } = sides(pair);
    const box = root().querySelector('.pr-body');
    box.innerHTML = '';
    const ratio = state.project.kind === 'image' && state.project.width
      ? state.project.width / state.project.height : 16 / 9;
    const stage = el('div', { className: 'pr-stage' }, [
      media(before, 'pr-before', 'The original'),
      media(after, 'pr-after', label(pair.variant) + ', the result'),
      el('img', { className: 'pr-diff', alt: '' }),
      el('div', { className: 'pr-edge' }),
      el('span', { className: 'pr-tag left', textContent: 'original' }),
      el('span', { className: 'pr-tag right', textContent: pair.render.kind === 'image' ? 'edited' : 'rendered' }),
    ]);
    stage.style.setProperty('--ratio', String(ratio));
    stage.onclick = reveal;
    const value = keptOf(pair.render);
    const caption = el('div', { className: 'pr-caption' }, [
      el('div', { className: 'pr-words' }, [
        el('div', { className: 'pr-change', textContent: '“' + label(pair.variant) + '”' }),
        el('div', { className: 'pr-meta mono', textContent: [
          pair.render.model ? pair.render.model.split('/').pop() : null,
          { image: 'photo edit', animate: 'animated photo', frame_locked: 'frame-locked', text: 'text only' }[pair.render.mode],
          money(pair.render.cost),
        ].filter(Boolean).join('  ·  ') }),
      ]),
      ring(value),
    ]);
    box.append(stage, caption);
    $('pr-count').textContent = (index + 1) + ' / ' + slides.length;
    $('pr-project').textContent = state.project.name;

    // Clips play together: the original is sped up or slowed down to the render's length,
    // the same normalised playhead the app's locked scrubbers use.
    const videos = stage.querySelectorAll('video');
    if (videos.length === 2) {
      const [a, b] = videos;
      const sync = () => {
        if (a.duration && b.duration) a.playbackRate = Math.min(4, Math.max(0.25, a.duration / b.duration));
      };
      a.addEventListener('loadedmetadata', sync);
      b.addEventListener('loadedmetadata', sync);
      b.addEventListener('seeked', () => { a.currentTime = (b.currentTime / (b.duration || 1)) * (a.duration || 1); });
    }

    const row = await loadDiff(pair);
    const diff = stage.querySelector('.pr-diff');
    if (row && diff.isConnected) diff.src = row.b_marked;
    diff.classList.toggle('on', diffOn && !!row);
    reveal();
  }

  function go(step) {
    if (!slides.length) return;
    index = (index + step + slides.length) % slides.length;
    show();
  }

  function toggleDiff() {
    diffOn = !diffOn;
    const diff = root().querySelector('.pr-diff');
    if (diff && diff.getAttribute('src')) diff.classList.toggle('on', diffOn);
    else if (diffOn) toast('No diff for this one yet', 'open it and press Compare first');
  }

  function onKey(event) {
    if (root().classList.contains('hidden')) return;
    const keys = {
      ArrowRight: () => go(1), ArrowDown: () => go(1), PageDown: () => go(1),
      ArrowLeft: () => go(-1), ArrowUp: () => go(-1), PageUp: () => go(-1),
      ' ': reveal, d: toggleDiff, D: toggleDiff,
      s: () => card(slides[index], 'save'), S: () => card(slides[index], 'save'),
      Escape: close,
    };
    if (event.key === 'Tab') {
      const stops = [...root().querySelectorAll('button')];
      const at = stops.indexOf(document.activeElement);
      event.preventDefault();
      stops[(at + (event.shiftKey ? -1 : 1) + stops.length) % stops.length].focus();
      return;
    }
    if (!keys[event.key]) return;
    event.preventDefault();
    event.stopPropagation();
    keys[event.key]();
  }

  function open() {
    if (!state.project) return;
    // Oldest first: the order the work was done in, which is the order to tell it in.
    slides = allRenders().slice().reverse();
    if (!slides.length) return toast('Nothing to present yet', 'make an edit or a render first', 'err');
    index = Math.max(0, slides.findIndex((pair) => pair.render.id === state.renderId));
    diffOn = false;
    returnFocus = document.activeElement;
    root().classList.remove('hidden');
    $('pr-next').focus();
    if (root().requestFullscreen) root().requestFullscreen().catch(() => { /* a window is fine too */ });
    document.addEventListener('keydown', onKey, true);
    show();
  }

  function close() {
    runs.forEach((run) => run.cancel());
    root().querySelectorAll('video').forEach((video) => video.pause());
    root().querySelector('.pr-body').innerHTML = '';
    root().classList.add('hidden');
    document.removeEventListener('keydown', onKey, true);
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    if (returnFocus && returnFocus.focus) returnFocus.focus();
  }

  /* ------------------------------------------------------------- share card */

  const loadImage = (url) => new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error('Could not load ' + url));
    image.src = url;
  });

  function fitInto(ctx, image, x, y, w, h) {
    const scale = Math.max(w / image.width, h / image.height);
    const sw = w / scale;
    const sh = h / scale;
    ctx.drawImage(image, (image.width - sw) / 2, (image.height - sh) / 2, sw, sh, x, y, w, h);
  }

  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  /* Draw the card; `mode` is 'copy' (clipboard, falling back to a download) or 'save'. */
  async function card(pair, mode = 'copy') {
    const project = state.project;
    // Clips have no still at full size on the server, so their cards use the posters.
    const beforeUrl = project.kind === 'image' ? project.source_url : project.poster;
    const afterUrl = pair.render.kind === 'image' ? pair.render.url : pair.render.poster;
    let before;
    let after;
    try {
      [before, after] = await Promise.all([loadImage(beforeUrl), loadImage(afterUrl)]);
    } catch (error) {
      return toast('Could not make the card', error.message, 'err');
    }
    const W = 1600;
    const pad = 56;
    const gap = 24;
    const cell = (W - pad * 2 - gap) / 2;
    const ratio = before.height / before.width;
    const imageH = Math.round(cell * Math.min(ratio, 1));
    const H = pad + 64 + imageH + 168;
    const canvas = Object.assign(document.createElement('canvas'), { width: W, height: H });
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#0e1115';
    ctx.fillRect(0, 0, W, H);

    ctx.font = '600 22px "IBM Plex Sans", system-ui, sans-serif';
    ctx.fillStyle = '#8b8f98';
    ctx.textBaseline = 'alphabetic';
    ctx.fillText('ORIGINAL', pad, pad + 30);
    ctx.fillStyle = '#3ddc97';
    ctx.fillText(pair.render.kind === 'image' ? 'EDITED' : 'RENDERED', pad + cell + gap, pad + 30);

    const top = pad + 52;
    [[before, pad], [after, pad + cell + gap]].forEach(([image, x]) => {
      ctx.save();
      roundRect(ctx, x, top, cell, imageH, 14);
      ctx.clip();
      fitInto(ctx, image, x, top, cell, imageH);
      ctx.restore();
    });

    const baseY = top + imageH + 72;
    ctx.fillStyle = '#f2f3f5';
    ctx.font = '600 40px "IBM Plex Sans", system-ui, sans-serif';
    let change = '“' + label(pair.variant) + '”';
    while (ctx.measureText(change).width > W - pad * 2 - 360 && change.length > 10) change = change.slice(0, -2) + '…”';
    ctx.fillText(change, pad, baseY);
    ctx.font = '400 24px ui-monospace, Menlo, monospace';
    ctx.fillStyle = '#8b8f98';
    ctx.fillText([pair.render.model ? pair.render.model.split('/').pop() : '', money(pair.render.cost) || ''].filter(Boolean).join('  ·  '),
      pad, baseY + 44);

    const value = keptOf(pair.render);
    if (value !== null) {
      const cx = W - pad - 60;
      const cy = baseY - 4;
      ctx.lineWidth = 10;
      ctx.strokeStyle = 'rgba(255,255,255,.12)';
      ctx.beginPath(); ctx.arc(cx, cy, 52, 0, Math.PI * 2); ctx.stroke();
      ctx.strokeStyle = '#3ddc97';
      ctx.lineCap = 'round';
      ctx.beginPath(); ctx.arc(cx, cy, 52, -Math.PI / 2, -Math.PI / 2 + (Math.PI * 2 * value) / 100); ctx.stroke();
      ctx.fillStyle = '#f2f3f5';
      ctx.font = '700 30px "IBM Plex Sans", system-ui, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText(String(Math.round(value)) + '%', cx, cy + 6);
      ctx.font = '500 15px "IBM Plex Sans", system-ui, sans-serif';
      ctx.fillStyle = '#8b8f98';
      ctx.fillText('kept', cx, cy + 28);
      ctx.textAlign = 'right';
      ctx.fillText('of the frame unchanged', cx - 76, cy + 28);
      ctx.textAlign = 'left';
    }
    ctx.fillStyle = '#3ddc97';
    roundRect(ctx, pad, H - 44, 18, 18, 5);
    ctx.fill();
    ctx.fillStyle = '#c9ccd2';
    ctx.font = '600 20px "IBM Plex Sans", system-ui, sans-serif';
    ctx.fillText('SameShot', pad + 28, H - 28);
    ctx.fillStyle = '#6b6f78';
    ctx.font = '400 18px "IBM Plex Sans", system-ui, sans-serif';
    ctx.fillText('same shot, one thing changed', pad + 132, H - 28);

    const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
    const name = 'sameshot-' + label(pair.variant).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') + '.png';
    if (mode === 'copy' && navigator.clipboard && window.ClipboardItem) {
      try {
        await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
        return toast('Card copied', 'paste it into Slack, an email or a doc');
      } catch (error) { /* no clipboard permission: fall through to a download */ }
    }
    const link = el('a', { href: URL.createObjectURL(blob), download: name });
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 4000);
    toast('Card saved', name);
  }

  function wire() {
    $('btn-present').onclick = open;
    $('pr-close').onclick = close;
    $('pr-prev').onclick = () => go(-1);
    $('pr-next').onclick = () => go(1);
    $('pr-diff').onclick = toggleDiff;
    $('pr-save').onclick = () => card(slides[index], 'save');
    document.addEventListener('fullscreenchange', () => {
      // Leaving full screen with the browser's own Esc closes the presentation too.
      if (!document.fullscreenElement && !root().classList.contains('hidden')) close();
    });
    document.addEventListener('keydown', (event) => {
      if (event.target.tagName === 'INPUT' || event.target.tagName === 'TEXTAREA') return;
      if ((event.key === 'p' || event.key === 'P') && root().classList.contains('hidden') && state.project) open();
    });
  }

  return { open, close, card, wire, countUp };
})();

Present.wire();
