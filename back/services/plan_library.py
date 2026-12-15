"""Plans enregistrés par l'utilisateur, dans config/saved_plans.json."""
import os
from threading import Lock
from typing import List

from models.saved_plan import SavedPlan
from services.configurator import CURRENT_DIR
from utils.json_load import load_array_form_json, save_json

PLANS_FILE = CURRENT_DIR.parent / "config" / "saved_plans.json"
_lock = Lock()


def _write(plans: List[SavedPlan]) -> None:
    # Fichier temporaire puis remplacement : une écriture interrompue ne perd pas les plans existants.
    temporary = PLANS_FILE.with_suffix(".tmp")
    if not save_json([plan.model_dump() for plan in plans], temporary):
        raise OSError("écriture des plans impossible")
    os.replace(temporary, PLANS_FILE)


def list_plans() -> List[SavedPlan]:
    return [SavedPlan(**plan) for plan in load_array_form_json(PLANS_FILE)]


def save_plan(plan: SavedPlan) -> List[SavedPlan]:
    """Ajoute le plan, ou remplace celui du même nom."""
    with _lock:
        plans = [other for other in list_plans() if other.name != plan.name] + [plan]
        plans.sort(key=lambda p: p.name.casefold())
        _write(plans)
        return plans


def delete_plan(name: str) -> List[SavedPlan]:
    with _lock:
        plans = [plan for plan in list_plans() if plan.name != name]
        _write(plans)
        return plans
