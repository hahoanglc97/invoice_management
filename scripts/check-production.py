#!/usr/bin/env python3
"""Exercise offline workflows and measure warm reads under OCR on disposable servers."""
import argparse
import concurrent.futures
import hashlib
import http.cookiejar
import json
import os
import statistics
import struct
import time
import urllib.request
import uuid
import zlib


def image(width, height):
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    compressor = zlib.compressobj()
    row = b"\x00" + b"\xff" * width
    compressed = b"".join(compressor.compress(row) for _ in range(height)) + compressor.flush()
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", compressed) + chunk(b"IEND", b""))


class Client:
    def __init__(self, origin):
        self.origin = origin
        self.session = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.headers = {"Origin": origin}
        data = {"username": os.environ["TEST_OWNER_USERNAME"], "password": os.environ["TEST_OWNER_PASSWORD"]}
        self.headers["X-CSRF-Token"] = self.json("/auth/login", "POST", data)["csrf_token"]

    def fetch(self, path, method="GET", data=None, headers=None):
        request = urllib.request.Request(self.origin + "/api" + path, data=data, method=method,
                                         headers=self.headers | (headers or {}))
        with self.session.open(request, timeout=15) as response:
            return response.read()

    def json(self, path, method="GET", data=None, version=None):
        headers = {"Content-Type": "application/json"}
        if version is not None:
            headers["If-Match"] = f'"{version}"'
        if method != "GET":
            headers["Idempotency-Key"] = str(uuid.uuid4())
        return json.loads(self.fetch(path, method, json.dumps(data).encode() if data is not None else None, headers))


def seed(client):
    label = "PHASE7-" + str(uuid.uuid4())
    supplier = client.json("/suppliers", "POST", {"name": label})
    product = client.json("/products", "POST", {"canonical_name": label, "base_unit": "gói"})
    unit = client.json("/products/" + product["id"])["units"][0]
    invoice = client.json("/invoices", "POST", {"invoice_number": label, "invoice_date": "2026-11-27",
        "supplier_id": supplier["id"], "monetary_scale": "1", "subtotal_amount": "18000",
        "total_amount": "18000", "adjustment_amount": "0"})
    iid = invoice["id"]
    client.json("/invoices/" + iid + "/items", "POST", {"line_number": 1, "product_id": product["id"],
        "raw_quantities": [{"quantity": "2", "product_unit_id": unit["id"]}],
        "gross_amount": "18000", "discount_amount": "0"}, version=1)
    original = image(1000, 600)
    client.fetch(f"/invoices/{iid}/pages/1/content", "PUT", original, {"If-Match": '"2"', "Content-Type": "image/png"})
    client.json("/invoices/" + iid + "/commit", "POST", {}, version=3)
    page = client.json("/invoices/" + iid)["pages"][0]
    return {"invoice": iid, "asset": page["asset_id"], "digest": hashlib.sha256(original).hexdigest(),
            "supplier": supplier["id"]}


def validate(client, record):
    invoice = client.json("/invoices/" + record["invoice"])
    assert invoice["status"] == "committed" and int(invoice["total_amount"].split(".")[0]) == 18000
    assert hashlib.sha256(client.fetch("/assets/" + record["asset"] + "/content")).hexdigest() == record["digest"]
    assert b"18000" in client.fetch("/exports/purchases?supplier_id=" + record["supplier"])


def upload(client):
    boundary = uuid.uuid4().hex
    photos = [image(5000, 4000), image(1200, 900)]
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="page-{index}.png"\r\n'
             f'Content-Type: image/png\r\n\r\n'.encode() + photo + b"\r\n"
             for index, photo in enumerate(photos, 1)]
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="groups"\r\n\r\n'.encode()
                 + b'{"groups":[[{"file_index":0},{"file_index":1}]],"vision_consent":false}\r\n')
    parts.append(f"--{boundary}--\r\n".encode())
    return json.loads(client.fetch("/assets/upload", "POST", b"".join(parts), {
        "Content-Type": "multipart/form-data; boundary=" + boundary, "Idempotency-Key": str(uuid.uuid4())}))


def load(client):
    response = upload(client)
    invoice_id = response["documents"][0]["invoice_id"]
    jobs_url = "/jobs?invoice_id=" + invoice_id

    def status():
        return client.json(jobs_url)["items"][0]["status"]

    start = time.monotonic()
    deadline = start + 45
    while status() == "queued" and time.monotonic() < deadline:
        time.sleep(0.05)
    if status() != "running":
        raise SystemExit("OCR did not enter running state.")
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        def sample(index):
            path = ("/reports/purchases?limit=30", "/dashboard", "/invoices?limit=30")[index % 3]
            start = time.monotonic()
            client.fetch(path)
            return (time.monotonic() - start) * 1000

        client.fetch("/reports/purchases?limit=30")
        samples = list(pool.map(sample, range(90)))
    while status() == "running" and time.monotonic() < deadline:
        time.sleep(0.1)
    if status() != "completed":
        raise SystemExit("OCR did not complete.")
    job_id = response["documents"][0]["job_id"]
    if len(client.json("/jobs/" + job_id + "/ocr")) != 2:
        raise SystemExit("Both OCR pages were not saved.")
    p95 = statistics.quantiles(samples, n=20, method="inclusive")[18]
    print(json.dumps({"reads": len(samples), "p95_ms": round(p95, 1), "ocr_seconds": round(time.monotonic() - start, 2)}, ensure_ascii=False))
    if p95 >= 500:
        raise SystemExit("Warm-read target exceeded.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("seed", "validate", "load"))
    parser.add_argument("origin")
    parser.add_argument("fixture", type=argparse.FileType("r+"))
    args = parser.parse_args()
    client = Client(args.origin)
    if args.action == "seed":
        record = seed(client)
        validate(client, record)
        json.dump(record, args.fixture)
    elif args.action == "validate":
        validate(client, json.load(args.fixture))
    else:
        load(client)


if __name__ == "__main__":
    main()
