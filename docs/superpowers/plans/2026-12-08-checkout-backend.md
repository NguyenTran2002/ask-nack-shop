# Checkout Backend (F31) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Status:** plan, written 2026-12-08, not yet executed. It starts after Task 11 of the agent and API core plan (`docs/superpowers/plans/2026-12-08-agent-api-core.md`). Where the code on `main` and `ARCHITECTURE.md` later differ from it, they win. Checked against the built core on 2026-12-08 (a pre-flight scan); the names below are the real ones.

**Goal:** Give Flow's backend everything the checkout UI needs: product cards on citations, pressed turns (Partners, Checkout), three cart tools over a cart signed into the conversation state, a `cart` event, the checkout turn, and the main agent's short follow-up after a partner run, all held to the same code checks as any answer.

**Architecture:** Code builds a `ProductCard` from every hit, record and partner product a turn sees, and the citation check attaches the card to each `citation` event. The cart is a contract model inside `ConversationState`; the cart tools price each line from a record (`get_products` underneath) or a verified partner report, never from the model, and their results feed the turn's number evidence so the answer can quote the total. A pressed turn is a user message with a `kind`; a pressed last message adds a short turn note at the end of the system prompt. `run_partner_button` runs a capped `run_turn` after the report for the follow-up, on the same meter.

**Tech Stack:** Python 3.12, pydantic 2, FastAPI (native `fastapi.sse`), pytest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-08-flow-ui-design.md` Sections 4, 5.3, 5.4, 5.5 and 7 (binding: every name below comes from Section 7), and `ARCHITECTURE.md` F31 (Sections 2, 7, 8 and 13 for context). Read the core plan too: this plan extends its interfaces.

## Global Constraints

- Names exactly as spec Section 7: `ProductCard` (`product_id`, `source`, `title`, `price_low`, `price_high`, `price_raw`, `listed_year`, `image_url`, `color_primary`, `color_secondary`, `merchant`, `offer_count`, `condition`, `inferred_fields`), `CitationEvent.card`, `CartLine` (`card`, `quantity`, `unit_price`, `label`), `Cart` (`lines`, `subtotal`), `CartEvent` (`type: "cart"`, `cart`), `ChatMessage.kind` (`"text"`, `"partners"`, `"checkout"`), `cart_add(product_id, quantity=1)`, `cart_remove(product_id, quantity=None)`, `cart_view()`. A separate UI plan mirrors them in TypeScript.
- A field with no value is `null` in the JSON (pydantic's default dump), never left out.
- Cart labels exactly `"2020 listing"`, `"2023 listing"`, `"partner, today"`. `quantity` 1 to 10; at most 20 lines.
- **Prices (Principle 3):** a cart line's price comes from its record or from a verified partner report in the state (the lowest new USD offer); the model never states a cart price. One price per line: a price range, no price, or a partner product with no new USD offer is refused with a reason the agent passes on. `subtotal` is computed in code, to the cent, and labelled simulated.
- The model sees a pressed turn as exactly `(The shopper pressed Partners.)` or `(The shopper pressed Checkout.)`.
- Old state tokens without a cart must still verify (the cart is a defaulted field; `v` stays 1). Every state change stays within `max_state_bytes`.
- **Never change `PartnerReport`, `PartnerProduct` or `PartnerOffer`:** signed reports are re-serialized when verified, so a new field would invalidate every outstanding report (and they are the Prices & Partners seat's).
- No order endpoint, no name, address or payment data; Place order is simulated in the browser (ARCHITECTURE 7.4's "no checkout" toward merchants holds). The word "Amazon" appears nowhere in prompts; the store is Flow.
- Write only in `src/nackshop/contracts/`, `src/nackshop/config.py`, `src/nackshop/agent/`, `src/nackshop/api/`, `src/nackshop/testing/services.py` and `tests/`. Never edit `retrieval/`, `pricing/`, `partners/`, `catalogs/` or `enrichment/`.
- Every core-plan test stays green; where a contract change forces a core test to change, the task names it.
- TDD. Run all Python through `uv run`. `make lint test` green after every task. Test what the change can affect, nothing more. Tests make no network or paid calls.
- **Implementers never commit or push.** Every task ends by stopping and reporting to the orchestrator. Never read any `*.env` file; never print, log or commit a key.

## Review Focus

1. **Several cart calls in one step** (a checkout adds three products at once). Expected: they compose in call order, never overwrite each other. Test: Task 3 `test_parallel_cart_calls_in_one_step_compose`.
2. **"Two of those" and repeats:** adding a product already in the cart, or past 10 of one. Expected: quantities add up; past 10 is refused with a reason, the cart unchanged. Test: Task 3 `test_add_merges_quantities_and_refuses_past_ten`.
3. **A product from an earlier turn** (not in this turn's tool results). Expected: `cart_add` still prices it, and the checkout answer may cite it with a card. Tests: Task 3 `test_cart_add_works_for_a_product_from_an_earlier_turn`, Task 5 `test_checkout_turn_adds_the_favoured_product_and_quotes_the_total`.
4. **Old and edited tokens:** a token signed before the cart existed, and a token whose cart was edited. Expected: the first verifies with an empty cart; the second is 400 `bad_state`. Tests: Task 3 `test_a_token_signed_before_the_cart_still_verifies`, `test_an_edited_cart_is_refused`; Task 6 `test_an_old_state_without_a_cart_is_accepted`, `test_a_cart_edited_in_the_state_is_refused`.
5. **A follow-up that fails after a paid partner run.** Expected: the report and the new state still reach the client (no lost click, no second paid search on retry), with a fixed fallback sentence. Test: Task 5 `test_follow_up_failure_still_returns_the_report_and_state`.

---

## Task order and parallelism

All tasks start after core Task 11. Task 1 first. Task 2 needs Task 1. Task 3 needs Task 2 (cart results carry cards). Task 4 touches only `prompts.py` and can run alongside Tasks 2–3 once Task 1 is in. Task 5 needs Tasks 3 and 4, Task 6 needs Task 5, and Task 7 runs with (or right after) core Task 12. Task 5 carries the `/api/partners` half of the admission change (and its core API tests): the follow-up and the pressed-turn question rule break those tests otherwise, and the core admission refuses a pressed (blank) last message, so the suite could not be green between Tasks 5 and 6.

---

### Task 1: Contracts and settings

**Files:**
- Create: `src/nackshop/contracts/cards.py`, `src/nackshop/contracts/cart.py`
- Modify: `src/nackshop/contracts/events.py`, `contracts/chat.py`, `contracts/tools.py`, `src/nackshop/config.py`
- Test: `tests/unit/contracts/test_cards_and_cart.py` (new), `tests/unit/contracts/test_chat.py`, `tests/unit/contracts/test_runtime_contracts.py`, `tests/unit/api/test_sse.py`, `tests/unit/test_config.py`

**Interfaces (Produces). The contract changes, all of them:**
- `cards.py`: `CardSource = Catalog | Literal["partner"]`. `class ProductCard(BaseModel)`, `extra="forbid"`:
  - `product_id: str = Field(min_length=1)`, `source: CardSource`, `title: str`
  - `price_low: float | None = None`, `price_high: float | None = None` (each `gt=0`, `allow_inf_nan=False`), `price_raw: str | None = None`, `listed_year: int | None = None`, `image_url: str | None = None`
  - `color_primary: Color | None = None`, `color_secondary: Color | None = None`
  - `merchant: str | None = None`, `offer_count: int | None = Field(default=None, ge=0)`, `condition: Literal["new", "used", "refurbished", "unknown"] | None = None`, `inferred_fields: list[str] = Field(default_factory=list)`
  - Validators: `price_low` and `price_high` both set or both None, `low <= high`. A catalog card has an ASIN `product_id` (`PRODUCT_ID_PATTERN`), `listed_year == LISTED_YEAR[source]` (priced or not), and no `merchant`, `offer_count`, `condition` or `inferred_fields`. A partner card has `listed_year is None`, `price_raw is None` and `offer_count` set.
- `cart.py`: `CartLabel = Literal["2020 listing", "2023 listing", "partner, today"]`; `CART_LABELS: dict[CardSource, CartLabel]` (`project-2020` → `"2020 listing"`, `extended-2023` → `"2023 listing"`, `partner` → `"partner, today"`); `MAX_CART_LINES = 20`; `MAX_LINE_QUANTITY = 10`.
  - `class CartLine(BaseModel)` (`extra="forbid"`, like `Cart`): `card: ProductCard`, `quantity: int = Field(ge=1, le=MAX_LINE_QUANTITY)`, `unit_price: float = Field(gt=0, allow_inf_nan=False)`, `label: CartLabel`. Validators: `label == CART_LABELS[card.source]`; `unit_price == card.price_low == card.price_high` (so a line's price provably is its card's one price); a partner card has a `merchant`.
  - `cart_subtotal(lines: Sequence[CartLine]) -> float`: Σ `Decimal(str(unit_price)) * quantity`, quantized to cents with `ROUND_HALF_UP`, returned as `float`.
  - `class Cart(BaseModel)` (`extra="forbid"`): `lines: list[CartLine] = Field(default_factory=list, max_length=MAX_CART_LINES)`, `subtotal: float = Field(default=0.0, ge=0, allow_inf_nan=False)`. Validators: one line per `card.product_id`; `subtotal` equals `cart_subtotal(lines)` to the cent. A stored field, not a `computed_field`: with `extra="forbid"`, a computed field would make the signed state fail to parse its own JSON. Classmethod `from_lines(lines: Sequence[CartLine]) -> Cart` fills `subtotal`.
- `events.py`: `class CartEvent(type: Literal["cart"] = "cart", cart: Cart)`, `extra="forbid"`, joins the `Event` union. (`CitationEvent.card` arrives in Task 2, with the code that fills it.)
- `chat.py`: `MessageKind = Literal["text", "partners", "checkout"]`; `ChatMessage.kind: MessageKind = "text"`. A validator: a pressed kind needs `role == "user"` and `content == ""`.
- `tools.py`: `CartAddInput(product_id: str = Field(min_length=1, max_length=200), quantity: int = Field(default=1, ge=1, le=MAX_LINE_QUANTITY))`; `CartRemoveInput(product_id: str = Field(min_length=1, max_length=200), quantity: int | None = Field(default=None, ge=1, le=MAX_LINE_QUANTITY))`; `CartViewInput()` with no fields. All `extra="forbid"`.
- `config.Settings`: `followup_max_steps: int = Field(default=6, ge=1)` (new; the partner follow-up's step cap; `ge=1` as `max_steps`, since a cap of 0 makes `run_turn` raise "the turn ended without an answer"); `color_tables: list[Path] = [Path("manifests/colors-project-2020.jsonl"), Path("manifests/colors-extended-2023.jsonl")]` (new; read by Task 2).

Wire shapes, for the UI plan (`model_dump_json()`):

```text
CitationEvent  {"type":"citation","product_id","catalog","card":ProductCard}          (card: Task 2)
CartEvent      {"type":"cart","cart":{"lines":[{"card":ProductCard,"quantity","unit_price","label"}],"subtotal"}}
ChatMessage    {"role","content","citations":[...],"kind":"text"|"partners"|"checkout"}
```

- [ ] **Step 1: Write the failing tests**

```python
# tests/unit/contracts/test_cards_and_cart.py
CARD = ProductCard(product_id="B01MYTOKV8", source="project-2020", title="Triple Eight helmet",
                   price_low=33.81, price_high=33.81, price_raw="$33.81", listed_year=2020)
