"""Dataset masking and edit checks for script repair (spec 0011, AC-29 and AC-30). Pure functions."""

import pytest

from backend.agents.playwright_agent import PlaywrightAgent
from backend.services.data_driven_script import (
    DatasetLoopError,
    count_assertions,
    edit_issues,
    mask_datasets,
    restore_datasets,
)

ROWS = [
    {"id": "TD-01", "type": "positive", "data": {
        "name": "a ] b } // not a comment", "note": "it's `quoted` ${x} \"and\" /* more */",
        "username": "{{vault:TARGET_USERNAME}} run 01",
    }},
    {"id": "TD-02", "type": "boundary", "data": {"name": "", "note": "[", "username": "bob"}},
]
TEMPLATE = """import { test, expect } from '@playwright/test';
const BASE_URL = process.env.TARGET_URL || 'https://app.example.test';

test('__TEST_DATA_ID__ [__TEST_TYPE__] Save a note', async ({ page }) => {
  await page.goto(BASE_URL);
  // the user's name
  await page.getByLabel('Name').fill('__TEST_DATA_01__');
  await page.getByLabel('Note').fill('__TEST_DATA_02__');
  for (const part of ['a', 'b']) { await page.getByText(part).click(); }
  await page.getByRole('link', { name: /it's "ok" [/]/ }).click();
  await expect(page.locator(`#row-${'__TEST_DATA_01__'.length}`)).toBeVisible();
  await expect(page.getByText('Saved')).toBeVisible();
});
"""
EXPRESSIONS = {
    "__TEST_DATA_ID__": "row.id", "__TEST_TYPE__": "row.type",
    "__TEST_DATA_01__": 'row.data["name"]', "__TEST_DATA_02__": 'row.data["note"]',
}


def _script(*names):
    """Built by the real generator, so these tests follow the format it writes."""
    return PlaywrightAgent._data_driven_loop_script([
        (name, "A comment", TEMPLATE, EXPRESSIONS, ROWS) for name in names
    ])


ONE = _script("datasets")
TWO = _script("datasets", "rejectedDatasets")


@pytest.mark.parametrize("script, count", [(ONE, 1), (TWO, 2), (ONE.replace("\n", "\r\n"), 1)])
def test_rows_are_cut_out_and_put_back_exactly(script, count):
    masked = mask_datasets(script)
    assert len(masked.arrays) == count
    assert "const datasets = __DATASET_ROWS_1__;" in masked.script
    for value in ("TD-01", "not a comment", "TARGET_USERNAME", "bob"):
        assert value in script and value not in masked.script
    assert restore_datasets(masked.script, masked.arrays) == script
    assert edit_issues(script, script) == []


def test_a_hand_edited_array_with_a_type_and_single_quotes_works():
    script = ONE.replace("const datasets = [", "const datasets: Array<{ id: string }> = [\n  // 'extra ]\n  { id: 'x]', type: 'y', data: {} },")
    masked = mask_datasets(script)
    assert "x]" not in masked.script and restore_datasets(masked.script, masked.arrays) == script


def test_a_script_without_a_dataset_loop_is_unchanged():
    masked = mask_datasets(TEMPLATE)
    assert masked.script == TEMPLATE and masked.arrays == {}
    assert restore_datasets(TEMPLATE, {}) == TEMPLATE


@pytest.mark.parametrize("script", [
    ONE.replace("for (const row of datasets) {", "for (const [i, row] of datasets.entries()) {"),
    ONE.replace("for (const row of datasets) {", "for (const row of loadRows) {"),
    "datasets.forEach((row) => { test(row.id, async () => {}); });",
])
def test_a_loop_that_cannot_be_followed_is_refused(script):
    with pytest.raises(DatasetLoopError):
        mask_datasets(script)


@pytest.mark.parametrize("edit", [
    lambda s: s.replace("__DATASET_ROWS_1__", "[]"),
    lambda s: s.replace("__DATASET_ROWS_1__", "__DATASET_ROWS_2__"),
    lambda s: s + "\nconst again = __DATASET_ROWS_1__;\n",
    lambda s: s.replace("= __DATASET_ROWS_1__", "= __DATASET_ROWS_1__.slice(0, 1)"),
    lambda s: s.replace("const datasets = __DATASET_ROWS_1__", "const rows = __DATASET_ROWS_1__"),
    lambda s: s.replace("= __DATASET_ROWS_1__", "= '__DATASET_ROWS_1__'"),
])
def test_rows_are_not_put_back_into_a_changed_declaration(edit):
    masked = mask_datasets(ONE)
    with pytest.raises(DatasetLoopError):
        restore_datasets(edit(masked.script), masked.arrays)


@pytest.mark.parametrize("old, new, reason", [
    ('fill(row.data["name"])', "fill('Ann')", None),  # the field is still used in an assertion
    ('fill(row.data["note"])', "fill('Ann')", "no longer used: note"),
    ('fill(row.data["note"])', 'fill("x"); // row.data["note"]', "no longer used: note"),
    ("test.describe(row.id,", "test.describe('all',", "its own test.describe"),
    ("for (const row of datasets)", "for (const row of datasets.slice(0, 1))", "Dataset loop"),
    ("await expect(page.getByText('Saved')).toBeVisible();", "", "fewer assertions"),
    ("await expect(page.getByText('Saved')).toBeVisible();", "// await expect(page.getByText('Saved')).toBeVisible();", "fewer assertions"),
    ("await page.goto(BASE_URL);", "if (row.id === 'TD-02') await page.goto(BASE_URL);", "by id or type"),
    ("await page.goto(BASE_URL);", "await page.goto(BASE_URL); row.data[\"name\"] = 'x';", "must not change dataset values"),
    ("await page.goto(BASE_URL);", "await page.goto(BASE_URL); test.skip();", "skips"),
    ("await page.goto(BASE_URL);", "await page.goto(BASE_URL); if (!page) return;", "ends a test early"),
    ("await expect(page.getByText('Saved')).toBeVisible();", "await expect(page.getByText('Saved')).toBeVisible().catch(() => {});", "catch()"),
    ("await expect(page.getByText('Saved')).toBeVisible();", "try { await expect(page.getByText('Saved')).toBeVisible(); } catch {}", "try/catch"),
    ("await expect(page.getByText('Saved')).toBeVisible();", "expect(true).toBe(true);", "constant"),
])
def test_edits_that_would_check_less_are_reported(old, new, reason):
    assert old in ONE
    issues = edit_issues(ONE, ONE.replace(old, new, 1))
    if reason is None:
        assert issues == []
    else:
        assert any(reason in issue for issue in issues), issues


def test_assertions_are_counted_for_each_loop():
    """Moving an assertion from one loop to the other keeps the total and still fails."""
    line = "      await expect(page.getByText('Saved')).toBeVisible();\n"
    assert TWO.count(line) == 2
    first = TWO.index(line)
    second = TWO.rindex(line)
    moved = TWO[:first] + TWO[first + len(line):second] + line + TWO[second:]
    assert count_assertions(moved) == count_assertions(TWO)
    assert any("`datasets`: the test has fewer assertions" in issue for issue in edit_issues(TWO, moved))


def test_a_dropped_loop_is_reported():
    assert any("loops over the datasets" in issue for issue in edit_issues(TWO, ONE))


def test_a_normal_fix_is_accepted():
    fixed = ONE.replace("await page.goto(BASE_URL);", "await page.goto(BASE_URL);\n      await page.getByRole('button', { name: 'Accept' }).click();")
    assert edit_issues(ONE, fixed) == []
