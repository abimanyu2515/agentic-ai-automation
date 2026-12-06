// Safety rules for generated and hand written Playwright scripts (spec 0014).
//
// The only copy of the rules. The execution engine imports this module, and the
// Python backend runs it through script-safety-cli.js. A script is parsed, never
// executed. The rules allow what a browser test needs and refuse everything that
// reaches the server itself: modules, files, processes, and the environment.
//
// This is a static check plus a small run time guard, not a full sandbox.

const ts = require('typescript');
const { createHash } = require('crypto');

const MAX_VIOLATIONS = 20;

// Type names a script may import from @playwright/test next to `test` and `expect`.
const PLAYWRIGHT_TYPES = new Set([
  'APIRequest', 'APIRequestContext', 'APIResponse', 'Browser', 'BrowserContext', 'BrowserContextOptions',
  'ConsoleMessage', 'Cookie', 'Dialog', 'Download', 'ElementHandle', 'Expect', 'FileChooser', 'Fixtures',
  'Frame', 'FrameLocator', 'JSHandle', 'Keyboard', 'Locator', 'Mouse', 'Page', 'PlaywrightTestArgs',
  'PlaywrightTestOptions', 'PlaywrightWorkerArgs', 'PlaywrightWorkerOptions', 'Request', 'Response', 'Route',
  'TestInfo', 'TestType', 'Touchscreen', 'Video', 'ViewportSize', 'WebError', 'WebSocket', 'Worker',
]);

// Node globals a script may use. A global that is not here is refused. A name that
// is no global at all is left alone: it is an ordinary ReferenceError at run time.
const ALLOWED_GLOBALS = new Set([
  'undefined', 'NaN', 'Infinity', 'arguments', 'console', 'JSON', 'Math', 'Date', 'Intl', 'String', 'Number',
  'Boolean', 'BigInt', 'Array', 'Object', 'RegExp', 'Map', 'Set', 'WeakMap', 'WeakSet', 'Promise', 'Error',
  'TypeError', 'RangeError', 'SyntaxError', 'ReferenceError', 'EvalError', 'URIError', 'AggregateError',
  'URL', 'URLSearchParams', 'parseInt', 'parseFloat', 'isNaN', 'isFinite', 'encodeURIComponent',
  'decodeURIComponent', 'encodeURI', 'decodeURI', 'escape', 'unescape', 'setTimeout', 'clearTimeout',
  'setInterval', 'clearInterval', 'queueMicrotask', 'structuredClone', 'Buffer', 'Blob', 'File', 'FormData',
  'Headers', 'TextEncoder', 'TextDecoder', 'ArrayBuffer', 'DataView', 'Uint8Array', 'Uint8ClampedArray',
  'Uint16Array', 'Uint32Array', 'Int8Array', 'Int16Array', 'Int32Array', 'Float32Array', 'Float64Array',
  'atob', 'btoa', 'crypto', 'performance', 'AbortController', 'AbortSignal', 'Event', 'EventTarget',
  'CustomEvent', 'DOMException', 'navigator', 'localStorage', 'sessionStorage',
  // Provided by the execution engine.
  'page', 'browser', 'context', 'screenshot', 'addLog', 'addTimelineEvent', 'test', 'expect',
]);

// Network globals are fine inside page.evaluate(), where they belong to the page.
const BROWSER_ONLY_GLOBALS = new Set(['fetch', 'WebSocket', 'EventSource', 'Request', 'Response', 'CSS']);
const BROWSER_CALLS = new Set([
  'evaluate', 'evaluateHandle', 'evaluateAll', '$eval', '$$eval', 'waitForFunction', 'addInitScript',
]);

// Names that exist in a CommonJS module but not on globalThis.
const MODULE_NAMES = new Set(['require', 'module', 'exports', '__dirname', '__filename']);

// Object statics that cannot read or change an object's hidden parts.
const OBJECT_METHODS = new Set(['keys', 'values', 'entries', 'assign', 'freeze', 'fromEntries', 'is', 'hasOwn']);

