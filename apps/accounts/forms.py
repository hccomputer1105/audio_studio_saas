from django import forms
from .models import User, Role, UserProfile


class RoleForm(forms.ModelForm):
    class Meta:
        model = Role
        fields = ['name', 'description', 'can_access_stem_studio', 'can_access_karaoke', 'max_file_size_mb']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: Productor Musical'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'can_access_stem_studio': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'can_access_karaoke': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'max_file_size_mb': forms.NumberInput(attrs={'class': 'form-control'}),
        }


class CreateUserWithRoleForm(forms.ModelForm):
    password = forms.CharField(widget=forms.PasswordInput(attrs={'class': 'form-control'}))
    role = forms.ModelChoiceField(
        queryset=Role.objects.all(),
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'}),
        label="Asignar Rol"
    )

    class Meta:
        model = User
        fields = ['username', 'email', 'password']
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
        }

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data['password'])
        if commit:
            user.save()
            user.profile.role = self.cleaned_data['role']
            user.profile.save()
        return user