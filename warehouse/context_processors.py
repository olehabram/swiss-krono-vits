"""Navigation permissions are presentation hints; services enforce access."""

from .roles import DRIVER, LAB, OPERATOR, has_role


def navigation(request):
    user = request.user
    roles = [role for role in (LAB, DRIVER, OPERATOR) if has_role(user, role)]
    return {
        "is_lab": LAB in roles,
        "is_driver": DRIVER in roles,
        "is_operator": OPERATOR in roles,
        "business_roles": roles,
        "role_label": " · ".join(roles) or "Без бізнес-ролі",
    }
