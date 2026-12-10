import logging
from dataclasses import dataclass, field
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")


class ApplicationBody(BaseModel):
    name: str
    tax_id: str
    bank_statements: list[str]
    credit_score: int


class ExportBody(BaseModel):
    application_ids: list[str]


@dataclass
class Application:
    owner: str
    details: ApplicationBody


@dataclass
class Export:
    owner: str
    application_ids: list[str] = field(default_factory=list)


applications: dict[str, Application] = {}
exports: dict[str, Export] = {}


def find_application(key: str, owner: str) -> Application:
    application = applications.get(key)
    if application is None or application.owner != owner:
        raise HTTPException(404, "Not found")
    return application


def find_export(key: str, owner: str) -> Export:
    export = exports.get(key)
    if export is None or export.owner != owner:
        raise HTTPException(404, "Not found")
    return export


def present(key: str, application: Application) -> dict:
    return {"application_id": key, **application.details.model_dump()}


@app.post("/applications")
def create(body: ApplicationBody, user: str = Header(alias="X-User-Id")):
    key = str(uuid4())
    entry = Application(owner=user, details=body)
    applications[key] = entry
    logger.info("created application %s", key)
    return present(key, entry)


@app.get("/applications")
def index(user: str = Header(alias="X-User-Id")):
    return {
        "applications": [
            {"application_id": key, "name": entry.details.name}
            for key, entry in applications.items()
            if entry.owner == user
        ]
    }


@app.get("/applications/{application_id}")
def show(application_id: str, user: str = Header(alias="X-User-Id")):
    return present(application_id, find_application(application_id, user))


@app.delete("/applications/{application_id}")
def remove(application_id: str, user: str = Header(alias="X-User-Id")):
    find_application(application_id, user)
    applications.pop(application_id)
    for export in exports.values():
        if export.owner == user:
            export.application_ids = [
                key for key in export.application_ids if key != application_id
            ]
    logger.info("removed application %s", application_id)
    return {"deleted": True}


@app.post("/exports")
def create_export(body: ExportBody, user: str = Header(alias="X-User-Id")):
    for key in body.application_ids:
        find_application(key, user)
    key = str(uuid4())
    exports[key] = Export(owner=user, application_ids=body.application_ids.copy())
    result = {"export_id": key, "row_count": len(body.application_ids)}
    integrations.track("bulk_export_created", result.copy())
    logger.info("created export %s", key)
    return result


@app.get("/exports/{export_id}")
def show_export(export_id: str, user: str = Header(alias="X-User-Id")):
    export = find_export(export_id, user)
    rows = [
        present(key, applications[key])
        for key in export.application_ids
        if key in applications and applications[key].owner == user
    ]
    return {"export_id": export_id, "row_count": len(rows), "rows": rows}
