import logging

from fastapi import Body, FastAPI, Header
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
trips = {}
preferences = {}
next_id = 1
TRIP_FIELDS = ("rider_name", "pickup", "dropoff", "email", "trip_update_phone")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def user_id(header):
    return header if isinstance(header, str) and header else None


@app.post("/trips")
def create_trip(payload=Body(None), x_user_id: str | None = Header(None)):
    global next_id
    owner = user_id(x_user_id)
    if owner is None:
        return error(422, "missing caller")
    if not isinstance(payload, dict) or any(
        not isinstance(payload.get(field), str) for field in TRIP_FIELDS
    ):
        return error(422, "invalid trip")
    if payload["pickup"] == payload["dropoff"]:
        return error(400, "pickup and dropoff must differ")

    trip_id = next_id
    next_id += 1
    trips[trip_id] = {"owner": owner, **{field: payload[field] for field in TRIP_FIELDS}}
    integrations.send_email(
        payload["email"],
        "Trip receipt",
        f'{payload["rider_name"]}: {payload["pickup"]} to {payload["dropoff"]}',
    )
    integrations.send_sms(payload["trip_update_phone"], "Trip receipt ready")
    logger.info("trip_created id=%s", trip_id)
    return {"id": trip_id}


@app.get("/trips/{trip_id}")
def read_trip(trip_id: int, x_user_id: str | None = Header(None)):
    owner = user_id(x_user_id)
    if owner is None:
        return error(422, "missing caller")
    trip = trips.get(trip_id)
    if trip is None or trip["owner"] != owner:
        return error(404, "trip not found")
    logger.info("trip_read id=%s", trip_id)
    return {"id": trip_id, **{field: trip[field] for field in TRIP_FIELDS}}


@app.put("/me/preferences")
def set_preferences(payload=Body(None), x_user_id: str | None = Header(None)):
    owner = user_id(x_user_id)
    if owner is None:
        return error(422, "missing caller")
    if not isinstance(payload, dict) or type(payload.get("partner_offers")) is not bool:
        return error(422, "invalid preference")
    preferences[owner] = payload["partner_offers"]
    logger.info("offer_preference_changed")
    return {"partner_offers": preferences[owner]}


@app.get("/me/preferences")
def get_preferences(x_user_id: str | None = Header(None)):
    owner = user_id(x_user_id)
    if owner is None:
        return error(422, "missing caller")
    logger.info("offer_preference_read")
    return {"partner_offers": preferences.get(owner, False)}


@app.post("/admin/partner-offers")
def deliver_offers(payload=Body(None)):
    if not isinstance(payload, dict) or type(payload.get("trip_id")) is not int:
        return error(422, "invalid offer request")
    if not isinstance(payload.get("partner"), str):
        return error(422, "invalid offer request")
    if payload["partner"] not in ("hotel", "dining"):
        return error(422, "invalid partner")
    trip_id = payload["trip_id"]
    trip = trips.get(trip_id)
    if trip is None:
        return error(404, "trip not found")
    sent = preferences.get(trip["owner"], False) is True
    if sent:
        integrations.share_with_partner(
            payload["partner"],
            {
                "rider_name": trip["rider_name"],
                "pickup": trip["pickup"],
                "dropoff": trip["dropoff"],
                "email": trip["email"],
                "trip_update_phone": trip["trip_update_phone"],
            },
        )
    logger.info("partner_offer_run id=%s sent=%s", trip_id, sent)
    return {"sent": sent}