// Property names that are never allowed, on any object.
const DENIED_PROPERTIES = new Map([
  ...['constructor', 'prototype', '__proto__', '__defineGetter__', '__defineSetter__', '__lookupGetter__',
    '__lookupSetter__', 'callee', 'caller', 'prepareStackTrace', 'captureStackTrace', 'mainModule',
    'getBuiltinModule'].map((name) => [name, ['code-escape', `"${name}" can be used to run code outside the test`]]),
  ...['launch', 'launchServer', 'launchPersistentContext', 'connectOverCDP', 'browserType', 'newCDPSession',
    'newBrowserCDPSession', 'launchOptions', 'connectOptions', 'executablePath', 'userDataDir']
    .map((name) => [name, ['custom-browser', `"${name}" starts or controls a browser process; use the page the test receives`]]),
  ...['saveAs', 'routeFromHAR', 'startTracing', 'tracing', 'recordHar', 'recordVideo', 'downloadsPath', 'tracesDir', 'clientCertificates']
    .map((name) => [name, ['file-access', `"${name}" reads or writes files on the server`]]),
]);

// Methods that are fine in memory but take a file path too. They must be called
// directly, with their options written inline, so the arguments can be checked.
const UPLOAD_METHODS = new Set(['setInputFiles', 'setFiles']);
const PATH_OPTION_METHODS = new Set([
  'screenshot', 'pdf', 'storageState', 'fulfill', 'addScriptTag', 'addStyleTag', 'addInitScript', 'attach',
]);
// A screenshot may be saved under a plain image name, never in another folder.
const PLAIN_IMAGE_NAME = /^[A-Za-z0-9][\w -]*\.(?:png|jpe?g)$/i;
const isDirectCallOnly = (name) => UPLOAD_METHODS.has(name) || PATH_OPTION_METHODS.has(name);

// Playwright keeps its connection and file system behind underscore names.
const isInternalName = (name) => name.startsWith('_') && name !== '_id';

// The object repository helper that render_script() inserts. It calls locator
// methods by name, so only this exact text skips the dynamic key guard.
// test_script_safety.py fails when object_repository_script.py changes without it.
const ORX_HELPER_SHA256 = 'b00c1a34c1045bb6c90c8c6a121c52120a60b27a159271e98750d92921ed8d32';
const ORX_HELPER_START = 'const __ORX_METHODS = ';
const ORX_HELPER_END = '// </object-repository>';

// Run time guard for keys known only at run time, such as row[field]. It is one
// self contained expression because page.evaluate() sends functions to the browser.
const GUARDED_NAMES = [...DENIED_PROPERTIES.keys(), ...UPLOAD_METHODS, ...PATH_OPTION_METHODS].join('|');
const KEY_GUARD_OPEN =
  '((k)=>{if(typeof k==="symbol"||typeof k==="number")return k;k=`${k}`;'
  + `if(/^(?:${GUARDED_NAMES}|_(?!id$).*)$/.test(k))throw new Error("Unsafe script blocked: property "+k);return k})((`;
const OBJECT_GUARD_OPEN =
  '((o)=>{for(const k in o)if(/^_(?!id$)/.test(k))throw new Error("Unsafe script blocked: property "+k);return o})((';
const GUARD_CLOSE = '))';

function parse(script) {
  const fileName = 'script.ts';
  const options = {
    target: ts.ScriptTarget.ESNext, module: ts.ModuleKind.ESNext, noLib: true, noResolve: true, types: [],
  };
  // Forces module scope, as both runners do, for a script without imports.
  const source = ts.createSourceFile(fileName, script, {
    languageVersion: ts.ScriptTarget.ESNext,
    setExternalModuleIndicator: (file) => { file.externalModuleIndicator = true; },
  }, true, ts.ScriptKind.TS);
  const program = ts.createProgram([fileName], options, {
    getSourceFile: (name) => (name === fileName ? source : undefined),
    getDefaultLibFileName: () => 'lib.d.ts',
    writeFile: () => {},
    getCurrentDirectory: () => '',
    getCanonicalFileName: (name) => name,
    useCaseSensitiveFileNames: () => true,
    getNewLine: () => '\n',
    fileExists: (name) => name === fileName,
    readFile: () => undefined,
  });
  return { source, checker: program.getTypeChecker(), hasSyntaxError: source.parseDiagnostics.length > 0 };
}

