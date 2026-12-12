import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def client():
    return TestClient(app)


def create(client, text, case_mode="lower"):
    response = client.post(
        "/documents", json={"text": text, "case_mode": case_mode}
    )
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    assert type(response.json()["id"]) is int
    return response.json()["id"]


@pytest.mark.functional
def test_words_and_repeated_ngrams(client):
    doc_id = create(client, "Red blue red blue!")
    words = client.get(f"/documents/{doc_id}/words")
    assert words.status_code == 200
    assert words.json() == {
        "id": doc_id, "total": 4, "counts": {"red": 2, "blue": 2}
    }
    pairs = client.get(f"/documents/{doc_id}/ngrams?n=2")
    assert pairs.status_code == 200
    assert pairs.json() == {
        "id": doc_id, "n": 2, "total": 3,
        "counts": {"red blue": 2, "blue red": 1},
    }


@pytest.mark.functional
def test_preserve_case_and_ascii_tokenization(client):
    doc_id = create(client, "ABC abc, ABC! x_y", "preserve")
    response = client.get(f"/documents/{doc_id}/words")
    assert response.status_code == 200
    assert response.json() == {
        "id": doc_id, "total": 5,
        "counts": {"ABC": 2, "abc": 1, "x": 1, "y": 1},
    }


@pytest.mark.functional
def test_empty_text_and_short_document(client):
    empty_id = create(client, "")
    assert client.get(f"/documents/{empty_id}/words").json() == {
        "id": empty_id, "total": 0, "counts": {}
    }
    assert client.get(f"/documents/{empty_id}/ngrams?n=1").json() == {
        "id": empty_id, "n": 1, "total": 0, "counts": {}
    }
    short_id = create(client, "only")
    response = client.get(f"/documents/{short_id}/ngrams?n=3")
    assert response.status_code == 200
    assert response.json() == {
        "id": short_id, "n": 3, "total": 0, "counts": {}
    }


@pytest.mark.functional
def test_ngram_boundary_sizes(client):
    doc_id = create(client, "A b a")
    one = client.get(f"/documents/{doc_id}/ngrams?n=1")
    three = client.get(f"/documents/{doc_id}/ngrams?n=3")
    assert one.status_code == three.status_code == 200
    assert one.json() == {
        "id": doc_id, "n": 1, "total": 3,
        "counts": {"a": 2, "b": 1},
    }
    assert three.json() == {
        "id": doc_id, "n": 3, "total": 1,
        "counts": {"a b a": 1},
    }


@pytest.mark.functional
def test_duplicate_documents_have_separate_ids(client):
    first = create(client, "same text")
    second = create(client, "same text")
    assert first != second
    for doc_id in (first, second):
        response = client.get(f"/documents/{doc_id}/words")
        assert response.status_code == 200
        assert response.json()["counts"] == {"same": 1, "text": 1}


@pytest.mark.functional
def test_delete_and_unknown_id(client):
    doc_id = create(client, "temporary")
    response = client.delete(f"/documents/{doc_id}")
    assert response.status_code == 200
    assert response.json() == {"id": doc_id, "status": "deleted"}
    for response in (
        client.get(f"/documents/{doc_id}/words"),
        client.get(f"/documents/{doc_id}/ngrams?n=2"),
        client.delete(f"/documents/{doc_id}"),
    ):
        assert response.status_code == 404
        assert response.json() == {"error": "document not found"}


@pytest.mark.functional
def test_missing_and_ill_typed_create_fields(client):
    for payload in (
        {},
        {"text": "abc"},
        {"case_mode": "lower"},
        {"text": 12, "case_mode": "lower"},
        {"text": "abc", "case_mode": None},
        {"text": "abc", "case_mode": True},
    ):
        response = client.post("/documents", json=payload)
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)
        assert response.json()["error"]


@pytest.mark.functional
def test_invalid_create_json(client):
    for response in (
        client.post("/documents", json=["abc", "lower"]),
        client.post(
            "/documents",
            content="{broken",
            headers={"content-type": "application/json"},
        ),
    ):
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)
        assert response.json()["error"]


@pytest.mark.functional
def test_unsupported_case_mode_has_exact_error(client):
    response = client.post(
        "/documents", json={"text": "abc", "case_mode": "uppercase"}
    )
    assert response.status_code == 400
    assert response.json() == {
        "error": "case_mode must be one of: lower, preserve"
    }


@pytest.mark.functional
def test_missing_and_noninteger_n(client):
    doc_id = create(client, "a b c")
    for suffix in ("", "?n=abc", "?n=1.5"):
        response = client.get(f"/documents/{doc_id}/ngrams{suffix}")
        assert response.status_code == 400
        assert isinstance(response.json().get("error"), str)
        assert response.json()["error"]


@pytest.mark.functional
def test_out_of_range_n_has_exact_error(client):
    doc_id = create(client, "a b c")
    for n in (0, 4, -1):
        response = client.get(f"/documents/{doc_id}/ngrams?n={n}")
        assert response.status_code == 400
        assert response.json() == {"error": "n must be between 1 and 3"}