CARD_B = CARD.model_copy(update={"product_id": "B00M553N6G", "price_low": 38.13, "price_high": 38.13})
PARTNER = ProductCard(product_id="fx-p1", source="partner", title="Sweatsaver, Black",
                      price_low=42.0, price_high=42.0, merchant="Skate Supply Co",
                      offer_count=2, condition="new")

def test_product_card_rules():
    ProductCard(product_id="B07SPV6B1F", source="project-2020", title="t", listed_year=2020)
    for bad in [dict(listed_year=2023), dict(merchant="X"), dict(price_high=None),
                dict(price_low=40.0), dict(product_id="fx-p1")]:
        with pytest.raises(ValidationError):
            ProductCard(**(CARD.model_dump() | bad))
    for bad in [dict(listed_year=2020), dict(offer_count=None), dict(price_raw="$42")]:
        with pytest.raises(ValidationError):
            ProductCard(**(PARTNER.model_dump() | bad))

def test_cart_line_takes_its_price_and_label_from_the_card():
    CartLine(card=CARD, quantity=2, unit_price=33.81, label="2020 listing")
    CartLine(card=PARTNER, quantity=1, unit_price=42.0, label="partner, today")
    for bad in [dict(unit_price=34.0), dict(label="2023 listing"), dict(quantity=0), dict(quantity=11)]:
        with pytest.raises(ValidationError):
            CartLine(**({"card": CARD, "quantity": 1, "unit_price": 33.81, "label": "2020 listing"} | bad))
    ranged = CARD.model_copy(update={"price_high": 49.99})
    with pytest.raises(ValidationError):
        CartLine(card=ranged, quantity=1, unit_price=33.81, label="2020 listing")

def test_cart_subtotal_is_computed_to_the_cent():
    cart = Cart.from_lines([line(CARD, 2), line(CARD_B, 1)])   # line(card, q): unit_price=card.price_low
    assert cart.subtotal == 105.75
    dime = CARD.model_copy(update={"price_low": 0.1, "price_high": 0.1})
    assert Cart.from_lines([line(dime, 3)]).subtotal == 0.3
    with pytest.raises(ValidationError):
        Cart(lines=cart.lines, subtotal=105.76)

def test_cart_limits_and_one_line_per_product(): ...   # 21 distinct lines -> error; CARD twice -> error
def test_empty_cart_and_json_round_trip():
    assert Cart() == Cart(lines=[], subtotal=0.0)
    cart = Cart.from_lines([line(CARD, 1), line(PARTNER, 1)])
    assert Cart.model_validate_json(cart.model_dump_json()) == cart

def test_cart_tool_inputs():
    assert CartAddInput(product_id="B01MYTOKV8").quantity == 1
    assert CartRemoveInput(product_id="B01MYTOKV8").quantity is None
    for bad in [lambda: CartAddInput(product_id="x", quantity=0), lambda: CartAddInput(product_id="x", quantity=11),
                lambda: CartViewInput(product_id="x")]:
        with pytest.raises(ValidationError):
            bad()
    assert tool_schema(CartViewInput)["properties"] == {}

# tests/unit/contracts/test_chat.py
def test_pressed_turns_are_empty_user_messages():
    assert ChatMessage(role="user", content="q").kind == "text"
    ChatMessage(role="user", content="", kind="checkout")
    for bad in [dict(role="assistant", content="", kind="partners"),
                dict(role="user", content="go", kind="checkout"), dict(role="user", content="", kind="buy")]:
        with pytest.raises(ValidationError):
            ChatMessage(**bad)

# tests/unit/contracts/test_runtime_contracts.py: add CartEvent(cart=Cart()) to EVENTS and "cart" to
# the covered set. tests/unit/api/test_sse.py: add a CartEvent to the local list in
# test_sse_round_trips_every_event_type.
# tests/unit/test_config.py
def test_checkout_defaults():
    s = Settings()
    assert s.followup_max_steps == 6
    assert s.color_tables == [Path("manifests/colors-project-2020.jsonl"),
                              Path("manifests/colors-extended-2023.jsonl")]
