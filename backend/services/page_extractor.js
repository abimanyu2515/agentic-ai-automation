// Reads the controls, headings, messages, and step related text of one page (spec 0025).
// Runs in the page through page_extractor.py. Returns { items, nodes, selectorsFor }:
// `items` is plain data for ranking, and `nodes` stays in the page, so a selector can
// be checked against the very element it was built for. The other values it returns are
// its own rules, which message_watcher.js shares. With maxCandidates 0 it reads nothing.
({ maxCandidates, focusWords }) => {
  const ROLES = [
    'button', 'link', 'checkbox', 'radio', 'tab', 'menuitem', 'menuitemcheckbox', 'menuitemradio', 'option',
    'switch', 'combobox', 'listbox', 'textbox', 'searchbox', 'spinbutton', 'slider', 'treeitem', 'alert', 'status',
  ];
  const CONTROLS = [
    'a', 'button', 'input:not([type="hidden"])', 'select', 'textarea', 'summary', 'output',
    'label:has(input[type="checkbox"])', 'label:has(input[type="radio"])', 'label[for]',
    '[contenteditable=""]', '[contenteditable="true"]', '[contenteditable="plaintext-only"]',
    '[aria-live="polite"]', '[aria-live="assertive"]', '[data-testid]', '[data-test]', '[data-qa]',
    'h1', 'h2', 'h3', ...ROLES.map((role) => `[role="${role}"]`),
  ].join(',');
  // Messages often have no role, only a class such as `alert-success` or `field-error`.
  const MESSAGES = ['alert', 'error', 'invalid', 'warning', 'success', 'toast', 'notification', 'feedback']
    .map((word) => `[class*="${word}" i]`).join(',');
  const TEXT = 'h4, h5, h6, p, span, div, li, td, th, dt, dd, strong, em, b, caption, legend, label, small';
  const TAG_ROLES = {
    a: 'link', button: 'button', select: 'combobox', textarea: 'textbox', summary: 'button', output: 'status',
    h1: 'heading', h2: 'heading', h3: 'heading', label: 'label',
  };
  const INPUT_ROLES = {
    button: 'button', submit: 'button', reset: 'button', image: 'button', checkbox: 'checkbox', radio: 'radio',
    range: 'slider', number: 'spinbutton', search: 'searchbox',
  };

  const clean = (text, max) => (text || '').replace(/\s+/g, ' ').trim().slice(0, max);
  const visible = (el) => {
    const rect = el.getBoundingClientRect();
    if (!rect.width || !rect.height) return false;
    const style = getComputedStyle(el);
    return style.visibility !== 'hidden' && style.display !== 'none';
  };
  const ownText = (el) => Array.from(el.childNodes).some((node) => node.nodeType === 3 && node.data.trim());
  const isChoice = (input) => Boolean(input) && (input.type === 'checkbox' || input.type === 'radio');
  const choiceOf = (label) => {
    const input = label.control || label.querySelector('input[type="checkbox"], input[type="radio"]');
    return isChoice(input) ? input : null;
  };
  const words = (text) => (text || '').toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
  const focus = new Set(focusWords);

  // ---------------------------------------------------------------- collect
  const found = new Map();
  for (const el of document.querySelectorAll(CONTROLS)) {
    if (found.size >= maxCandidates) break;
    // A label is a control only for a checkbox or radio, because styled forms hide the input.
    if (el.tagName === 'LABEL' && !choiceOf(el) && !el.matches('[data-testid],[data-test],[data-qa]')) continue;
    if (visible(el)) found.set(el, 'control');
  }
  const insideFound = (el) => {
    for (let node = el; node; node = node.parentElement) {
      if (found.has(node) && node.matches('a, button, label, h1, h2, h3, option, [role]')) return true;
    }
    return false;
  };
  for (const el of document.querySelectorAll(MESSAGES)) {
    if (found.size >= maxCandidates) break;
    if (found.has(el) || !visible(el) || !ownText(el) || insideFound(el)) continue;
    if (clean(el.textContent, 301).length <= 300) found.set(el, 'message');
  }
  // Plain text is listed only when the step talks about it, so a step can check it.
  if (focus.size) {
    for (const el of document.querySelectorAll(TEXT)) {
      if (found.size >= maxCandidates) break;
      if (found.has(el) || !ownText(el)) continue;
      const text = clean(el.textContent, 201);
      if (text.length > 200 || !words(text).some((word) => focus.has(word) || focus.has(word.replace(/s$/, '')))) continue;
      if (visible(el) && !insideFound(el)) found.set(el, 'text');
    }
  }
  const nodes = Array.from(found.keys())
    .sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));

  // ---------------------------------------------------------------- describe
  const labelOf = (el) => {
    const ids = el.getAttribute('aria-labelledby');
    if (ids) {
      const text = ids.split(/\s+/).map((id) => document.getElementById(id)?.textContent || '').join(' ');
      if (text.trim()) return clean(text, 120);
    }
    let label = el.labels && el.labels[0];
    // Many forms put a label beside its field without linking the two.
    for (let node = el.parentElement, depth = 0; !label && node && depth < 3; node = node.parentElement, depth += 1) {
      if (node.querySelectorAll('input:not([type="hidden"]), select, textarea').length > 1 && !isChoice(el)) break;
      label = Array.from(node.querySelectorAll('label')).find((candidate) => !candidate.htmlFor && !choiceOf(candidate));
    }
    if (!label) return '';
    // A wrapping label's text would include its field's options or typed text.
    const copy = label.cloneNode(true);
    copy.querySelectorAll('select, textarea, script, style').forEach((node) => node.remove());
    return clean(copy.textContent, 120);
  };
  const headings = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,h6,legend,[role="heading"]'));
  let nextHeading = 0;
  // What surrounds an element whose own name does not tell it apart, such as one of many "Add to cart" links.
  const surroundings = (el, own) => {
    for (let node = el.parentElement, depth = 0; node && node !== document.body && depth < 6; node = node.parentElement, depth += 1) {
      const text = clean(node.textContent, 400);
      if (text.length > own.length + 3 && text.replaceAll(own, '').trim().length > 2) return text.slice(0, 100);
    }
    return '';
  };
  const items = nodes.map((el, index) => {
    while (
      nextHeading < headings.length
      && (headings[nextHeading] === el
        || headings[nextHeading].compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)
    ) nextHeading += 1;
    const heading = nextHeading ? clean(headings[nextHeading - 1].textContent, 80) : '';
    const tag = el.tagName.toLowerCase();
    const type = tag === 'input' ? el.type : '';
    const kind = found.get(el);
    const pressable = tag === 'input' && ['button', 'submit', 'reset'].includes(type);
    const field = ['input', 'select', 'textarea'].includes(tag) && !pressable;
    const editable = el.isContentEditable && !field;
    const label = field || editable ? labelOf(el) : '';
    // The typed value of a field is never read. A button input's value is its caption.
    const text = pressable ? clean(el.value, 80)
      : field || editable ? '' : clean(el.textContent, kind === 'control' ? 80 : 200);
    const role = el.getAttribute('role')
      || (kind !== 'control' ? kind : tag === 'input' ? INPUT_ROLES[type] || 'textbox' : TAG_ROLES[tag])
      || (editable ? 'textbox' : el.hasAttribute('aria-live') ? 'status' : tag);
    const image = el.querySelector && el.querySelector('img[alt]');
    const item = {
      index, role, text, label,
      name: clean(el.getAttribute('aria-label') || label || text || el.getAttribute('title') || el.getAttribute('alt')
        || (image && image.getAttribute('alt')) || el.id || el.getAttribute('name')
        || (tag === 'a' && el.getAttribute('href')) || '', 120),
      placeholder: clean(el.getAttribute('placeholder'), 120),
      type: type || (tag === 'button' && el.form ? el.type : ''),
      attribute: clean([el.getAttribute('name'), el.id].filter(Boolean).join(' '), 120),
      heading,
      options: [],
      rules: {},
      field: field || editable,
      in_form: Boolean(el.closest('form')),
      in_dialog: Boolean(el.closest('dialog[open], [role="dialog"], [role="alertdialog"], [aria-modal="true"]')),
      in_navigation: Boolean(el.closest('nav, footer, [role="navigation"], [role="contentinfo"]')),
    };
    if (tag === 'select') {
      item.options = Array.from(el.options).slice(0, 50).map((option) => clean(option.label || option.text, 80)).filter(Boolean);
    }
    if (field) {
      if (el.required || el.getAttribute('aria-required') === 'true') item.rules.required = true;
      for (const rule of ['minlength', 'maxlength', 'min', 'max', 'pattern']) {
        if (el.hasAttribute(rule)) item.rules[rule] = el.getAttribute(rule).slice(0, 120);
      }
    }
    return item;
  });

  const seen = new Map();
  const identity = (item) => `${item.role}|${item.name}`;
  items.forEach((item) => seen.set(identity(item), (seen.get(identity(item)) || 0) + 1));
  items.forEach((item) => {
    item.near = seen.get(identity(item)) > 1 ? surroundings(nodes[item.index], item.text || item.name) : '';
  });

  // ---------------------------------------------------------------- selectors
  const quote = (value) => `"${value.replace(/\\/g, '\\\\').replace(/"/g, '\\"').replace(/\n/g, '\\a ')}"`;
  const only = (selector, el, scope) => {
    try {
      const matches = (scope || document).querySelectorAll(selector);
      return matches.length === 1 && matches[0] === el;
    } catch (e) {
      return false;
    }
  };
  const attribute = (name, value) => `[${name}=${quote(value)}]`;
  const idSelector = (id) => (/^[A-Za-z_][\w-]*$/.test(id) ? `#${id}` : attribute('id', id));
  const TEST_IDS = ['data-testid', 'data-test', 'data-qa'];

  // Selectors that name the element itself, best first. Each is plain CSS.
  const plain = (el) => {
    const tag = el.tagName.toLowerCase();
    const list = [];
    const add = (name, prefix = tag) => {
      const value = el.getAttribute(name);
      if (value && value.length <= 200) list.push(prefix + attribute(name, value));
    };
    TEST_IDS.forEach((name) => add(name, ''));
    if (el.id) list.push(tag === 'label' ? `label${idSelector(el.id)}` : idSelector(el.id));
    if (tag === 'label') {
      const input = choiceOf(el);
      if (input && el.htmlFor) list.push(`label${attribute('for', el.htmlFor)}`);
      if (input && el.contains(input)) {
        if (input.id) list.push(`label:has(${idSelector(input.id)})`);
        if (input.name && input.getAttribute('value')) {
          list.push(`label:has(input${attribute('name', input.name)}${attribute('value', input.getAttribute('value'))})`);
        }
      }
    }
    const name = el.getAttribute('name');
    if (name) {
      const value = isChoice(el) && el.getAttribute('value');
      list.push(tag + attribute('name', name) + (value ? attribute('value', value) : ''));
    }
    add('aria-label');
    add('placeholder');
    add('href');
    return list;
  };
  const caption = (el) => {
    const tag = el.tagName.toLowerCase();
    if (tag === 'input') {
      return ['button', 'submit', 'reset'].includes(el.type) && el.getAttribute('value')
        ? `input${attribute('value', el.getAttribute('value'))}` : null;
    }
    if (tag === 'select' || tag === 'textarea' || el.isContentEditable) return null;
    const text = clean(el.textContent, 201);
    return text && text.length <= 200 ? `${tag}:text-is(${quote(text)})` : null;
  };
  // The text selector is Playwright's own, so the caller counts it, not this page.
  const containerOf = (el) => {
    for (let node = el.parentElement; node && node !== document.body; node = node.parentElement) {
      const selector = plain(node).find((candidate) => only(candidate, node));
      if (selector) return { node, selector };
      const tag = node.tagName.toLowerCase();
      const role = node.getAttribute('role');
      if (role && only(attribute('role', role), node)) return { node, selector: attribute('role', role) };
      if (['form', 'main', 'nav', 'header', 'footer', 'aside', 'dialog', 'table'].includes(tag) && only(tag, node)) {
        return { node, selector: tag };
      }
    }
    return { node: document.body, selector: 'body' };
  };
  const position = (el, container) => {
    const path = [];
    for (let node = el; node !== container.node; node = node.parentElement) {
      if (!node) return null;
      const tag = CSS.escape(node.tagName.toLowerCase());
      const same = Array.from(node.parentElement ? node.parentElement.children : []).filter((c) => c.tagName === node.tagName);
      path.unshift(same.length > 1 ? `${tag}:nth-of-type(${same.indexOf(node) + 1})` : tag);
    }
    return `${container.selector} > ${path.join(' > ')}`;
  };
  // Possible selectors for each element, best first. The caller keeps the first that matches only it.
  const selectorsOf = (el) => {
    const own = plain(el);
    const list = own.filter((selector) => only(selector, el)).map((selector) => ({ selector, fragile: false }));
    const text = caption(el);
    if (text) list.push({ selector: text, fragile: false });
    const container = containerOf(el);
    if (container.selector !== 'body') {
      for (const selector of own) {
        if (only(`${container.selector} ${selector}`, el)) {
          list.push({ selector: `${container.selector} ${selector}`, fragile: false });
          break;
        }
      }
      if (text) list.push({ selector: `${container.selector} ${text}`, fragile: false });
    }
    const path = position(el, container);
    if (path) list.push({ selector: path, fragile: true });
    return list;
  };
  const selectorsFor = (indices) => indices.map((index) => selectorsOf(nodes[index]));

  return { items, nodes, selectorsFor, selectorsOf, visible, clean, ownText, MESSAGES, TEXT };
}
