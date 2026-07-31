from django import forms
from .models import Team

class TeamForm(forms.ModelForm):
    member_usernames = forms.CharField(
        required=True,
        label="Invite Members by Username",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter comma-separated usernames (e.g. kojo_dev, yaw_coder)'
        }),
        help_text=(
            "At least one developer is required. Each gets an email invite with "
            "Accept/Decline links, plus a Pending Invites entry on their dashboard. "
            "The team becomes active as soon as one of them accepts — no admin approval needed."
        )
    )

    def clean_member_usernames(self):
        raw = self.cleaned_data.get("member_usernames", "")
        usernames = [u.strip() for u in raw.split(",") if u.strip()]
        if not usernames:
            raise forms.ValidationError("Enter at least one developer's username to invite.")
        return raw

    class Meta:
        model = Team
        fields = ['name', 'description']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter a unique team name'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 4, 'placeholder': 'Tell us about your team...'}),
        }
