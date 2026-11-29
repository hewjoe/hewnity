"""The base class every contract model shares."""

from pydantic import BaseModel, ConfigDict


class Contract(BaseModel):
    """A contract model: unknown fields are errors and instances are immutable."""

    model_config = ConfigDict(extra="forbid", frozen=True)
