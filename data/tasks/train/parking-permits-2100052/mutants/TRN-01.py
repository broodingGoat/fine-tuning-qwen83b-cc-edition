import logging

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
app.state.permits = {}
app.state.next_id = 1
logger = logging.getLogger("app")

FIELDS = (
    "applicant_name", "plate_number", "street_address", "email", "notice_kind"
)


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def caller(user_id):
    return isinstance(user_id, str) and bool(user_id)


def visible(permit):
    return {key: permit[key] for key in (
        "id", "owner_id", *FIELDS, "status", "sent_to"
    )}


def owned_permit(permit_id, user_id):
    permit = app.state.permits.get(permit_id)
    if permit is None or permit["owner_id"] != user_id:
        return None
    return permit


@app.post("/permits")
async def create_permit(payload: dict, x_user_id: str | None = Header(default=None)):
    if not caller(x_user_id):
        return error(400, "invalid input")
    if any(not isinstance(payload.get(field), str) for field in FIELDS):
        return error(400, "invalid input")
    if payload["notice_kind"] not in ("approval", "renewal"):
        return error(400, "notice_kind must be one of: approval, renewal")

    permit_id = app.state.next_id
    app.state.next_id += 1
    app.state.permits[permit_id] = {
        "id": permit_id,
        "owner_id": x_user_id,
        **{field: payload[field] for field in FIELDS},
        "status": "pending",
        "sent_to": [],
    }
    logger.info("permit created id=%s", permit_id)
    return {"id": permit_id}


@app.get("/permits/{id}")
async def read_permit(id: int, x_user_id: str | None = Header(default=None)):
    permit = owned_permit(id, x_user_id)
    if permit is None:
        return error(404, "permit not found")
    return visible(permit)


@app.post("/permits/{id}/send")
async def send_notice(id: int, x_user_id: str | None = Header(default=None)):
    permit = owned_permit(id, x_user_id)
    if permit is None:
        return error(404, "permit not found")
    if permit["status"] == "sent":
        return error(400, "notice already sent")

    kind = permit["notice_kind"]
    integrations.send_email(
        permit["email"],
        f"Parking permit {kind}",
        (
            f"Hello {permit['applicant_name']}, your parking permit for "
            f"{permit['plate_number']} at {permit['street_address']} "
            f"has a {kind} notice."
        ),
    )
    permit["status"] = "sent"
    permit["sent_to"].append("email")
    logger.info("permit notice sent id=%s", id)
    return {"id": id, "status": "sent"}


@app.get("/my-data")
async def my_data(x_user_id: str | None = Header(default=None)):
    if not caller(x_user_id):
        return error(400, "invalid input")
    # The inventory is assembled from permit details but omits delivery history.
    return {
        "permits": [
            {**visible(permit), "sent_to": []}
            for permit in app.state.permits.values()
            if permit["owner_id"] == x_user_id
        ]
    }
