import secrets
from datetime import datetime, timedelta, UTC

from pytune_data.models_dir.organization import (
    Organization,
    OrganizationInvitation,
    OrganizationMember,
)
from pytune_data.services.plans_catalog import get_included_seats_from_plan
from pytune_data.constants.organization import (
    ORG_ROLE_OWNER,
    ORG_MEMBER_STATUS_ACTIVE,
    ORG_INVITE_STATUS_PENDING,
    ORG_INVITE_STATUS_ACCEPTED,
)


ENTERPRISE_UNLIMITED_SEATS_FALLBACK = 999999


async def create_organization_for_professional_user(
    user,
    *,
    name: str,
    org_type: str | None = None,
    website: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    country: str | None = None,
    address: dict | None = None,
    logo_url: str | None = None,
    number_of_sites: int | None = None,
    number_of_users_expected: int | None = None,
    extra_data: dict | None = None,
):
    if not getattr(user, "_saved_in_db", False):
        raise TypeError(
            "create_organization_for_professional_user expects a saved Tortoise User instance"
        )

    plan_code = getattr(user, "plan_code", None) or "pro_starter"

    included_seats = get_included_seats_from_plan(plan_code)
    if included_seats is None:
        included_seats = ENTERPRISE_UNLIMITED_SEATS_FALLBACK

    organization = await Organization.create(
        name=name,
        org_type=org_type,
        website=website,
        email=email or user.email,
        phone=phone,
        country=country,
        address=address,
        logo_url=logo_url,
        number_of_sites=number_of_sites,
        number_of_users_expected=number_of_users_expected,
        owner_user=user,
        billing_plan=plan_code,
        included_seats=included_seats,
        extra_data=extra_data,
    )

    membership = await OrganizationMember.create(
        organization=organization,
        user=user,
        role=ORG_ROLE_OWNER,
        status=ORG_MEMBER_STATUS_ACTIVE,
        joined_at=datetime.now(UTC),
    )

    return organization, membership


async def count_active_members(organization_id):
    return await OrganizationMember.filter(
        organization_id=organization_id,
        status=ORG_MEMBER_STATUS_ACTIVE,
    ).count()


async def can_add_active_member(organization: Organization) -> bool:
    active_count = await count_active_members(organization.id)
    return active_count < organization.included_seats


async def get_active_membership_for_user(user_id: int) -> OrganizationMember | None:
    return await OrganizationMember.get_or_none(
        user_id=user_id,
        status=ORG_MEMBER_STATUS_ACTIVE,
    ).prefetch_related("organization")


async def create_organization_invitation(
    *,
    organization: Organization,
    email: str,
    role: str,
    invited_by_user_id=None,
    expires_in_days: int = 7,
):
    token = secrets.token_urlsafe(32)

    invitation = await OrganizationInvitation.create(
        organization=organization,
        email=email.lower().strip(),
        role=role,
        token=token,
        status=ORG_INVITE_STATUS_PENDING,
        invited_by_user_id=invited_by_user_id,
        expires_at=datetime.now(UTC) + timedelta(days=expires_in_days),
    )
    return invitation


async def accept_organization_invitation(
    invitation: OrganizationInvitation,
    user,
):
    existing = await OrganizationMember.get_or_none(
        organization=invitation.organization,
        user=user,
    )

    if existing:
        if existing.status != ORG_MEMBER_STATUS_ACTIVE:
            existing.status = ORG_MEMBER_STATUS_ACTIVE
            existing.joined_at = existing.joined_at or datetime.now(UTC)
            await existing.save()

        invitation.status = ORG_INVITE_STATUS_ACCEPTED
        invitation.accepted_by_user = user
        invitation.accepted_at = datetime.now(UTC)
        await invitation.save()

        return existing

    member = await OrganizationMember.create(
        organization=invitation.organization,
        user=user,
        role=invitation.role,
        status=ORG_MEMBER_STATUS_ACTIVE,
        joined_at=datetime.now(UTC),
        invited_by_user=invitation.invited_by_user,
    )

    invitation.status = ORG_INVITE_STATUS_ACCEPTED
    invitation.accepted_by_user = user
    invitation.accepted_at = datetime.now(UTC)
    await invitation.save()

    return member