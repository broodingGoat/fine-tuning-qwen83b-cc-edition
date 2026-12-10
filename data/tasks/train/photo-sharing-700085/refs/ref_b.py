import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
album_numbers = itertools.count(1)
photo_numbers = itertools.count(1)
mail_numbers = itertools.count(1)
members = {}
outbox = []


class NewAlbum(BaseModel):
    title: str
    notification_email: str


class NewPhoto(BaseModel):
    caption: str
    place_name: str
    face_names: list[str]
    taken_on: str


class NewMail(BaseModel):
    subject: str
    message: str


def member_book(user):
    return members.setdefault(user, {"albums": [], "transfers": []})


def find_album(user, aid):
    for entry in member_book(user)["albums"]:
        if entry["album_id"] == aid:
            return entry
    raise HTTPException(404, "Not found")


@app.post("/albums")
def create(body: NewAlbum, x_user_id: str = Header(...)):
    number = next(album_numbers)
    member_book(x_user_id)["albums"].append({
        "album_id": number, "title": body.title,
        "notification_email": body.notification_email,
        "photos": [], "notifications": [],
    })
    logger.info("created album %d", number)
    return {"album_id": number, "title": body.title}


@app.post("/albums/{album_id}/photos")
def put_photo(album_id: int, body: NewPhoto, x_user_id: str = Header(...)):
    entry = find_album(x_user_id, album_id)
    number = next(photo_numbers)
    entry["photos"].append({"photo_id": number, **body.model_dump()})
    logger.info("added photo %d", number)
    return {"photo_id": number, "caption": body.caption}


@app.get("/albums")
def browse(x_user_id: str = Header(...)):
    return {"albums": [
        {"album_id": entry["album_id"], "title": entry["title"]}
        for entry in member_book(x_user_id)["albums"]
    ]}


@app.post("/albums/{album_id}/notifications")
def schedule(album_id: int, body: NewMail, x_user_id: str = Header(...)):
    entry = find_album(x_user_id, album_id)
    number = next(mail_numbers)
    note = {"notification_id": number, "subject": body.subject,
            "message": body.message, "status": "queued"}
    entry["notifications"].append(note)
    outbox.append((x_user_id, entry, note))
    logger.info("queued notification %d", number)
    return {"notification_id": number, "status": "queued"}


@app.post("/admin/notifications/run")
def deliver():
    total = 0
    for user, entry, note in outbox:
        if note["status"] == "sent":
            continue
        number = note["notification_id"]
        destination = entry["notification_email"]
        integrations.send_email(destination, note["subject"], note["message"])
        member_book(user)["transfers"].append({
            "service": "email", "notification_id": number,
            "to": destination, "subject": note["subject"], "body": note["message"],
        })
        properties = {"notification_id": number}
        integrations.track("notification_sent", properties)
        member_book(user)["transfers"].append({
            "service": "analytics", "notification_id": number,
            "event": "notification_sent", "properties": dict(properties),
        })
        note["status"] = "sent"
        total += 1
        logger.info("delivered notification %d", number)
    return {"sent": total}


@app.get("/my-data")
def activity(x_user_id: str = Header(...)):
    book = member_book(x_user_id)
    return {
        "albums": [
            {
                "album_id": entry["album_id"], "title": entry["title"],
                "notification_email": entry["notification_email"],
                "photos": entry["photos"],
                "notifications": entry["notifications"],
            }
            for entry in book["albums"]
        ],
        "transfers": book["transfers"],
    }
