import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

from django.contrib.auth.models import  Permission
from django.contrib.contenttypes.models import ContentType
from rest_framework.permissions import BasePermission
from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import User,UserContact
VERIFY= "verify"
PASSWORD_RESET = "password_reset"

OTP_REQUEST_LIMIT= 3
OTP_LIMIT_WINDOW_HOURS= 12
OTP_LIMIT_MESSAGE= (
    "You have exceeded the maximum number of OTP requests. "
    "Please try again after 12 hours. "
)


def _mail(user, subject,body):
    primary_email = user.contacts.filter(is_primary=True).exclude( email__isnull=True).exclude(email="").values_list("email", flat=True).first()

    if not primary_email:
        raise ValidationError({
            "email": "Primary email is not configured for this user."
        })
    send_mail(
        subject,
        f"Hi {user.first_name or user.username}, \n\n{body}",
        settings.DEFAULT_FROM_EMAIL,
        [primary_email],
        fail_silently= False,
    )

def send_welcome_email(user):
    _mail(
        user,
        "Welcome to our platform",
        "Your account has been created successfully. \n\n Thank you for joining us.",
    )
def generate_code():
    return  f"{secrets.randbelow(1_000_000):06d}"

def _hash(user_id,purpose,code):
    msg= f"{user_id}: {purpose}:{code}".encode()
    return hmac.new(
        settings.SECRET_KEY.encode(),
        msg,
        hashlib.sha256,
    ).hexdigest()


def send_otp(user,purpose):

    if purpose not in (VERIFY, PASSWORD_RESET):
        raise ValidationError("OTP is valid for OTP verification or password reset.")
    now= timezone.now()
    window= timedelta(hours=OTP_LIMIT_WINDOW_HOURS)

    with transaction.atomic():
        locked= User.objects.select_for_update().get(pk=user.pk)

        request_timestamps=[]

        for timestamp in (locked.otp_request_timestamps or []):
            timestamp = datetime.fromisoformat(timestamp)

            if timezone.is_naive(timestamp):
                timestamp = timezone.make_aware(timestamp)

            if timestamp >= now - window:
                request_timestamps.append(timestamp.isoformat())

        
        if len(request_timestamps) >= OTP_REQUEST_LIMIT:

            earliest_request = datetime.fromisoformat(request_timestamps[0])
            retry_time = earliest_request + window
            retry_time = timezone.localtime(retry_time).strftime("%d %b %Y, %H:%M")
            raise ValidationError({
                "detail": (
                    f"{OTP_LIMIT_MESSAGE} "
                    f"You can request a new OTP after {retry_time}."
                )
            })

        code = generate_code()
        otp_data = {
            "hash": _hash(locked.pk, purpose, code),
            "purpose": purpose,
            "created_at": now.isoformat(),
        }

        subject = (
            "Your verification code"
            if purpose == VERIFY
            else "Your password reset code"
        )

        _mail(
            locked,
            subject,
            f"Your OTP is {code}. "
            f"It expires in {settings.OTP_EXPIRY_MINUTES} minutes.",
        )

        request_timestamps.append(now.isoformat())

        locked.otp_code = otp_data
        locked.otp_request_timestamps = request_timestamps

        locked.save(
            update_fields=[
                "otp_code",
                "otp_request_timestamps",
            ]
        )

        cache.set(
            f"otp_attempts:{locked.pk}",
            0,
            timeout=settings.OTP_EXPIRY_MINUTES * 60,
        )

def _clear_otp(user):
    user.otp_code = {}
    user.save(update_fields=["otp_code"])
    cache.delete(f"otp_attempts:{user.pk}")


