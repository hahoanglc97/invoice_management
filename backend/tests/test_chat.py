from uuid import uuid4

from app.ingestion import processing as queue
from test_business import business
from test_extraction import png
from test_review import unique_image


def token():
    return {"Idempotency-Key": str(uuid4())}


def new_chat(request):
    return request("POST", "/chat/sessions", {}, status=201).json()["id"]


def history(request, sid):
    return request("GET", f"/chat/sessions/{sid}/messages").json()["items"]


def test_chat_upload_replay_progress_evidence_and_stream(business):
    request, client, engine = business
    sid, other = new_chat(request), new_chat(request)
    image = png()
    key = token()

    def upload():
        return request("POST", f"/assets/upload?chat_session_id={sid}", headers=key, status=202,
                       files={"files": ("fixture.png", image, "image/png")}, form={"text": "Hóa đơn thử"}).json()

    initial = upload()
    assert upload() == initial
    user, assistant = history(request, sid)
    assert user["body"] == "Hóa đơn thử"
    assert user["attachments"][0]["original_filename"] == "fixture.png"
    assert assistant["status"] == "pending"
    job = queue.claim(engine)
    assert str(job["id"]) == initial["documents"][0]["job_id"]
    assert history(request, sid)[1]["invoices"][0]["status"] == "processing"
    assert queue.finish(engine, job, [], [])
    assert history(request, sid)[1]["status"] == "complete"
    stream = client.get(initial["chat"]["stream_url"])
    assert stream.status_code == 200
    assert "event: delta" in stream.text and "event: final" in stream.text
    assert client.get(initial["chat"]["stream_url"]).text == stream.text
    assert len(history(request, sid)) == 2
    request("GET", f"/chat/sessions/{other}/stream?message_id={assistant['id']}", status=404)
    source = assistant["evidence"][0]["content_url"]
    assert client.get(source).content == image


def test_scoped_natural_clarification_atomic_apply_and_lookup(business):
    request, client, _ = business
    label = "CHAT-" + str(uuid4())
    sid = new_chat(request)
    supplier = request("POST", "/suppliers", {"name": label}, status=201).json()
    product = request("POST", "/products", {"canonical_name": label, "base_unit": "gói"}, status=201).json()
    request("POST", f"/products/{product['id']}/units", {"unit_name": "thùng", "conversion_factor": "30"},
            version=1, status=201)
    invoice = request("POST", "/invoices", {"invoice_number": label, "supplier_id": supplier["id"],
        "invoice_date": "2026-11-26", "subtotal_amount": "340000", "adjustment_amount": "0", "total_amount": "340000"},
        status=201).json()
    iid = invoice["id"]
    request("PUT", f"/invoices/{iid}/pages/1/content", version=1, headers={"Content-Type": "image/png"},
            content=unique_image())
    request("POST", f"/invoices/{iid}/items", {"product_id": product["id"], "line_number": 1,
        "raw_quantities": [{"quantity": "4", "raw_unit": "T"}], "printed_line_amount": "340",
        "gross_amount": "340000", "discount_amount": "0"}, version=2, status=201)

    tasks = request("GET", f"/reviews?invoice_id={iid}").json()["items"]
    scope = {"invoice_id": iid, "invoice_version": 3,
             "review_task_ids": [entry["id"] for entry in tasks if entry["issue_code"] in {"scale", "quantity"}]}
    route = f"/chat/sessions/{sid}/messages"
    request("POST", route, {"text": "Đơn vị là thùng, giá ghi theo nghìn đồng", **scope, "invoice_id": str(uuid4())},
            headers=token(), status=404)
    other = request("POST", "/invoices", {}, status=201).json()
    request("POST", route, {"text": "Đơn vị là thùng, giá ghi theo nghìn đồng",
            **scope, "invoice_id": other["id"], "invoice_version": 1}, headers=token(), status=409)
    request("POST", route, {"text": "Có lẽ giá ghi theo nghìn đồng", **scope}, headers=token(), status=202)
    assert "proposal" not in history(request, sid)[-1]["metadata"]
    message = {"text": "Đơn vị là thùng, giá ghi theo nghìn đồng.", **scope}
    key = token()
    pair = request("POST", route, message, headers=key, status=202).json()
    assert pair == request("POST", route, message, headers=key, status=202).json()
    assert history(request, sid)[-1]["metadata"]["proposal"]["version"] == 3
    assert request("GET", f"/invoices/{iid}").json()["monetary_scale"] is None
    apply = route + "/" + pair["assistant_message_id"] + "/confirm"
    confirmed_key = token()
    reply = request("POST", apply, {"commit_when_ready": True}, headers=confirmed_key, status=202).json()
    assert request("POST", apply, {"commit_when_ready": True}, headers=confirmed_key, status=202).json() == reply
    request("POST", apply, {"commit_when_ready": True}, headers=token(), status=409)
    assert request("GET", f"/invoices/{iid}").json()["status"] == "committed"
    assert request("GET", f"/invoice-items?invoice_id={iid}").json()["items"][0]["base_quantity"] == "120.000000"
    fresh = new_chat(request)
    request("POST", f"/chat/sessions/{fresh}/messages", {"text": "Tìm hóa đơn số " + label}, headers=token(), status=202)
    cited = history(request, fresh)[-1]
    assert cited["invoices"][0]["id"] == iid
    assert cited["invoices"][0]["items"][0]["amount"] == "340000.000000"
    assert client.get(cited["evidence"][0]["content_url"]).status_code == 200
    request("POST", f"/chat/sessions/{fresh}/messages", {"text": "Tìm hóa đơn số không có"}, headers=token(), status=202)
    assert history(request, fresh)[-1]["invoices"] == []


def test_chat_rejects_a_stale_proposal_after_manual_edit(business):
    request, _, _ = business
    sid = new_chat(request)
    entry = request("POST", "/invoices", {}, status=201).json()
    iid = entry["id"]
    task = next(row for row in request("GET", f"/reviews?invoice_id={iid}").json()["items"] if row["issue_code"] == "date")
    route = f"/chat/sessions/{sid}/messages"
    reply = request("POST", route, {"text": "Ngày là 12/11/2026", "invoice_id": iid,
        "invoice_version": 1, "review_task_ids": [task["id"]]}, headers=token(), status=202).json()
    request("PATCH", f"/invoices/{iid}", {"notes": "edited elsewhere"}, version=1)
    request("POST", route + "/" + reply["assistant_message_id"] + "/confirm", {},
            headers=token(), status=412)
    assert request("GET", f"/invoices/{iid}").json()["invoice_date"] is None
