// Safety rules for Selenium JavaScript scripts (spec 0029).
//
// Python runs this through js-safety-cli.js before a script runs on the backend.
// A script is parsed, never executed. It may drive the browser the platform's
// harness hands it (the global `driver`) and nothing else: no modules but
// selenium-webdriver and assert, no files, processes, network, or environment
// beyond the three TARGET_ values, and no way to build or configure a browser.
//
// Plain CommonJS with no imports of the app, because Python runs it with Node.

const ts = require('typescript');

const MAX_VIOLATIONS = 20;

const ALLOWED_MODULES = new Set(['selenium-webdriver', 'assert', 'node:assert', 'assert/strict', 'node:assert/strict']);
// Names a script may take from selenium-webdriver. Builder and the browser
// modules are refused: the harness supplies the driver.
const SELENIUM_NAMES = new Set(['By', 'Key', 'until', 'Select', 'WebElement', 'WebElementCondition', 'Condition', 'error', 'Origin', 'Button']);
const TARGET_VARIABLES = new Set(['TARGET_URL', 'TARGET_USERNAME', 'TARGET_PASSWORD']);

// Globals a script may use. A Node global that is not here is refused. A name
// that is no global at all is left alone: it is a ReferenceError at run time.
const ALLOWED_GLOBALS = new Set([
  'undefined', 'NaN', 'Infinity', 'console', 'JSON', 'Math', 'Date', 'Intl', 'String', 'Number', 'Boolean',
  'BigInt', 'Array', 'Object', 'RegExp', 'Map', 'Set', 'WeakMap', 'WeakSet', 'Promise', 'Error', 'TypeError',
  'RangeError', 'SyntaxError', 'ReferenceError', 'AggregateError', 'URL', 'URLSearchParams', 'parseInt',
  'parseFloat', 'isNaN', 'isFinite', 'encodeURIComponent', 'decodeURIComponent', 'encodeURI', 'decodeURI',
  'setTimeout', 'clearTimeout', 'structuredClone', 'TextEncoder', 'TextDecoder', 'atob', 'btoa',
  // Bound by require('assert'); a global only in Node's -e and REPL modes.
  'assert',
  // The harness and Mocha.
  'driver', 'describe', 'it', 'context', 'specify', 'before', 'after', 'beforeEach', 'afterEach',
]);
const MODULE_NAMES = new Set(['require', 'module', 'exports', '__dirname', '__filename']);
const OBJECT_METHODS = new Set(['keys', 'values', 'entries', 'assign', 'freeze', 'fromEntries', 'is', 'hasOwn']);

const DENIED_PROPERTIES = new Map([
  ...['constructor', 'prototype', '__proto__', '__defineGetter__', '__defineSetter__', '__lookupGetter__',
    '__lookupSetter__', 'callee', 'caller', 'prepareStackTrace', 'captureStackTrace', 'mainModule',
    'getBuiltinModule'].map((name) => [name, ['code-escape', `"${name}" can be used to run code outside the test`]]),
  ...['Builder', 'Capabilities', 'Capability', 'ServiceBuilder', 'chrome', 'firefox', 'edge', 'safari', 'ie',
    'remote', 'http', 'io', 'net', 'setChromeService', 'setChromeOptions', 'setChromeBinaryPath', 'setBinary',
    'addExtensions', 'setFileDetector', 'setDownloadPath', 'sendDevToolsCommand', 'sendAndGetDevToolsCommand',
    'createCDPConnection', 'getBidi', 'getCdpTargets', 'usingServer', 'withCapabilities']
    .map((name) => [name, ['driver', `"${name}" builds or configures a browser; use the driver the platform supplies`]]),
]);

