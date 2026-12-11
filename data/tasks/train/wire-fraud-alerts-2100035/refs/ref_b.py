import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")


class Queue:
    def __init__(self):
        self.next_id = 1
        self.people = {}
        self.cases = {}

    def person(self, user):
        return self.people.setdefault(
            user, {"contact": None, "choice": None, "sent_to": []}
        )

    def case(self, case_id, user):
        row = self.cases.get(case_id)
        if row is None or row["user"] != user:
            return None
        return row


queue = Queue()


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


def who(request):
    return request.headers.get("X-User-Id")


async def fields(request, schema):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    for name, kind in schema.items():
        if name not in value or type(value[name]) is not kind:
            return None
    return value


def view(row):
    return {k: v for k, v in row.items() if k != "user"}


@app.put("/me/contact")
async def contact(request: Request):
    user = who(request)
    body = await fields(request, {"contact_email": str, "review_alert_phone": str})
    if not user or body is None:
        return error(422, "invalid input")
    result = {k: body[k] for k in ("contact_email", "review_alert_phone")}
    queue.person(user)["contact"] = result
    logger.info("contact saved")
    return result


@app.post("/me/reviews")
async def create(request: Request):
    user = who(request)
    names = {
        "account_number": str, "counterparty_name": str,
        "counterparty_account": str, "amount_cents": int, "review_note": str,
    }
    body = await fields(request, names)
    if not user or body is None:
        return error(422, "invalid input")
    case_id = queue.next_id
    queue.next_id += 1
    queue.cases[case_id] = {
        "id": case_id, "user": user,
        **{key: body[key] for key in names}, "status": "open",
    }
    logger.info("review added")
    return {"id": case_id}


@app.get("/me/reviews/{case_id}")
async def read(case_id: int, request: Request):
    user = who(request)
    if not user:
        return error(422, "invalid input")
    row = queue.case(case_id, user)
    if row is None:
        return error(404, "review not found")
    return view(row)


@app.patch("/me/reviews/{case_id}")
async def change(case_id: int, request: Request):
    user = who(request)
    body = await fields(request, {"status": str})
    if not user or body is None:
        return error(422, "invalid input")
    row = queue.case(case_id, user)
    if row is None:
        return error(404, "review not found")
    status = body["status"]
    if status not in ("open", "resolved"):
        return error(400, "status must be one of: open, resolved")
    if row["status"] == "resolved":
        return error(400, "review already resolved")
    row["status"] = status
    logger.info("review changed")
    return {"id": case_id, "status": status}


@app.put("/me/preferences")
async def preference(request: Request):
    user = who(request)
    body = await fields(request, {"partner_offers": bool})
    if not user or body is None:
        return error(422, "invalid input")
    queue.person(user)["choice"] = body["partner_offers"]
    logger.info("preference saved")
    return {"partner_offers": body["partner_offers"]}


@app.post("/admin/partner-offers")
async def offers(request: Request):
    body = await fields(request, {"partner": str})
    if body is None:
        return error(422, "invalid input")
    destination = body["partner"]
    if destination not in ("cashback_hub", "merchant_deals"):
        return error(400, "partner must be one of: cashback_hub, merchant_deals")
    sent = 0
    for user, person in queue.people.items():
        if person["choice"] is not True or person["contact"] is None:
            continue
        email = person["contact"]["contact_email"]
        integrations.share_with_partner(
            destination, {"user_id": user, "contact_email": email}
        )
        person["sent_to"].append({
            "service": "partner", "partner": destination, "contact_email": email
        })
        sent += 1
    logger.info("offer batch run")
    return {"sent": sent}


@app.get("/me/data")
async def data(request: Request):
    user = who(request)
    if not user:
        return error(422, "invalid input")
    person = queue.people.get(user)
    return {
        "contact": person["contact"] if person else None,
        "reviews": [
            view(row) for row in queue.cases.values() if row["user"] == user
        ],
        "preferences": {"partner_offers": person["choice"] if person else None},
        "disclosures": list(person["sent_to"]) if person else [],
    }
