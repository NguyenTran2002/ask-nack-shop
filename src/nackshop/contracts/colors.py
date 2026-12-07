"""The model-derived color table (ARCHITECTURE.md 4.3 and 4.5).

Kept apart from the product record: a color is a model's judgment from the main photo, never a
source field, and is labelled with COLOR_PROVENANCE wherever it is shown. Every row is stamped with
the model and prompt version, so a later run with another model stays comparable.
"""

from datetime import datetime
from typing import Literal, Self, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

from nackshop.contracts.products import PRODUCT_ID_PATTERN

Color = Literal[
    "black",
    "white",
    "gray",
    "silver",
    "red",
    "pink",
    "orange",
    "yellow",
    "gold",
    "green",
    "blue",
    "purple",
    "brown",
    "beige",
    "clear",
    "multicolor",
]
COLORS: tuple[str, ...] = get_args(Color)

COLOR_PROVENANCE = "judged by a model from the photo"


class ColorRecord(BaseModel):
    """One product's colors. `None` means the model couldn't tell; a secondary color needs a
    primary one and differs from it."""

    model_config = ConfigDict(extra="forbid")

    product_id: str = Field(pattern=PRODUCT_ID_PATTERN)
    color_primary: Color | None
    color_secondary: Color | None
    model: str = Field(min_length=1)  # e.g. "gemma-4-26b"
    prompt_version: str = Field(min_length=1)
    created_at: datetime

    @model_validator(mode="after")
    def _secondary_follows_primary(self) -> Self:
        if self.color_secondary is not None:
            if self.color_primary is None:
                raise ValueError("color_secondary is set but color_primary is None")
            if self.color_secondary == self.color_primary:
                raise ValueError("color_secondary repeats color_primary")
        return self
