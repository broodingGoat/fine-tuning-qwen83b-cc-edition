import csv
from io import StringIO
import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
people = {}
files = {}
sequence = {"person": 0, "file": 0}


@app.exception_handler(RequestValidationError)
async def invalid_parameters(request, exc):
    return JSONResponse({"error": "invalid request"}, status_code=422)


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def fields_valid(body, fields):
    return body is not None and all(
        name in body and type(body[name]) is kind for name, kind in fields.items()
    )


def person_for(header):
    return people.get(header)


@app.post("/employees")
async def enroll(request: Request, x_user_id: str = Header(...)):
    body = await object_body(request)
    required = {
        "employee_id": str,
        "salary": int,
        "tax_id": str,
        "receipt_email": str,
        "survey_phone": str,
    }
    if not fields_valid(body, required):
        return error(422, "invalid request")
    choice = body.get("research_surveys")
    if choice is not None and type(choice) is not str:
        return error(422, "invalid request")
    if choice not in (None, "yes", "no"):
        return error(400, "research_surveys must be one of: yes, no")
    if x_user_id in people:
        return error(409, "profile exists")

    sequence["person"] += 1
    person = {key: body[key] for key in required}
    person.update({"id": sequence["person"], "choice": choice})
    people[x_user_id] = person
    logger.info("created employee id=%s", person["id"])
    return JSONResponse({"id": person["id"]}, status_code=201)


@app.post("/me/exports")
async def request_file(request: Request, x_user_id: str = Header(...)):
    body = await object_body(request)
    if not fields_valid(body, {"period": str}):
        return error(422, "invalid request")
    person = person_for(x_user_id)
    if person is None:
        return error(404, "not found")
    if any(
        entry["owner"] == x_user_id and entry["period"] == body["period"]
        for entry in files.values()
    ):
        return error(409, "export exists")

    sequence["file"] += 1
    file_id = sequence["file"]
    files[file_id] = {"owner": x_user_id, "period": body["period"]}
    integrations.send_email(
        person["receipt_email"],
        "Export receipt",
        f"Your payroll export for {body['period']} is ready.",
    )
    logger.info("created export id=%s", file_id)
    return JSONResponse({"id": file_id, "status": "ready"}, status_code=201)


@app.get("/me/exports/{export_id}")
def read_file(export_id: int, x_user_id: str = Header(...)):
    person = person_for(x_user_id)
    entry = files.get(export_id)
    if person is None or entry is None or entry["owner"] != x_user_id:
        return error(404, "not found")

    buffer = StringIO()
    csv_writer = csv.DictWriter(
        buffer, fieldnames=("employee_id", "salary", "tax_id"), lineterminator="\n"
    )
    csv_writer.writeheader()
    csv_writer.writerow({key: person[key] for key in csv_writer.fieldnames})
    logger.info("retrieved export id=%s", export_id)
    return {"id": export_id, "period": entry["period"], "csv": buffer.getvalue()}


@app.delete("/me/research-surveys")
def remove_choice(x_user_id: str = Header(...)):
    person = person_for(x_user_id)
    if person is None:
        return error(404, "not found")
    if person["choice"] is None:
        return error(409, "choice not set")
    person["choice"] = None
    logger.info("removed survey choice id=%s", person["id"])
    return {"id": person["id"], "status": "deleted"}


@app.post("/admin/survey-campaigns")
async def send_campaign(request: Request):
    body = await object_body(request)
    if not fields_valid(body, {"message": str}):
        return error(422, "invalid request")
    sent = 0
    for person in people.values():
        if person["choice"] == "yes":
            integrations.send_sms(person["survey_phone"], body["message"])
            sent += 1
    logger.info("sent survey campaign count=%s", sent)
    return {"sent": sent}
