"""The retrieval layer: search requests, hits, facets, index stats, and the two protocols
(`Embedder`, `Retriever`) the Retrieval seat implements (ARCHITECTURE.md Section 5).

`SearchFilters` is also part of the model's tool inputs (`nackshop.contracts.tools`), so its
schema is what the model sees.
"""

from typing import Literal, Protocol, Self, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator

from nackshop.contracts.colors import Color
from nackshop.contracts.products import (
    LISTED_YEAR,
    PRODUCT_ID_PATTERN,
    Age,
    Catalog,
    Price,
    ProductRecord,
)

Sort = Literal["relevance", "price_asc", "price_desc", "rating"]
FacetField = Literal["category", "color", "brand", "price_band"]


class SearchFilters(BaseModel):
    """Filters for a product search."""

    model_config = ConfigDict(extra="forbid")

    # A plain default (pydantic copies it per instance), so the model sees it in the tool schema.
    catalogs: list[Catalog] = Field(default=["project-2020"], min_length=1)
    category_prefix: list[str] | None = None  # a category path, top level first
    price_min: float | None = Field(default=None, ge=0, allow_inf_nan=False)  # US dollars
    price_max: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    colors: list[Color] = Field(default_factory=list)
    age_months: int | None = Field(default=None, ge=0)
    min_rating: float | None = Field(default=None, ge=0, le=5)

    @model_validator(mode="after")
    def _price_bounds_in_order(self) -> Self:
        if (
            self.price_min is not None
            and self.price_max is not None
            and self.price_min > self.price_max
        ):
            raise ValueError(f"price_min ({self.price_min}) is above price_max ({self.price_max})")
        return self


class SearchRequest(BaseModel):
    """A search by text, by photo bytes, or both. The photo is the shopper's, attached by the
    runtime (`nackshop.contracts.tools.SearchToolInput.use_shopper_photo`); the model never
    sends bytes."""

    model_config = ConfigDict(extra="forbid")

    text: str | None = None
    image: bytes | None = Field(default=None, repr=False)  # a logged repr never shows the photo
    filters: SearchFilters = Field(default_factory=SearchFilters)
    sort: Sort = "relevance"
    k: int = Field(default=8, ge=1, le=50)

    @model_validator(mode="after")
    def _text_or_image(self) -> Self:
        if not (self.text and self.text.strip()) and not self.image:
            raise ValueError("a search needs text or an image")
        return self


class Hit(BaseModel):
    """One search result: the fields an answer or a product card needs, copied from the product
    record and its color row."""

    model_config = ConfigDict(extra="forbid")

    product_id: str = Field(pattern=PRODUCT_ID_PATTERN)
    catalog: Catalog
    score: float  # higher is better; comparable only within one result list
    title: str
    price: Price | None = None
    category_path: list[str] = Field(default_factory=list)
    color_primary: Color | None = None
    color_secondary: Color | None = None
    main_image_url: str | None = None
    rating: float | None = Field(default=None, ge=0, le=5)
    rating_count: int | None = Field(default=None, ge=0)
    # The listing's recommended age; None when it states none. An age filter keeps such products
    # (F23), so the agent can tell the model which hits state no age.
    age: Age | None = None

    @model_validator(mode="after")
    def _price_year_matches_catalog(self) -> Self:
        expected = LISTED_YEAR[self.catalog]
        if self.price is not None and self.price.listed_year != expected:
            raise ValueError(
                f"price.listed_year is {self.price.listed_year}, but {self.catalog} prices "
                f"are {expected} listings"
            )
        return self


class FacetRequest(BaseModel):
    """Counts of one field's values among the products matching `filters` (and `text`)."""

    model_config = ConfigDict(extra="forbid")

    field: FacetField
    filters: SearchFilters = Field(default_factory=SearchFilters)
    text: str | None = None


class FacetCount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str
    count: int = Field(ge=0)


class IndexStats(BaseModel):
    """What one catalog's index build loaded."""

    model_config = ConfigDict(extra="forbid")

    catalog: Catalog
    products: int = Field(ge=0)
    vectors: int = Field(ge=0)
    dim: int = Field(ge=1)
    missing_images: int = Field(ge=0)


@runtime_checkable
class Embedder(Protocol):
    """One embedding space for text and photos (Voyage in production, `FakeEmbedder` in tests).
    Documents and queries embed differently; photos arrive as bytes, never URLs."""

    @property
    def model(self) -> str: ...

    @property
    def dim(self) -> int: ...

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_images(self, images: list[bytes]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


@runtime_checkable
class Retriever(Protocol):
    """The agent's store tools: `search`, `facets` and `get_products`."""

    def search(self, request: SearchRequest) -> list[Hit]: ...

    def facets(self, request: FacetRequest) -> list[FacetCount]: ...

    def get_products(self, ids: list[str]) -> list[ProductRecord]: ...
