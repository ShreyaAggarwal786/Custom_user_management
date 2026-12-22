from rest_framework.permissions import BasePermission
from .utils import get_user_role
import json
from pathlib import Path
from django.conf import settings
from datetime import datetime, timezone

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
    # "project_attachment",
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
        "user": {
            "view": True,
            "update": True,
            "partial_update": True,
        },
        "profile": {"view": True},
        "status": {"view": True},
        "client": {"view": True},
        "project_type": {"view": True},
        "project": {
            "view": True,
            "update": True,
            "partial_update": True,
        },
        "project_mapping": {
            "view": True,
            "create": True,
            "update": True,
            "partial_update": True,
        },
        "project_task": {
            "view": True,
            "create": True,
            "update": True,
            "partial_update": True,
            "delete": True,
        },
        "subtask": {
            "view": True,
            "create": True,
            "update": True,
            "partial_update": True,
            "delete": True,
        },
        "comment": {
            "view": True,
            "create": True,
            "update": True,
            "partial_update": True,
            "delete": True,
        },
    },

    "team leader": {
        "user": {
            "view": True,
            "update": True,
            "partial_update": True,
        },
        "status": {"view": True},
        "project": {"view": True},
        "project_mapping": {"view": True, "create": True,"update": True,"partial_update": True},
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
        "user": {
            "view": True,
            "update": True,
            "partial_update": True,
        },
        "status": {"view": True},
        "project": {"view": True},
        "project_mapping": {"view": False},
        "project_task": {"view": True, "partial_update": True},
        "subtask": {"view": True, "partial_update": True},
        "comment": {"view": True, "create": True},
    },
    
}
for role_permissions in MODEL_PERMISSIONS.values():

    for model_name in MODEL_NAMES:

        role_permissions.setdefault( model_name, no_permissions())

        for action in ACTIONS:

            role_permissions[model_name].setdefault( action,  False )



PERMISSION_FILE = Path(settings.BASE_DIR) / "permissions.json"


def load_permission_data():

    if not PERMISSION_FILE.exists():

        return {
            "permissions": {},
            "history": []
        }

    with open(PERMISSION_FILE, "r", encoding="utf-8") as file:
        return json.load(file)


def save_permission_data(data):

    with open(PERMISSION_FILE, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=4)



def get_effective_permissions(role):

    role = role.lower()

    permissions = {
        model: actions.copy()
        for model, actions in MODEL_PERMISSIONS.get(
            role, {}
        ).items()
    }

    data = load_permission_data()

    custom_permissions = data.get(
        "permissions", {}
    ).get(role, {})

    for model, actions in custom_permissions.items():

        permissions.setdefault( model,  no_permissions() )

        permissions[model].update(actions)

    return permissions



def validate_permissions(new_permissions):

    if not isinstance(new_permissions, dict):
        return False

    if not new_permissions:
        return False

    for action, value in new_permissions.items():

        if action not in ACTIONS:
            return False

        if not isinstance(value, bool):
            return False

    return True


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

        permissions = get_effective_permissions(role)
        return permissions.get(
            model_name, {}
        ).get(action, False)

        # return permissions.get(role, {}).get(
        #     model_name, {}
        # ).get( action, False)

