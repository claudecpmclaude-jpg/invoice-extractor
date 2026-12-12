import csv
import io
from pathlib import Path

from conftest import invoice

from invoicex.extractor import ExtractionRefused

SAMPLE = (Path(__file__).parent / "fixtures" / "invoice-ok.txt").read_bytes()
USER = {"X-User": "kevin"}


def upload(client, data=SAMPLE, name="nota.txt"):
    return client.post("/invoices", files={"file": (name, data, "application/octet-stream")})


def test_upload_extracts_and_validates(client, fake):
    r = upload(client)
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "extracted"
    assert body["data"]["total"] == 4200
    assert body["usage"] == {"input_tokens": 1500, "output_tokens": 300}
    assert fake.calls == [(len(SAMPLE), "text/plain")]


def test_same_file_twice_is_not_extracted_twice(client, fake):
    first = upload(client).json()
    r = upload(client, name="renamed.txt")
    assert r.status_code == 200 and r.headers["X-Duplicate"] == "true"
    assert r.json()["id"] == first["id"]
    assert len(fake.calls) == 1


def test_unsupported_and_oversized_files(client, fake):
    assert upload(client, b"\x00\x9f\x92\x96").status_code == 415
    assert upload(client, b"").status_code == 422
    assert upload(client, b"a" * (10 * 1024 * 1024 + 1)).status_code == 413
    assert fake.calls == []


def test_bad_numbers_go_to_review_then_correction_fixes_them(client, fake):
    fake.queue.append(invoice(total=4300))
    doc = upload(client).json()
    assert doc["status"] == "needs_review"
    assert "total_mismatch" in {i["code"] for i in doc["issues"]}

    assert client.post(f"/invoices/{doc['id']}/approve", headers=USER).status_code == 409
    assert client.get("/invoices", params={"status": "needs_review"}).json()["items"]

    r = client.patch(f"/invoices/{doc['id']}", json={"total": 4200}, headers=USER)
    assert r.status_code == 200
    fixed = r.json()
    assert fixed["status"] == "extracted"
    event = fixed["events"][0]
    assert event["actor"] == "kevin"
    assert (event["before"]["total"], event["after"]["total"]) == (4300, 4200)

    approved = client.post(f"/invoices/{doc['id']}/approve", headers=USER).json()
    assert approved["status"] == "approved"
    locked = client.patch(f"/invoices/{doc['id']}", json={"total": 1}, headers=USER)
    assert locked.status_code == 409


def test_edits_require_a_user_and_valid_data(client):
    doc = upload(client).json()
    assert client.patch(f"/invoices/{doc['id']}", json={"total": 1}).status_code == 422
    r = client.patch(f"/invoices/{doc['id']}", json={"total": "lots"}, headers=USER)
    assert r.status_code == 422
    r = client.patch(f"/invoices/{doc['id']}", json={"hacked": True}, headers=USER)
    assert r.status_code == 422


def test_refusal_is_recorded_and_a_retry_upload_can_succeed(client, fake):
    fake.queue.append(ExtractionRefused("declined"))
    r = upload(client)
    assert r.status_code == 422 and r.json()["status"] == "failed"
    r = upload(client)
    assert r.status_code == 201 and r.json()["status"] == "extracted"
    assert len(fake.calls) == 2


def test_reject_and_stats(client, fake):
    doc = upload(client).json()
    r = client.post(f"/invoices/{doc['id']}/reject", json={"reason": "duplicate"}, headers=USER)
    assert r.json()["status"] == "rejected"
    stats = client.get("/stats").json()
    assert stats["by_status"] == {"rejected": 1}
    assert stats["input_tokens"] == 1500


def test_csv_export_one_row_per_line_and_formula_injection_is_neutralised(client, fake):
    lines = invoice().model_dump()["line_items"]
    lines[0]["description"] = '=HYPERLINK("http://evil","click")'
    fake.queue.append(invoice(line_items=lines))
    doc = upload(client).json()
    client.post(f"/invoices/{doc['id']}/approve", headers=USER)

    r = client.get("/invoices/export.csv")
    assert r.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert len(rows) == 3
    assert rows[0]["description"].startswith("'=")
    assert rows[2]["amount"] == "1200.0"
    assert rows[0]["seller_tax_id"] == "11.222.333/0001-81"
