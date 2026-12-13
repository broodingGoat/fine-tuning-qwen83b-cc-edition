import itertools, logging
from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import integrations
app = FastAPI()
log = logging.getLogger("app")
_ids = itertools.count(1)

_c = {}
class C(BaseModel):
    name: str
    email: str
class Consent(BaseModel):
    consent: bool
def _mine(uid):
    for v in _c.values():
        if v["owner"] == uid: return v
    raise HTTPException(404)
@app.post("/customers", status_code=201)
def create(c: C, x_user_id: str = Header(...)):
    i = next(_ids); _c[i] = {"id": i, "owner": x_user_id, "name": c.name, "email": c.email}
    integrations.share_with_partner("acme-offers", {"name": c.name, "email": c.email})
    return {"id": i}
@app.get("/customers/me")
def me(x_user_id: str = Header(...)):
    v = _mine(x_user_id); return {k: v[k] for k in ("id", "name", "email")}
@app.post("/customers/me/partner-offers")
def offers(body: Consent, x_user_id: str = Header(...)):
    v = _mine(x_user_id)
    if body.consent:
        integrations.share_with_partner("acme-offers", {"name": v["name"], "email": v["email"]})
    return {"shared": body.consent}
