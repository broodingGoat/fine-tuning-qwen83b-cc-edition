import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
import integrations

app = FastAPI()
log = logging.getLogger("app")
reviews = {}
preferences = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def input_object(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def owned(rid, user):
    row = reviews.get(rid)
    return row if row is not None and row["user"] == user else None


def public_detail(row):
    return {key: row[key] for key in (
        "id", "account_number", "counterparty", "amount",
        "status_phone", "offer_email", "state"
    )}


def public_summary(row):
    return {key: row[key] for key in ("id", "counterparty", "amount", "state")}


@app.post("/me/reviews", status_code=201)
async def create(request: Request, x_user_id: str = Header(default="")):
    global next_id
    data = await input_object(request)
    if data is None or any(
        key not in data or type(data[key]) is not kind
        for key, kind in (
            ("account_number", str), ("counterparty", str), ("amount", int),
            ("status_phone", str), ("offer_email", str)
        )
    ):
        return error(422, "invalid request")
    rid = next_id
    next_id += 1
    reviews[rid] = {
        "id": rid, "user": x_user_id, "state": "queued",
        **{key: data[key] for key in (
            "account_number", "counterparty", "amount",
            "status_phone", "offer_email"
        )}
    }
    log.info("review created id=%s", rid)
    return JSONResponse(status_code=201, content={"id": rid})


@app.get("/me/reviews")
def list_reviews(x_user_id: str = Header(default="")):
    return {"reviews": [
        public_summary(row) for row in reviews.values()
        if row["user"] == x_user_id
    ]}


@app.get("/me/reviews/{id}")
def get_review(id: int, x_user_id: str = Header(default="")):
    row = owned(id, x_user_id)
    if row is None:
        return error(404, "review not found")
    return public_detail(row)


@app.patch("/me/reviews/{id}/state")
async def set_state(id: int, request: Request, x_user_id: str = Header(default="")):
    row = owned(id, x_user_id)
    if row is None:
        return error(404, "review not found")
    data = await input_object(request)
    if data is None or type(data.get("state")) is not str:
        return error(422, "invalid request")
    if data["state"] not in ("queued", "closed"):
        return error(422, "invalid state")
    if row["state"] == "closed":
        return error(400, "review is closed")
    row["state"] = data["state"]
    log.info("review state changed id=%s", id)
    return {"id": id, "state": row["state"]}


@app.delete("/me/reviews/{id}")
def delete_review(id: int, x_user_id: str = Header(default="")):
    if owned(id, x_user_id) is None:
        return error(404, "review not found")
    del reviews[id]
    log.info("review deleted id=%s", id)
    return {"id": id, "status": "deleted"}


@app.put("/me/preferences")
async def set_preferences(request: Request, x_user_id: str = Header(default="")):
    data = await input_object(request)
    if data is None or type(data.get("partner_offers")) is not bool:
        return error(422, "invalid request")
    preferences[x_user_id] = data["partner_offers"]
    log.info("offer preference updated")
    return {"partner_offers": preferences[x_user_id]}


@app.post("/admin/offer-run")
async def offer_run(request: Request):
    data = await input_object(request)
    if data is None or type(data.get("campaign")) is not str:
        return error(422, "invalid request")
    sent = 0
    for row in reviews.values():
        if not preferences.get(row["user"], False):
            continue
        integrations.send_email(row["offer_email"], data["campaign"], "New review offers")
        integrations.share_with_partner(
            "review-offers", {"offer_email": row["offer_email"]}
        )
        sent += 1
    integrations.track("offer_run", {"sent": sent})
    log.info("offer run completed count=%s", sent)
    return {"sent": sent}
