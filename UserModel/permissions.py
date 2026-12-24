
from rest_framework.permissions import BasePermission
from django.contrib.auth.models import Permission
# from .utils import get_user_role
from django.apps import apps
from django.contrib.contenttypes.models import ContentType

from .models import Profile


# MODEL_NAMES = [
#     "user",
#     "usercontact",
#     "useraddress",
#     "client",
#     "project",
#     "projectmapping",
#     "projecttask",
#     "subtask",
#     "profile",
#     "status",
#     "project_type",
#     "projectattachement",
#     "comment",
# ]


# CUSTOM_ACTIONS = [
#     "partial_update",
#     "mass_update",
#     "mass_delete",
# ]


def get_permission_codename(action):
    if action in [ "add", "view", "change", "delete",] :
        return action
    return None



# def create_custom_permissions(sender, **kwargs):
#     for model in sender.get_models():
#         model_name = model._meta.model_name
#         if model_name not in MODEL_NAMES:
#             continue
#         content_type = ContentType.objects.get_for_model(model)
#         for action in CUSTOM_ACTIONS:
#             codename = f"{action}_{model_name}"
#             Permission.objects.get_or_create(
#                 codename=codename,
#                 content_type=content_type,
#                 defaults={
#                     "name": f"Can {action.replace('_', ' ')} {model_name}"
#                 }
#             )


#         # Delegation permissions:
#         # assign_add_user
#         # assign_view_user
#         # assign_change_user
#         # assign_delete_user
#         # assign_partial_update_user
#         # assign_mass_update_user
#         # assign_mass_delete_user

#         actions = [
#             "add",
#             "view",
#             "change",
#             "delete",
#             *CUSTOM_ACTIONS,
#         ]

#         for action in actions:
#             codename = f"assign_{action}_{model_name}"
#             Permission.objects.get_or_create(
#                 codename=codename,
#                 content_type=content_type,
#                 defaults={
#                     "name": f"Can assign {action} permission for {model_name}"
#                 }
#             )

# post_migrate.connect(
#     create_custom_permissions,
#     dispatch_uid="create_custom_dynamic_permissions"
# )



def get_user_role(user):

    if not user or not user.is_authenticated:
        return None
    try:
        profile= user.profile 
    except Profile.DoesNotExist:
        return None

    if profile and profile.role:
        return profile.role.lower()
    return None


def get_model_permission(model_name, action):
    codename_action = get_permission_codename(action)

    if not codename_action:
        return None

    try:
        model = apps.get_model("UserModel", model_name)
    except LookupError:
        return None

    content_type = ContentType.objects.get_for_model(model)
    codename = f"{codename_action}_{model._meta.model_name}"

    try:
        return Permission.objects.get( codename=codename, content_type=content_type)
    except Permission.DoesNotExist:
        return None


def is_super_admin_related_user(user):
    if not user:
        return False
    if get_user_role(user) == "super admin":
        return True

    if user.created_by:
        if get_user_role(user.created_by) == "super admin":
            return True

    return False


def admin_cannot_access_user(request, target_user):
    return (
        get_user_role(request.user) == "admin"
        and is_super_admin_related_user(target_user)
    )


class DynamicPermission(BasePermission):
    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False

        role = get_user_role(request.user)
        if role == "super admin":
            return True

        if hasattr(view, "get_permission_action"):
            action = view.get_permission_action(request)
        else:
            action = None

        if not action:
            action = {
                "GET": "view",
                "POST": "add",
                "PUT": "change",
                "PATCH": "change",
                "DELETE": "delete",
            }.get(request.method)

        if not action:
            return False

        if hasattr(view, "get_permission_model"):
            model_name = view.get_permission_model(request)
        else:
            model_name = getattr(view, "permission_model", None)

        if not model_name:
            return False


        try:
            profile = request.user.profile
        except Profile.DoesNotExist:
            return False

        if not profile:
            return False
        
        try:
            model = apps.get_model("UserModel", model_name)
        except LookupError:
            return False

        codename = f"{action}_{model._meta.model_name}"

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label="UserModel",
            content_type__model=model._meta.model_name
        ).exists()

