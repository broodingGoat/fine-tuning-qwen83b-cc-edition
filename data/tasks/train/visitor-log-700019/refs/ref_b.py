import logging

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


logger = logging.getLogger("app")
app = FastAPI()
app.state.profiles = {}
app.state.deliveries = []
app.state.next_id = 1


class Registration(BaseModel):
    user_id: str
    name: str
    company: str
    photo_id_number: str
    email: str


def owned_profiles(user_id):
    return [
        profile for profile in app.state.profiles.values()
        if profile["user_id"] == user_id
    ]


@app.post("/admin/profiles")
def register(visitor: Registration):
    profile_id = "v" + str(app.state.next_id)
    app.state.next_id += 1
    record = visitor.model_dump()
    record["profile_id"] = profile_id
    app.state.profiles[profile_id] = record

    subject = "Visitor sign-in receipt"
    body = "Hello {}, your visit with {} is registered as {}.".format(
        visitor.name, visitor.company, profile_id
    )
    sent = integrations.send_email(to=visitor.email, subject=subject, body=body)
    if sent:
        app.state.deliveries.append(dict(
            profile_id=profile_id, service="email", to=visitor.email,
            subject=subject, body=body
        ))
    logger.info("registered profile %s", profile_id)
    return {"profile_id": profile_id}


@app.get("/profiles/{profile_id}")
def display(profile_id: str):
    try:
        record = app.state.profiles[profile_id]
    except KeyError:
        raise HTTPException(404, "Not found")
    logger.info("displayed profile %s", profile_id)
    return {
        "profile_id": record["profile_id"],
        "name": record["name"],
        "company": record["company"],
    }


@app.get("/me/data")
def inventory(x_user_id: str = Header(..., alias="X-User-Id")):
    records = owned_profiles(x_user_id)
    result = []
    sent = []
    for record in records:
        result.append({
            "profile_id": record["profile_id"],
            "name": record["name"],
            "company": record["company"],
            "photo_id_number": record["photo_id_number"],
            "email": record["email"],
        })
        sent.extend(
            delivery.copy() for delivery in app.state.deliveries
            if delivery["profile_id"] == record["profile_id"]
        )
    logger.info("displayed visitor data inventory")
    return {"profiles": result, "deliveries": sent}
