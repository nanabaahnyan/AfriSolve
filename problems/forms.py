from django import forms
from .models import Problem, Application, ProgressUpdate

class ProblemForm(forms.ModelForm):
    class Meta:
        model = Problem
        fields = ['title', 'description', 'category', 'budget']
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter clear title'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'placeholder': 'Describe the problem in detail...', 'rows': 5}),
            'category': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Design, Web, Mobile'}),
            'budget': forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 5000'}),
        }

class ApplicationForm(forms.ModelForm):
    class Meta:
        model = Application
        fields = ['estimated_duration', 'message']
        widgets = {
            'estimated_duration': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 2 weeks'}),
            'message': forms.Textarea(attrs={'class': 'form-control', 'placeholder': 'Write your proposal approach details...', 'rows': 4}),
        }

class ProgressUpdateForm(forms.ModelForm):
    class Meta:
        model = ProgressUpdate
        fields = ['problem', 'percentage', 'note']
        widgets = {
            'problem': forms.HiddenInput(),
            'percentage': forms.Select(attrs={'class': 'form-control'}),
            'note': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }


CATEGORY_CHOICES = [
    ('Health & Environment', 'Health & Environment'),
    ('Commerce', 'Commerce'),
    ('Education & Transport', 'Education & Transport'),
    ('Agriculture', 'Agriculture'),
    ('Other', 'Other'),
]


class ProblemAdminForm(forms.ModelForm):
    """Admin-only create/update for Problems (item 1) — lets an admin post a
    problem on behalf of a user, or edit an existing one."""

    class Meta:
        model = Problem
        fields = [
            'title', 'category', 'description', 'location', 'business_impact',
            'budget', 'status', 'poster', 'assigned_developer',
        ]
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control'}),
            # Free text with suggestions (not a restricted ChoiceField) — a
            # poster may have entered a custom category via "Other" on the
            # post-problem form, and a ChoiceField would reject that value
            # outright when an admin re-saves the problem unchanged.
            'category': forms.TextInput(attrs={'class': 'form-control', 'list': 'category-suggestions'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 5}),
            'location': forms.TextInput(attrs={'class': 'form-control'}),
            'business_impact': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'budget': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'status': forms.Select(attrs={'class': 'form-control'}),
            'poster': forms.Select(attrs={'class': 'form-control'}),
            'assigned_developer': forms.Select(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from users.models import CustomUser
        self.fields['poster'].queryset = CustomUser.objects.filter(role='poster', is_deleted=False)
        self.fields['assigned_developer'].queryset = CustomUser.objects.filter(role='developer', is_deleted=False)
        self.fields['assigned_developer'].required = False
