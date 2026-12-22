"""Assets, findings, and incidents."""

from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType

from sqlalchemy import CheckConstraint, Column, Float, ForeignKey, String, Table, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.clock import utcnow
from app.db import Base, UtcDateTime
from app.models.user import User


class Level(StrEnum):
    """Asset criticality and incident severity, from least to most serious."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Environment(StrEnum):
    """Where an asset runs."""

    PRODUCTION = "production"
    STAGING = "staging"
    DEVELOPMENT = "development"
    TEST = "test"


class FindingStatus(StrEnum):
    """Steps in the finding workflow."""

    OPEN = "open"
    TRIAGED = "triaged"
    MITIGATED = "mitigated"
    ACCEPTED = "accepted"
    CLOSED = "closed"


class IncidentStatus(StrEnum):
    """Steps in handling an incident."""

    OPEN = "open"
    INVESTIGATING = "investigating"
    CONTAINED = "contained"
    RESOLVED = "resolved"
    CLOSED = "closed"


FINDING_TRANSITIONS: Mapping[FindingStatus, frozenset[FindingStatus]] = MappingProxyType(
    {
        FindingStatus.OPEN: frozenset({FindingStatus.TRIAGED, FindingStatus.CLOSED}),
        FindingStatus.TRIAGED: frozenset(
            {FindingStatus.MITIGATED, FindingStatus.ACCEPTED, FindingStatus.CLOSED}
        ),
        FindingStatus.MITIGATED: frozenset({FindingStatus.TRIAGED, FindingStatus.CLOSED}),
        FindingStatus.ACCEPTED: frozenset({FindingStatus.TRIAGED, FindingStatus.CLOSED}),
        FindingStatus.CLOSED: frozenset({FindingStatus.OPEN}),
    }
)

incident_findings = Table(
    "incident_findings",
    Base.metadata,
    Column("incident_id", ForeignKey("incidents.id"), primary_key=True),
    Column("finding_id", ForeignKey("findings.id"), primary_key=True, index=True),
)


class AssetTag(Base):
    """One label on an asset."""

    __tablename__ = "asset_tags"

    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), primary_key=True)
    name: Mapped[str] = mapped_column(String(50), primary_key=True, index=True)


class Asset(Base):
    """Something the team protects."""

    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    owner: Mapped[str] = mapped_column(String(200))
    criticality: Mapped[str] = mapped_column(String(20))
    environment: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)

    tags: Mapped[list[AssetTag]] = relationship(
        cascade="all, delete-orphan", order_by=AssetTag.name, lazy="selectin"
    )
    findings: Mapped[list["Finding"]] = relationship(
        back_populates="asset", order_by="Finding.severity.desc()", passive_deletes="all"
    )


class Finding(Base):
    """A security weakness on one asset."""

    __tablename__ = "findings"
    __table_args__ = (
        CheckConstraint("severity >= 0 AND severity <= 10", name="ck_findings_severity"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    severity: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20), default=FindingStatus.OPEN, index=True)
    description: Mapped[str] = mapped_column(Text)
    evidence_notes: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)

    asset: Mapped[Asset] = relationship(back_populates="findings", lazy="joined")
    incidents: Mapped[list["Incident"]] = relationship(
        secondary=incident_findings, back_populates="findings", order_by="Incident.id"
    )

    @property
    def level(self) -> Level:
        """Return the CVSS v3 rating band for the severity score."""
        if self.severity >= 9:
            return Level.CRITICAL
        if self.severity >= 7:
            return Level.HIGH
        return Level.MEDIUM if self.severity >= 4 else Level.LOW

    def can_move_to(self, status: FindingStatus) -> bool:
        """Return whether the workflow allows this change. Staying put is always allowed."""
        current = FindingStatus(self.status)
        return status == current or status in FINDING_TRANSITIONS[current]


class IncidentComment(Base):
    """One entry in an incident's timeline."""

    __tablename__ = "incident_comments"

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id"), index=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

    author: Mapped[User] = relationship(lazy="joined")


class Incident(Base):
    """A security event being handled."""

    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    severity: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default=IncidentStatus.OPEN, index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)

    comments: Mapped[list[IncidentComment]] = relationship(
        cascade="all, delete-orphan", order_by=IncidentComment.id
    )
    findings: Mapped[list[Finding]] = relationship(
        secondary=incident_findings,
        back_populates="incidents",
        order_by=Finding.severity.desc(),
    )
