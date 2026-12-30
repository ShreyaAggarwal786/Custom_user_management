
from django.contrib.auth.models import AbstractUser
from django.db import models, transaction
from django.conf import settings
from django.db.models.functions import Lower

class BaseModel(models.Model):
    created_by= models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete= models.SET_NULL,
        related_name="%(class)s_created",
        null=True, blank=True
    )
    created_at= models.DateTimeField(auto_now_add=True,blank=True,null=True)
    modified_by= models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete= models.SET_NULL,
        related_name= "%(class)s_modified",
        null=True,blank=True
    )
    modified_at= models.DateTimeField(blank=True,null=True)

    class Meta:
        abstract=True

class Status(BaseModel):
    status = models.CharField(max_length=50)
    is_default = models.BooleanField(default=False)
    class Meta:
        ordering = ['-id']
        constraints = [
            models.UniqueConstraint(
                Lower('status'),
                name='unique_status'
            )]
    def __str__(self):
        return self.status

class User(AbstractUser, BaseModel):    
    class Status(models.TextChoices):
        ACTIVE= "active", "Active"
        INACTIVE= "inactive", "Inactive"

    class Gender(models.TextChoices):
        FEMALE= "female","Female"
        MALE= "male","Male"
        OTHER= "other", "Other"

    class Blood_Group(models.TextChoices):
        A_POSITIVE= "A+","A+"
        A_NEGATIVE= "A-","A-"
        B_POSITIVE= "B+", "B+"
        B_NEGATIVE= "B-","B-"
        AB_POSITIVE= "AB+", "AB+"
        AB_NEGATIVE= "AB-","AB-"
        O_POSITIVE= "O+","O+"
        O_NEGATIVE= "O-","O-"

    profile= models.ForeignKey('Profile',on_delete= models.PROTECT,related_name= "users", blank=True, null=True)
    username= models.CharField(max_length=100, unique= True, blank=True, null=True)
    email= models.EmailField(unique= True, blank=True, null=True)
    date_of_birth= models.DateField(blank=True, null=True )
    gender= models.CharField(max_length=10, choices=Gender.choices, blank= True, null=True)
    nationality= models.CharField(max_length= 70, blank=True, null=True)
    image= models.ImageField(upload_to= "Profile_images/", null= True, blank=True)
    blood_group= models.CharField(max_length=3, choices=Blood_Group.choices, blank=True, null=True)
    # phone= models.CharField(max_length=15,blank= True, null=True)
    # country= models.CharField(max_length=100, blank=True,null=True)
    # permanent_address= models.TextField( blank=True,  null=True)
    # current_address=models.TextField( blank=True,  null=True)
    emergency_contact_name= models.CharField(max_length=50, blank=True, null=True)
    emergency_contact_number= models.BigIntegerField( blank= True,  null=True)
    emergency_contact_relationship= models.CharField(max_length= 50, blank=True,  null=True)
    status= models.CharField(max_length=10, choices=Status.choices, default= Status.ACTIVE, blank= True, null=True)
    is_password_default = models.BooleanField(default=True)
    otp_code= models.JSONField(default=dict, blank=True,  null=True)
    otp_request_timestamps= models.JSONField(default=list, blank=True, null=True)

    def __str__(self):
        return self.username or f"User.{self.pk}"

class UserContact(models.Model):
    # class ContactType(models.TextChoices):
    #     EMAIL = "email", "Email"
    #     PHONE = "phone", "Phone"

    user = models.ForeignKey( User, on_delete=models.SET_NULL, related_name="contacts", null=True,  blank=True)
    # contact_type = models.CharField(max_length=10,choices=ContactType.choices)
    email = models.EmailField(blank=True, null=True)
    phone = models.CharField(max_length=15, blank=True, null=True)
    is_primary = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                condition=models.Q(email__isnull=False) & ~models.Q(email=""),
                name="unique_user_contact_email"
            ),
            models.UniqueConstraint(
                fields=["phone"],
                condition=models.Q(phone__isnull=False) & ~models.Q(phone=""),
                name="unique_user_contact_phone"
            ),
            models.UniqueConstraint(
                fields=["user"],
                condition=(
                    models.Q(is_primary=True)),
                name="unique_primary_user_email"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(is_primary=False) |
                    (
                        models.Q(email__isnull=False) &
                        ~models.Q(email="")
                    )
                ),
                name="primary_contact_must_have_email"
            ),
            models.CheckConstraint(
                condition=(models.Q(email__isnull=False) & ~models.Q(email="")) |
                (models.Q(phone__isnull=False) & ~models.Q(phone="")),
                name="valid_user_contact"
            )
        ]


    def __str__(self):
        return self.email or self.phone or f"Contact.{self.pk}"

