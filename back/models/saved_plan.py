from typing import List, Optional

from pydantic import BaseModel, Field, field_validator


class SavedCapture(BaseModel):
    imageCount: int = Field(gt=0)
    exposureTime: float = Field(gt=0)
    filter: str
    focus: bool
    gain: float


class SavedTarget(BaseModel):
    name: str  # nom et non index : l'index est la ligne dans le catalogue, il peut changer
    delay: float = Field(ge=0)  # secondes d'attente avant l'objet
    captures: List[SavedCapture]


class SavedPlan(BaseModel):
    name: str = Field(max_length=80)
    start: Optional[float] = None  # heure de départ choisie ; None = automatique
    targets: List[SavedTarget] = Field(min_length=1)

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("nom vide")
        return value.strip()
