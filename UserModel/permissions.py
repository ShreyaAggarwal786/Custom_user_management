
from rest_framework.permissions import BasePermission
from django.contrib.auth.models import Permission


class DynamicPermission(BasePermission):

    def has_permission(self, request, view):

        if not request.user or not request.user.is_authenticated:
            return False

        role = (
            request.user.profile.role.lower()
            if request.user.profile and request.user.profile.role
            else ""
        )

        # Super Admin has all permissions
        if role == "super admin":
            return True

        # Get custom action, such as PATCH action=delete
        action = None

        if hasattr(view, "get_permission_action"):
            action = view.get_permission_action(request)

        # Normal HTTP method mapping
        if not action:
            method_permissions = {
                "GET": "view",
                "POST": "add",
                "PUT": "change",
                "PATCH": "partial_update",
                "DELETE": "delete",
            }

            action = method_permissions.get(request.method)

        if not action:
            return False

        model_name = getattr(view, "permission_model", None)

        if not model_name:
            return False

        codename = f"{action}_{model_name}"

        if not request.user.profile:
            return False

        return request.user.profile.permissions.filter(
            codename=codename,
            content_type__app_label="UserModel",
            content_type__model=model_name
        ).exists()
