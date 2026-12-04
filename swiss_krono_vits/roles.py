from django.core.exceptions import PermissionDenied

LAB = "Лаборант"
DRIVER = "Водій автонавантажувача"
OPERATOR = "Оператор ламінату"
BUSINESS_ROLES = (LAB, DRIVER, OPERATOR)


def has_role(user, role):
    """Technical superuser access never implicitly grants a business role."""
    return bool(user.is_authenticated and user.is_active and user.groups.filter(name=role).exists())


def can_view(user):
    return bool(
        user.is_authenticated
        and user.is_active
        and user.groups.filter(name__in=BUSINESS_ROLES).exists()
    )


def require_role(user, role):
    if not has_role(user, role):
        raise PermissionDenied("Ця дія недоступна для вашої ролі.")
