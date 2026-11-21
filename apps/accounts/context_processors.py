def user_permissions_context(request):
    if request.user.is_authenticated and hasattr(request.user, 'profile'):
        profile = request.user.profile
        return {
            'can_stem_studio': profile.has_module_access('stem_studio'),
            'can_karaoke': profile.has_module_access('karaoke'),
            'is_platform_owner': request.user.is_owner or request.user.is_superuser,
        }
    return {
        'can_stem_studio': False,
        'can_karaoke': False,
        'is_platform_owner': False,
    }