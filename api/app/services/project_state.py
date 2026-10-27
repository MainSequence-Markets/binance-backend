from __future__ import annotations

from importlib.metadata import version

from ..package_version import package_version
from ..schemas import (
    SUPPORTED_ACCOUNT_FAMILIES,
    SUPPORTED_ASSET_CLASSES,
    ProjectConfigurationResponse,
)
from .accounts import list_accounts
from .assets import list_assets


def get_project_configuration(*, request_user_uid: str | None) -> ProjectConfigurationResponse:
    account_collection = list_accounts(
        limit=1,
        offset=0,
        search=None,
        active=None,
        is_paper=None,
        ordering="account_name",
    )
    asset_collection = list_assets(
        limit=1,
        offset=0,
        search=None,
        ordering="unique_identifier",
    )
    return ProjectConfigurationResponse(
        api_version=package_version(),
        ms_markets_version=version("ms-markets"),
        supported_account_families=SUPPORTED_ACCOUNT_FAMILIES,
        supported_asset_classes=SUPPORTED_ASSET_CLASSES,
        request_user_uid=request_user_uid,
        registered_account_count=account_collection.page_info.total_items,
        registered_asset_count=asset_collection.page_info.total_items,
    )
