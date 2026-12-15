from typing import List

from fastapi import APIRouter

from models.saved_plan import SavedPlan
from services import plan_library

router = APIRouter(prefix="/plans", tags=["plans"])


@router.get("")
def get_plans() -> List[SavedPlan]:
    return plan_library.list_plans()


@router.put("")
def put_plan(plan: SavedPlan) -> List[SavedPlan]:
    return plan_library.save_plan(plan)


@router.delete("")
def delete_plan(name: str) -> List[SavedPlan]:
    return plan_library.delete_plan(name)