```

- [ ] **Step 2: Run to verify they fail.** `uv run pytest tests/unit/contracts tests/unit/api/test_sse.py tests/unit/test_config.py -q`. Expected: FAIL (missing modules, `CartEvent`, `kind`, settings).
- [ ] **Step 3: Implement** the changes listed above. No behaviour beyond fields, validators, `cart_subtotal` and `from_lines`.
- [ ] **Step 4: Verify.** `make lint test`. Expected: green.
- [ ] **Step 5: Stop and report to the orchestrator** (files changed, test output, anything decided).

---

### Task 2: Product cards on citations

**Files:**
- Create: `src/nackshop/agent/cards.py`
- Modify: `contracts/events.py` (`CitationEvent.card`), `agent/services.py` (field and `build_services`), `agent/tools.py`, `agent/evidence.py`, `agent/checks.py`, `agent/loop.py`, `src/nackshop/testing/services.py`
- Test: `tests/unit/agent/test_cards.py` (new); `tests/unit/agent/test_checks.py`, `test_evidence.py`, `test_services.py`; `tests/acceptance/agent/test_tools.py`, `test_turn.py`; `tests/unit/contracts/test_runtime_contracts.py`, `tests/unit/api/test_sse.py`

**Interfaces:**
- Consumes: `ProductCard` (Task 1); `Hit`, `ProductRecord`, `ColorRecord`, `PartnerProduct`, `PartnerOffer`; core Task 6's `ToolOutcome`, `_ok`, `TurnEvidence`, `Services`, `make_kit`; core Task 5's `finalize`.
- Produces:
  - `cards.py`:
    - `card_from_hit(hit: Hit) -> ProductCard` (price, `main_image_url`, colors from the hit).
    - `card_from_record(record: ProductRecord, color: ColorRecord | None) -> ProductCard`.
    - `lowest_new_usd_offer(product: PartnerProduct) -> PartnerOffer | None`: the cheapest offer with `condition == "new"` and `currency == "USD"`; ties go to the first in offer order.
    - `card_from_partner(product: PartnerProduct) -> ProductCard`: `price_low = price_high`, `merchant`, `condition` and `inferred_fields` from that offer; `offer_count = len(product.offers)`; `image_url = product.image_url`. With no such offer, the card has no price, merchant or condition (never a used or foreign-currency price).
    - `class ColorTable` (the colors a `get_products` record lacks): `from_records(records: Iterable[ColorRecord]) -> ColorTable`; `from_files(paths: Sequence[Path]) -> ColorTable`, which reads nothing until the first `get`, then loads every existing file once under a lock (a missing file logs a warning), keeping each row as its raw JSON line keyed by `product_id`; `get(product_id: str) -> ColorRecord | None` parses on demand. Both manifests together are about 15 MB, so a raw-line dict is cheap where 85,000 parsed models would not be.
  - `services.py`: `Services.colors: ColorTable | None = None`. `build_services` sets `ColorTable.from_files(settings.color_tables)` when any of those paths exists, else None with a warning (the Docker image must carry `manifests/`; note it for the deploy).
  - `testing/services.py`: `make_kit` passes `colors=ColorTable.from_records(fixture_colors())`.
  - `tools.py`: `ToolOutcome.cards: dict[str, ProductCard] = field(default_factory=dict)` (last field, so existing constructions still work); `_ok(..., cards=None)`. `search` fills `card_from_hit` per hit; `get_products` fills `card_from_record(record, services.colors.get(record.id) if services.colors else None)`; `_ask_partners` (which builds its `ToolOutcome` directly, not through `_ok`) fills `card_from_partner` per record. Invariant: `set(outcome.cards) == set(outcome.citable)`.
  - `evidence.py`: `TurnEvidence.cards: dict[str, ProductCard]`, seeded with `card_from_partner` for every record of the state's reports (later reports win), updated by `add` alongside `citable`.
  - `events.py`: `CitationEvent.card: ProductCard` (required). A validator: `card.product_id == product_id` and `card.source == catalog`.
  - `checks.py`: `finalize(draft, result, citable, *, partners_on: bool, cards: Mapping[str, ProductCard]) -> FinalAnswer`. A cited ID is kept only when it is in `citable` and has a card (`CitationEvent(product_id, catalog=citable[id], card=cards[id])`); a citable ID without a card goes to `dropped` with a logged warning (the invariant makes it unreachable).
  - `loop.py`: `run_turn` passes `cards=evidence.cards`.
- Core tests this task changes: every `finalize(...)` call in `tests/unit/agent/test_checks.py` gains `cards=` (`{}` where `citable` is `{}`), and the `CitationEvent` it compares against gains its card; the `CitationEvent` in `test_runtime_contracts.py` EVENTS and in `test_sse.py`'s local list gains a card.

- [ ] **Step 1: Write the failing tests**

```python
# tests/unit/agent/test_cards.py (record(id) from fixture_records, hits from fixture_retriever(),
# colors = {c.product_id: c for c in fixture_colors()}, partner(id) from fixture_partner_products())
def test_card_from_hit_copies_price_photo_and_colors():
    hit = next(h for h in fixture_retriever().search(SearchRequest(text="helmet")) if h.product_id == "B01MYTOKV8")
    card = card_from_hit(hit)
    assert (card.source, card.price_low, card.price_high, card.listed_year) == ("project-2020", 33.81, 33.81, 2020)
    assert card.image_url == hit.main_image_url and card.color_primary == hit.color_primary
    assert card.merchant is None and card.inferred_fields == []

def test_card_from_record_keeps_ranges_and_missing_prices():
    ranged = card_from_record(record("B07944PNH6"), None)
    assert (ranged.price_low, ranged.price_high, ranged.price_raw) == (29.44, 49.99, "$29.44 - $49.99")
    bare = card_from_record(record("B07SPV6B1F"), None)
    assert bare.price_low is None and bare.price_raw is None and bare.listed_year == 2020
    mothman = card_from_record(record("B09X9XW42H"), colors["B09X9XW42H"])
    assert mothman.listed_year == 2023 and mothman.color_primary == colors["B09X9XW42H"].color_primary

def test_card_from_partner_takes_the_lowest_new_usd_offer():
    card = card_from_partner(partner("fx-p1"))        # new 42.00 Skate Supply Co, used 24.50
    assert (card.price_low, card.merchant, card.condition, card.offer_count) == (42.0, "Skate Supply Co", "new", 2)
    assert card.listed_year is None and card.source == "partner"
    assert card_from_partner(partner("fx-p7")).price_low == 59.99   # refurbished 41.00 ignored

def test_partner_card_without_a_new_usd_offer_has_no_price():
    # offers: used 24.50 USD, new 30.00 EUR -> price_low None, merchant None, condition None, offer_count 2

def test_color_table_from_records_and_files(tmp_path): ...
    # two jsonl files and one missing path; get(known) -> ColorRecord, get(unknown) -> None;
    # from_files reads nothing until the first get (monkeypatch Path.open or check a counter)

# tests/unit/agent/test_checks.py
def test_finalize_puts_the_card_on_each_citation():
    final = finalize(draft, result, {"B01MYTOKV8": "project-2020"}, partners_on=False, cards={"B01MYTOKV8": CARD})
    assert final.citations == [CitationEvent(product_id="B01MYTOKV8", catalog="project-2020", card=CARD)]
def test_a_citable_id_without_a_card_is_dropped(): ...   # cards={} -> citations [], dropped ["B01MYTOKV8"]

# tests/unit/contracts/test_runtime_contracts.py
def test_citation_card_must_match_the_citation(): ...   # other product_id, or catalog "extended-2023" -> error

# tests/unit/agent/test_evidence.py
def test_every_citable_id_has_a_card():
    ev = TurnEvidence(shopper_texts=[], partner_reports=[report()])   # the file's report(): fx-p1, fx-p2
    assert set(ev.cards) == set(ev.citable) == {"fx-p1", "fx-p2"}
    # then add a search outcome with cards -> still equal sets

# tests/acceptance/agent/test_tools.py
def test_outcomes_carry_a_card_for_every_citable_id(): ...   # search, get_products, ask_partners
def test_get_products_cards_take_colors_from_the_color_table(): ...   # card.color_primary == fixture color

# tests/acceptance/agent/test_turn.py: extend test_search_then_cited_answer_with_a_listed_price
    citation = next(e for e in events if e.type == "citation")
    assert citation.card.title.startswith("Triple Eight") and citation.card.price_low == 33.81
    assert citation.card.listed_year == 2020
# and test_ask_partners_adds_a_signed_report_to_the_state: the fx-p1 citation's card has
# merchant "Skate Supply Co", price_low 42.0, listed_year None

# tests/unit/agent/test_services.py
def test_build_services_wires_the_color_tables(tmp_path): ...
    # color_tables=[a file with one row] -> services.colors.get(id) works; only missing paths -> None
