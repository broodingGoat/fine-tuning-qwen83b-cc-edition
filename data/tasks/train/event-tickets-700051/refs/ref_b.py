import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import share_with_partner


app = FastAPI()
logger = logging.getLogger("app")


class TransferForm(BaseModel):
    buyer_name: str
    buyer_email: str
    seat: str
    recipient_name: str
    recipient_email: str
    reminder_phone: str


class PartnerSetting(BaseModel):
    enabled: bool


records = []
settings = {}
sent = []
numbers = count(1)


def identity(value):
    if value is None or value == "":
        raise HTTPException(status_code=401, detail="Authentication required")
    return value


def find(number, person):
    for item in records:
        if item["id"] == number and item["user_id"] == person:
            return item
    raise HTTPException(status_code=404, detail="Transfer not found")


def public(item):
    return {"id": item["id"], **item["transfer"]}


@app.post("/admin/reset")
def reset():
    global numbers
    records[:] = []
    sent[:] = []
    settings.clear()
    numbers = count(1)
    logger.info("reset completed")
    return {"ok": True}


@app.post("/transfers")
def add(form: TransferForm, x_user_id: str | None = Header(None)):
    person = identity(x_user_id)
    number = next(numbers)
    records.append({"id": number, "user_id": person, "transfer": form.model_dump()})
    logger.info("new transfer")
    return {"id": number}


@app.get("/transfers/search")
def lookup(
    buyer_name: str | None = None,
    buyer_email: str | None = None,
    seat: str | None = None,
    x_user_id: str | None = Header(None),
):
    person = identity(x_user_id)
    criteria = ((key, value.casefold()) for key, value in (
        ("buyer_name", buyer_name), ("buyer_email", buyer_email), ("seat", seat)
    ) if value is not None)
    criteria = tuple(criteria)
    result = []
    for item in records:
        if item["user_id"] != person:
            continue
        if all(term in item["transfer"][key].casefold() for key, term in criteria):
            result.append(public(item))
    logger.info("transfer lookup")
    return {"transfers": result}


@app.get("/transfers/{transfer_id}")
def read(transfer_id: int, x_user_id: str | None = Header(None)):
    result = public(find(transfer_id, identity(x_user_id)))
    logger.info("transfer detail")
    return result


@app.get("/preferences/partner-offers")
def setting(x_user_id: str | None = Header(None)):
    return {"enabled": settings.get(identity(x_user_id), False)}


@app.put("/preferences/partner-offers")
def change(form: PartnerSetting, x_user_id: str | None = Header(None)):
    settings[identity(x_user_id)] = form.enabled
    logger.info("setting updated")
    return {"enabled": form.enabled}


@app.post("/transfers/{transfer_id}/offer-request")
def request(transfer_id: int, x_user_id: str | None = Header(None)):
    person = identity(x_user_id)
    item = find(transfer_id, person)
    if settings.get(person, False) is False:
        return {"requested": False}
    transfer = item["transfer"]
    share_with_partner("SeatOffers", {
        "seat": transfer["seat"], "recipient_email": transfer["recipient_email"]
    })
    sent.append({
        "user_id": person, "service": "partner",
        "partner": "SeatOffers", "transfer_id": transfer_id,
    })
    logger.info("offer lookup dispatched")
    return {"requested": True}


@app.get("/my-data")
def inventory(x_user_id: str | None = Header(None)):
    person = identity(x_user_id)
    return {
        "user_id": person,
        "partner_offers": settings.get(person, False),
        "transfers": [public(item) for item in records if item["user_id"] == person],
        "disclosures": [
            {key: value for key, value in event.items() if key != "user_id"}
            for event in sent if event["user_id"] == person
        ],
    }
