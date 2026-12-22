// Reads the controls, headings, messages, and step related text of one page (spec 0025).
// Runs in one frame through page_extractor.py, which calls it once per same origin frame.
// Open shadow roots are read too, in page order. Returns { items, nodes, selectorsFor }:
// `items` is plain data for ranking, and `nodes` stays in the page, so a selector can
// be checked against the very element it was built for. The other values it returns are
// its own rules, which message_watcher.js shares. With maxCandidates 0 it reads nothing.
({ maxCandidates, focusWords, typedSelectors = [] }) => {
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

  // ---------------------------------------------------------------- shadow DOM
  // Playwright's CSS reaches into open shadow roots, so a selector is unique only when
  // it is unique across all of them. Closed roots can't be read, by the page or by us.
  const parentOf = (node) => node.parentElement || (node.parentNode instanceof ShadowRoot ? node.parentNode.host : null);
  const closest = (el, selector) => {
    for (let node = el; node; node = node.getRootNode().host || null) {
      const match = node.closest(selector);
      if (match) return match;
    }
    return null;
  };
  // Every element in page order, with a shadow root's elements right after their host.
  const walk = (visit) => {
    const roots = [document];
    const go = (root) => {
      for (const el of root.querySelectorAll('*')) {
        visit(el);
        if (el.shadowRoot) {
          roots.push(el.shadowRoot);
          go(el.shadowRoot);
        }
      }
    };
    go(document);
    return roots;
  };
  let shadowRoots = null;
  const roots = () => shadowRoots || walk(() => {});
  const queryAll = (selector) => roots().flatMap((root) => Array.from(root.querySelectorAll(selector)));

  // ---------------------------------------------------------------- collect
  const ordered = [];
  if (maxCandidates > 0) shadowRoots = walk((el) => ordered.push(el));
  const order = new Map(ordered.map((el, index) => [el, index]));
  const matching = (selector) => ordered.filter((el) => el.matches(selector));
  const found = new Map();
  for (const el of matching(CONTROLS)) {
    if (found.size >= maxCandidates) break;
    // A label is a control only for a checkbox or radio, because styled forms hide the input.
    if (el.tagName === 'LABEL' && !choiceOf(el) && !el.matches('[data-testid],[data-test],[data-qa]')) continue;
    if (visible(el)) found.set(el, 'control');
  }
  const insideFound = (el) => {
    for (let node = el; node; node = parentOf(node)) {
      if (found.has(node) && node.matches('a, button, label, h1, h2, h3, option, [role]')) return true;
    }
    return false;
  };
  for (const el of matching(MESSAGES)) {
    if (found.size >= maxCandidates) break;
    if (found.has(el) || !visible(el) || !ownText(el) || insideFound(el)) continue;
    if (clean(el.textContent, 301).length <= 300) found.set(el, 'message');
  }
  // Plain text is listed only when the step talks about it, so a step can check it.
  if (focus.size) {
    for (const el of matching(TEXT)) {
      if (found.size >= maxCandidates) break;
      if (found.has(el) || !ownText(el)) continue;
      const text = clean(el.textContent, 201);
      if (text.length > 200 || !words(text).some((word) => focus.has(word) || focus.has(word.replace(/s$/, '')))) continue;
      if (visible(el) && !insideFound(el)) found.set(el, 'text');
    }
  }
  const nodes = Array.from(found.keys()).sort((a, b) => order.get(a) - order.get(b));

  // ---------------------------------------------------------------- describe
  const labelOf = (el) => {
    const ids = el.getAttribute('aria-labelledby');
    if (ids) {
      const root = el.getRootNode();
      const text = ids.split(/\s+/).map((id) => root.getElementById?.(id)?.textContent || '').join(' ');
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
  const headings = matching('h1,h2,h3,h4,h5,h6,legend,[role="heading"]');
  let nextHeading = 0;
  // What surrounds an element whose own name does not tell it apart, such as one of many "Add to cart" links.
  const surroundings = (el, own) => {
    for (let node = el.parentElement, depth = 0; node && node !== document.body && depth < 6; node = node.parentElement, depth += 1) {
      const text = clean(node.textContent, 400);
      if (text.length > own.length + 3 && text.replaceAll(own, '').trim().length > 2) return text.slice(0, 100);
    }
    return '';
  };
  // ---------------------------------------------------------------- field values (AC-29)
  // Fields the recorder typed into: the page's own marks, and the selectors Python kept for this
  // frame, which also cover a field the framework built again as a new element.
  const typedNodes = new Set();
  for (const selector of typedSelectors) {
    try {
      queryAll(selector).forEach((el) => typedNodes.add(el));
    } catch (e) {
      // A selector plain CSS cannot read; page_extractor.py checks the chosen selector too.
    }
  }
  const typedHere = (el) => {
    const marks = el.ownerDocument.defaultView && el.ownerDocument.defaultView.__agenticTyped;
    return typedNodes.has(el) || Boolean(marks && marks.has(el));
  };
  const TEXT_TYPES = ['text', 'search', 'email', 'tel', 'url', 'number'];
  const SECRET_AUTOCOMPLETE = ['one-time-code', 'current-password', 'new-password'];
  const SECRET_WORDS = /password|pin|otp|token|secret/i;
  // 'read_only', 'prefilled', or '' when the value must not be read.
  const valueKind = (el, tag, type) => {
    if (tag !== 'input' && tag !== 'textarea') return '';
    if (['password', 'hidden'].includes(type)) return '';
    if (el.matches('[readonly], [aria-readonly="true"], :disabled')) return 'read_only';
    // Typing or fill changes value, not defaultValue, so a typed field fails this comparison,
    // unless the framework copies the typed text into the attribute: the typed marks cover that.
    if (tag === 'input' && !TEXT_TYPES.includes(type)) return '';
    if (!el.value || el.value !== el.defaultValue || typedHere(el)) return '';
    const autocomplete = (el.getAttribute('autocomplete') || '').toLowerCase().split(/\s+/);
    if (autocomplete.some((token) => SECRET_AUTOCOMPLETE.includes(token))) return '';
    if (SECRET_WORDS.test(el.getAttribute('name') || '') || SECRET_WORDS.test(el.id || '')) return '';
    return 'prefilled';
  };

  const items = nodes.map((el, index) => {
    while (
      nextHeading < headings.length
      && order.get(headings[nextHeading]) <= order.get(el)
    ) nextHeading += 1;
    const heading = nextHeading ? clean(headings[nextHeading - 1].textContent, 80) : '';
    const tag = el.tagName.toLowerCase();
    const type = tag === 'input' ? el.type : '';
    const kind = found.get(el);
    const pressable = tag === 'input' && ['button', 'submit', 'reset'].includes(type);
    const field = ['input', 'select', 'textarea'].includes(tag) && !pressable;
    const editable = el.isContentEditable && !field;
    const label = field || editable ? labelOf(el) : '';
    // The typed value of a field is never read here. A button input's value is its caption.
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
      name_attr: clean(el.getAttribute('name'), 120),
      heading,
      options: [],
      rules: {},
      field: field || editable,
      in_form: Boolean(closest(el, 'form')),
      in_dialog: Boolean(closest(el, 'dialog[open], [role="dialog"], [role="alertdialog"], [aria-modal="true"]')),
      in_navigation: Boolean(closest(el, 'nav, footer, [role="navigation"], [role="contentinfo"]')),
    };
    // A field the app wrote shows its value, so a step can check it (AC-29): a read only or disabled
    // one (even when empty, so a check can wait for the app to write it), or an editable text field
    // still holding the value its page arrived with. Never a value that was typed, and never a
    // password or hidden input's, read only or not.
    const shown = valueKind(el, tag, type);
    if (shown) {
      item[shown] = true;
      // As is, not trimmed or collapsed, so the model can copy it exactly. Cut here, so value and value_cut agree.
      item.value = el.value.slice(0, 200);
      if (el.value.length > 200) item.value_cut = true;
    }
    if (tag === 'select') {
      item.options =Array.from(el.options).slice(0, 50).map((option) => clean(option.label || option.text, 80)).filter(Boolean);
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
  // A quick filter only: across a shadow boundary Playwright can find more than this does,
  // so page_extractor.py counts every selector again with Playwright before using it.
  const only = (selector, el) => {
    try {
      const matches = queryAll(selector);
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
    if (tag === 'iframe') {
      add('title');
      add('src');
    }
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
    for (let node = parentOf(el); node && node !== document.body; node = parentOf(node)) {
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
    for (let node = el; node !== container.node; node = parentOf(node)) {
      if (!node) return null;
      const tag = CSS.escape(node.tagName.toLowerCase());
      const parent = node.parentElement || node.parentNode;
      const same = Array.from(parent ? parent.children : []).filter((c) => c.tagName === node.tagName);
      path.unshift(same.length > 1 ? `${tag}:nth-of-type(${same.indexOf(node) + 1})` : tag);
    }
    return `${container.selector} > ${path.join(' > ')}`;
  };
  // Possible selectors for each element, best first. The caller keeps the first that matches only it.
  const selectorsOf = (el) => {
    // message_watcher.js calls this without a read, so find the shadow roots once for this call.
    if (shadowRoots) return selectorsFrom(el);
    shadowRoots = walk(() => {});
    try {
      return selectorsFrom(el);
    } finally {
      shadowRoots = null;
    }
  };
  const selectorsFrom = (el) => {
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
