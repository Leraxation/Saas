"""Forms and list filters for assets, findings, and incidents."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from app.models.work import Environment, FindingStatus, IncidentStatus, Level
from app.schemas.common import (
    Blankable,
    CleanText,
    ListQuery,
    LongText,
    RecordId,
    RequiredText,
    SearchText,
    Title,
)

MAX_TAGS = 20
MAX_TAG_LENGTH = 50
Score = Annotated[Decimal, Field(ge=0, le=10, decimal_places=1)]


class AssetForm(BaseModel):
    """An asset's fields. Tags are separated by commas."""

    name: Title
    owner: Title
    criticality: Level
    environment: Environment
    tags: Annotated[CleanText, Field(max_length=1200)] = ""

    @field_validator("tags")
    @classmethod
    def check_tags(cls, value: str) -> str:
        """Limit the number and length of tags."""
        names = _split_tags(value)
        if len(names) > MAX_TAGS or any(len(name) > MAX_TAG_LENGTH for name in names):
            raise ValueError(f"use at most {MAX_TAGS} tags of {MAX_TAG_LENGTH} characters")
        return value

    def tag_names(self) -> list[str]:
        """Return unique, lowercase tags in order."""
        return _split_tags(self.tags)


def _split_tags(value: str) -> list[str]:
    return sorted({tag.strip().lower() for tag in value.split(",") if tag.strip()})


class FindingForm(BaseModel):
    """A new finding, which always starts open."""

    asset_id: RecordId
    title: Title
    severity: Score
    description: LongText = ""
    evidence_notes: LongText = ""


class FindingUpdateForm(FindingForm):
    """A changed finding, including its workflow status."""

    status: FindingStatus


class IncidentForm(BaseModel):
    """An incident's fields and the findings linked to it."""

    title: Title
    severity: Level
    status: IncidentStatus = IncidentStatus.OPEN
    finding_ids: Annotated[list[RecordId], Field(max_length=500)] = []


class CommentForm(BaseModel):
    """A timeline comment."""

    body: RequiredText


class AssetQuery(ListQuery):
    """Filters and sorting for the asset list."""

    sort: Literal["name", "owner", "criticality", "environment", "updated"] = "updated"
    q: SearchText = None
    criticality: Annotated[Level | None, Blankable] = None
    environment: Annotated[Environment | None, Blankable] = None
    tag: SearchText = None


class FindingQuery(ListQuery):
    """Filters and sorting for the finding list."""

    sort: Literal["title", "asset", "severity", "status", "updated"] = "severity"
    q: SearchText = None
    status: Annotated[FindingStatus | None, Blankable] = None
    min_severity: Annotated[Score | None, Blankable] = None
    asset_id: Annotated[RecordId | None, Blankable] = None


class IncidentQuery(ListQuery):
    """Filters and sorting for the incident list."""

    sort: Literal["title", "severity", "status", "created", "updated"] = "updated"
    q: SearchText = None
    severity: Annotated[Level | None, Blankable] = None
    status: Annotated[IncidentStatus | None, Blankable] = None