```

- [ ] **Step 2: Run to verify they fail.** `uv run pytest tests/unit/agent tests/unit/contracts tests/unit/api/test_sse.py tests/acceptance/agent -q`.
- [ ] **Step 3: Implement** to the interfaces above, then update the core tests named above.
- [ ] **Step 4: Verify.** `make lint test`. Expected: green.
- [ ] **Step 5: Stop and report to the orchestrator.**

---

### Task 3: The signed cart and the cart tools

**Files:**
- Create: `src/nackshop/agent/cart.py`
- Modify: `agent/state.py`, `agent/tools.py`, `agent/loop.py`
- Test: `tests/unit/agent/test_state.py`, `tests/unit/agent/test_cart.py` (new), `tests/acceptance/agent/test_cart_tools.py` (new), `tests/acceptance/agent/test_tools.py`, `tests/acceptance/agent/test_turn.py`

**Interfaces:**
- Consumes: Task 1 (`Cart`, `CartLine`, `CART_LABELS`, the limits, the cart tool inputs, `CartEvent`); Task 2 (`card_from_record`, `card_from_partner`, `ColorTable`, `ToolOutcome.cards`); core `TurnContext`, `run_tool_calls`, `_prepare`, `_run_jobs`, `_Job`, `_guarded`, `error_outcome(message, *, refused=None)`, `_ok`, `_STATIC_LABELS`, loop `_tool_step`, `StateSigner`.
- Produces:
  - `state.py`: `ConversationState.cart: Cart = Field(default_factory=Cart)`; `with_cart(self, cart: Cart) -> ConversationState` (through `_updated`); `StateSigner.fits(self, state: ConversationState, *, max_bytes: int) -> bool` (the signed token's UTF-8 length is at most `max_bytes`).
  - `cart.py` (pure apart from `resolve_card`'s one lookup):
    - `class CartRefusal(ValueError)`: its message is written for the model to pass on and holds no figures (a figure in an error result is not evidence, so the model quoting it would be masked).
    - Messages (draft wording, reviewed with Task 4's prompts): `UNKNOWN_PRODUCT = "No product with this ID is in our catalogs or in this conversation's partner reports. Use an ID from a tool result or an earlier answer's sources."`; `NO_PRICE = "This listing has no price, so it can't go in the cart."`; `PRICE_RANGE = "This listing has a price range rather than one price (its variants cost different amounts), so it can't go in the cart."`; `NO_NEW_USD_OFFER = "No partner merchant offers this product new and in US dollars, so it can't go in the cart."`; `LINE_FULL = "At most 10 of one product fit in the cart."`; `CART_FULL = "The cart holds at most 20 different products."`; `NOT_IN_CART = "That product isn't in the cart. Call cart_view to see what is."`; `STATE_FULL = "The cart can't grow any further in this conversation."`; `CART_AFTER_PARTNERS = "Change the cart in a later step, after this step's partner search has returned."` (`LINE_FULL` and `CART_FULL` build their numbers from the constants; bare integers are not checked).
    - `CART_NOTE: str` (draft): "This is the shopper's simulated cart, shown beside the conversation. Each unit price is the product's listed price (with its listing year) or, for a partner product, its lowest new offer today. The subtotal is computed by the store and mixes listing years and merchants: call it the simulated total. Nothing is ordered until the shopper clicks Place order, and that is simulated too: no payment, nothing sent to any merchant."
    - `resolve_card(product_id: str, *, state: ConversationState, retriever: Retriever, colors: ColorTable | None) -> ProductCard`: an ID found in the state's partner reports (searching the latest report first) gives `card_from_partner`; otherwise an ID matching `PRODUCT_ID_PATTERN` is read with `retriever.get_products([product_id])` and gives `card_from_record` (colors from `colors`); anything else, or an ASIN no catalog has, raises `CartRefusal(UNKNOWN_PRODUCT)`. `state` is the turn's `ctx.state`, already verified, so reports added by this turn's `ask_partners` count.
    - `line_for(card: ProductCard, quantity: int) -> CartLine`: `NO_NEW_USD_OFFER` for an unpriced partner card, `NO_PRICE` for an unpriced catalog card, `PRICE_RANGE` when `price_low != price_high`; else the line at `card.price_low` with `CART_LABELS[card.source]`.
    - `add_to_cart(cart: Cart, card: ProductCard, quantity: int) -> Cart`: a product already in the cart gets `quantity` more (`LINE_FULL` past 10); a new one is appended (`CART_FULL` past 20 lines). Built with `Cart.from_lines`.
    - `remove_from_cart(cart: Cart, product_id: str, quantity: int | None) -> Cart`: None, or at least the line's quantity, removes the line; else the quantity drops. `NOT_IN_CART` otherwise.
    - `render_cart(cart: Cart) -> dict`: `{"lines": [{"product_id", "title", "quantity", "unit_price", "line_total", "label", "merchant"}], "subtotal", "note": CART_NOTE}`; `line_total` is `unit_price × quantity` to the cent (Decimal, half up); `merchant` is null on catalog lines.
  - `tools.py`:
    - `TOOL_NAMES` gains `"cart_add", "cart_remove", "cart_view"`; `_INPUTS` maps them to the Task 1 inputs; `tool_specs` offers them in both modes.
    - Descriptions (draft, model-facing; reviewed with Task 4): `CART_ADD_DESCRIPTION` ("Put a product in the shopper's simulated cart, or add more of one already there. Give product_id (a catalog product ID, or a partner_id from a partner report in this conversation) and quantity (1 to 10, default 1; added to what is already in the cart, at most 10 of one product). The store sets the price: a catalog product's listed price, or a partner product's lowest new offer in US dollars today. Never state a cart price yourself. A listing with a price range or no price, and a partner product with no new US-dollar offer, are refused with a reason to pass on. Returns {added, cart}: cart has lines ({product_id, title, quantity, unit_price, line_total, label, merchant}), subtotal and note."); `CART_REMOVE_DESCRIPTION` ("Take a product out of the shopper's simulated cart. Give product_id, and quantity to take out only some (leave it out to remove the whole line). Returns {removed, cart}."); `CART_VIEW_DESCRIPTION` ("Show the shopper's simulated cart: lines, subtotal and note. Takes no arguments.").
    - Step labels (in `_STATIC_LABELS`): `"Adding to your cart"`, `"Removing from your cart"`, `"Checking your cart"`.
    - `ToolOutcome.cart: Cart | None = None`: the cart after this call changed it; None for `cart_view` and errors.
    - Running cart calls, in two phases inside `run_tool_calls`:
      1. Verdicts as for any call: `_prepare` (today `-> ToolOutcome | _Job`) also returns `_CartCall(name: str, inp: CartAddInput | CartRemoveInput | CartViewInput)` for a cart tool with valid arguments (`@dataclass(frozen=True)`). In `run_tool_calls`, a `cart_add` one also becomes a normal `_Job` (with `tool_timeout_s`) that runs `resolve_card` and returns an interim outcome holding the card in `cards`; `_guarded` gains `except CartRefusal as error: return error_outcome(str(error), refused="cart")` beside `ArithmeticInputError` (otherwise any exception becomes "cart_add failed" and the reason is lost). `cart_remove` and `cart_view` need no job. After all verdicts, if any job of the step is `ask_partners`, every cart call (its `cart_add` job dropped before `_run_jobs`) becomes `error_outcome(CART_AFTER_PARTNERS, refused="cart_after_partners")`, so a same-step report can never push a cart change past the size limit.
      2. After `_run_jobs`, `_apply_cart_calls(cart_calls: dict[int, _CartCall], outcomes: dict[int, ToolOutcome], ctx: TurnContext) -> None` walks the cart calls in call order with a running cart that starts at `ctx.state.cart`, replacing each one's entry in `outcomes` (a `cart_add` whose interim outcome is an error, a timeout included, keeps it). Each call applies `line_for` and `add_to_cart`, or `remove_from_cart`, or only reads. Then `ctx.services.signer.fits(ctx.state.with_cart(new), max_bytes=settings.max_state_bytes)` or `STATE_FULL` (`refused="state_full"`). A `CartRefusal` becomes `error_outcome(message, refused="cart")`. The running cart moves only on success, so parallel cart calls compose.
    - A successful cart outcome: content `{"added": {"product_id", "title", "quantity"}, "cart": render_cart(cart)}` (`"removed": {"product_id", "title", "quantity_removed", "quantity_left"}` for `cart_remove`; only `"cart"` for `cart_view`); `citable` and `cards` hold every product in the resulting cart (the cart is verified state, like partner reports), so the answer may cite what it added; `product_ids` lists the cart's products; summaries such as `Added "<title, 60 chars>"; cart total $33.81`, `The cart is empty`.
  - `loop.py` (`_tool_step`, in its per-outcome loop beside the partner-report branch): for an outcome with a `cart`, right after that call's `ToolResultEvent`, set `ctx.state = ctx.state.with_cart(outcome.cart)`, append a `{"type": "cart", "product_ids": [...], "subtotal": x}` trace record (plain JSON values only: the API's `redact_obj` fails closed on anything else, and the whole trace is then skipped) and yield `CartEvent(cart=outcome.cart)`. The final `StateEvent` then carries the cart.
- Core test this task changes: `test_tool_specs_follow_the_partner_mode` (both sets gain the three cart tools).

- [ ] **Step 1: Write the failing tests**

```python
# tests/unit/agent/test_state.py
def test_a_token_signed_before_the_cart_still_verifies(signer):
    body = ConversationState().model_dump(mode="json", exclude={"cart"})
    assert signer.verify_state(sign_by_hand(SECRET, json.dumps(body)), max_bytes=MAX).cart == Cart()
def test_cart_round_trips_in_the_token(signer): ...   # with_cart(two lines) -> sign -> verify -> equal
def test_an_edited_cart_is_refused(signer):
    # take a token with a cart, change unit_price inside the decoded payload, re-encode the payload
    # with the old signature -> StateError
def test_fits(signer): ...   # True at max_bytes=10**6, False at max_bytes=100

# tests/unit/agent/test_cart.py (cards from Task 2's builders over fixture records and partners)
def test_lines_take_one_price_and_the_right_label():
    assert line_for(card("B01MYTOKV8"), 1).unit_price == 33.81
    assert line_for(card("B09X9XW42H"), 1).label == "2023 listing"
    p1 = line_for(card_from_partner(partner("fx-p1")), 1)
    assert (p1.unit_price, p1.label, p1.card.merchant) == (42.0, "partner, today", "Skate Supply Co")
@pytest.mark.parametrize(("subject", "reason"), [
    (card("B07944PNH6"), PRICE_RANGE), (card("B07SPV6B1F"), NO_PRICE),
    (card_from_partner(used_only_partner()), NO_NEW_USD_OFFER)])
