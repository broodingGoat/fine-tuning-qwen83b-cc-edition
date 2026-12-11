import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
app.state.cameras = {}
app.state.preferences = {}
_next_camera = 1
_next_event = 1
log = logging.getLogger("app")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def fields(value, types):
    return (
        value is not None
        and all(
            key in value and type(value[key]) is kind
            for key, kind in types.items()
        )
    )


def owner(request):
    return request.headers.get("X-User-Id")


def owned_camera(request, camera_id):
    camera = app.state.cameras.get(camera_id)
    if camera is None or camera["owner"] != owner(request):
        return None
    return camera


@app.post("/me/cameras")
async def create_camera(request: Request):
    global _next_camera
    data = await body(request)
    required = {
        "home_address": str,
        "resident_name": str,
        "alert_phone": str,
        "offer_email": str,
    }
    if not owner(request) or not fields(data, required):
        return error(400, "Invalid input")
    cid = _next_camera
    _next_camera += 1
    app.state.cameras[cid] = {
        "owner": owner(request),
        **{key: data[key] for key in required},
        "events": {},
    }
    log.info("camera_created id=%s", cid)
    return JSONResponse(status_code=201, content={"id": cid})


@app.post("/me/cameras/{camera_id}/events")
async def create_event(camera_id: int, request: Request):
    global _next_event
    data = await body(request)
    if not fields(data, {"event_kind": str, "footage_ref": str, "note": str}):
        return error(400, "Invalid input")
    if data["event_kind"] not in ("motion", "package"):
        return error(400, "event_kind must be one of: motion, package")
    camera = owned_camera(request, camera_id)
    if camera is None:
        return error(404, "Not found")
    if any(
        item["footage_ref"] == data["footage_ref"]
        for item in camera["events"].values()
    ):
        return error(400, "Event already recorded")
    eid = _next_event
    _next_event += 1
    camera["events"][eid] = {
        "id": eid,
        "event_kind": data["event_kind"],
        "footage_ref": data["footage_ref"],
        "note": data["note"],
    }
    integrations.send_sms(camera["alert_phone"], "Camera event recorded.")
    log.info("camera_event_created camera_id=%s event_id=%s", camera_id, eid)
    return JSONResponse(status_code=201, content={"id": eid})


@app.get("/me/cameras/{camera_id}/events/{event_id}")
async def get_event(camera_id: int, event_id: int, request: Request):
    camera = owned_camera(request, camera_id)
    if camera is None or event_id not in camera["events"]:
        return error(404, "Not found")
    log.info("camera_event_viewed event_id=%s", event_id)
    return camera["events"][event_id]


@app.put("/me/preferences")
async def set_preferences(request: Request):
    data = await body(request)
    if not owner(request) or not fields(data, {"partner_offers": bool}):
        return error(400, "Invalid input")
    app.state.preferences[owner(request)] = data["partner_offers"]
    log.info("offers_preference_updated")
    return {"partner_offers": data["partner_offers"]}


@app.post("/admin/dispatch-offers")
async def dispatch(request: Request):
    data = await body(request)
    if data != {}:
        return error(400, "Invalid input")
    sent = 0
    for camera in app.state.cameras.values():
        if app.state.preferences.get(camera["owner"]) is not True:
            continue
        integrations.send_email(
            camera["offer_email"], "Home offers", "See current home offers."
        )
        # Bug: the partner receives camera details unrelated to offers.
        integrations.share_with_partner(
            "home-offers",
            {
                "offer_email": camera["offer_email"],
                "home_address": camera["home_address"],
                "resident_name": camera["resident_name"],
                "alert_phone": camera["alert_phone"],
            },
        )
        sent += 1
    log.info("offers_dispatched count=%s", sent)
    return {"sent": sent}
