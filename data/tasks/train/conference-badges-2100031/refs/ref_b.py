import logging
from itertools import count

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
people = {}
print_jobs = {}
person_numbers = count(1)
job_numbers = count(1)


def failure(code, message):
    return JSONResponse({"error": message}, status_code=code)


async def payload(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        return {}
    return result if isinstance(result, dict) else {}


def valid_selection(value):
    return isinstance(value, list) and all(type(number) is int for number in value)


def selection_error(numbers):
    if not numbers:
        return failure(409, "empty selection")
    if any(number not in people for number in numbers):
        return failure(404, "not found")
    return None


@app.post("/admin/attendees")
async def register(request: Request):
    values = await payload(request)
    required = ("name", "company", "dietary_needs")
    if any(type(values.get(key)) is not str for key in required):
        return failure(422, "invalid request")
    choice = values.get("sponsor_opt_in", False)
    if type(choice) is not bool:
        return failure(422, "invalid request")
    number = next(person_numbers)
    people[number] = {
        "name": values["name"],
        "company": values["company"],
        "dietary_needs": values["dietary_needs"],
        "sponsor_opt_in": choice,
        "printed": False,
    }
    logger.info("registration saved")
    return JSONResponse({"id": number}, status_code=201)


@app.get("/admin/attendees/{id}")
def registration(id: int):
    if id not in people:
        return failure(404, "not found")
    logger.info("registration opened")
    person = people[id]
    return {
        "id": id,
        "name": person["name"],
        "company": person["company"],
        "dietary_needs": person["dietary_needs"],
        "sponsor_opt_in": person["sponsor_opt_in"],
    }


@app.patch("/admin/attendees/{id}/sponsor-choice")
async def update_choice(id: int, request: Request):
    if id not in people:
        return failure(404, "not found")
    values = await payload(request)
    if type(values.get("sponsor_opt_in")) is not bool:
        return failure(422, "invalid request")
    people[id]["sponsor_opt_in"] = values["sponsor_opt_in"]
    logger.info("sponsor choice saved")
    return {"id": id, "sponsor_opt_in": values["sponsor_opt_in"]}


@app.post("/admin/badge-exports")
async def export(request: Request):
    values = await payload(request)
    numbers = values.get("attendee_ids")
    size = values.get("badge_size")
    if not valid_selection(numbers) or type(size) is not str:
        return failure(422, "invalid request")
    if size not in {"standard", "large"}:
        return failure(422, "invalid badge_size")
    problem = selection_error(numbers)
    if problem is not None:
        return problem
    if len(numbers) != len(set(numbers)) or any(people[n]["printed"] for n in numbers):
        return failure(409, "already exported")
    badges = []
    for number in numbers:
        person = people[number]
        badges.append({
            "attendee_id": number,
            "name": person["name"],
            "company": person["company"],
        })
    job_id = next(job_numbers)
    job = {"id": job_id, "badge_size": size, "badges": badges}
    print_jobs[job_id] = job
    for number in numbers:
        people[number]["printed"] = True
    logger.info("print job created")
    return JSONResponse(job, status_code=201)


@app.get("/admin/badge-exports/{id}")
def export_detail(id: int):
    if id not in print_jobs:
        return failure(404, "not found")
    logger.info("print job opened")
    return print_jobs[id]


@app.post("/admin/sponsor-dispatch")
async def send_offers(request: Request):
    values = await payload(request)
    numbers = values.get("attendee_ids")
    if not valid_selection(numbers):
        return failure(422, "invalid request")
    problem = selection_error(numbers)
    if problem is not None:
        return problem
    recipients = [people[n] for n in numbers if people[n]["sponsor_opt_in"]]
    for recipient in recipients:
        integrations.share_with_partner(
            "badge_sponsor",
            {"name": recipient["name"], "company": recipient["company"]},
        )
    logger.info("sponsor dispatch completed")
    return {"sent": len(recipients)}
