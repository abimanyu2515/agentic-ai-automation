// Platform harness for Selenium C# scripts (spec 0029).
//
// Copied next to the script for each run. Written by the platform, never by a
// model, so the script rules don't apply to it. Supplies `Driver` (Chrome,
// headless from settings, 1280x800) to each test, a screenshot after each
// navigation, click, and typed value, one more when a test fails, and quits
// the browser after each test. On a failure it also saves the page's elements
// to `failure-page.json`, for script repair, using the platform's element
// extractor, which never reads a field's value.

using System;
using System.IO;
using System.Threading;
using NUnit.Framework;
using NUnit.Framework.Interfaces;
using OpenQA.Selenium;
using OpenQA.Selenium.Chrome;
using OpenQA.Selenium.Support.Events;

namespace Harness;

public abstract class SeleniumTest
{
    private static readonly string Shots =
        Environment.GetEnvironmentVariable("SELENIUM_SCREENSHOTS_DIR") ?? Path.Combine(Directory.GetCurrentDirectory(), "screenshots");
    private static int _step;
    private ChromeDriver _raw;

    /// <summary>The browser for the current test, supplied by the platform.</summary>
    protected IWebDriver Driver { get; private set; }

    [SetUp]
    public void StartBrowser()
    {
        var options = new ChromeOptions();
        if (Environment.GetEnvironmentVariable("SELENIUM_HEADLESS") != "0")
        {
            options.AddArgument("--headless=new");
        }
        options.AddArguments("--window-size=1280,800", "--disable-dev-shm-usage", "--no-first-run", "--no-default-browser-check");
        _raw = new ChromeDriver(options);
        var firing = new EventFiringWebDriver(_raw);
        firing.Navigated += (_, _) => Shot("goto", null);
        firing.ElementClicked += (_, _) => Shot("click", null);
        firing.ElementValueChanged += (_, _) => Shot("fill", null);
        Driver = firing;
    }

    [TearDown]
    public void StopBrowser()
    {
        if (TestContext.CurrentContext.Result.Outcome.Status == TestStatus.Failed)
        {
            Shot("failure", "failure.png");
            FailurePage();
        }
        try
        {
            _raw?.Quit();
        }
        catch (WebDriverException)
        {
            // The browser is already gone.
        }
        _raw = null;
        Driver = null;
    }

    private void FailurePage()
    {
        var extractor = Environment.GetEnvironmentVariable("SELENIUM_EXTRACTOR");
        var runDir = Environment.GetEnvironmentVariable("SELENIUM_RUN_DIR");
        if (_raw == null || string.IsNullOrEmpty(extractor) || string.IsNullOrEmpty(runDir))
        {
            return;
        }
        try
        {
            var source = File.ReadAllText(extractor);
            var options = new System.Collections.Generic.Dictionary<string, object> { ["maxElements"] = 300 };
            if (_raw.ExecuteScript("return JSON.stringify([(\n" + source + "\n)(arguments[0])]);", options) is string json)
            {
                File.WriteAllText(Path.Combine(runDir, "failure-page.json"), json);
            }
        }
        catch (Exception)
        {
            // The failure page is evidence only; it never fails the test.
        }
    }

    private void Shot(string label, string name)
    {
        if (_raw == null)
        {
            return;
        }
        name ??= $"step-{Interlocked.Increment(ref _step):00}-{label}.png";
        try
        {
            Directory.CreateDirectory(Shots);
            Thread.Sleep(300);
            _raw.GetScreenshot().SaveAsFile(Path.Combine(Shots, name));
            TestContext.Progress.WriteLine($"[Timeline] Screenshot: {name}");
        }
        catch (Exception)
        {
            // A screenshot never fails a test.
        }
    }
}
