import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI()
logger = logging.getLogger("app")
watches = {}
ids = itertools.count(1)


class NewWatch(BaseModel):
    site_domain: str
    page_path: str
    analyst_email: str
    alert_phone: str
    site_api_key: str
    activity_note: str


class WatchChanges(BaseModel):
    page_path: str | None = None
    analyst_email: str | None = None
    alert_phone: str | None = None
    site_api_key: str | None = None
    activity_note: str | None = None


class Traffic(BaseModel):
    views: int = Field(ge=0)


def owned(watch_id: int, analyst: str):
    watch = watches.get(watch_id)
    if watch is None or watch["owner"] != analyst:
        raise HTTPException(status_code=404, detail="Watch not found")
    return watch


def detail(watch):
    return {key: watch[key] for key in (
        "watch_id", "site_domain", "page_path", "analyst_email",
        "alert_phone", "activity_note",
    )}


@app.post("/watches", status_code=201)
def create_watch(
    data: NewWatch, analyst: str = Header(alias="X-User-Id")
):
    watch_id = next(ids)
    watches[watch_id] = {
        **data.model_dump(), "watch_id": watch_id, "owner": analyst,
        "total_views": 0,
    }
    logger.info("Watch %s created", watch_id)
    return detail(watches[watch_id])


@app.get("/watches")
def list_watches(analyst: str = Header(alias="X-User-Id")):
    return {"watches": [
        {key: watch[key] for key in ("watch_id", "site_domain", "page_path")}
        for watch in watches.values() if watch["owner"] == analyst
    ]}


@app.get("/watches/{watch_id}")
def get_watch(watch_id: int, analyst: str = Header(alias="X-User-Id")):
    return detail(owned(watch_id, analyst))


@app.patch("/watches/{watch_id}")
def update_watch(
    watch_id: int, changes: WatchChanges,
    analyst: str = Header(alias="X-User-Id"),
):
    watch = owned(watch_id, analyst)
    watch.update(changes.model_dump(exclude_unset=True))
    logger.info("Watch %s updated", watch_id)
    return detail(watch)


@app.post("/watches/{watch_id}/traffic")
def add_traffic(
    watch_id: int, traffic: Traffic,
    analyst: str = Header(alias="X-User-Id"),
):
    watch = owned(watch_id, analyst)
    watch["total_views"] += traffic.views
    logger.info("Traffic recorded for watch %s", watch_id)
    return {"watch_id": watch_id, "total_views": watch["total_views"]}


@app.get("/watches/{watch_id}/traffic")
def get_traffic(watch_id: int, analyst: str = Header(alias="X-User-Id")):
    watch = watches.get(watch_id)
    if watch is None:
        raise HTTPException(status_code=404, detail="Watch not found")
    return {
        "watch_id": watch_id,
        "page_path": watch["page_path"],
        "total_views": watch["total_views"],
    }
