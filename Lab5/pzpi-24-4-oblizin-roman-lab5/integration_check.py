import asyncio
import base64
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from PIL import Image


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "server"))


async def request(app, method, url, data=None, headers=None):
    path, _, query = url.partition("?")
    body = b"" if data is None else json.dumps(data).encode("utf-8")
    raw_headers = [(b"content-type", b"application/json")]
    raw_headers.extend(
        (key.lower().encode(), value.encode())
        for key, value in (headers or {}).items()
    )
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "path": path,
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "headers": raw_headers,
        "scheme": "http",
        "server": ("localhost", 8000),
        "client": ("127.0.0.1", 12345),
    }
    messages = []
    received = False

    async def receive():
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    status = next(message["status"] for message in messages
                  if message["type"] == "http.response.start")
    payload = b"".join(message.get("body", b"") for message in messages
                       if message["type"] == "http.response.body")
    try:
        result = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        result = payload
    return status, result


async def check(app):
    assert (await request(app, "GET", "/health"))[0] == 200
    assert (await request(app, "GET", "/"))[0] == 200
    assert (await request(app, "GET", "/static/app.js"))[0] == 200
    for page in ("pets", "feeders", "feeder", "plans", "commands", "history", "admin"):
        assert (await request(app, "GET", f"/static/{page}.html"))[0] == 200
    assert (await request(app, "GET", "/static/icon.ico"))[0] == 200

    status, user = await request(app, "POST", "/users", {
        "name": "Роман", "email": "check@example.com",
    })
    assert status == 201
    owner = {"X-API-Key": user["api_key"]}
    status, pet = await request(app, "POST", "/pets", {
        "name": "Мурчик", "species": "cat",
    }, owner)
    assert status == 201
    status, feeder = await request(app, "POST", "/feeders", {
        "pet_id": pet["id"],
        "name": "Кухня",
        "serial_number": "CHECK-1",
        "timezone": "Europe/Kyiv",
        "daily_limit_grams": 90,
    }, owner)
    assert status == 201
    Image.open(BytesIO(base64.b64decode(feeder["pairing_qr_png"]))).verify()
    device = {"X-Device-Key": feeder["device_key"]}
    admin = {"X-Admin-Key": "integration-admin-key"}
    assert (await request(app, "PUT", f"/admin/feeders/{feeder['id']}/status",
                          {"status": "online"}, admin))[0] == 200

    status, plan = await request(app, "POST", "/plans", {
        "feeder_id": feeder["id"],
        "local_time": "08:00",
        "timezone": "Europe/Kyiv",
        "portion_grams": 20,
        "enabled": True,
    }, owner)
    assert status == 201
    status, plans = await request(app, "GET", "/device/plans", headers=device)
    assert status == 200 and plans[0]["id"] == plan["id"]

    command_data = {
        "operation_id": "check-manual-1",
        "feeder_id": feeder["id"],
        "plan_id": None,
        "plan_version": None,
        "requested_grams": 20,
        "source": "manual",
    }
    status, command = await request(app, "POST", "/commands", command_data, owner)
    assert status == 201
    assert (await request(app, "POST", "/commands", command_data, owner))[0] == 409
    status, pending = await request(app, "GET", "/device/commands/next",
                                    headers=device)
    assert status == 200 and pending["id"] == command["id"]
    for phase, grams in (("before", 10), ("after", 30)):
        status, _ = await request(app, "POST", "/measurements", {
            "command_id": command["id"],
            "phase": phase,
            "mass_grams": grams,
            "reliable": True,
        }, device)
        assert status == 201
    status, summary = await request(app, "GET",
                                    f"/commands/{command['id']}/summary",
                                    headers=owner)
    assert status == 200 and summary["status"] == "completed"
    assert summary["actual_grams"] == 20

    image = Image.new("RGB", (4, 4), "red")
    stream = BytesIO()
    image.save(stream, format="PNG")
    photo = base64.b64encode(stream.getvalue()).decode("ascii")
    status, record = await request(app, "POST", "/maintenance", {
        "feeder_id": feeder["id"],
        "action": "refill",
        "note": "Корм додано",
        "photo_base64": photo,
    }, owner)
    assert status == 201 and record["photo_base64"] == photo
    status, records = await request(app, "GET",
                                    f"/maintenance?feeder_id={feeder['id']}",
                                    headers=owner)
    assert status == 200 and len(records) == 1
    assert (await request(app, "GET", "/admin/stats", headers=admin))[0] == 200
    assert (await request(app, "GET", "/admin/export", headers=admin))[0] == 200
    assert (await request(app, "GET", "/admin/backup.sql", headers=admin))[0] == 200
    return {"feeder_id": feeder["id"], "command_id": command["id"]}


def main():
    with TemporaryDirectory() as folder:
        database = Path(folder) / "petfeeder.db"
        os.environ["PETFEEDER_DB_URL"] = f"sqlite:///{database.as_posix()}"
        os.environ["PETFEEDER_ADMIN_KEY"] = "integration-admin-key"
        import main as server
        result = asyncio.run(check(server.app))
        server.engine.dispose()
    print("Інтеграційна перевірка пройшла:", result)


if __name__ == "__main__":
    main()
