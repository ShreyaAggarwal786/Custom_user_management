from django.shortcuts import get_object_or_404
from django.conf import settings
from rest_framework.views  import APIView
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError, PermissionDenied
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from django.db import transaction
from django.db.models import Q
from .utils import has_current_project_access
from django.core.mail import send_mail
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.db.models.deletion import ProtectedError
from .models import  User,UserContact, UserAddress, Client,Status, Project,Project_Type, ProjectAttachement,ProjectMapping, Profile, ProjectTask,SubTask, Comment
from .serializers import(
    UserCreateSerializer,UserSerializer,UserUpdateSerializer,ProfileSerializer,
    StatusSerializer,ForgotPasswordSerializer,ResetPasswordSerializer,
    SendOTPSerializer,VerifyOTPSerializer,LoginSerializer,
    ClientSerializer,ProjectSerializer,ProjectAttachementSerializer,ProjectMappingSerializer,SubTaskSerializer,
    ProjectTypeSerializer,ProjectTaskSerializer,CommentSerializer,
)

from .utils import(PASSWORD_RESET, VERIFY, send_otp, send_welcome_email, verify_otp,get_user_role,is_super_admin_related_user,admin_cannot_access_user,)

import json

class Pagination(PageNumberPagination):
    page_size=10
    page_size_query_param= "page_size"
    max_page_size=100


