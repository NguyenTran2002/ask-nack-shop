"""What one finished turn carries into later turns: its turn record (decision drafted as F77).

A turn that ran tools ends with a record of everything the model saw from them: each tool step's
calls (as the history repeats them), their results as text, which store products' photos came
with the step (IDs and sizes, never image bytes), and the cards of the products the results
returned. The server signs it with the state signer (`StateSigner.sign_record`, its own domain),
the `state` event carries the token, the client keeps it beside that turn's answer and sends it
back on the assistant message (`ChatMessage.record`). On the next request the server verifies it
(`StateSigner.verify_record`): one that fails is dropped and logged, never trusted, and never fails
the turn. A verified record is re-fed to the model as real history (the assistant's tool calls,
then the tool messages, then the photo message, rebuilt server-side), and its results count as
evidence for the answer checks exactly like this turn's (`nackshop.agent.carry`).

A record is bound to its conversation (`conversation_id`), so a record from another conversation,
or from before a new one started, is dropped.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from nackshop.contracts.cards import CardSource, ProductCard

# What a carried result's numbers count as in a later turn's evidence, as they counted in its own
# turn: "exact" (the rule), "approximate" (a calculation over a converted partner amount, F37),
# "partner" (a partner report: its marked amounts approximate, the rest exact) or "none" (an error,
# or a calculation over an input found nowhere: no numbers).
CarriedEvidence = Literal["exact", "approximate", "partner", "none"]
# "sent": the photo was attached and still was at the turn's end; "none": the listing has none we
# can send; "not_loaded": it couldn't be loaded in its turn (the model read a label instead, and
# reads it again); "dropped": the request's image cap took it out during its turn, so it is re-fed
# as no longer attached, never attached again.
CarriedPhotoStatus = Literal["sent", "none", "not_loaded", "dropped"]


class CarriedCall(BaseModel):
    """One tool call as the history repeats it (`arguments` as JSON text)."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    name: str
    arguments: str


class CarriedResult(BaseModel):
    """One tool call's result: the text the model read and what it counts as. `citable` maps the
    IDs an answer may cite to their catalog (their cards are in `TurnRecord.cards`)."""

    model_config = ConfigDict(extra="forbid")

    call_id: str = Field(min_length=1)
    name: str
    content: str
    evidence: CarriedEvidence
    citable: dict[str, CardSource] = Field(default_factory=dict)


class CarriedPhoto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: str = Field(min_length=1)
    size: Literal["listing", "thumb"]
    status: CarriedPhotoStatus


class CarriedPhotos(BaseModel):
    """The photo message after one tool step, as the model last saw it in its turn: the photos in
    order, then the products named as getting none (`unsent`; `refused`: because the route
    refused photos, else past a limit). After a refusal the message is the note alone: no
    photos, every product it covered in `unsent`."""

    model_config = ConfigDict(extra="forbid")

    photos: list[CarriedPhoto] = Field(default_factory=list)
    unsent: list[str] = Field(default_factory=list)
    refused: bool = False


class CarriedStep(BaseModel):
    """One tool step: the assistant's narration (if any), its calls, their results in call order,
    and its photo message (None: it had none)."""

    model_config = ConfigDict(extra="forbid")

    content: str | None = None
    calls: list[CarriedCall] = Field(min_length=1)
    results: list[CarriedResult]
    photos: CarriedPhotos | None = None


class TurnRecord(BaseModel):
    """One finished turn's tool steps, in order, and the cards of the products their results
    returned (each product once, as the turn's evidence last held it)."""

    model_config = ConfigDict(extra="forbid")

    v: Literal[1] = 1
    conversation_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    steps: list[CarriedStep] = Field(min_length=1)
    cards: list[ProductCard] = Field(default_factory=list)
