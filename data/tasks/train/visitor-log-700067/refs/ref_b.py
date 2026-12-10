import logging

from fastapi import FastAPI, Header, HTTPException

import integrations


app = FastAPI()
log = logging.getLogger("app")


class SignInBook:
    def __init__(self):
        self.entries = {}
        self.print_jobs = {}
        self.outbound = {}
        self.sequence = 0

    def add(self, owner, fields):
        self.sequence += 1
        number = self.sequence
        self.entries[number] = dict(
            visit_id=number, owner_user_id=owner, status="waiting", **fields
        )
        self.outbound[number] = []
        return number

    def find(self, number, owner=None):
        entry = self.entries.get(number)
        if entry is None or (owner is not None and entry["owner_user_id"] != owner):
            raise HTTPException(404, "Visit not found")
        return entry

    def disclose(self, number, destination):
        self.outbound[number].append(destination)


book = SignInBook()
INPUT_FIELDS = ("name", "company", "photo_id_number", "host_user_id")


def identity(value):
    if not value:
        raise HTTPException(400, "Missing visitor identity")
    return value


@app.post("/visits")
def sign_in(payload: dict, x_user_id: str | None = Header(None)):
    owner = identity(x_user_id)
    fields = {}
    for field in INPUT_FIELDS:
        value = payload.get(field)
        if not isinstance(value, str) or not value.strip():
            raise HTTPException(400, "Invalid visit")
        fields[field] = value
    number = book.add(owner, fields)
    log.info("created visit %s", number)
    return dict(visit_id=number, status="waiting")


@app.get("/visits/{visit_id}")
def status(visit_id: int, x_user_id: str | None = Header(None)):
    entry = book.find(visit_id, identity(x_user_id))
    return dict(
        visit_id=visit_id,
        name=entry["name"],
        company=entry["company"],
        host_user_id=entry["host_user_id"],
        status=entry["status"],
    )


@app.post("/admin/visits/{visit_id}/admit")
def admit(visit_id: int, payload: dict):
    entry = book.find(visit_id)
    if entry["status"] != "waiting":
        raise HTTPException(409, "Visit already admitted")

    printing_data = {key: entry[key] for key in ("visit_id", "name", "company")}
    job = dict(printing_data, partner="badge-printer")
    book.print_jobs[visit_id] = job
    integrations.share_with_partner("badge-printer", printing_data)
    book.disclose(visit_id, "partner:badge-printer")
    integrations.track("visit_admitted", {"visit_id": visit_id})
    book.disclose(visit_id, "analytics")
    entry["status"] = "admitted"
    log.info("admitted visit %s", visit_id)
    return dict(visit_id=visit_id, status="admitted", badge_request=job.copy())


@app.get("/visits/{visit_id}/data")
def inventory(visit_id: int, x_user_id: str | None = Header(None)):
    entry = book.find(visit_id, identity(x_user_id))
    job = book.print_jobs.get(visit_id)
    return {
        "visit": entry.copy(),
        "badge_request": None if job is None else job.copy(),
        "sent_to": book.outbound[visit_id][:],
    }
