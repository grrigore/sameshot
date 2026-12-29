/* SameShot - design 1a: split compare centre stage, clip read in a fixed right rail.
   No framework and no build step: it has to just run tomorrow. */

const state = {
  config: null,
  projects: [],
  project: null,
  variantId: null,
  renderId: null,
  jobs: [],
  tab: 'read',
  view: 'split',        // split | wipe | single
  swapped: false,
  locked: true,         // both scrubbers move together
  loop: false,          // loop the active shot
  mode: 'text',         // text | frame_locked
  rendering: false,
  activeShot: -1,
  position: 0,         // playhead as a fraction, so clips of different lengths stay in step
  sound: 'off',        // off | a | b - which pane is audible
  diff: null,          // cached frame-by-frame comparison for the selected render
  diffPeak: 8,         // loudest change in that comparison, for scaling the bars
  diffFlash: null,     // timer that clears the "you landed here" mark
};

const $ = (id) => document.getElementById(id);
/* A photo project has no timeline: edits are stills, and a clip only appears once one is animated. */
const isPhoto = () => !!(state.project && state.project.kind === 'image');
const el = (tag, props = {}, children = []) => {
  const node = Object.assign(document.createElement(tag), props);
  (Array.isArray(children) ? children : [children]).forEach((child) => {
    if (child === null || child === undefined) return;
    node.appendChild(typeof child === 'string' ? document.createTextNode(child) : child);
  });
  return node;
};

async function api(path, options = {}) {
  // The visitor's keys ride along on every call; the server keeps none of them.
  const response = await fetch(path, {
    ...options,
    headers: { ...(options.headers || {}), ...Keys.headers() },
  });
  if (response.status === 401) {
    showLogin();
    throw new Error('Log in first');
  }
  if (!response.ok) {
    let detail = response.statusText;
    try { detail = (await response.json()).detail || detail; } catch (e) { /* keep status text */ }
    throw new Error(detail);
  }
  return response.json();
}

/* ----------------------------------------------------------------- login */

function showLogin() {
  $('login').classList.remove('hidden');
  document.querySelector('.app').classList.add('hidden');
  const error = new URLSearchParams(location.search).get('login_error');
  if (error) {
    const msg = $('login-msg');
    msg.textContent = error.replace(/\+/g, ' ');
    msg.classList.remove('hidden');
    history.replaceState(null, '', '/');
  }
}

function showApp(user) {
  $('login').classList.add('hidden');
  document.querySelector('.app').classList.remove('hidden');
  // On your own machine there is nothing to log out of: the next request lets you back in.
  $('who').textContent = user.local ? 'On this computer' : user.email;
  $('btn-logout').classList.toggle('hidden', !!user.local);
}

async function requestLogin(event) {
  event.preventDefault();
  const email = $('login-email').value.trim();
  const button = $('login-send');
  const msg = $('login-msg');
  setBusy(button, 'sending…');
  try {
    const result = await api('/auth/request', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email }),
    });
    msg.textContent = result.delivered === 'console'
      ? 'No email provider is configured, so the link was printed in the server log. Open it from there.'
      : 'Check your inbox — the link works once, for 15 minutes.';
    msg.classList.remove('hidden');
  } catch (error) {
    msg.textContent = error.message;
    msg.classList.remove('hidden');
  }
  setBusy(button, null);
}

async function logout() {
  await fetch('/auth/logout', { method: 'POST' });
  location.reload();
}

function toast(message, sub = '', kind = 'ok') {
  let tray = document.querySelector('.toasts');
  if (!tray) tray = document.body.appendChild(el('div', { className: 'toasts' }));
  const node = el('div', { className: 'toast ' + kind }, [
    el('span', { textContent: message }),
    sub ? el('span', { className: 'sub', textContent: sub }) : null,
  ]);
  tray.appendChild(node);
  setTimeout(() => node.remove(), kind === 'err' ? 7000 : 3500);
  if (document.hidden) flashTitle(message);
}

let titleTimer = null;
function flashTitle(message) {
  clearTimeout(titleTimer);
  document.title = '✓ ' + message;
  const restore = () => { document.title = 'SameShot'; document.removeEventListener('visibilitychange', restore); };
  document.addEventListener('visibilitychange', restore);
  titleTimer = setTimeout(restore, 20000);
}

function asText(value) {
  if (value === null || value === undefined) return '';
  if (typeof value === 'string') return value;
  if (Array.isArray(value)) return value.map(asText).join(' · ');
  return Object.entries(value).map(([k, v]) => `${k}: ${asText(v)}`).join(' · ');
}

const clock = (seconds) => {
  const value = Math.max(0, seconds || 0);
  return Math.floor(value / 60) + ':' + (value % 60).toFixed(1).padStart(4, '0');
};

/* -------------------------------------------------------------------- boot */

async function boot() {
  document.querySelectorAll('.ui-select').forEach(UI.select);
  $('login-form').onsubmit = requestLogin;
  $('btn-logout').onclick = logout;
  const me = await fetch('/api/me').then((r) => r.json()).catch(() => ({ user: null }));
  if (!me.user) return showLogin();
  showApp(me.user);
  state.config = await api('/api/config');
  paintKeyStatus();
  fillModelPicker();
  fillImageModelPicker();
  wireEvents();
  await refreshProjects();
  await applyDeepLink();
  // A first-time visitor with nothing to spend gets the panel opened for them, once.
  if (!Keys.any() && !state.config.server_key
      && !sessionStorage.getItem('sameshot.asked')) {
    sessionStorage.setItem('sameshot.asked', '1');
    openSettings();
  }
  setInterval(renderQueue, 1000);   // keeps the elapsed counters ticking
}

/* ?project=<id or name>&view=grid&tab=prompts&render=<id> opens straight onto a view - to
   send someone a link, or to take a screenshot. Anything unknown is ignored. */
async function applyDeepLink() {
  const link = new URLSearchParams(location.search);
  const wanted = link.get('project');
  const hit = wanted && state.projects.find((p) => p.id === wanted || p.name === wanted);
  if (hit && (!state.project || state.project.id !== hit.id)) await selectProject(hit.id);
  if (!state.project) return;
  const render = link.get('render');
  if (render && allRenders().some((pair) => pair.render.id === render)) {
    state.renderId = render;
    state.variantId = allRenders().find((pair) => pair.render.id === render).variant.id;
  }
  const view = link.get('view');
  if (view && [...$('seg-view').children].some((button) => button.dataset.value === view)) state.view = view;
  const tab = link.get('tab');
  if (['read', 'prompts', 'renders'].includes(tab)) state.tab = tab;
  if (state.project.draft) return;      // a draft shows only its options, nothing to link into
  renderTabs();
  renderPlayers();
  updatePrimary();
}

function fillModelPicker() {
  // A visitor holding only a Google key can only render Google's own models; showing
  // the rest would just be a list of ways to fail.
  const googleOnly = !!Keys.get('GOOGLE_API_KEY') && !Keys.get('OPENROUTER_API_KEY')
    && !(state.config.server_keys || []).includes('openrouter');
  const models = state.config.video_models
    .filter((model) => !googleOnly || model.id.startsWith('google/veo'));
  $('sel-model').setOptions(models.map((model) => ({
    value: model.id,
    label: model.name.replace('Google: ', ''),
    hint: (model.resolutions || []).slice(-1)[0] || '',
  })), models.some((m) => m.id === state.config.defaults.video_model)
    ? state.config.defaults.video_model : (models[0] || {}).id);
  syncModelCapabilities();
}

const currentModel = () => state.config.video_models.find((m) => m.id === $('sel-model').value) || null;

function fillImageModelPicker() {
  const fallback = state.config.defaults.image_model;
  const models = (state.config.image_models || []).length
    ? state.config.image_models : [{ id: fallback, name: fallback, estimate: null }];
  $('sel-image-model').setOptions(models.map((model) => ({
    value: model.id,
    label: model.name.replace('Google: ', '').replace('OpenAI: ', ''),
    hint: model.estimate ? '≈$' + model.estimate.toFixed(2) : '',
  })), models.some((m) => m.id === fallback) ? fallback : models[0].id);
}

/* What one photo edit costs with the chosen image model, from OpenRouter's price list. */
const imageEstimate = () => {
  const model = (state.config.image_models || []).find((m) => m.id === $('sel-image-model').value);
  return model && model.estimate ? model.estimate : null;
};

const MODES = {
  video: [{ value: 'text', label: 'Text only' }, { value: 'frame_locked', label: 'Frame-locked' }],
  image: [{ value: 'image', label: 'Edit photo' }, { value: 'animate', label: 'Animate' }],
};

/* The mode switch means different things for a clip and a photo; rebuild it when the kind changes. */
function syncModeSegment() {
  const kind = isPhoto() ? 'image' : 'video';
  if (!MODES[kind].some((option) => option.value === state.mode)) state.mode = MODES[kind][0].value;
  if ($('seg-mode').dataset.kind !== kind) {
    $('seg-mode').dataset.kind = kind;
    UI.segmented($('seg-mode'), MODES[kind], state.mode, setMode);
  } else if ($('seg-mode').setValue) {
    $('seg-mode').setValue(state.mode);
  }
  syncModelCapabilities();
  syncOptionVisibility();
}

/* Show only the settings the current mode uses: a photo edit has no duration or video model. */
function syncOptionVisibility() {
  const stillOnly = isPhoto() && state.mode === 'image';
  ['sel-model', 'sel-duration', 'sel-resolution'].forEach((id) => $(id).classList.toggle('hidden', stillOnly));
  $('chk-audio').closest('label').classList.toggle('hidden', stillOnly);
  $('sel-image-model').classList.toggle('hidden', !isPhoto() && state.mode === 'text');
}

function syncModelCapabilities() {
  const model = currentModel();
  const durations = (model && model.durations.length ? model.durations : [4, 6, 8]).slice().sort((a, b) => a - b);
  const resolutions = model && model.resolutions.length ? model.resolutions : ['720p', '1080p'];

  const duration = $('sel-duration');
  const keptDuration = duration.value;
  duration.setOptions(durations.map((d) => ({ value: d, label: d + ' seconds' })),
    durations.includes(Number(keptDuration)) ? keptDuration : durations[durations.length - 1]);

  const resolution = $('sel-resolution');
  const keptResolution = resolution.value;
  resolution.setOptions(resolutions.map((r) => ({ value: r, label: r })),
    resolutions.includes(keptResolution) ? keptResolution
      : (resolutions.includes('1080p') ? '1080p' : resolutions[0]));

  $('chk-audio').disabled = !(model && model.audio);
  if (!(model && model.audio)) $('chk-audio').checked = false;

  const canLock = model && (model.frame_images || []).includes('first_frame');
  if ($('seg-mode').setDisabled) {
    $('seg-mode').setDisabled('frame_locked', !canLock);
    $('seg-mode').setDisabled('animate', !canLock);
  }
  if (!canLock && state.mode === 'frame_locked') setMode('text');
  if (!canLock && state.mode === 'animate') setMode('image');

  updateModeHint();
  updateCost();
}

function setMode(mode) {
  state.mode = mode;
  if ($('seg-mode').setValue) $('seg-mode').setValue(mode);
  updateModeHint();
  syncOptionVisibility();
  updatePrimary();
}

const MODE_HINTS = {
  text: 'Re-renders from the prompt alone. Same kind of scene, not the same subject.',
  frame_locked: 'Edits the first frame, then animates it. Same subject, same framing.',
  image: 'Edits the photo itself. Seconds, about 15¢.',
  animate: 'Turns the photo, or the edit you picked, into a clip.',
};

function updateModeHint() {
  $('mode-hint').textContent = MODE_HINTS[state.mode] || '';
}

/* What the primary button acts on. Animating with an edited photo picked animates that
   edit, under the prompt it came from; everything else uses the prompt that is selected. */
function renderTarget() {
  const variants = (state.project && state.project.variants) || [];
  const pair = state.project ? selectedRender() : null;
  if (isPhoto() && state.mode === 'animate' && pair && pair.render.kind === 'image') {
    return { variant: pair.variant, fromRender: pair.render.id, label: (pair.variant.label || 'edit') + ' · edit' };
  }
  const variant = variants.find((v) => v.id === state.variantId) || null;
  return { variant, fromRender: null, label: variant ? (variant.label || 'Original') : '' };
}

