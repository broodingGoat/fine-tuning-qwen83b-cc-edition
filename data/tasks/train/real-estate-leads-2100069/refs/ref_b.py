import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from integrations import share_with_partner

app = FastAPI()
app.state.leads = {}
app.state.preferences = {}
app.state.next_id = 1
logger = logging.getLogger("app")


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def json_object(request):
    try:
        parsed = await request.json()
    except Exception:
        return None
    return parsed if type(parsed) is dict else None


def caller(request):
    return request.headers.get("x-user-id")


def valid_lead(data):
    return (
        data is not None
        and type(data.get("name")) is str
        and type(data.get("budget")) is int
        and type(data.get("phone")) is str
        and type(data.get("area")) is str
    )


@app.post("/me/leads")
async def create(request: Request):
    identity = caller(request)
    data = await json_object(request)
    if not identity or not valid_lead(data):
        return failure(400, "invalid request")
    if data["area"] not in {"north", "south"}:
        return failure(422, "invalid area")

    number = app.state.next_id
    app.state.next_id = number + 1
    app.state.leads[number] = dict(
        owner=identity, name=data["name"], budget=data["budget"],
        phone=data["phone"], area=data["area"],
    )
    logger.info("created lead %s", number)
    return {"id": number}


@app.get("/me/leads/{id}")
async def show(id: int, request: Request):
    identity = caller(request)
    if not identity:
        return failure(400, "invalid request")
    found = app.state.leads.get(id)
    if not found or found["owner"] != identity:
        return failure(404, "not found")
    logger.info("displayed lead %s", id)
    return {
        "id": id, "name": found["name"],
        "budget": found["budget"], "area": found["area"],
    }


@app.put("/me/preferences")
async def choose(request: Request):
    identity = caller(request)
    payload = await json_object(request)
    if not identity or payload is None or type(payload.get("partner_offers")) is not bool:
        return failure(400, "invalid request")
    choice = payload["partner_offers"]
    app.state.preferences[identity] = choice
    logger.info("updated offers preference")
    return {"partner_offers": choice}


@app.post("/admin/partner-offers")
async def distribute(request: Request):
    payload = await json_object(request)
    if payload is None or type(payload.get("partner")) is not str:
        return failure(400, "invalid request")
    destination = payload["partner"]
    if destination not in {"home-decor", "moving-services"}:
        return failure(422, "invalid partner")
    entries = app.state.leads
    if len(entries) == 0:
        return failure(400, "no leads")

    sent = 0
    for number, entry in entries.items():
        if app.state.preferences.get(entry["owner"], False):
            offer_details = {
                "name": entry["name"],
                "budget": entry["budget"],
                "area": entry["area"],
            }
            share_with_partner(destination, offer_details)
            sent += 1
    logger.info("completed offers batch count=%s", sent)
    return {"sent": sent}
