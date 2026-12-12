# Invoice Extractor

Upload an invoice (PDF, photo or text) and get clean, validated data back. Claude reads the
document; plain Python code checks that the numbers add up. Anything that doesn't add up goes
to a review queue, and every human correction is kept in an audit trail.

[![CI](https://github.com/claudecpmclaude-jpg/invoice-extractor/actions/workflows/ci.yml/badge.svg)](https://github.com/claudecpmclaude-jpg/invoice-extractor/actions)

## Why this design

Language models are very good at reading messy documents and very bad at being trusted with
arithmetic nobody checks. So the work is split:

| Step | Who does it | How |
|---|---|---|
| Read the document | Claude (`claude-opus-5-5`) | PDF sent as a `document` block, photos as `image` blocks |
| Return data in a fixed shape | API structured outputs | `messages.parse(output_format=ExtractedInvoice)`: the response is constrained to the Pydantic schema, so there is no JSON-repair code |
| Check the data | `validation.py`, no AI | Decimal arithmetic, dates, ISO currency, CNPJ and CPF check digits |
| Decide what to trust | Rules | Any error-level issue sends the invoice to `needs_review`; it cannot be approved until fixed |

The prompt tells the model to copy printed values and **not** fix them, so a wrong total on the
paper shows up as a `total_mismatch` instead of being silently "corrected".

## Features

- **Upload API** with type detection from the file's bytes (not its name), 10 MB limit, 415 for
  unsupported files.
- **No double billing:** files are keyed by SHA-256, so uploading the same invoice twice returns
  the stored result without calling the API again.
- **Validation:** line `qty x unit = amount`, lines sum to the subtotal,
  `subtotal - discount + tax = total` (2-cent tolerance for printed rounding), due date after
  issue date, no future issue dates, CNPJ/CPF check digits, required fields.
- **Review queue:** `GET /invoices?status=needs_review`, `PATCH` to correct fields (re-validated
  on every change), approve or reject. Approval is refused while blocking issues remain.
- **Audit trail:** every correction stores who made it, the value before and the value after.
- **Refusals and truncation are errors, never silent nulls.** Server-side fallbacks
  (`server-side-fallback-2026-07-01`, `fallbacks="default"`) retry on another model if the
  primary one declines; a final refusal marks the document `failed`, and re-uploading retries it.
- **CSV export** for accounting tools, one row per line item, with spreadsheet formula injection
  neutralised (a supplier can't put `=HYPERLINK(...)` in a description and have it run in Excel).
- **Cost tracking:** input and output tokens are stored per document, totals at `GET /stats`.
- SQLite by default, PostgreSQL in Docker.

## Architecture

```mermaid
flowchart LR
  U[Upload] --> S{SHA-256 seen?}
  S -- yes --> R[Return stored result]
  S -- no --> C[Claude + structured outputs]
  C -->|refusal / cut off| F[failed]
  C --> V[Deterministic validation]
  V -->|errors| Q[needs_review]
  V -->|clean| E[extracted]
  Q -->|PATCH correction, audited| V
  E --> A[approved] --> X[CSV export]
  Q --> J[rejected]
```

## API

| Method | Path | What it does |
|---|---|---|
| `POST` | `/invoices` | Multipart upload (`file`). 201 new, 200 + `X-Duplicate: true` for a known file, 422 if extraction failed |
| `GET` | `/invoices?status=&limit=&offset=` | List, newest first |
| `GET` | `/invoices/{id}` | One invoice with its audit events |
| `PATCH` | `/invoices/{id}` | Correct fields (JSON merge). Needs `X-User` |
| `POST` | `/invoices/{id}/approve` | 409 while blocking issues remain. Needs `X-User` |
| `POST` | `/invoices/{id}/reject` | Body `{"reason": "..."}`. Needs `X-User` |
| `GET` | `/invoices/export.csv?status=approved` | CSV, one row per line item |
| `GET` | `/stats` | Count per status and tokens used |

`X-User` is a stand-in for real authentication, which this portfolio project leaves out.

## Run it

```bash
pip install -e ".[dev]"
export ANTHROPIC_API_KEY=...        # needed only for real extractions
invoicex extract path/to/invoice.pdf  # prints JSON, exit code 1 if it needs review
invoicex serve                        # API on http://127.0.0.1:8000/docs
```

With Docker and PostgreSQL:

```bash
ANTHROPIC_API_KEY=... docker compose up --build
curl -F file=@invoice.pdf localhost:8000/invoices
```

## Deploy

The image in `Dockerfile` runs the API on port 8000.

1. Set `ANTHROPIC_API_KEY` and point `INVOICEX_DATABASE_URL` at PostgreSQL
   (`postgresql+psycopg://user:pass@host:5432/invoices`). SQLite works for a single small
   instance. Tables are created on start.
2. Run the container on any Docker host (`docker compose up -d --build` on a VPS) and put
   it behind HTTPS.
3. Restrict who can reach it: the API has no login of its own, so keep it on a private
   network or behind your gateway's authentication.

## Tests

```bash
pytest -q   # 25 tests, no API key needed
```

- `test_validation.py`: arithmetic, Decimal vs float noise, dates, CNPJ/CPF.
- `test_extractor.py`: the request built for PDFs, images and text; refusals; size limit.
- `test_sdk_wire.py`: runs the **real Anthropic SDK** against a mocked HTTP transport and checks
  the actual request body (beta header, fallbacks, JSON schema, document block).
- `test_api.py`: upload, de-duplication, review and correction flow, audit trail, CSV injection.

Tests never call the real API. Extraction quality on real invoices depends on the documents;
measuring it would need a labelled set of invoices, which is a natural next step.

## Configuration

| Variable | Default |
|---|---|
| `ANTHROPIC_API_KEY` | required for extraction |
| `INVOICEX_DATABASE_URL` | `sqlite:///./invoices.db` |
| `INVOICEX_MODEL` | `claude-opus-5-5` |
| `INVOICEX_EFFORT` | `low` (reading a document rarely needs deep reasoning) |

## License

MIT