def test_lines_without_one_price_are_refused(subject, reason):
    with pytest.raises(CartRefusal, match=re.escape(reason)):
        line_for(subject, 1)
def test_add_merges_quantities_and_refuses_past_ten():
    cart = add_to_cart(add_to_cart(Cart(), card("B01MYTOKV8"), 4), card("B01MYTOKV8"), 6)
    assert len(cart.lines) == 1 and cart.lines[0].quantity == 10 and cart.subtotal == 338.1
    with pytest.raises(CartRefusal, match="10"):
        add_to_cart(cart, card("B01MYTOKV8"), 1)
def test_a_21st_product_is_refused(): ...
def test_remove_drops_or_decrements_and_refuses_strangers(): ...   # None -> gone; 1 of 3 -> 2; unknown -> NOT_IN_CART
def test_resolve_card_reads_reports_then_catalogs():
    # state with a report holding fx-p1 -> partner card; "B01MYTOKV8" -> catalog card with the color
    # table's color; "B000000000" (an ASIN no fixture has) and "nope" -> CartRefusal(UNKNOWN_PRODUCT)
def test_resolve_card_uses_the_latest_report(): ...   # fx-p1 at 42.00 then at 40.00 -> 40.0
def test_render_cart_has_line_totals_subtotal_and_note(): ...   # 2 x 33.81 -> line_total 67.62

# tests/acceptance/agent/test_cart_tools.py (ctx(kit, state=...), call(...), evidence() as in test_tools.py)
def test_cart_add_prices_from_the_record_and_returns_the_cart():
    [out] = run_tool_calls([call("cart_add", product_id="B01MYTOKV8")], ctx(kit), evidence(), 0)
    body = json.loads(out.content)
    assert body["cart"]["subtotal"] == 33.81 and out.cart.lines[0].label == "2020 listing"
    assert out.citable == {"B01MYTOKV8": "project-2020"} and set(out.cards) == {"B01MYTOKV8"}
def test_cart_add_works_for_a_product_from_an_earlier_turn(): ...
    # empty evidence, no search this turn -> priced at 33.81 (get_products underneath)
def test_parallel_cart_calls_in_one_step_compose():
    outs = run_tool_calls([call("cart_add", product_id="B01MYTOKV8"),
                           call("cart_add", product_id="B00M553N6G")], ctx(kit), evidence(), 0)
    assert outs[1].cart.subtotal == 71.94 and len(outs[1].cart.lines) == 2
def test_cart_add_a_partner_product_from_a_signed_report(): ...   # 42.0, merchant on the card
def test_refusals_come_back_with_their_reasons(): ...
    # B07944PNH6, "nope", a used-only partner -> is_error, the reason in content, out.cart None
def test_quantity_out_of_range_is_an_argument_error(): ...   # quantity 0 and 11
def test_cart_calls_beside_ask_partners_are_refused(): ...   # refused == "cart_after_partners"
def test_a_cart_that_would_overflow_the_state_is_refused(): ...
    # max_state_bytes just above the empty state's token -> refused == "state_full"
def test_cart_remove_and_cart_view(): ...   # state holding a cart; view -> out.cart None, body has lines

# tests/acceptance/agent/test_turn.py
def test_cart_add_emits_a_cart_event_and_signs_the_cart():
    kit = make_kit([ScriptedReply(tool_calls=[("cart_add", {"product_id": "B01MYTOKV8"})]),
                    ScriptedReply(content="Added the helmet. Your simulated total is $33.81."
                                          "<sources>B01MYTOKV8</sources>")])
    events = run(kit)
    assert types(events) == ["step", "tool_call", "tool_result", "cart", "text", "citation", "state", "done"]
    assert UNVERIFIED_MARK not in text_of(events) and len(kit.llm.requests) == 2
    state = kit.services.signer.verify_state(events[-2].state, max_bytes=10**6)
    assert state.cart.subtotal == 33.81
def test_a_quoted_total_of_parallel_adds_needs_no_repair(): ...   # two adds, "$71.94" -> 2 requests
def test_the_cart_carries_across_turns(): ...   # state with a cart; cart_remove -> new state's cart empty
```

- [ ] **Step 2: Run to verify they fail.** `uv run pytest tests/unit/agent tests/acceptance/agent -q`.
- [ ] **Step 3: Implement** `cart.py`, the state field, the runtime phases and the loop lines to the interfaces above; update the core test named above.
- [ ] **Step 4: Verify.** `make lint test`. Expected: green.
- [ ] **Step 5: Stop and report to the orchestrator.** Include the full text of `CART_NOTE`, the refusal messages and the three descriptions, for the lead's review.

---

### Task 4: Pressed turns and turn notes in the prompts

Prompt wording is taste work: the drafts below are deliberate, but the lead reviews the final text before commit.

**Files:**
- Modify: `src/nackshop/agent/prompts.py`
- Test: `tests/unit/agent/test_prompts.py`

**Interfaces:**
- Consumes: `ChatMessage.kind`, `MessageKind` (Task 1); core Task 7's `SHARED_SECTIONS`, `TOOLS_SECTION`, `PROCEDURE_SECTION`, `FACTS_SECTION`, `GUIDE_SECTION`, `PARTNERS_ON_SECTION`, `EARLIER_PHOTO_TEXT`, `PHOTO_ONLY_TEXT`, `static_prompt`, `system_prompt(state)`, `build_messages(messages, state, photo)` (with its `_text`), `history_for_partners(messages, *, last_is_this_turn=False)`.
- Produces:
  - `PRESSED_TEXT: dict[MessageKind, str] = {"partners": "(The shopper pressed Partners.)", "checkout": "(The shopper pressed Checkout.)"}`.
  - Shared text (every section in `SHARED_SECTIONS`, the new lines included) never contains "report" or "ask_partners": the core tests `test_partner_reports_are_mentioned_only_in_the_on_prompt` and `test_partners_off_prompt_suggests_but_cannot_search` check the off prompt.
  - `CART_SECTION: str`, inserted into `SHARED_SECTIONS` right before `GUIDE_SECTION` (so both prompts carry it; the core test `test_the_prompt_ends_with_the_rules_every_answer_follows` pins the last three as `GUIDE_SECTION`, `VOICE_SECTION`, `FORMAT_SECTION`). Draft: "Cart and checkout. The shopper has a simulated cart, shown beside the conversation. Use cart_add, cart_remove and cart_view when the shopper asks to add, remove or change items, asks what is in the cart, or presses Checkout. The store prices every line itself: a catalog product at its listed price (with its listing year), a partner product at its lowest new offer today. Never state a cart price or total you didn't read in a cart tool's result, and call the total the simulated total: it mixes listing years and merchants. When a cart tool refuses a product, tell the shopper the reason in plain words. Placing the order is the shopper's own click on Place order, and it is simulated: no payment, no address, nothing sent to any merchant. Never ask for personal or payment details."
  - `TOOLS_SECTION` gains one line per cart tool.
  - `PROCEDURE_SECTION` step 1 gains a cart route (core ledger ruling), before "Anything else about products". Draft: "- Adding, removing or changing products in the cart, or what it holds: use the cart tools as "Cart and checkout" below says; search only for a product that has no ID in an earlier answer's sources."
  - `FACTS_SECTION`'s bullet "Tool results from earlier turns are gone. To state a fact about a store product from earlier in the conversation, fetch it again with get_products, …" (core ledger: it reads as a fetch before every `cart_add`) gains a sentence. Draft: "Putting a product in the cart needs no fetch: cart_add reads the listing or partner offer itself, and a cart tool's result counts as this turn's result for what it shows (title, quantity, prices)."
  - `GUIDE_SECTION` (third person, for shoppers who ask) gains a bullet before its last one. Draft: "- The Checkout button asks NACK to fill a simulated cart from the conversation, shown in a panel; the shopper can keep chatting to change it, then click Place order, which is simulated: no payment, no address, nothing sent to any merchant." Its last bullet ("NACK places no orders …") stays.
  - In `PARTNERS_ON_SECTION`, the whole bullet "- There is no checkout. Each offer in the partner panel links to its merchant's own page, where the shopper can buy it." (core ledger: replace the bullet, not the sentence) becomes "- Partner products can go in the simulated cart, at their lowest new offer today, but nothing is ever ordered from a partner merchant: each offer in the partner panel links to its merchant's own page, where the shopper can buy it."
  - `CHECKOUT_NOTE: str`. Draft:

    ```text
    The shopper pressed Checkout. Fill the cart from this conversation, then tell them what you did.
    1. Call cart_view to see what the cart already holds.
    2. Decide what the shopper chose or clearly favoured: products they picked, said they wanted, or
       asked to buy, partner products included. Leave out anything they rejected or moved on from,
       and anything you only showed them. Use the quantity they asked for, else one.
    3. Add each with cart_add, by the product ID in an earlier answer's sources (a partner product by
       its partner_id). cart_add reads the price itself, so you don't need to fetch the product
       first. Skip what is already in the cart at the right quantity.
    4. If nothing is clearly chosen, add nothing and ask which products they'd like in the cart.
    Then reply in one or two short sentences: what you added, anything a cart tool refused and why,
    the simulated total exactly as the cart tool gives it, and a short invitation to change anything
    (wanted here, unlike the stock offers of help your voice leaves out). Don't list every line: the
    shopper can see the cart.
    ```

  - `PARTNER_FOLLOWUP_NOTE: str`. Draft:

    ```text
    The shopper pressed Partners, and the partner search has finished: its report is the last one
    listed above, and the shopper can see its offers. Reply in one
    to three sentences comparing those offers with what our store carries for the same need: price
    (ours with its listing year, theirs today), condition, and anything that sets one apart. Fetch
    any store product you mention with get_products, or find it with search, so its price is
    checked. If the partners found nothing that fits, say so in one sentence and point to what we
    carry. Don't repeat the report line by line.
    ```

  - `TURN_NOTES: dict[MessageKind, str] = {"checkout": CHECKOUT_NOTE, "partners": PARTNER_FOLLOWUP_NOTE}`.
  - `system_prompt(state: ConversationState, *, turn_note: str | None = None) -> str`: as before, then, when given, `"\n\nThis turn:\n" + turn_note` at the very end (after the reports tail), so the static prefix stays cacheable.
  - `build_messages(messages, state, photo) -> list[dict]`: a pressed message's content is `PRESSED_TEXT[kind]`, checked before the blank-message placeholder (core ledger: `_text` would otherwise turn the empty pressed message into `EARLIER_PHOTO_TEXT`); when the last message is pressed, the system message is `system_prompt(state, turn_note=TURN_NOTES[kind])`. The photo rule is unchanged (admission keeps photos off checkout turns; the follow-up passes none).
  - `history_for_partners(messages, *, last_is_this_turn=False)` (keyword unchanged; `run_turn` passes True): a pressed message's content is `PRESSED_TEXT[kind]`, checked before the blank-message placeholders (`EARLIER_PHOTO_TEXT`, and `PHOTO_ONLY_TEXT` for a blank last message with `last_is_this_turn`).

- [ ] **Step 1: Write the failing tests**

```python
def test_pressed_turns_reach_the_model_as_a_note():
    msgs = build_messages([user("helmet?"), assistant("Yes.", ["B01MYTOKV8"]), pressed("checkout")],
                          ConversationState(), None)
    assert msgs[-1] == {"role": "user", "content": "(The shopper pressed Checkout.)"}
    assert msgs[0]["content"].startswith(static_prompt(partners_on=False))
    assert msgs[0]["content"].endswith(CHECKOUT_NOTE)

