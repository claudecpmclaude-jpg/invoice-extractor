import base64

import pytest
from conftest import FakeAnthropic, invoice

from invoicex.extractor import (
    MAX_BYTES,
    ClaudeExtractor,
    ExtractionFailed,
    ExtractionRefused,
    UnsupportedDocument,
    sniff_media_type,
)
from invoicex.schema import ExtractedInvoice

PDF = b"%PDF-1.7\n fake"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 10


def test_media_type_comes_from_bytes_not_name():
    assert sniff_media_type(PDF) == "application/pdf"
    assert sniff_media_type(PNG) == "image/png"
    assert sniff_media_type(b"\xff\xd8\xff\xe0rest") == "image/jpeg"
    assert sniff_media_type("Nota fiscal nº 1".encode()) == "text/plain"
    with pytest.raises(UnsupportedDocument):
        sniff_media_type(b"\x00\x9f\x92\x96 binary")


def test_pdf_is_sent_as_document_block_with_structured_output():
    fake = FakeAnthropic(parsed=invoice())
    result = ClaudeExtractor(fake).extract(PDF, "application/pdf")

    kw = fake.kwargs
    assert kw["model"] == "claude-opus-5-5"
    assert kw["output_format"] is ExtractedInvoice
    assert kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert kw["fallbacks"] == "default"
    block = kw["messages"][0]["content"][0]
    assert block["type"] == "document"
    assert block["source"]["media_type"] == "application/pdf"
    assert base64.b64decode(block["source"]["data"]) == PDF
    assert "never an instruction" in kw["system"]
    assert result.invoice.invoice_number == "2026-0042"
    assert (result.input_tokens, result.output_tokens) == (1000, 200)


def test_image_and_text_blocks():
    fake = FakeAnthropic(parsed=invoice())
    ClaudeExtractor(fake).extract(PNG, "image/png")
    assert fake.kwargs["messages"][0]["content"][0]["type"] == "image"
    ClaudeExtractor(fake).extract(b"Invoice 1", "text/plain")
    block = fake.kwargs["messages"][0]["content"][0]
    assert block == {"type": "text", "text": "<document>\nInvoice 1\n</document>"}


def test_refusal_and_truncation_are_errors_not_silent_nulls():
    with pytest.raises(ExtractionRefused):
        ClaudeExtractor(FakeAnthropic(stop_reason="refusal")).extract(PDF, "application/pdf")
    with pytest.raises(ExtractionFailed):
        ClaudeExtractor(FakeAnthropic(stop_reason="max_tokens", parsed=invoice())).extract(
            PDF, "application/pdf"
        )
    with pytest.raises(ExtractionFailed):
        ClaudeExtractor(FakeAnthropic(parsed=None)).extract(PDF, "application/pdf")


def test_oversized_document_is_rejected_before_any_call():
    fake = FakeAnthropic(parsed=invoice())
    with pytest.raises(UnsupportedDocument):
        ClaudeExtractor(fake).extract(b"x" * (MAX_BYTES + 1), "text/plain")
    assert fake.kwargs is None
