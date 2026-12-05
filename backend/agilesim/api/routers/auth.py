"""Facilitator accounts: register, login and ``GET /v1/auth/me``."""

from fastapi import APIRouter, status

from agilesim.api.deps import AdminServiceDep, AuthServiceDep, CurrentFacilitator
from agilesim.schemas.auth import LoginRequest, MeOut, RegisterRequest, TokenResponse

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(request: RegisterRequest, service: AuthServiceDep) -> TokenResponse:
    """Create a facilitator account and return an access token."""
    return service.register(request)


@router.post("/login")
def login(request: LoginRequest, service: AuthServiceDep) -> TokenResponse:
    """Exchange e-mail and password for an access token."""
    return service.login(request)


@router.get("/me")
def me(facilitator: CurrentFacilitator, service: AdminServiceDep) -> MeOut:
    """The signed-in facilitator, with whether she may open the administration pages."""
    return service.me(facilitator.id)
