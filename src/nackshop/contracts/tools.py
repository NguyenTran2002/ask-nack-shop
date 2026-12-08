"""The main agent's tool inputs and outputs (ARCHITECTURE.md 7.1 and 7.2), and `tool_schema`,
which turns an input model into the `parameters` schema of an OpenAI-format tool.

`price_stats` takes `nackshop.contracts.pricing.PriceStatsRequest` as its input. The model never
sends photo bytes: `SearchToolInput.use_shopper_photo` asks the runtime to attach the shopper's
photo to the `SearchRequest` it builds.
"""

from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from nackshop.contracts.cart import MAX_LINE_QUANTITY
from nackshop.contracts.products import PRODUCT_ID_PATTERN
from nackshop.contracts.retrieval import FacetField, SearchFilters, Sort

CalculateOp = Literal[
    "sum",
    "difference",
    "product",
    "ratio",
    "percent_of",
    "percent_change",
    "discount",
    "min",
    "max",
    "mean",
    "median",
]


class SearchToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str | None = None
    use_shopper_photo: bool = False
    filters: SearchFilters
    sort: Sort = "relevance"
    k: int = Field(default=8, ge=1, le=50)

    @model_validator(mode="after")
    def _text_or_photo(self) -> Self:
        if not (self.text and self.text.strip()) and not self.use_shopper_photo:
            raise ValueError("a search needs text or the shopper's photo")
        return self


class FacetsToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: FacetField
    filters: SearchFilters
    text: str | None = None


class GetProductsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[Annotated[str, Field(pattern=PRODUCT_ID_PATTERN)]] = Field(
        min_length=1, max_length=10
    )


class CalculateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: CalculateOp
    values: list[Annotated[float, Field(allow_inf_nan=False)]] = Field(min_length=1)


class CalculateOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: CalculateOp
    values: list[float]
    result: float


class ConvertUnitsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: float = Field(allow_inf_nan=False)
    from_unit: str = Field(min_length=1)
    to_unit: str = Field(min_length=1)


class ConvertUnitsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: float
    from_unit: str
    to_unit: str
    result: float


class AskPartnersInput(BaseModel):
    """`ask_partners` (partners on only): what to look for at partner merchants."""

    model_config = ConfigDict(extra="forbid")

    request: str = Field(min_length=1)


class SuggestPartners(BaseModel):
    """The structured signal the agent emits (partners off) to suggest the partner button."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1)


class CartAddInput(BaseModel):
    """`cart_add`: put a product in the shopper's cart (quantities add up)."""

    model_config = ConfigDict(extra="forbid")

    product_id: str = Field(min_length=1, max_length=200)
    quantity: int = Field(default=1, ge=1, le=MAX_LINE_QUANTITY)


class CartRemoveInput(BaseModel):
    """`cart_remove`: take some or all of a product out of the cart."""

    model_config = ConfigDict(extra="forbid")

    product_id: str = Field(min_length=1, max_length=200)
    quantity: int | None = Field(default=None, ge=1, le=MAX_LINE_QUANTITY)


class CartViewInput(BaseModel):
    """`cart_view`: read the cart. No arguments."""

    model_config = ConfigDict(extra="forbid")


def tool_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The JSON schema for an OpenAI-format tool's `parameters`: an object schema with every
    nested model inlined (no `$ref` or `$defs`, which some providers reject), no `title`
    keywords, and no top-level `description` (the tool's own description is the caller's).
    Field descriptions, enums, bounds and defaults are kept."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})
    schema.pop("description", None)
    return _inline(schema, defs, ())


def _inline(node: Any, defs: dict[str, Any], seen: tuple[str, ...]) -> Any:
    if isinstance(node, list):
        return [_inline(item, defs, seen) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        name = node["$ref"].removeprefix("#/$defs/")
        if name in seen:
            raise ValueError(f"tool_schema cannot inline the recursive model {name!r}")
        siblings = {key: value for key, value in node.items() if key != "$ref"}
        return _inline(defs[name] | siblings, defs, (*seen, name))
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key == "title":
            continue
        if key == "properties":  # keys here are field names, kept even if one is "title"
            out[key] = {name: _inline(sub, defs, seen) for name, sub in value.items()}
        else:
            out[key] = _inline(value, defs, seen)
    return out
