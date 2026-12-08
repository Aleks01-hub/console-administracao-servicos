
from functools import wraps
from django.http import JsonResponse


def api_login_required(view_func):
    """Exige autenticação e retorna JSON para APIs."""
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse(
                {'sucesso': False, 'erro': 'Autenticação necessária.'},
                status=401
            )
        return view_func(request, *args, **kwargs)

    return wrapper


def api_write_required(view_func):
    """Permite escrita somente para ADMIN e OPERADOR."""
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse(
                {'sucesso': False, 'erro': 'Autenticação necessária.'},
                status=401
            )

        permitido = (
            request.user.is_superuser
            or request.user.groups.filter(
                name__in=['ADMIN', 'OPERADOR']
            ).exists()
        )

        if not permitido:
            return JsonResponse(
                {'sucesso': False, 'erro': 'Permissão insuficiente.'},
                status=403
            )

        return view_func(request, *args, **kwargs)

    return wrapper
