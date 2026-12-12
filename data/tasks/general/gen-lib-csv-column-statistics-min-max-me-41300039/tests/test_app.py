import pytest

from app import calculate_column_stats


@pytest.mark.functional
def test_odd_number_of_values():
    assert calculate_column_stats("width\n4\n1\n7\n", "width") == {
        "count": 3, "min": 1.0, "max": 7.0, "mean": 4.0, "median": 4.0
    }


@pytest.mark.functional
def test_even_count_and_repeated_values():
    assert calculate_column_stats("x\n2\n2\n4\n8\n", "x") == {
        "count": 4, "min": 2.0, "max": 8.0, "mean": 4.0, "median": 3.0
    }


@pytest.mark.functional
def test_blank_lines_before_header_and_among_data():
    assert calculate_column_stats("\n\nx,y\n\n  ,alpha\n 2 ,beta\n\n4,gamma\n", "x") == {
        "count": 2, "min": 2.0, "max": 4.0, "mean": 3.0, "median": 3.0
    }


@pytest.mark.functional
def test_quoted_fields_and_unselected_text():
    result = calculate_column_stats(
        'label,value\n"part, A",1.5\n"part ""B""",2.5\n', "value"
    )
    assert result == {
        "count": 2, "min": 1.5, "max": 2.5, "mean": 2.0, "median": 2.0
    }


@pytest.mark.functional
def test_column_matching_is_exact():
    assert calculate_column_stats("x,X\n1,9\n", "X")["max"] == 9.0
    with pytest.raises(KeyError):
        calculate_column_stats(" x \n1\n", "x")


@pytest.mark.functional
def test_empty_input_and_empty_column():
    with pytest.raises(ValueError):
        calculate_column_stats("", "x")
    with pytest.raises(ValueError):
        calculate_column_stats("\n\n", "x")
    with pytest.raises(ValueError):
        calculate_column_stats("x\n1\n", "")


@pytest.mark.functional
def test_missing_and_duplicate_requested_header():
    with pytest.raises(KeyError):
        calculate_column_stats("x,y\n1,2\n", "z")
    with pytest.raises(ValueError):
        calculate_column_stats("x,x\n1,2\n", "x")


@pytest.mark.functional
def test_wrong_row_width():
    for text in ("x,y\n1\n", "x,y\n1,2,3\n"):
        with pytest.raises(ValueError):
            calculate_column_stats(text, "x")


@pytest.mark.functional
def test_invalid_and_nonfinite_numbers():
    for value in ("oops", "NaN", "inf", "-Infinity", "1e999"):
        with pytest.raises(ValueError):
            calculate_column_stats(f"x\n{value}\n", "x")


@pytest.mark.functional
def test_no_numeric_values():
    with pytest.raises(ValueError):
        calculate_column_stats("x\n", "x")
    with pytest.raises(ValueError):
        calculate_column_stats("x,y\n ,a\n,b\n", "x")


@pytest.mark.functional
def test_argument_types():
    with pytest.raises(TypeError):
        calculate_column_stats(None, "x")
    with pytest.raises(TypeError):
        calculate_column_stats("x\n1\n", None)


@pytest.mark.functional
def test_malformed_csv():
    with pytest.raises(ValueError):
        calculate_column_stats('x\n"unterminated\n', "x")


@pytest.mark.functional
def test_negative_and_fractional_values():
    result = calculate_column_stats("x\n-2\n0.5\n1\n", "x")
    assert result["count"] == 3
    assert result["min"] == -2.0
    assert result["max"] == 1.0
    assert result["mean"] == pytest.approx(-1 / 6)
    assert result["median"] == 0.5
