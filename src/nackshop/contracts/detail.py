"""The product detail: everything the product detail view shows for one store product
(`GET /api/products/{catalog}/{product_id}`, F54: the view that opens from every product the
shopper sees, and the one place that names where a product comes from).

Built in code from the product record and its color row (`nackshop.api.detail.build_detail`),
never by a model. It is the record as a shopper reads it: the source fields cleaned for reading,
with the listing apparatus of the source store left out (its URLs, its own product codes and sales
ranks, its shipping notes), so the view never presents the store as Amazon (F1, F41). The one URL
it carries is the product photo's, `main_image_url`.
"""

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from nackshop.contracts.colors import Color
from nackshop.contracts.products import LISTED_YEAR, PRODUCT_ID_PATTERN, Catalog


class SpecRow(BaseModel):
    """One line of a product's details, as a label and its value ("Item weight", "8.6 ounces")."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1)
    value: str = Field(min_length=1)


class ProductDetail(BaseModel):
    """One store product for the detail view. `catalog` and `listed_year` are its source, which
    the view names ("2020 catalog", "2023 range"); `about` is the listing's bullets, `description`
    its paragraphs and `specs` its details, each possibly empty. `age` is the recommended age in
    words ("3 to 8 years"); colors are a model's judgment from the photo (F6), labelled so."""

    model_config = ConfigDict(extra="forbid")

    product_id: str = Field(pattern=PRODUCT_ID_PATTERN)
    catalog: Catalog
    listed_year: int
    title: str = Field(min_length=1)
    price_low: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    price_high: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    main_image_url: str | None = None
    rating: float | None = Field(default=None, ge=0, le=5)
    rating_count: int | None = Field(default=None, ge=0)
    brand: str | None = None
    category_path: list[str] = Field(default_factory=list)
    age: str | None = None
    about: list[str] = Field(default_factory=list)
    description: list[str] = Field(default_factory=list)
    specs: list[SpecRow] = Field(default_factory=list)
    color_primary: Color | None = None
    color_secondary: Color | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        year = LISTED_YEAR[self.catalog]
        if self.listed_year != year:
            raise ValueError(f"a {self.catalog} product's listed_year is {year}")
        if (self.price_low is None) != (self.price_high is None):
            raise ValueError("price_low and price_high are both set or both None")
        if self.price_low is not None and self.price_high is not None:
            if self.price_low > self.price_high:
                raise ValueError("price_low is above price_high")
        if self.color_secondary is not None and self.color_primary is None:
            raise ValueError("color_secondary is set but color_primary is None")
        return self
