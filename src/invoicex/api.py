"""HTTP API: upload, review queue, corrections with an audit trail, approval and export."""

import hashlib
from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from .config import Settings
from .exporting import to_csv
from .extractor import (
    MAX_BYTES,
    ClaudeExtractor,
    ExtractionFailed,
    ExtractionRefused,
    Extractor,
    UnsupportedDocument,
    sniff_media_type,
)
from .schema import ExtractedInvoice
from .store import AuditEvent, Document, by_hash, make_engine
from .validation import needs_review, validate

STATUSES = {"extracted", "needs_review", "approved", "rejected", "failed"}


class RejectBody(BaseModel):
    reason: str


def serialize(doc: Document, with_events: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": doc.id,
        "filename": doc.filename,
        "media_type": doc.media_type,
        "sha256": doc.sha256,
        "status": doc.status,
        "data": doc.data,
        "issues": doc.issues,
        "error": doc.error,
        "model": doc.model,
        "usage": {"input_tokens": doc.input_tokens, "output_tokens": doc.output_tokens},
        "created_at": doc.created_at.isoformat(),
    }
    if with_events:
        out["events"] = [
            {
                "action": e.action,
                "actor": e.actor,
                "before": e.before,
                "after": e.after,
                "at": e.at.isoformat(),
            }
            for e in doc.events
        ]
    return out


def _apply_validation(doc: Document, invoice: ExtractedInvoice) -> None:
    issues = validate(invoice)
    doc.data = invoice.model_dump(mode="json")
    doc.issues = [i.to_dict() for i in issues]
    doc.status = "needs_review" if needs_review(issues) else "extracted"


def create_app(settings: Settings | None = None, extractor: Extractor | None = None) -> FastAPI:
    settings = settings or Settings()
    if extractor is None:
        import anthropic

        extractor = ClaudeExtractor(anthropic.Anthropic(), settings.model, settings.effort)
    engine = make_engine(settings.database_url)
    SessionLocal = sessionmaker(engine, expire_on_commit=False)

    app = FastAPI(title="Invoice Extractor", version="0.1.0")

    def db() -> Iterator[Session]:
        with SessionLocal() as session:
            yield session

    DB = Annotated[Session, Depends(db)]
    Actor = Annotated[str, Header(alias="X-User", min_length=1, max_length=100)]

    def load(session: Session, doc_id: int) -> Document:
        doc = session.get(Document, doc_id)
        if doc is None:
            raise HTTPException(404, "Invoice not found")
        return doc

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/invoices", status_code=201)
    async def upload(file: UploadFile, session: DB) -> JSONResponse:
        data = await file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "File is larger than 10 MB")
        if not data:
            raise HTTPException(422, "File is empty")
        try:
            media_type = sniff_media_type(data)
        except UnsupportedDocument as exc:
            raise HTTPException(415, str(exc)) from exc

        sha = hashlib.sha256(data).hexdigest()
        doc = by_hash(session, sha)
        if doc is not None and doc.status != "failed":
            return JSONResponse(serialize(doc), status_code=200, headers={"X-Duplicate": "true"})
        if doc is None:
            doc = Document(
                sha256=sha,
                filename=(file.filename or "upload")[:255],
                media_type=media_type,
                size=len(data),
                status="failed",
                issues=[],
                input_tokens=0,
                output_tokens=0,
            )
            session.add(doc)

        try:
            result = extractor.extract(data, media_type)
        except (ExtractionRefused, ExtractionFailed, UnsupportedDocument) as exc:
            doc.status, doc.error = "failed", str(exc)[:500]
            session.commit()
            return JSONResponse(serialize(doc), status_code=422)

        doc.error = None
        doc.model = result.model
        doc.input_tokens += result.input_tokens
        doc.output_tokens += result.output_tokens
        _apply_validation(doc, result.invoice)
        session.commit()
        return JSONResponse(serialize(doc), status_code=201)

    @app.get("/invoices")
    def list_invoices(
        session: DB,
        status: str | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        if status is not None and status not in STATUSES:
            raise HTTPException(422, f"status must be one of {sorted(STATUSES)}")
        q = select(Document).order_by(Document.id.desc())
        if status:
            q = q.where(Document.status == status)
        items = session.scalars(q.limit(limit).offset(offset)).all()
        return {"items": [serialize(d) for d in items], "limit": limit, "offset": offset}

    @app.get("/invoices/export.csv", response_class=PlainTextResponse)
    def export(session: DB, status: str = "approved") -> PlainTextResponse:
        docs = session.scalars(
            select(Document).where(Document.status == status).order_by(Document.id)
        ).all()
        return PlainTextResponse(
            to_csv(docs),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="invoices-{status}.csv"'},
        )

    @app.get("/invoices/{doc_id}")
    def get_invoice(doc_id: int, session: DB) -> dict[str, Any]:
        return serialize(load(session, doc_id), with_events=True)

    @app.patch("/invoices/{doc_id}")
    async def correct(doc_id: int, request: Request, session: DB, actor: Actor) -> dict[str, Any]:
        doc = load(session, doc_id)
        if doc.status in {"approved", "rejected", "failed"}:
            raise HTTPException(409, f"Cannot edit an invoice that is {doc.status}")
        patch = await request.json()
        if not isinstance(patch, dict):
            raise HTTPException(422, "Body must be a JSON object")
        merged = {**(doc.data or {}), **patch}
        try:
            invoice = ExtractedInvoice.model_validate(merged)
        except ValidationError as exc:
            raise HTTPException(422, exc.errors(include_url=False)) from exc
        before = doc.data
        _apply_validation(doc, invoice)
        session.add(
            AuditEvent(document=doc, action="correct", actor=actor, before=before, after=doc.data)
        )
        session.commit()
        return serialize(doc, with_events=True)

    @app.post("/invoices/{doc_id}/approve")
    def approve(doc_id: int, session: DB, actor: Actor) -> dict[str, Any]:
        doc = load(session, doc_id)
        if doc.status not in {"extracted", "needs_review"}:
            raise HTTPException(409, f"Cannot approve an invoice that is {doc.status}")
        blocking = [i for i in doc.issues if i["severity"] == "error"]
        if blocking:
            raise HTTPException(
                409, {"message": "Fix the blocking issues first", "issues": blocking}
            )
        doc.status = "approved"
        session.add(AuditEvent(document=doc, action="approve", actor=actor))
        session.commit()
        return serialize(doc, with_events=True)

    @app.post("/invoices/{doc_id}/reject")
    def reject(doc_id: int, body: RejectBody, session: DB, actor: Actor) -> dict[str, Any]:
        doc = load(session, doc_id)
        if doc.status in {"approved", "rejected"}:
            raise HTTPException(409, f"Invoice is already {doc.status}")
        doc.status = "rejected"
        session.add(
            AuditEvent(document=doc, action="reject", actor=actor, after={"reason": body.reason})
        )
        session.commit()
        return serialize(doc, with_events=True)

    @app.get("/stats")
    def stats(session: DB) -> dict[str, Any]:
        rows = session.execute(
            select(
                Document.status,
                func.count(),
                func.sum(Document.input_tokens),
                func.sum(Document.output_tokens),
            ).group_by(Document.status)
        ).all()
        return {
            "by_status": {s: c for s, c, _, _ in rows},
            "input_tokens": sum(i or 0 for _, _, i, _ in rows),
            "output_tokens": sum(o or 0 for _, _, _, o in rows),
        }

    return app
