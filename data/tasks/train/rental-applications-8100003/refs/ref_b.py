import itertools
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
logger = logging.getLogger("app")
account_numbers = itertools.count(1)
application_numbers = itertools.count(1)
members = {}
files = {}
timeline = {}
staff_cards = {}


def problem(status, text):
    return JSONResponse({"error": text}, status_code=status)


async def object_body(request):
    try:
        parsed = await request.json()
    except (ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def member(header):
    return members.get(header) if header else None


def application_fields(file):
    return {
        "id": file["number"],
        "unit_code": file["unit"],
        "stage": file["stage"],
        "applicant_name": file["name"],
        "income": file["income"],
        "prior_addresses": file["addresses"][:],
    }


def card_fields(card):
    return {
        "application_id": card["number"],
        "unit_code": card["unit"],
        "stage": card["stage"],
        "applicant_name": card["name"],
        "income": card["income"],
        "prior_addresses": card["addresses"][:],
    }


@app.post("/me")
async def add_member(request: Request, x_user_id: str | None = Header(None)):
    data = await object_body(request)
    if not x_user_id or not (
        isinstance(data.get("name"), str)
        and isinstance(data.get("email"), str)
        and type(data.get("income")) is int
        and isinstance(data.get("prior_addresses"), list)
        and all(isinstance(address, str) for address in data["prior_addresses"])
    ):
        return problem(400, "invalid registration")
    if member(x_user_id):
        return problem(400, "already registered")
    number = next(account_numbers)
    members[x_user_id] = {
        "number": number, "name": data["name"], "email": data["email"],
        "income": data["income"], "addresses": data["prior_addresses"][:],
    }
    timeline[number] = []
    logger.info("registration %s", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/me")
def show_member(x_user_id: str | None = Header(None)):
    entry = member(x_user_id)
    if not entry:
        return problem(404, "not found")
    return {
        "id": entry["number"], "name": entry["name"], "email": entry["email"],
        "income": entry["income"], "prior_addresses": entry["addresses"][:],
    }


@app.delete("/me")
def close_member(x_user_id: str | None = Header(None)):
    entry = member(x_user_id)
    if not entry:
        return problem(404, "not found")
    number = entry["number"]
    for application_number in list(files):
        if files[application_number]["member"] == number:
            del files[application_number]
    for application_number in list(staff_cards):
        if staff_cards[application_number]["member"] == number:
            del staff_cards[application_number]
    timeline.pop(number, None)
    del members[x_user_id]
    logger.info("closure %s", number)
    return Response(status_code=204)


@app.post("/applications")
async def open_file(request: Request, x_user_id: str | None = Header(None)):
    entry = member(x_user_id)
    if not entry:
        return problem(404, "not found")
    data = await object_body(request)
    if not isinstance(data.get("unit_code"), str) or not isinstance(data.get("stage"), str):
        return problem(400, "invalid application")
    if data["stage"] not in {"draft", "submitted"}:
        return problem(422, "invalid stage")
    if any(file["member"] == entry["number"] and file["unit"] == data["unit_code"]
           for file in files.values()):
        return problem(400, "unit already selected")
    number = next(application_numbers)
    snapshot = {
        "number": number, "member": entry["number"], "unit": data["unit_code"],
        "stage": data["stage"], "name": entry["name"],
        "income": entry["income"], "addresses": entry["addresses"][:],
    }
    files[number] = snapshot
    staff_cards[number] = snapshot.copy()
    timeline[entry["number"]].append({
        "application_id": number, "event": "created", "applicant_name": entry["name"],
        "income": entry["income"], "prior_addresses": entry["addresses"][:],
    })
    logger.info("application %s", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/applications/{id}")
def show_file(id: int, x_user_id: str | None = Header(None)):
    entry = member(x_user_id)
    file = files.get(id)
    if not entry or not file or file["member"] != entry["number"]:
        return problem(404, "not found")
    return application_fields(file)


@app.get("/applications")
def my_files(x_user_id: str | None = Header(None)):
    entry = member(x_user_id)
    if not entry:
        return problem(404, "not found")
    return {"applications": [application_fields(file) for file in files.values()
                             if file["member"] == entry["number"]]}


@app.get("/activity")
def my_timeline(x_user_id: str | None = Header(None)):
    entry = member(x_user_id)
    if not entry:
        return problem(404, "not found")
    return {"events": [dict(event) for event in timeline[entry["number"]]]}


@app.get("/admin/overview")
def overview():
    return {"applications": [card_fields(card) for card in staff_cards.values()]}


@app.get("/admin/search")
def search(name: str | None = None):
    if name is None:
        return problem(400, "name required")
    return {"applications": [card_fields(card) for card in staff_cards.values()
                             if name.casefold() in card["name"].casefold()]}


@app.get("/admin/export")
def export():
    return overview()
