"""Golden dataset per project (spec 0023): parsing, row checks, import confirm,
and the repository both providers share."""

import io
import json
from uuid import uuid4

import pytest

from backend.models.ai_provenance import AIProvenance
from backend.models.golden import GoldenImportConfirm, GoldenRow, GoldenScore, GoldenSource, GoldenTestCase, GoldenVerdict
from backend.repository.golden_repository import InMemoryGoldenRepository, JsonGoldenRepository
from backend.services.golden_dataset_service import (
    GoldenCapExceeded,
    GoldenDatasetService,
    GoldenImportError,
    GoldenLimits,
    check_extension,
    check_rows,
    parse_csv,
    parse_json,
    parse_xlsx,
    read_limited,
    split_items,
)


def _service(repo=None, max_cases=2000):
    return GoldenDatasetService(repo=repo or InMemoryGoldenRepository(), limits=GoldenLimits(max_cases=max_cases))


def _row(ref_id=None, title="Login works", steps=("Open the login page",), expected="Dashboard shows"):
    return GoldenRow(ref_id=ref_id, title=title, steps=list(steps), expected_result=expected)


def _confirm(rows, mode="merge", source="upload", source_ref="cases.csv"):
    return GoldenImportConfirm(mode=mode, source=source, source_ref=source_ref, rows=rows)


# ---------------------------------------------------------------- parsing (AC-3, AC-5, AC-6)


# covers: AC-3
def test_csv_headers_match_case_insensitively_and_steps_split_by_line():
    data = "﻿ Title ,STEPS,Expected_Result,ref_id,Preconditions\n" \
           '"Login","1. Open login\n2) Type email\n- Submit","Dashboard",7,"User exists"\n'
    rows = parse_csv(data.encode("utf-8"))

    assert len(rows) == 1
    row = rows[0]
    assert row.title == "Login"
    assert row.steps == ["Open login", "Type email", "Submit"]
    assert row.preconditions == ["User exists"]
    assert row.ref_id == "7"


# covers: AC-3
def test_csv_without_a_required_column_fails_naming_the_columns():
    with pytest.raises(GoldenImportError) as exc:
        parse_csv(b"title,ref_id\nLogin,TC-1\n")
    assert exc.value.status_code == 422
    assert "steps" in exc.value.detail and "expected_result" in exc.value.detail


# covers: AC-3
def test_xlsx_reads_the_first_sheet_and_numbers_become_text():
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.append(["ref_id", "title", "steps", "expected_result"])
    sheet.append([12, "Search", "Type a word\nPress enter", "Results show"])
    other = book.create_sheet("Ignored")
    other.append(["nothing", "here"])
    buffer = io.BytesIO()
    book.save(buffer)

    rows = parse_xlsx(buffer.getvalue())

    assert [(r.ref_id, r.title, r.steps) for r in rows] == [("12", "Search", ["Type a word", "Press enter"])]


# covers: AC-6
@pytest.mark.parametrize("wrap", [lambda cases: cases, lambda cases: {"cases": cases}])
def test_json_holds_an_array_or_a_cases_object(wrap):
    cases = [{"ref_id": "A-1", "title": "Login", "steps": ["Open", "Submit"], "expected_result": "In"}]

    rows = parse_json(json.dumps(wrap(cases)).encode("utf-8"))

    assert rows[0].steps == ["Open", "Submit"] and rows[0].ref_id == "A-1"


# covers: AC-5
def test_an_unsupported_extension_answers_415():
    with pytest.raises(GoldenImportError) as exc:
        check_extension("cases.txt")
    assert exc.value.status_code == 415


# covers: AC-5
def test_more_than_the_limit_answers_413_after_reading_one_byte_past_it():
    stream = io.BytesIO(b"x" * 20)
    with pytest.raises(GoldenImportError) as exc:
        read_limited(stream, 10)
    assert exc.value.status_code == 413
    assert stream.tell() == 11
    assert read_limited(io.BytesIO(b"x" * 10), 10) == b"x" * 10


def test_split_items_drops_blank_lines():
    assert split_items("1. a\n\n  \n2) b") == ["a", "b"]


# ---------------------------------------------------------------- row checks (AC-4)


