# Selenium in Java (JUnit 5)

Write this test case as Selenium WebDriver in Java with JUnit 5 instead of Playwright. These rules override any Playwright instruction above.

## Harness (spec 0029)
- Write one public class with no `package` line. Annotate it with `@ExtendWith(SeleniumHarness.class)` and `import harness.SeleniumHarness;`.
- The platform supplies the browser as a test method parameter: `@Test void login(WebDriver driver)`. Never create a driver: do not use `new ChromeDriver`, `RemoteWebDriver`, `ChromeOptions`, `ChromeDriverService`, `System.setProperty`, or `driver.quit()`.
- Read the site address with `System.getenv("TARGET_URL")` and navigate with `driver.get(baseUrl)`.
- For a valid login use `System.getenv("TARGET_USERNAME")` and `System.getenv("TARGET_PASSWORD")`, with no fallback values.
- The run sets only three variables: `TARGET_URL`, `TARGET_USERNAME`, and `TARGET_PASSWORD`. Never read any other name with `System.getenv` (such as `INVALID_PASSWORD` or `USER_EMAIL`); it is never set. Write every other value, such as a wrong password, an unknown email, or form input, as a literal in the script, taken from the test case's test data.
- Wait with `new WebDriverWait(driver, Duration.ofSeconds(15)).until(ExpectedConditions....)`.
- Assert with `org.junit.jupiter.api.Assertions`.
- Do not take or save screenshots; the platform does.

## Allowed imports only
Import each type by name; the only `*` imports allowed are `import static org.junit.jupiter.api.Assertions.*;`, `Assumptions.*`, and `ExpectedConditions.*`.
- Selenium: `org.openqa.selenium.` `By`, `WebDriver`, `WebElement`, `Keys`, `Alert`, `Cookie`, `Dimension`, `JavascriptExecutor`, `WindowType`, and the exceptions (`TimeoutException`, `NoSuchElementException`, `StaleElementReferenceException`, `WebDriverException`, ...); `org.openqa.selenium.support.ui.` `WebDriverWait`, `FluentWait`, `ExpectedConditions`, `Select`; `org.openqa.selenium.interactions.Actions`.
- JUnit: `org.junit.jupiter.api.` `Test`, `BeforeEach`, `AfterEach`, `DisplayName`, `Disabled`, `Tag`, `Assertions`, `Assumptions`, and `org.junit.jupiter.api.extension.ExtendWith`; `harness.SeleniumHarness`.
- Java: `java.time.Duration`, `java.util.` collections (`List`, `ArrayList`, `Map`, `HashMap`, `Set`, `Arrays`, `Optional`, `Random`, `UUID`), `java.util.regex.Pattern`, `java.util.stream.Collectors`.
Never write a fully qualified name such as `java.io.File` in code. Never use `java.io`, `java.nio`, `java.net`, `java.lang.reflect`, `Class`, `.class` (except in `@ExtendWith(SeleniumHarness.class)`), `getClass()`, `Runtime`, `ProcessBuilder`, `Thread`, `ClassLoader`, `System` other than `System.getenv` and `System.out.println`, `TakesScreenshot`, `OutputType`, or `org.openqa.selenium.remote`. A script that does is refused before it runs.

## Shape
```
import harness.SeleniumHarness;
import java.time.Duration;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.openqa.selenium.By;
import org.openqa.selenium.WebDriver;
import org.openqa.selenium.support.ui.ExpectedConditions;
import org.openqa.selenium.support.ui.WebDriverWait;
import static org.junit.jupiter.api.Assertions.assertTrue;

@ExtendWith(SeleniumHarness.class)
public class TitleOfTheCaseTest {
    @Test
    void titleOfTheCase(WebDriver driver) {
        String baseUrl = System.getenv("TARGET_URL");
        driver.get(baseUrl);
        ...
    }
}
```
