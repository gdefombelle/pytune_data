from tortoise import fields, models
from pytune_data.models import User
import uuid


class Organization(models.Model):
    id = fields.UUIDField(pk=True, default=uuid.uuid4)

    name = fields.CharField(max_length=255)
    slug = fields.CharField(max_length=255, null=True, unique=True)

    org_type = fields.CharField(max_length=50, null=True)
    # workshop, restoration, retailer, distributor, importer, manufacturer, enterprise, other

    status = fields.CharField(max_length=30, default="active")
    # active, disabled, archived

    owner_user = fields.ForeignKeyField(
        "models.User",
        related_name="owned_organizations",
        null=True,
        on_delete=fields.SET_NULL,
    )

    website = fields.CharField(max_length=500, null=True)
    email = fields.CharField(max_length=255, null=True)
    phone = fields.CharField(max_length=80, null=True)

    country = fields.CharField(max_length=100, null=True)
    address = fields.JSONField(null=True)

    logo_url = fields.CharField(max_length=1000, null=True)

    number_of_sites = fields.IntField(null=True)
    number_of_users_expected = fields.IntField(null=True)

    billing_plan = fields.CharField(max_length=50, default="solo_pro")
    included_seats = fields.IntField(default=1)
    max_seats = fields.IntField(null=True)

    extra_data = fields.JSONField(null=True)

    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "organizations"

    def __str__(self):
        return f"{self.name} ({self.org_type or 'organization'})"


class OrganizationMember(models.Model):
    id = fields.UUIDField(pk=True, default=uuid.uuid4)

    organization = fields.ForeignKeyField(
        "models.Organization",
        related_name="members",
        on_delete=fields.CASCADE,
    )

    user = fields.ForeignKeyField(
        "models.User",
        related_name="organization_memberships",
        on_delete=fields.CASCADE,
    )

    role = fields.CharField(max_length=30, default="technician")
    # owner, admin, technician, viewer

    status = fields.CharField(max_length=30, default="active")
    # invited, active, disabled, removed

    invited_by_user = fields.ForeignKeyField(
        "models.User",
        related_name="organization_member_invites_sent",
        null=True,
        on_delete=fields.SET_NULL,
    )

    joined_at = fields.DatetimeField(null=True)

    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "organization_members"
        unique_together = (("organization", "user"),)

    def __str__(self):
        return f"{self.user_id} in {self.organization_id} as {self.role}"


class OrganizationInvitation(models.Model):
    id = fields.UUIDField(pk=True, default=uuid.uuid4)

    organization = fields.ForeignKeyField(
        "models.Organization",
        related_name="invitations",
        on_delete=fields.CASCADE,
    )

    email = fields.CharField(max_length=255)
    role = fields.CharField(max_length=30, default="technician")

    token = fields.CharField(max_length=255, unique=True)

    status = fields.CharField(max_length=30, default="pending")
    # pending, accepted, expired, cancelled

    invited_by_user = fields.ForeignKeyField(
        "models.User",
        related_name="organization_invitations_sent",
        null=True,
        on_delete=fields.SET_NULL,
    )

    accepted_by_user = fields.ForeignKeyField(
        "models.User",
        related_name="organization_invitations_accepted",
        null=True,
        on_delete=fields.SET_NULL,
    )

    expires_at = fields.DatetimeField(null=True)
    accepted_at = fields.DatetimeField(null=True)

    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "organization_invitations"

    def __str__(self):
        return f"Invite {self.email} to {self.organization_id} ({self.status})" # type: ignore