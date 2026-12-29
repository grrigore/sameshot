/* Small component layer.

   The app only needs a handful of controls, but they were native elements styled ad
   hoc, which is why a `<select>` looked like macOS and everything else looked like the
   app. These build the same set from plain divs so one stylesheet governs all of them.

   The select is deliberately a drop-in for `<select>`: it exposes `.value`, accepts
   `.onchange`, and takes its options through `setOptions()`, so calling code does not
   care which one it is holding. */
const UI = (() => {
  const el = (tag, props = {}, children = []) => {
    const node = Object.assign(document.createElement(tag), props);
    (Array.isArray(children) ? children : [children]).forEach((child) => {
      if (child === null || child === undefined) return;
      node.appendChild(typeof child === 'string' ? document.createTextNode(child) : child);
    });
    return node;
  };

  let openMenu = null;
  const closeMenu = () => {
    if (!openMenu) return;
    openMenu.classList.remove('open');
    const trigger = openMenu.querySelector('.ui-select-trigger');
    if (trigger) trigger.setAttribute('aria-expanded', 'false');
    openMenu = null;
  };
  document.addEventListener('click', closeMenu);
  document.addEventListener('keydown', (event) => { if (event.key === 'Escape') closeMenu(); });

  /* ---------------------------------------------------------------- select */
  function upgradeSelect(host) {
    if (host.dataset.ready) return host;
    host.dataset.ready = '1';
    host.classList.add('ui-select');

    const label = el('span', { className: 'ui-select-label' });
    const trigger = el('button', { className: 'ui-select-trigger', type: 'button' }, [
      label, el('span', { className: 'ui-caret' }),
    ]);
    trigger.setAttribute('aria-haspopup', 'listbox');
    trigger.setAttribute('aria-expanded', 'false');
    if (host.title) trigger.setAttribute('aria-label', host.title);
    const menu = el('div', { className: 'ui-menu', role: 'listbox' });
    host.append(trigger, menu);

    let options = [];
    let current = '';

    const paint = () => {
      const match = options.find((option) => String(option.value) === String(current));
      label.textContent = match ? match.label : (host.dataset.placeholder || '—');
      host.classList.toggle('empty', !match);
      [...menu.children].forEach((item) => {
        item.classList.toggle('on', item.dataset.value === String(current));
        item.setAttribute('aria-selected', String(item.dataset.value === String(current)));
      });
    };

    const select = (value, notify = true) => {
      current = String(value);
      paint();
      if (notify && typeof host.onchange === 'function') host.onchange({ target: host });
    };

    trigger.onclick = (event) => {
      event.stopPropagation();
      const wasOpen = host.classList.contains('open');
      closeMenu();
      if (wasOpen || host.hasAttribute('disabled')) return;
      host.classList.add('open');
      trigger.setAttribute('aria-expanded', 'true');
      openMenu = host;
      const active = menu.querySelector('.on') || menu.querySelector('.ui-item');
      if (active) { active.scrollIntoView({ block: 'nearest' }); active.focus(); }
    };

    host.setOptions = (list, value) => {
      options = list.map((option) => ({
        value: String(option.value),
        label: option.label,
        disabled: !!option.disabled,
        hint: option.hint || '',
      }));
      menu.innerHTML = '';
      options.forEach((option) => {
        const item = el('button', {
          className: 'ui-item' + (option.disabled ? ' disabled' : ''),
          type: 'button', role: 'option',
        }, [
          el('span', { textContent: option.label }),
          option.hint ? el('span', { className: 'ui-hint', textContent: option.hint }) : null,
        ]);
        item.dataset.value = option.value;
        // Arrow keys move through the list; Escape (handled globally) closes it.
        item.onkeydown = (event) => {
          if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
          event.preventDefault();
          const next = event.key === 'ArrowDown' ? item.nextElementSibling : item.previousElementSibling;
          if (next) next.focus();
        };
        item.onclick = (event) => {
          event.stopPropagation();
          if (option.disabled) return;
          closeMenu();
          if (String(option.value) !== String(current)) select(option.value);
        };
        menu.appendChild(item);
      });
      const keep = options.some((option) => option.value === String(value !== undefined ? value : current));
      select(keep ? (value !== undefined ? value : current) : (options[0] ? options[0].value : ''), false);
    };

    Object.defineProperty(host, 'value', {
      get: () => current,
      set: (value) => select(value, false),
      configurable: true,
    });
    Object.defineProperty(host, 'optionValues', {
      get: () => options.map((option) => option.value),
      configurable: true,
    });
    host.setDisabled = (state) => {
      host.toggleAttribute('disabled', !!state);
      trigger.disabled = !!state;
    };
    return host;
  }

  /* ---------------------------------------------------------------- button */
  function button({ label, variant = 'ghost', onClick, title = '', cost = '', badge = '' }) {
    const node = el('button', { className: 'ui-btn ' + variant, type: 'button', title }, [
      badge ? el('span', { className: 'ui-badge', textContent: badge }) : null,
      el('span', { textContent: label }),
      cost ? el('span', { className: 'ui-cost mono', textContent: cost }) : null,
    ]);
    if (onClick) node.onclick = onClick;
    return node;
  }

  /* ------------------------------------------------------------- segmented */
  function segmented(host, items, value, onChange) {
    host.classList.add('ui-seg');
    host.innerHTML = '';
    items.forEach((item) => {
      const node = el('button', {
        className: 'ui-seg-btn' + (item.value === value ? ' on' : ''),
        type: 'button',
        title: item.title || '',
      }, item.label);
      node.dataset.value = item.value;
      node.disabled = !!item.disabled;
      node.setAttribute('aria-pressed', String(item.value === value));
      node.onclick = () => {
        [...host.children].forEach((other) => {
          other.classList.toggle('on', other === node);
          other.setAttribute('aria-pressed', String(other === node));
        });
        onChange(item.value);
      };
      host.appendChild(node);
    });
    host.setValue = (next) => {
      [...host.children].forEach((child) => {
        child.classList.toggle('on', child.dataset.value === next);
        child.setAttribute('aria-pressed', String(child.dataset.value === next));
      });
    };
    host.setDisabled = (val, state) => {
      const child = [...host.children].find((c) => c.dataset.value === val);
      if (child) child.disabled = !!state;
    };
    return host;
  }

  return { el, select: upgradeSelect, button, segmented, closeMenu };
})();