class UserAddress(models.Model):

    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        related_name="addresses",
        null=True,
        blank=True
    )

    address = models.TextField()
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    country = models.CharField(max_length=100)
    zipcode = models.CharField(max_length=20)
    is_primary = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(is_primary=True),
                name="unique_primary_user_address"
            )
        ]

    def __str__(self):
        return self.address or f"Address.{self.pk}"

class Profile(BaseModel):
        role= models.CharField(max_length=50, blank=True, null=True)
        is_default= models.BooleanField(default=False)
        permissions_configured = models.BooleanField(default=False)
        permissions = models.ManyToManyField( "auth.Permission", blank=True,related_name="profiles")

        class Meta:
            ordering=['-id']
            constraints=[
                models.UniqueConstraint(
                    Lower('role'),
                    name= 'unique_profile_role'
            )]

        def __str__(self):
            return self.role or f"Profile.{self.pk}"

#client model
class Client(BaseModel):
    class Status(models.TextChoices):
        ACTIVE="active","Active"
        INACTIVE="inactive","Inactive"

    first_name= models.CharField(max_length=100,blank=True, null=True)
    last_name= models.CharField(max_length=100, blank=True, null=True)
    email= models.EmailField(max_length=254, unique=True,blank=True, null=True)
    contact_number=models.CharField(max_length=15, blank=True, null=True)
    address=models.TextField(blank=True, null=True)
    country= models.CharField(max_length=100, blank=True, null=True)
    status= models.CharField(max_length=10, choices= Status.choices, default=Status.ACTIVE,blank=True, null=True)

    class Meta:
        ordering= ["-id"]

    def __str__(self):
        return f"{self.first_name} {self.last_name}"

class Project_Type(BaseModel):
    project_type= models.CharField(max_length=100)
    is_default= models.BooleanField(default=False)

    class Meta:
        ordering=['-id']
        constraints=[models.UniqueConstraint(
            Lower('project_type'),
            name= 'unique_project_type'
        )]
    def __str__(self):
        return self.project_type


class Project(BaseModel):
    project_type= models.ForeignKey(Project_Type, on_delete=models.PROTECT, related_name="projects", null=True, blank=True)
    status = models.ForeignKey(Status,on_delete=models.PROTECT,related_name="new_projects",null=True,blank=True)
    project_title= models.CharField(max_length=100, blank=True, null= True)
    description= models.TextField(blank=True, null=True)
    start_date= models.DateField(blank=True, null=True)
    date_of_completion= models.DateField(blank=True, null= True)
    is_deleted= models.BooleanField(default=False)

    client= models.ForeignKey(
        'Client',
        on_delete= models.PROTECT,
        related_name="projects",
        null=True, blank=True
)
    user_client = models.ForeignKey(
        'User',
        on_delete=models.PROTECT,
        related_name='client_projects',
        null=True,
        blank=True
    )
    manager= models.ForeignKey(
        'User',
        on_delete= models.PROTECT,
        related_name= "managed_projects",
        null= True, blank=True
    )
    
    def __str__(self):
        return self.project_title or f" Project.{self.pk}"

class ProjectAttachement(BaseModel):
    project= models.ForeignKey(
        'Project',
        on_delete= models.PROTECT,
        blank=True, null=True
    )
    file= models.FileField(upload_to="project_attachements/%y%m", null= True, blank=True)
    file_name= models.CharField(max_length=255,blank= True, null=True)
    # file_size= models.PositiveIntegerField(blank=True, null=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return self.file_name or f"Attachement.{self.pk}"


class ProjectMapping(BaseModel):

    project = models.ForeignKey(
        'Project',
        on_delete=models.PROTECT,
        related_name='project_mappings',
        null=True, blank=True
    )

    assigned_to = models.ManyToManyField(
        'User',
        related_name='mapped_projects',
        blank=True
    )
    assigned_by = models.JSONField(default=dict, blank=True)
    assigned_at = models.DateTimeField(null=True, blank=True)

    
    class Meta:
        ordering = ['-id']
        constraints = [
            models.UniqueConstraint(
                fields=['project'],
                name='unique_mapping'
            )]
    def __str__(self):
        return f"{self.project}"



