from rest_framework.permissions import BasePermission

from .models import Role


def role_required(*roles):
    """Backend authorization: authenticated user must hold one of `roles`."""

    class _RolePermission(BasePermission):
        message = "Your role does not permit this action."

        def has_permission(self, request, view):
            u = request.user
            return bool(u and u.is_authenticated and u.is_active and u.role in roles)

    _RolePermission.__name__ = "Requires_" + "_".join(roles)
    return _RolePermission


IsAdmin = role_required(Role.ADMIN)
CanOperateStock = role_required(Role.TECHNICIAN, Role.ADMIN)
CanViewDashboard = role_required(Role.AUDITOR, Role.ADMIN)
