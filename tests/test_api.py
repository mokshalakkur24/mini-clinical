"""Tests for the query API, on the made-up patients in examples/bad_inputs."""
import sys
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from pipeline.api import RESEARCH_FILTERS, TOO_CLOSE, TOO_SMALL, DifferenceGuard, create_app, find_patients
from run import run_pipeline


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    out = tmp_path_factory.mktemp("out")
    assert run_pipeline(ROOT / "examples" / "bad_inputs", out, "test-key-" * 5) == 12
    return out / "clinical.duckdb"


@pytest.fixture
def ask(store):
    client = TestClient(create_app(store))
    return lambda **params: client.get("/count", params=params)


def test_counts_only(ask):
    assert ask(diagnosis="44054006").json() == {"patients": 26}


def test_research_question_matches_the_pipeline(ask):
    assert ask(**RESEARCH_FILTERS).json() == {"patients": 12}                  # the pipeline also says 12


def test_drug_filters(store):
    with duckdb.connect(str(store), read_only=True) as con:
        assert find_patients(con, drug="metformin", min_age=120) == frozenset()
        assert find_patients(con, drug="METFORMIN ") == find_patients(con, drug="metformin")


def test_one_and_zero_get_the_same_refusal(ask):
    one, zero = ask(drug="lisinopril"), ask(drug="aspirin")
    assert one.status_code == zero.status_code == 403
    assert one.json() == zero.json() == {"detail": TOO_SMALL}


def test_close_to_the_published_answer_is_refused(ask):
    reply = ask(lab="4548-4", lab_above=5.7)                                   # those 12 people plus 1
    assert (reply.status_code, reply.json()) == (403, {"detail": TOO_CLOSE})


def test_difference_with_an_earlier_answer_is_refused(ask):
    assert ask(diagnosis="44054006").status_code == 200                        # 26 people
    assert ask(drug="metformin").json() == {"detail": TOO_CLOSE}               # 25 of the same 26
    assert ask(diagnosis="44054006").status_code == 200                        # asking again is fine


def test_overview_hides_rare_things_and_exact_differences(store):
    page = TestClient(create_app(store)).get("/overview").json()
    assert "lisinopril" not in [d["value"] for d in page["drugs"]]
    assert "metformin" in [d["value"] for d in page["drugs"]]
    assert all(set(w) == {"choice", "large"} for w in page["what_if"])
    assert sum(f["removed"] for f in page["files"]) == 10


def test_page_opens(store):
    assert "Mini Clinical" in TestClient(create_app(store)).get("/").text


def test_almost_everyone_is_refused():
    guard = DifferenceGuard(frozenset(map(str, range(100))))  # the total is public
    assert not guard.allows(frozenset(map(str, range(95))))


def test_guard_allows_groups_ten_apart():
    guard = DifferenceGuard(frozenset(map(str, range(100))))
    assert guard.allows(frozenset(map(str, range(50))))
    assert guard.allows(frozenset(map(str, range(60))))
    assert not guard.allows(frozenset(map(str, range(59))))


@pytest.mark.parametrize("params", [{}, {"lab_above": 5}, {"min_age": 18, "diagnosis": "44054006"}, {"lab": "4548-4", "lab_after_drug": True}, {"diagnosis": "44054006", "patient_id": "x"}, {"lab": "4548-4", "lab_above": "nan"},
                                    {"lab": "4548-4", "lab_above": "high"}])
def test_unclear_questions_are_rejected(ask, params):
    assert ask(**params).status_code in (400, 422)


def test_sql_in_a_filter_is_just_text(ask):
    assert ask(diagnosis="x' OR '1'='1").json() == {"detail": TOO_SMALL}