function parse(script) {
  const fileName = 'script.js';
  const source = ts.createSourceFile(fileName, script, ts.ScriptTarget.ESNext, true, ts.ScriptKind.JS);
  const program = ts.createProgram([fileName], { allowJs: true, noLib: true, noResolve: true, types: [] }, {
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

const unwrap = (node) => {
  while (ts.isParenthesizedExpression(node)) node = node.expression;
  return node;
};

function checkScript(script) {
  const violations = [];
  const { source, checker, hasSyntaxError } = parse(script);
  const refuse = (node, rule, message) => {
    if (violations.length >= MAX_VIOLATIONS) return;
    const { line, character } = source.getLineAndCharacterOfPosition(node.getStart(source));
    violations.push({ line: line + 1, column: character + 1, rule, message });
  };
  if (hasSyntaxError) {
    const diagnostic = source.parseDiagnostics[0];
    const { line, character } = source.getLineAndCharacterOfPosition(diagnostic.start ?? 0);
    const text = ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n');
    return { safe: false, violations: [{ line: line + 1, column: character + 1, rule: 'syntax', message: `the script does not parse: ${text}` }], guarded: script };
  }

  // A name declared in the script itself, which checker resolution finds; a global has no declaration here.
  const isLocal = (identifier) => {
    const symbol = checker.getSymbolAtLocation(identifier);
    return !!symbol && (symbol.declarations || []).some((declaration) => declaration.getSourceFile() === source);
  };
  const isNameReference = (node) => {
    const parent = node.parent;
    if (!parent) return false;
    if ((ts.isPropertyAccessExpression(parent)) && parent.name === node) return false;
    if ((ts.isPropertyAssignment(parent) || ts.isMethodDeclaration(parent) || ts.isPropertyDeclaration(parent)
      || ts.isGetAccessorDeclaration(parent) || ts.isSetAccessorDeclaration(parent)) && parent.name === node) return false;
    if (ts.isBindingElement(parent) && parent.propertyName === node) return false;
    if ((ts.isVariableDeclaration(parent) || ts.isFunctionDeclaration(parent) || ts.isFunctionExpression(parent)
      || ts.isClassDeclaration(parent) || ts.isClassExpression(parent) || ts.isParameter(parent)
      || ts.isBindingElement(parent)) && parent.name === node) return false;
    if (ts.isLabeledStatement(parent) || ts.isBreakOrContinueStatement(parent)) return false;
    return true;
  };

  const checkRequire = (call) => {
    const [argument] = call.arguments;
    if (call.arguments.length !== 1 || !argument || !ts.isStringLiteralLike(argument) || !ALLOWED_MODULES.has(argument.text)) {
      refuse(call, 'module', `only require('selenium-webdriver') and require('assert') are allowed`);
      return;
    }
    if (argument.text !== 'selenium-webdriver') return;
    const holder = unwrap(call).parent;
    if (ts.isVariableDeclaration(holder) && ts.isObjectBindingPattern(holder.name)) {
      for (const element of holder.name.elements) {
        const name = (element.propertyName || element.name);
        const text = ts.isIdentifier(name) ? name.text : '';
        if (element.dotDotDotToken || !SELENIUM_NAMES.has(text)) {
          refuse(element, 'driver', `"${text || '...'}" from selenium-webdriver is not allowed; use By, Key, until, Select`);
        }
      }
    } else if (ts.isPropertyAccessExpression(holder) && holder.expression === call) {
      if (!SELENIUM_NAMES.has(holder.name.text)) refuse(holder, 'driver', `"${holder.name.text}" from selenium-webdriver is not allowed`);
    } else if (!(ts.isVariableDeclaration(holder) && ts.isIdentifier(holder.name))) {
      refuse(call, 'module', 'take names from selenium-webdriver with const { By, until } = require(...)');
    }
  };

  const visit = (node) => {
    if (ts.isImportDeclaration(node) || ts.isImportEqualsDeclaration(node) || ts.isExportDeclaration(node) || ts.isExportAssignment(node)) {
      refuse(node, 'module', 'use require() for selenium-webdriver and assert; import and export are not allowed');
    } else if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) {
      refuse(node, 'module', 'dynamic import() is not allowed');
    } else if (ts.isWithStatement(node)) {
      refuse(node, 'code-escape', 'with statements are not allowed');
    } else if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && node.expression.text === 'require' && !isLocal(node.expression)) {
      checkRequire(node);
      return; // The module name is checked; its argument needs no further visit.
    }

    if (ts.isPropertyAccessExpression(node) || ts.isPropertyAccessChain?.(node)) {
      const name = node.name.text;
      const denied = DENIED_PROPERTIES.get(name);
      if (denied) refuse(node.name, denied[0], denied[1]);
      const target = unwrap(node.expression);
      if (ts.isIdentifier(target) && target.text === 'Object' && !isLocal(target) && !OBJECT_METHODS.has(name)) {
        refuse(node, 'code-escape', `"Object.${name}" is not allowed`);
      }
    }
    if (ts.isElementAccessExpression(node)) {
      const key = unwrap(node.argumentExpression);
      if (ts.isStringLiteralLike(key)) {
        const denied = DENIED_PROPERTIES.get(key.text);
        if (denied) refuse(key, denied[0], denied[1]);
      } else if (!ts.isNumericLiteral(key)) {
        refuse(key, 'dynamic-key', 'a key computed at run time is not allowed; use a literal key, .at(i), or for...of');
      }
    }
    if (ts.isIdentifier(node) && isNameReference(node) && !isLocal(node)) {
      const name = node.text;
      if (name === 'process') {
        // Only process.env.TARGET_URL, TARGET_USERNAME and TARGET_PASSWORD.
        const env = node.parent;
        const variable = env && env.parent;
        const ok = ts.isPropertyAccessExpression(env) && env.expression === node && env.name.text === 'env'
          && ts.isPropertyAccessExpression(variable) && variable.expression === env && TARGET_VARIABLES.has(variable.name.text);
        if (!ok) refuse(node, 'environment', 'only process.env.TARGET_URL, TARGET_USERNAME, and TARGET_PASSWORD are allowed');
      } else if (MODULE_NAMES.has(name) || (name in globalThis && !ALLOWED_GLOBALS.has(name))) {
        refuse(node, 'global', `"${name}" is not allowed in a Selenium script`);
      }
    }
    // Shadowing a refused global would hide later uses of the real one from these rules.
    if ((ts.isVariableDeclaration(node) || ts.isParameter(node) || ts.isFunctionDeclaration(node) || ts.isBindingElement(node))
      && node.name && ts.isIdentifier(node.name)) {
      const name = node.name.text;
      if (name === 'process' || MODULE_NAMES.has(name) || (name in globalThis && !ALLOWED_GLOBALS.has(name))) {
        refuse(node.name, 'global', `"${name}" is a Node global; pick another name`);
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
  violations.sort((a, b) => a.line - b.line || a.column - b.column);
  return { safe: violations.length === 0, violations, guarded: script };
}

module.exports = { checkScript };