def test_typed_turns_and_earlier_presses_carry_no_note():
    msgs = build_messages([user("a"), pressed("checkout"), assistant("Added."), user("b")],
                          ConversationState(), None)
    assert CHECKOUT_NOTE not in msgs[0]["content"]
    assert msgs[2]["content"] == "(The shopper pressed Checkout.)"

def test_the_partner_note_follows_the_reports_tail():
    s = ConversationState().with_partners_on(1).with_report(signed_report)
    full = system_prompt(s, turn_note=PARTNER_FOLLOWUP_NOTE)
    assert full.startswith(static_prompt(partners_on=True)) and full.endswith(PARTNER_FOLLOWUP_NOTE)
    assert full.index("fx-p1") < full.index(PARTNER_FOLLOWUP_NOTE)

def test_both_prompts_offer_the_simulated_cart():
    for on in (False, True):
        p = static_prompt(partners_on=on)
        assert all(t in p for t in ("cart_add", "cart_remove", "cart_view", "simulated", "Place order"))
    assert "There is no checkout" not in static_prompt(partners_on=True)
    assert CART_SECTION in SHARED_SECTIONS[:-3]

def test_cart_requests_have_a_route_and_need_no_fetch():
    assert "cart" in PROCEDURE_SECTION and "cart_add" in FACTS_SECTION
    assert "Checkout" in GUIDE_SECTION and "Place order" in GUIDE_SECTION

def test_turn_notes_state_their_rules():
    for needle in ("cart_view", "cart_add", "rejected", "ask", "simulated total"):
        assert needle in CHECKOUT_NOTE
    for needle in ("one to three sentences", "get_products", "today"):
        assert needle in PARTNER_FOLLOWUP_NOTE
    assert "amazon" not in (CHECKOUT_NOTE + PARTNER_FOLLOWUP_NOTE + CART_SECTION).lower()

def test_history_for_partners_renders_pressed_turns(): ...
    # an earlier pressed turn, and a pressed last one with last_is_this_turn=True: PRESSED_TEXT,
    # never EARLIER_PHOTO_TEXT or PHOTO_ONLY_TEXT
```

- [ ] **Step 2: Run to verify they fail.** `uv run pytest tests/unit/agent/test_prompts.py -q`.
- [ ] **Step 3: Implement** in `prompts.py`. Keep each section and note a module constant.
- [ ] **Step 4: Verify.** The same command, then `make lint test`. Expected: green (the core prompt tests included).
- [ ] **Step 5: Stop and report to the orchestrator.** Include the full text of both prompts and both notes, marked for the lead's review.

---

### Task 5: The checkout turn and the partner follow-up

**Files:**
- Modify: `src/nackshop/agent/loop.py`, `agent/tools.py`, `src/nackshop/api/app.py` (the `/api/partners` admission only)
- Test: `tests/acceptance/agent/test_checkout.py` (new), `tests/acceptance/agent/test_partner_button.py`, `tests/acceptance/agent/test_tools.py`, `tests/acceptance/agent/test_turn.py`, `tests/acceptance/api/test_partners.py`, `tests/acceptance/api/test_chat.py`

**Interfaces:**
- Consumes: Tasks 3 and 4; core `run_turn(messages, *, state, photo, services, settings, trace_id=None, trace=None, clock=time.monotonic)`, `run_partner_button`, `PHOTO_ONLY_QUESTION`, `run_partners`, `history_for_partners`, `_prepare`, `Services.turn_client`, `MeteredChatClient.scoped(*, who, purpose)` and `.meter`, `admit(kind)`.
- Produces:
  - `tools.py`: `tool_specs(*, partners_on: bool, exclude: Collection[str] = ()) -> list[dict]`; `TurnContext.offered: frozenset[str] | None = None` (None: every tool the mode offers). `_prepare` refuses a known tool outside `ctx.offered` with `"<name> isn't available in this turn."` (`refused="not_offered"`), checked after the unknown-name check and the `partners_off` and `unavailable` gates, before the arguments are parsed (so a partners-off `ask_partners` keeps its `PARTNERS_OFF` refusal, which the core test `test_ask_partners_is_refused_while_partners_are_off` pins); the unknown-tool message lists `ctx.offered` when set.
  - `loop.py`:
    - `FOLLOWUP_EXCLUDED_TOOLS = frozenset({"ask_partners", "cart_add", "cart_remove", "cart_view"})`.
    - `FOLLOWUP_FALLBACK_TEXT = "Here's what partner merchants offer today: the offers are in the panel on the right."` (draft copy; lead reviews).
    - `run_turn(..., llm: MeteredChatClient | None = None)`: uses `llm` instead of `services.turn_client(...)` when given. With `kind = messages[-1].kind`: for `"partners"`, `tools = tool_specs(partners_on=..., exclude=FOLLOWUP_EXCLUDED_TOOLS)`, `ctx.offered` = those names, and the step cap is `settings.followup_max_steps` (both places `run_turn` reads `settings.max_steps` use the turn's cap); otherwise as before (`ctx.offered` stays None). A `{"type": "turn", "kind": kind}` trace record opens the turn. The checkout turn needs nothing more: Task 4's `build_messages` adds its note.
    - `run_partner_button` (replacing the core's question rule and its no-answer rule):
      - `question` = the last *typed* (`kind == "text"`) user message, stripped, or `PHOTO_ONLY_QUESTION` ("Find products like the one in the shopper's photo.") when that is blank or there is none; `history = history_for_partners(<the messages before that typed message>)`, or of every message before the pressed turn when there is none. The messages end with a `partners` pressed turn (admission enforces it). `user_messages` (for `with_partners_on`) still counts every user message, the pressed one included; nothing reads `partners_on_at` yet, and a future reader treats a value beyond the messages present as "earlier in this conversation" (UI ruling).
      - `llm = services.turn_client(settings, trace_id)` serves both the partner run (scoped by `run_partners`) and the follow-up, so one meter covers the request.
      - After `PartnerReportEvent` (the core's size check and `partner_limit` error unchanged): iterate `run_turn(messages, state=new_state, photo=None, services=services, settings=settings, trace_id=trace_id, trace=trace, llm=llm.scoped(who="agent", purpose="partner_followup"))`, passing on every event except `state`, `done` and `error`. An `error` (the follow-up failed) becomes a `{"type": "followup_error"}` trace record and `TextEvent(FOLLOWUP_FALLBACK_TEXT)`.
      - Then `StateEvent(services.signer.sign_state(new_state))` and `DoneEvent(cost_usd=llm.meter.cost_usd, trace_id=trace_id)`. The follow-up cannot change the state (no state-changing tool is offered or runs), so `new_state` is the turn's state.
  - `api/app.py`, `admit` (moved here from Task 6 so the suite stays green between the tasks):
    - Rule 1 (413 `too_long`) checks the last *typed* user message, not the last user message: a pressed turn is blank, and would otherwise hide the question the partner search gets (the core test `test_partners_too_long_counts_the_last_shopper_message` must still get 413).
    - Rule 2 (400 `bad_request`) for `partners`, replacing the core's: the last message is a user message of kind `"partners"`, and the last typed user message has text, or a photo comes with the request (the same rule as `question` above, so a blank latest typed message without a photo never searches for a photo that isn't there). The `chat` branch stays the core's until Task 6.
- Core tests this task changes:
  - `test_partner_button.py`: `press` appends `ChatMessage(role="user", content="", kind="partners")` to every message list; `test_button_turns_partners_on_and_reports` scripts one follow-up reply, expects `["step", "partner_report", "text", "state", "done"]`, reads the state and `done` by type (they move to `events[3]`, `events[4]`), asserts `partners_on_at == 2` and `done.cost_usd > 0` (the follow-up's call is metered); `test_button_after_an_answer_searches_the_last_question` becomes `test_button_searches_the_last_typed_question` (user, assistant, pressed → `question` == that user message, history holds what came before it; `partners_on_at == 3`); `test_a_second_click_keeps_the_first_moment` reads states by type and asserts `partners_on_at == 2`. `test_a_report_that_would_overflow_the_state_is_refused` keeps `["step", "error"]`.
  - `test_turn.py`: the `turn` trace record opens each list, so `test_length_cut_tool_call_is_an_internal_error` expects `["turn", "model_call", "error"]` and `test_model_failure_is_one_error_event` `["turn", "error"]`; `test_chat.py`: `test_model_failure_streams_one_error_and_logs_the_trace` expects `["turn", "error"]`.
  - `test_partners.py` (API): `Api.post` appends `{"role": "user", "content": "", "kind": "partners"}` to every `/api/partners` request (never to `/api/chat`); tests expecting 200 script one follow-up reply first (otherwise the follow-up would consume a reply meant for a later `/api/chat` turn) and read events by type, not index (a `text` event now precedes `state`); `partners_on_at == 1` becomes 2; `test_partners_click_after_an_answer_is_accepted` becomes `test_partners_needs_the_pressed_turn_last` (the old shape, ending with an assistant reply, is now 400).

- [ ] **Step 1: Write the failing tests**

```python
# tests/acceptance/agent/test_checkout.py
HISTORY = [user("skateboard helmet?"),
           assistant("The Triple Eight helmet is $33.81 (2020 listing).", ["B01MYTOKV8"]),
           pressed("checkout")]

