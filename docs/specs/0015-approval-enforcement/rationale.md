# Rationale: approval enforcement

## Why the existing `approve` permission

It was already seeded and shown in the Permissions screen, but no route checked it. Using it separates writing a test from approving it. A team that wants Testers to approve can grant it there.

## Why a hand edit resets approval

Without a reset, someone can approve a harmless case and then change what it does. A field that only changes how the case is listed, such as the title, does not matter for that.

## Why generation and healing do not reset it

A script is written from the approved steps after approval, so a reset would make every case need two approvals. Healing has its own review screen, and every script still passes the safety check.

## Why a whole batch is refused

Running only the approved part would report a batch that looks complete but is not.

## Why the workspace compares the script

The workspace receives the script text from the browser. Checking only the test case ID would let any text run under an approved case.

## Why test data scenarios stay approved

They only group one data row each. An unapproved scenario would hide its test cases from the review screen. The test case is what the approval rule protects.
