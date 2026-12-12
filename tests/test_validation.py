from datetime import date

from conftest import invoice

from invoicex.validation import needs_review, valid_cnpj, valid_cpf, validate

TODAY = date(2026, 12, 12)


def codes(inv):
    return {i.code for i in validate(inv, today=TODAY)}


def test_clean_invoice_has_no_blocking_issues():
    issues = validate(invoice(), today=TODAY)
    assert not needs_review(issues), issues


def test_check_digits():
    assert valid_cnpj("11.222.333/0001-81")
    assert not valid_cnpj("11.222.333/0001-82")
    assert not valid_cnpj("00000000000000")
    assert valid_cpf("529.982.247-25")
    assert not valid_cpf("529.982.247-24")
    assert not valid_cpf("111.111.111-11")


def test_invalid_tax_ids_are_flagged():
    inv = invoice(
        seller={"name": "X", "tax_id": "11.222.333/0001-80", "address": None},
        buyer={"name": "Y", "tax_id": "123.456.789-00", "address": None},
    )
    assert {"seller_cnpj_invalid", "buyer_cpf_invalid"} <= codes(inv)


def test_foreign_tax_ids_are_not_checked_as_brazilian():
    inv = invoice(seller={"name": "X", "tax_id": "DE123456789", "address": None})
    assert not {c for c in codes(inv) if "cpf" in c or "cnpj" in c}


def test_arithmetic_mismatches():
    lines = invoice().model_dump()["line_items"]
    lines[2]["amount"] = 1100  # 10 x 120 is 1200
    assert {"line_amount_mismatch", "subtotal_mismatch"} <= codes(invoice(line_items=lines))
    assert "total_mismatch" in codes(invoice(total=4300))


def test_rounding_within_tolerance_is_accepted():
    lines = [{"description": "Item", "quantity": 3, "unit_price": 33.333, "amount": 100.0}]
    inv = invoice(line_items=lines, subtotal=100.0, discount=None, tax=None, total=100.0)
    assert "line_amount_mismatch" not in codes(inv)


def test_float_noise_does_not_cause_false_alarms():
    lines = [
        {"description": "A", "quantity": 1, "unit_price": 0.1, "amount": 0.1},
        {"description": "B", "quantity": 1, "unit_price": 0.2, "amount": 0.2},
    ]
    inv = invoice(line_items=lines, subtotal=0.3, discount=None, tax=None, total=0.3)
    assert not needs_review(validate(inv, today=TODAY))


def test_dates():
    assert "due_before_issue" in codes(invoice(due_date="2026-10-01"))
    assert "issue_date_in_future" in codes(invoice(issue_date="2027-01-01", due_date=None))
    assert "bad_date" in codes(invoice(issue_date="05/11/2026"))


def test_missing_fields_and_not_an_invoice():
    assert {"missing_total", "missing_invoice_number"} <= codes(
        invoice(total=None, invoice_number=None)
    )
    assert codes(invoice(is_invoice=False)) == {"not_an_invoice"}


def test_model_notes_become_warnings_not_errors():
    issues = validate(invoice(notes="Due date partly covered by a stamp"), today=TODAY)
    assert not needs_review(issues)
    assert any(i.code == "model_note" and i.severity == "warning" for i in issues)
