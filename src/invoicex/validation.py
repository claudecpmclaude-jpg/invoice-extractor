"""Deterministic checks on what the model extracted.

The model reads the document; this module decides whether the numbers add up. Anything that
fails here sends the invoice to the human review queue instead of being trusted blindly.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from .schema import ExtractedInvoice

CENT = Decimal("0.01")
TOLERANCE = Decimal("0.02")  # rounding on printed invoices


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    severity: str = "error"  # "error" sends to review, "warning" does not

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def money(value: float | None) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def _close(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= TOLERANCE


def _digits(value: str) -> str:
    return re.sub(r"\D", "", value)


def valid_cnpj(value: str) -> bool:
    d = _digits(value)
    if len(d) != 14 or d == d[0] * 14:
        return False

    def check(base: str, weights: list[int]) -> str:
        total = sum(int(n) * w for n, w in zip(base, weights, strict=True))
        rest = total % 11
        return "0" if rest < 2 else str(11 - rest)

    w1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    w2 = [6, *w1]
    first = check(d[:12], w1)
    second = check(d[:12] + first, w2)
    return d[12:] == first + second


def valid_cpf(value: str) -> bool:
    d = _digits(value)
    if len(d) != 11 or d == d[0] * 11:
        return False
    for size in (9, 10):
        total = sum(int(n) * w for n, w in zip(d[:size], range(size + 1, 1, -1), strict=True))
        digit = (total * 10) % 11 % 10
        if digit != int(d[size]):
            return False
    return True


def _parse_date(value: str | None) -> date | None:
    if value is None:
        return None
    return date.fromisoformat(value)


def _check_tax_id(label: str, tax_id: str | None) -> list[Issue]:
    if not tax_id:
        return []
    digits = _digits(tax_id)
    if len(digits) == 14 and not valid_cnpj(tax_id):
        return [Issue(f"{label}_cnpj_invalid", f"{label} CNPJ {tax_id} fails its check digits")]
    if len(digits) == 11 and not re.search(r"[A-Za-z]", tax_id) and not valid_cpf(tax_id):
        return [Issue(f"{label}_cpf_invalid", f"{label} CPF {tax_id} fails its check digits")]
    return []


def validate(inv: ExtractedInvoice, today: date | None = None) -> list[Issue]:
    today = today or date.today()
    issues: list[Issue] = []

    if not inv.is_invoice:
        return [Issue("not_an_invoice", "The document does not look like an invoice")]

    for field in ("invoice_number", "issue_date", "total", "currency"):
        if getattr(inv, field) in (None, ""):
            issues.append(Issue(f"missing_{field}", f"{field} was not found"))
    if inv.seller is None:
        issues.append(Issue("missing_seller", "seller was not found"))

    # Dates
    try:
        issued = _parse_date(inv.issue_date)
        due = _parse_date(inv.due_date)
    except ValueError as exc:
        issues.append(Issue("bad_date", f"Unparseable date: {exc}"))
        issued = due = None
    if issued and issued > today:
        issues.append(Issue("issue_date_in_future", f"Issue date {issued} is in the future"))
    if issued and due and due < issued:
        issues.append(Issue("due_before_issue", f"Due date {due} is before issue date {issued}"))

    if inv.currency and not re.fullmatch(r"[A-Z]{3}", inv.currency):
        issues.append(Issue("bad_currency", f"Currency {inv.currency!r} is not an ISO 4217 code"))

    # Arithmetic, all in Decimal
    line_sum = Decimal("0")
    for i, line in enumerate(inv.line_items, start=1):
        qty = Decimal(str(line.quantity))
        unit = Decimal(str(line.unit_price))
        amount = money(line.amount)
        assert amount is not None
        expected = (qty * unit).quantize(CENT, rounding=ROUND_HALF_UP)
        if not _close(expected, amount):
            issues.append(
                Issue(
                    "line_amount_mismatch",
                    f"Line {i}: {qty} x {unit} = {expected}, but the document says {amount}",
                )
            )
        line_sum += amount

    subtotal = money(inv.subtotal)
    discount = money(inv.discount) or Decimal("0")
    tax = money(inv.tax) or Decimal("0")
    total = money(inv.total)

    if inv.line_items and subtotal is not None and not _close(line_sum, subtotal):
        issues.append(
            Issue("subtotal_mismatch", f"Lines add up to {line_sum}, subtotal says {subtotal}")
        )
    base = subtotal if subtotal is not None else (line_sum if inv.line_items else None)
    if base is not None and total is not None:
        expected_total = base - discount + tax
        if not _close(expected_total, total):
            issues.append(
                Issue(
                    "total_mismatch",
                    f"{base} - {discount} + {tax} = {expected_total}, but total says {total}",
                )
            )
    if total is not None and total < 0:
        issues.append(Issue("negative_total", "Total is negative (credit note?)", "warning"))
    if not inv.line_items:
        issues.append(Issue("no_line_items", "No line items were found", "warning"))

    if inv.seller:
        issues += _check_tax_id("seller", inv.seller.tax_id)
    if inv.buyer:
        issues += _check_tax_id("buyer", inv.buyer.tax_id)

    if inv.notes:
        issues.append(Issue("model_note", inv.notes, "warning"))
    return issues


def needs_review(issues: list[Issue]) -> bool:
    return any(i.severity == "error" for i in issues)
