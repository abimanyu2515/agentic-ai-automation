"""Golden dataset stores (spec 0023): the contract every `GoldenRepository`
keeps, run against the in memory store, the JSON file store, and the SQL store
on a throwaway SQLite file. Then the JSON file's own safety rules.

The contract: reads never cross projects (AC-1), `mutate` saves all or
nothing (AC-9, AC-11), and deleting a golden case keeps the scores that
pointed at it but drops the link (AC-19)."""

from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.models.ai_provenance import AIProvenance
from backend.models.golden import GoldenScore, GoldenSource, GoldenTestCase, GoldenVerdict
from backend.repository import golden_repository as golden_module
from backend.repository.golden_repository import InMemoryGoldenRepository, JsonGoldenRepository

A, B = uuid4(), uuid4()


def _case(project_id, ref="TC-1", title="Login works", **extra):
    return GoldenTestCase(project_id=project_id, ref_id=ref, title=title, steps=["Open the login page", "Submit"],
                          expected_result="Dashboard shows", source=GoldenSource.UPLOAD, **extra)


def _score(project_id, golden=None, score=90.0, test_case_id=None):
    return GoldenScore(test_case_id=test_case_id or uuid4(), project_id=project_id, score=score,
                       verdict=GoldenVerdict.MATCH if score >= 80 else GoldenVerdict.NO_MATCH, reason="Same flow",
                       golden_test_case_id=golden.id if golden else None,
                       golden_ref_id=golden.ref_id if golden else None,
                       golden_title=golden.title if golden else None,
                       test_case_hash="h", golden_set_fingerprint="fp")


def _replace_with(new_cases, result=None):
    return lambda current: (new_cases, result)


def _sql_store(tmp_path, monkeypatch):
    from backend.database import request_session
    from backend.database.db import Base
    from backend.database.db_models import ProjectDB
    from backend.repository.postgres_golden_repository import PostgresGoldenRepository

    engine = create_engine(f"sqlite:///{tmp_path / 'golden.db'}")
    names = ("users", "projects", "releases", "golden_test_cases", "golden_scores")
    tables = [Base.metadata.tables[name] for name in names]
    # PostgreSQL partial indexes on these tables do not compile on SQLite and are not under test.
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
    with sessionmaker(bind=engine)() as session:
        session.add_all([ProjectDB(id=A, name="a", description="d"), ProjectDB(id=B, name="b", description="d")])
        session.commit()
    return PostgresGoldenRepository(), engine


@pytest.fixture(params=["memory", "json", "sql"])
def repo(request, tmp_path, monkeypatch):
    if request.param == "memory":
        yield InMemoryGoldenRepository()
    elif request.param == "json":
        yield JsonGoldenRepository(path=tmp_path / "golden_store.json")
    else:
        store, engine = _sql_store(tmp_path, monkeypatch)
        yield store
        engine.dispose()


# ---------------------------------------------------------------- reads (AC-1)


# covers: AC-1
def test_list_cases_returns_only_this_projects_cases_ordered_by_ref_id(repo):
    repo.mutate(A, _replace_with([_case(A, "tc-3"), _case(A, "TC-1"), _case(A, "Tc-2")]))
    repo.mutate(B, _replace_with([_case(B, "TC-0")]))

    assert [c.ref_id for c in repo.list_cases(A)] == ["TC-1", "Tc-2", "tc-3"]
    assert [c.ref_id for c in repo.list_cases(B)] == ["TC-0"]


def test_a_project_without_golden_cases_lists_nothing(repo):
    assert repo.list_cases(A) == []
    assert repo.list_scores(A) == []


# covers: AC-1
def test_get_case_of_another_project_is_none(repo):
    case = _case(A)
    repo.mutate(A, _replace_with([case]))

    assert repo.get_case(A, case.id).title == "Login works"
    assert repo.get_case(B, case.id) is None
    assert repo.get_case(A, uuid4()) is None


def test_a_case_round_trips_every_field(repo):
    provenance = AIProvenance(model="gpt-test", role="golden_extract", prompts=["extract.md"])
    case = _case(A, preconditions=["Signed out"], source_ref="plan.docx", created_by="pm@example.com",
                 ai_provenance={"content": provenance})
    repo.mutate(A, _replace_with([case]))

    stored = repo.get_case(A, case.id)

    assert stored.model_dump() == case.model_dump()


def test_changing_a_returned_case_does_not_change_the_store(repo):
    case = _case(A)
    repo.mutate(A, _replace_with([case]))

    repo.get_case(A, case.id).steps.append("Sneaky")
    repo.list_cases(A)[0].steps.append("Sneaky")

    assert repo.get_case(A, case.id).steps == ["Open the login page", "Submit"]


# ---------------------------------------------------------------- mutate (AC-9, AC-11)


