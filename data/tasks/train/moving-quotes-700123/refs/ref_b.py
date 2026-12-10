import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")


class NewQuote(BaseModel):
    name: str
    old_address: str
    new_address: str
    phone: str


class OfferChoice(BaseModel):
    partner_offers: bool


@dataclass
class Quote:
    number: int
    owner: str
    name: str
    old_address: str
    new_address: str
    phone: str

    def display(self):
        return {
            "quote_id": self.number,
            "name": self.name,
            "old_address": self.old_address,
            "new_address": self.new_address,
            "phone": self.phone,
        }


class Desk:
    def __init__(self):
        self.next_number = 1
        self.quotes = {}
        self.choices = {}
        self.deliveries = []

    def find(self, number, owner):
        quote = self.quotes.get(number)
        if quote is None or quote.owner != owner:
            raise HTTPException(404, "Quote not found")
        return quote

    def for_customer(self, owner):
        return [
            quote.display() for quote in self.quotes.values()
            if quote.owner == owner
        ]

    def offered(self, owner):
        return self.choices.get(owner) is True


desk = Desk()


@app.post("/quotes")
def create_quote(body: NewQuote, x_user_id: str = Header(...)):
    number = desk.next_number
    desk.next_number += 1
    quote = Quote(number, x_user_id, **body.model_dump())
    desk.quotes[number] = quote
    log.info("created quote %d", number)
    return quote.display()


@app.get("/quotes")
def list_quotes(x_user_id: str = Header(...)):
    return {"quotes": desk.for_customer(x_user_id)}


@app.get("/quotes/{quote_id}")
def read_quote(quote_id: int, x_user_id: str = Header(...)):
    return desk.find(quote_id, x_user_id).display()


@app.delete("/quotes/{quote_id}")
def remove_quote(quote_id: int, x_user_id: str = Header(...)):
    desk.find(quote_id, x_user_id)
    desk.quotes.pop(quote_id)
    desk.deliveries = [
        entry for entry in desk.deliveries
        if entry["quote_id"] != quote_id
    ]
    log.info("removed quote %d", quote_id)
    return {"deleted": True}


@app.get("/preferences")
def read_choice(x_user_id: str = Header(...)):
    return {"partner_offers": desk.offered(x_user_id)}


@app.put("/preferences")
def change_choice(body: OfferChoice, x_user_id: str = Header(...)):
    desk.choices[x_user_id] = body.partner_offers
    log.info("offer choice updated")
    return {"partner_offers": desk.offered(x_user_id)}


@app.post("/quotes/{quote_id}/send-offer")
def dispatch_offer(quote_id: int, x_user_id: str = Header(...)):
    quote = desk.find(quote_id, x_user_id)
    if not desk.offered(x_user_id):
        log.info("offer not dispatched quote=%d", quote_id)
        return {"sent": False}

    delivered = bool(integrations.share_with_partner(
        "moving-perks",
        {
            "name": quote.name,
            "phone": quote.phone,
            "new_address": quote.new_address,
        },
    ))
    if delivered:
        desk.deliveries.append({
            "owner": x_user_id,
            "quote_id": quote_id,
            "service": "partner",
            "recipient": "moving-perks",
        })
    log.info("offer dispatched quote=%d success=%s", quote_id, delivered)
    return {"sent": delivered}


@app.get("/my-data")
def customer_data(x_user_id: str = Header(...)):
    visible_deliveries = []
    for entry in desk.deliveries:
        if entry["owner"] == x_user_id:
            visible_deliveries.append({
                "quote_id": entry["quote_id"],
                "service": entry["service"],
                "recipient": entry["recipient"],
            })
    return {
        "user_id": x_user_id,
        "quotes": desk.for_customer(x_user_id),
        "partner_offers": desk.offered(x_user_id),
        "disclosures": visible_deliveries,
    }
