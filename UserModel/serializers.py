from rest_framework import serializers
from datetime import date
from .models import User,UserContact, UserAddress, Client,Status, Project,Project_Type, ProjectAttachement,ProjectMapping, Profile, ProjectTask,SubTask,Comment
from .utils import get_user_role, has_current_project_access, get_primary_email
from django.utils import timezone
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Lower


class StrictPrimaryKeyRelatedField(serializers.PrimaryKeyRelatedField):

    def to_internal_value(self, data):
        if isinstance(data, bool) or not isinstance(data, int):
            raise serializers.ValidationError( "ID must be an integer.")

        return super().to_internal_value(data)


class StrictIDOrNameRelatedField(serializers.Field):

    def __init__(self, queryset, **kwargs):
        self.queryset = queryset
        super().__init__(**kwargs)

    def to_internal_value(self, data):

        if isinstance(data, bool):
            raise serializers.ValidationError(  "Provide an integer ID or a valid name." )

        if isinstance(data, int):
            obj = self.queryset.filter(id=data).first()

        elif isinstance(data, str):
            value = data.strip()

            if not value:
                raise serializers.ValidationError( "This field cannot be empty." )

            if value.isdigit():
                raise serializers.ValidationError(  "ID must be an integer.")

            obj = self.queryset.filter(status__iexact=value).first()

        else:
            raise serializers.ValidationError("Provide an integer ID or a valid name." )

        if obj is None:
            raise serializers.ValidationError( "The selected value does not exist." )

        return obj

    def to_representation(self, value):
        return value.pk if value else None

USER_FIELDS= [
    'id','username','email','first_name','last_name',
    'profile','date_of_birth','gender','nationality','image',
    'blood_group','phone','emergency_contact_name','emergency_contact_number','password',
    'emergency_contact_relationship','status','created_by','created_at','modified_by','modified_at'
]


class StrictContactIDField(serializers.IntegerField):
    def to_internal_value(self, data):
        if isinstance(data, bool) or not isinstance(data, int):
            raise serializers.ValidationError("ID must be a valid integer.")
        if data <= 0:
            raise serializers.ValidationError("ID must be a positive integer.")
        return super().to_internal_value(data)


class UserContactSerializer(serializers.ModelSerializer):
    id = StrictContactIDField(required=False)
    email = serializers.EmailField(required=False,allow_null=True,allow_blank=False,validators=[])
    phone = serializers.CharField(required=False,allow_null=True,allow_blank=False,validators=[])
    is_primary = serializers.BooleanField(required=False)

    class Meta:
        model = UserContact
        fields = ["id", "email", "phone", "is_primary"]
        # read_only_fields = ["id"]

    def validate(self, attrs):
        contact_id = attrs.get("id")
        email = attrs.get("email")
        phone = attrs.get("phone")
        # is_primary = attrs.get("is_primary", False)

        if not contact_id and not email and not phone:
            raise serializers.ValidationError( "Email or phone is required for a contact.")
        
        # if is_primary and not email:
        #     raise serializers.ValidationError( "Primary contact must contain an email.")
        return attrs

    def validate_email(self, value):
        return value.strip() if value else value

    def validate_phone(self, value):
        return value.strip() if value else value

    @classmethod
    def validate_contact_list(cls, contacts, user=None, partial=False):

        if not contacts:
            raise serializers.ValidationError(
                "At least one contact is required."
            )

        ids = [
            item["id"]
            for item in contacts
            if item.get("id")
        ]

        if len(ids) != len(set(ids)):
            raise serializers.ValidationError(
                "Duplicate contact IDs are not allowed."
            )

        # ---------------- CREATE VALIDATION ----------------

        if user is None:

            for item in contacts:

                if item.get("id"):
                    raise serializers.ValidationError(
                        "Contact ID is not allowed during user creation."
                    )

                if not item.get("email") and not item.get("phone"):
                    raise serializers.ValidationError(
                        "Email or phone is required."
                    )

            emails = [
                item["email"].lower()
                for item in contacts
                if item.get("email")
            ]

            phones = [
                item["phone"]
                for item in contacts
                if item.get("phone")
            ]

            if not emails:
                raise serializers.ValidationError(
                    "At least one email is required."
                )

            if len(emails) != len(set(emails)):
                raise serializers.ValidationError(
                    "Duplicate email in contacts."
                )

            if len(phones) != len(set(phones)):
                raise serializers.ValidationError(
                    "Duplicate phone number in contacts."
                )

            for email in emails:
                if UserContact.objects.filter(
                    email__iexact=email
                ).exists():
                    raise serializers.ValidationError(
                        "Email already exists."
                    )

            for phone in phones:
                if UserContact.objects.filter(phone=phone).exists():
                    raise serializers.ValidationError(
                        "Phone number already exists."
                    )

            primary_items = [
                item for item in contacts
                if item.get("is_primary") is True
            ]

            if len(primary_items) > 1:
                raise serializers.ValidationError(
                    "Only one primary contact is allowed."
                )

            if primary_items and not primary_items[0].get("email"):
                raise serializers.ValidationError(
                    "A phone-only contact cannot be primary."
                )

            # If primary is not provided, first email becomes primary.
            if not primary_items:
                primary_contact = next(
                    item for item in contacts
                    if item.get("email")
                )
                primary_contact["is_primary"] = True

            return contacts

        # ---------------- UPDATE VALIDATION ----------------

        existing_contacts = {
            contact.id: contact
            for contact in UserContact.objects.filter(user=user).order_by("id")
        }

        for contact_id in ids:
            if contact_id not in existing_contacts:
                raise serializers.ValidationError(
                    f"Contact ID {contact_id} does not exist for this user."
                )

        # Build final contacts state.
        final_contacts = {}

        # PATCH: retain omitted contacts.
        if partial:
            for contact_id, contact in existing_contacts.items():
                final_contacts[contact_id] = {
                    "email": contact.email,
                    "phone": contact.phone,
                    "is_primary": contact.is_primary
                }

        # PUT: retain only IDs sent in payload.
        else:
            for item in contacts:
                if item.get("id"):
                    contact = existing_contacts[item["id"]]

                    final_contacts[contact.id] = {
                        "email": contact.email,
                        "phone": contact.phone,
                        "is_primary": contact.is_primary
                    }

        incoming_items = {}

        explicitly_unselected = set()

        for index, item in enumerate(contacts):

            contact_id = item.get("id")

            if contact_id:

                contact = existing_contacts[contact_id]

                email = item.get("email", contact.email)
                phone = item.get("phone", contact.phone)

                is_primary = item.get(
                    "is_primary",
                    contact.is_primary
                )

                if (
                    contact.is_primary
                    and item.get("is_primary") is True
                ):
                    raise serializers.ValidationError(
                        "This contact is already primary."
                    )

                if item.get("is_primary") is False:
                    explicitly_unselected.add(contact_id)

                final_contacts[contact_id] = {
                    "email": email,
                    "phone": phone,
                    "is_primary": is_primary
                }

                incoming_items[contact_id] = item

            else:

                if not item.get("email") and not item.get("phone"):
                    raise serializers.ValidationError(
                        "Email or phone is required for a new contact."
                    )

                key = f"new_{index}"

                final_contacts[key] = {
                    "email": item.get("email"),
                    "phone": item.get("phone"),
                    "is_primary": item.get("is_primary", False)
                }

                incoming_items[key] = item

        # Validate final email and phone values.
        emails = [
            str(item["email"]).strip().lower()
            for item in final_contacts.values()
            if item.get("email")
        ]

        phones = [
            str(item["phone"]).strip()
            for item in final_contacts.values()
            if item.get("phone")
        ]

        if not emails:
            raise serializers.ValidationError(
                "At least one email is required."
            )

        if len(emails) != len(set(emails)):
            raise serializers.ValidationError(
                "Duplicate email in contacts."
            )

        if len(phones) != len(set(phones)):
            raise serializers.ValidationError(
                "Duplicate phone number in contacts."
            )

        # Only IDs retained in final state are excluded.
        # final_existing_ids = [
        #     key for key in final_contacts
        #     if isinstance(key, int)
        # ]

        for email in emails:
            if UserContact.objects.filter(email__iexact=email).exclude(user=user).exists():
                raise serializers.ValidationError( "Email already exists.")

        for phone in phones:
            if UserContact.objects.filter(phone=phone).exclude(user=user).exists():
                raise serializers.ValidationError( "Phone number already exists." )

        # Explicitly selected primary contacts.
        selected_primary = [
            item for item in contacts
            if item.get("is_primary") is True
        ]

        if len(selected_primary) > 1:
            raise serializers.ValidationError(
                "Only one primary contact is allowed."
            )

        primary_key = None

        if selected_primary:

            selected = selected_primary[0]

            if selected.get("id"):
                primary_key = selected["id"]
            else:
                primary_key = next(
                    key for key, value in incoming_items.items()
                    if value is selected
                )

            if not final_contacts[primary_key].get("email"):
                raise serializers.ValidationError(
                    "A phone-only contact cannot be primary."
                )

        else:

            # Keep current primary if it is still selected.
            for key, value in final_contacts.items():

                if (
                    value.get("is_primary")
                    and value.get("email")
                    and key not in explicitly_unselected
                ):
                    primary_key = key
                    break

            if primary_key is None:

                for key, value in final_contacts.items():

                    if (
                        value.get("email")
                        and key not in explicitly_unselected
                    ):
                        primary_key = key
                        break

            if primary_key is None:
                raise serializers.ValidationError(
                    "One primary email is required."
                )

        # Normalize payload so update_contacts receives
        # the final primary selection.
        if primary_key in incoming_items:

            incoming_items[primary_key]["is_primary"] = True

        else:

            contacts.append({
                "id": primary_key,
                "is_primary": True
            })

        return contacts


    # @transaction.atomic
    # def create(self, validated_data):

    #     user = self.context.get("user")

    #     if user is None:
    #         raise serializers.ValidationError("User is required.")

    #     is_primary = validated_data.get("is_primary", False)

    #     if is_primary:
    #         UserContact.objects.filter( user=user, is_primary=True).update(is_primary=False)

    #     elif validated_data.get("email"):
    #         existing_primary = UserContact.objects.filter(  user=user,  is_primary=True, email__isnull=False ).exists()

    #         if not existing_primary:
    #             is_primary = True

    #     validated_data.pop("is_primary", None)

    #     return UserContact.objects.create(user=user, is_primary=is_primary, **validated_data)

    # @transaction.atomic
    # def update(self, instance, validated_data):

    #     request = self.context.get("request")
    #     current_user = request.user if request else None

    #     is_primary_provided = "is_primary" in validated_data
    #     requested_primary = validated_data.get( "is_primary", instance.is_primary )

    #     if (
    #         is_primary_provided
    #         and instance.is_primary
    #         and requested_primary is True
    #     ):
    #         raise serializers.ValidationError({"is_primary": "This contact is already primary." })

    #     if requested_primary and not validated_data.get("email", instance.email ):
    #         raise serializers.ValidationError({"is_primary": "A phone-only contact cannot be primary." })

    #     if requested_primary:
    #         UserContact.objects.filter( user=instance.user, is_primary=True  ).exclude( id=instance.id ).update(
    #             is_primary=False,
    #             modified_by=current_user
    #         )

    #     for field, value in validated_data.items():
    #         setattr(instance, field, value)

    #     instance.is_primary = requested_primary
    #     instance.modified_by = current_user
    #     instance.save()

    #     if (
    #         is_primary_provided
    #         and requested_primary is False
    #         and not UserContact.objects.filter(user=instance.user, is_primary=True, email__isnull=False).exists()
    #     ):
    #         next_contact = UserContact.objects.filter(
    #             user=instance.user,
    #             email__isnull=False
    #         ).exclude( id=instance.id ).order_by("id").first()

    #         if next_contact is None:
    #             raise serializers.ValidationError({"is_primary": "At least one primary email must remain."})

    #         next_contact.is_primary = True
    #         next_contact.save(update_fields=["is_primary"])

    #     return instance