def verify_otp(user, code, purpose):

    if purpose not in (VERIFY, PASSWORD_RESET):
        raise ValidationError("OTP is valid for OTP verification and to reset password.")

    with transaction.atomic():
        locked = User.objects.select_for_update().get(pk=user.pk)
        otp_data = locked.otp_code

        if (
            not isinstance(otp_data, dict)
            or not otp_data.get("hash")
            or otp_data.get("purpose") != purpose
        ):
            raise ValidationError(
                "No active OTP. Please request a new one."
            )

        created_at = datetime.fromisoformat(otp_data["created_at"])
        if timezone.is_naive(created_at):
            created_at = timezone.make_aware(created_at)
        expires_at = created_at + timedelta(
            minutes=settings.OTP_EXPIRY_MINUTES
        )

        now = timezone.now()

        if now >= expires_at:
            _clear_otp(locked)
            raise ValidationError("OTP has expired. Please request a new one.")

        attempt_key = f"otp_attempts:{locked.pk}"
        attempts = cache.get(attempt_key, 0)

        if attempts >= settings.OTP_MAX_ATTEMPTS:
            _clear_otp(locked)

            raise ValidationError( "Maximum incorrect OTP attempts exceeded. Please request a new OTP.")

        entered_hash = _hash(locked.pk,purpose,code,)


        if not hmac.compare_digest(otp_data["hash"], entered_hash,):
            attempts += 1

            if attempts >= settings.OTP_MAX_ATTEMPTS:
                _clear_otp(locked)
                raise ValidationError(
                    "Maximum incorrect OTP attempts exceeded. This OTP is no longer valid. Please request a new OTP.")

            remaining_time = max(1,int((expires_at - now).total_seconds()),)

            cache.set(attempt_key, attempts, timeout=remaining_time,)
            raise ValidationError("Invalid OTP.")

        _clear_otp(locked)



def get_user_role(user):
    if not user or not user.is_authenticated:
        return None
    if user.profile and user.profile.role:
        return user.profile.role.lower()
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


def has_current_project_access(user, project):
    from .models import ProjectMapping, ProjectTask, SubTask

    if not user or not project or project.is_deleted:
        return False

    role = get_user_role(user)

    if role in ["super admin" ,"admin"]:
        return True

    if role == "manager":
        return project.manager_id == user.id

    mapping = ProjectMapping.objects.filter(
        project=project,
        assigned_to=user
    ).first()

    if not mapping:
        return False

    if role == "team leader":
        return True

    if role != "developer":
        return False

    assigner_ids = []
    if mapping:
        mapping_assigner = (mapping.assigned_by or {}).get(str(user.id))

        if mapping_assigner:
            assigner_ids.append(mapping_assigner)

    task_assigners = ProjectTask.objects.filter(
        project=project,
        assign_to=user,
        is_deleted=False,
        assign_by__isnull=False
    ).values_list("assign_by_id", flat=True)

    subtask_assigners = SubTask.objects.filter(
        task__project=project,
        assign_to=user,
        is_deleted=False,
        task__is_deleted=False,
        assign_by__isnull=False
    ).values_list("assign_by_id", flat=True)

    assigner_ids.extend(task_assigners)
    assigner_ids.extend(subtask_assigners)

    for assigner_id in set(assigner_ids):
        assigner = User.objects.select_related("profile").filter(
            id=assigner_id,
            status="active"
        ).first()

        if not assigner:
            continue

        assigner_role = get_user_role(assigner)

        if (
            assigner_role == "manager"
            and project.manager_id == assigner.id
        ):
            return True

        if (
            assigner_role == "team leader"
            and ProjectMapping.objects.filter(
                project=project,
                assigned_to=assigner
            ).exists()
        ):
            return True

    return False


def get_primary_email(user):
    if user is None:
        return None

    return UserContact.objects.filter(
        user=user,
        is_primary=True
    ).exclude(
        email__isnull=True
    ).exclude(
        email=""
    ).values_list("email", flat=True).first()



#Issue Email
def send_issue_email(issue):
    developer= None
    if issue.task:
        developer= issue.task.assign_to
    elif issue.subtask:
        developer= issue.subtask.assign_to
    if not developer:
        return
    primary_email= get_primary_email(developer)
    if not primary_email:
        return

    
    subject = f"New Issue Raised: {issue.title}"

    message= f"""
Hello {developer.first_name} {developer.last_name or 'Developer'},


A new issue has been assigned to you.


Issue Details:

Title: {issue.title}
Description: {issue.description or 'Not Provided'}
Status: {issue.issue_status.status if issue.issue_status else "Not Assigned"}
Priority: {issue.priority.priority_name}

please check the issue.

Thank You.
"""
    send_mail(
        subject=subject,
        message=message,
        from_email= settings.DEFAULT_FROM_EMAIL,
        recipient_list=[primary_email],
        fail_silently=True
    )


