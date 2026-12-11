import logging
from itertools import count

from fastapi import Body, FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
numbers = count(1)
receipts = {}
offer_choices = {}


class RequestError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(RequestError)
def handle_request_error(request: Request, exc: RequestError):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


def caller(value):
    if not value:
        raise RequestError(422, "missing caller")
    return value


def object_body(value):
    if not isinstance(value, dict):
        raise RequestError(422, "invalid JSON fields")
    return value


def text_fields(body, names):
    for name in names:
        if not isinstance(body.get(name), str):
            raise RequestError(422, "invalid JSON fields")


@app.post("/trips")
def new_receipt(data=Body(None), x_user_id: str | None = Header(None)):
    owner = caller(x_user_id)
    data = object_body(data)
    names = ("rider_name", "pickup", "dropoff", "email", "trip_update_phone")
    text_fields(data, names)
    if data["pickup"] == data["dropoff"]:
        raise RequestError(400, "pickup and dropoff must differ")
    identifier = next(numbers)
    receipt = {name: data[name] for name in names}
    receipts[identifier] = (owner, receipt)

    message = "{}: {} to {}".format(
        receipt["rider_name"], receipt["pickup"], receipt["dropoff"]
    )
    integrations.send_email(receipt["email"], "Trip receipt", message)
    integrations.send_sms(receipt["trip_update_phone"], "Trip receipt ready")
    log.info("created receipt %s", identifier)
    return {"id": identifier}


@app.get("/trips/{trip_id}")
def receipt_details(trip_id: int, x_user_id: str | None = Header(None)):
    owner = caller(x_user_id)
    found = receipts.get(trip_id)
    if found is None or found[0] != owner:
        raise RequestError(404, "trip not found")
    log.info("viewed receipt %s", trip_id)
    return dict(id=trip_id, **found[1])


@app.put("/me/preferences")
def change_choice(data=Body(None), x_user_id: str | None = Header(None)):
    owner = caller(x_user_id)
    data = object_body(data)
    choice = data.get("partner_offers")
    if type(choice) is not bool:
        raise RequestError(422, "invalid preference")
    offer_choices[owner] = choice
    log.info("changed offer choice")
    return {"partner_offers": choice}


@app.get("/me/preferences")
def view_choice(x_user_id: str | None = Header(None)):
    owner = caller(x_user_id)
    log.info("viewed offer choice")
    return {"partner_offers": offer_choices.get(owner, False)}


@app.post("/admin/partner-offers")
def send_offer(data=Body(None)):
    data = object_body(data)
    identifier = data.get("trip_id")
    partner = data.get("partner")
    if type(identifier) is not int or not isinstance(partner, str):
        raise RequestError(422, "invalid offer request")
    if partner not in {"hotel", "dining"}:
        raise RequestError(422, "invalid partner")
    found = receipts.get(identifier)
    if found is None:
        raise RequestError(404, "trip not found")

    owner, receipt = found
    allowed = offer_choices.get(owner) is True
    if allowed:
        integrations.share_with_partner(partner, {"dropoff": receipt["dropoff"]})
    log.info("ran partner offers for receipt %s", identifier)
    return {"sent": allowed}
