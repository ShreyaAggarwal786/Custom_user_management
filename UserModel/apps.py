from django.apps import AppConfig


class CustomusermodelConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"

    name = 'UserModel'
    label= "UserModel"

    def ready(self):
        from . import permissions
        import UserModel.signals