/* One primary button, two states: text in the box means "write me that prompt"
   (free); an empty box means "render the prompt I have selected" (costs money). */
function updatePrimary() {
  const button = $('btn-render');
  if (button.dataset.idle) return;                    // busy, leave the label alone
  const change = $('change-input').value.trim();
  const target = renderTarget();
  const verb = { image: 'Edit photo', animate: 'Animate' }[state.mode] || 'Render';
  button.innerHTML = '';
  button.classList.remove('quiet-primary');
  button.title = '';
  if (change && isPhoto() && state.mode === 'image') {
    // A photo edit costs cents: typing a change and pressing the button does it all.
    button.append('Edit photo');
    button.append(el('span', { className: 'cost mono', id: 'cost' }));
    button.disabled = !state.project || !state.project.analysis || state.rendering;
    if (!state.project || !state.project.analysis) button.title = 'Read the photo first';
    updateCost();
  } else if (change) {
    // A clip render costs dollars: write the prompt first, so it can be read before paying.
    button.append('Write prompt');
    button.append(el('span', { className: 'cost mono', textContent: 'free' }));
    button.disabled = !state.project || !state.project.analysis;
  } else if (!Keys.any() && !(state.config && state.config.server_key)) {
    button.append(verb);
    button.disabled = true;
    return;
  } else {
    // The original photo has nothing to edit; it can only be animated.
    const nothingToEdit = state.mode === 'image' && target.variant && !target.variant.image_edit_instruction;
    if (nothingToEdit || (state.mode === 'image' && !target.variant)) {
      button.append('Type a change first');
      button.disabled = true;
      return;
    }
    // Re-running a change that already has a result spends money again: say so, quietly.
    const again = state.mode === 'image' && (target.variant.renders || []).some((r) => r.kind === 'image');
    button.append(again ? 'Edit again' : verb);
    button.classList.toggle('quiet-primary', again);
    if (target.variant) button.append(el('span', { className: 'picked', textContent: '“' + target.label + '”' }));
    button.append(el('span', { className: 'cost mono', id: 'cost' }));
    button.disabled = !target.variant || state.rendering;
    updateCost();
  }
}

function updateCost() {
  if (isPhoto() && state.mode === 'image') {
    const estimate = imageEstimate();
    const node = $('cost');
    if (node) node.textContent = estimate ? '≈$' + estimate.toFixed(2) : '';
    return;
  }
  const model = currentModel();
  if (!model) return;
  const seconds = Number($('sel-duration').value || 0);
  const audio = $('chk-audio').checked;
  const resolution = $('sel-resolution').value;
  const skus = model.pricing || {};
  const suffix = resolution === '4K' ? '_4k' : (resolution === '720p' ? '_720p' : '');
  const base = 'duration_seconds_with' + (audio ? '' : 'out') + '_audio';
  const rate = Number(skus[base + suffix] || skus[base] || 0);
  // The Render button's innerHTML is replaced while it is busy, so #cost may be gone.
  const node = $('cost');
  if (node) node.textContent = rate ? '$' + (rate * seconds).toFixed(2) : '';
}

/* ----------------------------------------------------------------- library */

async function refreshProjects(selectId) {
  state.projects = await api('/api/projects');
  $('clips-count').textContent = 'Clips · ' + state.projects.length;
  renderLibrary();
  const wanted = selectId || (state.project && state.project.id)
    || (state.projects.length ? state.projects[0].id : null);
  if (wanted && state.projects.some((p) => p.id === wanted)) await selectProject(wanted);
  else showEmpty();
  renderSpent();
}

/* With nothing in the library, offer the gallery that ships with the repo: a first look at
   the grid, the diff and the presentation, before there is a key or a photo. */
async function offerExamples() {
  const box = $('examples');
  let list = [];
  try { list = await api('/api/examples'); } catch (error) { list = []; }
  box.innerHTML = '';
  box.classList.toggle('hidden', !list.length);
  list.forEach((example) => {
    const button = el('button', { className: 'ui-btn accent' }, [
      'Open the example: ' + example.title,
      el('span', { className: 'ui-cost mono', textContent: example.results + ' edits · free' }),
    ]);
    button.onclick = async () => {
      setBusy(button, 'opening…');
      try {
        const project = await api('/api/examples/' + encodeURIComponent(example.name), { method: 'POST' });
        state.view = 'grid';
        await refreshProjects(project.id);
        toast('Example opened', 'the grid, then Diff, then Present (P)');
      } catch (error) {
        setBusy(button, null);
        toast('Could not open the example', error.message, 'err');
      }
    };
    box.appendChild(button);
  });
}

function showEmpty() {
  offerExamples();
  state.project = null;
  $('clip-name').textContent = '';
  $('clip-chips').innerHTML = '';
  $('empty').classList.remove('hidden');
  $('workspace').classList.add('hidden');
}

function renderLibrary() {
  const list = $('library');
  list.innerHTML = '';
  state.projects.forEach((project) => {
    const renders = (project.variants || []).reduce((total, v) => total + (v.renders || []).length, 0);
    const row = el('div', { className: 'clip' + (state.project && state.project.id === project.id ? ' on' : '') }, [
      el('img', { src: project.poster || '', alt: '' }),
      el('div', { className: 'clip-body' }, [
        el('div', { className: 'clip-name', textContent: project.name }),
        el('div', {
          className: 'clip-sub',
          textContent: project.draft
            ? `draft · ${(project.candidates || []).length} option${(project.candidates || []).length === 1 ? '' : 's'}`
            : project.kind === 'image'
            ? `photo · ${renders} result${renders === 1 ? '' : 's'}`
            : `${(project.duration || 0).toFixed(1)}s · ${renders} render${renders === 1 ? '' : 's'}`,
        }),
      ]),
      el('button', { className: 'clip-del', textContent: '×', title: 'Delete' }),
    ]);
    row.querySelector('.clip-del').onclick = async (event) => {
      event.stopPropagation();
      await api('/api/projects/' + project.id, { method: 'DELETE' });
      if (state.project && state.project.id === project.id) state.project = null;
      await refreshProjects();
    };
    row.onclick = () => selectProject(project.id);
    list.appendChild(row);
  });
}

async function selectProject(projectId) {
  const project = await api('/api/projects/' + projectId);
  const switching = !state.project || state.project.id !== projectId;
  state.project = project;
  if (switching) {
    state.variantId = null; state.renderId = null; state.activeShot = -1;
    // A photo opens on its evidence; a clip on the two players.
    state.view = project.kind === 'image' ? 'proof' : 'split';
  }
  if (!state.renderId) {
    const newest = allRenders()[0];
    if (newest) state.renderId = newest.render.id;
  }
  renderLibrary();
  renderWorkspace();
}

/* --------------------------------------------------------------- workspace */

const shotsOf = () => (state.project && state.project.analysis && state.project.analysis.shots) || [];

function renderWorkspace() {
  const project = state.project;
  if (!project) return showEmpty();
  $('empty').classList.add('hidden');
  $('workspace').classList.remove('hidden');

  // A draft (started from a description) has no original yet: only the pick screen.
  const draft = !!project.draft;
  $('workspace').classList.toggle('drafting', draft);
  $('pickwrap').classList.toggle('hidden', !draft);
  if (draft) {
    $('clip-name').textContent = project.name;
    $('clip-chips').innerHTML = '';
    $('clip-chips').appendChild(el('span', { textContent: 'draft' }));
    document.querySelector('.app').classList.add('focus');
    renderPick();
    return;
  }

  $('clip-name').textContent = project.name;
  $('clip-chips').innerHTML = '';
  [isPhoto() ? 'photo' : `${(project.duration || 0).toFixed(1)}s`, `${project.width}×${project.height}`,
   project.analysis ? null : 'not read yet'].filter(Boolean)
    .forEach((text) => $('clip-chips').appendChild(el('span', { textContent: text })));

  const noun = isPhoto() ? 'photo' : 'clip';
  $('btn-analyze').textContent = (project.analysis ? 're-read ' : 'read ') + noun;
  $('time-total').textContent = clock(project.duration);
  // Photos keep their own shape on screen; clips and renders are 16:9 or 9:16.
  const ratio = isPhoto() && project.width && project.height ? project.width / project.height : 16 / 9;
  document.querySelector('.stage').style.setProperty('--aspect', String(ratio));
  document.querySelector('.stage').style.setProperty('--ratio', String(ratio));
  syncViewSegment();
  syncModeSegment();
  $('btn-batch').classList.toggle('hidden', !isPhoto());

  renderPlayers();
  renderSegments();
  renderFilmstrip();
  renderVariantPicker();
  renderSuggestions();
  fillDiffRates();
  renderTabs();
  updatePrimary();
  tick();
}

function allRenders() {
  const out = [];
  (state.project.variants || []).forEach((variant) => {
    (variant.renders || []).forEach((render) => out.push({ variant, render }));
  });
  return out.sort((a, b) => b.render.created_at - a.render.created_at);
}

const selectedRender = () => allRenders().find((pair) => pair.render.id === state.renderId) || null;

const MODE_LABELS = { frame_locked: 'frame-locked', text: 'free', image: 'edit', animate: 'animated' };
/* Scores read number first, whole numbers, one decimal only where rounding would lie (99.5, 1.3). */
const keptNumber = (value) => {
  const n = Number(value);
  return n > 0 && n < 100 && (n < 10 || n > 99) ? n.toFixed(1) : String(Math.round(n));
};
const kept = (render) => (render.fidelity && render.fidelity.kept !== undefined ? keptNumber(render.fidelity.kept) + '% kept' : null);
/* A small edit that changed a large part of the frame: the model re-composed the shot instead
   of editing it. The server decides (framediff.moved); the UI only says so. */
const frameMoved = (render) => !!(render.fidelity && render.fidelity.moved);
/* The fixed sentence every photo edit is wrapped in ends with this; what follows is the edit. */
const FRAME_END = 'Change only this: ';
const money = (cost) => (cost ? '$' + Number(cost).toFixed(2) : null);

function syncViewSegment() {
  const kind = isPhoto() ? 'image' : 'video';
  if (!isPhoto() && (state.view === 'grid' || state.view === 'proof')) state.view = 'split';
  if ($('seg-view').dataset.kind === kind) return;
  $('seg-view').dataset.kind = kind;
  const views = [
    { value: 'split', label: 'Split' },
    { value: 'wipe', label: 'Wipe' },
    { value: 'single', label: 'Single' },
    { value: 'diff', label: 'Diff', title: 'what changed, frame by frame' },
  ];
  if (isPhoto()) {
    views.unshift({ value: 'proof', label: 'Proof', title: 'every edit with what it kept, changed and cost' });
    views.push({ value: 'grid', label: 'Grid', title: 'every edit of this photo at once' });
  }
  UI.segmented($('seg-view'), views, state.view, (view) => { state.view = view; renderPlayers(); });
}