class UserAddressSerializer(serializers.Serializer):
    id = StrictContactIDField(required=False)
    address = serializers.CharField(required=False)
    city = serializers.CharField(max_length=100, required=False)
    state = serializers.CharField(max_length=100, required=False)
    country = serializers.CharField(max_length=100, required=False)
    zipcode = serializers.CharField(max_length=20, required=False)
    is_primary = serializers.BooleanField(required=False)
    # class Meta:
    #     model = UserAddress
    #     fields = ['id', 'address', 'city', 'state', 'country', 'zipcode', 'is_primary']
    #     read_only_fields = ['id']

    def validate(self, attrs):
        if not attrs.get("id"):
            required_fields = ['address', 'city', 'state', 'country', 'zipcode']
            for field in required_fields:
                if not attrs.get(field):
                    raise serializers.ValidationError({field: f"{field} is required."})
        return attrs
    

class UserCreateSerializer(serializers.ModelSerializer):
    contacts = UserContactSerializer(many=True, required=True)
    addresses = UserAddressSerializer(many=True, required=False)
    password= serializers.CharField(write_only=True, required= False,allow_blank=False)
    profile= serializers.CharField(required=True)

    class Meta:
        model= User
        fields= [
            'id', 'username', 'first_name', 'last_name','contacts','addresses',
            'profile', 'date_of_birth', 'gender', 'nationality',
            'image', 'blood_group', 'emergency_contact_name',
            'emergency_contact_number', 'emergency_contact_relationship',
            'password',  'status', 'created_by', 'created_at','modified_by', 'modified_at'
        ]
        read_only_fields= ['id','status','created_by','modified_by','created_at','modified_at']
        
    
    # def to_internal_value(self, data):
    #     contacts = data.get("contacts", [])
    #     if isinstance(contacts, list):
    #         for contact in contacts:
    #             if isinstance(contact, dict) and "phone" in contact:
    #                 phone = contact["phone"]
    #                 if isinstance(phone, bool) or not isinstance(phone, int):
    #                     raise serializers.ValidationError({ "contacts": { "phone": "Phone number must be an integer."}})
    #     return super().to_internal_value(data)

    def validate_username(self, value):
        if value and User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("A user with this username already exists.")
        return value
    
    
    # def validate_contacts(self, value):
    #     if not value:
    #         raise serializers.ValidationError("At least one contact is required.")
       
    #     emails = []
    #     phones=[]
    #     primary_contacts = []
        
    #     for item in value:
    #         if item.get("id"):
    #             raise serializers.ValidationError("Contact ID is not allowed during user creation.")
    #             # errors.append("Contact ID is not allowed during user creation.")
    #             # continue

    #         email = item.get("email")
    #         phone = item.get("phone")

    #         if not email and not phone:
    #             raise serializers.ValidationError("Email or phone is required for each contact." )
    #         if email:
    #             # has_email = True
    #             normalized_email = email.strip().lower()

    #             if normalized_email in emails:
    #                 # errors.append("Email is duplicated in contacts.")
    #                 raise serializers.ValidationError("Duplicate email in contacts.")
                
    #             emails.append(normalized_email)

    #             if UserContact.objects.filter(email__iexact=email).exists():
    #                 # errors.append("Email already exists.")
    #                 raise serializers.ValidationError("This Email already exists.")

    #         if phone:
    #             # normalized_phone = phone.strip()
    #             # has_phone = True
    #             if phone in phones:
    #                 # errors.append("Phone number is duplicated in contacts.")
    #                 raise serializers.ValidationError("Duplicate phone number in contacts.")
                
    #             phones.append(phone)
    #             if item.get("is_primary") is True:
    #                 if not email:
    #                     raise serializers.ValidationError( "A phone-only contact cannot be primary.")
    #             primary_contacts.append(item)

    #             if UserContact.objects.filter( phone=phone).exists():
    #                 # errors.append(f"Phone number already exists.")
    #                 raise serializers.ValidationError("This phone number already exists.")

    #     if not emails:
    #         # errors.append("At least one email is required.")
    #         raise serializers.ValidationError("At least one email is required.")

    #     if len(primary_contacts) > 1:
    #         raise serializers.ValidationError("Only one primary email contact is allowed." )

    #     if not primary_contacts:
    #         primary_contact = next( item for item in value if item.get("email"))
    #         primary_contact["is_primary"] = True

    #     for email in emails:
    #         if UserContact.objects.filter(email__iexact=email).exists():
    #             raise serializers.ValidationError(f"The email '{email}' is already registered." )

    #     for phone in phones:
    #         if UserContact.objects.filter(phone=phone).exists():
    #             raise serializers.ValidationError( f"The phone number '{phone}' is already registered.")

    #     return value


    def validate_addresses(self, value):
        
        # if not value:
        #     raise serializers.ValidationError("At least one address is required.")
        ids = [item["id"] for item in value if item.get("id")]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Duplicate address IDs are not allowed.")
        
        # primary_count = sum(1 for item in value if item.get('is_primary') is True)
        # if primary_count == 0:
        #     raise serializers.ValidationError("One primary address is required.")
        # elif primary_count > 1:
        #     raise serializers.ValidationError( "Only one address can be primary.")

        required_fields = ["address", "city", "state", "country", "zipcode"]

        for item in value:
            address_id = item.get("id")
            if address_id:
                # if not UserAddress.objects.filter( id=address_id,user=self.instance).exists():
                raise serializers.ValidationError("Address ID is not allowed during user creation.")
            else:
                for field in required_fields:
                    if not item.get(field):
                        raise serializers.ValidationError(f"{field} is required for a new address.")

        return value

    def validate(self, attrs):
        unknown_fields = set(self.initial_data.keys()) - set(self.fields.keys())
        if unknown_fields:
            errors= {}
            for field in unknown_fields:
                if field == "email":
                    errors[field] = ( "Email must be provided inside the 'contacts' list.")
                elif field == "phone":
                    errors[field] = ("Phone number must be provided inside the 'contacts' list.")
                else:
                    errors[field] = f"'{field}' is not a valid field."

            raise serializers.ValidationError(errors)

        
        # required_fields= ['email','profile']
        # errors={}

        # for field in required_fields:
        #     value= attrs.get(field)
        #     if value is None or not str(value).strip():
        #         errors[field]= f"{field} is requird."
        # if errors:
        #     raise serializers.ValidationError(errors)
        
        profile_value = self.initial_data.get('profile')
        if isinstance(profile_value, bool):
            raise serializers.ValidationError({"profile": "Profile must be an integer ID or a valid role."})

        if isinstance(profile_value, int):
            profile = Profile.objects.filter(id=profile_value).first()

        elif isinstance(profile_value, str):
            profile_value = profile_value.strip()

            if not profile_value:
                raise serializers.ValidationError({'profile': 'Profile is required.'})
            if profile_value.isdigit():
                raise serializers.ValidationError({ "profile": "Profile ID must be an integer, not a string."})
            profile = Profile.objects.filter(role__iexact=profile_value).first()
        else:
            raise serializers.ValidationError({ "profile": "Profile must be an integer ID or a valid role." })
        if profile is None:
            raise serializers.ValidationError({ 'profile': 'Profile does not exist.'})
        attrs['profile'] = profile     
        if "contacts" in attrs:
            attrs["contacts"] = UserContactSerializer.validate_contact_list(attrs["contacts"])
        return attrs
    
    @ transaction.atomic
    def create(self, validated_data):
        contacts = validated_data.pop("contacts")
        addresses = validated_data.pop("addresses", [])
        password = validated_data.pop("password", None)
        # primary_contact = next( item for item in contacts if item.get("is_primary") and item.get("email"))
        primary_contact = next(item for item in contacts if item.get("is_primary") and item.get("email"))
        if not password:
            password = primary_contact["email"].split("@")[0] + "@123"
            validated_data["is_password_default"] = True
        else:
            validated_data["is_password_default"] = False

        user = User(**validated_data)
        user.set_password(password)
        user.save()

        # primary_phone_item = next(
        #     (
        #         item for item in phone_items
        #         if item.get("is_primary") is True
        #     ),
        #     phone_items[0]
        # )

        for item in contacts:
            UserContact.objects.create(
                user=user,
                email=item.get("email"),
                phone=item.get("phone"),
                is_primary=item.get("is_primary", False)
                # is_primary=(item is primary_email_item)
            )

        # for item in phone_items:
        #     UserContact.objects.create(
        #         user=user,
        #         contact_type=UserContact.ContactType.PHONE,
        #         phone=item["phone"],
        #         is_primary=item.get("is_primary",False)
        #     )

        # primary_address = next(
        #     (
        #         item for item in addresses
        #         if item.get("is_primary") is True
        #     ),
        #     addresses[0] if addresses else None
        # )

        for item in addresses:
            UserAddress.objects.create(
                user=user,
                address=item["address"],
                city=item["city"],
                state=item["state"],
                country=item["country"],
                zipcode=item["zipcode"],
                is_primary=item.get("is_primary",False)
            )

        return user


