# Selenium in JavaScript (selenium-webdriver with Mocha)

Write this test case as Selenium WebDriver in JavaScript (CommonJS) with Mocha instead of Playwright. These rules override any Playwright instruction above.

## Harness (spec 0029)
- The platform supplies the browser as the global `driver`, a new one before each test. Never create a driver: do not use `Builder`, `chrome.Options`, `ServiceBuilder`, `driver.quit()`, or set driver paths.
- Read the site address with `const BASE_URL = process.env.TARGET_URL || '';` and navigate with `await driver.get(BASE_URL);`.
- For a valid login use `process.env.TARGET_USERNAME` and `process.env.TARGET_PASSWORD`, with no fallback values.
- The run sets only three variables: `TARGET_URL`, `TARGET_USERNAME`, and `TARGET_PASSWORD`. Never read any other name with `process.env` (such as `INVALID_PASSWORD` or `USER_EMAIL`); it is never set. Write every other value, such as a wrong password, an unknown email, or form input, as a literal in the script, taken from the test case's test data.
- Wait with `await driver.wait(until.elementLocated(...), 15000)` and `until.elementIsVisible(...)`.
- Assert with Node's `assert` module.
- Do not take or save screenshots; the platform does.

## Allowed modules only
`require('selenium-webdriver')` (use only `By`, `Key`, `until`, `Select`, `WebElement`, `error`), `require('assert')` or `require('node:assert')`, and the Mocha globals `describe`, `it`, `before`, `after`, `beforeEach`, `afterEach`.
Never use `fs`, `child_process`, `net`, `http`, `eval`, `Function`, `import()`, `process` other than `process.env.TARGET_URL`, `process.env.TARGET_USERNAME` and `process.env.TARGET_PASSWORD`. A script that does is refused before it runs.

## Shape
```
const { By, Key, until } = require('selenium-webdriver');
const assert = require('assert');

const BASE_URL = process.env.TARGET_URL || '';

describe('Title of the case', function () {
  it('title of the case', async function () {
    await driver.get(BASE_URL);
    ...
  });
});
```
