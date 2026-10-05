from __future__ import annotations

from fastapi import APIRouter

from ..capabilities import capability_summaries
from ..identity import request_user_uid
from ..schemas import CapabilityCatalogResponse, HealthResponse, ProjectConfigurationResponse
from ..services.project_state import get_project_configuration

router = APIRouter(tags=["Project State"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/v1/project-state/capabilities", response_model=CapabilityCatalogResponse)
def capabilities() -> CapabilityCatalogResponse:
    return CapabilityCatalogResponse(capabilities=capability_summaries())


@router.get("/v1/project-state/configuration", response_model=ProjectConfigurationResponse)
def configuration() -> ProjectConfigurationResponse:
    return get_project_configuration(request_user_uid=request_user_uid())
