import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
albums = {}
photos = {}
notifications = {}
transfers = {}
next_ids = {"album": 0, "photo": 0, "notification": 0}


def new_id(kind):
    next_ids[kind] += 1
    return next_ids[kind]


def owned_album(album_id, user):
    item = albums.get(album_id)
    if item is None or item["owner"] != user:
        raise HTTPException(status_code=404, detail="Not found")
    return item


class AlbumInput(BaseModel):
    title: str
    notification_email: str


class PhotoInput(BaseModel):
    caption: str
    place_name: str
    face_names: list[str]
    taken_on: str


class NotificationInput(BaseModel):
    subject: str
    message: str


@app.post("/albums")
def create_album(body: AlbumInput, x_user_id: str = Header(...)):
    aid = new_id("album")
    albums[aid] = {"album_id": aid, "owner": x_user_id, **body.model_dump()}
    log.info("album created %s", aid)
    return {"album_id": aid, "title": body.title}


@app.post("/albums/{album_id}/photos")
def add_photo(album_id: int, body: PhotoInput, x_user_id: str = Header(...)):
    owned_album(album_id, x_user_id)
    pid = new_id("photo")
    photos[pid] = {"photo_id": pid, "album_id": album_id, **body.model_dump()}
    log.info("photo added %s", pid)
    return {"photo_id": pid, "caption": body.caption}


@app.get("/albums")
def list_albums(x_user_id: str = Header(...)):
    return {"albums": [
        {"album_id": a["album_id"], "title": a["title"]}
        for a in albums.values() if a["owner"] == x_user_id
    ]}


@app.post("/albums/{album_id}/notifications")
def queue_notification(album_id: int, body: NotificationInput,
                       x_user_id: str = Header(...)):
    owned_album(album_id, x_user_id)
    nid = new_id("notification")
    notifications[nid] = {
        "notification_id": nid, "album_id": album_id,
        **body.model_dump(), "status": "queued",
    }
    log.info("notification queued %s", nid)
    return {"notification_id": nid, "status": "queued"}


@app.post("/admin/notifications/run")
def run_notifications():
    sent = 0
    for n in notifications.values():
        if n["status"] != "queued":
            continue
        a = albums[n["album_id"]]
        nid = n["notification_id"]
        email = {
            "service": "email", "notification_id": nid,
            "to": a["notification_email"], "subject": n["subject"],
            "body": n["message"],
        }
        integrations.send_email(email["to"], email["subject"], email["body"])
        transfers.setdefault(a["owner"], []).append(email)
        properties = {"notification_id": nid}
        integrations.track("notification_sent", properties)
        transfers[a["owner"]].append({
            "service": "analytics", "notification_id": nid,
            "event": "notification_sent", "properties": properties.copy(),
        })
        n["status"] = "sent"
        sent += 1
        log.info("notification sent %s", nid)
    return {"sent": sent}


@app.get("/my-data")
def my_data(x_user_id: str = Header(...)):
    result = []
    for a in albums.values():
        if a["owner"] != x_user_id:
            continue
        aid = a["album_id"]
        result.append({
            "album_id": aid, "title": a["title"],
            "notification_email": a["notification_email"],
            "photos": [
                {k: p[k] for k in
                 ("photo_id", "caption", "place_name", "face_names", "taken_on")}
                for p in photos.values() if p["album_id"] == aid
            ],
            "notifications": [
                {k: n[k] for k in
                 ("notification_id", "subject", "message", "status")}
                for n in notifications.values() if n["album_id"] == aid
            ],
        })
    return {
        "albums": result,
        "transfers": [
            t for t in transfers.get(x_user_id, [])
            if t["service"] == "email"
        ],
    }
