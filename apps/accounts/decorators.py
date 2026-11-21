from functools import wraps
from django.core.exceptions import PermissionDenied
from django.contrib.auth.decorators import login_required


def module_required(module_key: str):
    """
    Uso: @module_required('stem_studio') o @module_required('karaoke')
    """
    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def _wrapped_view(request, *args, **kwargs):
            if request.user.profile.has_module_access(module_key):
                return view_func(request, *args, **kwargs)
            raise PermissionDenied("No tienes permisos para acceder a este módulo.")
        return _wrapped_view
    return decorator


def owner_required(view_func):
    """Restringe la vista solo al dueño o superusuario."""
    @wraps(view_func)
    @login_required
    def _wrapped_view(request, *args, **kwargs):
        if request.user.is_owner or request.user.is_superuser:
            return view_func(request, *args, **kwargs)
        raise PermissionDenied("Solo el administrador principal puede gestionar roles y usuarios.")
    return _wrapped_view