def test_checkout_turn_adds_the_favoured_product_and_quotes_the_total():
    kit = make_kit([ScriptedReply(tool_calls=[("cart_view", {})]),
                    ScriptedReply(tool_calls=[("cart_add", {"product_id": "B01MYTOKV8"})]),
                    ScriptedReply(content="I added the Triple Eight helmet. Your simulated total is "
                                          "$33.81; tell me if you'd like to change anything."
                                          "<sources>B01MYTOKV8</sources>")])
    events = run(kit, HISTORY)
    first = kit.llm.requests[0]["messages"]
    assert first[0]["content"].endswith(CHECKOUT_NOTE)
    assert first[-1]["content"] == "(The shopper pressed Checkout.)"
    assert [e.type for e in events].count("cart") == 1 and UNVERIFIED_MARK not in text_of(events)
    assert next(e for e in events if e.type == "citation").card.price_low == 33.81
    assert verify(kit, events).cart.subtotal == 33.81 and len(kit.llm.requests) == 3

def test_checkout_with_nothing_chosen_asks_and_leaves_the_cart(): ...
    # history: one typed greeting + pressed checkout; reply asks -> no cart event, state cart empty
def test_checkout_adds_a_partner_product_from_the_state(): ...
    # state with partners on and a report; cart_add fx-p1 -> line label "partner, today", 42.0
def test_typed_turns_offer_the_cart_tools_without_a_note(): ...

# tests/acceptance/agent/test_partner_button.py
def test_button_reports_then_follows_up_in_one_voice():
    kit = make_kit([ScriptedReply(tool_calls=[("get_products", {"ids": ["B01MYTOKV8"]})]),
                    ScriptedReply(content="Skate Supply Co has it new for $42.00 today; ours is $33.81 "
                                          "(2020 listing).<sources>fx-p1, B01MYTOKV8</sources>")],
                   partner_search=fake_partner_search(), partner_catalog=FakePartnerCatalog([]))
    events = button(kit, HISTORY_WITH_PARTNERS_PRESSED)
    assert types(events) == ["step", "partner_report", "step", "tool_call", "tool_result",
                             "text", "citation", "citation", "state", "done"]
    assert [e.catalog for e in events if e.type == "citation"] == ["partner", "project-2020"]
    follow = kit.llm.requests[0]
    assert follow["messages"][0]["content"].endswith(PARTNER_FOLLOWUP_NOTE)
    assert not {t["function"]["name"] for t in follow["tools"]} & FOLLOWUP_EXCLUDED_TOOLS
    assert events[-1].cost_usd == pytest.approx(sum(e.cost_usd for e in kit.ledger.entries))
    assert {e.purpose for e in kit.ledger.entries} == {"partner_followup"}

def test_follow_up_failure_still_returns_the_report_and_state():
    kit = make_kit([], partner_search=fake_partner_search(), partner_catalog=FakePartnerCatalog([]))
    events = button(kit, HISTORY_WITH_PARTNERS_PRESSED)
    assert types(events)[-3:] == ["text", "state", "done"]
    assert next(e for e in events if e.type == "text").delta == FOLLOWUP_FALLBACK_TEXT
    assert verify(kit, events).partners_on and len(verify(kit, events).partner_reports) == 1

def test_follow_up_cannot_search_partners_or_touch_the_cart(): ...
    # follow-up replies ask_partners then cart_add -> both refused == "not_offered"; one partner call
def test_follow_up_step_cap(): ...   # followup_max_steps=2 -> requests[1]["tool_choice"] == "none"

# tests/acceptance/agent/test_tools.py
def test_tools_outside_the_offered_set_are_refused(): ...
    # offered={"search"}: get_products -> "not_offered"; partners off, ctx.offered None:
    # ask_partners still -> "partners_off"

# tests/acceptance/api/test_partners.py (the serve fixture and Api helper already there)
def test_partners_needs_the_pressed_turn_last(): ...   # history ending with an assistant reply -> 400
def test_partners_without_a_question_or_photo_is_refused(): ...  # only the pressed message -> 400;
    # an earlier typed question, a blank latest typed message and no photo -> 400
def test_partners_press_with_a_photo_and_no_text_is_accepted(): ...  # 200, fake got the photo
```

- [ ] **Step 2: Run to verify they fail.** `uv run pytest tests/acceptance/agent tests/acceptance/api/test_partners.py -q`.
- [ ] **Step 3: Implement** to the interfaces above; update the core tests named above.
- [ ] **Step 4: Verify.** `make lint test`. Expected: green.
- [ ] **Step 5: Stop and report to the orchestrator.**

---

### Task 6: API admission for pressed turns

**Files:**
- Modify: `src/nackshop/api/app.py`
- Test: `tests/acceptance/api/test_checkout.py` (new), `tests/acceptance/api/test_partners.py`, `tests/acceptance/api/test_chat.py`

**Interfaces:**
- Consumes: Tasks 1–5 (Task 5 already changed rule 1 and rule 2's `partners` branch); core `admit`, the trace document (`_stream`'s `doc`, whose `"kind"` is the route), `parse_sse`, `MemoryTraceStore`.
- Produces:
  - `admit` rule 2 (400 `bad_request`), `chat` branch, replacing the core's: the last message is a user message of kind `"text"` or `"checkout"`. A `"text"` one needs non-blank content or a photo; a `"checkout"` one must come without a photo.
  - The other rules and their order are unchanged; the `admit` docstring lists the new rules 1 and 2.
  - The trace document gains `"turn": <the last message's kind>` (next to `"kind"`, the route).
