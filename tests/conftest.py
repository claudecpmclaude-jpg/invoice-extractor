from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from invoicex.api import create_app
from invoicex.config import Settings
from invoicex.extractor import Extraction, ExtractionRefused
from invoicex.schema import ExtractedInvoice

GOOD = {
    "is_invoice": True,
    "invoice_number": "2026-0042",
    "issue_date": "2026-11-05",
    "due_date": "2026-12-05",
    "currency": "BRL",
    "seller": {
        "name": "ACME Software Ltda",
        "tax_id": "11.222.333/0001-81",
        "address": "Rua das Flores 100, Brasília - DF",
    },
    "buyer": {"name": "Padaria Sol Nascente", "tax_id": "529.982.247-25", "address": None},
    "line_items": [
        {"description": "Site institucional", "quantity": 1, "unit_price": 2500, "amount": 2500},
        {"description": "Hospedagem anual", "quantity": 1, "unit_price": 480, "amount": 480},
        {"description": "Horas de suporte", "quantity": 10, "unit_price": 120, "amount": 1200},
    ],
    "subtotal": 4180,
    "discount": 180,
    "tax": 200,
    "total": 4200,
    "notes": None,
}


def invoice(**changes) -> ExtractedInvoice:
    data = copy.deepcopy(GOOD)
    data.update(changes)
    return ExtractedInvoice.model_validate(data)


class FakeExtractor:
    """Stands in for Claude. Returns queued results and records every call."""

    def __init__(self):
        self.queue: list[ExtractedInvoice | Exception] = []
        self.calls: list[tuple[int, str]] = []

    def extract(self, data: bytes, media_type: str) -> Extraction:
        self.calls.append((len(data), media_type))
        item = self.queue.pop(0) if self.queue else invoice()
        if isinstance(item, Exception):
            raise item
        return Extraction(
            invoice=item, model="claude-opus-5-5", input_tokens=1500, output_tokens=300
        )


@pytest.fixture
def fake():
    return FakeExtractor()


@pytest.fixture
def client(tmp_path, fake):
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'test.db'}")
    with TestClient(create_app(settings, extractor=fake)) as c:
        yield c


class FakeAnthropic:
    """Mimics `client.beta.messages.parse` closely enough to test the request we build."""

    def __init__(self, stop_reason="end_turn", parsed=None):
        self.kwargs = None
        outer = self

        class Messages:
            def parse(self, **kwargs):
                outer.kwargs = kwargs
                return SimpleNamespace(
                    stop_reason=stop_reason,
                    parsed_output=parsed,
                    model="claude-opus-5-5",
                    usage=SimpleNamespace(input_tokens=1000, output_tokens=200),
                )

        self.beta = SimpleNamespace(messages=Messages())


__all__ = ["FakeAnthropic", "ExtractionRefused", "invoice", "GOOD"]
