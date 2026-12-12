import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
exports = {}
owners = {}
next_export = 1
next_kit = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def valid_export(data, patch=False):
    if not isinstance(data, dict):
        return False
    allowed = {"employee_id", "salary", "ready", "tax_id"}
    if not set(data) <= allowed:
        return False
    if not patch and not {"employee_id", "salary"} <= set(data):
        return False
    if "employee_id" in data and (not isinstance(data["employee_id"], str)
                                  or not data["employee_id"].strip()):
        return False
    if "salary" in data and (type(data["salary"]) is not int or data["salary"] <= 0):
        return False
    if "ready" in data and type(data["ready"]) is not bool:
        return False
    if "tax_id" in data and not isinstance(data["tax_id"], str):
        return False
    return True


async def body_dict(request):
    try:
        return await request.json()
    except (ValueError, UnicodeDecodeError):
        return None


def accessible(export_id, user):
    return export_id in exports and owners[export_id] == user


@app.post("/exports")
async def create_export(request: Request, x_user_id: str = Header(...)):
    data = await body_dict(request)
    if not valid_export(data):
        return error(422, "invalid export")
    global next_export
    export_id = next_export
    next_export += 1
    exports[export_id] = {
        "id": export_id, "employee_id": data["employee_id"],
        "salary": data["salary"], "ready": data.get("ready", False),
        "tax_id": data.get("tax_id", ""),
    }
    owners[export_id] = x_user_id
    log.info("export created %s", export_id)
    return JSONResponse(status_code=201, content={"id": export_id})


@app.get("/exports/{export_id}")
def get_export(export_id: int, x_user_id: str = Header(...)):
    if not accessible(export_id, x_user_id):
        return error(404, "export not found")
    log.info("export viewed %s", export_id)
    return exports[export_id].copy()


@app.patch("/exports/{export_id}")
async def update_export(export_id: int, request: Request,
                        x_user_id: str = Header(...)):
    if not accessible(export_id, x_user_id):
        return error(404, "export not found")
    data = await body_dict(request)
    if not valid_export(data, patch=True):
        return error(422, "invalid export")
    exports[export_id].update(data)
    log.info("export updated %s", export_id)
    return exports[export_id].copy()


@app.post("/exports/{export_id}/kits")
async def create_kit(export_id: int, request: Request,
                     x_user_id: str = Header(...)):
    if not accessible(export_id, x_user_id):
        return error(404, "export not found")
    data = await body_dict(request)
    if not isinstance(data, dict) or set(data) != {"kind", "items"}:
        return error(422, "invalid batch")
    if data["kind"] not in ("preview", "release"):
        return error(422, "invalid kind")
    items = data["items"]
    if (not isinstance(items, list) or not items
            or any(not isinstance(item, dict)
                   or set(item) != {"code", "quantity"}
                   or not isinstance(item["code"], str)
                   or not item["code"].strip()
                   or type(item["quantity"]) is not int
                   or item["quantity"] <= 0 for item in items)):
        return error(422, "invalid batch")
    if not exports[export_id]["ready"]:
        return error(409, f"export for {exports[export_id]['employee_id']} not ready")
    global next_kit
    kit_id = next_kit
    next_kit += 1
    log.info("kit batch created %s", kit_id)
    return JSONResponse(status_code=201, content={
        "id": kit_id, "export_id": export_id, "kind": data["kind"],
        "total": sum(item["quantity"] for item in items),
    })