class StatusSerializer(serializers.ModelSerializer):
    status = serializers.CharField(required=False)
    class Meta:
        model = Status
        fields = ['id', 'status', 'is_default']
        read_only_fields = ['id', 'is_default']

    def validate_status(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Status is required.")
        statuses = Status.objects.filter(status__iexact=value)
        if self.instance:
            statuses = statuses.exclude(pk=self.instance.pk)
        if statuses.exists():
            raise serializers.ValidationError( "This status already exists." )
        return value

    def validate(self, attrs):
        unknown_fields = set(self.initial_data.keys()) - set(self.fields.keys())
        if unknown_fields:
            raise serializers.ValidationError({field: "This field does not exist."for field in unknown_fields})
        if not self.partial and 'status' not in attrs:
            raise serializers.ValidationError({ 'status': 'Status is required.'})
        return attrs
    
class UserSerializer(serializers.ModelSerializer):
    profile= serializers.SerializerMethodField() 
    created_by= serializers.SerializerMethodField() 
    modified_by= serializers.SerializerMethodField() 
    contacts = serializers.SerializerMethodField()
    addresses = serializers.SerializerMethodField()
    # emails = serializers.SerializerMethodField()
    # phones = serializers.SerializerMethodField()
    # password = serializers.CharField(write_only=True,required=False,allow_blank=False)
    
    class Meta:
        model=User
        fields= [
            'id', 'username', 'first_name', 'last_name','contacts',
            'profile', 'date_of_birth', 'gender', 'nationality',
            'image', 'blood_group', 'addresses', 'emergency_contact_name',
            'emergency_contact_number', 'emergency_contact_relationship',
            'status', 'created_by', 'created_at','modified_by', 'modified_at'
        ]
        read_only_fields= fields

    

    def get_contacts(self, obj):
        return [
            {
                'id': item.id,
                'email': item.email,
                'phone': item.phone,
                'is_primary': item.is_primary
            }
            for item in obj.contacts.all()
        ]

    def get_addresses(self, obj):
        addresses = obj.addresses.all()

        return [
            {
                'id': item.id,
                'address': item.address,
                'city': item.city,
                'state': item.state,
                'country': item.country,
                'zipcode': item.zipcode,
                'is_primary': item.is_primary
            }
            for item in addresses
        ]
    
    def get_profile(self,obj):
        if obj.profile is None:
            return None
        return {"id":obj.profile.id, 
                "role": obj.profile.role,
                "is_default":obj.profile.is_default}

    def get_created_by(self, obj):
        user= obj.created_by
        if user is None:
            return None
        profile= None
        if user.profile:
            profile={
                "id": user.profile.id,
                "role":user.profile.role,
                "is_default":user.profile.is_default
            }
        return {
            "id":user.id,
            "first_name": user.first_name,
            "last_name": user.last_name,
            # "email": user.email,
            "email": UserContact.objects.filter(
                user=user,
                email__isnull=False,
                is_primary=True
            ).values_list("email", flat=True).first(),
            "profile":profile
        }
    def get_modified_by(self, obj):
        user= obj.modified_by
        if user is None:
            return None
        profile= None
        if user.profile:
            profile={
                "id": user.profile.id,
                "role":user.profile.role,
                "is_default":user.profile.is_default
            }
        return {
            "id":user.id,
            "first_name": user.first_name,
            "last_name": user.last_name,
            # "email": user.email,
            "email": UserContact.objects.filter(
                user=user,
                email__isnull=False,
                is_primary=True
            ).values_list("email", flat=True).first(),
            "profile":profile
        }
    
    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.modified_at is None:
            data.pop('modified_by', None)
            data.pop('modified_at', None)
        
        return data


class UserUpdateSerializer(serializers.ModelSerializer):

    profile = serializers.JSONField(
        required=False,allow_null=True,
        error_messages={
            "does_not_exist": "Invalid profile ID. Please provide a valid profile.",
            "incorrect_type": "Profile ID must be a valid integer."
        })

    contacts = UserContactSerializer(many=True, required=False)
    addresses = UserAddressSerializer(many=True, required=False)
    password = serializers.CharField(write_only=True,required=False,allow_blank=False)

    class Meta:
        model = User
        fields = [
            'id', 'username', 'first_name', 'last_name','contacts',
            'profile', 'date_of_birth', 'gender', 'nationality',
            'image', 'blood_group', 'addresses','emergency_contact_name', 
            'emergency_contact_number','emergency_contact_relationship', 'password',
            'status','created_by', 'created_at', 'modified_by', 'modified_at'
        ]
        read_only_fields = ['id', 'status', 'created_by', 'created_at','modified_by', 'modified_at']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if not self.partial:
            create_fields = UserCreateSerializer().fields

            for field_name, field in self.fields.items():
                if field_name in create_fields and not field.read_only:
                    field.required = create_fields[field_name].required


    def validate_username(self, value):
        if User.objects.filter(username__iexact=value).exclude( pk=self.instance.pk).exists():
            raise serializers.ValidationError("A user with this username already exists.")
        return value

    # def validate_contacts(self, value):
    #     if not value:
    #         raise serializers.ValidationError("Contacts cannot be empty.")
        
    #     existing_contacts = {
    #         contact.id: contact
    #         for contact in UserContact.objects.filter(user=self.instance)
    #     }
    #     ids = [item["id"] for item in value if item.get("id")]
    #     # errors=[]
    #     if len(ids) != len(set(ids)):
    #         # errors.append("Duplicate contact IDs are not allowed.")
    #         raise serializers.ValidationError( "Duplicate contact IDs are not allowed.")

    #     # email_values = []
    #     # phone_values=[]
    #     # primary_email_count = 0
    #     # primary_phone_count = 0

    #     for contact_id in ids:
    #         if contact_id not in existing_contacts:
    #             raise serializers.ValidationError(f"Contact ID {contact_id} does not exist for this user.")

    #     # Build final state: PATCH retains omitted contacts; PUT removes them.
    #     final_contacts = {}
    #     if self.partial:
    #         for contact_id, contact in existing_contacts.items():
    #             final_contacts[contact_id] = {
    #                 "email": contact.email,
    #                 "phone": contact.phone,
    #                 "is_primary": contact.is_primary
    #             }

    #     else:
    #         for item in value:
    #            if item.get("id"):
    #                 contact = existing_contacts[item["id"]]
    #                 final_contacts[contact.id] = {
    #                     "email": contact.email,
    #                     "phone": contact.phone,
    #                     "is_primary": contact.is_primary
    #                 }

    #     selected_primary = []

    #     for index, item in enumerate(value):

    #         contact_id = item.get("id")

    #         if contact_id:
    #             contact = existing_contacts[contact_id]

    #             email = item.get("email", contact.email)
    #             phone = item.get("phone", contact.phone)
    #             is_primary = item.get("is_primary", contact.is_primary)

    #             if (
    #                 contact.is_primary
    #                 and item.get("is_primary") is True
    #             ):
    #                 raise serializers.ValidationError( f"Contact ID {contact_id} is already primary.")

    #             final_contacts[contact_id] = {
    #                 "email": email,
    #                 "phone": phone,
    #                 "is_primary": is_primary
    #             }

    #         else:
    #             email = item.get("email")
    #             phone = item.get("phone")
    #             is_primary = item.get("is_primary", False)

    #             if not email and not phone:
    #                 raise serializers.ValidationError("Email or phone is required for a new contact." )

    #             final_contacts[f"new_{index}"] = {
    #                 "email": email,
    #                 "phone": phone,
    #                 "is_primary": is_primary
    #             }

    #         if item.get("is_primary") is True:
    #             if not email:
    #                 raise serializers.ValidationError( "A phone-only contact cannot be primary." )
    #             selected_primary.append(item)

    #     emails = [
    #         item["email"].strip().lower()
    #         for item in final_contacts.values()
    #         if item.get("email")
    #     ]

    #     phones = [
    #         item["phone"].strip()
    #         for item in final_contacts.values()
    #         if item.get("phone")
    #     ]

    #     if not emails:
    #         raise serializers.ValidationError( "At least one email is required for the user." )

    #     if len(emails) != len(set(emails)):
    #         raise serializers.ValidationError("Duplicate email in contacts." )

    #     if len(phones) != len(set(phones)):
    #         raise serializers.ValidationError( "Duplicate phone number in contacts." )

    #     # Check duplicates belonging to other users.
    #     for email in emails:
    #         if UserContact.objects.filter(
    #             email__iexact=email
    #         ).exclude(user=self.instance).exists():
    #             raise serializers.ValidationError(  f"The email '{email}' is already registered." )

    #     for phone in phones:
    #         if UserContact.objects.filter(phone=phone).exclude(user=self.instance).exists():
    #             raise serializers.ValidationError(f"The phone number '{phone}' is already registered.")

    #     if len(selected_primary) > 1:
    #         raise serializers.ValidationError("Only one primary email contact is allowed.")

    #     # Explicitly selected primary takes priority.
    #     if selected_primary:

    #         selected = selected_primary[0]

    #         for contact in final_contacts.values():
    #             contact["is_primary"] = False

    #         selected_id = selected.get("id")

    #         if selected_id:
    #             final_contacts[selected_id]["is_primary"] = True
    #         else:
    #             new_key = f"new_{value.index(selected)}"
    #             final_contacts[new_key]["is_primary"] = True

    #     else:
    #         primary_contacts = [
    #             (contact_id, contact)
    #             for contact_id, contact in final_contacts.items()
    #             if contact.get("is_primary") and contact.get("email")
    #         ]

    #         if len(primary_contacts) == 0:
    #             replacement = next(
    #                 (
    #                     (contact_id, contact)
    #                     for contact_id, contact in final_contacts.items()
    #                     if contact.get("email")
    #                     and contact.get("is_primary") is not False
    #                 ),
    #                 None
    #             )

    #             if replacement is None:
    #                 raise serializers.ValidationError( "At least one primary email is required.")

    #             replacement_id, replacement_contact = replacement
    #             replacement_contact["is_primary"] = True

    #             # If replacement is an existing contact omitted from PATCH,
    #             # add it to the update payload so update_contacts can promote it.
    #             if isinstance(replacement_id, int):
    #                 value.append({ "id": replacement_id, "is_primary": True})

    #         elif len(primary_contacts) > 1:
    #             raise serializers.ValidationError("Only one primary email contact is allowed." )

    #     # Final state must contain exactly one primary email.
    #     primary_count = sum(
    #         1 for contact in final_contacts.values()
    #         if contact.get("is_primary") and contact.get("email")
    #     )

    #     if primary_count != 1:
    #         raise serializers.ValidationError( "Exactly one primary email is required.")

    #     return value 

    def validate_addresses(self, value):
        ids = [item['id'] for item in value if item.get("id")]

        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Duplicate address IDs are not allowed.")

        # primary_count = sum( 1 for item in value if item.get('is_primary') is True)
        # if primary_count > 1:
        #     raise serializers.ValidationError("Only one address can be primary.")

        required_address_fields = ['address', 'city', 'state', 'country', 'zipcode']

        for item in value:
            if item.get("id"):
                if not UserAddress.objects.filter( id=item['id'], user=self.instance ).exists():
                    raise serializers.ValidationError( f"Invalid address ID: {item['id']}.")
            else:
                for field in required_address_fields:
                    if not item.get(field):
                        raise serializers.ValidationError(f"{field} is required for a new address.")

        return value

    def validate(self, attrs):
        unknown_fields = set(self.initial_data.keys()) - set(self.fields.keys())
        if unknown_fields:
            raise serializers.ValidationError({field: "This field does not exist." for field in unknown_fields})

        # if "username" in self.initial_data:
        #     raise serializers.ValidationError({ "username": "Username cannot be updated."})

        if "email" in self.initial_data:
            raise serializers.ValidationError({"detail": "Email cannot be updated directly. Use contacts"})

        if "phone" in self.initial_data:
            raise serializers.ValidationError({"detail": "Phone cannot be updated directly. Use contacts."})

        if "status" in self.initial_data:
            raise serializers.ValidationError({"status": "Status cannot be updated."})
        
        if 'profile' in attrs:
            profile_value = attrs['profile']

            if isinstance(profile_value, bool):
                raise serializers.ValidationError({"profile": "Profile must be an integer ID or a valid role."})

            if isinstance(profile_value, int):
                if profile_value <= 0:
                    raise serializers.ValidationError({"profile": "Profile ID must be a positive integer."})

                profile = Profile.objects.filter(id=profile_value).first()

            elif isinstance(profile_value, str):
                profile_value = profile_value.strip()
                if not profile_value:
                    raise serializers.ValidationError({'profile': 'Profile cannot be empty.'})

                if profile_value.isdigit():
                    raise serializers.ValidationError({ "profile": "Profile ID must be an integer, not a string."})
                profile = Profile.objects.filter( role__iexact=profile_value).first()

            else:
                raise serializers.ValidationError({"profile": "Profile must be an integer ID or a valid role."})
            
            if profile is None:
                raise serializers.ValidationError({'profile': 'Profile does not exist.'})
            attrs['profile'] = profile
        if "contacts" in attrs:
            attrs["contacts"] = UserContactSerializer.validate_contact_list(
                attrs["contacts"],
                user=self.instance,
                partial=self.partial
            )
        return attrs

    @transaction.atomic
    def update(self, instance, validated_data):
        # emails = validated_data.pop('emails', None)
        # phones = validated_data.pop('phones', None)
        contacts = validated_data.pop('contacts', None)
        addresses = validated_data.pop('addresses', None)
        password = validated_data.pop('password', None)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        if password:
            instance.set_password(password)
            instance.is_password_default = False
        instance.save()

        # if emails is not None:
        #     self.update_emails(instance, emails)
        # if phones is not None:
        #     self.update_phones(instance, phones)

        if contacts is not None:
            self.update_contacts(instance, contacts)
        if addresses is not None:
            self.update_addresses(instance, addresses)
        return instance
    
    def update_contacts(self, instance, contacts):
        old_primary_email = UserContact.objects.filter( user=instance, is_primary=True, email__isnull=False ).values_list("email", flat=True).first()
        current_contacts = UserContact.objects.filter(user=instance)

        # PUT: payload mein jo existing IDs nahi hain unhe delete karo.
        if not self.partial:
            existing_ids = set( current_contacts.values_list("id", flat=True))

            payload_ids = {
                item["id"]
                for item in contacts
                if item.get("id")
            }

            remove_ids = existing_ids - payload_ids
            current_contacts.filter(id__in=remove_ids).delete()

        selected_primary = None
        for item in contacts:
            contact_id = item.get("id")
            if contact_id:
                contact = UserContact.objects.get(id=contact_id, user=instance)

                if "email" in item:
                    contact.email = item["email"]
                if "phone" in item:
                    contact.phone = item["phone"]
                if item.get("is_primary") is False:
                    contact.is_primary = False
                elif item.get("is_primary") is True:
                    selected_primary = contact
                contact.save()

            else:
                contact = UserContact.objects.create( user=instance,  email=item.get("email"), phone=item.get("phone"), is_primary=False)
                if item.get("is_primary") is True:
                    selected_primary = contact

        # If a new primary was selected, unset the previous primary.
        if selected_primary:
            UserContact.objects.filter( user=instance).update(is_primary=False)
            selected_primary.is_primary = True
            selected_primary.save(update_fields=["is_primary"])

        # else:

        #     current_primary = UserContact.objects.filter( user=instance, is_primary=True,  email__isnull=False  ).first()

        #     if current_primary is None:
        #         next_contact = UserContact.objects.filter(user=instance,  email__isnull=False  ).order_by("id").first()
        #         if next_contact is None:
        #             raise serializers.ValidationError({ "contacts": "At least one email is required."})

        #         UserContact.objects.filter( user=instance).update(is_primary=False)
        #         next_contact.is_primary = True
        #         next_contact.save(update_fields=["is_primary"])

        new_primary_email = UserContact.objects.filter( user=instance, is_primary=True, email__isnull=False).values_list("email", flat=True).first()

        # Update default password when primary email changes.
        if (
            instance.is_password_default
            and old_primary_email
            and new_primary_email
            and old_primary_email.lower() != new_primary_email.lower()
        ):
            new_password = new_primary_email.split("@")[0] + "@123"
            instance.set_password(new_password)
            instance.save(update_fields=["password"])


    def update_addresses(self, instance, addresses):
        current_addresses = UserAddress.objects.filter(user=instance)

        if not self.partial:

            existing_ids = set(current_addresses.values_list("id", flat=True))

            payload_ids = {
                item["id"]
                for item in addresses
                if item.get("id")
            }

            remove_ids = existing_ids - payload_ids

            current_addresses.filter( id__in=remove_ids).delete()

        # current_primary = current_addresses.filter(
        #     is_primary=True
        # ).first()

        # primary_item = next(
        #     (item for item in addresses if item.get('is_primary') is True),
        #     None
        # )

        # replacement_address = None

        # if primary_item is None and current_primary:
        #     current_item = next(
        #         (
        #             item for item in addresses
        #             if item.get('id') == current_primary.id
        #         ),
        #         None
        #     )

        #     if current_item and current_item.get('is_primary') is False:
        #         replacement_item = next(
        #             (
        #                 item for item in addresses
        #                 if item.get('id') != current_primary.id
        #             ),
        #             None
        #         )

        #         if replacement_item:
        #             primary_item = replacement_item
        #         else:
        #             replacement_address = current_addresses.exclude(
        #                 id=current_primary.id
        #             ).first()

        #     elif current_item:
        #         primary_item = current_item

        #     else:
        #         replacement_address = current_primary

        for item in addresses:
            address_id = item.get('id')

            if address_id:
                address = current_addresses.get(id=address_id)
            else:
                address = UserAddress(user=instance)

            for field in ['address', 'city', 'state', 'country', 'zipcode']:
                if field in item:
                    setattr(address, field, item[field])

            if item.get("is_primary") is True:
                current_addresses.update(is_primary=False)
                address.is_primary = True
            elif item.get("is_primary") is False:
                address.is_primary = False
            address.save()

        # if not current_addresses.filter(is_primary=True).exists():
        #     first_address = current_addresses.order_by("id").first()

        #     if first_address:
        #         first_address.is_primary = True
        #         first_address.save(update_fields=["is_primary"])
        #     else:
        #         raise serializers.ValidationError({"addresses": "One address must be primary."})  

#profile
class ProfileSerializer(serializers.ModelSerializer):

    class Meta:
        model= Profile
        fields=['id','role','is_default']
        read_only_fields=['id','is_default']

    def validate_role(self,value):
        if value is None or not value.strip():
            raise serializers.ValidationError("role is required.")
        value= value.strip()       

        role_name = value.replace(" ", "")
        if not role_name.isascii() or not role_name.isalpha():
            raise serializers.ValidationError("Role must contain only letters.")

        profiles= Profile.objects.filter(role__iexact=value)
        if self.instance:
            profiles= profiles.exclude(pk= self.instance.pk)
            if self.instance.is_default and value != self.instance.role:
                raise serializers.ValidationError("Default profile role cannot be changed.")
        if profiles.exists():
            raise serializers.ValidationError("A profile with this role already exist.")
        return value

    def validate(self,attrs):
        unknown_fields = set(self.initial_data.keys()) - set(self.fields.keys())
        if unknown_fields:
            raise serializers.ValidationError({field: "This field does not exist."for field in unknown_fields})
        
        if not self.partial and "role" not in attrs:
            raise serializers.ValidationError({"role":"role is required."})
        return attrs
    
    
class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(
        required=True,
        error_messages={
            "required": "Email is required.",
            "invalid": "Email is invalid."
        })   
    password = serializers.CharField(required=True,write_only=True,allow_blank=True)


class SendOTPSerializer(serializers.Serializer):
    email = serializers.EmailField()


class VerifyOTPSerializer(serializers.Serializer):
    email = serializers.EmailField()
    otp = serializers.CharField(max_length=6)


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()


class ResetPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()
    otp = serializers.CharField(max_length=6)
    new_password = serializers.CharField(write_only=True, min_length=8)

    

class ClientSerializer(serializers.ModelSerializer):
    first_name = serializers.CharField(required=False)
    last_name = serializers.CharField(required=False)
    email = serializers.EmailField(required=True)
    created_by = serializers.SerializerMethodField()
    modified_by = serializers.SerializerMethodField()

    class Meta:
        model= Client
        fields=[
            'id','first_name',
            'last_name','email','contact_number',
            'country','address','status','created_by',
            'created_at','modified_by','modified_at'
        ]
        read_only_fields=[
            'id', 'status', 'created_by', 'created_at', 'modified_by', 'modified_at'    
        ]
        
    def validate_email(self,value):
        if not value:
            return value
        clients= Client.objects.filter(email__iexact=value)
        if self.instance:
            clients= clients.exclude(pk= self.instance.pk)
        if clients.exists():
            raise serializers.ValidationError("A client with this  email already exists.")
        return value

    def validate(self,attrs):
        unknown_fields = set(self.initial_data.keys()) - set(self.fields.keys())
        if unknown_fields:
            raise serializers.ValidationError({field: "This field does not exist."for field in unknown_fields})
        
        if self.instance is None:
            required_fields= ["first_name", "last_name","email"]
        else:
            required_fields= ["first_name", "last_name"]

        errors={}

        for field in required_fields:
            if self.partial and field not in attrs:
                continue
            value= attrs.get(field)
            if not value or not str(value).strip():
                errors[field]=f"{field} is required."
        if errors:
            raise serializers.ValidationError(errors)
        if self.instance is not None and "email" in attrs:
            if attrs["email"] != (self.instance.email or "").lower():
                raise serializers.ValidationError({"email": "Email cannot be updated."})
        return attrs
    
    def get_created_by(self, obj):
        if obj.created_by is None:
            return None
        profile= None
        if obj.created_by.profile is not None:
            profile= {"id": obj.created_by.profile.id, "role": obj.created_by.profile.role,"is_default":obj.created_by.profile.is_default}
        return {"id": obj.created_by.id, "first_name": obj.created_by.first_name, "last_name": obj.created_by.last_name, "email": obj.created_by.email,"profile":profile}

    def get_modified_by(self, obj):
        u= obj.modified_by
        if u is None:
            return None
        profile= None
        if u.profile is not None:
            profile= {"id": u.profile.id, "role": u.profile.role,"is_default":u.profile.is_default}
        return {"id": u.id, "first_name": u.first_name, "last_name": u.last_name, "email": u.email,"profile": profile}
    
    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.modified_at is None:
            data.pop('modified_by', None)
            data.pop('modified_at', None)
        return data


# Project Type Serializer
class ProjectTypeSerializer(serializers.ModelSerializer):
    project_type = serializers.CharField(required=False)

    class Meta:
        model = Project_Type
        fields = ['id', 'project_type', 'is_default']
        read_only_fields = ['id', 'is_default']

    def validate_project_type(self, value):
        unknown_fields = set(self.initial_data.keys()) - set(self.fields.keys())
        if unknown_fields:
            raise serializers.ValidationError({field: "This field does not exist." for field in unknown_fields})
        
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Project type is required.")
        project_types = Project_Type.objects.filter( project_type__iexact=value)

        if self.instance:
            project_types = project_types.exclude(pk=self.instance.pk)
        if project_types.exists():
            raise serializers.ValidationError("This project type already exists.")
        return value

    def validate(self, attrs):
        unknown_fields = set(self.initial_data.keys()) - set(self.fields.keys())
        if unknown_fields:
            raise serializers.ValidationError({field: "This field does not exist."for field in unknown_fields})
        if not self.partial and attrs.get('project_type') is None:
            raise serializers.ValidationError({'project_type': 'project_type is required.'})
        
        return attrs

# Project Status Serializer
# class ProjectStatusSerializer(serializers.ModelSerializer):
#     project_status = serializers.CharField(source='status',required=False, allow_null=True)

#     class Meta:
#         model = Project_Status
#         fields = ['id', 'project_status', 'is_default']
#         read_only_fields = ['id', 'is_default']

#     def validate_project_status(self, value):
#         value = value.strip()
#         if not value:
#             raise serializers.ValidationError("Project status is required.")

#         project_statuses = Project_Status.objects.filter(project_status__iexact=value)
#         if self.instance:
#             project_statuses = project_statuses.exclude(pk=self.instance.pk)
#         if project_statuses.exists():
#             raise serializers.ValidationError("This project status already exists.")
#         return value

#     def validate(self, attrs):
#         unknown_fields = set(self.initial_data.keys()) - set(self.fields.keys())
#         if unknown_fields:
#             raise serializers.ValidationError({field: "This field does not exist."for field in unknown_fields})
#         if not self.partial and attrs.get('project_status') is None:
#             raise serializers.ValidationError({'project_status': 'project_status is required.'})

#         return attrs


#project 
class ProjectSerializer(serializers.ModelSerializer):
    project_title = serializers.CharField(required=True)
    # manager= StrictPrimaryKeyRelatedField(
    # manager= serializers.PrimaryKeyRelatedField(
    #     queryset= User.objects.all(), required= True, allow_null=True,
    #     error_messages={"does_not_exist": "Manager does not exist.", "incorrect_type": "Manager must be a valid id."}
    # )
    manager = serializers.JSONField(required=True)
    client = serializers.JSONField(required=False, allow_null=True)
    user_client = serializers.JSONField(required=False, allow_null=True)
    project_type = serializers.JSONField(required=False, allow_null=True)
    project_status = serializers.JSONField(source="status",required=False,allow_null=True)
    # client= StrictPrimaryKeyRelatedField(
    # client= serializers.PrimaryKeyRelatedField(
    #     queryset= Client.objects.all(), required= False, allow_null=True,
    #     error_messages={"does_not_exist": "client does not exist.", "incorrect_type": "client must be a valid id."}
    # )
    # user_client = StrictPrimaryKeyRelatedField(
    # user_client = serializers.PrimaryKeyRelatedField(

    #     queryset=User.objects.all(),
    #     required=False,
    #     allow_null=True,
    #     error_messages={
    #         "does_not_exist": "User client does not exist.",
    #         "incorrect_type": "User client must be a valid ID."
    #     }
    # )
    # # project_type = StrictPrimaryKeyRelatedField(
    # project_type = serializers.CharField(
    #     # queryset=Project_Type.objects.all(),
    #     required=False,allow_null=True,
    #     error_messages={"does_not_exist": "Project type does not exist.", "incorrect_type": "Project type must be a valid ID.","null":"Project Type cannot be null."}
    # )
    # # project_status = StrictPrimaryKeyRelatedField(
    # project_status = serializers.CharField(
    #     # queryset=Project_Status.objects.all(),
    #     source= 'status',
    #     required=False,allow_null=True,
    #     error_messages={ "does_not_exist": "Project status does not exist.", "incorrect_type": "Project status must be a valid ID.","null":"Project Status cannot be null."}
    # )
    created_by = serializers.SerializerMethodField()
    modified_by = serializers.SerializerMethodField()
    attachements= serializers.SerializerMethodField()
    
    class Meta:
        model= Project
        fields=[
            'id','project_title','project_type','project_status',
            'description','attachements','start_date','date_of_completion','client','user_client',
            'manager','is_deleted','created_by','created_at','modified_by','modified_at'
        ]
        read_only_fields=['id','is_deleted','created_by','created_at','modified_by','modified_at']

    def validate_project_title(self, value):
        if value and value.strip():
            projects= Project.objects.filter(project_title__iexact=value.strip())
            if self.instance:
                projects= projects.exclude(pk= self.instance.pk)
            if projects.exists():
                raise serializers.ValidationError("A project with this title already exists.")
        return value

    def validate(self,attrs):
        unknown_fields = set(self.initial_data.keys()) - set(self.fields.keys())
        if unknown_fields:
            raise serializers.ValidationError({field: "This field does not exist."for field in unknown_fields})
        
        required_fields= ['project_title','manager']
        errors={}

        for field in required_fields:
            if self.partial and field not in attrs:
                continue
            value= attrs.get(field)
            if value is None:
                errors[field]= f"{field} is required."
        if errors:
            raise serializers.ValidationError(errors)

        if "manager" in attrs:
            manager_id = attrs["manager"]

            if isinstance(manager_id, bool) or not isinstance(manager_id, int):
                raise serializers.ValidationError({ "manager": "Manager ID must be an integer."})
            manager = User.objects.filter(id=manager_id).first()
            if manager is None:
                raise serializers.ValidationError({ "manager": "Manager does not exist."})
            attrs["manager"] = manager
        if "client" in attrs and attrs["client"] is not None:
            client_id = attrs["client"]

            if isinstance(client_id, bool) or not isinstance(client_id, int):
                raise serializers.ValidationError({ "client": "Client ID must be an integer."})

            client = Client.objects.filter(id=client_id).first()

            if client is None:
                raise serializers.ValidationError({"client": "Client does not exist."})

            attrs["client"] = client

        # User Client validation: Integer ID only
        if "user_client" in attrs and attrs["user_client"] is not None:
            user_client_id = attrs["user_client"]

            if isinstance(user_client_id, bool) or not isinstance(user_client_id, int):
                raise serializers.ValidationError({ "user_client": "User Client ID must be an integer."})

            user_client = User.objects.filter(id=user_client_id).first()

            if user_client is None:
                raise serializers.ValidationError({ "user_client": "User Client does not exist."})

            attrs["user_client"] = user_client

        client = attrs.get('client')
        user_client = attrs.get('user_client')
        manager = attrs.get('manager')


        if self.instance:
            if 'client' not in attrs:
                client = self.instance.client

            if 'user_client' not in attrs:
                user_client = self.instance.user_client

            if 'manager' not in attrs:
                manager = self.instance.manager

        if client is not None and user_client is not None:
            raise serializers.ValidationError({"client": "Select either Client model ID or User model ID, not both."})

        if client is not None and client.status != 'active':
            raise serializers.ValidationError({'client': 'Client is not active.'})

        if user_client is not None:
            if user_client.status != 'active':
                raise serializers.ValidationError({'user_client': ' client is not active.'})

            if (
                user_client.profile is None or
                user_client.profile.role.lower() != "client"
            ):
                raise serializers.ValidationError({'user_client': 'Only a user with Client role can be assigned.'})

        
        if manager is not None and manager.status != 'active':
            raise serializers.ValidationError({'manager': 'manager is not active.'})

        if manager is not None and (manager.profile is None or manager.profile.role.lower() != "manager"):
            raise serializers.ValidationError({"manager": "only a user with Manager role can be assigned."})

        end= attrs.get('date_of_completion')
        if end:
            start= (
                self.instance.start_date 
                if self.instance and self.instance.start_date 
                else date.today())
            if end < start:
                raise serializers.ValidationError({'date_of_completion': 'date_of_completion cannot be before start_date.'})

        if 'project_type' in attrs:
            project_type_value = attrs['project_type']
            if project_type_value is not None:
                if isinstance(project_type_value, bool):
                    raise serializers.ValidationError({ 'project_type': 'Project type must be a valid ID or name.'})

                if isinstance(project_type_value, int):
                    project_type_obj = Project_Type.objects.filter(id=project_type_value).first()

                elif isinstance(project_type_value, str):
                    project_type_value = project_type_value.strip()

                    if not project_type_value:
                        raise serializers.ValidationError({ 'project_type': 'Project type cannot be empty.'})

                    if project_type_value.isdigit():
                        raise serializers.ValidationError({'project_type':'Numeric string is not allowed. Send an integer ID.'})
                    project_type_obj = Project_Type.objects.filter(project_type__iexact=project_type_value).first()
                else:
                    raise serializers.ValidationError({'project_type':'Project type must be an integer ID or name.'})
                if project_type_obj is None:
                    raise serializers.ValidationError({ 'project_type': 'Project type does not exist.'})
                attrs['project_type'] = project_type_obj
            
        if 'status' in attrs :
            status_value = attrs['status']
            if status_value is not None:
                if isinstance(status_value, bool):
                    raise serializers.ValidationError({ 'project_status': 'Project status must be a valid ID or name.' })

                if isinstance(status_value, int):
                    status_obj = Status.objects.filter(id=status_value).first()

                elif isinstance(status_value, str):
                    status_value = status_value.strip()

                    if not status_value:
                        raise serializers.ValidationError({'project_status': 'Project status cannot be empty.'})
                    if status_value.isdigit():
                        raise serializers.ValidationError({ 'project_status': 'Numeric string is not allowed. Send an integer ID.'})
                    
                    status_obj = Status.objects.filter( status__iexact=status_value).first()
                else:
                    raise serializers.ValidationError({'project_status': 'Project status must be an integer ID or name.'})

                if status_obj is None:
                    raise serializers.ValidationError({ 'project_status': 'Project status does not exist.'})
                attrs['status'] = status_obj
        return attrs


            

        # if 'project_status' in attrs:
        #     project_status_value = str(attrs['project_status']).strip()
        #     if not project_status_value:
        #         raise serializers.ValidationError({  'project_status': 'Project status cannot be empty.'})

        #     if project_status_value.isdigit():
        #         project_status = Project_Status.objects.filter(id=int(project_status_value)).first()
        #     else:
        #         project_status = Project_Status.objects.filter( project_status__iexact=project_status_value).first()

        #     if project_status is None:
        #         raise serializers.ValidationError({'project_status': 'Project status does not exist.'})
        #     attrs['project_status'] = project_status

    
    def to_representation(self, instance):
        data = super().to_representation(instance)

        if instance.client:
            data['client'] = {
                "id": instance.client.id,
                "first_name": instance.client.first_name,
                "last_name": instance.client.last_name,
                "email": instance.client.email,
            }
        else:
            data['client'] = None

        if instance.user_client:
            profile = instance.user_client.profile
            data['user_client'] = {
                "id": instance.user_client.id,
                "first_name": instance.user_client.first_name,
                "last_name": instance.user_client.last_name,
                # "email": instance.user_client.email,
                "email": get_primary_email(instance.user_client),
                "profile":{
                    "id":profile.id, 
                    "role":profile.role,
                    "is_default":profile.is_default
                } if profile else None
            }
        else:
            data['user_client'] = None

        if instance.manager:
            profile= instance.manager.profile
            data['manager'] = {
                "id": instance.manager.id,
                "first_name": instance.manager.first_name,
                "last_name": instance.manager.last_name,
                # "email": instance.manager.email,
                "email": get_primary_email(instance.manager),
                "profile": {
                    "id":profile.id,
                    "role":profile.role,
                    "is_default":profile.is_default
                }if profile else None
            }
        else:
            data['manager'] = None

        if instance.project_type:
            data['project_type'] = {
                'id': instance.project_type.id,
                'project_type': instance.project_type.project_type,
                'is_default': instance.project_type.is_default
            }
        else:
            data['project_type'] = None
        if instance.status:
            data['project_status'] = {
                'id': instance.status.id,
                'status': instance.status.status,
                'is_default': instance.status.is_default
            }
        else:
            data['project_status'] = None

        # if instance.project_status:
        #     data['project_status'] = {
        #         'id': instance.project_status.id,
        #         'project_status': instance.project_status.project_status,
        #         'is_default': instance.project_status.is_default
        #     }
        # else:
        #     data['project_status'] = None
        if instance.modified_at is None:
            data.pop('modified_by', None)
            data.pop('modified_at', None)

        return data
    
    def get_created_by(self, obj):
        if obj.created_by is None:
            return None
        profile= None
        if obj.created_by.profile is not None:
            profile= {"id": obj.created_by.profile.id, "role": obj.created_by.profile.role,"is_default":obj.created_by.profile.is_default}
        return {"id": obj.created_by.id, "first_name": obj.created_by.first_name, "last_name": obj.created_by.last_name, "email": obj.created_by.email,"profile":profile}
    
    def get_modified_by(self, obj):
        u= obj.modified_by
        if u is None:
            return None        
        profile= None
        if u.profile is not None:
            profile={"id": u.profile.id, "role": u.profile.role,"is_default":u.profile.is_default}

        return {"id": u.id, "first_name": u.first_name, "last_name": u.last_name, "email": u.email, "profile":profile}

    def get_attachements(self, obj):
        if obj.is_deleted:
            return[]
        items= obj.projectattachement_set.all()
        return ProjectAttachementSerializer(items,many= True, context=self.context).data
        
#Project Attachement
class ProjectAttachementSerializer(serializers.ModelSerializer):
    file = serializers.FileField(required=False)
    class Meta:
        model= ProjectAttachement
        fields=['id','file','file_name']
        read_only_fields=['id','file_name']
    
    def validate(self, attrs):
        unknown_fields = set(self.initial_data.keys()) - set(self.fields.keys())
        if unknown_fields:
            raise serializers.ValidationError({field: "This field does not exist."for field in unknown_fields})
        
        required_fields= ['file']
        for field in required_fields:
            if not self.partial and not attrs.get(field):
                raise serializers.ValidationError({field: f"{field} is required."})
            
            f= attrs.get("file")
            project=self.context.get("project")
            names= self.context.get("names")
            if f is not None:
                if (project and ProjectAttachement.objects.filter(project=project, file_name=f.name).exists()) or (names is not None and f.name in names):
                    raise serializers.ValidationError({"file": f"Attachement '{f.name}' already exists in this project."})
                if names is not None:
                    names.append(f.name)
        return attrs

class ProjectMappingSerializer(serializers.ModelSerializer):

    # project = StrictPrimaryKeyRelatedField(
    project = serializers.PrimaryKeyRelatedField(
        queryset=Project.objects.all(),
        required=True,allow_null=False,
        error_messages={
        "does_not_exist": "This project doesn't exist.",
        "incorrect_type": "Project ID must be a valid integer.",
        "null": "Project cannot be null."
    })

    # assigned_to = StrictPrimaryKeyRelatedField(
    assigned_to = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(),
        required=True,allow_null=False,many=True
    )
    # assigned_by = serializers.SerializerMethodField()
    # modified_by = serializers.SerializerMethodField()

    class Meta:
        model = ProjectMapping
        fields = ['id','project','assigned_to','assigned_by','assigned_at','created_by','created_at','modified_by','modified_at']
        read_only_fields = ['id','assigned_at','assigned_by','created_by','created_at','modified_by','modified_at']

    def validate(self, attrs):
        request = self.context.get('request')

        if not request or not request.user.is_authenticated:
            raise serializers.ValidationError({'detail': 'Authentication is required.'})

        user = request.user
        role = get_user_role(user)

        if user.status != 'active':
            raise serializers.ValidationError({'detail': 'Inactive users cannot assign projects.'})

        if role not in ['super admin', 'admin', 'manager', 'team leader']:
            raise serializers.ValidationError({'detail': 'You are not allowed to assign projects.' })

        project = attrs.get( 'project', self.instance.project if self.instance else None)

        assigned_users = attrs.get('assigned_to', [])

        if project is None:
            raise serializers.ValidationError({'project': 'Project is required.'})

        if self.instance and 'project' in attrs:
            if project.id != self.instance.project_id:
                raise serializers.ValidationError({'project': 'Project cannot be changed in an existing mapping.'})

        if self.instance is None and not assigned_users:
            raise serializers.ValidationError({'assigned_to': 'At least one user is required.'})

        if role == 'manager' and project.manager_id != user.id:
            raise serializers.ValidationError({'project': 'You can assign users only to your own projects.'})

        if role == 'team leader':
            mapping_exists = ProjectMapping.objects.filter(project=project,assigned_to=user).exists()
            if not mapping_exists:
                raise serializers.ValidationError({'project': 'You can assign developers only to your assigned projects.' })

        user_ids = []

        for assigned_user in assigned_users:

            if assigned_user.status != 'active':
                raise serializers.ValidationError({'assigned_to': 'User is not active.'})

            assigned_role = get_user_role(assigned_user)

            if assigned_role not in ['team leader', 'developer']:
                raise serializers.ValidationError({'assigned_to': 'Project cannot be assigned to this user.'})

            if role == 'team leader' and assigned_role != 'developer':
                raise serializers.ValidationError({'assigned_to': 'Team Leader can assign project only to Developers.'})

            if assigned_user.id in user_ids:
                raise serializers.ValidationError({'assigned_to': 'User is repeated in the request.'})

            user_ids.append(assigned_user.id)

            if self.instance and self.instance.assigned_to.filter(id=assigned_user.id).exists():
                raise serializers.ValidationError({'assigned_to': 'This user is already assigned to this project.'})
        return attrs

    def create(self, validated_data):

        assigned_users = validated_data.pop('assigned_to', [])
        request = self.context.get('request')
        # current_time = timezone.now().isoformat()

        mapping = ProjectMapping.objects.create(**validated_data)

        mapping.assigned_to.set(assigned_users)

        assigned_by = {}
        # assigned_at = {}

        for user in assigned_users:
            assigned_by[str(user.id)] = request.user.id
            # assigned_at[str(user.id)] = current_time

        mapping.assigned_by = assigned_by
        mapping.assigned_at = timezone.now()

        mapping.save(update_fields=['assigned_by', 'assigned_at'])

        return mapping

    def update(self, instance, validated_data):

        assigned_users = validated_data.pop('assigned_to', [])
        request = self.context.get('request')

        assigned_by = instance.assigned_by or {}
        # assigned_at = instance.assigned_at or {}

        if assigned_users:
            instance.assigned_to.add(*assigned_users)
            # current_time = timezone.now().isoformat()

            for user in assigned_users:
                assigned_by[str(user.id)] = request.user.id
                # assigned_at[str(user.id)] = current_time

        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        instance.assigned_by = assigned_by
        # instance.assigned_at = assigned_at
        instance.save()
        return instance

    def get_user_data(self, user):

        if user is None:
            return None

        profile = user.profile

        return {
            'id': user.id,
            'first_name': user.first_name,
            'last_name': user.last_name,
            # 'email': user.email,
            'email': get_primary_email(user),
            'profile': {
                'id': profile.id,
                'role': profile.role,
                'is_default': profile.is_default
            } if profile else None
        }

    def get_assigned_user_data(self, instance, user):

        data = self.get_user_data(user)

        if data is None:
            return None

        assigner_id = (instance.assigned_by or {}).get(str(user.id))
        assigner = User.objects.select_related('profile').filter(id=assigner_id).first() if assigner_id else None

        data['assigned_by'] = self.get_user_data(assigner)
        data['assigned_at'] = (instance.assigned_at.isoformat() if instance.assigned_at else None)
        return data

    # def validate(self, attrs):
    #     request = self.context.get('request')
    #     if not request or not request.user.is_authenticated:
    #         raise serializers.ValidationError({'detail': 'Authentication is required.'})

    #     assigned_by = request.user
    #     role = (assigned_by.profile.role.lower()if assigned_by.profile and assigned_by.profile.role else '')

    #     if assigned_by.status != 'active':
    #         raise serializers.ValidationError({'detail': 'Inactive users cannot assign projects.'})

    #     if role not in ['super admin', 'admin', 'manager', 'team leader']:
    #         raise serializers.ValidationError({ 'detail': 'You are not allowed to assign projects.'})
        
    #     project = attrs.get('project',self.instance.project if self.instance else None)
    #     # assigned_to = attrs.get('assigned_to',self.instance.assigned_to.all() if self.instance else [])
    #     assigned_to = attrs.get('assigned_to', [])
    #     if project is None:
    #         raise serializers.ValidationError({'project': 'Project is required.'})

    #     if role == 'manager' and project.manager_id != assigned_by.id:
    #         raise serializers.ValidationError({'project': 'You can assign users only to your own projects.'})

    #     if role == 'team leader':
    #         mapping_exists = ProjectMapping.objects.filter(project=project,assigned_to=assigned_by).exists()
    #         if not mapping_exists:
    #             raise serializers.ValidationError({ 'project': 'You can assign users only to your assigned projects.'})
        
    #     user_ids = []
    #     for user in assigned_to:
    #         if user.status != 'active':
    #             raise serializers.ValidationError({'assigned_to': 'user is not active.'})

    #         user_role = (user.profile.role.lower()if user.profile and user.profile.role else '')
    #         if role == 'team leader' and user_role != 'developer':
    #             raise serializers.ValidationError({'assigned_to': 'Team Leader can assign only Developers.'})

    #         if user_role not in ['team leader', 'developer']:
    #             raise serializers.ValidationError({'assigned_to': f"The project cannot be assigned to {user.profile.role if user.profile else 'this user'}."})
    #         if user.id in user_ids:
    #             raise serializers.ValidationError({'assigned_to': 'user is repeated in the request.'})
    #         user_ids.append(user.id)

    #         existing_mapping = ProjectMapping.objects.filter(project=project,assigned_to=user)
    #         if self.instance:
    #             existing_mapping = existing_mapping.exclude( id=self.instance.id)
    #         if existing_mapping.exists():
    #             raise serializers.ValidationError({'assigned_to': 'user is already assigned to this project.'})
    #     return attrs

    
    
    def to_representation(self, instance):
        # data = super().to_representation(instance)
        request = self.context.get('request')
        role = get_user_role(request.user) if request else ''

        project = instance.project
        manager = project.manager if project else None
        profile = manager.profile if manager else None

        project_data = {
            'id': project.id,
            'project_title': project.project_title,
            'project_type': {
                'id': project.project_type.id,
                'project_type': project.project_type.project_type,
                'is_default': project.project_type.is_default
            } if project.project_type else None,
            'description': project.description,
            'manager': {
                'id': manager.id,
                'first_name': manager.first_name,
                'last_name': manager.last_name,
                # 'email': manager.email,
                'email': get_primary_email(manager),
                'profile': {
                    'id': profile.id,
                    'role': profile.role,
                    'is_default': profile.is_default
                } if profile else None
            } if manager else None,
            'project_status': {
                'id': project.status.id,
                'status': project.status.status,
                'is_default': project.status.is_default
            } if project.status else None,

            'start_date': project.start_date,
            'date_of_completion': project.date_of_completion
        }if project else None
        # assigned_by = self.get_assigned_by(instance)

        data = {
            'id': instance.id,
            'project': project_data,
            'created_by': self.get_user_data(instance.created_by),
            'created_at': instance.created_at
        }

        assigned_users = instance.assigned_to.select_related('profile').all()

        if role in ['super admin', 'admin', 'manager']:    
            team_leaders=[]
            developers=[]

            for user in assigned_users:
                user_data = self.get_assigned_user_data(instance, user)
                user_role = get_user_role(user)

                if user_role == 'team leader':
                    team_leaders.append(user_data)
                elif user_role == 'developer':
                    developers.append(user_data)
            data['team_leader'] = team_leaders
            data['developer'] = developers

        elif role == 'team leader':
            developers = []

            for user in assigned_users:
                if get_user_role(user) != 'developer':
                    continue

                assigner_id = (instance.assigned_by or {}).get(str(user.id))
                if str(assigner_id) != str(request.user.id):
                    continue

                developers.append(self.get_assigned_user_data(instance, user))

            data['developer'] = developers
        if instance.modified_at:
            data['modified_by'] = self.get_user_data(instance.modified_by)
            data['modified_at'] = instance.modified_at

        return data
    

        # elif role == 'team leader':
        #     developer_ids = instance.assigned_developers.get(str(request.user.id), [])
        #     developers = User.objects.filter(id__in=developer_ids,status=User.Status.ACTIVE)
        #     data['developer'] = [
        #         {
        #             'id': user.id,
        #             'first_name': user.first_name,
        #             'last_name': user.last_name,
        #             'email': user.email,
        #             'profile': {
        #                 'id': user.profile.id,
        #                 'role': user.profile.role,
        #                 'is_default': user.profile.is_default
        #             } if user.profile else None
        #         }
        #         for user in developers
        #     ]
        # ordered_fields = [
        #     'id',
        #     'project',
        #     'team_leader',
        #     'developer',
        #     'assigned_by',
        #     'assigned_at',
        #     'modified_by',
        #     'modified_at'
        # ]

        # return {
        #     field: data[field]
        #     for field in ordered_fields
        #     if field in data
        # }

        # return data
        
        # assigned_by_role = (
        #     instance.assigned_by.profile.role.lower()
        #     if instance.assigned_by
        #     and instance.assigned_by.profile
        #     and instance.assigned_by.profile.role
        #     else ''
        # )

        # if assigned_by_role in ['super admin', 'admin', 'manager']:
        #     data.pop('assigned_to', None)

        #     if team_leaders and not developers:
        #         team_leader_data = []

        #         for team_leader in assigned_users:
        #             if (
        #                 team_leader.profile
        #                 and team_leader.profile.role.lower() == 'team leader'
        #             ):
        #                 developer_mappings = ProjectMapping.objects.filter(
        #                     project=instance.project,
        #                     assigned_by=team_leader
        #                 )

        #                 leader_developers = []

        #                 # if developer_mapping:
        #                 for developer_mapping in developer_mappings:
        #                     for developer in developer_mapping.assigned_to.all():
        #                         if (
        #                             developer.profile
        #                             and developer.profile.role.lower() == 'developer'
        #                         ):
        #                             leader_developers.append({
        #                                 'id': developer.id,
        #                                 'first_name': developer.first_name,
        #                                 'last_name': developer.last_name,
        #                                 'email': developer.email,
        #                                 'profile':{
        #                                     'id': developer.profile.id,
        #                                     'role': developer.profile.role,
        #                                     'is_default': developer.profile.is_default
        #                                 } if developer.profile else None
        #                             })

        #                 team_leader_data.append({
        #                     'id': team_leader.id,
        #                     'first_name': team_leader.first_name, 
        #                     'last_name': team_leader.last_name,
        #                     'email': team_leader.email,
        #                     'profile':{
        #                         'id': team_leader.profile.id,
        #                         'role': team_leader.profile.role,
        #                         'is_default': team_leader.profile.is_default
        #                     }if team_leader.profile else None,
        #                     'developers': leader_developers
        #                 })

        #         data['team_leaders'] = team_leader_data

        #     else:
        #         data['team_leader'] = team_leaders
        #         data['developer'] = developers

        # elif assigned_by_role == 'team leader':
        #     data.pop('assigned_to', None)
        #     data.pop('team_leader', None)
        #     data.pop('developer', None)
        #     data['developer'] = developers
        # # data['assigned_to'] = assigned_users

        # if instance.modified_at is None:
        #     data.pop('modified_by', None)
        #     data.pop('modified_at', None)
        
        # if 'developer' in data and not data['developer']:
        #     data.pop('developer')
        # if 'team_leaders' in data:
        #     for team_leader in data['team_leaders']:
        #         if not team_leader['developers']:
        #             team_leader.pop('developers')
        
        # response = data
        # data = {
        #     'id': instance.id,
        #     'project': response['project'],
        # }
        # if 'team_leader' in response:
        #     data['team_leader'] = response['team_leader']
        # if 'team_leaders' in response:
        #     data['team_leaders'] = response['team_leaders']
        # if 'developer' in response and response['developer']:
        #     data['developer'] = response['developer']
        # data['assigned_by'] = response['assigned_by']
        # data['assigned_at'] = response['assigned_at']

        # if 'modified_by' in response:
        #     data['modified_by'] = response['modified_by']

        # if 'modified_at' in response:
        #     data['modified_at'] = response['modified_at']

        # return data

    def get_assigned_by(self, obj):
        user = obj.assigned_by
        if user is None:
            return None

        profile = user.profile
        return {
            'id': user.id,
            'first_name': user.first_name,
            'last_name': user.last_name,
            # 'email': user.email,
            'email': get_primary_email(user),
            'profile': {
                'id': profile.id,
                'role': profile.role,
                'is_default': profile.is_default
            } if profile else None
        }

    def get_modified_by(self, obj):
        user = obj.modified_by
        if user is None:
            return None

        profile = user.profile
        return {
            'id': user.id,
            'first_name': user.first_name,
            'last_name': user.last_name,
            # 'email': user.email,
            'email': get_primary_email(user),
            'profile': {
                'id': profile.id,
                'role': profile.role,
                'is_default': profile.is_default
            } if profile else None
        }


