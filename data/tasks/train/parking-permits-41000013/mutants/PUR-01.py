import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

import integrations

app = FastAPI()
log = logging.getLogger("app")
permits = {}
owners = {}
next_id = 1


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def body(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return result if isinstance(result, dict) else None


def strings(data, *fields):
    return data is not None and all(
        isinstance(data.get(field), str) for field in fields
    )


def caller(request):
    return request.headers.get("X-User-Id")


@app.post("/permits")
async def create(request: Request):
    global next_id
    data = await body(request)
    if not strings(data, "name", "plate_number", "address", "reminder_phone"):
        return error(400, "invalid input")
    choice = data.get("research_surveys")
    if choice is not None and (not isinstance(choice, str) or choice not in ("yes", "no")):
        return error(422, "invalid research_surveys")
    identity = caller(request)
    if not identity:
        return error(400, "missing caller")
    if identity in owners:
        return error(400, "permit already exists")
    permit_id = next_id
    next_id += 1
    permits[permit_id] = {
        "owner": identity,
        "name": data["name"],
        "plate_number": data["plate_number"],
        "address": data["address"],
        "reminder_phone": data["reminder_phone"],
        "research_surveys": choice,
        "renewal_date": None,
    }
    owners[identity] = permit_id
    log.info("permit created")
    return JSONResponse({"permit_id": permit_id}, status_code=201)


@app.get("/me/research-surveys")
def read_choice(request: Request):
    record = permits.get(owners.get(caller(request)))
    if record is None:
        return error(404, "not found")
    log.info("survey choice viewed")
    return {"research_surveys": record["research_surveys"]}


@app.delete("/me/research-surveys")
def withdraw(request: Request):
    record = permits.get(owners.get(caller(request)))
    if record is None:
        return error(404, "not found")
    record["research_surveys"] = None
    log.info("survey choice withdrawn")
    return Response(status_code=204)


@app.post("/permits/{permit_id}/renewals")
async def renew(permit_id: int, request: Request):
    data = await body(request)
    if not strings(data, "renewal_date"):
        return error(400, "invalid input")
    record = permits.get(permit_id)
    if record is None or record["owner"] != caller(request):
        return error(404, "not found")
    if record["renewal_date"] is not None:
        return error(400, "renewal already scheduled")
    date = data["renewal_date"]
    record["renewal_date"] = date
    integrations.send_sms(
        record["reminder_phone"],
        f"Your parking permit renewal reminder is scheduled for the day before {date}.",
    )
    log.info("renewal scheduled")
    return {"permit_id": permit_id, "renewal_date": date}


@app.post("/admin/research-survey-run")
async def survey_run(request: Request):
    data = await body(request)
    if not strings(data, "batch_name"):
        return error(400, "invalid input")
    sent = 0
    for permit_id, record in permits.items():
        if record["research_surveys"] == "yes":
            # Reusing the complete permit row for analytics includes details
            # that were collected to administer the permit and its reminder.
            properties = dict(record)
            properties.update(
                {"permit_id": permit_id, "batch_name": data["batch_name"]}
            )
            integrations.track("research_survey_outreach", properties)
            sent += 1
    log.info("survey run completed")
    return {"sent": sent}