function helperRange(script) {
  const start = script.indexOf(ORX_HELPER_START);
  const end = start < 0 ? -1 : script.indexOf(ORX_HELPER_END, start);
  if (end < 0) return null;
  const text = script.slice(start, end).replace(/\r\n/g, '\n').trimEnd();
  return createHash('sha256').update(text, 'utf8').digest('hex') === ORX_HELPER_SHA256 ? [start, end] : null;
}

function unwrap(node) {
  while (
    ts.isParenthesizedExpression(node) || ts.isAsExpression(node) || ts.isNonNullExpression(node)
    || ts.isTypeAssertionExpression(node) || ts.isSatisfiesExpression(node)
  ) node = node.expression;
  return node;
}

// The parent, past parentheses and type only wrappers.
function outerParent(node) {
  let current = node;
  while (current.parent && unwrap(current.parent) !== current.parent) current = current.parent;
  return { parent: current.parent, child: current };
}

// The text of an expression made only of string and number literals.
function constantText(node) {
  node = unwrap(node);
  if (ts.isStringLiteralLike(node) || ts.isNumericLiteral(node)) return node.text;
  if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.PlusToken) {
    const left = constantText(node.left);
    const right = constantText(node.right);
    return left === null || right === null ? null : left + right;
  }
  if (ts.isTemplateExpression(node)) {
    let text = node.head.text;
    for (const span of node.templateSpans) {
      const part = constantText(span.expression);
      if (part === null) return null;
      text += part + span.literal.text;
    }
    return text;
  }
  return null;
}

function propertyNameText(name) {
  if (ts.isComputedPropertyName(name)) return constantText(name.expression);
  return name.text === undefined ? null : name.text;
}

// True when the declaration still exists after the types are removed. A name
// declared only for the type checker is the global one at run time.
function isRuntimeDeclaration(declaration) {
  for (let node = declaration; node; node = node.parent) {
    if (ts.canHaveModifiers(node)
      && (ts.getModifiers(node) || []).some((m) => m.kind === ts.SyntaxKind.DeclareKeyword)) return false;
  }
  if (ts.isFunctionDeclaration(declaration)) return Boolean(declaration.body);
  if (ts.isEnumDeclaration(declaration)) {
    return !(ts.getModifiers(declaration) || []).some((m) => m.kind === ts.SyntaxKind.ConstKeyword);
  }
  return ts.isVariableDeclaration(declaration) || ts.isParameter(declaration) || ts.isBindingElement(declaration)
    || ts.isClassLike(declaration) || ts.isFunctionExpression(declaration);
}

function isLocalSymbol(symbol) {
  return Boolean(symbol && symbol.declarations && symbol.declarations.some((declaration) => {
    if (ts.isImportSpecifier(declaration)) {
      return !declaration.isTypeOnly && !declaration.parent.parent.isTypeOnly
        && (declaration.name.text === 'test' || declaration.name.text === 'expect');
    }
    return isRuntimeDeclaration(declaration);
  }));
}

// Names only; a reference is an identifier that reads or writes a variable.
function isReference(node) {
  const parent = node.parent;
  if (ts.isPropertyAccessExpression(parent)) return parent.expression === node;
  if (ts.isShorthandPropertyAssignment(parent)) return true;
  if (ts.isExportSpecifier(parent)) return (parent.propertyName || parent.name) === node;
  if (ts.isBindingElement(parent)) return parent.initializer === node;
  if (ts.isPropertyAssignment(parent)) return parent.initializer === node;
  if (ts.isVariableDeclaration(parent) || ts.isParameter(parent) || ts.isPropertyDeclaration(parent)
    || ts.isEnumMember(parent)) return parent.initializer === node;
  if (ts.isFunctionLike(parent)) return parent.body === node;
  if (ts.isClassLike(parent) || ts.isEnumDeclaration(parent) || ts.isLabeledStatement(parent)
    || ts.isBreakOrContinueStatement(parent) || ts.isMetaProperty(parent) || ts.isImportSpecifier(parent)
    || ts.isImportClause(parent) || ts.isNamespaceImport(parent)) return false;
  return true;
}