function renderPlayers() {
  const project = state.project;
  if (!project || project.draft) return;  // no original yet: the pick screen is all there is
  const pair = selectedRender();
  const viewer = $('viewer');
  viewer.className = 'viewer ' + state.view;
  // The frame diff and the grid replace the players entirely.
  const showDiff = state.view === 'diff';
  const showGrid = state.view === 'grid';
  const showProof = state.view === 'proof';
  viewer.classList.toggle('hidden', showDiff || showGrid || showProof);
  $('proofwrap').classList.toggle('hidden', !showProof);
  // The proof view carries its own detail, so the right rail steps aside for it.
  document.querySelector('.app').classList.toggle('focus', showProof);
  if (showProof) renderProof();
  $('diffwrap').classList.toggle('hidden', !showDiff);
  $('gridwrap').classList.toggle('hidden', !showGrid);
  if (showDiff) renderDiff(pair);
  if (showGrid) renderGrid();
  // A photo edit is one comparison: no sampling rate, no timeline of change.
  const stillDiff = !!(pair && pair.render.kind === 'image');
  document.querySelector('.stripwrap').classList.toggle('hidden', stillDiff);
  $('sel-diff-count').classList.toggle('hidden', stillDiff);

  const left = {
    url: project.source_url, kind: isPhoto() ? 'image' : 'video', poster: project.poster,
    label: 'Original', title: '', meta: isPhoto() ? 'photo' : 'source', accent: false,
  };
  const right = pair
    ? {
      url: pair.render.url,
      kind: pair.render.kind || 'video',
      poster: pair.render.poster,
      label: pair.render.kind === 'image' ? 'Edit' : 'Render',
      title: '“' + (pair.variant.label || 'original') + '”',
      meta: [money(pair.render.cost), kept(pair.render), MODE_LABELS[pair.render.mode] || 'free']
        .filter(Boolean).join(' · '),
      accent: true,
    }
    : { url: '', kind: 'video', label: 'Result', title: state.rendering ? 'working…' : 'nothing selected yet', meta: '', accent: true };

  // A photo with only stills on screen has nothing to play.
  const moving = !isPhoto() || (pair && pair.render.kind !== 'image');
  $('transport').classList.toggle('hidden', !moving || showGrid || showProof);
  $('filmstrip').classList.toggle('hidden', isPhoto());

  // Each element keeps its own clip for the whole session: moving a src between
  // <video> elements reloads it, which loses the position and silently drops the
  // seek that follows. Swapping is a layout change, nothing more.
  paint('a', left);
  paint('b', right);
  const single = state.view === 'single';
  const showRenderAlone = single && !!pair;
  $('pane-a').style.order = state.swapped ? 2 : 1;
  $('pane-b').style.order = state.swapped ? 1 : 2;
  $('pane-a').classList.toggle('hidden', showRenderAlone);
  $('viewer').classList.toggle('swapped', state.swapped);
  $('btn-swap').disabled = !pair;
  // Nothing to loop before the clip has been read into shots.
  $('btn-loop').disabled = !shotsOf().length;
  // Both of these need a prompt, and a prompt needs the read.
  const unread = !state.project.analysis;
  updatePrimary();

  $('b-placeholder').classList.toggle('hidden', !(state.rendering && !pair));
  $('b-progress').classList.toggle('hidden', !state.rendering);
  const nothingToCompare = !pair && !state.rendering;
  $('pane-b').classList.toggle('hidden', (single && !pair) || nothingToCompare);
  if (nothingToCompare && state.view === 'split') viewer.classList.replace('split', 'solo');
  $('wipe-handle').classList.toggle('hidden', state.view !== 'wipe');
  // Centre the wipe the first time it is opened; the viewer has no width before that.
  if (state.view === 'wipe' && !$('viewer').style.getPropertyValue('--wipe') && window.setWipePercent) {
    window.setWipePercent(50);
  }
  if ($('seg-view').setValue) $('seg-view').setValue(state.view);
  $('lock').classList.toggle('off', !state.locked);
  $('btn-loop').classList.toggle('on', state.loop);
  $('btn-sound').textContent = state.sound === 'off'
    ? 'sound off'
    : 'sound: ' + ($(state.sound + '-label').textContent || state.sound).toLowerCase();
  $('btn-sound').classList.toggle('on', state.sound !== 'off');
}

function paint(side, source) {
  const video = $('video-' + side);
  const still = $('img-' + side);
  const isStill = source.kind === 'image';
  still.classList.toggle('hidden', !isStill || !source.url);
  video.classList.toggle('hidden', isStill);
  if (isStill) {
    if (still.dataset.src !== source.url) {
      still.dataset.src = source.url;
      still.src = source.url;
    }
    // An empty dataset.src takes the video out of the transport (master/slave skip it).
    if (video.dataset.src) {
      video.pause();
      video.dataset.src = '';
      video.removeAttribute('src');
      video.load();
    }
  } else if (video.dataset.src !== source.url) {
    video.dataset.src = source.url;
    // A still of the clip until the first frame decodes, instead of a black box.
    if (source.poster) video.poster = source.poster; else video.removeAttribute('poster');
    if (source.url) video.src = source.url; else video.removeAttribute('src');
  }
  video.muted = state.sound !== side;
  if (!video.dataset.wired) {
    video.dataset.wired = '1';
    // A freshly assigned src has no duration yet, so re-apply the position once
    // the metadata lands - otherwise the seek that triggered the swap is lost.
    video.addEventListener('loadedmetadata', () => {
      const length = lengthOf(video);
      if (length && state.position) video.currentTime = state.position * length;
    });
  }
  // Unlocked means the two clips move independently, so each needs its own controls.
  video.controls = !state.locked;
  $(side + '-label').textContent = source.label;
  $(side + '-label').className = 'lab' + (source.accent ? ' on' : '');
  $(side + '-title').textContent = source.title || '';
  $(side + '-meta').textContent = source.meta || '';
}

/* In Single view with a render picked, the render is the only clip on screen, so
   it drives the transport; otherwise the source does. */
const master = () => (isPhoto() || $('pane-a').classList.contains('hidden') ? $('video-b') : $('video-a'));
const slave = () => (master() === $('video-a') ? $('video-b') : $('video-a'));

/* The two clips rarely share a length - a 10s source against a 4/6/8s Veo render -
   so the transport works in normalised position and each video is mapped onto its
   own duration. Playhead, shot highlighting and the lock all read from here. */
const lengthOf = (video) => (Number.isFinite(video.duration) && video.duration > 0 ? video.duration : 0);
const masterLength = () => lengthOf(master()) || (state.project ? state.project.duration || 1 : 1);
const sourceLength = () => (state.project && state.project.duration) || masterLength();
const positionNow = () => Math.min(1, (master().currentTime || 0) / (masterLength() || 1));

function renderSegments() {
  const total = state.project.duration || 1;
  const shots = shotsOf();
  const segs = $('segs');
  segs.innerHTML = '';
  const spans = shots.length
    ? shots.map((shot) => Math.max(0.15, (Number(shot.end) || total) - (Number(shot.start) || 0)))
    : [total];
  spans.forEach((span, index) => {
    segs.appendChild(el('i', { style: 'flex:' + span.toFixed(2), className: index === state.activeShot ? 'on' : '' }));
  });
}

function renderFilmstrip() {
  const strip = $('filmstrip');
  strip.innerHTML = '';
  (state.project.frames || []).forEach((frame) => {
    const img = el('img', { src: frame.url, title: frame.t + 's', alt: '' });
    img.onclick = () => seek(frame.t);
    strip.appendChild(img);
  });
}

/* Frame-by-frame comparison against the selected render. Local ffmpeg, no API cost,
   so it can be sampled as densely as the user wants and filtered by how much moved. */
async function renderDiff(pair) {
  if (!pair) {
    $('diffstrip').innerHTML = '';
    $('diffgrid').innerHTML = '';
    $('diffgrid').appendChild(el('p', { className: 'pane-empty', textContent: 'Pick a render first — the diff needs something to compare against.' }));
    $('diff-summary').textContent = '';
    return;
  }
  if (state.diff && state.diff.render_id === pair.render.id && state.diff.count === diffCount()) {
    return drawDiff(pair);
  }
  const count = diffCount();
  try {
    const cached = await api(`/api/projects/${state.project.id}/framediff/${pair.render.id}?count=${count}`);
    state.diff = cached;
    drawDiff(pair);
  } catch (error) {
    state.diff = null;
    $('diffstrip').innerHTML = '';
    $('diffgrid').innerHTML = '';
    $('diffgrid').appendChild(el('p', { className: 'pane-empty', textContent: 'Not compared yet — press Compare.' }));
    $('diff-summary').textContent = '';
  }
}

const diffCount = () => {
  const pair = state.project ? selectedRender() : null;
  return pair && pair.render.kind === 'image' ? 1 : Number($('sel-diff-count').value);
};

/* The clip has 24 frames a second; comparing all 240 would be unreadable and slow.
   The choice people actually want is a rate - one sample a second, or four. */
function fillDiffRates() {
  const duration = (state.project && state.project.duration) || 8;
  const select = $('sel-diff-count');
  const previous = select.value;
  const options = [['every 2s', 0.5], ['every 1s', 1], ['every 0.5s', 2], ['every 0.25s', 4]]
    .map(([label, perSecond]) => {
      const count = Math.max(4, Math.min(48, Math.round(duration * perSecond)));
      return { value: count, label, hint: count + ' frames' };
    });
  const keep = options.some((option) => String(option.value) === String(previous));
  select.setOptions(options, keep ? previous : options[1].value);
}
const diffThreshold = () => Number($('diff-threshold').value);

async function runDiff() {
  const pair = selectedRender();
  if (!pair) return toast('Pick a render first', '', 'err');
  const button = $('btn-diff-run');
  setBusy(button, 'comparing…');
  try {
    const job = await api(`/api/projects/${state.project.id}/framediff`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ render_id: pair.render.id, count: diffCount() }),
    });
    await track(job, async (fresh) => {
      setBusy(button, null);
      if (fresh.status === 'error') return;
      state.diff = fresh.result;
      drawDiff(pair);
      toast('Compared', 'average change ' + fresh.result.summary.avg + '%');
    });
  } catch (error) {
    setBusy(button, null);
    toast('Diff failed', error.message, 'err');
  }
}

function drawDiff(pair) {
  const data = state.diff;
  const strip = $('diffstrip');
  const grid = $('diffgrid');
  strip.innerHTML = '';
  grid.innerHTML = '';
  if (!data) return;
  state.diffPair = pair;

  const threshold = diffThreshold();
  // Scale the bars to the loudest change in this comparison, with a floor so a clip
  // that barely moved does not get magnified into looking dramatic.
  const peak = Math.max(8, ...data.rows.map((row) => row.score));
  state.diffPeak = peak;
  const height = (score) => Math.max(3, Math.min(100, (score / peak) * 100));
  $('strip-end').textContent = ((state.project && state.project.duration) || 0).toFixed(1) + 's';

  // A bar per sampled position: the shape of the change over the clip, at a glance.
  data.rows.forEach((row) => {
    const bar = el('button', {
      className: 'tick',
      title: row.source_time.toFixed(1) + 's · ' + row.score.toFixed(1) + '% changed',
    }, el('i', { style: 'height:' + height(row.score) + '%' }));
    bar.dataset.index = row.index;
    bar.onclick = () => {
      const target = grid.querySelector('[data-index="' + row.index + '"]');
      if (!target) return;
      target.scrollIntoView({ behavior: 'smooth', block: 'center' });
      // Scrolling alone leaves you wondering which row you landed on; hold a mark
      // on it long enough to find it, then let it fade.
      grid.querySelectorAll('.diffrow.landed').forEach((node) => node.classList.remove('landed'));
      requestAnimationFrame(() => target.classList.add('landed'));
      clearTimeout(state.diffFlash);
      state.diffFlash = setTimeout(() => target.classList.remove('landed'), 2600);
      strip.querySelectorAll('.tick.picked').forEach((node) => node.classList.remove('picked'));
      bar.classList.add('picked');
    };
    strip.appendChild(bar);
  });

  grid.appendChild(el('div', { className: 'diffhead' }, [
    el('span', {}, [el('span', { className: 'swatch before' }), 'Original — red is what was there']),
    el('span', {}, [el('span', { className: 'swatch after' }), 'Render “' + (pair.variant.label || '') + '” — green is what is there now']),
  ]));

  grid.appendChild(el('p', { className: 'pane-empty hidden', id: 'diff-empty' }));
  data.rows.forEach((row) => {
    // dataset, not a property: el() assigns properties, and `data-index` as a property
    // is invisible to querySelector, which is what the filter matches on.
    const node = el('div', { className: 'diffrow' }, [
      el('figure', {}, [
        el('img', { src: row.a_marked, alt: '' }),
        el('figcaption', { className: 'mono', textContent: row.source_time.toFixed(1) + 's' }),
      ]),
      el('figure', {}, [
        el('img', { src: row.b_marked, alt: '' }),
        el('span', { className: 'pct-badge mono', textContent: row.score.toFixed(1) + '%' }),
        el('figcaption', { className: 'mono', textContent: row.render_time.toFixed(1) + 's' }),
      ]),
    ]);
    node.dataset.index = row.index;
    grid.appendChild(node);
  });
  applyDiffFilter();
}

/* Filtering must not rebuild the list: recreating forty <img> nodes on every step of
   the slider makes the frames flash and the scroll position meaningless. */
