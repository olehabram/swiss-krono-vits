"""Navigation permissions are presentation hints; services enforce access."""

from .roles import DRIVER, LAB, OPERATOR


def navigation(request):
    user = request.user
    assigned = (
        set(user.groups.values_list("name", flat=True))
        if user.is_authenticated and user.is_active
        else set()
    )
    roles = [role for role in (LAB, DRIVER, OPERATOR) if role in assigned]
    return {
        "is_lab": LAB in roles,
        "is_driver": DRIVER in roles,
        "is_operator": OPERATOR in roles,
        "business_roles": roles,
        "role_label": " · ".join(roles) or "Без бізнес-ролі",
    }
