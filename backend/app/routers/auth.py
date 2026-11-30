"""Admin authentication endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.deps import require_admin
from app.models import Admin
from app.schemas import AdminLogin, AdminOut, TokenResponse
from app.security import create_access_token, verify_password

router = APIRouter(prefix="/auth", tags=["admin-auth"])


@router.post("/login", response_model=TokenResponse)
async def login(payload: AdminLogin, db: AsyncSession = Depends(get_db)) -> TokenResponse:
    result = await db.execute(select(Admin).where(Admin.email == payload.email.lower()))
    admin = result.scalar_one_or_none()
    if admin is None or not admin.is_active or not verify_password(payload.password, admin.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    return TokenResponse(access_token=create_access_token(str(admin.id)))


@router.get("/me", response_model=AdminOut)
async def me(admin: Admin = Depends(require_admin)) -> AdminOut:
    return AdminOut(
        id=str(admin.id),
        email=admin.email,
        is_active=admin.is_active,
        created_at=admin.created_at,
    )
