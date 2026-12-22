"""Asset pages and forms."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response
from sqlalchemy import Select, func, select

from app.db import DbSession
from app.listing import by_level, get_or_404, paginate
from app.models import Asset, AssetTag, Finding
from app.models.work import Environment, Level
from app.schemas.common import PathId
from app.schemas.work import AssetForm, AssetQuery
from app.security.audit import Action
from app.security.context import Principal
from app.security.guards import require
from app.security.permissions import Permission
from app.web import redirect, render

router = APIRouter(prefix="/assets")

Reader = Annotated[Principal, Depends(require(Permission.ASSETS_READ))]
Writer = Annotated[Principal, Depends(require(Permission.ASSETS_WRITE))]

CHOICES = {"levels": list(Level), "environments": list(Environment)}
SORT_COLUMNS = {
    "name": func.lower(Asset.name),
    "owner": func.lower(Asset.owner),
    "criticality": by_level(Asset.criticality),
    "environment": Asset.environment,
    "updated": Asset.updated_at,
}


def _filtered(query: AssetQuery) -> Select[tuple[Asset]]:
    statement = select(Asset)
    if query.q:
        name_matches = Asset.name.icontains(query.q, autoescape=True)
        statement = statement.where(name_matches | Asset.owner.icontains(query.q, autoescape=True))
    if query.criticality:
        statement = statement.where(Asset.criticality == query.criticality)
    if query.environment:
        statement = statement.where(Asset.environment == query.environment)
    if query.tag:
        statement = statement.where(Asset.tags.any(AssetTag.name == query.tag.lower()))
    return statement


def _apply(asset: Asset, form: AssetForm) -> None:
    asset.name, asset.owner = form.name, form.owner
    asset.criticality, asset.environment = form.criticality, form.environment
    existing = {tag.name: tag for tag in asset.tags}
    asset.tags = [existing.get(name) or AssetTag(name=name) for name in form.tag_names()]


@router.get("")
def list_assets(
    request: Request, db: DbSession, principal: Reader, query: Annotated[AssetQuery, Query()]
) -> Response:
    """List assets."""
    page = paginate(db, _filtered(query), Asset, SORT_COLUMNS[query.sort], query)
    return render(request, "assets/list.html", principal, page=page, query=query, **CHOICES)


@router.get("/new")
def new_asset(request: Request, principal: Writer) -> Response:
    """Show an empty asset form."""
    return render(request, "assets/form.html", principal, asset=None, **CHOICES)


@router.post("")
def create_asset(db: DbSession, principal: Writer, form: Annotated[AssetForm, Form()]) -> Response:
    """Create an asset."""
    asset = Asset()
    _apply(asset, form)
    db.add(asset)
    db.flush()
    principal.audit.record(db, Action.ASSET_CREATE, "asset", asset.id)
    db.commit()
    return redirect(f"/assets/{asset.id}")


@router.get("/{asset_id}")
def show_asset(request: Request, db: DbSession, principal: Reader, asset_id: PathId) -> Response:
    """Show one asset."""
    asset = get_or_404(db, Asset, asset_id)
    return render(request, "assets/detail.html", principal, asset=asset)


@router.get("/{asset_id}/edit")
def edit_asset(request: Request, db: DbSession, principal: Writer, asset_id: PathId) -> Response:
    """Show an asset's form."""
    asset = get_or_404(db, Asset, asset_id)
    return render(request, "assets/form.html", principal, asset=asset, **CHOICES)


@router.put("/{asset_id}")
@router.post("/{asset_id}")
def update_asset(
    db: DbSession, principal: Writer, asset_id: PathId, form: Annotated[AssetForm, Form()]
) -> Response:
    """Change an asset. HTML forms can only POST, so both methods are accepted."""
    asset = get_or_404(db, Asset, asset_id)
    _apply(asset, form)
    principal.audit.record(db, Action.ASSET_UPDATE, "asset", asset.id)
    db.commit()
    return redirect(f"/assets/{asset.id}")


@router.delete("/{asset_id}")
@router.post("/{asset_id}/delete")
def delete_asset(db: DbSession, principal: Writer, asset_id: PathId) -> Response:
    """Delete an asset that has no findings."""
    asset = get_or_404(db, Asset, asset_id)
    if db.scalar(select(func.count()).where(Finding.asset_id == asset.id)):
        raise HTTPException(409, "This asset still has findings. Delete or move them first.")
    db.delete(asset)
    principal.audit.record(db, Action.ASSET_DELETE, "asset", asset_id)
    db.commit()
    return redirect("/assets")