- Core tests this task changes: none beyond Task 5's (the `/api/partners` ones moved there with the admission change).

- [ ] **Step 1: Write the failing tests** (the `serve` fixture and `Api` helper as in `tests/acceptance/api/test_chat.py`)

```python
def test_checkout_click_fills_the_cart_and_returns_it_in_the_state():
    # turn 1: typed search + cited answer -> state1 and the citation's card;
    # turn 2: [..., assistant with citations, pressed checkout] + state1, scripted cart_add + answer
    events = parse_sse(resp2.text)
    assert "cart" in [e.type for e in events] and [e.type for e in events][-2:] == ["state", "done"]
    assert kit.services.signer.verify_state(events[-2].state, max_bytes=10**6).cart.subtotal == 33.81
def test_the_cart_survives_a_later_typed_turn(): ...   # turn 3 typed "drop it", cart_remove -> empty cart
def test_a_partners_press_on_chat_is_refused(): ...    # 400 bad_request
def test_checkout_with_a_photo_is_refused(): ...       # 400 bad_request
def test_partners_streams_the_report_then_the_follow_up(): ...
    # types: step, partner_report, ..., text, ..., state, done; trace doc "turn" == "partners"
def test_a_cart_edited_in_the_state_is_refused(): ...   # edit the cart inside a returned token -> 400 bad_state
def test_an_old_state_without_a_cart_is_accepted():
    # sign {"v": 1, "conversation_id": ..., "partners_on": false, "partners_on_at": null,
    # "partner_reports": []} by hand with the kit's secret -> 200, final state has an empty cart
```

- [ ] **Step 2: Run to verify they fail.** `uv run pytest tests/acceptance/api -q`.
- [ ] **Step 3: Implement** the admission change and the trace field; update the core tests named above.
- [ ] **Step 4: Verify.** `make lint test`. Expected: green.
- [ ] **Step 5: Stop and report to the orchestrator.**

---

### Task 7: Verification and smoke runs (with core Task 12)

**Files:** none new. This task only fixes what the checks find.

- [ ] **Step 1: Run the full suite.** `make lint test`. Expected: green. Then `make progress SEAT=lead`: the lead's areas (`platform`, `agent`, `api`, `ledger`) passed, 0 failed, 0 `STUB:`.
- [ ] **Step 2: Prove the new checks bite.** One at a time, then restore and re-run until green:
  - `line_for` accepts a range at `price_low`: `test_lines_without_one_price_are_refused` must fail.
  - `_apply_cart_calls` starts every call from `ctx.state.cart`: `test_parallel_cart_calls_in_one_step_compose` must fail.
  - `evidence.add` skips cart outcomes: `test_cart_add_emits_a_cart_event_and_signs_the_cart` must fail (the quoted total gets masked).
- [ ] **Step 3: Measure the state's size.** In a scratch script (not committed): a state with `max_partner_runs` reports of 50 records each (fixture products copied with long titles) plus a 20-line cart; print the token size against `max_state_bytes` (262,144). Report the number; if it doesn't fit, the size checks still hold, but tell the orchestrator before anyone changes F33.
- [ ] **Step 4: Paid smoke test.** Only if `OPENROUTER_API_KEY` is configured: a scratch script over `TestClient(create_app())` (fixture retriever) posts "Do you have a skateboard helmet under $40?", then a checkout turn with the returned state, the assistant reply and its citation IDs. Print each turn's event types, the answer, the cart lines and subtotal, any `[number not verified]`, and `done.cost_usd`. Expect cents. Never print the key.
- [ ] **Step 5: Stop and report to the orchestrator:** test counts, the bite checks, the size measurement, the smoke transcript and cost, and anything that surprised you.

---

## Notes for the orchestrator

- **Choices this plan makes that the spec left open** (log the ones Nguyen approves under F31):
  - Cards for `get_products` records take colors from a `ColorTable` over the committed color manifests (`Services.colors`, lazy, about 15 MB), since `get_products` returns no colors.
  - A partner card shows its lowest new USD offer; with none, the card has no price (never a used price); `price_raw` is null on partner cards; `offer_count` counts every offer.
  - `cart_add` adds to an existing line; `cart_remove` with a quantity takes that many out, and removes the line at zero. Partner IDs are looked up in the state's reports (latest first) before catalogs.
  - Parallel cart calls compose in call order; cart calls in a step that also runs `ask_partners` are refused, so a same-step report can't push the state past its limit.
  - Every successful cart call makes the cart's products citable with their cards (verified state, like reports). The state's cart is seeded into each turn's evidence (orchestrator ruling, Task 3): its products are citable with their cards and its unit prices, quantities, line totals and subtotal are evidence, so an answer can quote the cart without a cart tool call.
  - One `cart` event per change; refusal reasons hold no figures.
  - Turn notes sit at the very end of the system prompt (the static prefix stays cacheable).
  - The follow-up is a short `run_turn` with tools (search, `get_products`, `price_stats` and arithmetic; no `ask_partners`, no cart tools), capped by the new `followup_max_steps = 6`, metered as `partner_followup` on the request's one meter. The spec says "one more model call"; it can take two or three when it fetches a store product to quote its price. A failed follow-up gives a fixed sentence, and the report and state still arrive.
  - Admission: `/api/partners` requires the pressed turn last (the old shape ending with an assistant reply is now 400) and text in the last typed message or a photo; the length check reads the last typed message; `/api/chat` refuses a `partners` press and a photo with a checkout press. The backend never dedupes partner clicks: whether a click reopens the sheet or searches again is the UI's call (spec 5.3).
- **Contract changes:** new `contracts/cards.py` (`CardSource`, `ProductCard`); new `contracts/cart.py` (`CartLabel`, `CART_LABELS`, `MAX_CART_LINES`, `MAX_LINE_QUANTITY`, `CartLine`, `Cart`, `cart_subtotal`); `events.py` (`CitationEvent.card`, required and checked against the citation; `CartEvent` in the union); `chat.py` (`MessageKind`, `ChatMessage.kind`); `tools.py` (`CartAddInput`, `CartRemoveInput`, `CartViewInput`). Partner contracts are untouched.
- **Core interfaces extended:** `ConversationState.cart` and `with_cart`, `StateSigner.fits`, `Services.colors`, `ToolOutcome.cards` and `.cart`, `TurnContext.offered`, `TurnEvidence.cards`, `tool_specs(exclude=)`, `finalize(cards=)`, `run_turn(llm=)`, `run_partner_button`'s question rule and follow-up, `system_prompt(turn_note=)`, `build_messages`, `history_for_partners`, `_prepare` (`_CartCall`, the `not_offered` gate) and `_guarded` (`CartRefusal`), `admit` rules 1 and 2 (the `partners` branch in Task 5, `chat` in Task 6), settings `followup_max_steps` and `color_tables`.
- **Taste review before commit:** `CART_SECTION`, `CHECKOUT_NOTE`, `PARTNER_FOLLOWUP_NOTE`, the partners-on wording change (Task 4); `CART_NOTE`, the refusal messages and the three cart tool descriptions (Task 3); `FOLLOWUP_FALLBACK_TEXT` (Task 5).
- **Deploy note:** the color tables are read from `manifests/` at run time, so the API image must include that folder.

---

## Orchestrator rulings (2026-12-08)

- The plan's choices are accepted as written (partner cards show the lowest new USD offer, else no price; `cart_add` adds to the quantity; partner IDs looked up in the state's reports first; cart calls refused in the same step as `ask_partners`; successful cart calls make their products citable; the follow-up may use the store's tools, `followup_max_steps = 6`; `/api/partners` requires the Partners press last; `/api/chat` refuses a Partners press and a photo with Checkout).
- From the web UI plan (binding here too): cart tool step labels are "Adding to your cart", "Removing from your cart" and "Checking your cart"; an assistant message is never empty (a failed follow-up sends a fixed sentence); the UI trims history to 20 messages and 40,000 characters, so a `partners_on_at` beyond the user messages present must read as "partners were turned on earlier in this conversation", never fail; `/api/partners` accepts a photo with the Partners press and passes it to the partner search; every citation, follow-up ones included, carries its `card`.
- Pre-flight rulings: when the partner follow-up gives up, the shopper sees `FOLLOWUP_FALLBACK_TEXT`, not `GAVE_UP_TEXT` (one keyword on `run_turn`). That text never names a screen position (the sheet is full-screen on narrow screens): "I found these offers at partner merchants today. Ask me to compare them with what we carry."
- Task 3 review rulings: the cart tool descriptions, `CART_NOTE` and four refusal messages take the reviewer's rewrites (`.superpowers/sdd/2026-12-08-checkout-backend/task-3-review.md`); no model-facing text names a screen position ("beside the conversation", "on the right", "panel"); Task 4's drafts follow the same rule.
