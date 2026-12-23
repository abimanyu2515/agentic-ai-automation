// Platform harness for Selenium JavaScript scripts (spec 0029).
//
// Mocha loads it with --require before the script. Written by the platform,
// never by a model, so the script rules do not apply to it. It builds the
// browser for each test and hands it to the script as the global `driver`,
// takes a screenshot after each navigation, click, and typed value, and one
// more when a test fails. Screenshots go to `screenshots/` in the run folder,
// which is the working folder of the run. On a failure it also saves the page's
// elements to `failure-page.json`, for script repair, using the platform's
// element extractor, which never reads a field's value.

const fs = require('fs');
const path = require('path');
const { Builder, WebDriver, WebElement } = require('selenium-webdriver');
const chrome = require('selenium-webdriver/chrome');

const RUN_DIR = process.env.SELENIUM_RUN_DIR || process.cwd();
const SHOTS = path.join(RUN_DIR, 'screenshots');
const HEADLESS = process.env.SELENIUM_HEADLESS !== '0';
const DRIVER_START_MS = 120000;

let current = null;
let step = 0;

const clean = (text) => text.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '') || 'step';

async function shot(label, name) {
  if (!current) return;
  if (!name) {
    step += 1;
    name = `step-${String(step).padStart(2, '0')}-${clean(label)}.png`;
  }
  try {
    await new Promise((resolve) => setTimeout(resolve, 300));
    const data = await current.takeScreenshot();
    fs.mkdirSync(SHOTS, { recursive: true });
    fs.writeFileSync(path.join(SHOTS, name), data, 'base64');
    console.log(`[Timeline] Screenshot: ${name}`);
  } catch {
    // A screenshot never fails the test.
  }
}

async function failurePage() {
  const extractor = process.env.SELENIUM_EXTRACTOR;
  if (!current || !extractor) return;
  try {
    const source = fs.readFileSync(extractor, 'utf8');
    const snapshot = await current.executeScript(`return (\n${source}\n)(arguments[0]);`, { maxElements: 300 });
    if (snapshot && typeof snapshot === 'object') {
      fs.writeFileSync(path.join(RUN_DIR, 'failure-page.json'), JSON.stringify([snapshot]));
    }
  } catch {
    // The failure page is evidence only; it never fails the test.
  }
}

function wrap(proto, method, label) {
  const original = proto[method];
  proto[method] = async function wrapped(...args) {
    const result = await original.apply(this, args);
    await shot(label);
    return result;
  };
}

wrap(WebDriver.prototype, 'get', 'goto');
wrap(WebElement.prototype, 'click', 'click');
wrap(WebElement.prototype, 'sendKeys', 'fill');
wrap(WebElement.prototype, 'clear', 'clear');

function options() {
  const chosen = new chrome.Options();
  if (HEADLESS) chosen.addArguments('--headless=new');
  chosen.addArguments('--window-size=1280,800', '--disable-dev-shm-usage', '--no-first-run', '--no-default-browser-check');
  return chosen;
}

exports.mochaHooks = {
  async beforeEach() {
    this.timeout(DRIVER_START_MS);
    current = await new Builder().forBrowser('chrome').setChromeOptions(options()).build();
    global.driver = current;
  },
  async afterEach() {
    this.timeout(DRIVER_START_MS);
    if (this.currentTest && this.currentTest.state === 'failed') {
      await shot('failure', 'failure.png');
      await failurePage();
    }
    const finished = current;
    current = null;
    global.driver = undefined;
    if (finished) {
      try {
        await finished.quit();
      } catch {
        // Already gone.
      }
    }
  },
};
