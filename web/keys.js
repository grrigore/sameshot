/* The visitor's own API keys, kept in their browser.

   In a hosted deployment there is no shared key: whoever opens the site brings their
   own credit. The key lives in this browser only, is attached to each request as a
   header, and is used by the backend for that call alone - never written to disk
   there, never logged, never sent anywhere else.

   "Remember on this device" chooses localStorage (survives a restart) over
   sessionStorage (gone when the tab closes), which is the honest trade between
   convenience and leaving a credential lying around on a shared machine. */
const Keys = (() => {
  const STORE = 'sameshot.keys';
  // Keys saved before the project was renamed move over once, so nobody pastes theirs again.
  [localStorage, sessionStorage].forEach((storage) => {
    try {
      const legacy = storage.getItem('vidprompt.keys');
      if (legacy && !storage.getItem(STORE)) storage.setItem(STORE, legacy);
      if (legacy) storage.removeItem('vidprompt.keys');
    } catch (e) { /* storage blocked: nothing to move */ }
  });
  const PROVIDERS = [
    {
      name: 'OPENROUTER_API_KEY',
      header: 'x-openrouter-key',
      label: 'OpenRouter',
      hint: 'sk-or-v1-…',
      used_for: 'every step, and every model — Veo, Sora, Kling, Runway',
      link: 'https://openrouter.ai/settings/keys',
    },
    {
      name: 'GOOGLE_API_KEY',
      header: 'x-google-key',
      label: 'Google AI Studio',
      hint: 'AIza…',
      used_for: 'the whole pipeline on Gemini and Veo directly, on your Google quota',
      link: 'https://aistudio.google.com/apikey',
    },
  ];

  /* Either key on its own runs the app; Google covers Gemini and Veo, OpenRouter
     covers those plus every other model in the picker. */
  const any = () => PROVIDERS.some((provider) => get(provider.name));

  const read = (storage) => {
    try { return JSON.parse(storage.getItem(STORE) || '{}'); } catch (e) { return {}; }
  };
  const all = () => ({ ...read(localStorage), ...read(sessionStorage) });

  const get = (name) => (all()[name] || '').trim();

  const set = (name, value, remember) => {
    const target = remember ? localStorage : sessionStorage;
    const other = remember ? sessionStorage : localStorage;
    const kept = read(target);
    kept[name] = value.trim();
    target.setItem(STORE, JSON.stringify(kept));
    const dropped = read(other);
    if (dropped[name]) { delete dropped[name]; other.setItem(STORE, JSON.stringify(dropped)); }
  };

  const forget = (name) => {
    [localStorage, sessionStorage].forEach((storage) => {
      const kept = read(storage);
      if (kept[name]) { delete kept[name]; storage.setItem(STORE, JSON.stringify(kept)); }
    });
  };

  const where = (name) => {
    if ((read(localStorage)[name] || '').trim()) return 'this device';
    if ((read(sessionStorage)[name] || '').trim()) return 'this tab';
    return '';
  };

  /* Enough to recognise a key, never enough to use it - the same shape the UI shows. */
  const mask = (value) => (!value ? ''
    : value.length <= 12 ? value.slice(0, 2) + '…' : value.slice(0, 7) + '…' + value.slice(-4));

  /* Headers for a request: only keys this browser actually holds. */
  const headers = () => {
    const out = {};
    PROVIDERS.forEach((provider) => {
      const value = get(provider.name);
      if (value) out[provider.header] = value;
    });
    return out;
  };

  return { PROVIDERS, get, set, forget, where, mask, headers, any };
})();
