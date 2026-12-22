from app.security.permissions import require


@require("data:write")
def update_asset(user, store, asset_id, changes):
    # Fail loudly until the update rules are defined, so a permitted call can't look like it saved.
    raise NotImplementedError("update_asset is not implemented yet")
