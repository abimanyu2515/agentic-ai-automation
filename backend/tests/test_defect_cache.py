"""DefectCache: the in memory Jira defect cache and its retention limit.

Covers spec 0018 AC-10 for this store: the default lifetime is the
DEFECT_CACHE_TTL_SECONDS constant that docs/compliance/retention.md names,
and entries really are dropped once that lifetime has passed.
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest

import backend.services.defect_cache as defect_cache
from backend.services.defect_cache import DEFECT_CACHE_TTL_SECONDS, DefectCache, DefectInfo

START = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)


class FrozenClock:
    """Stands in for the module's `datetime`; only `now` is used by the cache."""

    def __init__(self, at: datetime):
        self.at = at

    def now(self, tz=None):
        return self.at

    def advance(self, seconds: float) -> None:
        self.at += timedelta(seconds=seconds)


@pytest.fixture
def clock(monkeypatch):
    frozen = FrozenClock(START)
    monkeypatch.setattr(defect_cache, "datetime", frozen)
    return frozen


def defect(key: str = "BUG-1") -> DefectInfo:
    return DefectInfo(
        defect_id=key,
        summary="Login button does nothing",
        status="Open",
        status_category="to_do",
        created_at=START,
        updated_at=START,
        url=f"https://jira.example.com/browse/{key}",
    )


# ---------------------------------------------------------------- the retention limit (covers: AC-10)

def test_default_lifetime_is_the_documented_constant():
    assert DEFECT_CACHE_TTL_SECONDS == 300


def test_entries_expire_after_the_default_lifetime(clock):
    cache = DefectCache()
    cache.set("TC-1", [defect()])

    clock.advance(DEFECT_CACHE_TTL_SECONDS - 1)
    assert cache.get("TC-1") == [defect()]

    clock.advance(1)
    assert cache.get("TC-1") is None


# ---------------------------------------------------------------- happy path

def test_returns_what_was_cached_for_that_test_case(clock):
    cache = DefectCache()
    cache.set("TC-1", [defect("BUG-1"), defect("BUG-2")])

    assert [d.defect_id for d in cache.get("TC-1")] == ["BUG-1", "BUG-2"]


def test_test_cases_are_cached_separately(clock):
    cache = DefectCache()
    cache.set("TC-1", [defect("BUG-1")])
    cache.set("TC-2", [defect("BUG-2")])

    assert cache.get("TC-1")[0].defect_id == "BUG-1"
    assert cache.get("TC-2")[0].defect_id == "BUG-2"


def test_setting_again_replaces_the_entry_and_restarts_its_lifetime(clock):
    cache = DefectCache(default_ttl_seconds=10)
    cache.set("TC-1", [defect("BUG-1")])
    clock.advance(8)

    cache.set("TC-1", [defect("BUG-2")])
    clock.advance(8)

    assert cache.get("TC-1")[0].defect_id == "BUG-2"


# ---------------------------------------------------------------- edges

def test_a_miss_returns_none(clock):
    assert DefectCache().get("TC-unknown") is None


def test_an_empty_defect_list_is_a_hit_not_a_miss(clock):
    cache = DefectCache()
    cache.set("TC-1", [])

    assert cache.get("TC-1") == []


def test_an_entry_expires_exactly_at_its_lifetime(clock):
    cache = DefectCache(default_ttl_seconds=60)
    cache.set("TC-1", [defect()])

    clock.advance(60)

    assert cache.get("TC-1") is None


def test_a_custom_lifetime_overrides_the_default(clock):
    cache = DefectCache(default_ttl_seconds=300)
    cache.set("TC-1", [defect()], ttl_seconds=5)

    clock.advance(5)

    assert cache.get("TC-1") is None


def test_a_zero_lifetime_is_honoured_not_replaced_by_the_default(clock):
    cache = DefectCache(default_ttl_seconds=300)
    cache.set("TC-1", [defect()], ttl_seconds=0)

    assert cache.get("TC-1") is None


def test_an_expired_entry_is_removed_from_memory(clock):
    cache = DefectCache(default_ttl_seconds=1)
    cache.set("TC-1", [defect()])
    clock.advance(1)

    cache.get("TC-1")

    assert "TC-1" not in cache._cache


# ---------------------------------------------------------------- removal

def test_invalidate_removes_one_entry_only(clock):
    cache = DefectCache()
    cache.set("TC-1", [defect("BUG-1")])
    cache.set("TC-2", [defect("BUG-2")])

    cache.invalidate("TC-1")

    assert cache.get("TC-1") is None
    assert cache.get("TC-2")[0].defect_id == "BUG-2"


def test_invalidating_an_unknown_key_does_nothing(clock):
    cache = DefectCache()
    cache.set("TC-1", [defect()])

    cache.invalidate("TC-unknown")

    assert cache.get("TC-1") == [defect()]


def test_clear_removes_every_entry(clock):
    cache = DefectCache()
    cache.set("TC-1", [defect("BUG-1")])
    cache.set("TC-2", [defect("BUG-2")])

    cache.clear()

    assert cache.get("TC-1") is None
    assert cache.get("TC-2") is None


# ---------------------------------------------------------------- concurrency

def test_concurrent_writers_and_readers_leave_every_entry_readable(clock):
    cache = DefectCache()
    errors: list[BaseException] = []

    def work(n: int) -> None:
        try:
            for i in range(50):
                key = f"TC-{n}-{i}"
                cache.set(key, [defect(key)])
                assert cache.get(key)[0].defect_id == key
        except BaseException as exc:  # surfaced below, threads swallow exceptions
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert all(cache.get(f"TC-{n}-{i}") is not None for n in range(8) for i in range(50))
