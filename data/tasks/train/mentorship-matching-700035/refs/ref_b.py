import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")


class ProfileForm(BaseModel):
    name: str
    career_goals: str
    email: str


class PartnerChoice(BaseModel):
    enabled: bool


class Store:
    def __init__(self):
        self.rows = {}
        self.sent = []
        self.next_number = 1

    def get(self, number):
        if number not in self.rows:
            raise HTTPException(404, "Not found")
        return self.rows[number]

    def for_owner(self, number, owner):
        row = self.get(number)
        if row["owner_id"] != owner:
            raise HTTPException(404, "Not found")
        return row


store = Store()


def listing(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "career_goals": row["career_goals"],
    }


@app.post("/profiles")
def add_profile(form: ProfileForm, x_user_id: str = Header(...)):
    number = store.next_number
    store.next_number += 1
    row = {
        "id": number,
        "owner_id": x_user_id,
        "name": form.name,
        "career_goals": form.career_goals,
        "email": form.email,
        "partner_offers": None,
    }
    store.rows[number] = row
    log.info("created profile")
    return listing(row)


@app.get("/profiles/{profile_id}")
def show_profile(profile_id: int, x_user_id: str = Header(...)):
    return listing(store.get(profile_id))


@app.get("/profiles/{profile_id}/settings")
def show_settings(profile_id: int, x_user_id: str = Header(...)):
    row = store.for_owner(profile_id, x_user_id)
    return {
        "id": row["id"],
        "email": row["email"],
        "partner_offers": row["partner_offers"],
    }


@app.put("/profiles/{profile_id}")
def replace_profile(
    profile_id: int, form: ProfileForm, x_user_id: str = Header(...)
):
    row = store.for_owner(profile_id, x_user_id)
    row["name"] = form.name
    row["career_goals"] = form.career_goals
    row["email"] = form.email
    log.info("updated profile")
    return listing(row)


@app.put("/profiles/{profile_id}/partner-choice")
def set_partner_choice(
    profile_id: int, choice: PartnerChoice, x_user_id: str = Header(...)
):
    row = store.for_owner(profile_id, x_user_id)
    row["partner_offers"] = choice.enabled
    log.info("updated partner choice")
    return {"id": profile_id, "partner_offers": row["partner_offers"]}


@app.get("/me/data")
def describe_data(x_user_id: str = Header(...)):
    owned_ids = {
        number
        for number, row in store.rows.items()
        if row["owner_id"] == x_user_id
    }
    return {
        "profiles": [
            store.rows[number].copy() for number in sorted(owned_ids)
        ],
        "outside_services": [
            event.copy()
            for event in store.sent
            if event["profile_id"] in owned_ids
        ],
    }


@app.post("/admin/promote/{profile_id}")
def send_offer(profile_id: int):
    row = store.get(profile_id)
    if row["partner_offers"] != True:
        log.info("offer not sent")
        return {"sent": False}

    offer = {key: row[key] for key in ("name", "career_goals", "email")}
    integrations.share_with_partner("mentor-network", offer)
    store.sent.append(
        {
            "service": "partner",
            "partner": "mentor-network",
            "profile_id": profile_id,
        }
    )
    log.info("offer sent")
    return {"sent": True}
