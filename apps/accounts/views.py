from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from .models import User, Role
from .forms import RoleForm, CreateUserWithRoleForm
from .decorators import owner_required


@login_required
def dashboard(request):
    profile = request.user.profile
    context = {
        'can_stem_studio': profile.has_module_access('stem_studio'),
        'can_karaoke': profile.has_module_access('karaoke'),
        'can_music_creator': profile.has_module_access('music_creator'),
    }
    return render(request, 'accounts/dashboard.html', context)



@owner_required
def manage_access(request):
    """Panel exclusivo del dueño para crear roles y asignar accesos a usuarios."""
    roles = Role.objects.all()
    users = User.objects.select_related('profile__role').exclude(id=request.user.id)

    role_form = RoleForm()
    user_form = CreateUserWithRoleForm()

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'create_role':
            role_form = RoleForm(request.POST)
            if role_form.is_valid():
                role_form.save()
                messages.success(request, "Rol creado correctamente.")
                return redirect('accounts:manage_access')

        elif action == 'create_user':
            user_form = CreateUserWithRoleForm(request.POST)
            if user_form.is_valid():
                user_form.save()
                messages.success(request, "Usuario creado y rol asignado.")
                return redirect('accounts:manage_access')

        elif action == 'update_user_role':
            target_user = get_object_or_404(User, id=request.POST.get('user_id'))
            role_id = request.POST.get('role_id')
            target_user.profile.role = Role.objects.filter(id=role_id).first() if role_id else None
            target_user.profile.save()
            messages.success(request, f"Permisos actualizados para {target_user.username}.")
            return redirect('accounts:manage_access')

    context = {
        'roles': roles,
        'users': users,
        'role_form': role_form,
        'user_form': user_form,
    }
    return render(request, 'accounts/manage_access.html', context)