# Task Status Serializer
# class TaskStatusSerializer(serializers.ModelSerializer):
#     status = serializers.CharField(required=False)
    
#     class Meta:
#         model = Task_Status
#         fields = ['id', 'status', 'is_default']
#         read_only_fields = ['id', 'is_default']

#     def validate_status(self, value):
#         value = value.strip()
#         if not value:
#             raise serializers.ValidationError("Task status is required.")
#         task_statuses = Task_Status.objects.filter(status__iexact=value)
        
#         if self.instance:
#             task_statuses = task_statuses.exclude(pk=self.instance.pk)
#         if task_statuses.exists():
#             raise serializers.ValidationError( "This task status already exists.")
#         return value

#     def validate(self, attrs):
#         unknown_fields = set(self.initial_data.keys()) - set(self.fields.keys())
#         if unknown_fields:
#             raise serializers.ValidationError({field: "This field does not exist."for field in unknown_fields})
        
#         if not self.partial and attrs.get('status') is None:
#             raise serializers.ValidationError({'status': 'status is required.'})

#         return attrs


# Project Task
class ProjectTaskSerializer(serializers.ModelSerializer):
    project = StrictPrimaryKeyRelatedField(
    # project = serializers.PrimaryKeyRelatedField(
        queryset=Project.objects.all(),
        required=False,allow_null=True
    )
    title = serializers.CharField(required=False)
    assign_by = serializers.SerializerMethodField()
    assign_to = StrictPrimaryKeyRelatedField(
        queryset=User.objects.all(),
        required=False,allow_null=True,
        error_messages={
            "does_not_exist": "Assign to user does not exist.",
            "incorrect_type": "Assign to must be a valid id."
        })
    # task_status = StrictPrimaryKeyRelatedField(
    task_status = StrictIDOrNameRelatedField(
        queryset=Status.objects.all(),
        source='status',
        required=False,allow_null=True,
        error_messages={
            "does_not_exist": "Task status does not exist.",
            "incorrect_type": "Task status must be a valid ID.",
            "null": "Task Status cannot be null."}
    )
    comments = serializers.SerializerMethodField()

    class Meta:
        model = ProjectTask
        fields = [
            'id', 'project','assign_by', 'assign_to',
            'title', 'description', 'task_status',
            'is_deleted', 'task_start_date',
            'task_complete_date', 'comments',
            'created_at', 'created_by',
            'modified_at', 'modified_by'
        ]

        read_only_fields = [
            'id', 'is_deleted','assign_by',
            'created_at', 'created_by',
            'modified_at', 'modified_by'
        ]
        validators= []

    def to_representation(self, instance):
        data = super().to_representation(instance)
        project = instance.project
        if project is None:
            data['project'] = None
        else:
            data['project'] = {
                'id': project.id,
                'project_title': project.project_title,

                'project_type': {
                    'id': project.project_type.id,
                    'project_type': project.project_type.project_type,
                    'is_default': project.project_type.is_default
                }if project.project_type else None,

                'project_status': {
                    'id': project.status.id,
                    'status': project.status.status,
                    'is_default': project.status.is_default
                } if project.status else None,
    
                'start_date': project.start_date,
                'date_of_completion': project.date_of_completion,              
            }
        task_status = instance.status
        if task_status:
            data['task_status'] = {
                'id': task_status.id,
                'status': task_status.status,
                'is_default': task_status.is_default
            }
        else:
            data['task_status'] = None
        
        for field in ['assign_to', 'created_by', 'modified_by']:
            u = getattr(instance, field)
            if u is None:
                data[field] = None
            else:
                profile = None
                if u.profile is not None:
                    profile = {'id': u.profile.id, 'role': u.profile.role,'is_default':u.profile.is_default}
                data[field] = {
                    'id': u.id,
                    # 'email': u.email,
                    'email': get_primary_email(u),
                    'first_name': u.first_name,
                    'last_name': u.last_name,
                    'profile': profile,
                }
            if instance.modified_at is None:
                data.pop('modified_by', None)
                data.pop('modified_at', None)
        return data
    def get_assign_by(self, obj):
        user = obj.assign_by

        if user is None:
            return None

        profile = user.profile

        return {
            'id': user.id,
            'first_name': user.first_name,
            'last_name': user.last_name,
            # 'email': user.email,
            'email': get_primary_email(user),
            'profile': {
                'id': profile.id,
                'role': profile.role,
                'is_default': profile.is_default
            } if profile else None
        }

    def get_comments(self, obj):
        if obj.is_deleted:
            return []
        comments = obj.comments.all()
        return CommentSerializer(comments, many=True, context=self.context).data
    
    def validate(self, attrs):
        unknown_fields = set(self.initial_data.keys()) - set(self.fields.keys())
        if unknown_fields:
            raise serializers.ValidationError({field: "This field does not exist."for field in unknown_fields})
        
        # if 'status' in attrs and attrs['status'] is not None:
        #     status_value = str(attrs['status']).strip()
        #     if not status_value:
        #         raise serializers.ValidationError({'task_status': 'Task status cannot be empty.'})
        #     if status_value.isdigit():
        #         task_status = Status.objects.filter( id=int(status_value)).first()
        #     else:
        #         task_status = Status.objects.filter(status__iexact=status_value).first()
        #     if task_status is None:
        #         raise serializers.ValidationError({'task_status': 'Task status does not exist.'})
        #     attrs['status'] = task_status
        
        request = self.context.get('request')
        if self.instance is None:
            if not request or not request.user.is_authenticated:
                raise serializers.ValidationError({'detail': 'Authentication is required to create a task.'})

            user = request.user
            if user.status != 'active':
                raise serializers.ValidationError({'detail': 'Inactive users cannot create tasks.'})

            if (
                user.profile is None
                or not user.profile.role
                or user.profile.role.lower() not in [ 'super admin','admin','manager','team leader']):
                raise serializers.ValidationError({'detail': 'you cannot create tasks.'})
            
        required_fields = ['project', 'assign_to', 'title']
        errors={}
        for field in required_fields:
            if self.partial and field not in attrs:
                continue

            value = attrs.get(field)
            if value is None:
                errors[field] = f"{field} is required."
            elif field == 'title' and not value.strip():
                errors[field] = f"{field}is required."
        if errors:
            raise serializers.ValidationError(errors)
        
        assign_to = attrs.get('assign_to',self.instance.assign_to if self.instance else None)
        if assign_to is not None:
            if assign_to.status != 'active':
                raise serializers.ValidationError({'assign_to': 'Assigned user is not active.'})

            assign_to_role = (
                assign_to.profile.role.lower()
                if assign_to.profile and assign_to.profile.role
                else ''
            )

            if assign_to_role not in ['developer', 'team leader']:
                raise serializers.ValidationError({'assign_to': 'The task cannot be assigned to this user.'})

            if request and request.user.profile and request.user.profile.role.lower() == 'team leader':
                if assign_to_role != 'developer':
                    raise serializers.ValidationError({'assign_to': 'Team Leader can assign tasks only to Developers.'})

                if assign_to.id == request.user.id:
                    raise serializers.ValidationError({'assign_to': 'Team Leader cannot assign a task to themselves.'})  
                
        project = attrs.get('project',self.instance.project if self.instance else None)
        if project and assign_to is not None and (self.instance is None or 'assign_to' in attrs or 'project' in attrs):
            if not has_current_project_access(assign_to, project):
                raise serializers.ValidationError({'assign_to': 'This user does not have valid access to this project.'})
            # mapping_exists = ProjectMapping.objects.filter(project=project,assigned_to=assign_to).exists()
            # if not mapping_exists:
            #     raise serializers.ValidationError({'assign_to': 'This user is not assigned to this project.'})       
        if request and project:
            role = request.user.profile.role.lower() if (request and request.user.profile and request.user.profile.role) else ""
            if role == "manager":
                if self.instance is None or (
                    'project' in attrs and
                    project.id != self.instance.project_id
                ):
                    if project.manager_id != request.user.id:
                        raise serializers.ValidationError({'project': 'You can create or update tasks only in your own projects.'})

            
            elif role == "team leader":
                if self.instance is None or 'project' in attrs or 'assign_to' in attrs:
                    team_leader_mapping = ProjectMapping.objects.filter(project=project,assigned_to=request.user).first()
                    if not team_leader_mapping:
                        raise serializers.ValidationError({'project': 'You can create or update tasks only in your assigned projects.'})
                    
                    # project_mapping = ProjectMapping.objects.filter(project=project).first()
                    # assigned_developers = (project_mapping.assigned_developers or {} if project_mapping else {})

                    # developer_owner = None
                    # for team_leader_id, developer_ids in assigned_developers.items():
                    #     if (
                    #         isinstance(developer_ids, list)
                    #         and str(assign_to.id) in [
                    #             str(developer_id) for developer_id in developer_ids
                    #         ]
                    #     ):
                    #         developer_owner = str(team_leader_id)
                    #         break

                    # if developer_owner and developer_owner != str(request.user.id):
                    #     raise serializers.ValidationError({'assign_to': 'This Developer is assigned to another Team Leader.' })

                    # if not developer_owner:
                    #     existing_task = ProjectTask.objects.filter(
                    #         project=project,
                    #         assign_to=assign_to,
                    #         created_by__profile__role__iexact='team leader').exclude( created_by=request.user).first()

                    #     if existing_task:
                    #         raise serializers.ValidationError({'assign_to': 'This Developer is already assigned to another Team Leader in this project.'})
        
        task_start_date = attrs.get('task_start_date',self.instance.task_start_date if self.instance else date.today())
        task_complete_date = attrs.get('task_complete_date', self.instance.task_complete_date if self.instance else None)

        if (task_complete_date is not None and task_start_date is not None and task_complete_date < task_start_date):
            raise serializers.ValidationError({'task_complete_date':'task_complete_date cannot be before task_start_date.'})

        project = attrs.get(
            'project',
            self.instance.project if self.instance else None
        )

        title = attrs.get(
            'title',
            self.instance.title if self.instance else None
        )

        if project and title:
            existing_task = ProjectTask.objects.filter(
                project=project,
                title__iexact=title.strip()
            )

            if self.instance:
                existing_task = existing_task.exclude(id=self.instance.id)

            if existing_task.exists():
                raise serializers.ValidationError({
                    'title': 'A task with this title already exists in this project. Please use a different task title.'
                })

        return attrs 
        

