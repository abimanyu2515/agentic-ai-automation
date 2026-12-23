# Rationale · spec 0029

## Problem

Selenium scripts were generated but could not run anywhere, and the only safety rules (spec 0014) parse TypeScript. Running a Python, Java, or C# script on the server executes arbitrary code unless something checks it first.

## Options

1. **A dispatcher with one runner per language (chosen).** The existing queue, run files, analysis, and bug reports all consume `PlaywrightRunResult`; a runner per language that returns the same model needs no change there. Each runner writes a platform harness next to the script, so screenshots and the driver are the platform's code, not the model's.
2. **Run Selenium inside the Next.js workspace.** Rejected: the engine runs scripts in the server process, the frontend rules forbid a second subprocess path there, and the engine cannot host Python, Java, or C#.
3. **Translate Selenium scripts to Playwright before running.** Rejected: the user wants Selenium in their team's language; a translation would run something other than what was reviewed and approved.

## Safety check per language

A parser based allow-list per language, the same strength as spec 0014: Python `ast`, the TypeScript compiler's parser for JavaScript, the JDK's own `javac` tree API for Java (no download), and Roslyn for C#. A deny-list of dangerous names was rejected as easy to get around. A language whose checker cannot run is not run (spec 0014's rule).

The scripts get no driver of their own: the harness supplies it, so the rules can refuse every way of building or configuring a browser (driver paths, services, remote drivers, extensions), which is where a Selenium script could otherwise start another program.

## Language from the script text

`automation_framework` is not stored by the PostgreSQL repository, and a hand edit can change the language. Reading the language from the text means the safety check and the runner always look at the same thing, and old scripts need no migration.

## Language choice

The project owns the language by default (one place to set it). Teams that mix languages turn on the per test case switch; the project list is then disabled so no one expects it to apply. A language sent by the page is ignored while the switch is off, so an old page cannot write the wrong language.
