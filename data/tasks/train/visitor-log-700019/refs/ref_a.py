import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel
import integrations


app = FastAPI()
app.state.profiles = {}
app.state.deliveries = []
app.state.next_id = 1
log = logging.getLogger("app")


class NewProfile(BaseModel):
    user_id: str
    name: str
    company: str
    photo_id_number: str
    email: str


@app.post("/admin/profiles")
def create_profile(payload: NewProfile):
    profile_id = f"v{app.state.next_id}"
    app.state.next_id += 1
    profile = {"profile_id": profile_id, **payload.model_dump()}
    subject = "Visitor sign-in receipt"
    body = (
        f"Hello {payload.name}, your visit with {payload.company} "
        f"is registered as {profile_id}."
    )
    app.state.profiles[profile_id] = profile
    if integrations.send_email(payload.email, subject, body):
        app.state.deliveries.append({
            "profile_id": profile_id,
            "service": "email",
            "to": payload.email,
            "subject": subject,
            "body": body,
        })
    log.info("profile created: %s", profile_id)
    return {"profile_id": profile_id}


@app.get("/profiles/{profile_id}")
def public_profile(profile_id: str):
    profile = app.state.profiles.get(profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Not found")
    log.info("public profile viewed: %s", profile_id)
    return {key: profile[key] for key in ("profile_id", "name", "company")}


@app.get("/me/data")
def my_data(x_user_id: str = Header(..., alias="X-User-Id")):
    profiles = [
        {key: profile[key] for key in
         ("profile_id", "name", "company", "photo_id_number", "email")}
        for profile in app.state.profiles.values()
        if profile["user_id"] == x_user_id
    ]
    ids = {profile["profile_id"] for profile in profiles}
    deliveries = [
        dict(delivery) for delivery in app.state.deliveries
        if delivery["profile_id"] in ids
    ]
    log.info("visitor data page viewed")
    return {"profiles": profiles, "deliveries": deliveries}
