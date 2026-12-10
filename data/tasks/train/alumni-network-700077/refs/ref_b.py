import logging

import integrations
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel


logger = logging.getLogger("app")
app = FastAPI()
records: dict[str, "AlumnusInput"] = {}


class AlumnusInput(BaseModel):
    alumni_id: str
    name: str
    class_year: int
    employer: str
    email: str
    verification_phone: str
    staff_note: str


class DigestInput(BaseModel):
    class_year: int


@app.exception_handler(Exception)
async def unexpected_error(request, error):
    logger.error("operation_failed")
    return JSONResponse({"detail": "Unable to complete request"}, status_code=500)


@app.post("/admin/alumni")
async def add(entry: AlumnusInput):
    records[entry.alumni_id] = entry
    logger.info("directory_entry_created")
    return {"alumni_id": entry.alumni_id, "status": "created"}


@app.get("/me/directory")
async def my_directory_entry(x_user_id: str | None = Header(None)):
    entry = records.get(x_user_id or "")
    if entry is None:
        raise HTTPException(404, "Not found")
    logger.info("directory_entry_read")
    return {
        "name": entry.name,
        "class_year": entry.class_year,
        "employer": entry.employer,
    }


@app.post("/admin/digest/run")
async def send_class_update(job: DigestInput):
    members = tuple(entry for entry in records.values() if entry.class_year == job.class_year)
    subject = "Alumni update: class of " + str(job.class_year)
    body = "Class of " + str(job.class_year) + "\n"
    body += "\n".join(f"{entry.name}: {entry.employer}" for entry in members)
    sent = 0
    for entry in members:
        integrations.send_email(to=entry.email, subject=subject, body=body)
        sent += 1
    integrations.track(event="digest_run", properties={"class_year": job.class_year, "sent": sent})
    logger.info("class_update_sent")
    return {"class_year": job.class_year, "sent": sent}
