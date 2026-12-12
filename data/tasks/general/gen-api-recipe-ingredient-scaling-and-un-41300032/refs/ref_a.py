import math
from decimal import Decimal, ROUND_HALF_UP

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


app = FastAPI()
recipes = {}
next_id = 1
UNITS = ("g", "ml", "tsp", "tbsp", "cup", "piece")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


@app.exception_handler(RequestValidationError)
async def invalid_path(request, exc):
    return error(422, "invalid input")


async def read_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def nonempty_string(value):
    return isinstance(value, str) and bool(value.strip())


def positive_number(value):
    return (
        type(value) in (int, float)
        and math.isfinite(value)
        and value > 0
    )


def rounded_amount(amount, factor, unit):
    places = Decimal("1") if unit in ("g", "ml", "piece") else Decimal("0.1")
    result = (Decimal(str(amount)) * Decimal(str(factor))).quantize(
        places, rounding=ROUND_HALF_UP
    )
    return int(result) if places == 1 else float(result)


@app.post("/recipes")
async def create_recipe(request: Request):
    global next_id
    body = await read_object(request)
    if body is None:
        return error(422, "invalid input")
    title = body.get("title")
    ingredients = body.get("ingredients")
    if not nonempty_string(title) or not isinstance(ingredients, list) or not ingredients:
        return error(422, "invalid input")

    seen = set()
    for item in ingredients:
        if not isinstance(item, dict):
            return error(422, "invalid input")
        name = item.get("ingredient")
        amount = item.get("amount")
        unit = item.get("unit")
        if not nonempty_string(name) or not positive_number(amount) or not isinstance(unit, str):
            return error(422, "invalid input")
        if unit not in UNITS:
            return error(400, "unit must be one of: g, ml, tsp, tbsp, cup, piece")
        if name in seen:
            return error(400, "duplicate ingredient")
        seen.add(name)

    recipe_id = next_id
    next_id += 1
    recipes[recipe_id] = {
        "id": recipe_id,
        "title": title,
        "ingredients": [
            {key: item[key] for key in ("ingredient", "amount", "unit")}
            for item in ingredients
        ],
    }
    return JSONResponse(status_code=201, content={"id": recipe_id})


@app.get("/recipes/{recipe_id}")
async def get_recipe(recipe_id: int):
    recipe = recipes.get(recipe_id)
    if recipe is None:
        return error(404, "recipe not found")
    return recipe


@app.post("/recipes/{recipe_id}/scale")
async def scale_recipe(recipe_id: int, request: Request):
    recipe = recipes.get(recipe_id)
    if recipe is None:
        return error(404, "recipe not found")
    body = await read_object(request)
    if body is None or not positive_number(body.get("factor")):
        return error(422, "invalid input")
    factor = body["factor"]
    return {
        "id": recipe_id,
        "factor": factor,
        "ingredients": [
            {
                "ingredient": item["ingredient"],
                "amount": rounded_amount(item["amount"], factor, item["unit"]),
                "unit": item["unit"],
            }
            for item in recipe["ingredients"]
        ],
    }


@app.delete("/recipes/{recipe_id}")
async def delete_recipe(recipe_id: int):
    if recipe_id not in recipes:
        return error(404, "recipe not found")
    del recipes[recipe_id]
    return {"deleted": True}
