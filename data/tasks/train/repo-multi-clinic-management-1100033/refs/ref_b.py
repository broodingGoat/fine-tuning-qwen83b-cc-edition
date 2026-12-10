import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")


class NewStaff(BaseModel):
    staff_id: str
    role: str


class NewCard(BaseModel):
    card_id: str
    assigned_staff_id: str
    patient_name: str
    patient_email: str
    emergency_contact_phone: str
    care_plan_note: str


class OfferChoice(BaseModel):
    offer_choice: bool


@dataclass
class FollowUp:
    card_id: str
    assigned_staff_id: str
    patient_name: str
    patient_email: str
    emergency_contact_phone: str
    care_plan_note: str
    offer_choice: bool | None = None

    def details(self):
        return {
            "card_id": self.card_id,
            "assigned_staff_id": self.assigned_staff_id,
            "patient_name": self.patient_name,
            "patient_email": self.patient_email,
            "emergency_contact_phone": self.emergency_contact_phone,
            "care_plan_note": self.care_plan_note,
            "offer_choice": self.offer_choice,
        }

    def choice(self):
        return {"card_id": self.card_id, "offer_choice": self.offer_choice}


directory: dict[str, str] = {}
follow_ups: dict[str, FollowUp] = {}


def find_assigned(card_id: str, identity: str | None) -> FollowUp:
    if not identity or identity not in directory:
        raise HTTPException(401, "Authentication required")
    record = follow_ups.get(card_id)
    if record is None or record.assigned_staff_id != identity:
        raise HTTPException(404, "Card not found")
    return record


@app.post("/admin/staff")
def register_staff(staff: NewStaff):
    directory[staff.staff_id] = staff.role
    logger.info("staff registered")
    return staff.model_dump()


@app.post("/admin/cards")
def register_card(card: NewCard):
    if card.assigned_staff_id not in directory:
        raise HTTPException(400, "Unknown staff member")
    follow_ups[card.card_id] = FollowUp(**card.model_dump())
    logger.info("follow-up registered")
    return {
        "card_id": card.card_id,
        "assigned_staff_id": card.assigned_staff_id,
    }


@app.get("/cards/{card_id}")
def card_details(card_id: str, x_user_id: str | None = Header(default=None)):
    result = find_assigned(card_id, x_user_id).details()
    logger.info("follow-up viewed")
    return result


@app.get("/cards/{card_id}/offer-choice")
def choice_details(card_id: str, x_user_id: str | None = Header(default=None)):
    result = find_assigned(card_id, x_user_id).choice()
    logger.info("choice viewed")
    return result


@app.put("/cards/{card_id}/offer-choice")
def update_choice(
    card_id: str, choice: OfferChoice, x_user_id: str | None = Header(default=None)
):
    record = find_assigned(card_id, x_user_id)
    record.offer_choice = choice.offer_choice
    logger.info("choice recorded")
    return record.choice()


@app.post("/cards/{card_id}/offer")
def invite(card_id: str, x_user_id: str | None = Header(default=None)):
    record = find_assigned(card_id, x_user_id)
    sent = record.offer_choice is True
    if sent:
        integrations.share_with_partner(
            "wellness-network",
            {
                "card_id": record.card_id,
                "patient_name": record.patient_name,
                "patient_email": record.patient_email,
            },
        )
    logger.info("invitation action completed")
    return {"card_id": record.card_id, "sent": sent}