def test_mutate_hands_the_current_set_and_returns_the_functions_result(repo):
    first = _case(A, "TC-1")
    repo.mutate(A, _replace_with([first]))
    seen = []

    def add_one(current):
        seen.extend(c.id for c in current)
        return current + [_case(A, "TC-2")], "added"

    assert repo.mutate(A, add_one) == "added"
    assert seen == [first.id]
    assert [c.ref_id for c in repo.list_cases(A)] == ["TC-1", "TC-2"]


def test_mutate_updates_kept_cases_and_deletes_missing_ones(repo):
    keep, drop = _case(A, "TC-1"), _case(A, "TC-2")
    repo.mutate(A, _replace_with([keep, drop]))

    edited = keep.model_copy(update={"title": "Edited"})
    repo.mutate(A, _replace_with([edited]))

    assert [(c.id, c.title) for c in repo.list_cases(A)] == [(keep.id, "Edited")]
    assert repo.get_case(A, drop.id) is None


# covers: AC-9
def test_a_function_that_raises_saves_nothing(repo):
    case = _case(A)
    repo.mutate(A, _replace_with([case]))

    def boom(current):
        raise RuntimeError("cap reached")

    with pytest.raises(RuntimeError):
        repo.mutate(A, boom)

    assert [c.id for c in repo.list_cases(A)] == [case.id]


# covers: AC-1
def test_mutate_refuses_a_case_of_another_project_and_saves_nothing(repo):
    case = _case(A)
    repo.mutate(A, _replace_with([case]))

    with pytest.raises(ValueError, match="another project"):
        repo.mutate(A, _replace_with([_case(A, "TC-2"), _case(B, "TC-3")]))

    assert [c.id for c in repo.list_cases(A)] == [case.id]
    assert repo.list_cases(B) == []


@pytest.mark.parametrize("second_ref", ["TC-1", "tc-1", " TC-1 "])
def test_mutate_refuses_duplicate_ref_ids_ignoring_case_and_spaces(repo, second_ref):
    with pytest.raises(ValueError, match="unique"):
        repo.mutate(A, _replace_with([_case(A, "TC-1"), _case(A, second_ref)]))

    assert repo.list_cases(A) == []


def test_the_same_ref_id_may_live_in_two_projects(repo):
    repo.mutate(A, _replace_with([_case(A, "TC-1")]))
    repo.mutate(B, _replace_with([_case(B, "TC-1")]))

    assert [c.ref_id for c in repo.list_cases(A)] == ["TC-1"]
    assert [c.ref_id for c in repo.list_cases(B)] == ["TC-1"]


def test_two_kept_cases_can_swap_ref_ids_in_one_mutate(repo):
    one, two = _case(A, "TC-1", title="One"), _case(A, "TC-2", title="Two")
    repo.mutate(A, _replace_with([one, two]))

    repo.mutate(A, _replace_with([one.model_copy(update={"ref_id": "TC-2"}),
                                  two.model_copy(update={"ref_id": "TC-1"})]))

    assert [(c.ref_id, c.title) for c in repo.list_cases(A)] == [("TC-1", "Two"), ("TC-2", "One")]


# covers: AC-10
def test_a_replace_can_bring_back_a_deleted_ref_id(repo):
    repo.mutate(A, _replace_with([_case(A, "TC-1", title="Old")]))

    fresh = _case(A, "TC-1", title="New")
    repo.mutate(A, _replace_with([fresh]))

    assert [(c.id, c.title) for c in repo.list_cases(A)] == [(fresh.id, "New")]


def test_mutate_on_one_project_leaves_the_other_untouched(repo):
    other = _case(B, "TC-1")
    repo.mutate(B, _replace_with([other]))

    repo.mutate(A, _replace_with([_case(A, "TC-1")]))
    repo.mutate(A, _replace_with([]))

    assert [c.id for c in repo.list_cases(B)] == [other.id]


# ---------------------------------------------------------------- scores (AC-19)


def test_save_score_inserts_then_replaces_the_score_of_one_test_case(repo):
    test_case_id = uuid4()
    repo.save_score(_score(A, score=90, test_case_id=test_case_id))
    repo.save_score(_score(A, score=40, test_case_id=test_case_id))

    scores = repo.list_scores(A)

    assert [(s.test_case_id, s.score, s.verdict) for s in scores] == [(test_case_id, 40, GoldenVerdict.NO_MATCH)]


# covers: AC-1
def test_scores_are_listed_per_project(repo):
    repo.save_score(_score(A))
    repo.save_score(_score(B))

    assert len(repo.list_scores(A)) == 1
    assert len(repo.list_scores(B)) == 1


def test_a_score_round_trips_its_provenance(repo):
    golden = _case(A)
    repo.mutate(A, _replace_with([golden]))
    score = _score(A, golden).model_copy(update={"ai_provenance": {"score": AIProvenance(model="judge")}})

    repo.save_score(score)

    stored = repo.list_scores(A)[0]
    assert stored.ai_provenance["score"].model == "judge"
    assert (stored.golden_test_case_id, stored.golden_ref_id) == (golden.id, "TC-1")


