# Seção 7: "Criar usuários e atribuir permissões" é exclusivo do ADMIN.
# A checagem é feita aqui, a cada requisição; esconder o item do menu não é controle de acesso.
import re

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import redirect, render

from .models import _perfil_user, registrar_auditoria

PERFIS = ("ADMIN", "OPERADOR", "LEITOR")
_USERNAME = re.compile(r"^[a-z][a-z0-9_.-]{2,30}$")
RECURSO = "usuarios"


def _definir_perfil(user, perfil):
    for nome in PERFIS:
        Group.objects.get_or_create(name=nome)
    user.groups.remove(*Group.objects.filter(name__in=PERFIS))
    user.groups.add(Group.objects.get(name=perfil))


def _criar(request):
    username = (request.POST.get("username") or "").strip().lower()
    email = (request.POST.get("email") or "").strip()[:150]
    senha = request.POST.get("senha") or ""
    perfil = (request.POST.get("perfil") or "").upper()
    User = get_user_model()
    if not _USERNAME.match(username):
        return "Usuário inválido: 3 a 31 caracteres, minúsculas, números, ponto, hífen ou sublinhado, começando por letra."
    if perfil not in PERFIS:
        return "Perfil inválido."
    if User.objects.filter(username__iexact=username).exists():
        return "Já existe um usuário com esse nome."
    novo = User(username=username, email=email)
    try:
        validate_password(senha, novo)
    except ValidationError as e:
        return "Senha recusada: " + " ".join(e.messages)
    with transaction.atomic():
        novo.set_password(senha)        # hash do Django (PBKDF2); a senha nunca vai para a auditoria
        novo.save()
        _definir_perfil(novo, perfil)
    registrar_auditoria(request.user, RECURSO, "USUARIO_CRIAR", "SUCESSO", f"usuario={username} perfil={perfil}")
    return None


def _alvo(request):
    return get_user_model().objects.filter(pk=request.POST.get("id")).first()


def _alterar_perfil(request):
    alvo, perfil = _alvo(request), (request.POST.get("perfil") or "").upper()
    if alvo is None or perfil not in PERFIS:
        return "Usuário ou perfil inválido."
    if alvo.pk == request.user.pk:
        return "Você não pode alterar o próprio perfil (evita perder o acesso de administrador)."
    if alvo.is_superuser:
        return "Superusuários são geridos pelo terminal (manage.py), não pelo painel."
    antes = _perfil_user(alvo)
    _definir_perfil(alvo, perfil)
    registrar_auditoria(request.user, RECURSO, "USUARIO_PERFIL", "SUCESSO", f"usuario={alvo.username} {antes} -> {perfil}")
    return None


def _ativar(request, ativo):
    alvo = _alvo(request)
    if alvo is None:
        return "Usuário inválido."
    if alvo.pk == request.user.pk:
        return "Você não pode desativar a própria conta."
    alvo.is_active = ativo
    alvo.save(update_fields=["is_active"])
    registrar_auditoria(request.user, RECURSO, "USUARIO_ATIVAR" if ativo else "USUARIO_DESATIVAR", "SUCESSO",
                        f"usuario={alvo.username}")
    return None


ACOES = {
    "criar": _criar,
    "perfil": _alterar_perfil,
    "ativar": lambda r: _ativar(r, True),
    "desativar": lambda r: _ativar(r, False),
}


def pagina_usuarios(request):
    perfil = _perfil_user(request.user)
    if perfil != "ADMIN":
        registrar_auditoria(request.user, RECURSO, "ACESSO_PAGINA", "NEGADO", f"perfil={perfil}")
        return render(request, "console/usuarios.html", {"negado": True, "perfil": perfil}, status=403)

    if request.method == "POST":
        acao = request.POST.get("acao", "")
        funcao = ACOES.get(acao)
        erro = funcao(request) if funcao else "Ação inválida."
        if erro:
            registrar_auditoria(request.user, RECURSO, f"USUARIO_{acao.upper()[:20] or '?'}", "FALHA", erro[:200])
            messages.error(request, erro)
        else:
            messages.success(request, "Alteração aplicada.")
        return redirect("pagina_usuarios")      # POST/redirect/GET: recarregar não repete a ação

    usuarios = list(get_user_model().objects.order_by("username").prefetch_related("groups"))
    for u in usuarios:
        u.perfil_console = _perfil_user(u)
    ativos = sum(1 for u in usuarios if u.is_active)
    return render(request, "console/usuarios.html", {
        "negado": False, "perfil": perfil, "perfis": PERFIS, "usuarios": usuarios,
        "total_usuarios": len(usuarios), "usuarios_ativos": ativos, "usuarios_inativos": len(usuarios) - ativos,
    })
