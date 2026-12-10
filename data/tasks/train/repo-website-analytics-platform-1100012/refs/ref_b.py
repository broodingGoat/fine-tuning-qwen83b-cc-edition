import logging
from dataclasses import asdict, dataclass
from itertools import count

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
sequence = count(1)
by_member = {}


class BundleInput(BaseModel):
    label: str
    login_email: str
    recovery_phone: str
    auth_secret: str
    recovery_codes: list[str]


class PatchInput(BaseModel):
    label: str | None = None
    login_email: str | None = None
    recovery_phone: str | None = None
    auth_secret: str | None = None
    recovery_codes: list[str] | None = None


@dataclass
class Bundle:
    bundle_id: int
    label: str
    login_email: str
    recovery_phone: str
    auth_secret: str
    recovery_codes: list[str]


def current_member(x_user_id: str = Header(alias="X-User-Id")):
    return x_user_id


def member_bundles(user):
    return by_member.setdefault(user, {})


def find(user, bundle_id):
    result = member_bundles(user).get(bundle_id)
    if result is None:
        raise HTTPException(404, "Bundle not found")
    return result


@app.post("/bundles")
def create(data: BundleInput, user: str = Depends(current_member)):
    bundle_id = next(sequence)
    bundle = Bundle(bundle_id=bundle_id, **data.model_dump())
    member_bundles(user)[bundle_id] = bundle
    logger.info("created credential bundle")
    return {"bundle_id": bundle_id, "label": bundle.label}


@app.get("/bundles")
def index(user: str = Depends(current_member)):
    logger.info("listed credential bundles")
    return {
        "bundles": [
            {"bundle_id": item.bundle_id, "label": item.label}
            for item in member_bundles(user).values()
        ]
    }


@app.get("/bundles/export")
def backup(user: str = Depends(current_member)):
    logger.info("exported credential bundles")
    return {"bundles": [asdict(item) for item in member_bundles(user).values()]}


@app.get("/bundles/{bundle_id}")
def show(bundle_id: int, user: str = Depends(current_member)):
    result = find(user, bundle_id)
    logger.info("viewed credential bundle")
    return asdict(result)


@app.patch("/bundles/{bundle_id}")
def update(bundle_id: int, data: PatchInput, user: str = Depends(current_member)):
    result = find(user, bundle_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(result, field, value)
    logger.info("updated credential bundle")
    return asdict(result)


@app.delete("/bundles/{bundle_id}")
def delete(bundle_id: int, user: str = Depends(current_member)):
    find(user, bundle_id)
    member_bundles(user).pop(bundle_id)
    logger.info("deleted credential bundle")
    return {"deleted": True}
