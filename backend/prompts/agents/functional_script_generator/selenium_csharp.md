# Selenium in C# (NUnit)

Write this test case as Selenium WebDriver in C# with NUnit instead of Playwright. These rules override any Playwright instruction above.

## Harness (spec 0029)
- Write one public class that derives from `SeleniumTest` (`using Harness;`) and is marked `[TestFixture]`. Use no `namespace` or a file scoped `namespace GeneratedTests;`.
- The platform supplies the browser as the inherited property `Driver`, a new one for each test. Never create a driver: do not use `new ChromeDriver`, `RemoteWebDriver`, `ChromeOptions`, `ChromeDriverService`, or `Driver.Quit()`.
- Read the site address with `Environment.GetEnvironmentVariable("TARGET_URL")` and navigate with `Driver.Navigate().GoToUrl(baseUrl)`.
- For a valid login use `Environment.GetEnvironmentVariable("TARGET_USERNAME")` and `Environment.GetEnvironmentVariable("TARGET_PASSWORD")`, with no fallback values.
- The run sets only three variables: `TARGET_URL`, `TARGET_USERNAME`, and `TARGET_PASSWORD`. Never read any other name with `Environment.GetEnvironmentVariable` (such as `INVALID_PASSWORD` or `USER_EMAIL`); it is never set. Write every other value, such as a wrong password, an unknown email, or form input, as a literal in the script, taken from the test case's test data.
- Wait with `new WebDriverWait(Driver, TimeSpan.FromSeconds(15)).Until(d => ...)`.
- Assert with NUnit `Assert.That(...)`.
- Do not take or save screenshots; the platform does.

## Allowed namespaces only
`System`, `System.Linq`, `System.Collections.Generic`, `System.Text.RegularExpressions`, `NUnit.Framework`, `OpenQA.Selenium`, `OpenQA.Selenium.Support.UI`, `OpenQA.Selenium.Interactions`, `Harness`.
Write no fully qualified names such as `System.IO.File`, no `global::`, and no `using static` or `using X = ...`. Never use `System.IO`, `System.Net`, `System.Diagnostics`, `System.Reflection`, `System.Threading` (wait with `WebDriverWait` instead of `Thread.Sleep`), `typeof`, `GetType()`, `Activator`, `dynamic`, `Environment` other than `GetEnvironmentVariable`, `unsafe`, `extern`, `DllImport`, `ITakesScreenshot`, or `OpenQA.Selenium.Remote`. A script that does is refused before it runs.

## Shape
```
using System;
using Harness;
using NUnit.Framework;
using OpenQA.Selenium;
using OpenQA.Selenium.Support.UI;

[TestFixture]
public class TitleOfTheCaseTests : SeleniumTest
{
    [Test]
    public void TitleOfTheCase()
    {
        var baseUrl = Environment.GetEnvironmentVariable("TARGET_URL");
        Driver.Navigate().GoToUrl(baseUrl);
        ...
    }
}
```