DEFAULT_STATUSES = [
    "Inprogress",
    "Completed",
    "Pending",
    "Inactive",
    "Active",
    "On Hold",
    "Cancelled"
]
class StatusListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        # Status.objects.update(is_default=False)
        for value in DEFAULT_STATUSES:
            status_obj = Status.objects.filter(status__iexact=value).first()
            if status_obj:
                if not status_obj.is_default:
                    status_obj.is_default = True
                    status_obj.save(update_fields=['is_default'])
            else:
                Status.objects.create(status=value,is_default=True)

    def get(self, request):
        role = get_user_role(request.user)
        if role not in ['super admin', 'admin', 'manager']:
            return Response({"detail": "You do not have permission to access statuses."},status=status.HTTP_403_FORBIDDEN)
        statuses = Status.objects.all().order_by("id")
        status_id = request.query_params.get("status_id", "").strip()
        status_value = request.query_params.get("status", "").strip()
        is_default = request.query_params.get("is_default", "").strip().lower()
        if status_id:
            if not status_id.isdigit():
                return Response({"status_id": "Enter a valid status ID."},status=status.HTTP_400_BAD_REQUEST)
            statuses = statuses.filter(id=int(status_id))
        if status_value:
            statuses = statuses.filter(status__icontains=status_value)
        if is_default:
            if is_default not in ["true", "false"]:
                return Response({"is_default": "Only true or false is allowed."},status=status.HTTP_400_BAD_REQUEST)
            statuses = statuses.filter( is_default=(is_default == "true"))
        serializer = StatusSerializer(statuses,many=True,context={"request": request})
        return Response({ "count": statuses.count(),"result": serializer.data}, status=status.HTTP_200_OK)

    def post(self, request):
        role = get_user_role(request.user)
        if role not in ['super admin', 'admin', 'manager']:
            return Response({"detail": "You do not have permission to create statuses."}, status=status.HTTP_403_FORBIDDEN)
        serializer = StatusSerializer(data=request.data,context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save(created_by=request.user,is_default=(role in ["super admin", "admin"]))
        return Response(serializer.data,status=status.HTTP_201_CREATED)
    
class StatusDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get_object(self, id):
        return get_object_or_404(Status, pk=id)

    def get(self, request, id):
        role = get_user_role(request.user)
        if role not in ['super admin', 'admin', 'manager']:
            return Response({"detail": "You do not have permission to access statuses."},status=status.HTTP_403_FORBIDDEN)
        status_obj = self.get_object(id)
        serializer = StatusSerializer(status_obj, context={"request": request})
        return Response(serializer.data)

    def put(self, request, id):
        return self._update(request, id, partial=False)

    def patch(self, request, id):
        return self._update(request, id, partial=True)

    def _update(self, request, id, partial):
        status_obj = self.get_object(id)
        role = get_user_role(request.user)
        if role not in ['super admin', 'admin', 'manager']:
            return Response({"detail": "You do not have permission to update statuses."},status=status.HTTP_403_FORBIDDEN)
        # if status_obj.is_default:
        #     return Response({"detail": "Default status cannot be modified."},status=status.HTTP_400_BAD_REQUEST)
        
        creator_role = (get_user_role(status_obj.created_by)if status_obj.created_by else "")
        if role == "admin" and creator_role == "super admin":
            return Response({"detail": "Admin cannot update Super Admin-created data."},status=status.HTTP_403_FORBIDDEN)
        if role == "manager" and creator_role in ["super admin", "admin"]:
            return Response({"detail": "Manager cannot update Admin or Super Admin-created data."},status=status.HTTP_403_FORBIDDEN)

        serializer = StatusSerializer(status_obj,data=request.data,partial=partial,context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request, id):
        status_obj = self.get_object(id)
        role = get_user_role(request.user)

        if role not in ['super admin', 'admin', 'manager']:
            return Response({"detail": "You do not have permission to delete statuses."},status=status.HTTP_403_FORBIDDEN)
        # if status_obj.is_default:
        #     return Response({"detail": "Default status cannot be deleted."},status=status.HTTP_400_BAD_REQUEST)
        creator_role = (get_user_role(status_obj.created_by)if status_obj.created_by else "")
        if role == "admin" and creator_role == "super admin":
            return Response({"detail": "Admin cannot delete Super Admin-created data."},status=status.HTTP_403_FORBIDDEN)
        if role == "manager" and creator_role in ["super admin", "admin"]:
            return Response({"detail": "Manager cannot delete Admin or Super Admin-created data."},status=status.HTTP_403_FORBIDDEN)
        try:
            status_obj.delete()
        except ProtectedError:
            return Response({"detail": "This status is being used in a project, task or subtask and cannot be deleted."},status=status.HTTP_400_BAD_REQUEST)

        return Response({"detail": "Status deleted successfully."},status=status.HTTP_200_OK)

class UserListCreateView(APIView):
    permission_classes=[IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self,request):
        users=User.objects.order_by('id')
        role = get_user_role(request.user)
        if role not in ["super admin", "admin"]:
            users = users.filter(id=request.user.id)

        # if role == "admin":
        #     users = users.exclude(profile__role__iexact="Super Admin").exclude(
        #         created_by__profile__role__iexact="Super Admin")
        # elif role != "super admin":
        #     users = users.filter(id=request.user.id)


        search = request.query_params.get("search", "").strip()
        if search:
            for word in search.split():
                users = users.filter(
                    Q(username__icontains=word) |Q(contacts__email__icontains=word) |
                    Q(first_name__icontains=word) |Q(last_name__icontains=word) |
                    Q(contacts__phone__icontains=word) |Q(profile__role__icontains=word)
                )
    # Individual filters
        first_name = request.query_params.get("first_name", "").strip()
        last_name = request.query_params.get("last_name", "").strip()
        email = request.query_params.get("email", "").strip()
        profile = request.query_params.get("profile", "").strip()
        phone = request.query_params.get("phone", "").strip()
        username = request.query_params.get("username", "").strip()
        gender = request.query_params.get("gender", "").strip()
        is_superuser = request.query_params.get("is_superuser", "").strip().lower()
        profile_id = request.query_params.get("profile_id", "").strip()
        role = request.query_params.get("role", "").strip()
        is_default = request.query_params.get("is_default", "").strip().lower()

        if first_name:
            users = users.filter(first_name__icontains=first_name)

        if last_name:
            users = users.filter(last_name__icontains=last_name)

        if email:
            users = users.filter(contacts__contact_type=UserContact.ContactType.EMAIL, contacts__email__icontains=email)

        if profile.lower() == "null":
            return Response({"detail": "Invalid URL parameter."},status=status.HTTP_400_BAD_REQUEST)
        if profile:
            users = users.filter(profile__role__iexact=profile)

        if phone:
            users = users.filter(contacts__contact_type=UserContact.ContactType.PHONE, contacts__phone__icontains=phone)

        if username:
            users = users.filter(username__icontains=username)

        if gender:
            users = users.filter(gender__iexact=gender)

        if is_superuser:
            if is_superuser not in ["true", "false"]:
                return Response({"is_superuser": "Only true or false is allowed."},status=status.HTTP_400_BAD_REQUEST)
            users = users.filter(is_superuser=(is_superuser == "true"))

        if profile_id:
            if not profile_id.isdigit():
                return Response({"profile_id": "Enter a valid profile ID."},status=status.HTTP_400_BAD_REQUEST)
            users = users.filter(profile_id=int(profile_id))

        if role:
            users = users.filter(profile__role__iexact=role)

        if is_default:
            if is_default not in ["true", "false"]:
                return Response({"is_default": "Only true or false is allowed."},status=status.HTTP_400_BAD_REQUEST)
            users = users.filter(profile__is_default=(is_default == "true"))

        status_value= request.query_params.get("status","").strip()
        if status_value:                                                     # NAYA
            users= users.filter(status__iexact=status_value)
        else:
            users= users.exclude(status=User.Status.INACTIVE)

        users = users.distinct()
        paginator= Pagination()
        page= paginator.paginate_queryset(users, request,view=self)
        serializer= UserSerializer(page,  many=True, context={"request":request})
        return paginator.get_paginated_response(serializer.data)

    def post(self, request):
        role = get_user_role(request.user)

        if role not in ["super admin", "admin"]:
            return Response({"detail": "Only Super Admin and Admin can create users."},status=status.HTTP_403_FORBIDDEN)

        data = request.data.copy()
        for field in ["contacts", "addresses"]:
            value = data.get(field)

            if isinstance(value, str):
                try:
                    data[field] = json.loads(value)
                except (TypeError, json.JSONDecodeError):
                    return Response({field: "Enter valid JSON."},status=status.HTTP_400_BAD_REQUEST)
            
        serializer= UserCreateSerializer(data= data, context={"request":request})
        serializer.is_valid(raise_exception=True)
        if role == "admin":
            selected_profile = serializer.validated_data.get("profile")

            if selected_profile and selected_profile.role.lower() in ["super admin","admin"]:
                return Response({"profile": "Admin cannot create a Super Admin or admin users."}, status=status.HTTP_403_FORBIDDEN)
        
        with transaction.atomic():
            user= serializer.save(created_by=request.user)

        try:
            send_welcome_email(user)
        except Exception:
            print("Welcome email failed")
        return Response(UserSerializer(user, context={"request":request}).data, status=status.HTTP_201_CREATED)
    
    
class UserDetailView(APIView):
    permission_classes=[IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_object(self,id):
        return get_object_or_404(User, pk=id)

    def get(self,request,id):
        user= self.get_object(id)
        role = get_user_role(request.user)

        if role not in ["super admin", "admin"] and user.id != request.user.id:
            return Response({"detail": "You can only access your own data."},status=status.HTTP_403_FORBIDDEN)
        
        # has_admin_access=(
        #     request.user.profile is not None and
        #     request.user.profile.role.lower() in ['super admin','admin']
        # )
        # if not has_admin_access and user.id != request.user.id:
        #     return Response({"detail": "you can only access your own data."},status=status.HTTP_403_FORBIDDEN)
        
        if user.status == User.Status.INACTIVE:
            return Response({"detail": "User is deleted."}, status=status.HTTP_400_BAD_REQUEST)
        serializer= UserSerializer(user, context={"request": request})
        return Response(serializer.data)

    def put(self,request,id):
        return self._update(request,id,partial=False)

    def patch(self,request,id):
        action = request.data.get("action", "").lower()
        if action == "delete":
            if (
                request.user.profile is None or
                request.user.profile.role.lower() not in ["super admin", "admin"]
            ):
                return Response({"detail": "you does not have permission to  delete users."},status=status.HTTP_403_FORBIDDEN)
            
            user = self.get_object(id)
            if admin_cannot_access_user(request, user):
                return Response({"detail": "Admin cannot delete Super Admin data."},status=status.HTTP_403_FORBIDDEN)
            
            if user.status == User.Status.INACTIVE:
                return Response({"detail": "User is already deleted."},status=status.HTTP_400_BAD_REQUEST)
            
            user.status = User.Status.INACTIVE
            user.modified_by = request.user
            user.modified_at = timezone.now()
            user.save(update_fields=["status", "modified_by", "modified_at"])
            return Response({"detail": "User deleted successfully."}, status=status.HTTP_200_OK)
        return self._update(request,id,partial=True)

    def _update(self, request, id, partial):
        user = self.get_object(id)
        if user.status == User.Status.INACTIVE:
            return Response({"detail": "User is deleted."},status=status.HTTP_400_BAD_REQUEST)
        # if admin_cannot_access_user(request, user):
        #     return Response({"detail": "Admin cannot update Super Admin data."},status=status.HTTP_403_FORBIDDEN)
            
        # has_admin_access=(
        #     request.user.profile is not None and 
        #     request.user.profile.role.lower() in['super admin','admin']
        # )
        # if not has_admin_access and user.id != request.user.id:
        #     return Response({"detail": "you can only modify your own data."},status=status.HTTP_403_FORBIDDEN)

        # if not has_admin_access and "profile" in request.data:
        #     return Response({"detail": "You cannot change your own profile."},status=status.HTTP_403_FORBIDDEN)
        role = get_user_role(request.user)

        if role not in ["super admin", "admin"]:
            if user.id != request.user.id:
                return Response({"detail": "You can only update your own data."},status=status.HTTP_403_FORBIDDEN)

            restricted_fields = {
                "profile": "You are not allowed to update profile.",
                "password": "You are not allowed to update password.",
                "status": "You are not allowed to update status."
            }
            errors = {
                field: message
                for field, message in restricted_fields.items()
                if field in request.data
            }
            if errors:
                return Response(errors, status=status.HTTP_400_BAD_REQUEST)
            
            # return Response({"detail": "You does not have permission."},status=status.HTTP_403_FORBIDDEN)
        if admin_cannot_access_user(request, user):
            return Response( {"detail": "Admin cannot update Super Admin data or Super Admin-created data."},status=status.HTTP_403_FORBIDDEN)
        if "password" in request.data:
            if (
                request.user.profile is None or
                request.user.profile.role.lower() not in ["super admin", "admin"]
            ):
                return Response({"detail": "you do not have permission to update password."},status=status.HTTP_403_FORBIDDEN)

        data = request.data.copy()

        for field in ["contacts", "addresses"]:
            if field in data and isinstance(data[field], str):
                try:
                    data[field] = json.loads(data[field])
                except  json.JSONDecodeError:
                    return Response({field: "Enter valid JSON."},status=status.HTTP_400_BAD_REQUEST)
                
                    # return Response(
                    #     {field: f"Invalid JSON at line {exc.lineno}, column {exc.colno}."},
                    #     status=status.HTTP_400_BAD_REQUEST
                    # )
        
        serializer= UserUpdateSerializer(user, data=data, partial=partial, context={"request": request})
        serializer.is_valid(raise_exception=True)

        if role == "admin":
            selected_profile = serializer.validated_data.get("profile")

            if selected_profile and selected_profile.role.lower() == "super admin":
                return Response({"profile": "Admin cannot assign the Super Admin role."},status=status.HTTP_403_FORBIDDEN)
        
        password_updated = bool(serializer.validated_data.get("password"))
        user = serializer.save(modified_by=request.user,modified_at=timezone.now())
        if password_updated:
            return Response({"detail": "Password is updated."},status=status.HTTP_200_OK)
        return Response(UserSerializer(user, context={"request":request}).data)

#     def delete(self, request, id):
#         user = self.get_object(id)

#         if user.status == User.Status.INACTIVE:
#             return Response({"detail": "User is deleted."},status=status.HTTP_400_BAD_REQUEST)

#         role = get_user_role(request.user)
#         if role not in ["super admin", "admin"]:
#             return Response( {"detail": "Only Super Admin and Admin can delete contacts or addresses."},status=status.HTTP_403_FORBIDDEN)
#         if admin_cannot_access_user(request, user):
#             return Response({"detail": "Admin cannot delete Super Admin data."},status=status.HTTP_403_FORBIDDEN)

#         # emails = request.data.get("emails", [])
#         # phones = request.data.get("phones", [])
#         contact_ids = request.data.get("contact_ids", [])
#         address_ids = request.data.get("address_ids", [])

#         if not isinstance(contact_ids, list):
#             raise ValidationError({"contact_ids": "Must be lists."})
#         if not isinstance(address_ids, list):
#             raise ValidationError({ "address_ids": "Must be a list."})
        

#         if not contact_ids and not address_ids:
#             return Response({"detail": "At least one contact ID or address ID is required."}, status=status.HTTP_400_BAD_REQUEST)

#         for field, ids in [("contact_ids", contact_ids), ("address_ids", address_ids)]:

#             if any(
#                 isinstance(item, bool) or not isinstance(item, int) or item <= 0
#                 for item in ids
#             ):
#                 return Response({field: "IDs must be positive integers."}, status=status.HTTP_400_BAD_REQUEST)

#             if len(ids) != len(set(ids)):
#                 return Response( {field: "Duplicate IDs are not allowed."}, status=status.HTTP_400_BAD_REQUEST)

#         with transaction.atomic():

#             contacts = UserContact.objects.filter(user=user)

#             selected_contacts = contacts.filter(id__in=contact_ids)

#             if selected_contacts.count() != len(contact_ids):
#                 return Response( {"ids": "Invalid contact IDs."}, status=status.HTTP_400_BAD_REQUEST)

#             email_ids = list(selected_contacts.filter(contact_type=UserContact.ContactType.EMAIL).values_list("id", flat=True) )
#             phone_ids = list(selected_contacts.filter( contact_type=UserContact.ContactType.PHONE).values_list("id", flat=True))

#             remaining_emails = contacts.filter(contact_type=UserContact.ContactType.EMAIL).exclude(id__in=email_ids)

#             if email_ids and not remaining_emails.exists():
#                 return Response( {"ids": "At least one email must remain for login."}, status=status.HTTP_400_BAD_REQUEST
# )

#             address_queryset = UserAddress.objects.filter(user=user)

#             selected_addresses = address_queryset.filter(id__in=address_ids)

#             if selected_addresses.count() != len(address_ids):
#                 return Response({"addresses": "Invalid address IDs."},status=status.HTTP_400_BAD_REQUEST)

#             if contact_ids:
#                 selected_contacts.delete()
#             if address_ids:
#                 selected_addresses.delete()

#             if email_ids:
#                 remaining_emails = UserContact.objects.filter(user=user,contact_type=UserContact.ContactType.EMAIL)
#                 if not remaining_emails.filter(is_primary=True).exists():
#                     primary_email = remaining_emails.order_by("id").first()

#                     if primary_email:
#                         primary_email.is_primary = True
#                         primary_email.save(update_fields=["is_primary"])
            
#                 primary_email = remaining_emails.filter(is_primary=True).first()
#                 if primary_email:
#                     user.email = primary_email.email
#                     user.save(update_fields=["email"])

#             if phone_ids:
#                 remaining_phones = UserContact.objects.filter(user=user,contact_type=UserContact.ContactType.PHONE )
#                 if not remaining_phones.filter(is_primary=True).exists():
#                     primary_phone = remaining_phones.order_by("id").first()

#                     if primary_phone:
#                         primary_phone.is_primary = True
#                         primary_phone.save(update_fields=["is_primary"])
                        
#         # if not emails and not phones and not addresses:
#         #     return Response({"detail": "At least one contact ID is required."},status=status.HTTP_400_BAD_REQUEST)

#         # if not all(isinstance(value, list) for value in [emails, phones, addresses]):
#         #     return Response({"detail": "Emails, phones and addresses must be lists of IDs."},status=status.HTTP_400_BAD_REQUEST )
#         # for field, ids in [
#         #     ("emails", emails),
#         #     ("phones", phones),
#         #     ("addresses", addresses)
#         # ]:
#         #     if any(
#         #         isinstance(item, bool) or not isinstance(item, int) or item <= 0
#         #         for item in ids
#         #     ):
#         #         return Response({field: "IDs must be positive integers."},status=status.HTTP_400_BAD_REQUEST)

#         #     if len(ids) != len(set(ids)):
#         #         return Response({field: "Duplicate IDs are not allowed."},status=status.HTTP_400_BAD_REQUEST)
        
#         # try:
#         #     with transaction.atomic():

#         #         # Validate email IDs
#         #         email_queryset = UserContact.objects.filter(user=user,contact_type=UserContact.ContactType.EMAIL)

#         #         selected_emails = email_queryset.filter(id__in=emails)

#         #         if selected_emails.count() != len(set(emails)):
#         #             return Response({"emails": "Invalid email IDs."},status=status.HTTP_400_BAD_REQUEST)

#         #         remaining_emails = email_queryset.exclude(id__in=emails)

#         #         if emails and not remaining_emails.exists():
#         #             return Response({"emails": "At least one email must remain for login."},status=status.HTTP_400_BAD_REQUEST)

#         #         # Validate phone IDs
#         #         phone_queryset = UserContact.objects.filter(user=user,contact_type=UserContact.ContactType.PHONE)

#         #         selected_phones = phone_queryset.filter(id__in=phones)

#         #         if selected_phones.count() != len(set(phones)):
#         #             return Response({"phones": "Invalid phone IDs."},status=status.HTTP_400_BAD_REQUEST)

#         #         # Validate address IDs
#         #         address_queryset = UserAddress.objects.filter(user=user)
#         #         selected_addresses = address_queryset.filter(id__in=addresses)
#         #         if selected_addresses.count() != len(set(addresses)):
#         #             return Response({"addresses": "Invalid address IDs."},status=status.HTTP_400_BAD_REQUEST)

#         #         # Delete emails
#         #         if emails:
#         #             selected_emails.delete()

#         #             primary_email = remaining_emails.filter(is_primary=True).first()

#         #             if not primary_email:
#         #                 primary_email = remaining_emails.first()
#         #                 primary_email.is_primary = True
#         #                 primary_email.save(update_fields=["is_primary"])

#         #             user.email = primary_email.email
#         #             user.save(update_fields=["email"])

#         #         # Delete phones
#         #         if phones:
#         #             selected_phones.delete()

#         #             remaining_phones = phone_queryset.exclude(id__in=phones)

#         #             primary_phone = remaining_phones.filter(is_primary=True).first()

#         #             if not primary_phone:
#         #                 primary_phone = remaining_phones.first()

#         #                 if primary_phone:
#         #                     primary_phone.is_primary = True
#         #                     primary_phone.save(update_fields=["is_primary"])

#         #             user.phone = primary_phone.phone if primary_phone else None
#         #             user.save(update_fields=["phone"])

#             if address_ids:
#                 remaining_addresses = UserAddress.objects.filter(user=user)
#                 if not remaining_addresses.filter(is_primary=True).exists():
#                     primary_address = remaining_addresses.order_by("id").first()
                
#                 if primary_address:
#                     primary_address.is_primary = True
#                     primary_address.save(update_fields=["is_primary"])

#             if contact_ids and address_ids:
#                 message = "Contacts and addresses deleted successfully."
#             elif email_ids and phone_ids:
#                 message = "Emails and phones are deleted successfully."
#             elif email_ids:
#                 message = "Emails  deleted successfully."
#             elif phone_ids:
#                 message = "Phones deleted successfully."
                    
#             else:
#                 message = "Addresses are deleted successfully."

#             return Response({"detail": message},status=status.HTTP_200_OK)

#profile
DEFAULT_PROFILES=[
    "Super Admin",
    "Admin",
    "Manager",
    "Team Leader",
    "Developer",
    "Human Resources",
    "Client",
]

class ProfileListCreateView(APIView):
    permission_classes=[IsAuthenticated]

    def initial(self,request,*args, **kwargs):
        super().initial(request, *args, **kwargs)
        if get_user_role(request.user) not in ["super admin", "admin"]:
            return
        # Profile.objects.exclude(role__in= DEFAULT_PROFILES).update(is_default=False)
        for role in DEFAULT_PROFILES:
            profile= Profile.objects.filter(role__iexact= role).first()
            if profile:
                profile.is_default=True
                profile.save(update_fields=['is_default'])
            else:
                Profile.objects.create(role=role, is_default=True)

    def get(self, request):
        role = get_user_role(request.user)
        if role not in ["super admin", "admin"]:
            return Response({"detail": "you do not have permission to view profiles."},status=status.HTTP_403_FORBIDDEN)
        
        value = request.query_params.get("profile", "").strip()
        if value.lower() == "null":
            return Response({"detail": "Invalid URL parameter."},status=status.HTTP_400_BAD_REQUEST)
        if value:
            profile = None
            if value.isdigit():
                profile = Profile.objects.filter(pk=int(value)).first()
            if profile is None:
                profile = Profile.objects.filter(role__iexact=value).first()
            if profile is None:
                return Response({"profile": "Profile does not exist."},
                                status=status.HTTP_404_NOT_FOUND)
            
            users = User.objects.filter(profile=profile)
            # if request.user.is_authenticated and get_user_role(request.user) == "admin":
            #     users = users.exclude(
            #         profile__role__iexact="Super Admin").exclude(
            #         created_by__profile__role__iexact="Super Admin")
                
            # users = (users.order_by("id").values("id", "email"))
            users = users.order_by("id").prefetch_related("contacts")

            result = []

            for user in users:
                primary_email = user.contacts.filter(
                    contact_type=UserContact.ContactType.EMAIL,
                    is_primary=True
                ).first()

                result.append({
                    "id": user.id,
                    "email": primary_email.email if primary_email else None
                })

            return Response(result)


        profiles= Profile.objects.all().order_by("id")

        profile_id = request.query_params.get("profile_id", "").strip()
        role = request.query_params.get("role", "").strip()
        is_default = request.query_params.get("is_default", "").strip().lower()

        if profile_id:
            if not profile_id.isdigit():
                return Response({"profile_id": "Enter a valid profile ID."},status=status.HTTP_400_BAD_REQUEST)
            profiles = profiles.filter(id=int(profile_id))

        if role:
            profiles = profiles.filter(role__icontains=role)

        if is_default:
            if is_default not in ["true", "false"]:
                return Response({"is_default": "Only true or false is allowed."},status=status.HTTP_400_BAD_REQUEST)
            profiles = profiles.filter(is_default=(is_default == "true"))

        serializer= ProfileSerializer(profiles, many=True, context={"request":request})
        return Response({"count":profiles.count(), "result":serializer.data},status=status.HTTP_200_OK)

    def post(self, request):
        role = get_user_role(request.user)
        if role not in ["super admin", "admin"]:
            return Response({"detail": "you do not have permission to create profiles."},status=status.HTTP_403_FORBIDDEN )
        
        serializer= ProfileSerializer(data=request.data, context={"request":request})
        serializer.is_valid(raise_exception=True)
        serializer.save(created_by=request.user, is_default=(role in ["super admin", "admin"]))
        return Response(serializer.data, status=status.HTTP_201_CREATED)

class ProfileDetailView(APIView):
    permission_classes=[IsAuthenticated]

    def get_object(self, id):
        return get_object_or_404(Profile, pk=id)

    def get(self, request, id):
        if get_user_role(request.user) not in ["super admin", "admin"]:
            return Response({"detail": "you do not have permission to view profiles."},status=status.HTTP_403_FORBIDDEN)
        profile= self.get_object(id)
        serializer= ProfileSerializer(profile, context={"request":request})
        return Response(serializer.data)

    def put(self, request, id):
        return self._update(request, id, partial=False)

    def patch(self, request, id):
        return self._update(request, id, partial=True)

    def _update(self, request, id, partial):
        if get_user_role(request.user) not in ["super admin", "admin"]:
            return Response({"detail": "you do not have permission to update profiles."},status=status.HTTP_403_FORBIDDEN)
        
        profile= self.get_object(id)
        # if profile.is_default:
        #     return Response({"detail":"Default profile cannot be modified."}, status= status.HTTP_400_BAD_REQUEST)
        if (
            get_user_role(request.user) == "admin"
            and profile.created_by 
            and get_user_role(profile.created_by) == "super admin"
        ):
            return Response({"detail": "Admin cannot update profiles created by Super Admin."},status=status.HTTP_403_FORBIDDEN)
        
        serializer= ProfileSerializer(profile, data=request.data, partial=partial, context={"request":request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request, id):
        if get_user_role(request.user) not in ["super admin", "admin"]:
            return Response({"detail": "you do not have permissions to delete profiles."},status=status.HTTP_403_FORBIDDEN)
        
        profile = Profile.objects.get(pk=id)
        # if profile.is_default:
        #     return Response({"detail":"Default profile cannot be deleted."},status=status.HTTP_400_BAD_REQUEST)
        if (
            get_user_role(request.user) == "admin"
            and profile.created_by 
            and get_user_role(profile.created_by) == "super admin"
        ):
            return Response({"detail": "Admin cannot delete profiles created by Super Admin."},status=status.HTTP_403_FORBIDDEN)
                                        
        try:
            profile.delete()
        except ProtectedError:
            return Response({"detail": "This profile is being used and cannot be deleted."},status=status.HTTP_400_BAD_REQUEST)
        
        return Response({"detail": "Profile Deleted successfully"}, status=status.HTTP_200_OK)

    

#OTP
class SendOTPView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = SendOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)


        # user = User.objects.filter(email__iexact=serializer.validated_data["email"]).first()
        email = serializer.validated_data["email"]
        contact= UserContact.objects.filter(contact_type=UserContact.ContactType.EMAIL,email__iexact=email).select_related("user").first()
        if contact is None or contact.user is None:
            return Response({"detail": "No such user exists."},status=status.HTTP_404_NOT_FOUND,)
        if not contact.is_primary:
            return Response({"detail": "OTP can only be requested using your primary email."},status=status.HTTP_400_BAD_REQUEST)

        user = contact.user

        if user.status == User.Status.INACTIVE:
            return Response({"detail": "This account is inactive."},status=status.HTTP_403_FORBIDDEN,)
        try:
            send_otp(user, VERIFY)
        except ValidationError:
            raise
        except Exception:
            return Response({"detail": "Could not send OTP email. Please try again later."},status=status.HTTP_503_SERVICE_UNAVAILABLE,)

        return Response( {"detail": "OTP sent to your email."},status=status.HTTP_200_OK,)

class VerifyOTPView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = VerifyOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        email = serializer.validated_data["email"]
        # user= User.objects.filter(contacts__contact_type=UserContact.ContactType.EMAIL,contacts__email__iexact=email).distinct().first()
        # # user = User.objects.filter(email__iexact=serializer.validated_data["email"]).first()
        # if user is None:
        #     return Response({"detail": "No such user exists."},status=status.HTTP_404_NOT_FOUND,)
        contact = UserContact.objects.filter(
            contact_type=UserContact.ContactType.EMAIL,
            email__iexact=email
        ).select_related("user").first()

        if contact is None or contact.user is None:
            return Response(
                {"detail": "No such user exists."},
                status=status.HTTP_404_NOT_FOUND
            )

        if not contact.is_primary:
            return Response(
                {"detail": "OTP verification is allowed only with your primary email."},
                status=status.HTTP_400_BAD_REQUEST
            )

        verify_otp(contact.user, serializer.validated_data["otp"],VERIFY) 
        return Response({"detail": "OTP verified successfully."})

#Forgot/ Reset password

class ForgotPasswordView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = ForgotPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # user = User.objects.filter(email__iexact=serializer.validated_data["email"]).first()
        email = serializer.validated_data["email"]
        contact = UserContact.objects.filter(
            contact_type=UserContact.ContactType.EMAIL,
            email__iexact=email
        ).select_related("user").first()

        if contact is None or contact.user is None:
            return Response(
                {"detail": "No such user exists."},
                status=status.HTTP_404_NOT_FOUND
            )

        if not contact.is_primary:
            return Response(
                {"detail": "Password reset OTP can only be requested using your primary email."},
                status=status.HTTP_400_BAD_REQUEST
            )

        user = contact.user
        # user= User.objects.filter(contacts__contact_type=UserContact.ContactType.EMAIL,contacts__email__iexact=email).distinct().first()
        # if user is None:
        #     return Response({"detail": "No such user exists."},status=status.HTTP_404_NOT_FOUND, )
        if user.status == User.Status.INACTIVE:
            return Response( {"detail": "This account is inactive."},status=status.HTTP_403_FORBIDDEN,)

        try:
            send_otp(user, PASSWORD_RESET)
        except ValidationError:
            raise
        except Exception:
            return Response({"detail": "Could not send OTP email. Please try again later."},status=status.HTTP_503_SERVICE_UNAVAILABLE,)

        return Response({"detail": "Password reset OTP sent to your email."})


class ResetPasswordView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = ResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # user = User.objects.filter(email__iexact=data["email"]).first()
        # email = serializer.validated_data["email"]

        # user= User.objects.filter(contacts__contact_type=UserContact.ContactType.EMAIL,contacts__email__iexact=email).distinct().first()

        # if user is None:
        #     return Response({"detail": "No such user exists."},status=status.HTTP_404_NOT_FOUND,)

        contact = UserContact.objects.filter(
            contact_type=UserContact.ContactType.EMAIL,
            email__iexact=data["email"]
        ).select_related("user").first()

        if contact is None or contact.user is None:
            return Response(
                {"detail": "No such user exists."},
                status=status.HTTP_404_NOT_FOUND
            )

        if not contact.is_primary:
            return Response(
                {"detail": "Password reset is allowed only with your primary email."},
                status=status.HTTP_400_BAD_REQUEST
            )

        user = contact.user

        verify_otp(user, data["otp"], PASSWORD_RESET)

        user.set_password(data["new_password"])
        user.is_password_default = False
        user.save(update_fields=["password","is_password_default"])

        return Response({"detail": "Password reset successfully."})  

#Login

class LoginView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # user = User.objects.filter(email__iexact=data["email"]).first()
        # user = User.objects.filter(contacts__contact_type=UserContact.ContactType.EMAIL, contacts__email__iexact=data["email"]).distinct().first()
        # if user is None:
        #     return Response({"detail": "Email is invalid."},status=status.HTTP_401_UNAUTHORIZED)
        contact = UserContact.objects.filter(contact_type=UserContact.ContactType.EMAIL, email__iexact=data["email"], is_primary=True).select_related("user").first()
        if contact is None or contact.user is None:
            return Response({"detail": "Email is invalid."},status=status.HTTP_401_UNAUTHORIZED)

        user = contact.user

        password = data.get("password")
        if not password:
            return Response({"detail": "Password is required."},status=status.HTTP_400_BAD_REQUEST)
        if not user.check_password(password):
            return Response({"detail": "Password is invalid."},status=status.HTTP_401_UNAUTHORIZED)
        
        if user.status == User.Status.INACTIVE:
            return Response({"detail": "This account is inactive."},status=status.HTTP_403_FORBIDDEN,)

        refresh = RefreshToken.for_user(user)
        return Response({
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                "user": UserSerializer(user,context={"request": request}).data,
            })


#CLIENTS

class ClientListCreateView(APIView):
    permission_classes=[IsAuthenticated]

    def get(self,request):
        clients= Client.objects.select_related("created_by","modified_by")
        search= request.query_params.get("search", "").strip()
        if search:
            for word in search.split():
                clients= clients.filter(
                    Q(first_name__icontains=word) |
                    Q(last_name__icontains=word) |
                    Q(email__icontains=word) |
                    Q(contact_number__icontains=word) |
                    Q(country__icontains=word) |
                    Q(address__icontains=word)
                )

        # Individual filters
        client_id = request.query_params.get("client_id", "").strip()
        first_name= request.query_params.get("first_name", "").strip()
        last_name= request.query_params.get("last_name", "").strip()
        email= request.query_params.get("email", "").strip()
        contact_number= request.query_params.get("contact_number", "").strip()
        country= request.query_params.get("country", "").strip()
        address= request.query_params.get("address", "").strip()

        if client_id:
            if not client_id.isdigit():
                return Response({"client_id": "Enter a valid client ID."},status=status.HTTP_400_BAD_REQUEST)
            clients = clients.filter(id=int(client_id))
        if first_name:
            clients= clients.filter(first_name__icontains=first_name)
        if last_name:
            clients= clients.filter(last_name__icontains=last_name)
        if email:
            clients= clients.filter(email__icontains=email)
        if contact_number:
            clients= clients.filter(contact_number__icontains=contact_number)
        if country:
            clients= clients.filter(country__iexact=country)
        if address:
            clients= clients.filter(address__icontains=address)
        status_value= request.query_params.get("status","").strip()
        if status_value:                                                     # NAYA
            clients= clients.filter(status__iexact=status_value)
        else:
            clients= clients.exclude(status=Client.Status.INACTIVE)

        paginator= Pagination()
        page= paginator.paginate_queryset(clients, request, view= self)
        serializer= ClientSerializer(
            page, many=True, context={"request":request}
        )
        return paginator.get_paginated_response(serializer.data)

    def post(self,request):
        serializer= ClientSerializer(data= request.data, context={"request":request})
        serializer.is_valid(raise_exception=True)
        serializer.save(created_by= request.user)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class ClientDetailView(APIView):
    permission_classes=[IsAuthenticated]

    def get_object(self,id):
        return get_object_or_404(Client,pk=id)

    def get(self,request,id):
        client=self.get_object(id)
        if client.status == Client.Status.INACTIVE:                                # NAYA
            return Response({"detail": "Client is deleted."}, status=status.HTTP_400_BAD_REQUEST)
        serializer= ClientSerializer(client, context= {"request": request})
        return Response(serializer.data)

    def put(self,request,id):
        return self._update(request, id, partial=False)

    def patch(self, request,id):
        action = request.data.get("action", "").lower()
        if action == "delete":
            client = self.get_object(id)
            if client.status == Client.Status.INACTIVE:
                return Response({"detail": "Client is already deleted."},status=status.HTTP_400_BAD_REQUEST)
            
            client.status = Client.Status.INACTIVE
            client.modified_by = request.user
            client.modified_at = timezone.now()
            client.save(update_fields=["status", "modified_by", "modified_at"])
            return Response({"detail": "Client deleted successfully."},status=status.HTTP_200_OK)
        return self._update(request, id, partial=True)

    def _update(self, request,id,partial):
        client= self.get_object(id)
        if "status" in request.data:
            return Response({"status": "Client status cannot be updated,"},status=status.HTTP_400_BAD_REQUEST)
        serializer= ClientSerializer(
            client, data= request.data, partial= partial,context={"request":request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save(modified_by=request.user,modified_at= timezone.now())
        return Response(serializer.data)


# PROJECT TYPE
DEFAULT_PROJECT_TYPES = [
    "Web Development",
    "App Development",
    "Software Development",
    "UI/UX Design",
    "Digital Marketing",
]
class ProjectTypeListCreateView(APIView):
    permission_classes = [AllowAny]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)

        for value in DEFAULT_PROJECT_TYPES:
            project_type = Project_Type.objects.filter(project_type__iexact=value).first()
            if project_type:
                project_type.is_default = True
                project_type.save(update_fields=['is_default'])
            else:
                Project_Type.objects.create(project_type=value,is_default=True)

    def get(self, request):
        role = get_user_role(request.user)
        if role not in ['super admin', 'admin', 'manager']:
            return Response({"detail": "You do not have permission to access project types."},status=status.HTTP_403_FORBIDDEN)
        
        project_types = Project_Type.objects.all().order_by("id")
        project_type_id = request.query_params.get("project_type_id", "").strip()
        project_type = request.query_params.get("project_type", "").strip()
        is_default = request.query_params.get("is_default", "").strip().lower()

        if project_type_id:
            if not project_type_id.isdigit():
                return Response({"project_type_id": "Enter a valid project type ID."},status=status.HTTP_400_BAD_REQUEST)
            project_types = project_types.filter(id=int(project_type_id))

        if project_type:
            project_types = project_types.filter(project_type__icontains=project_type)

        if is_default:
            if is_default not in ["true", "false"]:
                return Response({"is_default": "Only true or false is allowed."},status=status.HTTP_400_BAD_REQUEST)
            project_types = project_types.filter(is_default=(is_default == "true"))

        serializer = ProjectTypeSerializer(project_types, many=True, context={"request": request})
        return Response({'count':project_types.count(), 'result':serializer.data},status=status.HTTP_200_OK)

    def post(self, request):
        role = get_user_role(request.user)
        if role not in ['super admin', 'admin', 'manager']:
            return Response({"detail": "You do not have permission to create project types."},status=status.HTTP_403_FORBIDDEN)
        
        serializer = ProjectTypeSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save(created_by=request.user,is_default=(role in ["super admin", "admin"]))
        return Response(serializer.data,status=status.HTTP_201_CREATED)


class ProjectTypeDetailView(APIView):
    permission_classes = [AllowAny]

    def get_object(self, id):
        return get_object_or_404(Project_Type, pk=id)

    def get(self, request, id):
        role = get_user_role(request.user)
        if role not in ['super admin', 'admin', 'manager']:
            return Response({"detail": "You do not have permission to access project types."},status=status.HTTP_403_FORBIDDEN)

        project_type = self.get_object(id)
        serializer = ProjectTypeSerializer(project_type, context={"request": request})
        return Response(serializer.data)

    def put(self, request, id):
        return self._update(request, id, partial=False)

    def patch(self, request, id):
        return self._update(request, id, partial=True)

    def _update(self, request, id, partial):
        project_type = self.get_object(id)
        role = get_user_role(request.user)
        if role not in ['super admin', 'admin', 'manager']:
            return Response({"detail": "You do not have permission to update project types."},status=status.HTTP_403_FORBIDDEN)
        # if project_type.is_default:
        #     return Response({"detail": "Default project type cannot be modified."},status=status.HTTP_400_BAD_REQUEST )
        
        creator_role = get_user_role(project_type.created_by) if project_type.created_by else ""
        if role == "admin" and creator_role == "super admin":
            return Response({"detail": "Admin cannot update Super Admin-created data."},status=status.HTTP_403_FORBIDDEN)
        if role == "manager" and creator_role in ["super admin", "admin"]:
            return Response({"detail": "Manager cannot update Admin or Super Admin-created data."},status=status.HTTP_403_FORBIDDEN)

        serializer = ProjectTypeSerializer( project_type,data=request.data,partial=partial,context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request, id):
        project_type = self.get_object(id)
        role = get_user_role(request.user)
        if role not in ['super admin', 'admin', 'manager']:
            return Response({"detail": "You do not have permission to delete project types."},status=status.HTTP_403_FORBIDDEN)
        # if project_type.is_default:
        #     return Response({"detail": "Default project type cannot be deleted."},status=status.HTTP_400_BAD_REQUEST)
        
        creator_role = get_user_role(project_type.created_by) if project_type.created_by else ""
        if role == "admin" and creator_role == "super admin":
            return Response({"detail": "Admin cannot delete Super Admin-created data."},status=status.HTTP_403_FORBIDDEN)
        if role == "manager" and creator_role in ["super admin", "admin"]:
            return Response({"detail": "Manager cannot delete Admin or Super Admin-created data."},status=status.HTTP_403_FORBIDDEN)
        try:
            project_type.delete()
        except ProtectedError:
            return Response({"detail": "This project type is being used in a project and cannot be deleted."},status=status.HTTP_400_BAD_REQUEST)
        
        return Response({"detail": "Project type deleted successfully."},status=status.HTTP_200_OK)


#project
#send client notification
def send_client_notification(project):
    client= project.client or project.user_client
    if not client or not client.email:
        return False
    
    manager= project.manager
    if manager is not None:
        manager_info= (
            f"Name: {manager.first_name} {manager.last_name}\n"
            f"email: {manager.email}\n"            
        )
    else:
        manager_info= "No manager assigned.\n"

    message= (
        f"Hello {client.first_name} {client.last_name or 'Client'},\n\n"
        f"A new project has been created for you.\n\n"
        f"Project Title: {project.project_title}\n"
        f"Status: {project.status.status if project.status else "Not assigned"}\n"
        f"Description: {project.description or 'Not Provided'}\n\n"
        f"Assigned Manager:\n"
        f"{manager_info}\n"
        f"Regards,\nTeam"
    )
    try:
        send_mail(
            subject=f"New Project Assigned: {project.project_title}",
            message=message,
            from_email=settings.EMAIL_HOST_USER,
            recipient_list=[client.email]
        )
    except Exception:
        print("Client email failed")


# send manager notification
def send_manager_notification(project):
    manager= project.manager
    if not manager or not manager.email:
        return False
    client = project.client or project.user_client
    if client is not None:
        client_info= (
            f"Name: {client.first_name} {client.last_name}\n"
            f"Email: {client.email}\n"
        )
    else:
        client_info= "No client assigned.\n"

    subject= f"New Project Assigned: {project.project_title}\n"

    message= (
        f"Hello {manager.first_name} {manager.last_name or "Manager"},\n\n"
        f"A new project has been assigned to you.\n\n"
        f"Project Title: {project.project_title}\n"
        f"Status: {project.status.status if project.status else "Not assigned"}\n"
        f"Description: {project.description or 'NOT Provided'}\n\n"
        f"Client Information:\n"
        f"{client_info}\n"
        f"Regards,\nTeam"
    )
    try:
        send_mail(
            subject=f"Project Assigned: {project.project_title}",
            message=message,
            from_email=settings.EMAIL_HOST_USER,
            recipient_list=[manager.email],
        )
    except Exception:
        print("Manager email failed")

class ProjectListCreateView(APIView):
    permission_classes=[IsAuthenticated]
    parser_classes= [MultiPartParser, FormParser, JSONParser]

    def get(self, request):
        projects= Project.objects.select_related('client','user_client','manager','created_by','modified_by','project_type','status').order_by("-id")

        if request.query_params.get("is_deleted","").lower() == "true":
            projects= projects.filter(is_deleted=True)
        else:
            projects= projects.filter(is_deleted=False)

        search= request.query_params.get("search", "").strip()
        if search:
            for word in search.split():
                projects= projects.filter(
                    Q(project_title__icontains=word) |
                    Q(project_type__project_type__icontains=word) |
                    Q(description__icontains=word) |
                    Q(client__first_name__icontains=word) |
                    Q(client__last_name__icontains=word) |
                    Q(client__email__icontains=word) |
                    Q(user_client__first_name__icontains=word) |
                    Q(user_client__last_name__icontains=word) |
                    Q(user_client__email__icontains=word)|
                    Q(manager__first_name__icontains=word) |
                    Q(manager__last_name__icontains=word) |
                    Q(manager__email__icontains=word)
                )

        # Individual filters
        project_id = request.query_params.get("project_id", "").strip()
        project_title= request.query_params.get("project_title", "").strip()
        project_type= request.query_params.get("project_type", "").strip()
        project_type_id = request.query_params.get("project_type_id", "").strip()
        description= request.query_params.get("description", "").strip()
        project_status= request.query_params.get("project_status", "").strip()
        project_status_id = request.query_params.get("project_status_id", "").strip()
        client= request.query_params.get("client", "").strip()
        client_id = request.query_params.get("client_id", "").strip()
        user_client= request.query_params.get("user_client", "").strip()
        user_client_id = request.query_params.get("user_client_id", "").strip()
        manager= request.query_params.get("manager", "").strip()
        manager_id = request.query_params.get("manager_id", "").strip()
        manager_profile_id = request.query_params.get("manager_profile_id", "").strip()
        start_date = request.query_params.get("start_date", "").strip()
        date_of_completion = request.query_params.get("date_of_completion", "").strip()

        if project_id:
            if not project_id.isdigit():
                return Response({"project_id": "Enter a valid project ID."},status=status.HTTP_400_BAD_REQUEST)
            projects = projects.filter(id=int(project_id))
        if project_title:
            projects= projects.filter(project_title__icontains=project_title)
        if project_type:
            projects= projects.filter(project_type__project_type__icontains=project_type)
        if project_type_id:
            if not project_type_id.isdigit():
                return Response({"project_type_id": "Enter a valid project type ID."},status=status.HTTP_400_BAD_REQUEST)
            projects = projects.filter(project_type_id=int(project_type_id))
        if description:
            projects= projects.filter(description__icontains=description)
        if project_status:
            projects= projects.filter(status__status__iexact=project_status)
        if project_status_id:
            if not project_status_id.isdigit():
                return Response({"project_status_id": "Enter a valid project status ID."},status=status.HTTP_400_BAD_REQUEST)
            projects = projects.filter(status_id=int(project_status_id))

        if client.isdigit():
            projects= projects.filter(client_id=int(client))        
        client_first_name = request.query_params.get("client_first_name")
        client_last_name = request.query_params.get("client_last_name")
        client_email = request.query_params.get("client_email")

        if client_id:
            if not client_id.isdigit():
                return Response({"client_id": "Enter a valid client ID."},status=status.HTTP_400_BAD_REQUEST)
            projects = projects.filter(client_id=int(client_id))
        if client_first_name:
            projects = projects.filter(client__first_name__icontains=client_first_name)
        if client_last_name:
            projects = projects.filter(client__last_name__icontains=client_last_name)
        if client_email:
            projects = projects.filter(client__email__icontains=client_email)

        if user_client.isdigit():
            projects= projects.filter(user_client_id=int(client))        
        user_client_first_name = request.query_params.get("client_first_name")
        user_client_last_name = request.query_params.get("client_last_name")
        user_client_email = request.query_params.get("client_email")

        if user_client_id:
            if not user_client_id.isdigit():
                return Response({"user_client_id": "Enter a valid user client ID."},status=status.HTTP_400_BAD_REQUEST)
            projects = projects.filter(user_client_id=int(user_client_id))

        if user_client_first_name:
            projects = projects.filter(user_client__first_name__icontains=user_client_first_name)

        if user_client_last_name:
            projects = projects.filter(user_client__last_name__icontains=user_client_last_name)

        if user_client_email:
            projects = projects.filter(user_client__email__icontains=user_client_email)

        if manager.isdigit():
            projects= projects.filter(manager_id=int(manager))
        manager_first_name = request.query_params.get("manager_first_name")
        manager_last_name = request.query_params.get("manager_last_name")
        manager_username = request.query_params.get("manager_username")
        manager_email = request.query_params.get("manager_email")

        if manager_id:
            if not manager_id.isdigit():
                return Response({"manager_id": "Enter a valid manager ID."},status=status.HTTP_400_BAD_REQUEST)
            projects = projects.filter(manager_id=int(manager_id))
        if manager_profile_id:
            if not manager_profile_id.isdigit():
                return Response({"manager_profile_id": "Enter a valid profile ID."}, status=status.HTTP_400_BAD_REQUEST)
            projects = projects.filter(manager__profile_id=int(manager_profile_id))
        if manager_first_name:
            projects = projects.filter(manager__first_name__icontains=manager_first_name)
        if manager_last_name:
            projects = projects.filter(manager__last_name__icontains=manager_last_name)
        if manager_username:
            projects = projects.filter(manager__username__icontains=manager_username)
        if manager_email:
            projects = projects.filter(manager__email__icontains=manager_email) 

        # project_status= request.query_params.get("project_status","").strip()
        # if project_status:                                                   # CHANGE
        #     projects= projects.filter(project_status__project_status__iexact=project_status)
        if start_date:
            date_value = parse_date(start_date)
            if date_value is None:
                return Response({"start_date": "Enter date in YYYY-MM-DD format."},status=status.HTTP_400_BAD_REQUEST)
            projects = projects.filter(start_date=date_value)

        if date_of_completion:
            date_value = parse_date(date_of_completion)
            if date_value is None:
                return Response({"date_of_completion": "Enter date in YYYY-MM-DD format."},status=status.HTTP_400_BAD_REQUEST)
            projects = projects.filter(date_of_completion=date_value)
        
        role = get_user_role(request.user)
        # if role == "super admin":
        #     pass

        # elif role == "admin":
        #     projects = projects.exclude(
        #         created_by__profile__role__iexact="super admin"
        #     )
        if role in ["super admin", "admin"]:
            pass
       
        elif role == "manager":
            projects = projects.filter(manager=request.user)
        # elif request.user.profile is not None and request.user.profile.role.lower() == 'team leader':
        # elif role == "team leader": 
        #     projects = projects.filter(
        #         is_deleted=False,
        #         team_leader_mappings__assigned_to=request.user
        #     ).distinct()
        elif role == "team leader":
            projects = projects.filter(
                is_deleted=False,
                project_mappings__assigned_to=request.user
            ).distinct()
        # elif request.user.profile is not None and request.user.profile.role.lower() == "developer":
        # elif role == "developer":
        #     projects = projects.filter(
        #         is_deleted=False,
        #         team_leader_mappings__assigned_to=request.user
        #     ).distinct()
        elif role == "developer":
            projects = projects.filter(
                is_deleted=False,
                project_mappings__assigned_to=request.user
            ).distinct()
        # elif request.user.profile is not None and request.user.profile.role.lower() == "client":
        elif role == "client":
            projects = projects.filter(user_client=request.user)

        else:
            return Response({"detail": "You do not have permission to view projects."},status=status.HTTP_403_FORBIDDEN)
            # projects = projects.none()
        paginator= Pagination()
        page= paginator.paginate_queryset(projects, request, view=self)
        serializer= ProjectSerializer(page, many=True, context={"request":request})
        return paginator.get_paginated_response(serializer.data)

    def post(self, request):
        if (
            request.user.profile is None or
            request.user.profile.role.lower() not in ["admin", "super admin"]
        ):
            return Response({"detail": "Only Admin and Super Admin can create projects."},status=status.HTTP_403_FORBIDDEN)
        
        serializer= ProjectSerializer(data= request.data, context={"request":request})
        serializer.is_valid(raise_exception=True)

        file_serializers=[]
        names=[]
        for f in request.FILES.getlist("attachements"):
            file_serializer= ProjectAttachementSerializer(data={'file': f}, context={"request": request, "names":names})
            file_serializer.is_valid(raise_exception=True)
            file_serializers.append(file_serializer)

        with transaction.atomic():
            project= serializer.save(created_by= request.user)
            for file_serializer in file_serializers:
                f= file_serializer.validated_data['file']
                file_serializer.save(project=project, file_name= f.name,created_by=request.user)

        if serializer.is_valid():
            transaction.on_commit(lambda: send_client_notification(project))
            transaction.on_commit(lambda: send_manager_notification(project))
        return Response(ProjectSerializer(project, context={"request": request}).data, status=status.HTTP_201_CREATED)

class ProjectDetailView(APIView):

    permission_classes=[IsAuthenticated]
    parser_classes=[MultiPartParser, FormParser, JSONParser]

    def get_object(self,id):
        return get_object_or_404(Project, pk=id)

    def get(self, request,id):
        project= self.get_object(id)
        if project.is_deleted == True:
            return Response({"detail": "Project is deleted."},status= status.HTTP_400_BAD_REQUEST)

        role = request.user.profile.role.lower() if request.user.profile else ""
        # if (
        #     role == "admin" and
        #     project.created_by and
        #     get_user_role(project.created_by) == "super admin"
        # ):
        #     return Response({"detail": "You do not have permission to access this project."}, status=status.HTTP_403_FORBIDDEN)
        if role in ["admin", "super admin"]:
            pass
        elif role == "manager":
            if project.manager_id != request.user.id:
                return Response({"detail": "You do not have permission to access this project."},status=status.HTTP_403_FORBIDDEN)
        elif role in ['team leader', 'developer']:
            if not has_current_project_access(request.user, project):
                return Response({"detail": "You are not assigned to this project."}, status=status.HTTP_403_FORBIDDEN)
        
        elif role == 'team leader':
            mapping_exists = ProjectMapping.objects.filter(project=project,assigned_to=request.user).exists()
            if not mapping_exists:
                return Response({"detail": "You are not assigned to this project."},status=status.HTTP_403_FORBIDDEN)
        elif role == "developer":
            mapping_exists = ProjectMapping.objects.filter(project=project,assigned_to=request.user).exists()
            if not mapping_exists:
                return Response({"detail": "You are not assigned to this project."},status=status.HTTP_403_FORBIDDEN)
        elif role == "client":
            if project.user_client_id != request.user.id:
                return Response({"detail": "You do not have permission to access this project."},status=status.HTTP_403_FORBIDDEN)
        else:
            return Response({"detail": "You do not have permission to access this project."},status=status.HTTP_403_FORBIDDEN)

        serializer= ProjectSerializer(project, context={"request": request})
        return Response(serializer.data)

    def put(self, request,id):
        return self._update(request, id, partial= False)

        # if (
        #     request.user.profile is None or
        #     request.user.profile.role.lower() not in ["admin", "super admin"]
        # ):
        #     return Response({"detail": "Only Admin and Super Admin can update projects."},status=status.HTTP_403_FORBIDDEN)

    def patch(self, request, id):
        project = self.get_object(id)
        role= get_user_role(request.user)

        if project.is_deleted:
            return Response({"detail": "Project is already deleted."},status=status.HTTP_400_BAD_REQUEST)
        if (
            role == "admin" and
            project.created_by and
            get_user_role(project.created_by) == "super admin"
        ):
            return Response({"detail": "You do not have permission to delete this project."},status=status.HTTP_403_FORBIDDEN)
        
        if role not in ["admin", "super admin", "manager"]:
            return Response({"detail": "You do not have permission to update this project."},status=status.HTTP_403_FORBIDDEN)

        if role == "manager" and project.manager_id != request.user.id:
            return Response({"detail": "You can update only your assigned projects."},status=status.HTTP_403_FORBIDDEN)
        
        action = request.data.get("action", "").lower()
        if action == "delete":

            if role == "manager":
                return Response({"detail": "Manager cannot delete project."},status=status.HTTP_403_FORBIDDEN)

            project.is_deleted = True
            project.modified_by = request.user
            project.modified_at = timezone.now()
            project.save(update_fields=["is_deleted", "modified_by", "modified_at"])
            return Response({"detail": "Project deleted successfully."},status=status.HTTP_200_OK)

        # if role == "manager":
        #     allowed_fields = {"project_status","description","attachements"}
        #     submitted_fields = set(request.data.keys())

        #     if request.FILES:
        #         submitted_fields.add("attachements")

        #     if not submitted_fields:
        #         return Response({"detail": "No fields provided."},status=status.HTTP_400_BAD_REQUEST)

        #     if not submitted_fields.issubset(allowed_fields):
        #         return Response({"detail": "Managers can update only project status, description and attachments."},status=status.HTTP_403_FORBIDDEN)
        return self._update(request, id, partial=True)

    def post(self, request, id):
        project= self.get_object(id)

        if project.is_deleted:
            return Response({"detail": "Project is deleted."}, status=status.HTTP_400_BAD_REQUEST)

        role = request.user.profile.role.lower() if request.user.profile else ""
        if role not in ["admin", "super admin", "manager"]:
            return Response({"detail": "You do not have permission to add attachments."},status=status.HTTP_403_FORBIDDEN)
        if role == "manager" and project.manager_id != request.user.id:
            return Response({"detail": "You can add attachments only to your assigned projects."},status=status.HTTP_403_FORBIDDEN)
        
        file_serializers=[]
        names=[]
        for f in request.FILES.getlist("attachements"):
            file_serializer= ProjectAttachementSerializer(data= {"file":f}, context={"request": request, "project": project, "names":names}) 
            file_serializer.is_valid(raise_exception=True)
            file_serializers.append(file_serializer)

        if not file_serializers:
            return Response({"attachements":"At least one file is required."}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            for file_serializer in file_serializers:
                f= file_serializer.validated_data["file"]
                file_serializer.save(
                    project=project, file_name= f.name,created_by=request.user,
                    modified_by=request.user,modified_at=timezone.now())
            project.modified_by= request.user
            project.modified_at = timezone.now()
            project.save(update_fields= ['modified_by','modified_at'])
        return Response(ProjectSerializer(project, context={"request":request}).data, status= status.HTTP_201_CREATED)


    def _update(self, request, id, partial):
        project= self.get_object(id)
        role = get_user_role(request.user)

        if project.is_deleted:                               
            return Response({"detail": "Project is already deleted."}, status=status.HTTP_400_BAD_REQUEST)
        # if (
        #     role == "admin" and
        #     project.created_by and
        #     get_user_role(project.created_by) == "super admin"
        # ):
        #     return Response({"detail": "Admin cannot update Super Admin-created projects."},status=status.HTTP_403_FORBIDDEN)
        if role not in ["admin", "super admin", "manager"]:
            return Response({"detail": "You do not have permission to update this project."},status=status.HTTP_403_FORBIDDEN)
        
        if role == "manager" and project.manager_id != request.user.id:
            return Response({"detail": "You can update only your assigned projects."},status=status.HTTP_403_FORBIDDEN)

        submitted_fields = set(request.data.keys())
        if request.FILES:
            submitted_fields.add("attachements")

        allowed_fields = { "project_status","description","attachements"}

        if role == "manager":
            if not partial:
                return Response({"detail": "Manager can use PATCH to update projects."},status=status.HTTP_403_FORBIDDEN)
            if not submitted_fields:
                return Response({"detail": "No fields provided."},status=status.HTTP_400_BAD_REQUEST)
            if not submitted_fields.issubset(allowed_fields):
                return Response({"detail": "Manager can update only project status, description and attachments."},status=status.HTTP_403_FORBIDDEN)

        # elif role == "admin" and project.created_by_id != request.user.id:
        elif role == "admin" and project.created_by and get_user_role(project.created_by) == "super admin":
            if not partial:
                return Response({"detail": "Admin can use PATCH to update limited fields of projects not created by them."},status=status.HTTP_403_FORBIDDEN)
            if not submitted_fields:
                return Response({"detail": "No fields provided."},status=status.HTTP_400_BAD_REQUEST)
            if not submitted_fields.issubset(allowed_fields):
                return Response({"detail": "Admin can update only project status, description and attachments of projects not created by them."},status=status.HTTP_403_FORBIDDEN)

        serializer= ProjectSerializer(project, data= request.data, partial= partial, context={"request":request})
        serializer.is_valid(raise_exception= True)

        files= request.FILES.getlist("attachements")
        file_serializers=[]
        names=[]
        for f in files:
            file_serializer= ProjectAttachementSerializer(data={"file":f}, context={"request": request,"project":project, "names":names})
            file_serializer.is_valid(raise_exception=True)
            file_serializers.append(file_serializer)

        with transaction.atomic():
            serializer.save(modified_by= request.user,modified_at=timezone.now())            
            for file_serializer in file_serializers:
                f= file_serializer.validated_data["file"]
                file_serializer.save(
                    project=project,file_name= f.name,created_by=request.user,
                    modified_by=request.user,modified_at=timezone.now())        
        return Response(ProjectSerializer(project, context={"request":request}).data)

    def delete(self, request,id):
        project= self.get_object(id)
        role = request.user.profile.role.lower() if request.user.profile else ""

        if role not in ["admin", "super admin", "manager"]:
            return Response({"detail": "You do not have permission to delete attachments."},status=status.HTTP_403_FORBIDDEN)

        if project.is_deleted:
            return Response({"detail": "Project is already deleted."},status=status.HTTP_400_BAD_REQUEST)

        if role == "manager" and project.manager_id != request.user.id:
            return Response({"detail": "You can delete attachments only from your assigned projects."},status=status.HTTP_403_FORBIDDEN)
        if role == "admin":
            for attachment in attachements:
                if attachment.created_by and get_user_role(attachment.created_by) == "super admin":
                    return Response({"detail": "Admin cannot delete attachments created by Super Admin.","attachment_id": attachment.id},status=status.HTTP_403_FORBIDDEN)

        if not isinstance(request.data, dict):
            return Response({"detail": "Invalid request body."}, status= status.HTTP_400_BAD_REQUEST)

        if "attachement_ids" not in request.data:
            return Response({"attachement_ids": "Please provide attachements_ids."},status=status.HTTP_400_BAD_REQUEST)

        raw_ids = request.data.get("attachement_ids")

        if isinstance(raw_ids, str):
            try:
                raw_ids = json.loads(raw_ids)
            except json.JSONDecodeError:
                return Response( {"attachment_ids": "Enter a valid list of IDs."},status=status.HTTP_400_BAD_REQUEST)
        
        if not isinstance(raw_ids, list) or not raw_ids:
            return Response({"attachement_ids": "attachement_ids must be a non-empty list."}, status= status.HTTP_400_BAD_REQUEST)

        ids=[]
        for i in raw_ids:
            if isinstance(i, bool):
                return Response({"attachement_ids": "only integer ids are allowed."}, status= status.HTTP_400_BAD_REQUEST)
            try:
                ids.append(int(i))
            except(TypeError, ValueError):
                return Response({"attachement_ids": "only integer ids are allowed."}, status=status.HTTP_400_BAD_REQUEST)
        
        ids= list(set(ids))
        attachements= list(ProjectAttachement.objects.filter(project=project, pk__in=ids))
        found_ids= [a.id for a in attachements]
        invalid_ids= sorted([i for i in ids if i not in found_ids])

        if invalid_ids:
            return Response({"attachement_ids": f"Invalid ids or not part of this project: {invalid_ids}. Nothing was deleted."},status=status.HTTP_400_BAD_REQUEST,)

        if role == "manager":
            for attachment in attachements:
                if attachment.created_by_id != request.user.id:
                    return Response({"detail": "You can delete only attachments uploaded by you.","attachment_id": attachment.id},status=status.HTTP_403_FORBIDDEN)
        
        files_to_remove=[]
        for a in attachements:
            if a.file:
                files_to_remove.append((a.file.storage, a.file.name))

        with transaction.atomic():
            for a in attachements:
                a.delete()                  

            project.modified_by= request.user
            project.modified_at = timezone.now()
            project.save(update_fields=['modified_by','modified_at'])

        for storage, name in files_to_remove:
            storage.delete(name)           
        return Response({"detail": f" Attachement(s) has been  deleted."},status=status.HTTP_200_OK,) 

class ProjectMappingListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        role=get_user_role(request.user)

        if role in ['admin', 'super admin']:
            mappings = list(ProjectMapping.objects.all())
        elif role == 'manager':
            mappings = list(ProjectMapping.objects.filter(project__manager=request.user))
        elif role == 'team leader':
            mappings = list(ProjectMapping.objects.all())
            mappings = [
                mapping for mapping in mappings
                if request.user.id in [
                    int(value)
                    for value in (mapping.assigned_by or {}).values()
                    if value is not None
                ]
            ]
            # mappings = list(ProjectMapping.objects.filter(assigned_by=request.user))      
            # mappings = [
            #     mapping for mapping in mappings
            #     if str(request.user.id) in [
            #         str(value)
            #         for value in (mapping.assigned_by or {}).values()
            #     ]
            # ]
        else:
            return Response({"detail": "You do not have permission to view mappings."},status=status.HTTP_403_FORBIDDEN)

        project_id = request.query_params.get('project')
        assigned_to_id= request.query_params.get('assigned_to')

        if project_id:
            if not project_id.isdigit():
                return Response({"project": "Enter a valid project ID."}, status=status.HTTP_400_BAD_REQUEST)
            mappings = [mapping for mapping in mappings  if mapping.project_id == int(project_id)]
            # mappings = mappings.filter(project_id=int(project_id))
        if assigned_to_id:
            if not assigned_to_id.isdigit():
                return Response({"assigned_to": "Enter a valid user ID."},status=status.HTTP_400_BAD_REQUEST)
            mappings = [
                mapping for mapping in mappings
                if mapping.assigned_to.filter( id=int(assigned_to_id)).exists()]
        #     mappings= mappings.filter(assigned_to__id=int(assigned_to_id))
        # mappings= mappings.distinct()
        serializer = ProjectMappingSerializer(mappings, many=True,context={"request": request})
        return Response({"count":len(mappings), "result":serializer.data}, status=status.HTTP_200_OK)

    def post(self, request):
        role=get_user_role(request.user)

        if role not in ['admin', 'super admin', 'manager','team leader']:
            return Response({"detail": "You do not have permission to create project mappings."},status=status.HTTP_403_FORBIDDEN)

        serializer = ProjectMappingSerializer(data=request.data,context={"request":request})
        serializer.is_valid(raise_exception=True)
        project = serializer.validated_data['project']
        # assigned_users = serializer.validated_data['assigned_to']

        if role == 'manager' and project.manager_id != request.user.id:
            return Response({"detail": "You can assign only your own projects."},status=status.HTTP_403_FORBIDDEN)

        if ProjectMapping.objects.filter(project=project).exists():
            return Response({"detail": "Project mapping already exists. you can update it."},status=status.HTTP_400_BAD_REQUEST)

        mapping = serializer.save(created_by=request.user)
        return Response(ProjectMappingSerializer(mapping, context={"request":request}).data, status=status.HTTP_201_CREATED)


class ProjectMappingDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get_object(self, mapping_id):
        return get_object_or_404(ProjectMapping, id=mapping_id)

    def get(self, request, mapping_id):
        role=get_user_role(request.user)
        mapping = self.get_object(mapping_id)

        if role in ['admin', 'super admin']:
            pass

        elif role == 'manager':
            if mapping.project.manager_id != request.user.id:
                return Response({"detail": "You do not have permission to view this mapping."},status=status.HTTP_403_FORBIDDEN)
        elif role == 'team leader':
            # if mapping.assigned_by_id != request.user.id:
            assigned_by_values = [
                str(value)
                for value in (mapping.assigned_by or {}).values()
            ]
            if str(request.user.id) not in assigned_by_values:
                return Response({"detail": "You can view only your own mappings."},status=status.HTTP_403_FORBIDDEN)
        else:
            return Response({"detail": "You do not have permission to access the mapping."},status=status.HTTP_403_FORBIDDEN)
        serializer = ProjectMappingSerializer(mapping,context={"request": request})
        return Response(serializer.data, status=status.HTTP_200_OK)


    def put(self, request,mapping_id):
        return Response({"detail": "Use PATCH to update project mapping."},status=status.HTTP_405_METHOD_NOT_ALLOWED)
        # return self.update_mapping(request, mapping_id, partial=False)

    def patch(self, request, mapping_id):
        return self.update_mapping(request,mapping_id)
        # return self.update_mapping(request, mapping_id, partial=True)


    def update_mapping(self, request, mapping_id):
        role = get_user_role(request.user)

        if role not in ['admin', 'super admin', 'manager', 'team leader']:
            return Response({"detail": "You do not have permission to update mapping."},status=status.HTTP_403_FORBIDDEN)

        with transaction.atomic():

            mapping = get_object_or_404(ProjectMapping.objects.select_for_update(),id=mapping_id)

            if role == 'manager':
                if mapping.project.manager_id != request.user.id:
                    return Response({"detail": "You can update only your own project mapping."},status=status.HTTP_403_FORBIDDEN)

            elif role == 'team leader':
                if not mapping.assigned_to.filter(id=request.user.id).exists():
                    return Response({"detail": "You can update only your assigned project mappings."},status=status.HTTP_403_FORBIDDEN)

            remove_ids = request.data.get("remove_assigned_to", [])

            if not isinstance(remove_ids, list):
                return Response({"remove_assigned_to": "This field must be a list of user IDs."},status=status.HTTP_400_BAD_REQUEST)

            if any(not str(user_id).isdigit() for user_id in remove_ids):
                return Response({"remove_assigned_to": "Enter valid user IDs."},status=status.HTTP_400_BAD_REQUEST)

            remove_ids = [int(user_id) for user_id in remove_ids]

            if len(remove_ids) != len(set(remove_ids)):
                return Response({"remove_assigned_to": "Duplicate user IDs are not allowed."},status=status.HTTP_400_BAD_REQUEST)

            remove_users = list(User.objects.filter(id__in=remove_ids))

            if len(remove_users) != len(remove_ids):
                return Response({"remove_assigned_to": "One or more users do not exist."},status=status.HTTP_400_BAD_REQUEST)

            assigned_by = dict(mapping.assigned_by or {})

            for removed_user in remove_users:

                if not mapping.assigned_to.filter(id=removed_user.id).exists():
                    return Response({"remove_assigned_to": f"User {removed_user.id} is not assigned to this project."},status=status.HTTP_400_BAD_REQUEST)

                removed_role = get_user_role(removed_user)

                if removed_role not in ["team leader", "developer"]:
                    return Response({"remove_assigned_to": "Only Team Leaders and Developers can be removed."},status=status.HTTP_400_BAD_REQUEST)

                if role == "team leader":
                    if removed_role != "developer":
                        return Response({"remove_assigned_to": "Team Leader can remove only Developers."},status=status.HTTP_403_FORBIDDEN)

                    if str(assigned_by.get(str(removed_user.id))) != str(request.user.id):
                        return Response({"remove_assigned_to": "You can remove only Developers assigned by you."},status=status.HTTP_403_FORBIDDEN)

            # Process Team Leader removal first.
            removed_team_leaders = [
                user for user in remove_users
                if get_user_role(user) == "team leader"
            ]

            affected_developers = {}

            for team_leader in removed_team_leaders:

                for developer_id, assigner_id in list(assigned_by.items()):

                    if str(assigner_id) == str(team_leader.id):

                        developer = User.objects.filter(id=developer_id, profile__role__iexact="developer").first()

                        if developer:
                            affected_developers[developer.id] = developer
            for team_leader in removed_team_leaders:
                # Revoke the Team Leader's assignment metadata.
                assigned_by.pop(str(team_leader.id), None)

                # Remove the Team Leader from the project.
                mapping.assigned_to.remove(team_leader)

                # Preserve all task and subtask records.
                ProjectTask.objects.filter(project=mapping.project,assign_by=team_leader).update(assign_by=None)

                SubTask.objects.filter(task__project=mapping.project,assign_by=team_leader).update(assign_by=None)

            # Evaluate Developers assigned by the removed Team Leaders.
            for developer_id, developer in affected_developers.items():

                assigned_by[str(developer_id)] = None

                if not has_current_project_access(developer,mapping.project):
                    mapping.assigned_to.remove(developer)
                    assigned_by.pop(str(developer_id), None)

            # Process directly removed Developers.
            for developer in remove_users:
                if get_user_role(developer) == "developer":
                    mapping.assigned_to.remove(developer)
                    assigned_by.pop(str(developer.id), None)

            mapping.assigned_by = assigned_by
            mapping.modified_by = request.user
            mapping.modified_at = timezone.now()
            mapping.save(update_fields=["assigned_by","modified_by","modified_at"])

            # Handle additions using the existing serializer logic.
            serializer_data = request.data.copy()
            serializer_data.pop("remove_assigned_to", None)

            serializer = ProjectMappingSerializer(mapping,data=serializer_data,partial=True,context={"request": request})

            serializer.is_valid(raise_exception=True)

            mapping = serializer.save(modified_by=request.user, modified_at=timezone.now())

        return Response(ProjectMappingSerializer(mapping,context={"request": request}).data,status=status.HTTP_200_OK)

    # def update_mapping(self, request,mapping_id):
    #     role = get_user_role(request.user)
    #     mapping = self.get_object(mapping_id)
    #     if role not in ['admin', 'super admin', 'manager', 'team leader']:
    #         return Response({"detail": "You do not have permission to update mapping."},status=status.HTTP_403_FORBIDDEN)
    #     # project_id = request.data.get("project")

    #     # if not project_id:
    #     #     return Response({"project": "Project ID is required."},status=status.HTTP_400_BAD_REQUEST)

    #     # mapping = get_object_or_404(ProjectMapping,project_id=project_id)
        
    #     if role in ['admin', 'super admin']:
    #         pass

    #     elif role == 'manager':
    #         if mapping.project.manager_id != request.user.id:
    #             return Response({"detail": "You can update only your own project mapping."},status=status.HTTP_403_FORBIDDEN)
    #     elif role == 'team leader':
    #         # if mapping.assigned_by_id != request.user.id:
    #         if not mapping.assigned_to.filter(id=request.user.id).exists():
    #             return Response({"detail": "You can update only your assigned project mappings."},status=status.HTTP_403_FORBIDDEN)  
    #     else:
    #         return Response({"detail": "You do not have permission to update mapping."},status=status.HTTP_403_FORBIDDEN)
    #     # if "project" in request.data:
    #     #                 return Response({"project": "Project cannot be changed in an existing mapping."},status=status.HTTP_403_FORBIDDEN)
        
    #     serializer = ProjectMappingSerializer(mapping,data=request.data,partial=True,context={"request": request})
    #     serializer.is_valid(raise_exception=True)

    #     # new_users = serializer.validated_data.get('assigned_to', [])
    #     # for user in new_users:
    #     #     if mapping.assigned_to.filter(id=user.id).exists():
    #     #         return Response({"assigned_to": "This user is already assigned to this project."},status=status.HTTP_400_BAD_REQUEST)
        
    #     # assigned_developers = mapping.assigned_developers or {}
    #     # if new_users:
    #     #     mapping.assigned_to.add(*new_users)
    #     #     if role == 'team leader':
    #     #         team_leader_id = str(request.user.id)
    #     #         existing_ids = assigned_developers.get(team_leader_id, [])
    #     #         new_ids = [user.id for user in new_users]
    #     #         assigned_developers[team_leader_id] = existing_ids + new_ids

    #     # mapping.assigned_developers = assigned_developers
    #     # mapping.modified_by = request.user
    #     # mapping.modified_at = timezone.now()
    #     # mapping.save(update_fields=['assigned_developers','modified_by', 'modified_at'])
    #     mapping = serializer.save(modified_by=request.user,modified_at=timezone.now())
    #     return Response(ProjectMappingSerializer(mapping,context={"request": request}).data,status=status.HTTP_200_OK)        

    
class ProjectPercentageView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, id):
        project = get_object_or_404(Project, pk=id)
        if project.is_deleted:
            return Response({"detail": "Project is deleted."},status=status.HTTP_400_BAD_REQUEST)
        
        role = (
            request.user.profile.role.lower()
            if request.user.profile and request.user.profile.role
            else ""
        )
        if role in ["admin", "super admin"]:
            pass

        elif role == "manager":
            if project.manager_id != request.user.id:
                return Response({"detail": "You do not have permission to access this project."},status=status.HTTP_403_FORBIDDEN)

        elif role == "team leader":
            mapping_exists = ProjectMapping.objects.filter(project=project,assigned_to=request.user).exists()
            if not mapping_exists:
                return Response({"detail": "You are not assigned to this project."},status=status.HTTP_403_FORBIDDEN)
        
        elif role == "developer":
            if not has_current_project_access(request.user, project):
                return Response({"detail": "You are not assigned to this project."},status=status.HTTP_403_FORBIDDEN)
            # task_exists = ProjectTask.objects.filter(project=project,assign_to=request.user,is_deleted=False).exists()
            # if not task_exists:
            #     return Response({"detail": "You are not assigned to this project."},status=status.HTTP_403_FORBIDDEN)
        
        elif role=="client":
            if project.user_client_id != request.user.id:
                return Response({"detail": "You do not have permission to access this project."},status=status.HTTP_403_FORBIDDEN)
                
        else:
            return Response({"detail": "You do not have permission to access this project."},status=status.HTTP_403_FORBIDDEN)

        
        tasks = ProjectTask.objects.filter(project=project, is_deleted=False)
        total_tasks = tasks.count()

        completed_tasks = 0

        for task in tasks.filter(status__status__iexact="Completed"):
            incomplete_subtasks = task.subtasks.filter(is_deleted=False).exclude(status__status__iexact="Completed").exists()
            if not incomplete_subtasks:
                completed_tasks += 1
        
        if total_tasks > 0:
            percentage = round((completed_tasks / total_tasks) * 100, 2)
        else:
            percentage = 0


        return Response({              
                "total_tasks": total_tasks,
                "completed_tasks": completed_tasks,
                "percentage": percentage
            }, status=status.HTTP_200_OK)


# PROJECT TASK
class ProjectTaskListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        
        tasks = ProjectTask.objects.select_related(
            'project',
            'status',
            'assign_to__profile',
            'created_by__profile',
            'modified_by__profile'
        ).prefetch_related(   
            'comments__created_by__profile'
        )
        is_deleted = request.query_params.get("is_deleted", "false").strip().lower()
        if is_deleted not in ["true", "false"]:
            return Response({"is_deleted": "Only true or false is allowed."}, status=status.HTTP_400_BAD_REQUEST)
        tasks = tasks.filter(is_deleted=(is_deleted == "true"))

        search = request.query_params.get("search", "").strip()
        if search:
            for word in search.split():
                tasks = tasks.filter(
                    Q(title__icontains=word) |Q(description__icontains=word) |Q(project__project_title__icontains=word)|Q(status__status__icontains=word)|
                    Q(assign_to__first_name__icontains=word) |Q(assign_to__last_name__icontains=word) |Q(assign_to__email__icontains=word)|
                    Q(created_by__first_name__icontains=word) |Q(created_by__last_name__icontains=word) |Q(created_by__email__icontains=word))

        title = request.query_params.get("title", "").strip()
        project = request.query_params.get("project", "").strip()
        # assign_by = request.query_params.get("assign_by", "").strip()
        created_by = request.query_params.get("created_by", "").strip()
        assign_to = request.query_params.get("assign_to", "").strip()
        task_status = request.query_params.get("task_status", "").strip()
        task_status_id = request.query_params.get("task_status_id", "").strip()

        if title:
            tasks = tasks.filter(title__icontains=title)

        if project:
            if not project.isdigit():
                return Response({"project": "Enter a valid project ID."},status=status.HTTP_400_BAD_REQUEST)
            tasks = tasks.filter(project_id=int(project))

        if created_by:
            if not created_by.isdigit():
                return Response({"created_by": "Enter a valid user ID."},status=status.HTTP_400_BAD_REQUEST)
            tasks = tasks.filter(created_by_id=int(created_by))

        if assign_to:
            if not assign_to.isdigit():
                return Response({"assign_to": "Enter a valid user ID."},status=status.HTTP_400_BAD_REQUEST)
            tasks = tasks.filter(assign_to_id=int(assign_to))

        if task_status:
            tasks = tasks.filter(status__status__iexact=task_status)
        if task_status_id:
            if not task_status_id.isdigit():
                return Response({"task_status_id": "Enter a valid task status ID."},status=status.HTTP_400_BAD_REQUEST)
            tasks = tasks.filter(status_id=int(task_status_id)) 

        task_start_date = request.query_params.get("task_start_date", "").strip()
        task_complete_date = request.query_params.get("task_complete_date", "").strip()

        if task_start_date:
            date_value = parse_date(task_start_date)
            if date_value is None:
                return Response({"task_start_date": "Enter date in YYYY-MM-DD format."},status=status.HTTP_400_BAD_REQUEST)
            tasks = tasks.filter(task_start_date=date_value)

        if task_complete_date:
            date_value = parse_date(task_complete_date)
            if date_value is None:
                return Response({"task_complete_date": "Enter date in YYYY-MM-DD format."}, status=status.HTTP_400_BAD_REQUEST)
            tasks = tasks.filter(task_complete_date=date_value)


        start_date_from = request.query_params.get("start_date_from", "").strip()
        start_date_to = request.query_params.get("start_date_to", "").strip()

        if start_date_from:
            date_value = parse_date(start_date_from)
            if date_value is None:
                return Response({"start_date_from": "Enter date in YYYY-MM-DD format."},status=status.HTTP_400_BAD_REQUEST)
            tasks = tasks.filter(task_start_date__gte=date_value)

        if start_date_to:
            date_value = parse_date(start_date_to)
            if date_value is None:
                return Response({"start_date_to": "Enter date in YYYY-MM-DD format."},status=status.HTTP_400_BAD_REQUEST)
            tasks = tasks.filter(task_start_date__lte=date_value)


        complete_date_from = request.query_params.get("complete_date_from", "").strip()
        complete_date_to = request.query_params.get("complete_date_to", "").strip()

        if complete_date_from:
            date_value = parse_date(complete_date_from)
            if date_value is None:
                return Response({"complete_date_from": "Enter date in YYYY-MM-DD format."},status=status.HTTP_400_BAD_REQUEST)
            tasks = tasks.filter(task_complete_date__gte=date_value)

        if complete_date_to:
            date_value = parse_date(complete_date_to)
            if date_value is None:
                return Response(
                    {"complete_date_to": "Enter date in YYYY-MM-DD format."},
                    status=status.HTTP_400_BAD_REQUEST
                )
            tasks = tasks.filter(task_complete_date__lte=date_value)

        # task = get_object_or_404(ProjectTask, pk=id)
        role = request.user.profile.role.lower() if ( request.user.profile and request.user.profile.role) else ""

        if role in ["super admin", "admin"]:
            pass

        elif role == "manager":
            tasks = tasks.filter(
                Q(created_by=request.user) |Q(assign_to=request.user) |Q(project__manager=request.user,created_by__profile__role__iexact="Team Leader")).distinct()

        elif role == "team leader":
            tasks = tasks.filter(
                Q(created_by=request.user) |Q(assign_to=request.user),project__is_deleted=False, project__project_mappings__assigned_to=request.user).distinct()
        elif role == "developer":
            accessible_project_ids = [
                project.id
                for project in Project.objects.filter(project_mappings__assigned_to=request.user,is_deleted=False).distinct()
                if has_current_project_access(request.user, project)
            ]

            tasks = tasks.filter(assign_to=request.user,project_id__in=accessible_project_ids)
            # tasks = tasks.filter( assign_to=request.user,project__is_deleted=False)

        else:
            tasks= tasks.none()

        paginator = Pagination()
        page = paginator.paginate_queryset(tasks, request, view=self)
        serializer = ProjectTaskSerializer(page,many=True,context={"request": request})
        return paginator.get_paginated_response(serializer.data)

    def post(self, request):
        role = request.user.profile.role.lower() if (request.user.profile and request.user.profile.role) else ""
        if role not in ["super admin", "admin", "manager", "team leader"]:
            return Response({"detail": "You do not have permission to create tasks."},status=status.HTTP_403_FORBIDDEN)
        project_id = request.data.get("project")
        if project_id:
            project = get_object_or_404(Project, pk=project_id)

            if project.is_deleted:
                return Response({"detail": "Cannot create a task for a deleted project."},status=status.HTTP_400_BAD_REQUEST)
        
        serializer = ProjectTaskSerializer(data=request.data,context={"request": request})
        serializer.is_valid(raise_exception=True)
        task = serializer.save(created_by=request.user, assign_by=request.user)
        return Response(ProjectTaskSerializer(task,context={"request": request}).data,status=status.HTTP_201_CREATED)
    

class ProjectTaskDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get_object(self, id):    
        return get_object_or_404(ProjectTask, pk=id, is_deleted=False)

    def get(self, request, id):
        task = get_object_or_404(ProjectTask,pk=id)

        if task.is_deleted:
            return Response({"detail": "Task is deleted."},status=status.HTTP_404_NOT_FOUND)

        role = request.user.profile.role.lower() if (
            request.user.profile and request.user.profile.role
        ) else ""
        if role in ["team leader", "developer"]:
            if not has_current_project_access(request.user, task.project):
                return Response({"detail": "You no longer have access to this project."},status=status.HTTP_403_FORBIDDEN)
        
        if role in ["super admin", "admin"]:
            pass
        elif role == "manager":
            if not (
                task.created_by_id == request.user.id
                or (
                    task.project is not None
                    and task.project.manager_id == request.user.id
                    and task.created_by is not None
                    and task.created_by.profile is not None
                    and task.created_by.profile.role.lower() == "team leader"
                )
            ):
                return Response({"detail": "You do not have permission to access this task."},status=status.HTTP_403_FORBIDDEN)
        elif role == "team leader":
            if (
                task.created_by_id != request.user.id
                and task.assign_to_id != request.user.id
            ):
                return Response({"detail": "You do not have permission to access this task."},status=status.HTTP_403_FORBIDDEN)
        
        elif role == "developer":
            if task.assign_to_id != request.user.id:
                return Response({"detail": "You do not have permission to access this task."},status=status.HTTP_403_FORBIDDEN)
        else:
            return Response({"detail": "You do not have permission to access this task."}, status=status.HTTP_403_FORBIDDEN)
        
        serializer = ProjectTaskSerializer(task,context={"request": request})
        return Response(serializer.data)
        
    def put(self, request, id):
        return self._update(request, id, partial=False)

    def patch(self, request, id):
        action = request.data.get("action", "").lower()
        if action == "delete":
            task = get_object_or_404(ProjectTask, pk=id)
            if task.is_deleted:
                return Response({"detail": "Task is already deleted."},status=status.HTTP_400_BAD_REQUEST)
            
            role = request.user.profile.role.lower() if (
                request.user.profile and request.user.profile.role
            ) else ""

            if role not in ["super admin", "admin", "manager", "team leader"]:
                return Response({"detail": "You do not have permission to delete tasks."},status=status.HTTP_403_FORBIDDEN)

            if role not in ["super admin", "admin"] and task.created_by_id != request.user.id:
                return Response({"detail": "You can only delete tasks created by you."},status=status.HTTP_403_FORBIDDEN)
            if role == "team leader":
                mapping_exists = ProjectMapping.objects.filter(project=task.project,assigned_to=request.user).exists()
                if not mapping_exists:
                    return Response({"detail": "You are not assigned to this project."},status=status.HTTP_403_FORBIDDEN)
                
            task.is_deleted = True
            task.modified_by = request.user
            task.modified_at = timezone.now()
            task.save(update_fields=["is_deleted", "modified_by", "modified_at"])
            return Response({"detail": "Task deleted successfully."},status=status.HTTP_200_OK)

        return self._update(request, id, partial=True)

    def _update(self, request, id, partial):
        task = self.get_object(id)
        role= get_user_role(request.user)

        if role in ["team leader", "developer"]:
            if not has_current_project_access(request.user, task.project):
                return Response({"detail": "You no longer have access to this project."},status=status.HTTP_403_FORBIDDEN)
        
        if role not in ["super admin", "admin", "manager", "team leader","developer"]:
            return Response({"detail": "You do not have permission to update tasks."},status=status.HTTP_403_FORBIDDEN)
        creator_role = get_user_role(task.created_by) if task.created_by else ""
        
        if role == "admin" and creator_role == "super admin":
            allowed_fields = {"task_status", "description"}
            if not partial:
                return Response({"detail": "Admin can use PATCH to update task status and description."},status=status.HTTP_403_FORBIDDEN)
            if not set(request.data.keys()).issubset(allowed_fields):
                return Response({"detail": "Admin can update only task status and description."},status=status.HTTP_403_FORBIDDEN)
            
        if role == "team leader":
            if task.created_by_id == request.user.id:
                pass
            elif task.assign_to_id == request.user.id:
                if not partial:
                    return Response({"detail": "Use PATCH to update task status."},status=status.HTTP_403_FORBIDDEN)
                if set(request.data.keys()) != {"task_status"}:
                    return Response({"detail": "Team Leader can update only task status."},status=status.HTTP_403_FORBIDDEN)
            else:
                return Response({"detail": "You can update only tasks created by you or assigned to you."},status=status.HTTP_403_FORBIDDEN)

        elif role == "developer":
            if task.assign_to_id != request.user.id:
                return Response({"detail": "You can update only tasks assigned to you."},status=status.HTTP_403_FORBIDDEN)
            if not partial:
                return Response({"detail": "Use PATCH to update task status."},status=status.HTTP_403_FORBIDDEN)
            if set(request.data.keys()) != {"task_status"}:
                return Response({"detail": "Developer can update only task status."},status=status.HTTP_403_FORBIDDEN)

        elif role == "manager":
            if task.created_by_id != request.user.id:
                return Response({"detail": "You can only update tasks created by you."},status=status.HTTP_403_FORBIDDEN)
        
        serializer = ProjectTaskSerializer(task,data=request.data,partial=partial,context={"request": request})
        serializer.is_valid(raise_exception=True)
        task = serializer.save(modified_by=request.user, modified_at=timezone.now())
        return Response(
            ProjectTaskSerializer(task,context={"request": request}).data)


# SUBTASK

class SubTaskListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        role = get_user_role(request.user)
        subtasks = SubTask.objects.select_related('task','task__project','assign_to','assign_to__profile','status','created_by','created_by__profile','modified_by').filter(is_deleted=False).order_by('-id')
        # if role == "super admin":
        #     pass
        # elif role == "admin":
        #     subtasks = subtasks.exclude(
        #         created_by__profile__role__iexact="super admin"
        #     )
        if role in ["super admin", "admin"]:
            pass
        elif role == "manager":
            subtasks = subtasks.filter(Q(created_by=request.user) |Q(created_by__profile__role__iexact="team leader"))
        elif role == "team leader":
            subtasks = subtasks.filter(created_by=request.user, task__project__project_mappings__assigned_to=request.user)
        elif role == "developer":
            accessible_project_ids = [
                project.id
                for project in Project.objects.filter(project_mappings__assigned_to=request.user,is_deleted=False).distinct()
                if has_current_project_access(request.user, project)
            ]

            subtasks = subtasks.filter(assign_to=request.user,task__project_id__in=accessible_project_ids)
            # subtasks = subtasks.filter(assign_to=request.user)

        else:
            return Response({"detail": "You do not have permission to view subtasks."},status=status.HTTP_403_FORBIDDEN)

        paginator = Pagination()
        page = paginator.paginate_queryset(subtasks, request, view=self)
        serializer = SubTaskSerializer(page, many=True, context={"request": request})
        return paginator.get_paginated_response(serializer.data)

    def post(self, request):
        role = get_user_role(request.user)

        if role not in ["super admin", "admin", "manager", "team leader"]:
            return Response({"detail": "You do not have permission to create subtasks."},status=status.HTTP_403_FORBIDDEN)

        task_id = request.data.get("task")
        if task_id:
            task = get_object_or_404(ProjectTask, pk=task_id)
            if task.is_deleted:
                return Response({"detail": "Cannot create a subtask for a deleted task."},status=status.HTTP_400_BAD_REQUEST)
            if task.project and task.project.is_deleted:
                return Response({"detail": "Cannot create a subtask for a deleted project."},status=status.HTTP_400_BAD_REQUEST)
            if role == "team leader":
                if not has_current_project_access(request.user, task.project):
                    return Response({"detail": "You are not assigned to this project."},status=status.HTTP_403_FORBIDDEN)

    
        serializer = SubTaskSerializer(data=request.data, context={"request": request} )
        serializer.is_valid(raise_exception=True)
        subtask = serializer.save(created_by=request.user,assign_by= request.user)
        return Response(SubTaskSerializer(subtask, context={"request": request}).data,status=status.HTTP_201_CREATED)


class SubTaskDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get_object(self, id):
        return get_object_or_404(SubTask, pk=id)

    def get(self, request, id):
        subtask = self.get_object(id)
        if subtask.is_deleted:
            return Response({"detail": "SubTask is deleted."},status=status.HTTP_404_NOT_FOUND)

        role = get_user_role(request.user)
        creator_role = get_user_role(subtask.created_by) if subtask.created_by else ""

        # if role == "super admin":
        #     pass
        # elif role == "admin":
        #     if creator_role == "super admin":
        #         return Response({"detail": "Admin cannot access Super Admin-created subtasks."},status=status.HTTP_403_FORBIDDEN)
        if role in ["super admin", "admin"]:
            pass
        elif role == "manager":
            if (
                subtask.created_by_id != request.user.id
                and creator_role != "team leader"
            ):
                return Response({"detail": "You do not have permission to access this subtask."}, status=status.HTTP_403_FORBIDDEN)

        elif role == "team leader":
            if subtask.created_by_id != request.user.id:
                return Response( {"detail": "You do not have permission to access this subtask."},status=status.HTTP_403_FORBIDDEN)
        elif role == "developer":
            if subtask.assign_to_id != request.user.id:
                return Response({"detail": "You can only access subtasks assigned to you."},status=status.HTTP_403_FORBIDDEN)
        else:
            return Response( {"detail": "You do not have permission to access this subtask."},status=status.HTTP_403_FORBIDDEN)
        if role in ["team leader", "developer"]:
            if not subtask.task or not has_current_project_access(request.user,subtask.task.project):
                return Response({"detail": "You no longer have access to this project."},status=status.HTTP_403_FORBIDDEN)
            
        serializer = SubTaskSerializer(subtask, context={"request": request})
        return Response(serializer.data)

    def put(self, request, id):
        return self._update(request, id, partial=False)

    def patch(self, request, id):
        subtask = self.get_object(id)

        if subtask.is_deleted:
            return Response({"detail": "SubTask is already deleted."},status=status.HTTP_400_BAD_REQUEST)

        role = get_user_role(request.user)
        if role in ["team leader", "developer"]:
            if not subtask.task or not has_current_project_access(request.user,subtask.task.project):
                return Response({"detail": "You no longer have access to this project."},status=status.HTTP_403_FORBIDDEN)
        
        # creator_role = get_user_role(subtask.created_by) if subtask.created_by else ""

        # if role == "super admin":
        #     pass
        # elif role == "admin":
        #     if creator_role == "super admin":
        #         return Response({"detail": "Admin cannot access Super Admin-created subtasks."},status=status.HTTP_403_FORBIDDEN)
        # elif role == "manager":
        #     if (
        #         subtask.created_by_id != request.user.id
        #         and creator_role != "team leader"
        #     ):
        #         return Response({"detail": "You do not have permission to update this subtask."},status=status.HTTP_403_FORBIDDEN)
        # elif role == "team leader":
        #     if subtask.created_by_id != request.user.id:
        #         return Response({"detail": "You do not have permission to update this subtask."}, status=status.HTTP_403_FORBIDDEN)
        # elif role == "developer":
        #     if subtask.assign_to_id != request.user.id:
        #         return Response({"detail": "You can only update subtasks assigned to you."},status=status.HTTP_403_FORBIDDEN)
        # else:
        #     return Response({"detail": "You do not have permission to update this subtask."},status=status.HTTP_403_FORBIDDEN)

        action = request.data.get("action", "").lower()

        if action == "delete":
            if role == "developer":
                return Response({"detail": "Developer cannot delete subtasks."}, status=status.HTTP_403_FORBIDDEN)
            subtask.is_deleted = True
            subtask.modified_by = request.user
            subtask.modified_at = timezone.now()
            subtask.save(update_fields=[
                "is_deleted",
                "modified_by",
                "modified_at"
            ])
            return Response({"detail": "SubTask deleted successfully."},status=status.HTTP_200_OK)
        return self._update(request, id, partial=True)
        # if role == "developer":
        #     if set(request.data.keys()) != {"subtask_status"}:
        #         return Response({"detail": "Developer can update only task status."},status=status.HTTP_403_FORBIDDEN)

        # serializer = SubTaskSerializer(
        #     subtask,
        #     data=request.data,
        #     partial=True,
        #     context={"request": request}
        # )
        # serializer.is_valid(raise_exception=True)
        # subtask = serializer.save(modified_by=request.user,modified_at=timezone.now())
        # return Response(
        #     SubTaskSerializer(subtask, context={"request": request}).data,status=status.HTTP_200_OK)
    
    def _update(self, request, id, partial):
        subtask = self.get_object(id)

        if subtask.is_deleted:
            return Response({"detail": "SubTask is already deleted."},status=status.HTTP_400_BAD_REQUEST)

        role = get_user_role(request.user)
        if role in ["team leader", "developer"]:
            if not subtask.task or not has_current_project_access(
                request.user,
                subtask.task.project
            ):
                return Response(
                    {"detail": "You no longer have access to this project."},
                    status=status.HTTP_403_FORBIDDEN
                )
        creator_role = get_user_role(subtask.created_by) if subtask.created_by else ""

        if role in ["super admin","admin"]:
            pass
        
        elif role == "manager":
            if subtask.created_by_id != request.user.id and creator_role != "team leader":
                return Response({"detail": "You do not have permission to update this subtask."},status=status.HTTP_403_FORBIDDEN)

        elif role == "team leader":
            if subtask.created_by_id != request.user.id:
                return Response({"detail": "You do not have permission to update this subtask."},status=status.HTTP_403_FORBIDDEN)

        elif role == "developer":
            if subtask.assign_to_id != request.user.id:
                return Response({"detail": "You can only update subtasks assigned to you."},status=status.HTTP_403_FORBIDDEN)

        else:
            return Response({"detail": "You do not have permission to update this subtask."},status=status.HTTP_403_FORBIDDEN)

        if role == "admin"and creator_role == "super admin":
            allowed_fields = {"subtask_status", "description"}
            if not partial:
                return Response({"detail": "Admin can use PATCH to update subtask status and description."},status=status.HTTP_403_FORBIDDEN)
            if not set(request.data.keys()).issubset(allowed_fields):
                return Response({"detail": "Admin can update only subtask status and description."},status=status.HTTP_403_FORBIDDEN)

        if role == "developer":
            if not partial:
                return Response({"detail": "Developer can use PATCH to update subtask status."},status=status.HTTP_403_FORBIDDEN)
            if set(request.data.keys()) != {"subtask_status"}:
                return Response({"detail": "Developer can update only subtask status."},status=status.HTTP_403_FORBIDDEN)

        serializer = SubTaskSerializer(subtask,data=request.data,partial=partial,context={"request": request})
        serializer.is_valid(raise_exception=True)
        subtask = serializer.save(modified_by=request.user,modified_at=timezone.now())
        return Response(SubTaskSerializer(subtask, context={"request": request}).data, status=status.HTTP_200_OK)

# TASK COMMENT
class CommentCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):

        role = get_user_role(request.user)

        comments = Comment.objects.select_related(
            'task',
            'task__project',
            'subtask',
            'subtask__task',
            'subtask__task__project',
            'created_by',
            'modified_by'
        ).filter(
            Q(task__isnull=True) | Q(task__is_deleted=False),
            Q(task__isnull=True) | Q(task__project__isnull=True) |
            Q(task__project__is_deleted=False),
            Q(subtask__isnull=True) | Q(subtask__is_deleted=False),
            Q(subtask__isnull=True) | Q(subtask__task__isnull=True) |
            Q(subtask__task__is_deleted=False),
            Q(subtask__isnull=True) | Q(subtask__task__isnull=True) |
            Q(subtask__task__project__isnull=True) |
            Q(subtask__task__project__is_deleted=False)
        )

        task_access = Q(task__isnull=True)
        subtask_access = Q(subtask__isnull=True)

        if role in ["super admin", "admin"]:
            pass

        elif role == "manager":
            task_access |= (
                Q(task__created_by=request.user) |
                Q(
                    task__project__manager=request.user,
                    task__created_by__profile__role__iexact="team leader"
                )
            )

            subtask_access |= (
                Q(subtask__created_by=request.user) |
                Q(subtask__created_by__profile__role__iexact="team leader")
            )

        elif role == "team leader":
            task_access |= (
                Q(task__created_by=request.user) |
                Q(task__assign_to=request.user)
            )

            subtask_access |= Q(subtask__created_by=request.user)

        elif role == "developer":
            task_access |= Q(task__assign_to=request.user)
            subtask_access |= Q(subtask__assign_to=request.user)

        else:
            comments = comments.none()

        comments = comments.filter(task_access, subtask_access)

        task_id = request.query_params.get("task")
        subtask_id = request.query_params.get("subtask")

        if task_id:
            if not task_id.isdigit():
                return Response({"task": "Enter a valid task ID."},status=status.HTTP_400_BAD_REQUEST)
            comments = comments.filter(task_id=task_id)

        if subtask_id:
            if not subtask_id.isdigit():
                return Response({"subtask": "Enter a valid SubTask ID."},status=status.HTTP_400_BAD_REQUEST)
            comments = comments.filter(subtask_id=subtask_id)

        paginator = Pagination()
        page = paginator.paginate_queryset(comments, request)

        serializer = CommentSerializer(page,many=True,context={"request": request})

        return paginator.get_paginated_response(serializer.data)

    def post(self, request):

        role = get_user_role(request.user)

        serializer = CommentSerializer(data=request.data,context={"request": request})
        serializer.is_valid(raise_exception=True)

        task = serializer.validated_data.get("task")
        subtask = serializer.validated_data.get("subtask")

        if task and (
            task.is_deleted or
            (task.project and task.project.is_deleted)
        ):
            return Response({"detail": "Cannot comment on a deleted task or project."},status=status.HTTP_400_BAD_REQUEST)

        if subtask and (
            subtask.is_deleted or
            (subtask.task and subtask.task.is_deleted) or
            (
                subtask.task and subtask.task.project and
                subtask.task.project.is_deleted
            )
        ):
            return Response({"detail": "Cannot comment on a deleted SubTask, task or project."},status=status.HTTP_400_BAD_REQUEST)

        task_allowed = task is None
        subtask_allowed = subtask is None

        if role in ["super admin", "admin"]:
            task_allowed = True
            subtask_allowed = True

        elif role == "manager":

            if task:
                task_allowed = (
                    task.created_by_id == request.user.id or
                    (
                        task.project and
                        task.project.manager_id == request.user.id and
                        task.created_by and
                        get_user_role(task.created_by) == "team leader"
                    )
                )

            if subtask:
                subtask_allowed = (
                    subtask.created_by_id == request.user.id or
                    (
                        subtask.task is not None
                        and subtask.task.project is not None
                        and subtask.task.project.manager_id == request.user.id
                        and get_user_role(subtask.created_by) == "team leader"
                    )
                )

        elif role == "team leader":

            if task:
                task_allowed = (
                    task.created_by_id == request.user.id or
                    task.assign_to_id == request.user.id
                )

            if subtask:
                subtask_allowed = (
                    subtask.created_by_id == request.user.id
                )

        elif role == "developer":

            if task:
                task_allowed = task.assign_to_id == request.user.id

            if subtask:
                subtask_allowed = subtask.assign_to_id == request.user.id

        if not task_allowed or not subtask_allowed:
            return Response({"detail": "You do not have permission to comment on this task or SubTask."},status=status.HTTP_403_FORBIDDEN)

        comment = serializer.save(created_by=request.user)

        return Response(CommentSerializer(comment,context={"request": request}).data,status=status.HTTP_201_CREATED)


class CommentDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, comment_id):

        comment = get_object_or_404(
            Comment.objects.select_related(
                'task',
                'task__project',
                'subtask',
                'subtask__task',
                'subtask__task__project',
                'created_by'
            ),
            pk=comment_id
        )

        role = get_user_role(request.user)

        task = comment.task
        subtask = comment.subtask

        if task and (
            task.is_deleted or
            (task.project and task.project.is_deleted)
        ):
            return Response({"detail": "Cannot access comments of a deleted task or project."},status=status.HTTP_400_BAD_REQUEST)

        if subtask and (
            subtask.is_deleted or
            (subtask.task and subtask.task.is_deleted) or
            (
                subtask.task and subtask.task.project and
                subtask.task.project.is_deleted
            )
        ):
            return Response({"detail": "Cannot access comments of a deleted SubTask, task or project."},status=status.HTTP_400_BAD_REQUEST)

        task_allowed = task is None
        subtask_allowed = subtask is None

        if role in ["super admin", "admin"]:
            task_allowed = True
            subtask_allowed = True

        elif role == "manager":

            if task:
                task_allowed = (
                    task.created_by_id == request.user.id or
                    (
                        task.project and
                        task.project.manager_id == request.user.id and
                        task.created_by and
                        get_user_role(task.created_by) == "team leader"
                    )
                )

            if subtask:
                subtask_allowed = (
                    subtask.created_by_id == request.user.id or
                    (
                        subtask.created_by and
                        get_user_role(subtask.created_by) == "team leader"
                    )
                )

        elif role == "team leader":

            if task:
                task_allowed = (
                    task.created_by_id == request.user.id or
                    task.assign_to_id == request.user.id
                )

            if subtask:
                subtask_allowed = (subtask.created_by_id == request.user.id)

        elif role == "developer":

            if task:
                task_allowed = task.assign_to_id == request.user.id

            if subtask:
                subtask_allowed = subtask.assign_to_id == request.user.id

        if not task_allowed or not subtask_allowed:
            return Response({"detail": "You do not have permission to view this comment."},status=status.HTTP_403_FORBIDDEN)

        serializer = CommentSerializer(comment,context={"request": request})

        return Response(serializer.data, status=status.HTTP_200_OK)

    def patch(self, request, comment_id):

        comment = get_object_or_404(
            Comment.objects.select_related(
                'task',
                'task__project',
                'subtask',
                'subtask__task',
                'subtask__task__project'
            ),
            pk=comment_id
        )

        if comment.created_by_id != request.user.id:
            return Response({"detail": "You can only update your own comments."},status=status.HTTP_403_FORBIDDEN)

        serializer = CommentSerializer( comment,data=request.data,partial=True,context={"request": request})

        serializer.is_valid(raise_exception=True)

        task = serializer.validated_data.get("task", comment.task)
        subtask = serializer.validated_data.get("subtask", comment.subtask)

        if task and (
            task.is_deleted or
            (task.project and task.project.is_deleted)
        ):
            return Response({"detail": "Cannot update comments of a deleted task or project."},status=status.HTTP_400_BAD_REQUEST)

        if subtask and (
            subtask.is_deleted or
            (subtask.task and subtask.task.is_deleted) or
            (
                subtask.task and subtask.task.project and
                subtask.task.project.is_deleted
            )
        ):
            return Response({"detail": "Cannot update comments of a deleted SubTask, task or project."},status=status.HTTP_400_BAD_REQUEST)

        role = get_user_role(request.user)

        task_allowed = task is None
        subtask_allowed = subtask is None

        if role in ["super admin", "admin"]:
            task_allowed = True
            subtask_allowed = True

        elif role == "manager":
            if task:
                task_allowed = (
                    task.created_by_id == request.user.id or
                    (
                        task.project and
                        task.project.manager_id == request.user.id and
                        task.created_by and
                        get_user_role(task.created_by) == "team leader"
                    ))
            if subtask:
                subtask_allowed = (
                    subtask.created_by_id == request.user.id or
                    (
                        subtask.created_by and
                        get_user_role(subtask.created_by) == "team leader"))

        elif role == "team leader":
            if task:
                task_allowed = (
                    task.created_by_id == request.user.id or
                    task.assign_to_id == request.user.id
                )
            if subtask:
                subtask_allowed = (subtask.created_by_id == request.user.id)

        elif role == "developer":
            if task:
                task_allowed = task.assign_to_id == request.user.id
            if subtask:
                subtask_allowed = subtask.assign_to_id == request.user.id
        if not task_allowed or not subtask_allowed:
            return Response({"detail": "You do not have permission to update this comment."},status=status.HTTP_403_FORBIDDEN)

        comment = serializer.save(modified_by=request.user,modified_at=timezone.now())

        return Response(CommentSerializer(comment,context={"request": request}).data,status=status.HTTP_200_OK)

    def delete(self, request, comment_id):
        comment = get_object_or_404(Comment, pk=comment_id)
        if comment.created_by_id != request.user.id:
            return Response({"detail": "You can only delete your own comments."},status=status.HTTP_403_FORBIDDEN)
        comment.delete()
        return Response({"detail": "Comment deleted successfully."},status=status.HTTP_200_OK)





# class CommentView(APIView):
#     permission_classes = [IsAuthenticated]

#     def get(self, request, comment_id=None):
#         role= get_user_role(request.user)

#         if comment_id is not None:
#             comment = get_object_or_404(
#                 Comment.objects.select_related(
#                     'task',
#                     'task__project',
#                     'sub_task',
#                     'created_by',
#                     'modified_by',
#                 ),pk=comment_id)

#             task= comment.task
#             subtask= comment.subtask
#             serializer = CommentSerializer(comment,context={"request": request})
#             return Response(serializer.data, status=status.HTTP_200_OK)
                
#         project_task_id = request.query_params.get("project_task")
#         sub_task_id = request.query_params.get("sub_task")

    #     if bool(project_task_id) == bool(sub_task_id):
    #         return Response({"detail": "Provide either project_task or sub_task ID."},status=status.HTTP_400_BAD_REQUEST)
        
    #     if project_task_id:
    #         if not project_task_id.isdigit():
    #             return Response({"project_task": "Enter a valid project task ID."},status=status.HTTP_400_BAD_REQUEST)

    #         task = get_object_or_404(ProjectTask,pk=project_task_id)
    #         if task.is_deleted:
    #             return Response({"detail": "Cannot access comments of a deleted task."},status=status.HTTP_400_BAD_REQUEST)
    #         comments = task.comments.select_related(
    #                 'task',
    #                 'task__project',
    #                 'sub_task',
    #                 'user'
    #             ).order_by('-id')

    #     else:
    #         if not sub_task_id.isdigit():
    #             return Response({"sub_task": "Enter a valid SubTask ID."},status=status.HTTP_400_BAD_REQUEST)

    #         subtask = get_object_or_404(SubTask, pk=sub_task_id)
    #         if subtask.is_deleted:
    #             return Response({"detail": "Cannot access comments of a deleted SubTask."},status=status.HTTP_400_BAD_REQUEST)
    #         if subtask.task and subtask.task.is_deleted:
    #             return Response({"detail": "Cannot access comments of a deleted task."},status=status.HTTP_400_BAD_REQUEST)

    #         comments = subtask.comments.select_related(
    #             'task',
    #             'task__project',
    #             'sub_task',
    #             'user'
    #         ).order_by('-id')

    #     serializer = TaskCommentSerializer(comments,many=True, context={"request": request})
    #     return Response(serializer.data, status=status.HTTP_200_OK)

    # def post(self, request, comment_id=None):
    #     project_task_id = request.data.get("project_task")
    #     sub_task_id = request.data.get("sub_task")

    #     if bool(project_task_id) == bool(sub_task_id):
    #         return Response({"detail": "Provide either project_task or sub_task ID."},status=status.HTTP_400_BAD_REQUEST)
    #     role = request.user.profile.role.lower() if request.user.profile else ""

    #     if  project_task_id:
    #         if not str(project_task_id).isdigit():
    #             return Response({"project_task": "Enter a valid project task ID."},status=status.HTTP_400_BAD_REQUEST)
        
    #         task = get_object_or_404( ProjectTask,pk=project_task_id)
    #         if task.is_deleted:
    #             return Response({"detail": "Cannot comment on a deleted task."},status=status.HTTP_400_BAD_REQUEST)
    #         if task.project and task.project.is_deleted:
    #             return Response({"detail": "Cannot comment on a deleted project."},status=status.HTTP_400_BAD_REQUEST)
    #     else:
    #         if not str(sub_task_id).isdigit():
    #             return Response({"sub_task": "Enter a valid SubTask ID."},status=status.HTTP_400_BAD_REQUEST)

    #         subtask = get_object_or_404(SubTask, pk=sub_task_id)
    #         if subtask.is_deleted:
    #             return Response({"detail": "Cannot comment on a deleted SubTask."},status=status.HTTP_400_BAD_REQUEST)
    #         if subtask.task and subtask.task.is_deleted:
    #             return Response({"detail": "Cannot comment on a deleted task."},status=status.HTTP_400_BAD_REQUEST)
    #         if subtask.task and subtask.task.project and subtask.task.project.is_deleted:
    #             return Response({"detail": "Cannot comment on a deleted project."},status=status.HTTP_400_BAD_REQUEST)

    #     serializer = TaskCommentSerializer(data=request.data,context={"request": request})
    #     serializer.is_valid(raise_exception=True)
    #     comment = serializer.save(user=request.user)
    #     return Response(TaskCommentSerializer(comment,context={"request": request}).data, status=status.HTTP_201_CREATED)
    
    # def patch(self, request, comment_id=None):
    #     # role = request.user.profile.role.lower() if request.user.profile else ""

    #     if comment_id is None:
    #         return Response({"comment_id": "Comment ID is required in URL."},status=status.HTTP_400_BAD_REQUEST)
    #     comment = get_object_or_404(
    #         TaskComment.objects.select_related(
    #             'task',
    #             'sub_task',
    #             'user'),
    #             pk=comment_id)

    #     if comment.user_id != request.user.id:
    #         return Response({"detail": "You can only update your own comments."},status=status.HTTP_403_FORBIDDEN)

    #     if comment.task and comment.task.is_deleted:
    #         return Response({"detail": "Cannot update comments of a deleted task."},status=status.HTTP_400_BAD_REQUEST)

    #     if comment.sub_task and comment.sub_task.is_deleted:
    #         return Response({"detail": "Cannot update comments of a deleted SubTask."},status=status.HTTP_400_BAD_REQUEST)

    #     serializer = TaskCommentSerializer(comment,data=request.data,partial=True,context={"request": request})

    #     serializer.is_valid(raise_exception=True)
    #     comment = serializer.save()
    #     return Response(TaskCommentSerializer(comment,context={"request": request}).data, status=status.HTTP_200_OK)


    # def delete(self, request, comment_id=None):

    #     if comment_id is None:
    #         return Response({"comment_id": "Comment ID is required in URL."},status=status.HTTP_400_BAD_REQUEST)
    #     comment = get_object_or_404(TaskComment, pk=comment_id)

    #     if comment.user_id != request.user.id:
    #         return Response({"detail": "You can only delete your own comments."}, status=status.HTTP_403_FORBIDDEN)
    #     comment.delete()
    #     return Response({"detail": "Comment deleted successfully."}, status=status.HTTP_200_OK)



class MassUpdateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        model_name = request.data.get("model", "")
        ids = request.data.get("ids")
        field = request.data.get("field")
        value = request.data.get("value")

        if not isinstance(model_name, str) or not model_name.strip():
            return Response({"model": "Model name is required."},status=status.HTTP_400_BAD_REQUEST)

        model_name = model_name.strip().lower().replace("_", "").replace(" ", "")

        models = {
            "user": (User, UserUpdateSerializer),
            "client": (Client, ClientSerializer),
            "project": (Project, ProjectSerializer),
            "projecttask": (ProjectTask, ProjectTaskSerializer),
            "subtask": (SubTask, SubTaskSerializer),
        }

        if model_name not in models:
            return Response({"model": "Invalid model. Allowed models: User, Client, Project, ProjectTask and SubTask."},status=status.HTTP_400_BAD_REQUEST)

        if not isinstance(ids, list) or not ids:
            return Response({"ids": "Provide a non-empty list of IDs."},status=status.HTTP_400_BAD_REQUEST)

        if not isinstance(field, str) or not field.strip():
            return Response({"field": "Field is required."},status=status.HTTP_400_BAD_REQUEST)

        field = field.strip()

        if "value" not in request.data:
            return Response({"value": "Value is required."},status=status.HTTP_400_BAD_REQUEST)

        valid_ids = []

        for item in ids:
            if isinstance(item, bool) or not isinstance(item, int) or item <= 0:
                return Response({"ids": "Only positive integer IDs are allowed."},status=status.HTTP_400_BAD_REQUEST)

            if item in valid_ids:
                return Response({"ids": "Duplicate IDs are not allowed."},status=status.HTTP_400_BAD_REQUEST)

            valid_ids.append(item)

        model, serializer_class = models[model_name]
        role = get_user_role(request.user)

        try:
            with transaction.atomic():

                objects = list(model.objects.select_for_update().filter(id__in=valid_ids))

                found_ids = [obj.id for obj in objects]
                invalid_ids = [item for item in valid_ids if item not in found_ids]

                if invalid_ids:
                    raise ValidationError({"ids": f"Invalid IDs: {invalid_ids}."})

                serializers = []

                for obj in objects:

                    serializer = serializer_class(obj,data={field: value},partial=True,context={"request": request})

                    if field not in serializer.fields:
                        raise ValidationError({ "field": f"{field} is not a valid field for {model_name}."})

                    if serializer.fields[field].read_only:
                        raise ValidationError({ "field": f"{field} cannot be updated."})

                    # USER
                    if model_name == "user":

                        if obj.status == User.Status.INACTIVE:
                            raise ValidationError({"detail": f"User with ID {obj.id} is deleted."})

                        if admin_cannot_access_user(request, obj):
                            raise PermissionDenied( "Admin cannot update Super Admin data.")

                        if role not in ["super admin", "admin"]:
                            if obj.id != request.user.id:
                                raise PermissionDenied("You can only update your own data.")

                            if field == "profile":
                                raise PermissionDenied( "You cannot change your own profile." )

                        if field in ["username", "email", "phone", "status"]:
                            raise ValidationError({"field": f"{field} cannot be updated through mass update."})

                        if field == "password" and role not in ["super admin", "admin"]:
                            raise PermissionDenied("Only Super Admin and Admin can update password.")

                    # CLIENT
                    elif model_name == "client":

                        if role not in ["super admin", "admin", "manager"]:
                            raise PermissionDenied( "You do not have permission to update clients.")

                        if field == "status":
                            raise ValidationError({ "status": "Client status cannot be updated."})

                        creator_role = (get_user_role(obj.created_by) if obj.created_by else "")

                        if role == "admin" and creator_role == "super admin":
                            raise PermissionDenied("Admin cannot update Super Admin-created clients.")

                        if role == "manager" and creator_role in ["super admin", "admin"]:
                            raise PermissionDenied("Manager cannot update Admin or Super Admin-created clients.")

                    # PROJECT
                    elif model_name == "project":

                        if obj.is_deleted:
                            raise ValidationError({"detail": f"Project with ID {obj.id} is deleted."})

                        if role not in ["super admin", "admin", "manager"]:
                            raise PermissionDenied("You do not have permission to update projects.")

                        creator_role = (get_user_role(obj.created_by) if obj.created_by else "")

                        if role == "admin" and creator_role == "super admin":
                            raise PermissionDenied("Admin cannot update Super Admin-created projects.")

                        if role == "manager":
                            if obj.manager_id != request.user.id:
                                raise PermissionDenied("You can update only your assigned projects.")

                            if field not in ["project_status", "description"]:
                                raise PermissionDenied("Manager can update only project status and description.")

                        if role == "admin" and creator_role == "super admin":
                            if field not in ["project_status", "description"]:
                                raise PermissionDenied( "Admin can update only project status and description of Super Admin-created projects.")

                    # PROJECT TASK
                    elif model_name == "projecttask":
                        if obj.is_deleted:
                           raise ValidationError({"detail": f"Task with ID {obj.id} is deleted."})
                        if not obj.project or not has_current_project_access(request.user, obj.project):
                            raise PermissionDenied("You do not have current access to this task's project.")

                        creator_role = (get_user_role(obj.created_by) if obj.created_by else "")
                        if role == "admin" and creator_role == "super admin":
                            raise PermissionDenied("Admin cannot update Super Admin-created tasks.")

                        if role not in ["super admin", "admin", "manager", "team leader", "developer"]:
                            raise PermissionDenied("You do not have permission to update tasks.")

                        if role == "manager":
                            if obj.created_by_id != request.user.id:
                                raise PermissionDenied( "You can update only tasks created by you.")

                        elif role == "team leader":
                            if obj.created_by_id == request.user.id:
                                pass
                            elif obj.assign_to_id == request.user.id:
                                if field != "task_status":
                                    raise PermissionDenied("You can update only task status.")
                            else:
                                raise PermissionDenied("You can update only tasks created by you or assigned to you.")

                        elif role == "developer":
                            if obj.assign_to_id != request.user.id:
                                raise PermissionDenied("You can update only tasks assigned to you.")
                            if field != "task_status":
                                raise PermissionDenied("Developer can update only task status.")

                    # SUBTASK
                    elif model_name == "subtask":
                        if obj.is_deleted:
                            raise ValidationError({ "detail": f"SubTask with ID {obj.id} is deleted."})
                        if not obj.task or not obj.task.project:
                            raise ValidationError({"detail": "SubTask does not have a valid project."})
                        if not has_current_project_access(request.user, obj.task.project):
                            raise PermissionDenied("You do not have current access to this subtask's project.")

                        creator_role = (get_user_role(obj.created_by) if obj.created_by else "")

                        if role == "super admin":
                            pass

                        elif role == "admin":
                            if creator_role == "super admin":
                                raise PermissionDenied("Admin cannot update Super Admin-created subtasks.")

                        elif role == "manager":
                            if (
                                obj.created_by_id != request.user.id
                                and creator_role != "team leader"
                            ):
                                raise PermissionDenied("You do not have permission to update this subtask.")

                        elif role == "team leader":

                            if obj.created_by_id == request.user.id:
                                pass

                            elif obj.assign_to_id == request.user.id:
                                if field != "subtask_status":
                                    raise PermissionDenied("You can update only subtask status.")

                            else:
                                raise PermissionDenied("You can update only subtasks created by you or assigned to you.")

                        elif role == "developer":
                            if obj.assign_to_id != request.user.id:
                                raise PermissionDenied("You can update only subtasks assigned to you.")
                            if field != "subtask_status":
                                raise PermissionDenied("Developer can update only subtask status." )

                        else:
                            raise PermissionDenied("You do not have permission to update subtasks.")

                    serializer.is_valid(raise_exception=True)

                    if model_name == "user" and role == "admin":
                        selected_profile = serializer.validated_data.get("profile")

                        if (
                            selected_profile
                            and selected_profile.role.lower() == "super admin"
                        ):
                            raise PermissionDenied("Admin cannot assign the Super Admin role.")

                    serializers.append(serializer)

                updated_objects = []

                for serializer in serializers:
                    obj = serializer.save(modified_by=request.user,modified_at=timezone.now())
                    updated_objects.append(obj)

                response_data = [
                    serializer_class(obj,context={"request": request}).data
                    for obj in updated_objects
                ]

            return Response(
                {
                    "detail": "Mass update successful.",
                    "model": model.__name__,
                    "updated_count": len(updated_objects),
                    "result": response_data
                },status=status.HTTP_200_OK)

        except (ValidationError, PermissionDenied):
            raise



class MassDeleteView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):

        model_name = request.data.get("model")
        raw_ids = request.data.get("ids")

        if not model_name or not isinstance(model_name, str):
            return Response(
                {"model": "Model name is required."}, status=status.HTTP_400_BAD_REQUEST)

        if not isinstance(raw_ids, list) or not raw_ids:
            return Response(
                {"ids": "IDs must be a non-empty list."},status=status.HTTP_400_BAD_REQUEST)

        ids = []

        for value in raw_ids:
            if isinstance(value, bool):
                return Response({"ids": "Only integer IDs are allowed."},status=status.HTTP_400_BAD_REQUEST )

            if isinstance(value, int):
                obj_id = value
            elif isinstance(value, str) and value.isdigit():
                obj_id = int(value)
            else:
                return Response({"ids": "Only integer IDs are allowed."},status=status.HTTP_400_BAD_REQUEST)

            if obj_id <= 0:
                return Response({"ids": "IDs must be greater than zero."},status=status.HTTP_400_BAD_REQUEST)

            ids.append(obj_id)

        ids = list(dict.fromkeys(ids))

        model_key = model_name.strip().lower().replace(" ", "")
        model_map = {
            "user": User,
            "client": Client,
            "project": Project,
            "projecttask": ProjectTask,
            "subtask": SubTask,
            "profile": Profile,
            "status": Status,
            "project_type": Project_Type,
            "projecttype": Project_Type,
            "projectattachement": ProjectAttachement,
            "projectattachment": ProjectAttachement,
            "comment": Comment,
        }

        Model = model_map.get(model_key)
        if Model is None:
            return Response({"model": "Invalid or unsupported model name."},status=status.HTTP_400_BAD_REQUEST)

        role = get_user_role(request.user)
        now = timezone.now()
        files_to_remove = []

        try:
            with transaction.atomic():
                objects = list( Model.objects.select_for_update().filter(pk__in=ids))
                found_ids = [obj.id for obj in objects]
                missing_ids = [i for i in ids if i not in found_ids]
                if missing_ids:
                    return Response({
                            "detail": "Some records do not exist.",
                            "invalid_ids": missing_ids,
                            "deleted_count": 0},status=status.HTTP_404_NOT_FOUND)

                # USER
                if Model == User:
                    if role not in ["super admin", "admin"]:
                        return Response({"detail": "Only Super Admin and Admin can delete users."},status=status.HTTP_403_FORBIDDEN)
                    for obj in objects:
                        if admin_cannot_access_user(request, obj):
                            return Response({ "detail": "Admin cannot delete Super Admin data."},status=status.HTTP_403_FORBIDDEN)
                        if obj.status == User.Status.INACTIVE:
                            return Response({"detail": "User is already deleted."},status=status.HTTP_400_BAD_REQUEST)

                # CLIENT
                elif Model == Client:
                    for obj in objects:
                        if obj.status == Client.Status.INACTIVE:
                            return Response({"detail": "Client is already deleted."},status=status.HTTP_400_BAD_REQUEST)

                # PROJECT
                elif Model == Project:
                    if role not in ["super admin", "admin"]:
                        return Response({"detail": "You do not have permission to delete projects."},status=status.HTTP_403_FORBIDDEN)
                    for obj in objects:
                        if obj.is_deleted:
                            return Response({"detail": "Project is already deleted."},status=status.HTTP_400_BAD_REQUEST)
                        creator_role = (
                            get_user_role(obj.created_by)
                            if obj.created_by else "")
                        if role == "admin" and creator_role == "super admin":
                            return Response({"detail": "Admin cannot delete Super Admin-created projects."},status=status.HTTP_403_FORBIDDEN)

                # PROJECT TASK
                elif Model == ProjectTask:
                    if role not in ["super admin", "admin", "manager", "team leader"]:
                        return Response({"detail": "You do not have permission to delete tasks."}, status=status.HTTP_403_FORBIDDEN)

                    for obj in objects:
                        if obj.is_deleted:
                            return Response({"detail": "Task is already deleted."},status=status.HTTP_400_BAD_REQUEST)
                        if role not in ["super admin", "admin"]:
                            if obj.created_by_id != request.user.id:
                                return Response({"detail": "You can only delete tasks created by you."},status=status.HTTP_403_FORBIDDEN)
                        if role == "team leader":
                            mapping_exists = ProjectMapping.objects.filter( project=obj.project,assigned_to=request.user).exists()
                            if not mapping_exists:
                                return Response({"detail": "You are not assigned to this project."},status=status.HTTP_403_FORBIDDEN)

                # SUBTASK
                elif Model == SubTask:

                    for obj in objects:
                        if obj.is_deleted:
                            return Response({ "detail": "SubTask is already deleted."},status=status.HTTP_400_BAD_REQUEST)
                        creator_role = (
                            get_user_role(obj.created_by)
                            if obj.created_by else ""
                        )
                        if role == "super admin":
                            pass
                        elif role == "admin":
                            if creator_role == "super admin":
                                return Response({"detail": "Admin cannot access Super Admin-created subtasks."},status=status.HTTP_403_FORBIDDEN)
                        elif role == "manager":
                            if (
                                obj.created_by_id != request.user.id
                                and creator_role != "team leader"
                            ):
                                return Response({ "detail": "You do not have permission to delete this subtask."},status=status.HTTP_403_FORBIDDEN)

                        elif role == "team leader":
                            if obj.created_by_id != request.user.id:
                                return Response({"detail": "You can delete only subtasks created by you."},status=status.HTTP_403_FORBIDDEN)

                        else:
                            return Response({"detail": "You do not have permission to delete subtasks."},status=status.HTTP_403_FORBIDDEN )

                # PROFILE
                elif Model == Profile:

                    if role not in ["super admin", "admin"]:
                        return Response({"detail": "You do not have permission to delete profiles."},status=status.HTTP_403_FORBIDDEN)

                    for obj in objects:
                        if obj.is_default:
                            return Response({"detail": "Default profile cannot be deleted."},status=status.HTTP_400_BAD_REQUEST)
                        creator_role = (
                            get_user_role(obj.created_by)
                            if obj.created_by else ""
                        )
                        if role == "admin" and creator_role == "super admin":
                            return Response({"detail": "Admin cannot delete profiles created by Super Admin.",},status=status.HTTP_403_FORBIDDEN)

                # STATUS
                elif Model == Status:
                    if role not in ["super admin", "admin", "manager"]:
                        return Response({"detail": "You do not have permission to delete statuses."},status=status.HTTP_403_FORBIDDEN)

                    for obj in objects:
                        if obj.is_default:
                            return Response({ "detail": "Default status cannot be deleted."},status=status.HTTP_400_BAD_REQUEST)
                        creator_role = (
                            get_user_role(obj.created_by) if obj.created_by else "")

                        if role == "admin" and creator_role == "super admin":
                            return Response( {"detail": "Admin cannot delete Super Admin-created data"},status=status.HTTP_403_FORBIDDEN)
                        if (
                            role == "manager"
                            and creator_role in ["super admin", "admin"]
                        ):
                            return Response({"detail": "Manager cannot delete Admin or Super Admin-created data.",},status=status.HTTP_403_FORBIDDEN)

                # PROJECT TYPE
                elif Model == Project_Type:
                    if role not in ["super admin", "admin", "manager"]:
                        return Response({"detail": "You do not have permission to delete project types."},status=status.HTTP_403_FORBIDDEN)
                    for obj in objects:
                        if obj.is_default:
                            return Response({"detail": "Default project type cannot be deleted."},status=status.HTTP_400_BAD_REQUEST )
                        creator_role = (get_user_role(obj.created_by) if obj.created_by else "")

                        if role == "admin" and creator_role == "super admin":
                            return Response({ "detail": "Admin cannot delete Super Admin-created data.",},status=status.HTTP_403_FORBIDDEN)
                        if (
                            role == "manager"
                            and creator_role in ["super admin", "admin"]):
                            return Response( {"detail": "Manager cannot delete Admin or Super Admin-created data."},status=status.HTTP_403_FORBIDDEN)

                # PROJECT ATTACHMENT
                elif Model == ProjectAttachement:

                    if role not in ["super admin", "admin", "manager"]:
                        return Response({"detail": "You do not have permission to delete attachments."},status=status.HTTP_403_FORBIDDEN)
                    project_ids = {obj.project_id for obj in objects}

                    if len(project_ids) != 1 or None in project_ids:
                        return Response({"detail": "Select attachments from one project at a time."},status=status.HTTP_400_BAD_REQUEST)

                    project = objects[0].project

                    if project.is_deleted:
                        return Response({"detail": "Project is already deleted."},status=status.HTTP_400_BAD_REQUEST)
                    
                    if role == "manager" and project.manager_id != request.user.id:
                        return Response({"detail": "You can delete attachments only from your assigned projects."},status=status.HTTP_403_FORBIDDEN)
                    if role == "manager":
                        for obj in objects:
                            if obj.created_by_id != request.user.id:
                                return Response( {"detail": "You can delete only attachments uploaded by you.",},status=status.HTTP_403_FORBIDDEN)

                    for obj in objects:
                        if obj.file:
                            files_to_remove.append((obj.file.storage, obj.file.name))

                # TASK COMMENT
                elif Model == Comment:

                    for obj in objects:
                        if obj.user_id != request.user.id:
                            return Response({"detail": "You can only delete your own comments.",},status=status.HTTP_403_FORBIDDEN)

                # PERFORM DELETE
                for obj in objects:

                    if Model == User:
                        obj.status = User.Status.INACTIVE
                        obj.modified_by = request.user
                        obj.modified_at = now
                        obj.save(
                            update_fields=[
                                "status",
                                "modified_by",
                                "modified_at"])

                    elif Model == Client:
                        obj.status = Client.Status.INACTIVE
                        obj.modified_by = request.user
                        obj.modified_at = now
                        obj.save(
                            update_fields=[
                                "status",
                                "modified_by",
                                "modified_at"
                            ])

                    elif Model in [Project, ProjectTask, SubTask]:
                        obj.is_deleted = True
                        obj.modified_by = request.user
                        obj.modified_at = now
                        obj.save(
                            update_fields=[
                                "is_deleted",
                                "modified_by",
                                "modified_at"])

                    else:
                        obj.delete()

                # Update parent project when attachments are deleted
                if Model == ProjectAttachement:
                    project.modified_by = request.user
                    project.modified_at = now
                    project.save(update_fields=["modified_by", "modified_at"])

        except ProtectedError:
            return Response({"detail": "Some records are being used and cannot be deleted. Nothing was deleted.",},status=status.HTTP_400_BAD_REQUEST)

        for storage, name in files_to_remove:
            storage.delete(name)

        return Response({"detail": f"{len(objects)} {model_name} records deleted successfully.","deleted_ids": ids },status=status.HTTP_200_OK)


