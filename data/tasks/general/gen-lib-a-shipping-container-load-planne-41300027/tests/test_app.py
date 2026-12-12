import pytest

from app import plan_load


@pytest.mark.functional
def test_first_fit_decreasing_ignores_input_order():
    weights = [4, 8, 2, 6]
    assert plan_load(weights, 10) == [[8, 2], [6, 4]]
    assert weights == [4, 8, 2, 6]


@pytest.mark.functional
def test_places_in_first_container_with_room():
    assert plan_load([7, 6, 4, 3, 3, 2], 10) == [
        [7, 3],
        [6, 4],
        [3, 2],
    ]


@pytest.mark.functional
def test_duplicate_weights_remain_separate_items():
    assert plan_load([4, 4, 4, 4, 6, 6], 10) == [
        [6, 4],
        [6, 4],
        [4, 4],
    ]


@pytest.mark.functional
def test_empty_list_needs_no_containers():
    assert plan_load([], 10) == []


@pytest.mark.functional
def test_item_at_capacity_fills_a_container():
    assert plan_load([10, 1], 10) == [[10], [1]]


@pytest.mark.functional
def test_smallest_valid_capacity_and_weight():
    assert plan_load([1, 1, 1], 1) == [[1], [1], [1]]


@pytest.mark.functional
def test_capacity_must_be_positive():
    for capacity in (0, -3):
        with pytest.raises(ValueError):
            plan_load([], capacity)


@pytest.mark.functional
def test_capacity_must_be_an_integer_not_a_boolean():
    for capacity in (True, 10.0, "10", None):
        with pytest.raises(TypeError):
            plan_load([], capacity)


@pytest.mark.functional
def test_weights_must_be_a_list():
    for weights in ((1, 2), None, "12"):
        with pytest.raises(TypeError):
            plan_load(weights, 10)


@pytest.mark.functional
def test_weight_types_must_be_integers_not_booleans():
    for weights in ([True], [2, 3.0], [None], ["3"]):
        with pytest.raises(TypeError):
            plan_load(weights, 10)


@pytest.mark.functional
def test_weights_must_be_positive():
    for weights in ([0], [2, -1]):
        with pytest.raises(ValueError):
            plan_load(weights, 10)


@pytest.mark.functional
def test_weight_cannot_exceed_capacity():
    with pytest.raises(ValueError):
        plan_load([3, 11], 10)
