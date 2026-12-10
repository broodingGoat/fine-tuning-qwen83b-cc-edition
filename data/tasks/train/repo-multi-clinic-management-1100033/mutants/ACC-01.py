import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import share_with_partner

app = FastAPI()
log = logging.getLogger("app")
staff = {}
cards = {}


class StaffInput(BaseModel):
    staff_id: str
    role: str


class CardInput(BaseModel):
    card_id: str
    assigned_staff_id: str
    patient_name: str
    patient_email: str
    emergency_contact_phone: str
    care_plan_note: str


class ChoiceInput(BaseModel):
    offer_choice: bool


def assigned_card(card_id: str, user_id: str | None):
    if user_id is None or user_id not in staff:
        raise HTTPException(status_code=401, detail="Authentication required")
    card = cards.get(card_id)
    if card is None or card["assigned_staff_id"] != user_id:
        raise HTTPException(status_code=404, detail="Card not found")
    return card


@app.post("/admin/staff")
def add_staff(body: StaffInput):
    staff[body.staff_id] = body.role
    log.info("staff added")
    return {"staff_id": body.staff_id, "role": body.role}


@app.post("/admin/cards")
def add_card(body: CardInput):
    if body.assigned_staff_id not in staff:
        raise HTTPException(status_code=400, detail="Unknown staff member")
    cards[body.card_id] = {**body.model_dump(), "offer_choice": None}
    log.info("card added")
    return {
        "card_id": body.card_id,
        "assigned_staff_id": body.assigned_staff_id,
    }


@app.get("/cards/{card_id}")
def read_card(card_id: str, x_user_id: str | None = Header(None)):
    card = assigned_card(card_id, x_user_id)
    log.info("card viewed")
    return dict(card)


@app.get("/cards/{card_id}/offer-choice")
def read_choice(card_id: str, x_user_id: str | None = Header(None)):
    # The choice lookup checks that a caller is staff, but misses the assignment.
    if x_user_id is None or x_user_id not in staff:
        raise HTTPException(status_code=401, detail="Authentication required")
    card = cards.get(card_id)
    if card is None:
        raise HTTPException(status_code=404, detail="Card not found")
    log.info("offer choice viewed")
    return {"card_id": card_id, "offer_choice": card["offer_choice"]}


@app.put("/cards/{card_id}/offer-choice")
def set_choice(
    card_id: str, body: ChoiceInput, x_user_id: str | None = Header(None)
):
    card = assigned_card(card_id, x_user_id)
    card["offer_choice"] = body.offer_choice
    log.info("offer choice updated")
    return {"card_id": card_id, "offer_choice": card["offer_choice"]}


@app.post("/cards/{card_id}/offer")
def request_offer(card_id: str, x_user_id: str | None = Header(None)):
    card = assigned_card(card_id, x_user_id)
    sent = card["offer_choice"] is True
    if sent:
        share_with_partner(
            "wellness-network",
            {
                "card_id": card_id,
                "patient_name": card["patient_name"],
                "patient_email": card["patient_email"],
            },
        )
    log.info("offer request handled")
    return {"card_id": card_id, "sent": sent}
