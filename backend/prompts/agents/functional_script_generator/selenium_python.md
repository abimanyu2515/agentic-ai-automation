# Selenium in Python (pytest)

Write this test case as Selenium WebDriver in Python with pytest instead of Playwright. These rules override any Playwright instruction above.

## Harness (spec 0029)
- The platform supplies the browser. Take the pytest fixture `driver` as a test function argument: `def test_login(driver):`. Never create a driver, never call `webdriver.Chrome(...)`, `quit()`, or set driver options, services, or paths.
- Read the site address with `BASE_URL = os.environ.get("TARGET_URL", "")` and navigate with `driver.get(BASE_URL)`.
- For a valid login use `os.environ.get("TARGET_USERNAME")` and `os.environ.get("TARGET_PASSWORD")`, with no fallback values.
- The run sets only three variables: `TARGET_URL`, `TARGET_USERNAME`, and `TARGET_PASSWORD`. Never read any other name with `os.environ[...]` (such as `INVALID_PASSWORD` or `USER_EMAIL`); it is never set. Write every other value, such as a wrong password, an unknown email, or form input, as a literal in the script, taken from the test case's test data.
- Wait with `WebDriverWait(driver, 15).until(EC....)`. Do not use `time.sleep` longer than 2 seconds.
- Assert with plain `assert` statements.
- Do not save screenshots or write files; the platform takes the screenshots.

## Allowed imports only
`os`, `re`, `time`, `json`, `datetime`, `random`, `string`, `math`, `typing`, `pytest`, `selenium.webdriver`, `selenium.webdriver.common.by`, `selenium.webdriver.common.keys`, `selenium.webdriver.common.action_chains`, `selenium.common.exceptions`, `selenium.webdriver.support.ui`, `selenium.webdriver.support.select`, `selenium.webdriver.support.expected_conditions`, `selenium.webdriver.support.wait`.
Never use `open`, `exec`, `eval`, `__import__`, `getattr`, `subprocess`, sockets, or any `os` function other than `os.environ` and `os.getenv`. A script that does is refused before it runs.

## Shape
```
import os
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

BASE_URL = os.environ.get("TARGET_URL", "")


def test_title_of_the_case(driver):
    driver.get(BASE_URL)
    ...
```
