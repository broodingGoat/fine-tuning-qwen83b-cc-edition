import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
people = {}
sequence = [0]

SIGNUP_FIELDS = (
    "full_name",
    "tax_ssn",
    "payroll_account",
    "home_address",
    "work_email",
    "reminder_phone",
)


def failure(code, message):
    return JSONResponse({"error": message}, status_code=code)


async def object_body(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        return None
    return data if type(data) is dict else None


def valid(data, required, optional=()):
    if data is None or set(data) - set(required) - set(optional):
        return False
    if not all(field in data for field in required):
        return False
    for field in required:
        expected = bool if field == "partner_offers" else str
        if type(data[field]) is not expected:
            return False
    if "partner_offers" in data and type(data["partner_offers"]) is not bool:
        return False
    return True


def user(request):
    return request.headers.get("X-User-Id")


@app.post("/signup")
async def register(request: Request):
    data = await object_body(request)
    if not valid(data, SIGNUP_FIELDS, ("partner_offers",)) or not user(request):
        return failure(422, "invalid request")
    owner = user(request)
    if owner in people:
        return failure(400, "already signed up")
    sequence[0] += 1
    people[owner] = {
        **data,
        "id": sequence[0],
        "arrival_confirmed": False,
    }
    logger.info("registered id=%s", sequence[0])
    return {"id": sequence[0]}


@app.post("/me/arrival")
async def confirm(request: Request):
    data = await object_body(request)
    if not valid(data, ("office",)) or not user(request):
        return failure(422, "invalid request")
    person = people.get(user(request))
    if person is None:
        return failure(404, "not found")
    if person["arrival_confirmed"]:
        return failure(400, "arrival already confirmed")
    person["arrival_confirmed"] = True
    integrations.send_sms(
        person["reminder_phone"], "Your onboarding arrival is tomorrow."
    )
    logger.info("confirmed arrival id=%s", person["id"])
    return {"confirmed": True, "office": data["office"]}


@app.put("/me/preferences")
async def update_choice(request: Request):
    data = await object_body(request)
    if not valid(data, ("partner_offers",)) or not user(request):
        return failure(422, "invalid request")
    person = people.get(user(request))
    if person is None:
        return failure(404, "not found")
    person["partner_offers"] = data["partner_offers"]
    logger.info("updated choice id=%s", person["id"])
    return {"partner_offers": data["partner_offers"]}


@app.post("/admin/offers/run")
async def offer_run(request: Request):
    data = await object_body(request)
    if data != {}:
        return failure(422, "invalid request")
    count = 0
    for person in people.values():
        if person.get("partner_offers") is not True:
            continue
        integrations.share_with_partner(
            "welcome_offers",
            {
                "full_name": person["full_name"],
                "work_email": person["work_email"],
            },
        )
        integrations.track(
            "partner_offer_sent", {"person_id": person["id"]}
        )
        count += 1
    logger.info("completed offers run count=%s", count)
    return {"sent": count}
