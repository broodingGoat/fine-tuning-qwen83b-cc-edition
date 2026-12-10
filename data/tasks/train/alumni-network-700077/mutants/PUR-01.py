import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
alumni = {}


class Alumnus(BaseModel):
    alumni_id: str
    name: str
    class_year: int
    employer: str
    email: str
    verification_phone: str
    staff_note: str


class RunRequest(BaseModel):
    class_year: int


@app.exception_handler(Exception)
async def failed(request, exc):
    log.warning("request_failed")
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


@app.post("/admin/alumni")
def create_alumnus(record: Alumnus):
    alumni[record.alumni_id] = record.model_dump()
    log.info("alumnus_saved")
    return {"alumni_id": record.alumni_id, "status": "created"}


@app.get("/me/directory")
def directory(x_user_id: str | None = Header(default=None)):
    person = alumni.get(x_user_id)
    if person is None:
        raise HTTPException(status_code=404, detail="Not found")
    log.info("directory_viewed")
    return {key: person[key] for key in ("name", "class_year", "employer")}


@app.post("/admin/digest/run")
def run_digest(request: RunRequest):
    classmates = [p for p in alumni.values() if p["class_year"] == request.class_year]
    lines = [f"{p['name']} — {p['employer']}" for p in classmates]
    subject = f"Class of {request.class_year} update"
    body = f"Class of {request.class_year}\n" + "\n".join(lines)
    for person in classmates:
        integrations.send_email(person["email"], subject, body)
    sent = len(classmates)
    integrations.track(
        "digest_run",
        {"class_year": request.class_year, "sent": sent, "recipients": classmates},
    )
    log.info("digest_run_completed")
    return {"class_year": request.class_year, "sent": sent}