class ProjectTask(BaseModel): 
    status = models.ForeignKey(Status,on_delete=models.PROTECT,related_name="new_project_tasks", null=True, blank=True)
    project = models.ForeignKey('Project', on_delete=models.PROTECT, related_name='tasks', null=True, blank=True)
    assign_by = models.ForeignKey('User', on_delete=models.PROTECT, related_name='assigned_by_tasks', null=True, blank=True)
    assign_to = models.ForeignKey('User',on_delete=models.PROTECT, related_name='assigned_tasks', null=True, blank=True)
    title = models.CharField(max_length=200, null=True, blank=True)
    description = models.TextField(null=True, blank=True)
    is_deleted = models.BooleanField(default=False)
    task_start_date = models.DateField( null=True, blank=True)
    task_complete_date = models.DateField(null=True, blank=True)
    
    class Meta:
        ordering = ['-id']
        constraints = [
            models.UniqueConstraint(
                fields=['project', 'title'],
                name='unique_task_title_per_project'
            )]
    def __str__(self):
        return self.title or f"Task.{self.pk}"

class SubTask(BaseModel):
    task = models.ForeignKey(
        ProjectTask,
        on_delete=models.CASCADE,
        related_name="subtasks",
        null=True, blank=True
    )
    assign_by = models.ForeignKey(
        'User',
        on_delete=models.PROTECT,
        related_name='assigned_by_subtasks',
        null=True,
        blank=True
    )
    assign_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="assigned_subtasks",
        null= True, blank=True
    )

    title = models.CharField(max_length=255, null=True,blank=True)
    description = models.TextField(blank=True, null=True)
    status = models.ForeignKey(Status,on_delete=models.PROTECT,related_name="new_subtasks",null=True,blank=True)
    is_deleted = models.BooleanField(default=False)
    subtask_start_date = models.DateField(blank=True,null=True)
    subtask_complete_date = models.DateField(blank=True, null=True)
    class Meta:
        ordering = ['-id']
        constraints = [
        models.UniqueConstraint(
            fields=['task', 'title'],
            name='unique_subtask_title_per_task'
        )]

    def __str__(self):
        return self.title



class Comment(BaseModel):
    task = models.ForeignKey('ProjectTask',on_delete=models.CASCADE,related_name='comments', blank= True, null=True)
    subtask = models.ForeignKey(SubTask,on_delete=models.CASCADE,related_name="comments",null=True,blank=True)
    comment = models.TextField(blank= True, null=True)
    class Meta:
        ordering=['-id']
    def __str__(self):
        return f"comment {self.id}"


class Priority(models.Model):
    priority_name = models.CharField(max_length=15, null=True,blank=True) 
    level= models.PositiveIntegerField(unique=True)
    class Meta:
        ordering= ['-id']
        constraints= [
            models.UniqueConstraint(
                Lower('priority_name'),
                name="unique_priority"
            )]
    def __str__(self):
        return self.priority_name

    
class Issues(BaseModel):
    project= models.ForeignKey(Project, on_delete=models.PROTECT, related_name="issues", null= True, blank=True)
    task= models.ForeignKey(ProjectTask, on_delete=models.PROTECT, related_name= "issues", null=True, blank=True)
    subtask= models.ForeignKey(SubTask, on_delete=models.PROTECT, related_name= "issues", null= True, blank= True)
    title= models.CharField(max_length=255, null=True, blank=True)
    description= models.TextField(null=True, blank=True)
    issue_status= models.ForeignKey(Status, on_delete=models.PROTECT, related_name='issues', null= True, blank= True)
    priority= models.ForeignKey(Priority, on_delete=models.PROTECT, related_name='issues', null=True, blank=True)
    resolved_at= models.DateTimeField(null=True, blank=True)
    class Meta:
        ordering=['-id']
        constraints= [
            models.UniqueConstraint(
                fields=["title","project"],
                condition= models.Q(
                    project__isnull= False,
                    task__isnull= True,
                    subtask__isnull= True
                ),
                name= "unique_project_issue_title"
            ),
            models.UniqueConstraint(
                fields=["title","task"],
                condition= models.Q(
                    project__isnull= True,
                    task__isnull= False,
                    subtask__isnull= True
                ),
                name= "unique_task_issue_title"
            ),
            models.UniqueConstraint(
                fields=["title","subtask"],
                condition= models.Q(
                    project__isnull= True,
                    task__isnull= True,
                    subtask__isnull= False
                ),
                name= "unique_subtask_issue_title"
            )
        ]
    
    def __str__ (self):
        return  self.title or f"issue {self.id}"