# covers: AC-4
def test_row_checks_flag_missing_fields_long_titles_and_repeated_ref_ids():
    rows = check_rows([
        _row(ref_id="TC-1"),
        _row(ref_id=" tc-1 "),
        _row(title=""),
        _row(title="x" * 201),
        _row(steps=()),
        _row(expected=""),
    ])

    assert rows[0].errors == []
    assert rows[1].errors == ["Ref id tc-1 is used by an earlier row"]
    assert rows[2].errors == ["Title is required"]
    assert "longer than 200" in rows[3].errors[0]
    assert rows[4].errors == ["At least one step is required"]
    assert rows[5].errors == ["Expected result is required"]


# covers: AC-3, AC-4
def test_preview_stores_nothing_and_counts_valid_and_invalid_rows():
    repo = InMemoryGoldenRepository()
    data = b"title,steps,expected_result\nLogin,Open,In\n,Open,In\n"

    preview = _service(repo).preview_upload("cases.csv", data)

    assert preview.counts == {"valid": 1, "invalid": 1}
    assert preview.source_ref == "cases.csv"
    assert repo.list_cases(uuid4()) == [] and repo._cases == {}


# ---------------------------------------------------------------- confirm (AC-9, AC-11)


# covers: AC-9
def test_merge_updates_matching_ref_ids_and_adds_the_rest_with_gd_ids():
    repo = InMemoryGoldenRepository()
    service = _service(repo)
    project = uuid4()
    service.confirm(project, _confirm([_row(ref_id="TC-1", title="Old")]), "a@example.com")
    original = repo.list_cases(project)[0]
    # A promoted case keeps its source when a merge updates it.
    repo.mutate(project, lambda cases: ([cases[0].model_copy(update={"source": GoldenSource.PROMOTE})], None))

    result = service.confirm(project, _confirm([_row(ref_id="tc-1", title="New"), _row(), _row(title="")]), "b@x")

    assert result.model_dump() == {"added": 1, "updated": 1, "deleted": 0, "skipped": 1}
    cases = {c.ref_id: c for c in repo.list_cases(project)}
    assert cases["TC-1"].title == "New" and cases["TC-1"].source == GoldenSource.PROMOTE
    assert cases["TC-1"].id == original.id
    assert cases["GD-001"].source == GoldenSource.UPLOAD and cases["GD-001"].created_by == "b@x"


# covers: AC-9
def test_replace_deletes_every_case_of_the_project_only():
    repo = InMemoryGoldenRepository()
    service = _service(repo)
    a, b = uuid4(), uuid4()
    service.confirm(a, _confirm([_row(ref_id="A-1"), _row(ref_id="A-2")]), "u")
    service.confirm(b, _confirm([_row(ref_id="B-1")]), "u")

    result = service.confirm(a, _confirm([_row(ref_id="A-1", title="Fresh")], mode="replace"), "u")

    assert (result.added, result.deleted) == (1, 2)
    assert [(c.ref_id, c.title) for c in repo.list_cases(a)] == [("A-1", "Fresh")]
    assert [c.ref_id for c in repo.list_cases(b)] == ["B-1"]


# covers: AC-9
def test_auto_ref_ids_continue_after_the_highest_gd_id():
    repo = InMemoryGoldenRepository()
    service = _service(repo)
    project = uuid4()
    service.confirm(project, _confirm([_row(ref_id="GD-007")]), "u")

    service.confirm(project, _confirm([_row(), _row()]), "u")

    assert [c.ref_id for c in repo.list_cases(project)] == ["GD-007", "GD-008", "GD-009"]


# covers: AC-11
def test_a_confirm_past_the_cap_saves_nothing():
    repo = InMemoryGoldenRepository()
    service = _service(repo, max_cases=2)
    project = uuid4()
    service.confirm(project, _confirm([_row(ref_id="A")]), "u")

    with pytest.raises(GoldenCapExceeded) as exc:
        service.confirm(project, _confirm([_row(ref_id="B"), _row(ref_id="C")]), "u")

    assert exc.value.status_code == 422
    assert [c.ref_id for c in repo.list_cases(project)] == ["A"]


# covers: AC-11
def test_replace_counts_only_the_new_rows_against_the_cap():
    repo = InMemoryGoldenRepository()
    service = _service(repo, max_cases=2)
    project = uuid4()
    service.confirm(project, _confirm([_row(ref_id="A"), _row(ref_id="B")]), "u")

    result = service.confirm(project, _confirm([_row(ref_id="C"), _row(ref_id="D")], mode="replace"), "u")

    assert result.added == 2 and result.deleted == 2


