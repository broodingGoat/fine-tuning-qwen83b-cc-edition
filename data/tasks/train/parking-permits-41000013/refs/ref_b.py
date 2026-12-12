import itertools
import logging
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from integrations import send_sms, track

app = FastAPI()
logger = logging.getLogger("app")
numbers = itertools.count(1)
by_id = {}
by_user = {}


@dataclass
class Permit:
    owner: str
    name: str
    plate_number: str
    address: str
    reminder_phone: str
    research_surveys: str | None = None
    renewal_date: str | None = None


def failure(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def payload(request):
    try:
        value = await request.json()
        return value if type(value) is dict else {}
    except (ValueError, UnicodeDecodeError):
        return {}


def valid(value, names):
    return all(type(value.get(name)) is str for name in names)


def mine(request):
    return by_user.get(request.headers.get("X-User-Id"))


@app.post("/permits")
async def add_permit(request: Request):
    values = await payload(request)
    if not valid(values, ("name", "plate_number", "address", "reminder_phone")):
        return failure(400, "invalid input")
    if "research_surveys" in values and values["research_surveys"] not in ("yes", "no"):
        return failure(422, "invalid research_surveys")
    owner = request.headers.get("X-User-Id")
    if not owner:
        return failure(400, "missing caller")
    if owner in by_user:
        return failure(400, "permit already exists")
    number = next(numbers)
    by_id[number] = Permit(
        owner,
        values["name"],
        values["plate_number"],
        values["address"],
        values["reminder_phone"],
        values.get("research_surveys"),
    )
    by_user[owner] = number
    logger.info("permit created")
    return JSONResponse(status_code=201, content={"permit_id": number})


@app.get("/me/research-surveys")
def choice(request: Request):
    number = mine(request)
    if number is None:
        return failure(404, "not found")
    logger.info("survey choice viewed")
    return {"research_surveys": by_id[number].research_surveys}


@app.delete("/me/research-surveys")
def remove_choice(request: Request):
    number = mine(request)
    if number is None:
        return failure(404, "not found")
    by_id[number].research_surveys = None
    logger.info("survey choice withdrawn")
    return Response(status_code=204)


@app.post("/permits/{permit_id}/renewals")
async def schedule(permit_id: int, request: Request):
    values = await payload(request)
    if not valid(values, ("renewal_date",)):
        return failure(400, "invalid input")
    record = by_id.get(permit_id)
    if record is None or record.owner != request.headers.get("X-User-Id"):
        return failure(404, "not found")
    if record.renewal_date is not None:
        return failure(400, "renewal already scheduled")
    record.renewal_date = values["renewal_date"]
    send_sms(
        record.reminder_phone,
        "Parking permit renewal reminder for the day before " + record.renewal_date,
    )
    logger.info("renewal scheduled")
    return {"permit_id": permit_id, "renewal_date": record.renewal_date}


@app.post("/admin/research-survey-run")
async def run(request: Request):
    values = await payload(request)
    if not valid(values, ("batch_name",)):
        return failure(400, "invalid input")
    count = 0
    for number, record in by_id.items():
        if record.research_surveys != "yes":
            continue
        track(
            "research_survey_outreach",
            {"permit_id": number, "batch_name": values["batch_name"]},
        )
        count += 1
    logger.info("survey run completed")
    return {"sent": count}
