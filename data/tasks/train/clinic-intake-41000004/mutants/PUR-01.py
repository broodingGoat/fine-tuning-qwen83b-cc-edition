import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
intakes = {}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def caller(request):
    return intakes.get(request.headers.get("X-User-Id"))


def valid_signup(data):
    return (
        isinstance(data, dict)
        and all(type(data.get(k)) is str for k in ("name", "dob", "email"))
        and all(
            isinstance(data.get(k), list)
            and all(type(item) is str for item in data[k])
            for k in ("conditions", "medications")
        )
        and ("partner_offers" not in data or type(data["partner_offers"]) is bool)
    )


@app.post("/signup")
async def signup(request: Request):
    data = await object_body(request)
    if not valid_signup(data):
        return error(422, "invalid intake")
    user = request.headers.get("X-User-Id")
    if not user:
        return error(422, "missing caller")
    if user in intakes:
        return error(400, "intake already exists")
    intakes[user] = {
        **{k: data[k] for k in ("name", "dob", "conditions", "medications", "email")},
        "partner_offers": data.get("partner_offers"),
        "booking": None,
    }
    logger.info("intake created")
    return JSONResponse(status_code=201, content={"id": user})


@app.get("/me/intake")
async def get_intake(request: Request):
    record = caller(request)
    if record is None:
        return error(404, "intake not found")
    return {k: record[k] for k in ("name", "dob", "conditions", "medications")}


@app.get("/me/preferences")
async def get_preferences(request: Request):
    record = caller(request)
    if record is None:
        return error(404, "intake not found")
    return {"partner_offers": record["partner_offers"]}


@app.put("/me/preferences")
async def put_preferences(request: Request):
    record = caller(request)
    if record is None:
        return error(404, "intake not found")
    data = await object_body(request)
    if data is None or type(data.get("partner_offers")) is not bool:
        return error(422, "invalid preferences")
    record["partner_offers"] = data["partner_offers"]
    logger.info("preference updated")
    return {"partner_offers": record["partner_offers"]}


@app.post("/me/booking")
async def book(request: Request):
    record = caller(request)
    if record is None:
        return error(404, "intake not found")
    data = await object_body(request)
    if data is None or type(data.get("visit_type")) is not str:
        return error(422, "invalid booking")
    if data["visit_type"] not in ("phone", "in_person"):
        return error(422, "invalid visit_type")
    if record["booking"] is not None:
        return error(400, "booking already exists")
    booking = {"booking_id": uuid4().hex, "visit_type": data["visit_type"]}
    record["booking"] = booking
    integrations.send_email(
        record["email"], "Intake booking confirmed", "Your intake booking is confirmed."
    )
    logger.info("booking created")
    return JSONResponse(status_code=201, content=booking)


@app.post("/admin/run-offers")
async def run_offers():
    for user, record in intakes.items():
        integrations.track(
            "intake_activity",
            {
                "intake_id": user,
                "booked": record["booking"] is not None,
                "dob": record["dob"],
                "conditions": record["conditions"],
                "medications": record["medications"],
            },
        )
        if record["partner_offers"] is True:
            integrations.share_with_partner(
                "clinic-offers",
                {"name": record["name"], "email": record["email"]},
            )
    logger.info("intake activity job completed")
    return {"processed": len(intakes)}