function isAssignmentPattern(objectLiteral) {
  let node = objectLiteral;
  for (;;) {
    const { parent, child } = outerParent(node);
    if (!parent) return false;
    if (ts.isBinaryExpression(parent)) {
      return parent.operatorToken.kind === ts.SyntaxKind.EqualsToken && parent.left === child;
    }
    if (ts.isForOfStatement(parent) || ts.isForInStatement(parent)) return parent.initializer === child;
    if (ts.isPropertyAssignment(parent)) node = parent.parent;
    else if (ts.isArrayLiteralExpression(parent)) node = parent;
    else return false;
  }
}

function scan(script) {
  const { source, checker, hasSyntaxError } = parse(script);
  const trusted = helperRange(script);
  const violations = [];
  const inserts = [];

  const report = (node, rule, message) => {
    if (violations.length >= MAX_VIOLATIONS) return;
    const { line, character } = source.getLineAndCharacterOfPosition(node.getStart(source));
    violations.push({ line: line + 1, column: character + 1, rule, message });
  };
  const isTrusted = (node) => trusted !== null && node.getStart(source) >= trusted[0] && node.end <= trusted[1];
  const wrap = (node, open) => {
    inserts.push({ at: node.getStart(source), text: open }, { at: node.end, text: GUARD_CLOSE });
  };

  const checkName = (node, name, { directCallOnly = false } = {}) => {
    const denied = DENIED_PROPERTIES.get(name);
    if (denied) report(node, denied[0], denied[1]);
    else if (isInternalName(name)) report(node, 'internal-property', `"${name}" looks like an internal property`);
    else if (directCallOnly && isDirectCallOnly(name)) {
      report(node, 'indirect-call', `"${name}" must be called directly on the page or locator`);
    }
  };

  const insideBrowserCall = (node) => {
    for (let current = node; current.parent; current = current.parent) {
      const call = current.parent;
      if ((ts.isArrowFunction(current) || ts.isFunctionExpression(current)) && ts.isCallExpression(call)
        && call.arguments.includes(current) && ts.isPropertyAccessExpression(call.expression)
        && BROWSER_CALLS.has(call.expression.name.text)) return true;
    }
    return false;
  };

  // process is allowed only as process.env.TARGET_* (or const { TARGET_URL } = process.env).
  const isTargetEnvironment = (node) => {
    const env = outerParent(node).parent;
    if (!ts.isPropertyAccessExpression(env) || env.name.text !== 'env') return false;
    const { parent, child } = outerParent(env);
    if (ts.isPropertyAccessExpression(parent) && parent.expression === child) return /^TARGET_/.test(parent.name.text);
    if (ts.isElementAccessExpression(parent) && parent.expression === child) {
      return /^TARGET_/.test(constantText(parent.argumentExpression) || '');
    }
    return ts.isVariableDeclaration(parent) && parent.initializer === child && ts.isObjectBindingPattern(parent.name)
      && parent.name.elements.every((element) => !element.dotDotDotToken
        && /^TARGET_/.test(propertyNameText(element.propertyName || element.name) || ''));
  };

  const checkReference = (node) => {
    const name = node.text;
    let symbol;
    if (ts.isShorthandPropertyAssignment(node.parent)) symbol = checker.getShorthandAssignmentValueSymbol(node.parent);
    else if (ts.isExportSpecifier(node.parent)) symbol = checker.getExportSpecifierLocalTargetSymbol(node.parent);
    else symbol = checker.getSymbolAtLocation(node);
    if (isLocalSymbol(symbol)) return;

    if (name === 'process') {
      if (!isTargetEnvironment(node)) {
        report(node, 'process-access', 'Only process.env.TARGET_URL, TARGET_USERNAME and TARGET_PASSWORD can be used');
      }
      return;
    }
    if (name === 'Object') {
      const { parent, child } = outerParent(node);
      if (!ts.isPropertyAccessExpression(parent) || parent.expression !== child || !OBJECT_METHODS.has(parent.name.text)) {
        report(node, 'blocked-global', `Only Object.${[...OBJECT_METHODS].join(', Object.')} can be used`);
      }
      return;
    }
    if (ALLOWED_GLOBALS.has(name)) return;
    if (BROWSER_ONLY_GLOBALS.has(name)) {
      if (!insideBrowserCall(node)) {
        report(node, 'blocked-global', `"${name}" can be used only inside page.evaluate(); use the request fixture instead`);
      }
      return;
    }
    if (MODULE_NAMES.has(name) || name.startsWith('__') || name in globalThis) {
      report(node, 'blocked-global', `"${name}" is not available to test scripts`);
    }
  };

  const checkImport = (node) => {
    if (node.moduleSpecifier.text !== '@playwright/test') {
      report(node, 'blocked-import', `Only "@playwright/test" can be imported, not "${node.moduleSpecifier.text}"`);
      return;
    }
    const clause = node.importClause;
    if (!clause) return;
    const bindings = clause.namedBindings;
    if (clause.name || (bindings && ts.isNamespaceImport(bindings))) {
      report(node, 'blocked-import', 'Import "test" and "expect" by name');
      return;
    }
    for (const element of bindings ? bindings.elements : []) {
      const name = (element.propertyName || element.name).text;
      const allowed = PLAYWRIGHT_TYPES.has(name) || ((name === 'test' || name === 'expect') && !element.propertyName);
      if (!allowed) report(element, 'blocked-import', `"${element.getText(source)}" cannot be imported from @playwright/test`);
    }
  };

  // { name, mimeType, buffer }, or a const holding one.
  const isInMemoryFile = (node, depth = 0) => {
    node = unwrap(node);
    if (ts.isObjectLiteralExpression(node)) return true;
    if (ts.isArrayLiteralExpression(node)) return node.elements.every((element) => isInMemoryFile(element, depth));
    if (ts.isIdentifier(node) && depth < 3) {
      const declaration = checker.getSymbolAtLocation(node)?.valueDeclaration;
      return Boolean(declaration && ts.isVariableDeclaration(declaration) && declaration.initializer
        && (ts.getCombinedNodeFlags(declaration) & ts.NodeFlags.Const)
        && isInMemoryFile(declaration.initializer, depth + 1));
    }
    return false;
  };

  const checkPathOptions = (call, method) => {
    for (const [index, argument] of call.arguments.entries()) {
      const value = unwrap(argument);
      if (ts.isObjectLiteralExpression(value)) {
        for (const property of value.properties) {
          const name = property.name ? propertyNameText(property.name) : null;
          if (name === 'path' && method === 'screenshot' && ts.isPropertyAssignment(property)
            && PLAIN_IMAGE_NAME.test(constantText(property.initializer) || '')) continue;
          if (name === null || name === 'path') {
            report(property, 'file-access', name === 'path'
              ? `${method}() cannot use this file path; ${method === 'screenshot'
                ? "use a plain name such as 'step.png'" : 'leave "path" out'}`
              : `Write the options of ${method}() out, so they can be checked`);
          }
        }
        continue;
      }
      // addInitScript(fn, data) and attach(name, { body }) have a first argument without a path,
      // and only addInitScript takes free form data after it.
      const harmless = constantText(value) !== null || ts.isTemplateExpression(value) || ts.isArrowFunction(value)
        || ts.isFunctionExpression(value) || (method === 'addInitScript' && index > 0)
        || (method === 'attach' && index === 0);
      if (!harmless) report(argument, 'file-access', `Write the options of ${method}() inline, so they can be checked`);
    }
  };

  const checkCall = (node) => {
    if (node.expression.kind === ts.SyntaxKind.ImportKeyword) {
      report(node, 'blocked-import', 'import() is not allowed');
      return;
    }
    const callee = unwrap(node.expression);
    let method = null;
    if (ts.isPropertyAccessExpression(callee)) method = callee.name.text;
    else if (ts.isElementAccessExpression(callee)) method = constantText(callee.argumentExpression);
    if (method === null) return;
    if (UPLOAD_METHODS.has(method)) {
      if (!node.arguments[0] || !isInMemoryFile(node.arguments[0])) {
        report(node, 'file-access',
          `${method}() can upload only in memory files: { name, mimeType, buffer: Buffer.from('...') }`);
      }
      return;
    }
    if (PATH_OPTION_METHODS.has(method)) checkPathOptions(node, method);
    const receiver = unwrap(callee.expression);
    if (!ts.isIdentifier(receiver) || isLocalSymbol(checker.getSymbolAtLocation(receiver))) return;
    if (receiver.text === 'Object' && (method === 'values' || method === 'entries') && node.arguments[0]) {
      if (ts.isSpreadElement(node.arguments[0])) report(node, 'blocked-global', `Pass one object to Object.${method}()`);
      else wrap(node.arguments[0], OBJECT_GUARD_OPEN);
    }
    // A replacer function receives every nested object, hidden ones included.
    if (receiver.text === 'JSON' && method === 'stringify' && node.arguments.length > 1) {
      const replacer = unwrap(node.arguments[1]);
      const plain = replacer.kind === ts.SyntaxKind.NullKeyword || ts.isArrayLiteralExpression(replacer)
        || (ts.isIdentifier(replacer) && replacer.text === 'undefined');
      if (!plain || node.arguments.some(ts.isSpreadElement)) {
        report(node, 'blocked-global', 'JSON.stringify() cannot use a replacer function');
      }
    }
  };

  // obj.name and obj['name'].
  const checkAccess = (node, name) => {
    const { parent, child } = outerParent(node);
    const called = ts.isCallExpression(parent) && parent.expression === child;
    checkName(node.name || node.argumentExpression, name, { directCallOnly: !called && !isPlainData(node) });
  };
  // data.screenshot is plain data when the script declared `data` as an object literal.
  const isPlainData = (node) => {
    const receiver = unwrap(node.expression);
    if (!ts.isIdentifier(receiver)) return false;
    const declaration = checker.getSymbolAtLocation(receiver)?.valueDeclaration;
    return Boolean(declaration && ts.isVariableDeclaration(declaration) && declaration.initializer
      && (ts.getCombinedNodeFlags(declaration) & ts.NodeFlags.Const)
      && ts.isObjectLiteralExpression(unwrap(declaration.initializer)));
  };

  const visit = (node) => {
    if (ts.isInterfaceDeclaration(node) || ts.isTypeAliasDeclaration(node)) return;
    if (ts.isExpressionWithTypeArguments(node)) {
      if (ts.isHeritageClause(node.parent) && node.parent.token === ts.SyntaxKind.ImplementsKeyword) return;
      visit(node.expression);
      return;
    }
    if (ts.isTypeNode(node)) return;

    if (ts.isImportDeclaration(node)) return checkImport(node);
    if (ts.isImportEqualsDeclaration(node)) return report(node, 'blocked-import', 'import = is not allowed');
    if (ts.isExportDeclaration(node) && node.moduleSpecifier) {
      return report(node, 'blocked-import', 'export ... from is not allowed');
    }
    if (ts.isModuleDeclaration(node)) return report(node, 'blocked-syntax', 'namespace and module blocks are not allowed');
    if (ts.isWithStatement(node)) return report(node, 'blocked-syntax', 'with is not allowed');
    if (ts.isMetaProperty(node) && node.keywordToken === ts.SyntaxKind.ImportKeyword) {
      return report(node, 'blocked-import', 'import.meta is not allowed');
    }

    if (ts.isIdentifier(node)) {
      if (isReference(node)) checkReference(node);
    } else if (ts.isPropertyAccessExpression(node)) {
      if (!ts.isPrivateIdentifier(node.name)) checkAccess(node, node.name.text);
    } else if (ts.isElementAccessExpression(node)) {
      const name = constantText(node.argumentExpression);
      if (name !== null) checkAccess(node, name);
      else if (!isTrusted(node)) wrap(node.argumentExpression, KEY_GUARD_OPEN);
    } else if (ts.isBindingElement(node) && ts.isObjectBindingPattern(node.parent) && !node.dotDotDotToken) {
      const key = node.propertyName || node.name;
      const name = propertyNameText(key);
      // `screenshot` is also a helper the execution engine passes to the test.
      if (name !== null) checkName(key, name, { directCallOnly: name !== 'screenshot' });
    } else if (ts.isPropertyAssignment(node) || ts.isShorthandPropertyAssignment(node)) {
      const name = propertyNameText(node.name);
      if (name !== null) {
        const pattern = isAssignmentPattern(node.parent);
        // A data row may have a key such as _note; only reading one off another object is a risk.
        if (pattern || !isInternalName(name) || DENIED_PROPERTIES.has(name)) {
          checkName(node.name, name, { directCallOnly: pattern });
        }
        if (name === 'storageState') checkStorageState(node);
      }
    } else if (ts.isStringLiteralLike(node) || ts.isTemplateHead(node) || ts.isBinaryExpression(node)) {
      const text = ts.isTemplateHead(node) ? node.text : constantText(node);
      // Browsers ignore control characters and spaces before and inside the scheme.
      if (text && /^(?:view-source:)?file:/i.test(text.replace(/[\u0000- ]/g, ''))) {
        report(node, 'file-access', 'file: addresses are not allowed');
      }
    } else if (ts.isCallExpression(node)) {
      checkCall(node);
    }
    if (ts.isComputedPropertyName(node) && constantText(node.expression) === null && !isTrusted(node)) {
      wrap(node.expression, KEY_GUARD_OPEN);
    }
    ts.forEachChild(node, visit);
  };

  // A saved login is a file path unless it is written out.
  const checkStorageState = (node) => {
    const value = ts.isPropertyAssignment(node) ? unwrap(node.initializer) : node.name;
    const inline = ts.isObjectLiteralExpression(value) || (ts.isIdentifier(value) && value.text === 'undefined');
    if (!inline) report(node, 'file-access', 'storageState must be an inline object, not a file path');
  };

  ts.forEachChild(source, visit);

  // With a syntax error the positions are unreliable, and the script cannot run anyway.
  let guarded = script;
  if (violations.length === 0 && !hasSyntaxError) {
    // At one position a closing guard goes before an opening one.
    inserts
      .map((insert, order) => ({ ...insert, order }))
      .sort((a, b) => b.at - a.at || (a.text === GUARD_CLOSE ? 1 : 0) - (b.text === GUARD_CLOSE ? 1 : 0) || b.order - a.order)
      .forEach(({ at, text }) => { guarded = guarded.slice(0, at) + text + guarded.slice(at); });
  }
  return { safe: violations.length === 0, violations, guarded };
}

/** One line for logs and API errors. */
function describeViolations(violations) {
  const shown = violations.slice(0, 5).map((v) => `line ${v.line}: ${v.message} [${v.rule}]`);
  if (violations.length > shown.length) shown.push(`and ${violations.length - shown.length} more`);
  return `Unsafe script blocked: ${shown.join('; ')}`;
}

class UnsafeScriptError extends Error {
  constructor(violations) {
    super(describeViolations(violations));
    this.name = 'UnsafeScriptError';
  }
}

/** The text to run, or an UnsafeScriptError. */
function requireSafeScript(script) {
  const { safe, violations, guarded } = scan(script);
  if (!safe) throw new UnsafeScriptError(violations);
  return guarded;
}

module.exports = { checkScript: scan, describeViolations, requireSafeScript, UnsafeScriptError };