# covers: AC-24
def test_provenance_is_dropped_for_a_csv_upload_and_kept_for_jira():
    repo = InMemoryGoldenRepository()
    service = _service(repo)
    project = uuid4()
    row = _row(ref_id="A")
    row.ai_provenance = {"content": AIProvenance(model="m")}

    service.confirm(project, _confirm([row]), "u")
    assert repo.list_cases(project)[0].ai_provenance == {}

    service.confirm(project, _confirm([row], mode="replace", source="jira", source_ref="project = X"), "u")
    assert repo.list_cases(project)[0].ai_provenance["content"].model == "m"


# ---------------------------------------------------------------- repository (AC-1, AC-9)


def _case(project, ref="TC-1"):
    return GoldenTestCase(project_id=project, ref_id=ref, title="t", steps=["s"], expected_result="e",
                          source=GoldenSource.MANUAL)


def _score(project, test_case_id, golden_id=None):
    return GoldenScore(test_case_id=test_case_id, project_id=project, score=90, verdict=GoldenVerdict.MATCH,
                       golden_test_case_id=golden_id, golden_ref_id="TC-1", test_case_hash="h",
                       golden_set_fingerprint="f")


def _repositories(tmp_path):
    return [InMemoryGoldenRepository(), JsonGoldenRepository(tmp_path / "golden.json")]


# covers: AC-1
def test_cases_of_another_project_are_never_returned(tmp_path):
    for repo in _repositories(tmp_path):
        a, b = uuid4(), uuid4()
        case = _case(a)
        repo.mutate(a, lambda cases: ([case], None))

        assert repo.get_case(b, case.id) is None
        assert repo.list_cases(b) == []
        assert repo.get_case(a, case.id).ref_id == "TC-1"


# covers: AC-9
def test_a_mutation_that_raises_saves_nothing(tmp_path):
    for repo in _repositories(tmp_path):
        project = uuid4()
        repo.mutate(project, lambda cases: ([_case(project)], None))

        def boom(cases):
            raise RuntimeError("insert failed")

        with pytest.raises(RuntimeError):
            repo.mutate(project, boom)
        assert [c.ref_id for c in repo.list_cases(project)] == ["TC-1"]


def test_ref_ids_stay_unique_per_project(tmp_path):
    for repo in _repositories(tmp_path):
        project = uuid4()
        with pytest.raises(ValueError):
            repo.mutate(project, lambda cases: ([_case(project, "A"), _case(project, "a")], None))


def test_deleting_a_golden_case_keeps_the_score_copies_but_drops_the_link(tmp_path):
    for repo in _repositories(tmp_path):
        project, test_case_id = uuid4(), uuid4()
        case = _case(project)
        repo.mutate(project, lambda cases: ([case], None))
        repo.save_score(_score(project, test_case_id, case.id))

        repo.mutate(project, lambda cases: ([], None))

        score = repo.list_scores(project)[0]
        assert score.golden_test_case_id is None and score.golden_ref_id == "TC-1"


def test_project_and_test_case_deletes_remove_their_data(tmp_path):
    for repo in _repositories(tmp_path):
        a, b = uuid4(), uuid4()
        repo.mutate(a, lambda cases: ([_case(a)], None))
        repo.mutate(b, lambda cases: ([_case(b)], None))
        kept, dropped = uuid4(), uuid4()
        repo.save_score(_score(a, kept))
        repo.save_score(_score(a, dropped))
        repo.save_score(_score(b, uuid4()))

        repo.delete_score(dropped)
        assert [s.test_case_id for s in repo.list_scores(a)] == [kept]

        repo.delete_for_project(a)
        assert repo.list_cases(a) == [] and repo.list_scores(a) == []
        assert len(repo.list_cases(b)) == 1 and len(repo.list_scores(b)) == 1


def test_a_damaged_json_store_raises_instead_of_reading_empty(tmp_path):
    path = tmp_path / "golden.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        JsonGoldenRepository(path).list_cases(uuid4())


