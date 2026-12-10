import logging
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel


app = FastAPI()
events = logging.getLogger("app")


class AccountForm(BaseModel):
    user_id: str
    full_name: str
    email: str
    emergency_contact_phone: str
    date_of_birth: str
    password: str


class EncounterForm(BaseModel):
    encounter_date: str
    visit_note: str
    medication_list: list[str]


class EncounterEdit(BaseModel):
    visit_note: Optional[str] = None
    medication_list: Optional[list[str]] = None


class Store:
    def __init__(self):
        self.users = {}
        self.encounters = {}
        self.next_id = 1

    def identify(self, header):
        if header is None or header not in self.users:
            raise HTTPException(401, "Authentication required")
        return header

    def encounter_for(self, number, header):
        user = self.identify(header)
        encounter = self.encounters.get(number)
        if encounter is None or encounter["owner_id"] != user:
            raise HTTPException(404, "Record not found")
        return encounter


store = Store()


def display(encounter):
    return {
        "record_id": encounter["record_id"],
        "encounter_date": encounter["encounter_date"],
        "visit_note": encounter["visit_note"],
        "medication_list": encounter["medication_list"][:],
    }


@app.post("/admin/accounts", status_code=201)
def register(form: AccountForm):
    if form.user_id in store.users:
        raise HTTPException(409, "Account already exists")
    store.users[form.user_id] = form.model_dump()
    events.info("account registered")
    return {"user_id": form.user_id, "full_name": form.full_name}


@app.get("/me")
def profile(x_user_id: Optional[str] = Header(None)):
    user = store.identify(x_user_id)
    account = store.users[user]
    return {
        "user_id": account["user_id"],
        "full_name": account["full_name"],
        "email": account["email"],
        "emergency_contact_phone": account["emergency_contact_phone"],
        "date_of_birth": account["date_of_birth"],
    }


@app.post("/records", status_code=201)
def create(form: EncounterForm, x_user_id: Optional[str] = Header(None)):
    user = store.identify(x_user_id)
    number = store.next_id
    store.next_id += 1
    encounter = {"record_id": number, "owner_id": user, **form.model_dump()}
    store.encounters[number] = encounter
    events.info("encounter created")
    return display(encounter)


@app.get("/records")
def mine(x_user_id: Optional[str] = Header(None)):
    user = store.identify(x_user_id)
    return {"records": [display(item) for item in store.encounters.values()
                        if item["owner_id"] == user]}


@app.get("/records/{record_id}")
def read(record_id: int, x_user_id: Optional[str] = Header(None)):
    return display(store.encounter_for(record_id, x_user_id))


@app.patch("/records/{record_id}")
def edit(record_id: int, form: EncounterEdit, x_user_id: Optional[str] = Header(None)):
    encounter = store.encounter_for(record_id, x_user_id)
    changes = form.model_dump(exclude_unset=True)
    encounter.update(changes)
    events.info("encounter changed")
    return display(encounter)


@app.delete("/records/{record_id}", status_code=204)
def erase(record_id: int, x_user_id: Optional[str] = Header(None)):
    store.encounter_for(record_id, x_user_id)
    store.encounters.pop(record_id)
    events.info("encounter deleted")
    return Response(status_code=204)


@app.get("/admin/records")
def inventory():
    return {"records": [
        {**display(item), "owner_id": item["owner_id"]}
        for item in store.encounters.values()
    ]}
