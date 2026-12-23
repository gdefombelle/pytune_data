PERM_VIEW_DASHBOARD = "view_dashboard"
PERM_VIEW_LISTINGS = "view_listings"
PERM_CREATE_LISTING = "create_listing"
PERM_PUBLISH_LISTING = "publish_listing"
PERM_VIEW_REPORTS = "view_reports"
PERM_GENERATE_REPORT = "generate_report"
PERM_RUN_DIAGNOSIS = "run_diagnosis"
PERM_RUN_TUNER = "run_tuner"
PERM_MANAGE_TEAM = "manage_team"
PERM_MANAGE_ORGANIZATION_SETTINGS = "manage_organization_settings"

ROLE_PERMISSIONS = {
    "owner": {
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
    },
    "admin": {
        PERM_VIEW_DASHBOARD,
        PERM_VIEW_LISTINGS,
        PERM_CREATE_LISTING,
        PERM_PUBLISH_LISTING,
        PERM_VIEW_REPORTS,
        PERM_GENERATE_REPORT,
        PERM_RUN_DIAGNOSIS,
        PERM_RUN_TUNER,
        PERM_MANAGE_TEAM,
    },
    "technician": {
        PERM_VIEW_DASHBOARD,
        PERM_VIEW_REPORTS,
        PERM_GENERATE_REPORT,
        PERM_RUN_DIAGNOSIS,
        PERM_RUN_TUNER,
    },
    "viewer": {
        PERM_VIEW_DASHBOARD,
        PERM_VIEW_REPORTS,
    },
}