from fastapi import APIRouter

router = APIRouter()

ITEMS = [
    {"id": 1, "name": "observer"},
    {"id": 2, "name": "analyst"},
    {"id": 3, "name": "wisdom loop"},
]


@router.get("/api/items")
def list_items():
    return ITEMS
