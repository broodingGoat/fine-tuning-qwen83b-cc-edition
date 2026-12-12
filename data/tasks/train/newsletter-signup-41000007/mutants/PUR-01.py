import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
people = {}
ids = itertools.count(1)


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def subscriber(request):
    user_id = request.headers.get("X-User-Id")
    if not user_id:
        return None, error(400, "missing user id")
    if user_id not in people:
        return None, error(404, "unknown user")
    return people[user_id], None


@app.post("/signup")
async def signup(request: Request):
    data = await body_object(request)
    if data is None:
        return error(400, "invalid input")
    for key in ("email", "name", "reminder_phone", "offer_phone"):
        if not isinstance(data.get(key), str):
            return error(400, "invalid input")
    interests = data.get("interests")
    if not isinstance(interests, list) or not all(
        isinstance(item, str) for item in interests
    ):
        return error(400, "invalid input")
    if "offer_updates" in data:
        if not isinstance(data["offer_updates"], str):
            return error(400, "invalid input")
        if data["offer_updates"] not in ("yes", "no"):
            return error(422, "invalid offer_updates")

    user_id = str(next(ids))
    people[user_id] = {
        "email": data["email"],
        "name": data["name"],
        "interests": list(interests),
        "reminder_phone": data["reminder_phone"],
        "offer_phone": data["offer_phone"],
        "offer_updates": data.get("offer_updates"),
        "reminded": set(),
    }
    log.info("subscriber created id=%s", user_id)
    return {"id": user_id}


@app.post("/me/edition/remind")
async def remind(request: Request):
    person, failure = subscriber(request)
    if failure is not None:
        return failure
    data = await body_object(request)
    if data is None or not isinstance(data.get("edition"), str):
        return error(400, "invalid input")
    edition = data["edition"]
    if edition in person["reminded"]:
        return error(409, "reminder already sent")
    integrations.send_sms(person["reminder_phone"], f"Edition {edition} is ready.")
    person["reminded"].add(edition)
    log.info("edition reminder sent id=%s", request.headers["X-User-Id"])
    return {"edition": edition, "status": "sent"}


@app.post("/me/offer_updates/withdraw")
async def withdraw(request: Request):
    person, failure = subscriber(request)
    if failure is not None:
        return failure
    person["offer_updates"] = "no"
    log.info("offer updates withdrawn id=%s", request.headers["X-User-Id"])
    return {"offer_updates": "no"}


@app.post("/admin/offers/run")
async def run_offers():
    texts = shared = 0
    for user_id, person in people.items():
        if person["offer_updates"] != "yes":
            continue
        integrations.send_sms(person["offer_phone"], "New partner offers are here.")
        texts += 1
        # A reused contact export adds the reminder-only number.
        integrations.share_with_partner(
            "newsletter_offers",
            {
                "email": person["email"],
                "name": person["name"],
                "interests": list(person["interests"]),
                "reminder_phone": person["reminder_phone"],
            },
        )
        shared += 1
        log.info("offer update dispatched id=%s", user_id)
    return {"texts_sent": texts, "partners_shared": shared}
