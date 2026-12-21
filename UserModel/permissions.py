from rest_framework.permissions import BasePermission
from .utils import get_user_role

ACTIONS = [
    "view",
    "create",
    "update",
    "partial_update",
    "delete",
    "mass_update",
    "mass_delete",
]
MODEL_NAMES = [
    "user",
    "profile",
    "status",
    "client",
    "project_type",
    "project",
    "project_attachment",
    "project_mapping",
    "project_task",
    "subtask",
    "comment",
]

def all_permissions():
    return {
        action: True
        for action in ACTIONS
    }


def no_permissions():
    return {
        action: False
        for action in ACTIONS
    }

MODEL_PERMISSIONS = {

    "super admin": {
        model: all_permissions()
        for model in MODEL_NAMES
    },

    "admin": {
        model: all_permissions()
        for model in MODEL_NAMES
    },

    "manager": {
        "profile": {"view": True},
        "status": {"view": True},
        "client": {"view": True},
        "project_type": {"view": True},
        "project": {"view": True},
        "project_attachment": {"view": True, "create": True},
        "project_mapping": {"view": True, "create": True},
        "project_task": {"view": True, "create": True},
        "subtask": {"view": True, "create": True},
        "comment": {"view": True, "create": True},
    },

    "team leader": {
        "status": {"view": True},
        "project": {"view": True},
        "project_attachment": {"view": True, "create": True},
        "project_mapping": {"view": True, "create": True},
        "project_task": {
            "view": True,
            "create": True,
            "update": True,
            "partial_update": True,
        },
        "subtask": {
            "view": True,
            "create": True,
            "update": True,
            "partial_update": True,
        },
        "comment": {"view": True, "create": True},
    },

    "developer": {
        "status": {"view": True},
        "project": {"view": True},
        "project_attachment": {"view": True},
        "project_mapping": {"view": True},
        "project_task": {
            "view": True,
            "partial_update": True,
        },
        "subtask": {
            "view": True,
            "partial_update": True,
        },
        "comment": {"view": True, "create": True},
    },
}

class DynamicPermission(BasePermission):
    def has_permission(self, request, view):
        role = get_user_role(request.user)
        if not role:
            return False

        if request.method == "OPTIONS":
            return True
        
        model_name = getattr(view, "permission_model", None)

        if not model_name:
            return False

        custom_action = getattr(view, "get_permission_action", None)
        action = custom_action(request) if callable(custom_action) else None

        # action = getattr(view, "permission_action", None)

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


        if action not in ACTIONS:
            return False

        return MODEL_PERMISSIONS.get(role, {}).get(
            model_name, {}
        ).get( action, False)

        # role_permissions = MODEL_PERMISSIONS.get(role, {})
        # model_permissions = role_permissions.get(model_name, {})
        # return model_permissions.get(action, False)