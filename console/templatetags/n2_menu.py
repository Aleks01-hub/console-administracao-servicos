# console/templatetags/n2_menu.py - perfil do usuário para a lateral (gerado pela integração)
from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def n2_perfil(context):
    """Perfil (ADMIN/OPERADOR/...) do usuário logado; vazio se anônimo ou em erro."""
    req = context.get("request")
    u = getattr(req, "user", None) or context.get("user")
    if u is None or not getattr(u, "is_authenticated", False):
        return ""
    try:
        from console.models import _perfil_user
        return (_perfil_user(u) or "").upper()
    except Exception:
        return "ADMIN" if getattr(u, "is_superuser", False) else ""