class SubTaskSerializer(serializers.ModelSerializer):
    task = StrictPrimaryKeyRelatedField(
        queryset=ProjectTask.objects.all(),
        required=False,
        allow_null=True
    )

    assign_to = StrictPrimaryKeyRelatedField(
        queryset=User.objects.all(),
        required=False,
        allow_null=True,
        error_messages={
            "does_not_exist": "Assign to user does not exist.",
            "incorrect_type": "Assign to must be a valid integer ID."
        }
    )
    subtask_status = StrictIDOrNameRelatedField(queryset=Status.objects.all(),source='status',required=False,allow_null=True)
    assign_by = serializers.SerializerMethodField()
    comments = serializers.SerializerMethodField()
    created_by = serializers.SerializerMethodField()
    modified_by = serializers.SerializerMethodField()

    class Meta:
        model = SubTask
        fields = ['id',
            'title',
            'description',
            'task',
            'assign_by',
            'comments',
            'assign_to',
            'subtask_status',
            'is_deleted',
            'subtask_start_date',
            'subtask_complete_date',
            'created_by',
            'created_at',
            'modified_by',
            'modified_at']
        read_only_fields = [
            'id','assign_by','is_deleted', 'created_by', 'created_at','modified_by', 'modified_at']
        
        validators = []
    
    def get_comments(self, obj):
        if obj.is_deleted:
         return []
        comments = obj.comments.select_related('created_by').order_by('-id')
        return CommentSerializer( comments, many=True, context=self.context).data

    def validate(self, attrs):
        required_fields = ['title', 'task','assign_to']
        errors = {}
        for field in required_fields:
            value = attrs.get(
                field,
                getattr(self.instance, field, None) if self.instance else None
            )
            if value is None or (isinstance(value, str) and not value.strip()):
                errors[field] = f"{field} is required."
        assign_to = attrs.get('assign_to', getattr(self.instance, 'assign_to', None) if self.instance else None)
        task = attrs.get('task',getattr(self.instance, 'task', None) if self.instance else None)
        if assign_to is not None and get_user_role(assign_to) != 'developer':
            errors['assign_to'] = 'Only Developer can be assigned to a subtask.'
        if assign_to is not None and task and task.project:
            if not has_current_project_access(assign_to, task.project):
                errors['assign_to'] = ('This Developer does not have valid access to this project.')
        if errors:
            raise serializers.ValidationError(errors)
        
        
        title = attrs.get(
            'title',
            self.instance.title if self.instance else None
        )

        if task and title:
            existing_subtask = SubTask.objects.filter(
                task=task,
                title__iexact=title.strip()
            )

            if self.instance:
                existing_subtask = existing_subtask.exclude(id=self.instance.id)

            if existing_subtask.exists():
                raise serializers.ValidationError({
                    'title': 'A subtask with this title already exists in this task. Please use a different subtask title.'
                })

        return attrs
        
        # if 'status' in attrs and attrs['status'] is not None:
        #     status_value = str(attrs['status']).strip()
        #     if not status_value:
        #         raise serializers.ValidationError({'subtask_status': 'Subtask status cannot be empty.'})
        #     if status_value.isdigit():
        #         subtask_status = Status.objects.filter( id=int(status_value)).first()
        #     else:
        #         subtask_status = Status.objects.filter(status__iexact=status_value).first()
        #     if subtask_status is None:
        #         raise serializers.ValidationError({'subtask_status': 'Subtask status does not exist.'})
        #     attrs['status'] = subtask_status
            
        # return attrs
    
    def get_assign_by(self, obj):
        user = obj.assign_by

        if user is None:
            return None

        profile = user.profile

        return {
            'id': user.id,
            'first_name': user.first_name,
            'last_name': user.last_name,
            # 'email': user.email,
            'email': get_primary_email(user),
            'profile': {
                'id': profile.id,
                'role': profile.role,
                'is_default': profile.is_default
            } if profile else None
        }

    def get_created_by(self, obj):
        user = obj.created_by

        if user is None:
            return None

        profile = user.profile

        return {
            'id': user.id,
            'first_name': user.first_name,
            'last_name': user.last_name,
            # 'email': user.email,
            'email': get_primary_email(user),
            'profile': {
                'id': profile.id,
                'role': profile.role,
                'is_default': profile.is_default
            } if profile else None
        }

    def get_modified_by(self, obj):
        user = obj.modified_by

        if user is None:
            return None

        profile = user.profile

        return {
            'id': user.id,
            'first_name': user.first_name,
            'last_name': user.last_name,
            # 'email': user.email,
            'email': get_primary_email(user),
            'profile': {
                'id': profile.id,
                'role': profile.role,
                'is_default': profile.is_default
            } if profile else None
        }
    def to_representation(self, instance):
        data = super().to_representation(instance)

        task = instance.task

        if task:
            data['task'] = {
                'id': task.id,
                'title': task.title,
                'status': {
                    'id': task.status.id,
                    'status': task.status.status,
                    'is_default': task.status.is_default
                } if task.status else None
            }
        else:
            data['task'] = None

        subtask_status = instance.status
        if subtask_status:
            data['subtask_status'] = {
                'id': subtask_status.id,
                'status': subtask_status.status,
                'is_default': subtask_status.is_default
            }
        else:
            data['subtask_status'] = None

        if instance.modified_at is None:
            data.pop('modified_by', None)
            data.pop('modified_at', None)

        return data



