import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
app.state.responses = {}
app.state.preferences = {}
app.state.next_id = 1
events = logging.getLogger("app")
REQUIRED = ("email", "answers", "age", "interest")


def problem(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def object_body(request):
    try:
        data = await request.json()
        return data if type(data) is dict else {}
    except (ValueError, UnicodeDecodeError):
        return {}


def known_user(user):
    return any(record["owner"] == user for record in app.state.responses.values())


@app.post("/responses", status_code=201)
async def submit(request: Request):
    owner = request.headers.get("X-User-Id")
    if not owner:
        return problem(422, "missing user")
    data = await object_body(request)
    if not all(name in data for name in REQUIRED):
        return problem(422, "invalid input")
    valid = (
        type(data["email"]) is str
        and type(data["answers"]) is str
        and type(data["age"]) is int
        and type(data["interest"]) is str
    )
    if not valid:
        return problem(422, "invalid input")
    if data["interest"] not in {"travel", "dining"}:
        return problem(422, "invalid interest")

    number = app.state.next_id
    app.state.next_id = number + 1
    record = {name: data[name] for name in REQUIRED}
    record.update(id=number, owner=owner)
    app.state.responses[number] = record
    integrations.track("response_created", {"response_id": number})
    integrations.send_email(
        record["email"], "Survey response received", "Thanks for responding."
    )
    events.info("survey submission recorded: %d", number)
    return {"id": number}


@app.get("/responses/{response_id}")
async def detail(response_id: int, request: Request):
    owner = request.headers.get("X-User-Id")
    if not owner:
        return problem(422, "missing user")
    record = app.state.responses.get(response_id)
    if not record or record["owner"] != owner:
        return problem(404, "not found")
    events.info("survey submission opened: %d", response_id)
    return {
        "id": response_id,
        "email": record["email"],
        "answers": record["answers"],
        "age": record["age"],
        "interest": record["interest"],
    }


@app.put("/me/partner-offers")
async def choose(request: Request):
    owner = request.headers.get("X-User-Id")
    if not owner:
        return problem(422, "missing user")
    data = await object_body(request)
    value = data.get("partner_offers")
    if type(value) is not bool:
        return problem(422, "invalid input")
    if not known_user(owner):
        return problem(404, "not found")
    app.state.preferences[owner] = value
    events.info("offer setting changed")
    return {"partner_offers": value}


@app.get("/me/partner-offers")
async def choice(request: Request):
    owner = request.headers.get("X-User-Id")
    if not owner:
        return problem(422, "missing user")
    if not known_user(owner):
        return problem(404, "not found")
    events.info("offer setting read")
    return {"partner_offers": app.state.preferences.get(owner, False)}


@app.post("/admin/partner-offers/dispatch")
async def send_offers():
    records = list(app.state.responses.values())
    if len(records) == 0:
        return problem(400, "no responses")
    selected = [
        record for record in records
        if app.state.preferences.get(record["owner"], False) is True
    ]
    for record in selected:
        integrations.share_with_partner(
            "survey-offers",
            {"response_id": record["id"], "interest": record["interest"]},
        )
    events.info("offer dispatch finished: %d", len(selected))
    return {"shared": len(selected)}
