"""The shape Claude must return. Passed to the API as a JSON schema (structured outputs),
so the response is guaranteed to parse into these models."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class Party(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="Legal or trading name as printed")
    tax_id: str | None = Field(
        default=None,
        description="Tax identifier exactly as printed (CNPJ, CPF, VAT, EIN...), or null",
    )
    address: str | None = Field(default=None, description="Postal address, or null")


class LineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str
    quantity: float = Field(description="Quantity; 1 if the line has no quantity")
    unit_price: float = Field(description="Price per unit before tax")
    amount: float = Field(description="Line total as printed on the document")


class ExtractedInvoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_invoice: bool = Field(description="False if the document is not an invoice, bill or receipt")
    invoice_number: str | None = None
    issue_date: str | None = Field(default=None, description="ISO 8601 date (YYYY-MM-DD)")
    due_date: str | None = Field(default=None, description="ISO 8601 date (YYYY-MM-DD)")
    currency: str | None = Field(default=None, description="ISO 4217 code, e.g. BRL, USD")
    seller: Party | None = None
    buyer: Party | None = None
    line_items: list[LineItem] = Field(default_factory=list)
    subtotal: float | None = None
    discount: float | None = Field(default=None, description="Total discount, positive number")
    tax: float | None = Field(default=None, description="Total tax amount")
    total: float | None = Field(default=None, description="Amount due as printed")
    notes: str | None = Field(
        default=None,
        description="Anything ambiguous or unreadable that a reviewer should check",
    )