function applyDiffFilter() {
  const data = state.diff;
  if (!data) return;
  const threshold = diffThreshold();
  let shown = 0;

  data.rows.forEach((row) => {
    const visible = row.score >= threshold;
    if (visible) shown += 1;
    const node = $('diffgrid').querySelector('.diffrow[data-index="' + row.index + '"]');
    if (node) node.classList.toggle('hidden', !visible);
    const tick = $('diffstrip').querySelector('.tick[data-index="' + row.index + '"]');
    if (tick) tick.classList.toggle('on', visible);
  });

  const summary = data.summary || {};
  const stats = $('diff-summary');
  stats.innerHTML = '';
  [summary.kept !== undefined ? ['kept', summary.kept + '% of the frame'] : null,
   ['avg', (summary.avg !== undefined ? summary.avg : 0) + '%'],
   ['max', (summary.max !== undefined ? summary.max : 0) + '%'],
   ['shown', shown + '/' + data.rows.length]].filter(Boolean).forEach(([key, value]) => {
    stats.appendChild(el('span', { className: 'stat' }, [
      el('span', { className: 'k', textContent: key }), el('span', { textContent: value }),
    ]));
  });

  const limit = $('strip-limit');
  limit.classList.toggle('hidden', threshold <= 0);
  limit.style.bottom = Math.max(3, Math.min(100, (threshold / (state.diffPeak || 8)) * 100)) + '%';
  limit.dataset.label = threshold + '%';

  const empty = $('diff-empty');
  if (empty) {
    empty.textContent = 'Nothing above ' + threshold + '% — the render kept those frames as they were.';
    empty.classList.toggle('hidden', shown > 0);
  }
}

function renderVariantPicker() {
  const variants = state.project.variants || [];
  if (!state.variantId || !variants.some((v) => v.id === state.variantId)) {
    const last = variants[variants.length - 1];
    state.variantId = last ? last.id : null;
  }
  $('sel-variant').setOptions(variants.map((variant) => ({
    value: variant.id,
    label: variant.label || 'prompt',
    hint: (variant.renders || []).length ? (variant.renders || []).length + ' rendered' : '',
  })), state.variantId || '');
}

const suggestions = () => (isPhoto()
  ? ['at night', 'in the snow', 'golden hour light', 'on a marble table', 'make it red']
  : ['make the dog black', 'at night', 'heavy rain', 'slow motion', 'snow']);

function renderSuggestions() {
  const box = $('suggestions');
  box.innerHTML = '';
  suggestions().forEach((text) => {
    const chip = el('button', { className: 'chip', textContent: text });
    chip.onclick = () => { $('change-input').value = text; $('change-input').focus(); };
    box.appendChild(chip);
  });
}

/* ------------------------------------------------------------- transport */

function seekFraction(fraction) {
  const position = Math.min(0.999, Math.max(0, fraction));
  [master(), slave()].forEach((video) => {
    if (!video.dataset.src) return;
    if (!state.locked && video !== master()) return;
    const length = lengthOf(video);
    if (length) video.currentTime = position * length;
  });
  tick();
}

/* `seconds` is always on the source clip's timeline - that is what the shot list
   and the filmstrip are numbered in. */
function seek(seconds) {
  seekFraction(seconds / (sourceLength() || 1));
}

function togglePlay() {
  if (!master().dataset.src) return;      // a photo with no clip: nothing to play
  const videos = [master(), slave()].filter((video) => video.dataset.src);
  const playing = !master().paused;
  videos.forEach((video) => {
    if (!state.locked && video !== master()) return;
    if (playing) video.pause(); else video.play();
  });
  $('btn-play').classList.toggle('playing', !playing);
  $('btn-play').setAttribute('aria-label', playing ? 'Play' : 'Pause');
}

function tick() {
  const position = positionNow();
  state.position = position;
  $('time-now').textContent = clock(master().currentTime || 0);
  $('time-total').textContent = clock(masterLength());
  $('playhead').style.left = (position * 100).toFixed(2) + '%';

  // Shots are described on the source timeline; map the playhead back onto it.
  const sourceTime = position * sourceLength();
  const shots = shotsOf();
  const index = shots.findIndex((shot) => sourceTime >= Number(shot.start) && sourceTime < Number(shot.end));
  if (index !== state.activeShot) {
    state.activeShot = index;
    renderSegments();
    highlightShot();
  }
  if (state.loop && index >= 0 && sourceTime >= Number(shots[index].end) - 0.05) {
    seek(Number(shots[index].start) + 0.02);
  }
  if (state.locked) {
    const other = slave();
    const otherLength = lengthOf(other);
    if (other.dataset.src && otherLength) {
      const want = position * otherLength;
      if (Math.abs((other.currentTime || 0) - want) > 0.25) other.currentTime = want;
    }
  }
}

function highlightShot() {
  document.querySelectorAll('.shot').forEach((row, index) => {
    row.classList.toggle('on', index === state.activeShot);
  });
}

/* ------------------------------------------------------------ right rail */

function renderTabs() {
  document.querySelectorAll('#rtabs button').forEach((button) => {
    button.classList.toggle('on', button.dataset.tab === state.tab);
  });
  const variants = (state.project.variants || []).length;
  const renders = allRenders().length;
  document.querySelector('#rtabs button[data-tab="prompts"]').textContent = 'Prompts' + (variants ? ' · ' + variants : '');
  document.querySelector('#rtabs button[data-tab="renders"]').textContent = 'Renders' + (renders ? ' · ' + renders : '');
  ['read', 'prompts', 'renders'].forEach((name) => {
    $('tab-' + name).classList.toggle('hidden', name !== state.tab);
  });
  renderRead();
  renderPrompts();
  renderRenderList();
}

function fact(term, value, kind) {
  return el('div', { className: 'fact' + (kind ? ' ' + kind : '') }, [
    el('dt', { textContent: term }),
    el('dd', { textContent: asText(value) }),
  ]);
}

function renderRead() {
  const pane = $('tab-read');
  pane.innerHTML = '';
  const spec = state.project.analysis;
  if (!spec) {
    pane.appendChild(el('p', { className: 'pane-empty', textContent: `Not read yet — press “read ${isPhoto() ? 'photo' : 'clip'}” below.` }));
    return;
  }

  if (spec.summary) pane.appendChild(el('p', { className: 'summary', textContent: spec.summary }));

  const facts = el('dl', { className: 'facts' });
  (spec.subjects || []).forEach((subject) => {
    facts.appendChild(fact(subject.id || subject.what || 'subject', subject.appearance));
    facts.appendChild(fact('does', subject.action));
  });
  [['scene', 'environment'], ['camera', 'camera'], ['light', 'lighting'], ['style', 'style'],
   ['text', 'text'], ['sound', 'audio']].forEach(([term, key]) => {
    if (spec[key]) facts.appendChild(fact(term, spec[key]));
  });
  if (spec.negative) facts.appendChild(fact('avoid', spec.negative, 'avoid'));
  pane.appendChild(facts);

  const shots = shotsOf();
  if (shots.length) {
    pane.appendChild(el('div', { className: 'shots-head' }, el('span', { className: 'lab', textContent: 'Shot by shot · ' + shots.length })));
    const list = el('div', { className: 'shots' });
    shots.forEach((shot, index) => {
      const row = el('button', { className: 'shot' + (index === state.activeShot ? ' on' : '') }, [
        el('time', { textContent: `${Number(shot.start).toFixed(1)}–${Number(shot.end).toFixed(1)}` }),
        el('div', {}, [
          el('div', { className: 'what', textContent: shot.subject_action || shot.framing || '' }),
          el('div', { className: 'cam', textContent: [shot.shot_size, shot.angle, shot.camera_move].filter(Boolean).join(' · ') }),
        ]),
      ]);
      row.onclick = () => { seek(Number(shot.start) + 0.05); if (master().paused) togglePlay(); };
      list.appendChild(row);
    });
    pane.appendChild(list);
  }
}

/* Word-level diff against the base prompt. Prompts are ~150 words, so a plain
   LCS table is instant and gives a much better read than line diffing: an edit
   usually rewrites a few words inside long, otherwise identical shot blocks. */
function wordDiff(oldText, newText) {
  // Punctuation is its own token, otherwise "Retriever," and "Retriever" read as a
  // rewrite and the diff fills up with noise.
  const split = (text) => text.split(/(\s+|[.,;:!?[\]])/).filter((token) => token !== '');
  const a = split(oldText);
  const b = split(newText);
  const table = Array.from({ length: a.length + 1 }, () => new Uint32Array(b.length + 1));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let k = b.length - 1; k >= 0; k--) {
      table[i][k] = a[i] === b[k] ? table[i + 1][k + 1] + 1 : Math.max(table[i + 1][k], table[i][k + 1]);
    }
  }
  const parts = [];
  const push = (type, text) => {
    const last = parts[parts.length - 1];
    if (last && last.type === type) last.text += text;
    else parts.push({ type, text });
  };
  let i = 0;
  let k = 0;
  while (i < a.length && k < b.length) {
    if (a[i] === b[k]) { push('same', a[i]); i++; k++; }
    else if (table[i + 1][k] >= table[i][k + 1]) { push('del', a[i]); i++; }
    else { push('add', b[k]); k++; }
  }
  while (i < a.length) { push('del', a[i]); i++; }
  while (k < b.length) { push('add', b[k]); k++; }
  return parts;
}

function diffNode(oldText, newText) {
  const box = el('div', { className: 'ptext diff' });
  wordDiff(oldText, newText).forEach((part) => {
    if (part.type === 'same') box.appendChild(document.createTextNode(part.text));
    else box.appendChild(el('span', { className: part.type, textContent: part.text }));
  });
  return box;
}

