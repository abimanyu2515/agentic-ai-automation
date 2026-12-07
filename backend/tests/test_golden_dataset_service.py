"""GoldenDatasetService: parsing golden test cases and scoring generated ones.

PDF reading is the file boundary, so parsing is driven through the text the
PDF reader would hand over (`_extract_test_cases`)."""

import pytest

from backend.services.golden_dataset_service import GoldenDatasetService

GOLDEN_TEXT = (
    "TC-1 To verify the user can log in with valid credentials. "
    "1. Open the login page. 2. Enter a valid username and password. 3. Click the login button. "
    "The dashboard should be displayed. "
    "TC-2 To verify an error appears for a wrong password. "
    "1. Open the login page. 2. Enter a wrong password. "
    "An error message should be shown."
)

LOGIN_CASE = {
    "test_case_ref_id": "TC-1",
    "title": "To verify the user can log in with valid credentials",
    "steps": [
        "1. Open the login page.",
        "2. Enter a valid username and password.",
        "3. Click the login button.",
    ],
    "expected_result": "should be displayed.",
}


@pytest.fixture
def empty_service(tmp_path):
    return GoldenDatasetService(str(tmp_path / "missing.pdf"))


@pytest.fixture
def service(empty_service):
    empty_service._extract_test_cases(GOLDEN_TEXT)
    return empty_service


# ------------------------------------------------------------------ parsing


def test_a_missing_pdf_leaves_the_golden_dataset_empty(empty_service):
    assert empty_service.get_golden_test_cases() == []


def test_each_tc_block_becomes_one_golden_test_case(service):
    assert [gtc["ref_id"] for gtc in service.get_golden_test_cases()] == ["TC-1", "TC-2"]


def test_the_objective_sentence_becomes_the_title(service):
    first = service.get_golden_test_cases()[0]
    assert first["title"] == "To verify the user can log in with valid credentials"


def test_numbered_sentences_become_steps(service):
    first = service.get_golden_test_cases()[0]
    assert first["steps"] == LOGIN_CASE["steps"]


def test_the_first_expectation_keyword_sentence_becomes_the_expected_result(service):
    first = service.get_golden_test_cases()[0]
    assert first["expected_result"].lower().startswith("should")


def test_steps_are_capped_at_ten(empty_service):
    steps = " ".join(f"{n}. Perform action number {n}." for n in range(1, 15))
    empty_service._extract_test_cases(f"TC-7 To verify many steps. {steps}")

    assert len(empty_service.get_golden_test_cases()[0]["steps"]) == 10


def test_text_without_tc_ids_yields_no_golden_cases(empty_service):
    empty_service._extract_test_cases("A cover page with no test cases at all.")

    assert empty_service.get_golden_test_cases() == []


# --------------------------------------------------------------- similarity


@pytest.mark.parametrize("left, right", [("", "text"), ("text", ""), ("", "")])
def test_similarity_is_zero_when_either_text_is_empty(empty_service, left, right):
    assert empty_service.calculate_similarity(left, right) == 0.0


def test_similarity_ignores_letter_case(empty_service):
    assert empty_service.calculate_similarity("Open The Page", "open the page") == 1.0


# --------------------------------------------------------------- comparison


def test_a_case_with_the_same_ref_id_matches_that_golden_case(service):
    result = service.compare_test_case(LOGIN_CASE)

    assert result["match_found"] is True
    assert result["golden_test_case"]["ref_id"] == "TC-1"


def test_scores_are_percentages_between_zero_and_one_hundred(service):
    result = service.compare_test_case(LOGIN_CASE)

    for key in ("similarity_percentage", "title_similarity", "steps_similarity", "expected_result_similarity"):
        assert 0.0 <= result[key] <= 100.0


def test_identical_title_and_steps_score_full_marks_on_those_parts(service):
    result = service.compare_test_case(LOGIN_CASE)

    assert result["title_similarity"] == 100.0
    assert result["steps_similarity"] == 100.0


def test_a_generated_ref_id_falls_back_to_matching_by_content(service):
    generated = {**LOGIN_CASE, "test_case_ref_id": "US01-TC05"}

    result = service.compare_test_case(generated)

    assert result["match_found"] is True
    assert result["golden_test_case"]["ref_id"] == "TC-1"


def test_content_matching_picks_the_closest_golden_case(service):
    generated = {
        "test_case_ref_id": "US02-TC01",
        "title": "To verify an error appears for a wrong password",
        "steps": ["1. Open the login page.", "2. Enter a wrong password."],
        "expected_result": "An error message should be shown.",
    }

    assert service.compare_test_case(generated)["golden_test_case"]["ref_id"] == "TC-2"


def test_unrelated_content_finds_no_match(service):
    unrelated = {
        "test_case_ref_id": "US09-TC01",
        "title": "Zzz",
        "steps": ["qqq xxx"],
        "expected_result": "",
    }

    assert service.compare_test_case(unrelated) == {
        "match_found": False,
        "similarity_percentage": 0.0,
        "details": "No matching golden test case found",
    }


def test_a_case_without_any_ref_id_finds_no_match(service):
    no_ref = {**LOGIN_CASE, "test_case_ref_id": None}

    assert service.compare_test_case(no_ref)["match_found"] is False


def test_an_empty_golden_dataset_never_matches(empty_service):
    assert empty_service.compare_test_case(LOGIN_CASE)["match_found"] is False


def test_a_shorter_generated_case_scores_lower_on_steps(service):
    shorter = {**LOGIN_CASE, "steps": LOGIN_CASE["steps"][:1]}

    assert service.compare_test_case(shorter)["steps_similarity"] < 100.0
