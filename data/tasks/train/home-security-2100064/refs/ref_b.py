import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
app.state.cameras = {}
app.state.preferences = {}
camera_numbers = itertools.count(1)
event_numbers = itertools.count(1)
logger = logging.getLogger("app")


class InputProblem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(InputProblem)
async def input_problem_handler(request, exc):
    return JSONResponse(
        status_code=exc.status, content={"error": exc.message}
    )


async def read_object(request):
    try:
        obj = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise InputProblem(400, "Invalid input")
    if not isinstance(obj, dict):
        raise InputProblem(400, "Invalid input")
    return obj


def require(data, schema):
    for name, expected in schema.items():
        if name not in data or type(data[name]) is not expected:
            raise InputProblem(400, "Invalid input")
    return {name: data[name] for name in schema}


def identity(request):
    value = request.headers.get("X-User-Id")
    if not value:
        raise InputProblem(400, "Invalid input")
    return value


def find_camera(request, number):
    record = app.state.cameras.get(number)
    if record is None:
        raise InputProblem(404, "Not found")
    if record["user"] != identity(request):
        raise InputProblem(404, "Not found")
    return record


@app.post("/me/cameras", status_code=201)
async def register(request: Request):
    user = identity(request)
    supplied = require(
        await read_object(request),
        {
            "home_address": str,
            "resident_name": str,
            "alert_phone": str,
            "offer_email": str,
        },
    )
    number = next(camera_numbers)
    app.state.cameras[number] = {
        "user": user,
        "details": supplied,
        "events": {},
    }
    logger.info("camera_registered id=%s", number)
    return {"id": number}


@app.post("/me/cameras/{camera_id}/events", status_code=201)
async def record(camera_id: int, request: Request):
    supplied = require(
        await read_object(request),
        {"event_kind": str, "footage_ref": str, "note": str},
    )
    if supplied["event_kind"] not in {"motion", "package"}:
        raise InputProblem(
            400, "event_kind must be one of: motion, package"
        )
    camera = find_camera(request, camera_id)
    if supplied["footage_ref"] in {
        item["footage_ref"] for item in camera["events"].values()
    }:
        raise InputProblem(400, "Event already recorded")
    number = next(event_numbers)
    camera["events"][number] = {"id": number, **supplied}
    integrations.send_sms(
        camera["details"]["alert_phone"], "Camera event recorded."
    )
    logger.info("event_recorded camera_id=%s event_id=%s", camera_id, number)
    return {"id": number}


@app.get("/me/cameras/{camera_id}/events/{event_id}")
async def view(camera_id: int, event_id: int, request: Request):
    camera = find_camera(request, camera_id)
    item = camera["events"].get(event_id)
    if item is None:
        raise InputProblem(404, "Not found")
    logger.info("event_viewed event_id=%s", event_id)
    return dict(item)


@app.put("/me/preferences")
async def preference(request: Request):
    user = identity(request)
    supplied = require(
        await read_object(request), {"partner_offers": bool}
    )
    app.state.preferences[user] = supplied["partner_offers"]
    logger.info("offers_preference_saved")
    return supplied


@app.post("/admin/dispatch-offers")
async def deliver(request: Request):
    if await read_object(request) != {}:
        raise InputProblem(400, "Invalid input")
    selected = [
        camera["details"]["offer_email"]
        for camera in app.state.cameras.values()
        if app.state.preferences.get(camera["user"], False)
    ]
    for address in selected:
        integrations.send_email(
            address, "Home offers", "See current home offers."
        )
        integrations.share_with_partner(
            "home-offers", {"offer_email": address}
        )
    logger.info("offers_dispatched count=%s", len(selected))
    return {"sent": len(selected)}
