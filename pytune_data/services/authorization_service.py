from pytune_data.services.plans_catalog import get_plan_config
from pytune_data.constants.plan_features import (
    FEATURE_DASHBOARD,
    FEATURE_BRANDED_REPORTS,
    FEATURE_MARKETPLACE_LISTINGS,
    FEATURE_TEAM_ACCESS,
)
from pytune_data.constants.organization_permissions import (
    ROLE_PERMISSIONS,
    PERM_VIEW_DASHBOARD,
    PERM_VIEW_LISTINGS,
    PERM_CREATE_LISTING,
    PERM_PUBLISH_LISTING,
    PERM_VIEW_REPORTS,
    PERM_GENERATE_REPORT,
    PERM_RUN_DIAGNOSIS,
    PERM_RUN_TUNER,
    PERM_MANAGE_TEAM,
    PERM_MANAGE_ORGANIZATION_SETTINGS,
)


def has_plan_feature(plan_code: str, feature: str) -> bool:
    plan = get_plan_config(plan_code)
    features = plan.get("features") or {}
    value = features.get(feature, False)
    return value is True or value == "premium"


def has_role_permission(role: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, set())


def is_allowed(
    *,
    plan_code: str,
    role: str,
    feature: str | None = None,
    permission: str | None = None,
) -> bool:
    if feature and not has_plan_feature(plan_code, feature):
        return False

    if permission and not has_role_permission(role, permission):
        return False

    return True


def resolve_capabilities(plan_code: str, role: str) -> dict[str, bool]:
    return {
        "dashboard": is_allowed(
            plan_code=plan_code,
            role=role,
            feature=FEATURE_DASHBOARD,
            permission=PERM_VIEW_DASHBOARD,
        ),
        "view_listings": is_allowed(
            plan_code=plan_code,
            role=role,
            feature=FEATURE_MARKETPLACE_LISTINGS,
            permission=PERM_VIEW_LISTINGS,
        ),
        "create_listing": is_allowed(
            plan_code=plan_code,
            role=role,
            feature=FEATURE_MARKETPLACE_LISTINGS,
            permission=PERM_CREATE_LISTING,
        ),
        "publish_listing": is_allowed(
            plan_code=plan_code,
            role=role,
            feature=FEATURE_MARKETPLACE_LISTINGS,
            permission=PERM_PUBLISH_LISTING,
        ),
        "view_reports": is_allowed(
            plan_code=plan_code,
            role=role,
            feature=FEATURE_BRANDED_REPORTS,
            permission=PERM_VIEW_REPORTS,
        ),
        "generate_report": is_allowed(
            plan_code=plan_code,
            role=role,
            feature=FEATURE_BRANDED_REPORTS,
            permission=PERM_GENERATE_REPORT,
        ),
        "run_diagnosis": is_allowed(
            plan_code=plan_code,
            role=role,
            permission=PERM_RUN_DIAGNOSIS,
        ),
        "run_tuner": is_allowed(
            plan_code=plan_code,
            role=role,
            permission=PERM_RUN_TUNER,
        ),
        "manage_team": is_allowed(
            plan_code=plan_code,
            role=role,
            feature=FEATURE_TEAM_ACCESS,
            permission=PERM_MANAGE_TEAM,
        ),
        "manage_organization_settings": is_allowed(
            plan_code=plan_code,
            role=role,
            feature=FEATURE_TEAM_ACCESS,
            permission=PERM_MANAGE_ORGANIZATION_SETTINGS,
        ),
    }