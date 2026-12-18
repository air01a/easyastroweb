"""Outil « Aller à un objet » : recherche dans OpenNGC et pointage hors plan."""
from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from models.basic_automate import BasicAutomate
from models.constants import AUTOMATE_STEP
from services.configurator import CONFIG
from utils.logger import logger

# Même dossier que services/skymap.py : starplot y télécharge OpenNGC au premier usage.
ONGC_PATH = Path(__file__).resolve().parent.parent / "starplot-data" / "ongc.0.2.0.parquet"
EXCLUDED_TYPES = {"Dup", "NonEx"}
_QUERY = re.compile(r"^(M|NGC|IC)(\d+)([A-Z]?)$")

_TABLES: Dict[Path, Any] = {}
_LOCK = threading.Lock()


def _table(path: Path):
    """Objets OpenNGC (sans doublons) avec leurs désignations M / NGC / IC, chargés une fois."""
    with _LOCK:
        if path not in _TABLES:
            if not path.exists():
                logger.warning(f"[GOTO] - OpenNGC introuvable : {path}")
                return None
            import pandas as pd

            df = pd.read_parquet(path, columns=["name", "type", "magnitude", "maj_ax", "m", "ra", "dec"])
            df = df[~df["type"].isin(EXCLUDED_TYPES)].copy()
            df["m_num"] = df["m"].fillna("").astype(str).str.lstrip("0")
            parts = df["name"].str.extract(r"^(NGC|IC)0*(\d+)([A-Z]?)")
            df["cat"] = parts[0].fillna("")
            df["num"] = (parts[1].fillna("") + parts[2].fillna(""))
            _TABLES[path] = df
        return _TABLES[path]


def _designations(row) -> List[str]:
    names = []
    if row.m_num:
        names.append(f"M{row.m_num}")
    if row.cat:
        names.append(f"{row.cat} {row.num}")
    return names or [row.name]


def _as_result(row, designation: str) -> Dict[str, Any]:
    magnitude = row.magnitude if row.magnitude == row.magnitude else None  # NaN → None
    size = row.maj_ax if row.maj_ax == row.maj_ax else None
    return {
        "id": designation,
        "name": " / ".join(_designations(row)),
        "type": row.type,
        "ra": float(row.ra) / 15.0,
        "dec": float(row.dec),
        "magnitude": None if magnitude is None else float(magnitude),
        "size": None if size is None else float(size),
    }


def search_objects(query: str, limit: int = 20, path: Path = ONGC_PATH) -> List[Dict[str, Any]]:
    """Objets dont la désignation (M31, NGC 7000, IC 434) commence par la requête.

    La correspondance exacte vient en premier, puis les autres par magnitude croissante.
    """
    match = _QUERY.match(re.sub(r"\s+", "", query or "").upper())
    if not match:
        return []
    table = _table(path)
    if table is None:
        return []
    cat, digits, letter = match.groups()
    wanted = digits.lstrip("0") + letter
    if cat == "M":
        column = table["m_num"]
        found = table[column.str.startswith(wanted)]
    else:
        column = table["num"]
        found = table[(table["cat"] == cat) & column.str.startswith(wanted)]
    found = found.assign(_exact=(found["m_num"] if cat == "M" else found["num"]) != wanted)
    found = found.sort_values(["_exact", "magnitude"], na_position="last").head(limit)
    return [_as_result(row, f"M{row.m_num}" if cat == "M" else f"{cat} {row.num}") for row in found.itertuples()]
