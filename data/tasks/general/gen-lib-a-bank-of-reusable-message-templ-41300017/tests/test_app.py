import pytest

from app import TemplateBank


@pytest.mark.functional
def test_empty_bank_and_empty_template():
    bank = TemplateBank()
    assert bank.keys() == []
    bank.add("quiet", "")
    assert bank.placeholders("quiet") == set()
    assert bank.render("quiet", {}) == ""


@pytest.mark.functional
def test_render_repeated_placeholders_and_distinct_identifiers():
    bank = TemplateBank({"signal": "{{code}}: {{code}} at {{port_2}}"})
    assert bank.placeholders("signal") == {"code", "port_2"}
    assert bank.render("signal", {"code": "OK", "port_2": "north"}) == (
        "OK: OK at north"
    )


@pytest.mark.functional
def test_constructor_copies_templates_and_preserves_key_order():
    source = {"alpha": "A", "beta": "{{value}}"}
    bank = TemplateBank(source)
    source["alpha"] = "changed"
    source["gamma"] = "G"
    bank.add("delta", "D")
    assert bank.keys() == ["alpha", "beta", "delta"]
    assert bank.render("alpha", {}) == "A"


@pytest.mark.functional
def test_extra_values_and_nonrecursive_replacement():
    bank = TemplateBank({"status": "{{state}} / {{state}}"})
    assert bank.render(
        "status", {"state": "{{unfilled}}", "unused": "anything"}
    ) == "{{unfilled}} / {{unfilled}}"


@pytest.mark.functional
def test_invalid_placeholder_syntax_is_literal():
    bank = TemplateBank(
        {"raw": "{{9code}} {{two-words}} {{ spaced }} {{good}} {good} {{open"}
    )
    assert bank.placeholders("raw") == {"good"}
    assert bank.render("raw", {"good": "YES"}) == (
        "{{9code}} {{two-words}} {{ spaced }} YES {good} {{open"
    )


@pytest.mark.functional
def test_unknown_key_raises_key_error_with_key():
    bank = TemplateBank()
    with pytest.raises(KeyError) as exc:
        bank.placeholders("absent")
    assert exc.value.args == ("absent",)
    with pytest.raises(KeyError) as exc:
        bank.render("absent", {})
    assert exc.value.args == ("absent",)


@pytest.mark.functional
def test_first_missing_placeholder_raises_key_error():
    bank = TemplateBank({"msg": "{{first}} {{second}} {{first}}"})
    with pytest.raises(KeyError) as exc:
        bank.render("msg", {"second": "ready"})
    assert exc.value.args == ("first",)
    with pytest.raises(KeyError) as exc:
        bank.render("msg", {"first": "ready"})
    assert exc.value.args == ("second",)


@pytest.mark.functional
def test_duplicate_and_empty_keys():
    bank = TemplateBank({"same": "original"})
    with pytest.raises(ValueError):
        bank.add("same", "replacement")
    assert bank.render("same", {}) == "original"
    with pytest.raises(ValueError):
        bank.add("", "text")
    with pytest.raises(ValueError):
        TemplateBank({"": "text"})


@pytest.mark.functional
def test_invalid_key_and_template_types():
    bank = TemplateBank()
    with pytest.raises(TypeError):
        bank.add(3, "text")
    with pytest.raises(TypeError):
        bank.add("valid", None)
    with pytest.raises(TypeError):
        TemplateBank({"valid": 12})
    with pytest.raises(TypeError):
        TemplateBank([])


@pytest.mark.functional
def test_invalid_render_values_even_without_placeholders():
    bank = TemplateBank({"plain": "steady"})
    for values in (None, [], {"ok": 4}, {4: "ok"}):
        with pytest.raises(TypeError):
            bank.render("plain", values)


@pytest.mark.functional
def test_empty_replacement_and_identifier_boundaries():
    bank = TemplateBank({"edge": "{{_}}|{{A0}}|{{é}}"})
    assert bank.placeholders("edge") == {"_", "A0"}
    assert bank.render("edge", {"_": "", "A0": "Z"}) == "|Z|{{é}}"