def test_delete_score_removes_only_that_score_and_ignores_an_unknown_id(repo):
    gone, kept = _score(A), _score(A)
    repo.save_score(gone)
    repo.save_score(kept)

    repo.delete_score(gone.test_case_id)
    repo.delete_score(uuid4())

    assert [s.test_case_id for s in repo.list_scores(A)] == [kept.test_case_id]


# covers: AC-19
def test_deleting_a_golden_case_keeps_its_scores_but_drops_the_link(repo):
    golden, other = _case(A, "TC-1"), _case(A, "TC-2")
    repo.mutate(A, _replace_with([golden, other]))
    unlinked, linked = _score(A, golden), _score(A, other)
    repo.save_score(unlinked)
    repo.save_score(linked)

    repo.mutate(A, _replace_with([other]))

    scores = {s.test_case_id: s for s in repo.list_scores(A)}
    assert scores[unlinked.test_case_id].golden_test_case_id is None
    # The copies stay, so the hover can still name what it matched.
    assert (scores[unlinked.test_case_id].golden_ref_id, scores[unlinked.test_case_id].golden_title) == \
        ("TC-1", "Login works")
    assert scores[linked.test_case_id].golden_test_case_id == other.id


def test_delete_for_project_removes_its_cases_and_scores_only(repo):
    repo.mutate(A, _replace_with([_case(A)]))
    repo.mutate(B, _replace_with([_case(B)]))
    repo.save_score(_score(A))
    repo.save_score(_score(B))

    repo.delete_for_project(A)

    assert repo.list_cases(A) == [] and repo.list_scores(A) == []
    assert len(repo.list_cases(B)) == 1 and len(repo.list_scores(B)) == 1


# ---------------------------------------------------------------- in memory and JSON only


@pytest.mark.parametrize("kind", ["memory", "json"])
def test_a_case_id_already_used_by_another_project_is_refused(kind, tmp_path):
    store = InMemoryGoldenRepository() if kind == "memory" else JsonGoldenRepository(path=tmp_path / "g.json")
    case = _case(B)
    store.mutate(B, _replace_with([case]))

    with pytest.raises(ValueError, match="another project"):
        store.mutate(A, _replace_with([case.model_copy(update={"project_id": A})]))

    assert store.list_cases(A) == []
    assert store.get_case(B, case.id) is not None


# ---------------------------------------------------------------- JSON file


def test_the_json_store_survives_a_new_instance(tmp_path):
    path = tmp_path / "golden_store.json"
    case = _case(A)
    JsonGoldenRepository(path=path).mutate(A, _replace_with([case]))
    JsonGoldenRepository(path=path).save_score(_score(A, case))

    reopened = JsonGoldenRepository(path=path)

    assert [c.id for c in reopened.list_cases(A)] == [case.id]
    assert reopened.list_scores(A)[0].golden_test_case_id == case.id


def test_a_missing_or_blank_json_file_reads_as_empty(tmp_path):
    path = tmp_path / "golden_store.json"
    assert JsonGoldenRepository(path=path).list_cases(A) == []

    path.write_text("   \n", encoding="utf-8")

    assert JsonGoldenRepository(path=path).list_cases(A) == []


def test_a_damaged_json_file_raises_and_is_never_overwritten(tmp_path):
    path = tmp_path / "golden_store.json"
    path.write_text('{"cases": {', encoding="utf-8")
    store = JsonGoldenRepository(path=path)

    with pytest.raises(ValueError):
        store.list_cases(A)
    with pytest.raises(ValueError):
        store.mutate(A, _replace_with([_case(A)]))

    assert path.read_text(encoding="utf-8") == '{"cases": {'


def test_the_json_store_creates_its_folder_and_leaves_no_temp_files(tmp_path):
    path = tmp_path / "nested" / "golden_store.json"

    JsonGoldenRepository(path=path).mutate(A, _replace_with([_case(A)]))

    assert [p.name for p in path.parent.iterdir()] == ["golden_store.json"]


# ---------------------------------------------------------------- provider choice


@pytest.mark.parametrize("provider, expected", [("json", "JsonGoldenRepository"),
                                                ("postgres", "PostgresGoldenRepository")])
def test_the_active_store_follows_the_repository_provider(provider, expected, monkeypatch):
    from backend.config import settings as settings_module

    settings = settings_module.get_settings().model_copy(deep=True)
    settings.repository.provider = provider
    monkeypatch.setattr(settings_module, "get_settings", lambda: settings)
    golden_module.set_golden_repository(None)
    try:
        assert type(golden_module.get_golden_repository()).__name__ == expected
    finally:
        golden_module.set_golden_repository(None)
