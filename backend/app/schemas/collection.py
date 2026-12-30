from pydantic import BaseModel, ConfigDict, Field, JsonValue


class RawJobInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_id: str | None = Field(default=None, max_length=255)
    raw_payload: dict[str, JsonValue]
