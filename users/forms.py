import re

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from .models import CustomUser

GHANA_CARD_PATTERN = re.compile(r'^GHA-\d{9}-\d$')

# Requires a proper local-part@domain.tld shape, e.g. name@gmail.com, name@yahoo.com,
# name@outlook.com, or any other correctly formatted domain.
EMAIL_PATTERN = re.compile(r'^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$')

# Requires 8+ chars with at least one lowercase, one uppercase, one digit, and one
# special character — enforced in addition to Django's AUTH_PASSWORD_VALIDATORS.
PASSWORD_COMPLEXITY_PATTERN = re.compile(
    r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[!@#$%^&*(),.?":{}|<>_\-+=~`\[\]/\\;\']).{8,}$'
)

class LoginForm(forms.Form):
    username = forms.CharField(
        max_length=150, 
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter username'})
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Enter password'})
    )

class RegisterForm(forms.ModelForm):
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Create password'})
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Confirm password'}),
        label="Confirm Password"
    )

    class Meta:
        model = CustomUser
        fields = [
            'username', 'first_name', 'last_name', 'email', 'role', 
            'ghana_card_number', 'ghana_card_front', 'ghana_card_back', 'profile_image'
        ]
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Create username (Optional)'}),
            'first_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'First name'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Last name'}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'Email address'}),
            'role': forms.Select(attrs={'class': 'form-control'}),
            'ghana_card_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. GHA-123456789-0'}),
            'ghana_card_front': forms.FileInput(attrs={'class': 'form-control'}),
            'ghana_card_back': forms.FileInput(attrs={'class': 'form-control'}),
            'profile_image': forms.FileInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].required = False
        self.fields['ghana_card_front'].required = True
        self.fields['ghana_card_back'].required = True
        self.fields['profile_image'].required = True
        # FR-01: public registration may only self-select Poster or Developer.
        # The 'admin' choice is restricted to this ChoiceField's valid set so a
        # crafted POST (role=admin) is rejected by Django's own validation.
        self.fields['role'].choices = [
            c for c in CustomUser.ROLE_CHOICES if c[0] != 'admin'
        ]

    def clean_email(self):
        email = self.cleaned_data.get("email", "").strip().lower()
        if not EMAIL_PATTERN.match(email):
            raise forms.ValidationError(
                "Enter a valid email address, e.g. name@gmail.com or name@yahoo.com."
            )
        return email

    def clean_password(self):
        password = self.cleaned_data.get("password", "")
        if not PASSWORD_COMPLEXITY_PATTERN.match(password):
            raise forms.ValidationError(
                "Password must be at least 8 characters and include an uppercase letter, "
                "a lowercase letter, a number, and a special character."
            )
        try:
            validate_password(password)
        except DjangoValidationError as exc:
            raise forms.ValidationError(exc.messages)
        return password

    def clean_ghana_card_number(self):
        raw = self.cleaned_data.get("ghana_card_number", "")
        normalized = raw.strip().upper()

        if not GHANA_CARD_PATTERN.match(normalized):
            raise forms.ValidationError("Invalid Ghana Card number format. Format must be GHA-XXXXXXXXX-X")

        # FR-08: prevent duplicate registrations using the same Ghana Card number.
        # The stored value is encrypted, so duplicates are detected via the
        # deterministic hash instead of a direct field lookup.
        card_hash = CustomUser.hash_ghana_card_number(normalized)
        if CustomUser.objects.filter(ghana_card_number_hash=card_hash).exists():
            raise forms.ValidationError("This Ghana Card number is already registered to an account.")

        return normalized

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        confirm_password = cleaned_data.get("confirm_password")

        if password != confirm_password:
            raise forms.ValidationError("Passwords do not match.")

        return cleaned_data

class ProfileForm(forms.ModelForm):
    class Meta:
        model = CustomUser
        fields = [
            'first_name', 'last_name', 'profile_image', 
            'github_url', 'linkedin_url'
        ]
        widgets = {
            'first_name': forms.TextInput(attrs={'class': 'form-control'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control'}),
            'profile_image': forms.FileInput(attrs={'class': 'form-control'}),
            'github_url': forms.URLInput(attrs={'class': 'form-control', 'placeholder': 'https://github.com/username'}),
            'linkedin_url': forms.URLInput(attrs={'class': 'form-control', 'placeholder': 'https://linkedin.com/in/username'}),
        }

class UserAdminCreateForm(forms.ModelForm):
    """Admin-only: manually create a user account (item 1)."""
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Set a password'})
    )

    class Meta:
        model = CustomUser
        fields = ['username', 'first_name', 'last_name', 'email', 'role', 'is_active']
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control'}),
            'first_name': forms.TextInput(attrs={'class': 'form-control'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'role': forms.Select(attrs={'class': 'form-control'}),
            'is_active': forms.CheckboxInput(),
        }

    def clean_email(self):
        email = self.cleaned_data.get("email", "").strip().lower()
        if not EMAIL_PATTERN.match(email):
            raise forms.ValidationError("Enter a valid email address, e.g. name@gmail.com.")
        return email

    def clean_password(self):
        password = self.cleaned_data.get("password", "")
        if not PASSWORD_COMPLEXITY_PATTERN.match(password):
            raise forms.ValidationError(
                "Password must be at least 8 characters and include an uppercase letter, "
                "a lowercase letter, a number, and a special character."
            )
        return password

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password"])
        user.is_staff = (user.role == "admin")
        if commit:
            user.save()
        return user


class UserAdminUpdateForm(forms.ModelForm):
    """Admin-only: edit profile fields, role, active/suspended status (item 1)."""
    class Meta:
        model = CustomUser
        fields = ['username', 'first_name', 'last_name', 'email', 'role', 'is_active']
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control'}),
            'first_name': forms.TextInput(attrs={'class': 'form-control'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'role': forms.Select(attrs={'class': 'form-control'}),
            'is_active': forms.CheckboxInput(),
        }

    def clean_email(self):
        email = self.cleaned_data.get("email", "").strip().lower()
        if not EMAIL_PATTERN.match(email):
            raise forms.ValidationError("Enter a valid email address, e.g. name@gmail.com.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.is_staff = (user.role == "admin")
        if commit:
            user.save()
        return user


class SettingsForm(forms.ModelForm):
    class Meta:
        model = CustomUser
        fields = [
            'email_notifications', 'browser_notifications',
            'public_profile', 'show_email'
        ]
        widgets = {
            'email_notifications': forms.CheckboxInput(),
            'browser_notifications': forms.CheckboxInput(),
            'public_profile': forms.CheckboxInput(),
            'show_email': forms.CheckboxInput(),
        }