def test_sql_store_matches_the_json_store(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from backend.database import request_session
    from backend.database.db import Base
    from backend.database.db_models import ProjectDB
    from backend.repository.postgres_golden_repository import PostgresGoldenRepository

    engine = create_engine(f"sqlite:///{tmp_path / 'golden.db'}")
    names = ("users", "projects", "releases", "golden_test_cases", "golden_scores")
    tables = [Base.metadata.tables[name] for name in names]
    saved = {t.name: set(t.indexes) for t in tables if not t.name.startswith("golden")}
    for table in tables:
        if table.name in saved:
            table.indexes.clear()
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for table in tables:
            if table.name in saved:
                table.indexes.update(saved[table.name])
    monkeypatch.setattr(request_session, "_session_factory", sessionmaker(bind=engine))
    a, b = uuid4(), uuid4()
    with sessionmaker(bind=engine)() as session:
        session.add_all([ProjectDB(id=a, name="a", description="d"), ProjectDB(id=b, name="b", description="d")])
        session.commit()

    repo = PostgresGoldenRepository()
    service = _service(repo)
    service.confirm(a, _confirm([_row(ref_id="TC-1"), _row(ref_id="TC-2")]), "u")
    service.confirm(b, _confirm([_row(ref_id="TC-1")]), "u")
    first = {c.ref_id: c for c in repo.list_cases(a)}

    # Replace brings back a ref id in the same transaction as the delete.
    result = service.confirm(a, _confirm([_row(ref_id="tc-2", title="Again")], mode="replace"), "u")
    assert (result.added, result.deleted) == (1, 2)
    assert [(c.ref_id, c.title) for c in repo.list_cases(a)] == [("tc-2", "Again")]
    assert repo.get_case(a, first["TC-1"].id) is None
    assert [c.ref_id for c in repo.list_cases(b)] == ["TC-1"]

    with pytest.raises(GoldenCapExceeded):
        _service(repo, max_cases=1).confirm(a, _confirm([_row(ref_id="X")]), "u")
    assert len(repo.list_cases(a)) == 1

    # Hand edits (AC-13) and promote (AC-14) go through the same SQL mutate.
    from backend.models.golden import GoldenCaseInput, GoldenPromoteRequest
    from backend.models.test_case import EvaluationStatus, TestCase

    added = service.add_case(a, GoldenCaseInput(title="By hand", steps=["S"], expected_result="E"), "u")
    assert added.ref_id == "GD-001" and added.source == GoldenSource.MANUAL
    edited = service.update_case(
        a, added.id, GoldenCaseInput(ref_id="HAND-1", title="Edited", steps=["S"], expected_result="E"), "u")
    assert repo.get_case(a, added.id).ref_id == "HAND-1" and edited.title == "Edited"
    tc = TestCase(scenario_id=uuid4(), test_case_ref_id="US01-TC01", title="Promoted", steps=["S"],
                  expected_result="E", evaluation_status=EvaluationStatus.APPROVED)
    promoted = service.promote(a, GoldenPromoteRequest(test_case_ids=[tc.id]), [tc], "u")
    assert promoted.promoted == 1
    assert {c.ref_id for c in repo.list_cases(a)} == {"tc-2", "HAND-1", "US01-TC01"}
    service.delete_case(a, added.id)
    assert repo.get_case(a, added.id) is None
    assert service.delete_all(b) == 1 and repo.list_cases(b) == []
    service.confirm(b, _confirm([_row(ref_id="TC-1")]), "u")

    test_case_id = uuid4()
    repo.save_score(_score(a, test_case_id, repo.list_cases(a)[0].id))
    repo.save_score(_score(a, test_case_id).model_copy(update={"score": 50, "verdict": GoldenVerdict.NO_MATCH}))
    assert [(s.score, s.verdict) for s in repo.list_scores(a)] == [(50, GoldenVerdict.NO_MATCH)]
    repo.delete_for_project(a)
    assert repo.list_cases(a) == [] and repo.list_scores(a) == []
    assert len(repo.list_cases(b)) == 1
    engine.dispose()


# covers: AC-13, AC-24
def test_editing_an_llm_extracted_case_keeps_its_label_marked_as_edited():
    from backend.models.golden import GoldenCaseInput

    repo = InMemoryGoldenRepository()
    project = uuid4()
    case = _case(project).model_copy(update={
        "source": GoldenSource.UPLOAD, "ai_provenance": {"content": AIProvenance(model="m")}})
    repo.mutate(project, lambda cases: ([case], None))

    _service(repo).update_case(
        project, case.id, GoldenCaseInput(title="Fixed", steps=["s"], expected_result="e"), "tester@example.com")

    saved = repo.get_case(project, case.id)
    assert saved.ai_provenance["content"].model == "m"
    assert saved.ai_provenance["content"].edited_by == "tester@example.com"
    assert saved.source == GoldenSource.UPLOAD
