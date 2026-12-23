from typing import Any, Optional
from pydantic import BaseModel, EmailStr


class OrganizationCreatePayload(BaseModel):
    name: str
    org_type: Optional[str] = None
    website: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    country: Optional[str] = None
    address: Optional[dict[str, Any]] = None
    logo_url: Optional[str] = None
    number_of_sites: Optional[int] = None
    number_of_users_expected: Optional[int] = None
    extra_data: Optional[dict[str, Any]] = None


class OrganizationInvitePayload(BaseModel):
    email: EmailStr
    role: str = "technician"


class OrganizationMemberRoleUpdatePayload(BaseModel):
    role: str


class OrganizationUpdatePayload(BaseModel):
    name: Optional[str] = None
    org_type: Optional[str] = None
    website: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    country: Optional[str] = None
    address: Optional[dict[str, Any]] = None
    logo_url: Optional[str] = None
    number_of_sites: Optional[int] = None
    number_of_users_expected: Optional[int] = None
    extra_data: Optional[dict[str, Any]] = None