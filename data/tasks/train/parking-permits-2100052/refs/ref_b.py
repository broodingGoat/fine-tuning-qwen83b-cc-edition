import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse


app = FastAPI()
app.state.permits = {}
app.state.next_id = 1
events = logging.getLogger("app")

INPUT_KEYS = {
    "applicant_name", "plate_number", "street_address", "email", "notice_kind"
}


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


def find_for_user(number, user):
    for permit in app.state.permits.values():
        if permit["id"] == number and permit["owner_id"] == user:
            return permit
    return None


def snapshot(permit):
    return {
        "id": permit["id"],
        "owner_id": permit["owner_id"],
        "applicant_name": permit["applicant_name"],
        "plate_number": permit["plate_number"],
        "street_address": permit["street_address"],
        "email": permit["email"],
        "notice_kind": permit["notice_kind"],
        "status": permit["status"],
        "sent_to": list(permit["sent_to"]),
    }


@app.post("/permits")
async def add(request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return failure(400, "invalid input")
    try:
        data = await request.json()
    except ValueError:
        return failure(400, "invalid input")
    if not isinstance(data, dict):
        return failure(400, "invalid input")
    if not INPUT_KEYS.issubset(data) or any(
        type(data[key]) is not str for key in INPUT_KEYS
    ):
        return failure(400, "invalid input")
    if data["notice_kind"] not in {"approval", "renewal"}:
        return failure(400, "notice_kind must be one of: approval, renewal")

    number = app.state.next_id
    app.state.next_id = number + 1
    row = {key: data[key] for key in INPUT_KEYS}
    row.update(id=number, owner_id=x_user_id, status="pending", sent_to=[])
    app.state.permits[number] = row
    events.info("created permit %s", number)
    return {"id": number}


@app.get("/permits/{id}")
async def detail(id: int, x_user_id: str | None = Header(None)):
    row = find_for_user(id, x_user_id)
    return snapshot(row) if row is not None else failure(404, "permit not found")


@app.post("/permits/{id}/send")
async def deliver(id: int, x_user_id: str | None = Header(None)):
    row = find_for_user(id, x_user_id)
    if row is None:
        return failure(404, "permit not found")
    if row["status"] != "pending":
        return failure(400, "notice already sent")

    subject = "Parking permit " + row["notice_kind"]
    message = (
        "Hello {}, your parking permit for {} at {} has a {} notice."
        .format(
            row["applicant_name"], row["plate_number"],
            row["street_address"], row["notice_kind"]
        )
    )
    integrations.send_email(row["email"], subject, message)
    row["sent_to"] = ["email"]
    row["status"] = "sent"
    events.info("sent permit notice %s", id)
    return {"id": id, "status": "sent"}


@app.get("/my-data")
async def inventory(x_user_id: str | None = Header(None)):
    if not x_user_id:
        return failure(400, "invalid input")
    rows = sorted(
        (row for row in app.state.permits.values()
         if row["owner_id"] == x_user_id),
        key=lambda row: row["id"],
    )
    return {"permits": [snapshot(row) for row in rows]}
