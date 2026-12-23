from functools import lru_cache
from pathlib import Path
from typing import Dict, Any
import yaml

PLANS_FILE = (
    Path(__file__).resolve()
    .parents[1] / "policies" / "plans.yaml"
)

@lru_cache(maxsize=1)
def load_plans_catalog() -> Dict[str, Any]:
    if not PLANS_FILE.exists():
        raise RuntimeError(f"Plans file not found: {PLANS_FILE}")

    with open(PLANS_FILE, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    if not isinstance(data, dict) or "plans" not in data:
        raise RuntimeError("Invalid plans.yaml format")

    return data["plans"]


def get_plan_config(plan_code: str) -> Dict[str, Any]:
    plans = load_plans_catalog()
    if plan_code not in plans:
        raise KeyError(f"Unknown plan_code: {plan_code}")
    return plans[plan_code]


def get_plan_quotas(plan_code: str) -> Dict[str, Any]:
    return get_plan_config(plan_code).get("quotas", {})


def get_included_seats_from_plan(plan_code: str) -> int | None:
    quotas = get_plan_quotas(plan_code)
    value = quotas.get("active_users", 1)

    if value == "unlimited":
        return None

    if isinstance(value, int):
        return value

    raise ValueError(f"Invalid active_users quota for plan {plan_code}: {value}")