"""CSV export for accounting systems, one row per line item."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable

from .store import Document

COLUMNS = [
    "document_id",
    "invoice_number",
    "issue_date",
    "due_date",
    "currency",
    "seller_name",
    "seller_tax_id",
    "buyer_name",
    "line_no",
    "description",
    "quantity",
    "unit_price",
    "amount",
    "subtotal",
    "discount",
    "tax",
    "total",
    "status",
]

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value: object) -> object:
    """Neutralise spreadsheet formulas (CSV injection). Text from a supplier's invoice must
    never run as a formula when someone opens the export in Excel."""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def to_csv(documents: Iterable[Document]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(COLUMNS)
    for doc in documents:
        data = doc.data or {}
        seller = data.get("seller") or {}
        buyer = data.get("buyer") or {}
        head = {
            "document_id": doc.id,
            "invoice_number": data.get("invoice_number"),
            "issue_date": data.get("issue_date"),
            "due_date": data.get("due_date"),
            "currency": data.get("currency"),
            "seller_name": seller.get("name"),
            "seller_tax_id": seller.get("tax_id"),
            "buyer_name": buyer.get("name"),
            "subtotal": data.get("subtotal"),
            "discount": data.get("discount"),
            "tax": data.get("tax"),
            "total": data.get("total"),
            "status": doc.status,
        }
        lines = data.get("line_items") or [{}]
        for n, line in enumerate(lines, start=1):
            row = {
                **head,
                "line_no": n if line else None,
                **{k: line.get(k) for k in ("description", "quantity", "unit_price", "amount")},
            }
            writer.writerow([safe_cell(row.get(c)) for c in COLUMNS])
    return buf.getvalue()
