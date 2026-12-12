import pytest
from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def make_recipe(ingredients=None):
    if ingredients is None:
        ingredients = [
            {"ingredient": "flour", "amount": 120, "unit": "g"},
            {"ingredient": "water", "amount": 0.5, "unit": "cup"},
        ]
    response = client.post(
        "/recipes", json={"title": "Simple dough", "ingredients": ingredients}
    )
    assert response.status_code == 201
    assert set(response.json()) == {"id"}
    return response.json()["id"]


@pytest.mark.functional
def test_create_and_read_preserves_ingredients():
    ingredients = [
        {"ingredient": "oil", "amount": 1.25, "unit": "tbsp"},
        {"ingredient": "salt", "amount": 2, "unit": "g"},
    ]
    recipe_id = make_recipe(ingredients)
    response = client.get(f"/recipes/{recipe_id}")
    assert response.status_code == 200
    assert response.json() == {
        "id": recipe_id,
        "title": "Simple dough",
        "ingredients": ingredients,
    }


@pytest.mark.functional
def test_scale_uses_unit_precision_and_half_up_rounding():
    recipe_id = make_recipe(
        [
            {"ingredient": "powder", "amount": 1.25, "unit": "g"},
            {"ingredient": "liquid", "amount": 0.125, "unit": "cup"},
            {"ingredient": "eggs", "amount": 0.75, "unit": "piece"},
            {"ingredient": "spice", "amount": 0.025, "unit": "tsp"},
        ]
    )
    response = client.post(f"/recipes/{recipe_id}/scale", json={"factor": 2})
    assert response.status_code == 200
    assert response.json() == {
        "id": recipe_id,
        "factor": 2,
        "ingredients": [
            {"ingredient": "powder", "amount": 3, "unit": "g"},
            {"ingredient": "liquid", "amount": 0.3, "unit": "cup"},
            {"ingredient": "eggs", "amount": 2, "unit": "piece"},
            {"ingredient": "spice", "amount": 0.1, "unit": "tsp"},
        ],
    }


@pytest.mark.functional
def test_scaling_does_not_modify_stored_amounts():
    recipe_id = make_recipe()
    first = client.post(f"/recipes/{recipe_id}/scale", json={"factor": 3})
    second = client.post(f"/recipes/{recipe_id}/scale", json={"factor": 2})
    stored = client.get(f"/recipes/{recipe_id}")
    assert first.status_code == second.status_code == stored.status_code == 200
    assert first.json()["ingredients"][0]["amount"] == 360
    assert second.json()["ingredients"][0]["amount"] == 240
    assert stored.json()["ingredients"][0]["amount"] == 120


@pytest.mark.functional
def test_small_positive_factor_can_round_to_zero():
    recipe_id = make_recipe(
        [{"ingredient": "extract", "amount": 0.1, "unit": "ml"}]
    )
    response = client.post(f"/recipes/{recipe_id}/scale", json={"factor": 0.1})
    assert response.status_code == 200
    assert response.json()["ingredients"] == [
        {"ingredient": "extract", "amount": 0, "unit": "ml"}
    ]


@pytest.mark.functional
def test_empty_ingredients_and_empty_strings_are_invalid():
    for body in (
        {"title": "Blank", "ingredients": []},
        {"title": "", "ingredients": [{"ingredient": "salt", "amount": 1, "unit": "g"}]},
        {"title": "Blank", "ingredients": [{"ingredient": "  ", "amount": 1, "unit": "g"}]},
    ):
        response = client.post("/recipes", json=body)
        assert response.status_code == 422
        assert response.json() == {"error": "invalid input"}


@pytest.mark.functional
def test_missing_and_ill_typed_create_fields():
    for body in (
        {"title": "Incomplete"},
        {"title": 12, "ingredients": []},
        {"title": "Bad", "ingredients": "salt"},
        {"title": "Bad", "ingredients": [{"ingredient": "salt", "amount": True, "unit": "g"}]},
        {"title": "Bad", "ingredients": [{"ingredient": "salt", "amount": 0, "unit": "g"}]},
    ):
        response = client.post("/recipes", json=body)
        assert response.status_code == 422
        assert response.json() == {"error": "invalid input"}


@pytest.mark.functional
def test_invalid_unit_has_exact_fixed_set_error():
    response = client.post(
        "/recipes",
        json={
            "title": "Mixture",
            "ingredients": [{"ingredient": "water", "amount": 1, "unit": "liter"}],
        },
    )
    assert response.status_code == 400
    assert response.json() == {
        "error": "unit must be one of: g, ml, tsp, tbsp, cup, piece"
    }


@pytest.mark.functional
def test_duplicate_ingredient_is_rejected():
    response = client.post(
        "/recipes",
        json={
            "title": "Mixture",
            "ingredients": [
                {"ingredient": "water", "amount": 1, "unit": "ml"},
                {"ingredient": "water", "amount": 2, "unit": "cup"},
            ],
        },
    )
    assert response.status_code == 400
    assert response.json() == {"error": "duplicate ingredient"}


@pytest.mark.functional
def test_invalid_scaling_inputs():
    recipe_id = make_recipe()
    for body in ({}, {"factor": 0}, {"factor": -1}, {"factor": "2"}, {"factor": True}, []):
        response = client.post(f"/recipes/{recipe_id}/scale", json=body)
        assert response.status_code == 422
        assert response.json() == {"error": "invalid input"}


@pytest.mark.functional
def test_unknown_recipe_ids():
    unknown = 999999999
    for response in (
        client.get(f"/recipes/{unknown}"),
        client.post(f"/recipes/{unknown}/scale", json={"factor": 2}),
        client.delete(f"/recipes/{unknown}"),
    ):
        assert response.status_code == 404
        assert response.json() == {"error": "recipe not found"}


@pytest.mark.functional
def test_delete_then_read_returns_not_found():
    recipe_id = make_recipe()
    response = client.delete(f"/recipes/{recipe_id}")
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    missing = client.get(f"/recipes/{recipe_id}")
    assert missing.status_code == 404
    assert missing.json() == {"error": "recipe not found"}


@pytest.mark.functional
def test_ill_typed_path_id_has_short_error():
    response = client.get("/recipes/not-an-integer")
    assert response.status_code == 422
    assert response.json() == {"error": "invalid input"}