# USER RESTORE
class UserRestoreView(APIView):
    permission_classes=[IsAuthenticated]
    def post(self, request, id=None):
        raw= request.query_params.get("ids","") + "," + str(request.data.get("ids","")).strip("[]")
        ids= {int(x) for x in raw.replace(" ","").split(",") if x.isdigit()}
        if id:
            ids.add(id)
        users= User.objects.filter(pk__in=ids, status=User.Status.INACTIVE)       
        restored_users = list(users.select_related("profile"))
        if not restored_users:
            return Response({"detail": "No inactive user found for given ids."}, status=status.HTTP_400_BAD_REQUEST)

        now = timezone.now()
        with transaction.atomic():
            users.update(status=User.Status.ACTIVE)
            client_emails = [
            user.email
            for user in restored_users
            if user.profile
            and user.profile.role
            and user.profile.role.lower() == "client"
            and user.email
        ]
            Client.objects.filter(email__in=client_emails).update(status=Client.Status.ACTIVE)
        return Response({"detail": "Users restored successfully."}, status=status.HTTP_200_OK)


# CLIENT RESTORE
class ClientRestoreView(APIView):
    permission_classes=[IsAuthenticated]
    def post(self, request, id=None):
        raw= request.query_params.get("ids","") + "," + str(request.data.get("ids","")).strip("[]")
        ids= {int(x) for x in raw.replace(" ","").split(",") if x.isdigit()}
        if id:
            ids.add(id)
        clients= Client.objects.filter(pk__in=ids, status=Client.Status.INACTIVE)
        restored= list(clients.values_list("id", flat=True))
        if not restored:
            return Response({"detail": "No inactive client found for given ids."}, status=status.HTTP_400_BAD_REQUEST)
        clients.update(status=Client.Status.ACTIVE)
        return Response({"detail": "client restored successfully."}, status=status.HTTP_200_OK)


# PROJECT RESTORE
class ProjectRestoreView(APIView):
    permission_classes=[IsAuthenticated]
    def post(self, request, id=None):
        raw= request.query_params.get("ids","") + "," + str(request.data.get("ids","")).strip("[]")
        ids= {int(x) for x in raw.replace(" ","").split(",") if x.isdigit()}
        if id:
            ids.add(id)
        projects= Project.objects.filter(pk__in=ids, is_deleted=True)
        restored= list(projects.values_list("id", flat=True))
        if not restored:
            return Response({"detail": "No deleted project found for given ids."}, status=status.HTTP_400_BAD_REQUEST)
        projects.update(is_deleted=False)
        return Response({"detail": "Projects restored successfully."}, status=status.HTTP_200_OK)


# TASK RESTORE
class ProjectTaskRestoreView(APIView):
    permission_classes = [IsAuthenticated]
    def post(self, request, id):
        task = get_object_or_404(ProjectTask,pk=id,is_deleted=True)
        task.is_deleted = False
        task.save(update_fields=['is_deleted'])
        return Response({"detail": "Task restored successfully."},status=status.HTTP_200_OK)

  

