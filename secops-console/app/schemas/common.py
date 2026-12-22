"""Field types and list options shared by all forms."""

from typing import Annotated, Literal

from fastapi import Path
from pydantic import AfterValidator, BaseModel, BeforeValidator, Field

MAX_ID = 2**31 - 1


def _reject_control_characters(value: str) -> str:
    if any(ord(character) < 32 and character not in "\t\r\n" for character in value):
        raise ValueError("control characters are not allowed")
    return value.strip()


def _blank_to_none(value: object) -> object:
    """Treat an empty filter field as no filter."""
    return None if value == "" else value


CleanText = Annotated[str, AfterValidator(_reject_control_characters)]
Blankable = BeforeValidator(_blank_to_none)


def _require_content(value: str) -> str:
    if not value:
        raise ValueError("enter a value")
    return value


Title = Annotated[CleanText, Field(max_length=200), AfterValidator(_require_content)]
RequiredText = Annotated[CleanText, Field(max_length=5000), AfterValidator(_require_content)]
LongText = Annotated[CleanText, Field(max_length=20_000)]
SearchText = Annotated[CleanText | None, Field(max_length=200), Blankable]
RecordId = Annotated[int, Field(ge=1, le=MAX_ID)]
PathId = Annotated[int, Path(ge=1, le=MAX_ID)]


class ListQuery(BaseModel):
    """Paging and direction. Each list adds its own sort columns and filters."""

    page: Annotated[int, Field(ge=1, le=1_000_000)] = 1
    direction: Literal["asc", "desc"] = "desc"
