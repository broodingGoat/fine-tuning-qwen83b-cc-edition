import pytest

from app import station_availability


@pytest.mark.functional
def test_default_thresholds():
    rows = [
        {"station_id": "C", "bikes": 0, "docks": 4},
        {"station_id": "A", "bikes": 2, "docks": 0},
        {"station_id": "B", "bikes": 1, "docks": 1},
    ]
    assert station_availability(rows) == {
        "pickup": ["A", "B"],
        "return": ["B", "C"],
        "both": ["B"],
    }


@pytest.mark.functional
def test_empty_rows():
    assert station_availability([]) == {"pickup": [], "return": [], "both": []}


@pytest.mark.functional
def test_custom_thresholds_include_boundary():
    rows = [
        {"station_id": "z", "bikes": 2, "docks": 3},
        {"station_id": "a", "bikes": 1, "docks": 5},
        {"station_id": "m", "bikes": 4, "docks": 2},
    ]
    assert station_availability(rows, 2, 3) == {
        "pickup": ["m", "z"],
        "return": ["a", "z"],
        "both": ["z"],
    }


@pytest.mark.functional
def test_zero_thresholds_and_extra_fields():
    rows = [{"station_id": "S", "bikes": 0, "docks": 0, "capacity": 8}]
    assert station_availability(rows, 0, 0) == {
        "pickup": ["S"],
        "return": ["S"],
        "both": ["S"],
    }


@pytest.mark.functional
def test_station_id_is_preserved():
    rows = [{"station_id": "  North  ", "bikes": 1, "docks": 1}]
    assert station_availability(rows)["both"] == ["  North  "]


@pytest.mark.functional
def test_invalid_container_and_row_types():
    with pytest.raises(TypeError):
        station_availability(())
    with pytest.raises(TypeError):
        station_availability([None])


@pytest.mark.functional
def test_invalid_threshold_types():
    with pytest.raises(TypeError):
        station_availability([], min_bikes=True)
    with pytest.raises(TypeError):
        station_availability([], min_docks=1.5)


@pytest.mark.functional
def test_negative_thresholds():
    with pytest.raises(ValueError):
        station_availability([], min_bikes=-1)
    with pytest.raises(ValueError):
        station_availability([], min_docks=-1)


@pytest.mark.functional
def test_missing_and_invalid_station_ids():
    for row, error in [
        ({"bikes": 1, "docks": 1}, ValueError),
        ({"station_id": 10, "bikes": 1, "docks": 1}, TypeError),
        ({"station_id": " \t ", "bikes": 1, "docks": 1}, ValueError),
    ]:
        with pytest.raises(error):
            station_availability([row])


@pytest.mark.functional
def test_missing_and_invalid_counts():
    for row, error in [
        ({"station_id": "A", "docks": 1}, ValueError),
        ({"station_id": "A", "bikes": 1}, ValueError),
        ({"station_id": "A", "bikes": True, "docks": 1}, TypeError),
        ({"station_id": "A", "bikes": 1, "docks": 2.0}, TypeError),
        ({"station_id": "A", "bikes": -1, "docks": 1}, ValueError),
        ({"station_id": "A", "bikes": 1, "docks": -1}, ValueError),
    ]:
        with pytest.raises(error):
            station_availability([row])


@pytest.mark.functional
def test_duplicate_station_id():
    rows = [
        {"station_id": "A", "bikes": 1, "docks": 0},
        {"station_id": "A", "bikes": 0, "docks": 1},
    ]
    with pytest.raises(ValueError):
        station_availability(rows)


@pytest.mark.functional
def test_validates_rows_that_do_not_meet_thresholds():
    rows = [
        {"station_id": "A", "bikes": 5, "docks": 5},
        {"station_id": "B", "bikes": -1, "docks": 0},
    ]
    with pytest.raises(ValueError):
        station_availability(rows, 5, 5)
