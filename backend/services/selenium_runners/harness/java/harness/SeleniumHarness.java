package harness;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.util.Map;
import java.util.Locale;
import org.junit.jupiter.api.extension.ExtensionContext;
import org.junit.jupiter.api.extension.ParameterContext;
import org.junit.jupiter.api.extension.ParameterResolver;
import org.junit.jupiter.api.extension.TestExecutionExceptionHandler;
import org.openqa.selenium.JavascriptExecutor;
import org.openqa.selenium.OutputType;
import org.openqa.selenium.TakesScreenshot;
import org.openqa.selenium.WebDriver;
import org.openqa.selenium.WebElement;
import org.openqa.selenium.chrome.ChromeDriver;
import org.openqa.selenium.chrome.ChromeOptions;
import org.openqa.selenium.support.events.EventFiringDecorator;
import org.openqa.selenium.support.events.WebDriverListener;

/**
 * Platform harness for Selenium Java scripts (spec 0029).
 *
 * Compiled by the platform, never by a model, so the script rules don't apply
 * to it. Supplies a `WebDriver` parameter (Chrome, headless from settings,
 * 1280x800), a screenshot after each navigation, click, and typed value, one
 * more when a test fails, and quits the browser after each test. On a failure
 * it also saves the page's elements to `failure-page.json`, for script repair,
 * using the platform's element extractor, which never reads a field's value.
 */
public final class SeleniumHarness implements ParameterResolver, TestExecutionExceptionHandler {

    private static final ExtensionContext.Namespace NAMESPACE = ExtensionContext.Namespace.create(SeleniumHarness.class);
    private static final Path SHOTS = Paths.get("screenshots");
    private static int step;

    /** Quits the browser when JUnit closes the test's store, after the failure screenshot. */
    private static final class Browser implements ExtensionContext.Store.CloseableResource, AutoCloseable {
        final ChromeDriver raw;
        final WebDriver decorated;

        Browser(ChromeDriver raw) {
            this.raw = raw;
            this.decorated = new EventFiringDecorator<WebDriver>(new Listener(raw)).decorate(raw);
        }

        @Override
        public void close() {
            try {
                raw.quit();
            } catch (RuntimeException ignored) {
                // The browser is already gone.
            }
        }
    }

    /** Public: Selenium calls its methods by reflection. */
    public static final class Listener implements WebDriverListener {
        private final ChromeDriver raw;

        Listener(ChromeDriver raw) {
            this.raw = raw;
        }

        @Override
        public void afterGet(WebDriver driver, String url) {
            shot(raw, "goto", null);
        }

        @Override
        public void afterTo(WebDriver.Navigation navigation, String url) {
            shot(raw, "goto", null);
        }

        @Override
        public void afterClick(WebElement element) {
            shot(raw, "click", null);
        }

        @Override
        public void afterSendKeys(WebElement element, CharSequence... keys) {
            shot(raw, "fill", null);
        }

        @Override
        public void afterClear(WebElement element) {
            shot(raw, "clear", null);
        }
    }

    @Override
    public boolean supportsParameter(ParameterContext parameter, ExtensionContext context) {
        return parameter.getParameter().getType() == WebDriver.class;
    }

    @Override
    public Object resolveParameter(ParameterContext parameter, ExtensionContext context) {
        return context.getStore(NAMESPACE).getOrComputeIfAbsent("browser", key -> start(), Browser.class).decorated;
    }

    @Override
    public void handleTestExecutionException(ExtensionContext context, Throwable throwable) throws Throwable {
        Browser browser = context.getStore(NAMESPACE).get("browser", Browser.class);
        if (browser != null) {
            shot(browser.raw, "failure", "failure.png");
            failurePage(browser.raw);
        }
        throw throwable;
    }

    private static void failurePage(ChromeDriver driver) {
        String extractor = System.getenv("SELENIUM_EXTRACTOR");
        if (extractor == null || extractor.isEmpty()) {
            return;
        }
        try {
            String source = Files.readString(Paths.get(extractor));
            Object snapshot = ((JavascriptExecutor) driver).executeScript(
                "return JSON.stringify([(\n" + source + "\n)(arguments[0])]);", Map.of("maxElements", 300));
            if (snapshot instanceof String json) {
                Files.writeString(Paths.get("failure-page.json"), json);
            }
        } catch (Exception ignored) {
            // The failure page is evidence only; it never fails the test.
        }
    }

    private static Browser start() {
        ChromeOptions options = new ChromeOptions();
        if (!"0".equals(System.getenv("SELENIUM_HEADLESS"))) {
            options.addArguments("--headless=new");
        }
        options.addArguments("--window-size=1280,800", "--disable-dev-shm-usage", "--no-first-run", "--no-default-browser-check");
        return new Browser(new ChromeDriver(options));
    }

    private static synchronized void shot(TakesScreenshot driver, String label, String name) {
        if (name == null) {
            step++;
            name = String.format(Locale.ROOT, "step-%02d-%s.png", step, label);
        }
        try {
            Files.createDirectories(SHOTS);
            Thread.sleep(300);
            Path file = driver.getScreenshotAs(OutputType.FILE).toPath();
            Files.move(file, SHOTS.resolve(name), StandardCopyOption.REPLACE_EXISTING);
            System.out.println("[Timeline] Screenshot: " + name);
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
        } catch (Exception ignored) {
            // A screenshot never fails a test.
        }
    }
}
