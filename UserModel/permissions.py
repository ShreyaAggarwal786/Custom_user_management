from rest_framework.permissions import BasePermission
from .utils import get_user_role


MODEL_PERMISSIONS = {
    "super admin": {},
    "admin": {},
    "manager": {},
    "team leader": {},
    "developer": {},
}


class DynamicPermission(BasePermission):
    def has_permission(self, request, view):

        role = get_user_role(request.user)

        if not role:
            return False

        model_name = getattr(view, "permission_model", None)

        if not model_name:
            return False

        action = getattr(view, "permission_action", None)

        if not action:
            method_actions = {
                "GET": "view",
                "HEAD": "view",
                "POST": "create",
                "PUT": "update",
                "PATCH": "partial_update",
                "DELETE": "delete",
            }

            action = method_actions.get(request.method)

        if request.method == "OPTIONS":
            return True

        if not action:
            return False

        role_permissions = MODEL_PERMISSIONS.get(role, {})

        model_permissions = role_permissions.get(model_name, {})

        return model_permissions.get(action, False)