function startEditing(card, variant) {
  if (card.querySelector('.pedit')) return;
  const area = el('textarea', { className: 'pedit', value: variant.prompt, rows: 14 });
  const negative = el('input', {
    className: 'pneg-edit', type: 'text', value: variant.negative_prompt || '',
    placeholder: 'negative prompt — things to keep out of frame',
  });
  const save = el('button', { className: 'ui-btn small mono accent', textContent: 'save' });
  const cancel = el('button', { className: 'ui-btn small mono', textContent: 'cancel' });
  const box = el('div', { className: 'pform' }, [area, negative, el('div', { className: 'prow' }, [save, cancel])]);

  const target = card.querySelector('.ptext');
  card.replaceChild(box, target);
  area.focus();

  cancel.onclick = () => renderPrompts();
  save.onclick = async () => {
    if (!area.value.trim()) return toast('The prompt cannot be empty', '', 'err');
    save.disabled = true;
    try {
      await api(`/api/projects/${state.project.id}/variants/${variant.id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt: area.value, negative_prompt: negative.value }),
      });
      await selectProject(state.project.id);
      state.tab = 'prompts';
      renderTabs();
      if (card.closest('#prompt-dialog')) $('prompt-dialog').close();
      toast('Prompt saved', 'renders will use your version');
    } catch (error) {
      save.disabled = false;
      toast('Could not save', error.message, 'err');
    }
  };
}

function promptCard(variant) {
    const copy = el('button', { className: 'ui-btn small mono', textContent: 'copy' });
    copy.onclick = () => { navigator.clipboard.writeText(variant.prompt); toast('Prompt copied'); };
    const use = el('button', { className: 'ui-btn small mono', textContent: 'use' });
    use.onclick = () => {
      state.variantId = variant.id;
      $('sel-variant').value = variant.id;
      updatePrimary();
      toast('Selected for render', 'press Render to generate it');
    };

    const base = (state.project.variants || []).find((v) => v.id === 'base');
    const body = el('div', { className: 'ptext', textContent: variant.prompt });

    // The model's prompt is a draft: it can be hand-edited before it is rendered.
    const editButton = el('button', { className: 'ui-btn small mono', textContent: 'edit' });
    editButton.onclick = () => startEditing(card, variant);
    // The rail is 392px wide; six timestamped blocks read far better full width.
    const openButton = el('button', { className: 'ui-btn small mono', textContent: 'open' });
    openButton.onclick = () => openPromptDialog(variant);
    const card = el('div', { className: 'pcard' }, [
      el('header', {}, [
        el('span', { textContent: variant.label || 'Original' }),
        variant.edited_at ? el('span', { className: 'edited mono', textContent: 'edited' }) : null,
        el('span', { className: 'grow' }), openButton, editButton, use, copy,
      ]),
      body,
    ]);

    // Reading a 150-word prompt to spot what moved is hopeless; show the diff.
    if (base && variant.id !== 'base') {
      const views = UI.segmented(el('div', { className: 'pviews' }), [
        { value: 'current', label: 'current' },
        { value: 'old', label: 'original' },
        { value: 'diff', label: 'diff' },
      ], 'current', (key) => {
        const replacement = key === 'diff'
          ? diffNode(base.prompt, variant.prompt)
          : el('div', { className: 'ptext', textContent: key === 'old' ? base.prompt : variant.prompt });
        card.replaceChild(replacement, card.querySelector('.ptext'));
      });
      // Its own row: six buttons in one header overflow the 392px rail and make the
      // whole card scroll sideways.
      const viewRow = el('div', { className: 'pviews-row' }, views);
      card.insertBefore(viewRow, card.querySelector('.ptext'));
    }
    if (variant.negative_prompt) card.appendChild(el('div', { className: 'pneg', textContent: 'avoid: ' + variant.negative_prompt }));
    if ((variant.changed || []).length) {
      card.appendChild(el('div', { className: 'tags changed' }, variant.changed.map((t) => el('span', { textContent: asText(t) }))));
    }
    if ((variant.preserved || []).length) {
      card.appendChild(el('div', { className: 'tags kept' }, variant.preserved.map((t) => el('span', { textContent: asText(t) }))));
    }
    return card;
}

function renderPrompts() {
  const pane = $('tab-prompts');
  pane.innerHTML = '';
  const variants = state.project.variants || [];
  if (!variants.length) {
    pane.appendChild(el('p', { className: 'pane-empty', textContent: 'No prompts yet — read the clip first.' }));
    return;
  }
  const list = el('div', { className: 'plist' });
  variants.slice().reverse().forEach((variant) => list.appendChild(promptCard(variant)));
  pane.appendChild(list);
}

function openPromptDialog(variant) {
  const body = $('prompt-dialog-body');
  body.innerHTML = '';
  const card = promptCard(variant);
  card.classList.add('wide');
  [...card.querySelectorAll('header button')].forEach((button) => {
    if (button.textContent === 'open') button.remove();   // pointless inside the popup
  });
  body.appendChild(card);
  $('prompt-dialog').showModal();
}

function renderRenderList() {
  const pane = $('tab-renders');
  pane.innerHTML = '';
  const pairs = allRenders();
  if (!pairs.length) {
    pane.appendChild(el('p', { className: 'pane-empty', textContent: 'No renders yet.' }));
    return;
  }
  const grid = el('div', { className: 'rlist' });
  pairs.forEach(({ variant, render }) => {
    const card = el('button', { className: 'rcard' + (state.renderId === render.id ? ' on' : '') }, [
      el('img', { src: render.poster || '', alt: '' }),
      el('div', { className: 'rb' }, [
        el('div', { className: 'rt', textContent: variant.label || 'Original' }),
        el('div', {
          className: 'rs',
          textContent: (render.kind === 'image'
            ? [render.model.split('/').pop(), 'edit', money(render.cost), kept(render)]
            : [render.model.split('/').pop(), MODE_LABELS[render.mode] || 'free', render.resolution,
              render.duration + 's', money(render.cost), kept(render)])
            .filter(Boolean).join(' · '),
        }),
      ]),
    ]);
    card.onclick = () => {
      state.renderId = render.id;
      if (state.view === 'single') state.view = 'split';
      renderRenderList();
      renderPlayers();
    };
    grid.appendChild(card);
  });
  pane.appendChild(grid);
}

/* ------------------------------------------------------------------ jobs */

function renderQueue() {
  const box = $('queue');
  box.innerHTML = '';
  const jobs = state.jobs.slice(-6).reverse();
  if (!jobs.length) {
    box.appendChild(el('div', { className: 'qmsg', style: 'padding:0 8px', textContent: 'nothing running' }));
  }
  jobs.forEach((job) => {
    const running = job.status === 'running' || job.status === 'queued';
    const elapsed = Math.round((Date.now() - (job.startedAt || Date.now())) / 1000);
    const last = (job.log || []).slice(-1)[0];
    const node = el('div', { className: 'qjob ' + job.status }, [
      el('div', { className: 'qhead' }, [
        el('span', { className: 'qname', textContent: job.title }),
        el('span', {
          className: 'qstate',
          textContent: running ? clock(elapsed).replace('.0', '') : (job.status === 'error' ? 'failed' : 'done'),
        }),
      ]),
    ]);
    if (running) node.appendChild(el('div', { className: 'qbar' }, el('i')));
    if (last || job.error) node.appendChild(el('div', { className: 'qmsg', textContent: job.error || last.message }));
    box.appendChild(node);
  });
  renderStatusPill();
}

function renderStatusPill() {
  const pill = $('status-pill');
  const running = state.jobs.filter((job) => job.status === 'running' || job.status === 'queued');
  if (!running.length) return pill.classList.add('hidden');
  const job = running[running.length - 1];
  const elapsed = Math.round((Date.now() - (job.startedAt || Date.now())) / 1000);
  pill.className = 'status';
  $('status-text').textContent = job.title.toLowerCase() + ' · ' + clock(elapsed).replace('.0', '');
  pill.classList.remove('hidden');
}

function renderSpent() {
  const midnight = new Date();
  midnight.setHours(0, 0, 0, 0);
  let total = 0;
  state.projects.forEach((project) => (project.variants || []).forEach((variant) => {
    (variant.renders || []).forEach((render) => {
      if (render.cost && render.created_at * 1000 >= midnight.getTime()) total += Number(render.cost);
    });
  }));
  $('spent').textContent = 'spent today   $' + total.toFixed(2);
}

async function track(job, onDone, onPoll) {
  job.startedAt = Date.now();
  state.jobs.push(job);
  if (state.jobs.length > 8) state.jobs.shift();
  renderQueue();
  return new Promise((resolve) => {
    let misses = 0;
    const poll = async () => {
      let fresh;
      try {
        fresh = await api('/api/jobs/' + job.id);
        misses = 0;
      } catch (error) {
        // Never leave the caller hanging: a dead server has to unstick the UI too.
        if (++misses < 5) return setTimeout(poll, 2000);
        job.status = 'error';
        job.error = 'lost contact with the server — the job may still be running';
        renderQueue();
        toast('Lost contact with the server', 'reload once it is back', 'err');
        if (onDone) await onDone(job);
        return resolve(job);
      }
      Object.assign(job, fresh);
      renderQueue();
      if (onPoll && fresh.status === 'running') {
        try { await onPoll(fresh); } catch (error) { /* a missed refresh is not worth failing the job over */ }
      }
      if (fresh.status === 'done' || fresh.status === 'error') {
        if (fresh.status === 'error') toast('Failed', fresh.error, 'err');
        if (onDone) await onDone(fresh);
        return resolve(fresh);
      }
      setTimeout(poll, 1200);
    };
    setTimeout(poll, 700);
  });
}

function setBusy(button, label) {
  if (label) {
    button.dataset.idle = button.dataset.idle || button.innerHTML;
    button.disabled = true;
    button.innerHTML = '';
    button.append(el('span', { className: 'spin' }), label);
  } else if (button.dataset.idle) {
    button.disabled = false;
    button.innerHTML = button.dataset.idle;
    delete button.dataset.idle;
  }
}

/* --------------------------------------------------------------- settings */

/* Keys are written to the macOS keychain (or a 0600 file where there is none) and
   never sent back to the browser - the panel only ever shows a masked preview, so a
   saved key cannot be read out again through the UI. */
async function openSettings() {
  const dialog = $('settings-dialog');
  dialog.showModal();
  await drawSettings();
}

async function drawSettings() {
  const body = $('settings-body');
  body.innerHTML = '';
  const server = await api('/api/config').then((config) => config.server_key).catch(() => false);

  $('settings-note').textContent = 'Either key runs the whole app. It stays in this browser '
    + 'and rides along with each request, so the work goes on your own credit — never stored '
    + 'on the server, never shared with anyone else using this site.';

  Keys.PROVIDERS.forEach((provider) => {
    const stored = Keys.get(provider.name);
    const location = Keys.where(provider.name);

    const input = el('input', {
      className: 'ui-input', type: 'password', placeholder: provider.hint,
      autocomplete: 'off', spellcheck: false,
    });
    const remember = el('input', { type: 'checkbox', checked: location !== 'this tab' });
    const rememberLabel = el('label', { className: 'ui-check' }, [
      remember, el('span', { className: 'track' }), el('span', { textContent: 'remember on this device' }),
    ]);
    const save = el('button', { className: 'ui-btn small accent', textContent: 'Save' });
    const clear = el('button', { className: 'ui-btn small', textContent: 'Remove' });
    clear.disabled = !stored;

    save.onclick = () => {
      if (!input.value.trim()) return toast('Paste a key first', '', 'err');
      Keys.set(provider.name, input.value, remember.checked);
      input.value = '';
      toast(provider.label + ' key saved', remember.checked ? 'kept on this device' : 'kept until you close the tab');
      drawSettings();
      paintKeyStatus();
      fillModelPicker();
    };
    clear.onclick = () => {
      Keys.forget(provider.name);
      toast(provider.label + ' key removed from this browser');
      drawSettings();
      paintKeyStatus();
      fillModelPicker();
    };

    const state_node = stored
      ? el('span', { className: 'key-state ok' }, [
        el('span', { className: 'mono', textContent: Keys.mask(stored) }),
        el('span', { className: 'src', textContent: 'kept in ' + location }),
      ])
      : el('span', { className: 'key-state', textContent: provider.required ? 'required — not set' : 'not set' });

    body.appendChild(el('div', { className: 'key-row' }, [
      el('div', { className: 'key-meta' }, [
        el('div', { className: 'key-name' }, [el('span', { textContent: provider.label }), state_node]),
        el('div', { className: 'key-use', textContent: provider.used_for }),
      ]),
      el('div', { className: 'key-form' }, [input, save, clear]),
      el('div', { className: 'key-foot' }, [
        rememberLabel,
        el('span', { className: 'grow' }),
        el('a', { className: 'key-link', href: provider.link, target: '_blank', rel: 'noreferrer', textContent: 'get a key ↗' }),
      ]),
    ]));
  });

  if (server) {
    body.appendChild(el('p', { className: 'key-note', textContent:
      'This server also has a key of its own (from .env or the keychain). It is used only '
      + 'when you have not set one here — handy when you run the app locally.' }));
  }
}

/* The badge in the top bar: whose key is doing the work. */
function paintKeyStatus() {
  const own = Keys.any();
  const server = !!(state.config && state.config.server_key);
  const badge = $('key-status');
  badge.textContent = own ? 'Your key' : (server ? 'Key from .env' : 'No key: add one');
  badge.className = 'key mono' + (own || server ? '' : ' err');
  // Without a usable key nothing here can run, so say so once, where it is visible.
  $('keygate').classList.toggle('hidden', own || server);
  ['btn-render', 'btn-analyze', 'btn-batch'].forEach((id) => {
    const button = $(id);
    if (!button) return;
    button.dataset.needsKey = own || server ? '' : '1';
    if (!own && !server) button.disabled = true;
  });
}

/* ---------------------------------------------------------------- actions */

async function upload(file) {
  const job = { id: 'local', title: file.name, status: 'running', log: [{ message: 'uploading' }], startedAt: Date.now() };
  state.jobs.push(job);
  renderQueue();
  try {
    const project = await api('/api/projects', { method: 'POST', body: (() => {
      const form = new FormData();
      form.append('file', file);
      return form;
    })() });
    job.status = 'done';
    job.log.push({ message: 'frames extracted' });
    await refreshProjects(project.id);
    if (project.copied_from) toast('Clip added', 'same footage as “' + project.copied_from + '” — read and prompts carried over');
    else toast('Clip added', 'read it next');
  } catch (error) {
    job.status = 'error';
    job.error = error.message;
    toast('Upload failed', error.message, 'err');
  }
  renderQueue();
}

async function analyseClip() {
  const button = $('btn-analyze');
  setBusy(button, 'reading…');
  try {
    const job = await api(`/api/projects/${state.project.id}/analyze`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode: 'auto', duration: Number($('sel-duration').value) }),
    });
    await track(job, async (fresh) => {
      setBusy(button, null);
      if (fresh.status === 'error') return;
      await selectProject(state.project.id);
      state.tab = 'read';
      renderTabs();
      toast(isPhoto() ? 'Photo read' : 'Clip read', isPhoto() ? 'base prompt ready — describe a change' : 'shots and base prompt ready');
    });
  } catch (error) {
    setBusy(button, null);
    toast('Failed', error.message, 'err');
  }
}

async function makePrompt(change) {
  const job = await api(`/api/projects/${state.project.id}/edit`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ change, duration: Number($('sel-duration').value) }),
  });
  const done = await track(job);
  if (!done || done.status !== 'done') return null;
  state.variantId = done.result.variant_id;
  await selectProject(state.project.id);
  renderTabs();
  return done.result.variant_id;
}

async function promptOnly() {
  const change = $('change-input').value.trim();
  if (!change) return toast('Describe the change first', '', 'err');
  const button = $('btn-render');
  setBusy(button, 'writing…');
  const variantId = await makePrompt(change);
  setBusy(button, null);
  if (variantId) {
    $('change-input').value = '';        // the box empties, so the button becomes Render
    state.tab = 'prompts';
    renderTabs();
    updatePrimary();
    toast('New prompt ready', change + ' — press Render when it looks right');
  } else {
    updatePrimary();
  }
}

/* Primary click: write the prompt when there is text to work from, render otherwise. */
async function primaryAction() {
  const change = $('change-input').value.trim();
  if (change && isPhoto() && state.mode === 'image') return editPhotoNow(change);
  if (change) return promptOnly();
  return renderVideo();
}

/* Photos in one step: write the prompt for the change, then edit the photo with it. */
async function editPhotoNow(change) {
  const button = $('btn-render');
  setBusy(button, 'writing…');
  const variantId = await makePrompt(change);
  setBusy(button, null);
  if (!variantId) return updatePrimary();
  $('change-input').value = '';
  state.variantId = variantId;
  state.renderId = null;
  return renderVideo();
}

async function renderVideo() {
  const button = $('btn-render');
  try {
    const target = renderTarget();
    if (!target.variant) return toast('Pick a prompt first', '', 'err');
    setBusy(button, { image: 'editing…', animate: 'animating…' }[state.mode] || 'rendering…');
    state.rendering = true;
    renderPlayers();
    const job = await api(`/api/projects/${state.project.id}/render`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        variant_id: target.variant.id,
        from_render: target.fromRender,
        model: $('sel-model').value,
        image_model: $('sel-image-model').value,
        mode: state.mode,
        duration: Number($('sel-duration').value),
        resolution: $('sel-resolution').value,
        generate_audio: $('chk-audio').checked,
      }),
    });
    await track(job, async (fresh) => {
      setBusy(button, null);
      state.rendering = false;
      if (fresh.status === 'error') return renderPlayers();
      state.renderId = fresh.result.render.id;
      if (state.view === 'grid' && fresh.result.render.kind !== 'image') state.view = 'split';
      await selectProject(state.project.id);
      state.tab = 'renders';
      renderTabs();
      renderPlayers();
      const render = fresh.result.render;
      if (frameMoved(render)) toast('The frame moved', 'more changed than you asked: ' + keptNumber(100 - render.fidelity.kept) + '% of the frame', 'err');
      else toast(render.kind === 'image' ? 'Photo edited' : 'Render complete',
        [money(render.cost), kept(render) ? keptNumber(render.fidelity.kept) + '% of the frame unchanged' : null].filter(Boolean).join(' · '));
      renderSpent();
      updatePrimary();
    });
  } catch (error) {
    setBusy(button, null);
    state.rendering = false;
    renderPlayers();
    updatePrimary();
    toast('Failed', error.message, 'err');
  }
}

/* ------------------------------------------------------------ proof view */

/* Every edit as evidence: a list of what was asked, with how much of the frame it kept as a
   green/red bar, and beside it the original against the result - or against what changed -
   with the four numbers that matter. The default view for a photo. */
function renderProof() {
  const box = $('proofwrap');
  box.innerHTML = '';
  const project = state.project;
  const pairs = allRenders();
  const spent = pairs.reduce((total, { render }) => total + Number(render.cost || 0), 0);
  let pair = selectedRender() || pairs[0] || null;
  if (pair) state.renderId = pair.render.id;

  const list = el('div', { className: 'plist', role: 'list' });
  list.appendChild(el('div', { className: 'plist-head mono' }, [
    el('span', { textContent: `${pairs.length} result${pairs.length === 1 ? '' : 's'}` + (spent ? ` · $${spent.toFixed(2)}` : '') }),
    el('span', { textContent: 'kept' }),
  ]));
  pairs.forEach(({ variant, render }) => {
    const value = render.fidelity && render.fidelity.kept !== undefined ? Number(render.fidelity.kept) : null;
    const still = render.kind === 'image';
    const row = el('button', {
      className: 'prow' + (pair && pair.render.id === render.id ? ' on' : ''), type: 'button', role: 'listitem',
      ariaLabel: (variant.label || 'Original') + (value === null ? '' : ', ' + keptNumber(value) + '% of the frame unchanged')
        + (frameMoved(render) ? ', the frame moved' : ''),
    }, [
      el('img', { src: still ? render.url : (render.poster || ''), alt: '' }),
      el('div', { className: 'pbody' }, [
        el('b', { textContent: variant.label || 'Original' }),
        el('span', { className: 'pm mono' }, [
          [money(render.cost), render.seconds ? Math.round(render.seconds) + ' s' : null, still ? null : 'clip'].filter(Boolean).join(' · ') || '—',
          frameMoved(render) ? el('em', { className: 'pmoved', textContent: 'frame moved' }) : null,
        ]),
        value === null ? null : el('div', { className: 'kbar' }, el('i', { style: 'width:' + value + '%' })),
      ]),
      el('div', { className: 'ppct mono' }, value === null ? '—' : [keptNumber(value) + (value < 10 || value > 99 ? '' : '%'), el('small', { textContent: 'kept' })]),
    ]);
    row.onclick = () => { state.renderId = render.id; state.variantId = variant.id; renderProof(); updatePrimary(); };
    list.appendChild(row);
  });
  // A running batch: one row per change that has not landed yet.
  if (state.batch && state.batch.projectId === project.id) {
    const landed = new Set((project.variants || [])
      .filter((v) => !state.batch.before.has(v.id) && (v.renders || []).length)
      .map((v) => (v.label || '').toLowerCase()));
    state.batch.changes.filter((change) => !landed.has(change.toLowerCase())).forEach((change) => {
      const failed = state.batch.failed.has(change.toLowerCase());
      list.appendChild(el('div', { className: 'prow pending' + (failed ? ' failed' : '') }, [
        el('div', { className: 'pshim' }),
        el('div', { className: 'pbody' }, [el('b', { textContent: change }), el('span', { className: 'pm mono', textContent: failed ? 'failed' : 'editing…' })]),
        el('div', { className: 'ppct mono' }, '…'),
      ]));
    });
  }
  if (!pairs.length && !(state.batch && state.batch.projectId === project.id)) {
    if (project.analysis) {
      list.appendChild(el('p', { className: 'pane-empty', textContent: 'No edits yet. Type a change below, or use Batch… to try several at once.' }));
    } else {
      const read = el('button', { className: 'ui-btn primary', type: 'button' }, ['Read the photo', el('span', { className: 'ui-cost mono', textContent: 'a few cents' })]);
      read.onclick = () => analyseClip();
      list.appendChild(el('div', { className: 'pane-empty readfirst' }, [
        el('p', { textContent: 'First the photo is read: what is in it, the light, the camera. Every change is written from that.' }),
        read,
      ]));
    }
  }

  const detail = el('div', { className: 'pdetail' });
  if (pair) {
    const { variant, render } = pair;
    const value = render.fidelity && render.fidelity.kept !== undefined ? Number(render.fidelity.kept) : null;
    const still = render.kind === 'image';
    const showChanged = state.proofShow === 'changed';
    const right = el('div', { className: 'ppane' }, [
      still || !render.poster ? el('img', { src: render.url, alt: (variant.label || '') + ', the result' })
        : el('video', { src: render.url, poster: render.poster, muted: true, loop: true, autoplay: true, playsInline: true }),
      el('span', { className: 'ptag mono' + (showChanged ? ' red' : ' green'), textContent: showChanged ? 'what changed' : 'result' }),
    ]);
    const switcher = UI.segmented(el('div', { className: 'pswitch' }), [
      { value: 'result', label: 'Result' }, { value: 'changed', label: 'What changed' },
    ], showChanged ? 'changed' : 'result', (next) => { state.proofShow = next; renderProof(); });
    detail.append(
      el('div', { className: 'phead' }, [
        el('h3', { textContent: '“' + (variant.label || 'Original') + '”' }),
        el('span', { className: 'grow' }),
        switcher,
      ]),
      el('div', { className: 'ppair' }, [
        el('div', { className: 'ppane' }, [
          el('img', { src: project.source_url, alt: 'The original' }),
          el('span', { className: 'ptag mono', textContent: 'original' }),
        ]),
        right,
      ]),
      el('div', { className: 'pstats' }, [
        stat('kept', value === null ? '—' : keptNumber(value) + '%', 'g'),
        stat('changed', value === null ? '—' : keptNumber(100 - value) + '%', 'r'),
        stat('cost', money(render.cost) || '—'),
        stat('time', render.seconds ? Math.round(render.seconds) + ' s' : '—'),
      ]),
      // Spread, not `: null` - the DOM's own append() prints a null as the word "null".
      ...(frameMoved(render) ? [movedWarning(pair, value)] : []),
      ...(render.prompt ? [el('p', { className: 'pinstr mono' }, [
        el('span', { textContent: 'sent to ' + (render.model || 'the model').split('/').pop() + ': ' }),
        ...(render.prompt.includes(FRAME_END)
          ? [el('span', { textContent: render.prompt.slice(0, render.prompt.indexOf(FRAME_END) + FRAME_END.length) }),
             render.prompt.slice(render.prompt.indexOf(FRAME_END) + FRAME_END.length)]
          : [render.prompt]),
      ])] : []),
      el('div', { className: 'pactions' }, [
        actionButton('Compare', 'Split view against the original', () => { state.view = 'split'; renderPlayers(); }),
        actionButton('Diff', 'Frame-by-frame diff', () => { state.view = 'diff'; renderPlayers(); }),
        still ? actionButton('Animate', 'Turn this edit into a clip', () => { state.variantId = variant.id; setMode('animate'); renderVideo(); }) : null,
        actionButton('Share', 'Copy a before/after card', () => Present.card(pair, 'copy')),
        actionButton('Present', 'Full screen, one result at a time (P)', () => Present.open()),
      ]),
    );
    if (showChanged) showWhatChanged(pair, right.querySelector('img, video'));
  } else {
    detail.append(el('div', { className: 'ppair' }, [
      el('div', { className: 'ppane' }, [el('img', { src: project.source_url, alt: 'The original' }), el('span', { className: 'ptag mono', textContent: 'original' })]),
      el('div', { className: 'ppane empty' }, el('span', { textContent: 'the result lands here' })),
    ]));
  }
  box.append(list, detail);
}

/* Under the numbers of a result whose frame moved: what that means, where to look, and one
   more try with the same instruction - image models do not answer the same way twice. */
function movedWarning(pair, value) {
  const estimate = imageEstimate();
  const look = el('button', { className: 'ui-btn small', type: 'button', textContent: 'See what changed' });
  look.onclick = () => { state.proofShow = 'changed'; renderProof(); };
  const again = el('button', { className: 'ui-btn small', type: 'button' },
    ['Try again', el('span', { className: 'ui-cost mono', textContent: estimate ? '≈$' + estimate.toFixed(2) : '' })]);
  again.onclick = () => {
    $('change-input').value = '';
    state.variantId = pair.variant.id;
    setMode('image');
    renderVideo();
  };
  return el('div', { className: 'pwarn', role: 'status' }, [
    el('div', {}, [
      el('b', { textContent: 'The frame moved' }),
      el('p', { textContent: 'This was a small change, but ' + keptNumber(100 - value) + '% of the frame is different. '
        + 'The model most likely re-composed the shot instead of editing it.' }),
    ]),
    el('div', { className: 'pwarn-actions' }, [state.proofShow === 'changed' ? null : look, again]),
  ]);
}

function stat(label, value, tone = '') {
  return el('div', { className: 'pstat' }, [el('small', { className: 'mono', textContent: label }), el('b', { className: 'mono ' + tone, textContent: value })]);
}

function actionButton(label, title, onClick) {
  const button = el('button', { className: 'ui-btn small', textContent: label, title, type: 'button' });
  button.onclick = onClick;
  return button;
}

/* The red/green diff in place of the result. Cached diffs show at once; a missing one is
   computed locally (ffmpeg, free) and swapped in when it lands. */
async function showWhatChanged(pair, node) {
  const count = pair.render.kind === 'image' ? 1 : 8;
  const base = `/api/projects/${state.project.id}/framediff`;
  let data = null;
  try { data = await api(`${base}/${pair.render.id}?count=${count}`); } catch (error) { data = null; }
  if (!data) {
    try {
      const job = await api(base, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ render_id: pair.render.id, count }) });
      const done = await track(job);
      data = done && done.status === 'done' ? done.result : null;
    } catch (error) { data = null; }
  }
  if (!data || !data.rows.length || !node.isConnected) return;
  const ranked = data.rows.slice().sort((a, b) => (a.area || 0) - (b.area || 0));
  const row = ranked[Math.floor(ranked.length / 2)];
  const image = el('img', { src: row.b_marked, alt: 'What changed, marked in green' });
  node.replaceWith(image);
}

/* The rail lists state.projects; a project refreshed on its own must be refreshed there too. */
function keepInLibrary(project) {
  state.projects = state.projects.map((p) => (p.id === project.id ? project : p));
}

/* -------------------------------------------------------- start from a prompt */

const OPTION_COUNTS = [{ value: '1', label: '1' }, { value: '2', label: '2' }, { value: '4', label: '4' }];

/* One form, two places: the empty screen and the rail's "Describe a shot…" dialog. */
function wireStartForm(prefix) {
  const count = $(prefix + 'count');
  UI.segmented(count, OPTION_COUNTS, '4', (value) => { count.dataset.value = value; updateStartCost(prefix); });
  count.dataset.value = '4';
  $(prefix + 'prompt').oninput = () => updateStartCost(prefix);
  $(prefix + 'form').onsubmit = (event) => {
    event.preventDefault();
    startFromPrompt($(prefix + 'prompt').value, Number(count.dataset.value || 4), $(prefix + 'go'), prefix);
  };
  updateStartCost(prefix);
}

function updateStartCost(prefix) {
  const estimate = imageEstimate();
  const n = Number(($(prefix + 'count').dataset.value) || 4);
  $(prefix + 'cost').textContent = estimate ? '≈$' + (estimate * n).toFixed(2) : '';
  $(prefix + 'go').disabled = !$(prefix + 'prompt').value.trim();
}

async function startFromPrompt(prompt, count, button, prefix) {
  if (!prompt.trim()) return toast('Describe the shot first', '', 'err');
  if (!Keys.any() && !(state.config && state.config.server_key)) { toast('Add a key first', 'generating costs a few cents per option', 'err'); return openSettings(); }
  setBusy(button, 'starting…');
  try {
    const job = await api('/api/projects/from-prompt', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ prompt, count, image_model: $('sel-image-model').value }),
    });
    setBusy(button, null);
    if ($('start-dialog').open) $('start-dialog').close();
    $(prefix + 'prompt').value = '';
    updateStartCost(prefix);
    await followGeneration(job, count, job.project_id);
  } catch (error) {
    setBusy(button, null);
    toast('Could not start', error.message, 'err');
  }
}

/* The draft opens at once; options land in it one by one while the job runs. */
async function followGeneration(job, expected, projectId) {
  const already = state.project && state.project.id === projectId ? (state.project.candidates || []).length : 0;
  state.generating = { projectId, expected: already + expected };
  await refreshProjects(projectId);
  const refresh = async () => {
    if (!state.project || state.project.id !== projectId || !state.project.draft) return;
    state.project = await api('/api/projects/' + projectId);
    keepInLibrary(state.project);
    renderPick();
    renderLibrary();
  };
  await track(job, async (fresh) => {
    state.generating = null;
    if (state.project && state.project.id === projectId && state.project.draft) await refresh();
    if (fresh.status === 'error') return renderPick();
    const result = fresh.result;
    toast(`${result.made} option${result.made === 1 ? '' : 's'} ready`,
      [money(result.cost), result.failures.length ? result.failures.length + ' failed' : null].filter(Boolean).join(' · '),
      result.failures.length ? 'err' : 'ok');
    renderSpent();
  }, refresh);
}

function renderPick() {
  const box = $('pickwrap');
  box.innerHTML = '';
  const project = state.project;
  const candidates = project.candidates || [];
  const live = state.generating && state.generating.projectId === project.id;
  const spent = candidates.reduce((total, c) => total + Number(c.cost || 0), 0);
  if (!candidates.some((c) => c.id === state.pickId)) state.pickId = candidates.length ? candidates[0].id : null;

  const promptInput = el('input', { className: 'ui-input big', type: 'text', value: project.prompt || '', maxLength: 1000, ariaLabel: 'The description' });
  const countSeg = el('div', { title: 'how many more options' });
  countSeg.dataset.value = '2';
  UI.segmented(countSeg, OPTION_COUNTS, '2', (value) => { countSeg.dataset.value = value; paintMore(); });
  const more = el('button', { className: 'ui-btn', type: 'button' });
  const paintMore = () => {
    const estimate = imageEstimate();
    more.innerHTML = '';
    more.append('More options', el('span', { className: 'ui-cost mono', textContent: estimate ? '≈$' + (estimate * Number(countSeg.dataset.value)).toFixed(2) : '' }));
    more.disabled = !!live;
  };
  paintMore();
  more.onclick = async () => {
    setBusy(more, 'starting…');
    try {
      const job = await api(`/api/projects/${project.id}/regenerate`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt: promptInput.value, count: Number(countSeg.dataset.value), image_model: $('sel-image-model').value }),
      });
      await followGeneration(job, Number(countSeg.dataset.value), project.id);
    } catch (error) {
      setBusy(more, null);
      toast('Could not generate', error.message, 'err');
    }
  };

  const grid = el('div', { className: 'pickgrid' });
  candidates.forEach((candidate, index) => {
    const chosen = candidate.id === state.pickId;
    const use = el('button', { className: 'ui-btn ' + (chosen ? 'primary' : ''), type: 'button', textContent: 'Use as original' });
    use.onclick = (event) => { event.stopPropagation(); pickOriginal(candidate); };
    const tile = el('figure', {
      className: 'picktile' + (chosen ? ' on' : ''), tabIndex: 0, role: 'button',
      ariaLabel: 'Option ' + (index + 1) + (chosen ? ', selected' : ''),
    }, [
      el('img', { src: candidate.url, alt: 'Option ' + (index + 1) + ' for: ' + (candidate.prompt || project.prompt || '') }),
      el('span', { className: 'picknum mono', textContent: String(index + 1) }),
      chosen ? el('span', { className: 'pickchosen mono', textContent: 'selected' }) : null,
      el('figcaption', { className: 'mono' }, [money(candidate.cost), candidate.seconds ? Math.round(candidate.seconds) + ' s' : null].filter(Boolean).join(' · ') || ' '),
      el('div', { className: 'pickuse' }, use),
    ]);
    const select = () => { state.pickId = candidate.id; renderPick(); };
    tile.onclick = select;
    tile.onkeydown = (event) => { if (event.target === tile && (event.key === 'Enter' || event.key === ' ')) { event.preventDefault(); select(); } };
    grid.appendChild(tile);
  });
  if (live) {
    for (let i = candidates.length; i < state.generating.expected; i += 1) {
      grid.appendChild(el('figure', { className: 'picktile pending' }, [el('div', { className: 'vshimmer' }, el('span', { textContent: 'generating…' }))]));
    }
  }

  box.append(
    el('div', { className: 'pickprompt' }, [promptInput, countSeg, more]),
    el('div', { className: 'pickhead' }, [
      el('h2', { textContent: 'Pick your original' }),
      el('span', { className: 'mono dim', textContent: `${candidates.length} option${candidates.length === 1 ? '' : 's'}` + (spent ? ` · $${spent.toFixed(2)}` : '') + (live ? ' · generating…' : '') }),
    ]),
    candidates.length || live ? grid : el('p', { className: 'pane-empty', textContent: 'No options yet. Press More options to generate some.' }),
    el('p', { className: 'picknote' }, 'The one you pick becomes the original (BASE, 100% kept). After that it is the usual loop: one change at a time, with proof.'),
  );
}

async function pickOriginal(candidate) {
  try {
    const project = await api(`/api/projects/${state.project.id}/pick`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ candidate_id: candidate.id }),
    });
    state.pickId = null;
    document.querySelector('.app').classList.remove('focus');
    state.project = null;               // switching: the photo opens on its evidence view
    await refreshProjects(project.id);
    toast('Original chosen', 'read it next, then describe one change');
  } catch (error) {
    toast('Could not choose it', error.message, 'err');
  }
}

/* ------------------------------------------------------------ photo grid */

/* Every edit of the photo as a contact sheet: what it cost, how much of the frame it kept,
   and one click to compare it or turn it into a clip. */
function renderGrid() {
  const box = $('gridwrap');
  box.innerHTML = '';
  const pairs = allRenders();
  const edits = pairs.filter(({ render }) => render.kind === 'image');
  const spent = pairs.reduce((total, { render }) => total + Number(render.cost || 0), 0);
  box.appendChild(el('div', { className: 'gridhead' }, [
    el('span', { textContent: `${edits.length} edit${edits.length === 1 ? '' : 's'}`
      + (pairs.length > edits.length ? ` · ${pairs.length - edits.length} clip${pairs.length - edits.length === 1 ? '' : 's'}` : '')
      + (spent ? ` · $${spent.toFixed(2)} on this photo` : '') }),
    el('span', { className: 'grow' }),
    el('span', { textContent: edits.length ? 'pick the one that works, then animate it' : 'use Batch… to try several changes at once' }),
  ]));

  const grid = el('div', { className: 'vgrid' });
  const live = !!(state.batch && state.batch.projectId === state.project.id);
  if (!state.seenTiles) state.seenTiles = new Set();
  grid.appendChild(el('figure', { className: 'vtile source' }, [
    el('img', { src: state.project.source_url, alt: 'The original photo' }),
    el('figcaption', {}, [el('span', { className: 'vt', textContent: 'Original' }), el('span', { className: 'vs', textContent: 'photo' })]),
  ]));
  pairs.forEach(({ variant, render }) => {
    const still = render.kind === 'image';
    const compare = el('button', { className: 'ui-btn small mono', textContent: 'compare' });
    // A result that lands during a live batch fades in and counts its score up; the rest
    // are already known and just sit there.
    const fresh = live && !state.seenTiles.has(render.id);
    state.seenTiles.add(render.id);
    const score = render.fidelity && render.fidelity.kept !== undefined ? Number(render.fidelity.kept) : null;
    const scoreNode = el('b', { textContent: score === null ? '' : (fresh ? '0' : keptNumber(score)) });
    const share = el('button', { className: 'ui-btn small mono', textContent: 'share', title: 'Copy a before/after card' });
    const tile = el('figure', {
      className: 'vtile' + (state.renderId === render.id ? ' on' : '') + (fresh ? ' fresh' : ''),
      tabIndex: 0, role: 'button', ariaLabel: 'Compare “' + (variant.label || 'Original') + '” with the original',
    }, [
      el('img', { src: still ? render.url : (render.poster || ''), alt: (variant.label || 'Original') + (still ? ', edited photo' : ', rendered clip') }),
      still ? null : el('span', { className: 'play-badge', textContent: '▶ clip' }),
      frameMoved(render) ? el('span', { className: 'moved-badge mono', textContent: 'frame moved' }) : null,
      score === null ? null : el('span', {
        className: 'kept-badge', role: 'img', ariaLabel: keptNumber(score) + '% of the frame unchanged',
      }, [scoreNode, '% kept']),
      el('figcaption', {}, [
        el('span', { className: 'vt', textContent: variant.label || 'Original', title: variant.label || '' }),
        el('span', { className: 'vs', textContent: [render.model.split('/').pop(), money(render.cost)].filter(Boolean).join(' · ') }),
      ]),
      el('div', { className: 'vactions' }, [
        compare,
        still ? el('button', { className: 'ui-btn small mono accent', textContent: 'animate' }) : null,
        share,
      ]),
    ]);
    if (fresh && score !== null && typeof Present !== 'undefined') Present.countUp(scoreNode, score, 900, 250);
    share.onclick = (event) => { event.stopPropagation(); Present.card({ variant, render }, 'copy'); };
    const pick = () => {
      state.renderId = render.id;
      state.variantId = variant.id;
      state.view = 'split';
      renderPlayers();
      renderRenderList();
      updatePrimary();
    };
    tile.onclick = pick;
    tile.onkeydown = (event) => {
      if (event.target !== tile || (event.key !== 'Enter' && event.key !== ' ')) return;
      event.preventDefault();
      pick();
    };
    compare.onclick = (event) => { event.stopPropagation(); pick(); };
    const animate = tile.querySelector('.accent');
    if (animate) {
      animate.onclick = (event) => {
        event.stopPropagation();
        state.renderId = render.id;
        state.variantId = variant.id;
        setMode('animate');
        renderGrid();
        renderVideo();
      };
    }
    grid.appendChild(tile);
  });
  // Changes of the running batch that have not landed yet: a shimmering placeholder each.
  if (live) {
    // Landed = a variant this batch created that already has its photo. A prompt is saved
    // before its photo, and an older variant may share the label, so neither counts.
    const landed = new Set((state.project.variants || [])
      .filter((v) => !state.batch.before.has(v.id) && (v.renders || []).length)
      .map((v) => (v.label || '').toLowerCase()));
    state.batch.changes.filter((change) => !landed.has(change.toLowerCase())).forEach((change) => {
      const failed = state.batch.failed.has(change.toLowerCase());
      grid.appendChild(el('figure', { className: 'vtile pending' + (failed ? ' failed' : '') }, [
        el('div', { className: 'vshimmer' }, el('span', { textContent: failed ? 'failed' : 'editing…' })),
        el('figcaption', {}, [
          el('span', { className: 'vt', textContent: change }),
          el('span', { className: 'vs', textContent: failed ? 'see the queue for why' : 'reading the change, then repainting the photo' }),
        ]),
      ]));
    });
  }
  box.appendChild(grid);
}

/* ------------------------------------------------------------------ batch */

const batchChanges = () => [...new Set($('batch-input').value.split('\n').map((line) => line.trim()).filter(Boolean))];

function updateBatchEstimate() {
  if (!$('batch-dialog').open) return;
  const count = batchChanges().length;
  const limit = (state.config && state.config.max_batch) || 12;
  const estimate = imageEstimate();
  $('batch-estimate').textContent = `${count} change${count === 1 ? '' : 's'}`
    + (estimate && count ? ` · ≈$${(estimate * count).toFixed(2)} with ${$('sel-image-model').value.split('/').pop()}` : '')
    + (count > limit ? ` — at most ${limit} at a time` : '');
  $('batch-run').disabled = !count || count > limit;
}

function openBatch() {
  if (!state.project || !state.project.analysis) return toast('Read the photo first', '', 'err');
  const area = $('batch-input');
  if (!area.value.trim()) area.value = suggestions().join('\n');
  $('batch-dialog').showModal();
  updateBatchEstimate();
  area.focus();
}

async function runBatch() {
  const changes = batchChanges();
  $('batch-dialog').close();
  const button = $('btn-batch');
  setBusy(button, 'editing ' + changes.length + '…');
  // The grid fills in while the batch runs: one placeholder per change, replaced by the
  // edited photo the moment it lands.
  state.batch = {
    projectId: state.project.id, changes, failed: new Set(),
    before: new Set((state.project.variants || []).map((v) => v.id)),
  };
  if (!state.seenTiles) state.seenTiles = new Set();
  (state.project.variants || []).forEach((v) => (v.renders || []).forEach((r) => state.seenTiles.add(r.id)));
  if (state.view !== 'proof' && state.view !== 'grid') state.view = 'proof';
  renderPlayers();
  const refresh = async (fresh) => {
    if (!state.batch || !state.project || state.project.id !== state.batch.projectId) return;
    (fresh.log || []).forEach((line) => {
      const failed = /^failed: (.*?) - /.exec(line.message || '');
      if (failed) state.batch.failed.add(failed[1].toLowerCase());
    });
    const project = await api('/api/projects/' + state.batch.projectId);
    if (!state.project || state.project.id !== project.id) return;
    state.project = project;
    keepInLibrary(project);
    if (state.view === 'grid') renderGrid();
    if (state.view === 'proof') renderProof();
    renderLibrary();
  };
  try {
    const job = await api(`/api/projects/${state.project.id}/batch`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ changes, image_model: $('sel-image-model').value, duration: Number($('sel-duration').value) }),
    });
    await track(job, async (fresh) => {
      setBusy(button, null);
      if (fresh.status === 'error') { state.batch = null; renderPlayers(); return; }
      await refresh(fresh);
      state.batch = null;
      const result = fresh.result;
      $('batch-input').value = '';
      await selectProject(state.project.id);
      state.tab = 'prompts';
      renderTabs();
      toast(`${result.results.length} variant${result.results.length === 1 ? '' : 's'} ready`,
        [money(result.cost), result.failures.length ? result.failures.length + ' failed' : null].filter(Boolean).join(' · '),
        result.failures.length ? 'err' : 'ok');
      renderSpent();
    }, refresh);
  } catch (error) {
    state.batch = null;
    setBusy(button, null);
    renderPlayers();
    toast('Batch failed', error.message, 'err');
  }
}

/* ----------------------------------------------------------------- events */

function wireEvents() {
  const dropzone = $('dropzone');
  const input = $('file-input');
  input.onchange = () => input.files[0] && upload(input.files[0]);
  $('btn-add').onclick = () => input.click();
  const applyRail = (collapsed) => {
    document.querySelector('.app').classList.toggle('narrow', collapsed);
    $('btn-rail').textContent = collapsed ? '›' : '‹';
    $('btn-rail').title = collapsed ? 'Expand the rail' : 'Collapse the rail';
  };
  applyRail(localStorage.getItem('railCollapsed') === '1');
  $('btn-rail').onclick = () => {
    const collapsed = !document.querySelector('.app').classList.contains('narrow');
    localStorage.setItem('railCollapsed', collapsed ? '1' : '0');
    applyRail(collapsed);
  };
  ['dragenter', 'dragover'].forEach((name) => dropzone.addEventListener(name, (event) => {
    event.preventDefault(); dropzone.classList.add('hot');
  }));
  ['dragleave', 'drop'].forEach((name) => dropzone.addEventListener(name, (event) => {
    event.preventDefault(); dropzone.classList.remove('hot');
  }));
  dropzone.addEventListener('drop', (event) => {
    const file = event.dataTransfer.files[0];
    if (file) upload(file);
  });
  // The whole stage takes a dropped file too - "drop it anywhere here" should be true.
  const stage = document.querySelector('.stage');
  const carriesFiles = (event) => event.dataTransfer && [...event.dataTransfer.types].includes('Files');
  ['dragenter', 'dragover'].forEach((name) => stage.addEventListener(name, (event) => {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    stage.classList.add('dropping');
  }));
  stage.addEventListener('dragleave', (event) => {
    if (!stage.contains(event.relatedTarget)) stage.classList.remove('dropping');
  });
  stage.addEventListener('drop', (event) => {
    stage.classList.remove('dropping');
    if (!carriesFiles(event) || !event.dataTransfer.files.length) return;
    event.preventDefault();
    upload(event.dataTransfer.files[0]);
  });

  syncViewSegment();
  syncModeSegment();
  $('sel-image-model').onchange = () => { updateCost(); updateBatchEstimate(); };
  $('btn-batch').onclick = openBatch;
  wireStartForm('start-');
  wireStartForm('dlg-');
  $('btn-describe').onclick = () => { $('start-dialog').showModal(); $('dlg-prompt').focus(); updateStartCost('dlg-'); };
  $('batch-input').oninput = updateBatchEstimate;
  $('batch-run').onclick = runBatch;
  document.querySelectorAll('#rtabs button').forEach((button) => {
    button.onclick = () => { state.tab = button.dataset.tab; renderTabs(); };
  });

  $('btn-swap').onclick = () => { state.swapped = !state.swapped; renderPlayers(); };
  $('btn-loop').onclick = () => { state.loop = !state.loop; renderPlayers(); };
  $('lock').onclick = () => { state.locked = !state.locked; renderPlayers(); };
  $('btn-sound').onclick = () => {
    state.sound = state.sound === 'off' ? 'a' : (state.sound === 'a' ? 'b' : 'off');
    renderPlayers();
  };
  $('btn-play').onclick = togglePlay;
  $('btn-analyze').onclick = analyseClip;
  $('btn-render').onclick = primaryAction;
  $('change-input').oninput = updatePrimary;
  $('change-input').onkeydown = (event) => {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    primaryAction();
  };
  $('sel-variant').onchange = (event) => { state.variantId = event.target.value; updatePrimary(); };
  $('sel-model').onchange = syncModelCapabilities;
  $('sel-duration').onchange = updateCost;
  $('sel-resolution').onchange = updateCost;
  $('chk-audio').onchange = updateCost;
  $('btn-diff-run').onclick = runDiff;
  $('sel-diff-count').onchange = () => { state.diff = null; renderDiff(selectedRender()); };
  $('diff-threshold').oninput = () => {
    $('diff-threshold-label').textContent = diffThreshold() + '%';
    applyDiffFilter();
  };
  $('btn-options').onclick = () => {
    const hidden = $('options').classList.toggle('hidden');
    $('btn-options').textContent = hidden ? 'Advanced options' : 'Hide options';
  };
  $('btn-settings').onclick = openSettings;
  $('btn-gate').onclick = openSettings;
  $('btn-json').onclick = () => {
    if (!state.project || !state.project.analysis) return toast('Nothing to show yet', '', 'err');
    $('json-body').textContent = JSON.stringify(state.project.analysis, null, 2);
    $('json-dialog').showModal();
  };

  $('track').onclick = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    seekFraction((event.clientX - box.left) / box.width);
  };
  master().addEventListener('timeupdate', tick);
  master().addEventListener('play', () => $('btn-play').classList.add('playing'));
  master().addEventListener('pause', () => $('btn-play').classList.remove('playing'));

  // Wipe: the handle goes edge to edge, so either clip can be seen whole, and the
  // drag starts anywhere on the frame - at 0% or 100% there is no handle left to grab.
  const handle = $('wipe-handle');
  window.setWipePercent = (percent) => {
    const clamped = Math.min(100, Math.max(0, percent));
    $('viewer').style.setProperty('--wipe', clamped + '%');
    handle.style.left = clamped + '%';
  };
  const wipeFrom = (clientX) => {
    const box = $('viewer').getBoundingClientRect();
    window.setWipePercent(((clientX - box.left) / box.width) * 100);
  };
  $('viewer').addEventListener('pointerdown', (event) => {
    if (state.view !== 'wipe') return;
    if (event.target.tagName === 'VIDEO' && event.target.controls) return;   // let native controls work
    event.preventDefault();
    wipeFrom(event.clientX);
    const move = (moved) => wipeFrom(moved.clientX);
    const up = () => {
      document.removeEventListener('pointermove', move);
      document.removeEventListener('pointerup', up);
    };
    document.addEventListener('pointermove', move);
    document.addEventListener('pointerup', up);
  });

  document.addEventListener('keydown', (event) => {
    if (event.target.tagName === 'INPUT' || event.target.tagName === 'TEXTAREA') return;
    if (event.code === 'Space') { event.preventDefault(); togglePlay(); }
  });
}

boot().catch((error) => toast('Startup failed', error.message, 'err'));