# Comment
class CommentSerializer(serializers.ModelSerializer):
    # project_task = StrictPrimaryKeyRelatedField(
    task = serializers.PrimaryKeyRelatedField(
        queryset=ProjectTask.objects.filter(is_deleted=False),
        required=False,
        error_messages={
            "does_not_exist": "Project task does not exist.",
            "incorrect_type": "Project task must be a valid ID."
        })
    subtask = serializers.PrimaryKeyRelatedField(
        queryset=SubTask.objects.filter(is_deleted=False),
        required=False,
        allow_null=True,
        error_messages={
            "does_not_exist": "SubTask does not exist.",
            "incorrect_type": "SubTask must be a valid ID."
        })
    comment = serializers.CharField(required=False)

    
    class Meta:
        model = Comment
        fields = ['id','task','subtask', 'comment','created_by','created_at','modified_by','modified_at']
        read_only_fields = ['id', 'created_by','created_at','modified_by','modified_at']

    def validate(self,attrs):
        unknown_fields = set(self.initial_data.keys()) - set(self.fields.keys())
        if unknown_fields:
            raise serializers.ValidationError({field: "This field does not exist."for field in unknown_fields})
        
        comment= attrs.get('comment',self.instance.comment if self.instance else None)
        if comment is None or not comment.strip():
            raise serializers.ValidationError({'comment': 'comment is required.'})
        
        task = attrs.get('task',self.instance.task if self.instance else None )
        subtask = attrs.get('subtask',self.instance.subtask if self.instance else None)
        if not task and not subtask:
            raise serializers.ValidationError({ 'detail': 'Task Id or Subtask Id is required.'})
        if task and subtask and subtask.task_id != task.id:
            raise serializers.ValidationError({'detail': 'This Subtask does not belong to the selected Task.'})

        return attrs

    def to_representation(self, instance):
        request = self.context.get('request')
        data = super().to_representation(instance)

        task = instance.task
        if task:
            project = task.project

            data['task'] = {
                'id': task.id,
                'title': task.title,
                'project': {
                    'id': project.id,
                    'project_title': project.project_title
                } if project else None
            }
        else:
            data.pop('task',None)
            # data['task']= None

        subtask = instance.subtask
        if subtask:
            data['subtask'] = {
                'id': subtask.id,
                'title': subtask.title
            }
        else:
            data.pop('subtask', None)
            # data['subtask'] = None

        for field in ['created_by', 'modified_by']:

            user = getattr(instance, field)

            if user:
                data[field] = {
                    'id': user.id,
                    'first_name': user.first_name,
                    'last_name': user.last_name,
                    # 'email': user.email,
                    'email': get_primary_email(user),
                    'profile': {
                        'id': user.profile.id,
                        'role': user.profile.role,
                        'is_default': user.profile.is_default
                    } if user.profile else None
                }
            else:
                data[field] = None

        if request and request.method == 'POST':
            data.pop('modified_by', None)
            data.pop('modified_at', None)

        return {
            'id': data['id'],
            'comment': data['comment'],
            **{
                key: value
                for key, value in data.items()
                if key not in ['id', 'comment']
            }
        }
        # user = instance.user
        # if user is None:
        #     data['user'] = None
        # else:
        #     data['user'] = {
        #         'id': user.id,
        #         'first_name': user.first_name,
        #         'last_name': user.last_name,
        #         'email': user.email
        #     }
        

        return data

    
#Restore
class RestoreSerializer(serializers.Serializer):
    model= serializers.ChoiceField(
        choices= [
            ('user', 'User'),
            ('client', 'Client'),
            ('project','Project')
        ]
    ) 
    id= serializers.IntegerField(min_value=1)

