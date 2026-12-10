import logging
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
applications = {}
exports = {}


class ApplicationInput(BaseModel):
    name: str
    tax_id: str
    bank_statements: list[str]
    credit_score: int


class ExportInput(BaseModel):
    application_ids: list[str]


def owned_application(application_id, user):
    record = applications.get(application_id)
    if record is None or record["owner"] != user:
        raise HTTPException(status_code=404, detail="Not found")
    return record


def owned_export(export_id, user):
    job = exports.get(export_id)
    if job is None or job["owner"] != user:
        raise HTTPException(status_code=404, detail="Not found")
    return job


def row(application_id):
    return {"application_id": application_id, **applications[application_id]["fields"]}


@app.post("/applications")
def add_application(data: ApplicationInput, user: str = Header(alias="X-User-Id")):
    application_id = str(uuid4())
    applications[application_id] = {"owner": user, "fields": data.model_dump()}
    log.info("application created %s", application_id)
    return row(application_id)


@app.get("/applications")
def list_applications(user: str = Header(alias="X-User-Id")):
    return {
        "applications": [
            {"application_id": key, "name": value["fields"]["name"]}
            for key, value in applications.items()
            if value["owner"] == user
        ]
    }


@app.get("/applications/{application_id}")
def get_application(application_id: str, user: str = Header(alias="X-User-Id")):
    owned_application(application_id, user)
    return row(application_id)


@app.delete("/applications/{application_id}")
def delete_application(application_id: str, user: str = Header(alias="X-User-Id")):
    owned_application(application_id, user)
    del applications[application_id]
    for job in exports.values():
        if job["owner"] == user:
            job["ids"] = [key for key in job["ids"] if key != application_id]
    log.info("application deleted %s", application_id)
    return {"deleted": True}


@app.post("/exports")
def make_export(data: ExportInput, user: str = Header(alias="X-User-Id")):
    for application_id in data.application_ids:
        owned_application(application_id, user)
    export_id = str(uuid4())
    exports[export_id] = {"owner": user, "ids": list(data.application_ids)}
    count = len(data.application_ids)
    integrations.track(
        "bulk_export_created",
        {
            "export_id": export_id,
            "row_count": count,
            "application_names": [
                applications[key]["fields"]["name"] for key in data.application_ids
            ],
        },
    )
    log.info("export created %s", export_id)
    return {"export_id": export_id, "row_count": count}


@app.get("/exports/{export_id}")
def get_export(export_id: str, user: str = Header(alias="X-User-Id")):
    job = owned_export(export_id, user)
    rows = [row(key) for key in job["ids"] if key in applications]
    return {"export_id": export_id, "row_count": len(rows), "rows": rows}
