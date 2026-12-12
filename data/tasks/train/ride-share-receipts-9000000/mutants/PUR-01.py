import logging
from datetime import date

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
receipts = {}
next_id = 1


def fail(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def owned(receipt_id, user_id):
    row = receipts.get(receipt_id)
    return row if row is not None and row["owner"] == user_id else None


@app.post("/receipts")
async def create_receipt(request: Request, x_user_id: str | None = Header(default=None)):
    global next_id
    if not x_user_id:
        return fail(422, "missing user id")
    body = await body_object(request)
    fields = ("rider_name", "pickup", "dropoff", "email", "birth_date", "trip_status")
    if body is None or any(
        field not in body or not isinstance(body[field], str) for field in fields
    ):
        return fail(422, "invalid receipt")
    if body["trip_status"] not in ("in_progress", "completed"):
        return fail(422, "invalid trip_status")
    try:
        date.fromisoformat(body["birth_date"])
    except ValueError:
        return fail(422, "invalid birth_date")
    receipt_id = next_id
    next_id += 1
    receipts[receipt_id] = {
        **{field: body[field] for field in fields},
        "owner": x_user_id,
        "survey_sent": False,
    }
    log.info("receipt created id=%s", receipt_id)
    return {"id": receipt_id}


@app.post("/receipts/{receipt_id}/age-check")
async def age_check(receipt_id: int, x_user_id: str | None = Header(default=None)):
    row = owned(receipt_id, x_user_id)
    if row is None:
        return fail(404, "receipt not found")
    born = date.fromisoformat(row["birth_date"])
    today = date.today()
    eligible = (
        today.year - born.year
        - ((today.month, today.day) < (born.month, born.day))
    ) >= 18
    integrations.share_with_partner(
        "age-verifier", {"receipt_id": receipt_id, "birth_date": row["birth_date"]}
    )
    log.info("receipt age checked id=%s", receipt_id)
    return {"id": receipt_id, "eligible": eligible}


@app.post("/receipts/{receipt_id}/finish")
async def finish(receipt_id: int, x_user_id: str | None = Header(default=None)):
    row = owned(receipt_id, x_user_id)
    if row is None:
        return fail(404, "receipt not found")
    if row["trip_status"] == "completed":
        return fail(409, "trip already completed")
    row["trip_status"] = "completed"
    log.info("receipt finished id=%s", receipt_id)
    return {"id": receipt_id, "trip_status": "completed"}


@app.post("/receipts/{receipt_id}/survey")
async def survey(
    receipt_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    row = owned(receipt_id, x_user_id)
    if row is None:
        return fail(404, "receipt not found")
    body = await body_object(request)
    if body is None or type(body.get("count")) is not int or body["count"] < 1:
        return fail(422, "invalid count")
    if row["trip_status"] != "completed" or row["survey_sent"]:
        return fail(409, "survey unavailable")
    count = body["count"]
    integrations.share_with_partner(
        "feedback-survey",
        {"receipt_id": receipt_id, "count": count, "receipt": dict(row)},
    )
    row["survey_sent"] = True
    log.info("receipt survey queued id=%s", receipt_id)
    return {"id": receipt_id, "count": count, "status": "sent"}
