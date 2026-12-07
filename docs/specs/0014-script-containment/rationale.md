# Rationale: script containment

## Why an allowlist for the environment

A list of secrets to remove goes out of date as soon as someone adds a new key to `.env`. A list of names to keep does not. `playwright.env_passthrough` covers a setup that needs one more name.

## Why one scanner in JavaScript

Scripts are TypeScript, the workspace already ships the TypeScript compiler, and the workspace engine needs the check inside its own process. A second copy of the rules in Python would drift. Python starts Node for each new script and caches the result.

## Why parse instead of match text

The engine's old check was four regular expressions. `node:fs` and `["constructor"]` got past them. The scanner resolves each name, so a name that only looks declared, such as `declare const process`, is still treated as the real global.

## Why an unknown name is not a violation

A variable the script forgot to declare is an ordinary mistake. It fails at run time as a `ReferenceError`, and self healing can repair it. Only names that really exist in Node are refused.

## Why a run time check too

`row[field]` is common in data driven scripts, and its name is not known until the script runs. Refusing it would break good scripts. Allowing it would let a script build the word `constructor` from pieces. The check is one self contained expression because `page.evaluate()` sends functions to the browser, where a shared helper does not exist.

## Limits

This is not a full sandbox. A script still runs as the server's user, still holds the test login, and can open any address from the browser. A `file:` address built at run time from variables is not caught. A container is the next step for full isolation.
