import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
app.state.leads = {}
app.state.preferences = {}
app.state.next_id = 1
log = logging.getLogger("app")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else None
    except (ValueError, TypeError):
        return None


def user(request):
    return request.headers.get("X-User-Id") or None


@app.post("/me/leads")
async def create_lead(request: Request):
    owner = user(request)
    data = await body(request)
    if not owner or data is None:
        return error(400, "invalid request")
    if (not isinstance(data.get("name"), str)
            or type(data.get("budget")) is not int
            or not isinstance(data.get("phone"), str)
            or not isinstance(data.get("area"), str)):
        return error(400, "invalid request")
    if data["area"] not in ("north", "south"):
        return error(422, "invalid area")
    lead_id = app.state.next_id
    app.state.next_id += 1
    app.state.leads[lead_id] = {
        "owner": owner, "name": data["name"], "budget": data["budget"],
        "phone": data["phone"], "area": data["area"],
    }
    log.info("lead created id=%s", lead_id)
    return {"id": lead_id}


@app.get("/me/leads/{id}")
async def get_lead(id: int, request: Request):
    owner = user(request)
    if not owner:
        return error(400, "invalid request")
    record = app.state.leads.get(id)
    if record is None or record["owner"] != owner:
        return error(404, "not found")
    log.info("lead viewed id=%s", id)
    return {key: record[key] for key in ("name", "budget", "area", "phone")} | {"id": id}


@app.put("/me/preferences")
async def set_preferences(request: Request):
    owner = user(request)
    data = await body(request)
    if not owner or data is None or type(data.get("partner_offers")) is not bool:
        return error(400, "invalid request")
    app.state.preferences[owner] = data["partner_offers"]
    log.info("offers preference updated")
    return {"partner_offers": data["partner_offers"]}


@app.post("/admin/partner-offers")
async def send_offers(request: Request):
    data = await body(request)
    if data is None or not isinstance(data.get("partner"), str):
        return error(400, "invalid request")
    partner = data["partner"]
    if partner not in ("home-decor", "moving-services"):
        return error(422, "invalid partner")
    if not app.state.leads:
        return error(400, "no leads")
    sent = 0
    for record in app.state.leads.values():
        if app.state.preferences.get(record["owner"]) is True:
            integrations.share_with_partner(
                partner,
                {key: record[key] for key in ("name", "budget", "area")},
            )
            sent += 1
    log.info("offers batch completed count=%s", sent)
    return {"sent": sent}
