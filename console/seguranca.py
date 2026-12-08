# ~/console-n2/console/seguranca.py
# Sprint 2.5 - Middleware de segurança do console (seção 7.1 do enunciado).
#  1. IP real do cliente atrás do Apache (X-Forwarded-For só é aceito vindo de 127.0.0.1).
#  2. Limite de tentativas de login por (IP, usuário) e por IP, com bloqueio temporário.
#  3. Expiração absoluta e por inatividade da sessão. O polling de status (GET /api/...)
#     não conta como atividade. Sessão expirada volta ao login SEM executar a ação pendente.
# Os contadores ficam no cache "seguranca" (arquivo), compartilhado entre os workers do gunicorn.

import hashlib
import time

from django.conf import settings
from django.contrib.auth import get_user_model, logout
from django.core.cache import caches
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.urls import NoReverseMatch, reverse

CAMPOS_USUARIO = ("username", "usuario", "user", "login", "email")
CAMPOS_SENHA = ("password", "senha")


def _cfg(nome, padrao):
    return int(getattr(settings, nome, padrao))


def _auditar(user, acao, resultado, detalhe):
    """Usa o registro de auditoria do projeto; nunca derruba a requisição."""
    if user is None:
        return
    try:
        from .models import registrar_auditoria
        registrar_auditoria(user, "autenticacao", acao, resultado, detalhe)
    except Exception:
        pass


def _url_login():
    try:
        return reverse("login")
    except NoReverseMatch:
        u = getattr(settings, "LOGIN_URL", "/login/")
        return "/login/" if u in ("/accounts/login/", "", None) else u


def _chave(*partes):
    return "seg:" + hashlib.sha256("|".join(partes).encode()).hexdigest()


class SegurancaMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    # ------------------------------------------------------------ utilidades
    @staticmethod
    def _ip_real(request):
        meta = request.META
        if meta.get("REMOTE_ADDR") in ("127.0.0.1", "::1") and meta.get("HTTP_X_FORWARDED_FOR"):
            meta["REMOTE_ADDR"] = meta["HTTP_X_FORWARDED_FOR"].split(",")[-1].strip()[:45]
        return meta.get("REMOTE_ADDR", "?")

    @staticmethod
    def _eh_api(request):
        return ("/api/" in request.path
                or request.headers.get("x-requested-with") == "XMLHttpRequest"
                or "application/json" in request.headers.get("accept", ""))

    @staticmethod
    def _passiva(request):
        # polling automático (status/logs/listagens) não renova a inatividade
        return request.method == "GET" and "/api/" in request.path and request.GET.get("op") != "consultar"

    @staticmethod
    def _campos_login(request):
        if request.method != "POST" or request.user.is_authenticated:
            return None
        if request.content_type not in ("application/x-www-form-urlencoded", "multipart/form-data"):
            return None
        post = request.POST
        usuario = next((post.get(c) for c in CAMPOS_USUARIO if c in post), None)
        if usuario is None or not any(c in post for c in CAMPOS_SENHA):
            return None
        return usuario.strip().lower()[:150]

    # -------------------------------------------------------------- principal
    def __call__(self, request):
        ip = self._ip_real(request)
        usuario = self._campos_login(request)
        if usuario is not None:
            return self._login(request, ip, usuario)
        r = self._sessao(request)
        if r is not None:
            return r
        return self.get_response(request)

    # ---------------------------------------------------- tentativas de login
    def _login(self, request, ip, usuario):
        c = caches["seguranca"]
        maximo = _cfg("CONSOLE_LOGIN_MAX_FALHAS", 5)
        maximo_ip = _cfg("CONSOLE_LOGIN_MAX_FALHAS_IP", 20)
        janela = _cfg("CONSOLE_LOGIN_JANELA", 900)
        bloqueio = _cfg("CONSOLE_LOGIN_BLOQUEIO", 900)
        k_user, k_ip = _chave("u", ip, usuario), _chave("ip", ip)
        agora = time.time()

        ate = max(c.get(k_user + ":bloq") or 0, c.get(k_ip + ":bloq") or 0)
        if ate > agora:
            minutos = max(1, int((ate - agora) // 60) + 1)
            alvo = get_user_model().objects.filter(username__iexact=usuario).first()
            _auditar(alvo, "LOGIN_BLOQUEADO", "NEGADO", f"IP: {ip} | tentativa durante bloqueio")
            texto = f"Muitas tentativas de login. Aguarde cerca de {minutos} minuto(s) e tente novamente."
            if self._eh_api(request):
                return JsonResponse({"sucesso": False, "erro": texto}, status=429)
            html = ("<!DOCTYPE html><html lang='pt-br'><meta charset='utf-8'><title>Acesso bloqueado</title>"
                    "<body style='font-family:system-ui;max-width:520px;margin:80px auto'>"
                    f"<h1>Acesso temporariamente bloqueado</h1><p>{texto}</p>"
                    f"<p><a href='{_url_login()}'>Voltar ao login</a></p></body></html>")
            resp = HttpResponse(html, status=429)
            resp["Retry-After"] = str(int(ate - agora))
            return resp

        resposta = self.get_response(request)

        if request.user.is_authenticated:          # login bem-sucedido zera os contadores do par
            c.delete_many([k_user, k_user + ":bloq"])
            request.session["_seg_inicio"] = request.session["_seg_ultima"] = agora
            return resposta

        falhas = (c.get(k_user) or 0) + 1
        falhas_ip = (c.get(k_ip) or 0) + 1
        c.set(k_user, falhas, janela)
        c.set(k_ip, falhas_ip, janela)
        if falhas >= maximo or falhas_ip >= maximo_ip:
            if falhas >= maximo:
                c.set(k_user + ":bloq", agora + bloqueio, bloqueio)
            if falhas_ip >= maximo_ip:
                c.set(k_ip + ":bloq", agora + bloqueio, bloqueio)
            alvo = get_user_model().objects.filter(username__iexact=usuario).first()
            _auditar(alvo, "LOGIN_BLOQUEIO", "NEGADO",
                     f"IP: {ip} | {falhas} falhas do usuário, {falhas_ip} do IP | bloqueio {bloqueio // 60} min")
        return resposta

    # ------------------------------------------------------ expiração de sessão
    def _sessao(self, request):
        if not request.user.is_authenticated:
            return None
        s = request.session
        agora = time.time()
        inicio, ultima = s.get("_seg_inicio"), s.get("_seg_ultima")
        if inicio is None:
            s["_seg_inicio"] = s["_seg_ultima"] = agora
            return None
        motivo = None
        if agora - inicio > _cfg("CONSOLE_SESSAO_ABSOLUTA", 8 * 3600):
            motivo = "absoluta"
        elif ultima and agora - ultima > _cfg("CONSOLE_SESSAO_INATIVIDADE", 30 * 60):
            motivo = "por inatividade"
        if motivo:
            user = request.user
            _auditar(user, "SESSAO_EXPIRADA", "SUCESSO",
                     f"Expiração {motivo}; ação pendente descartada: {request.method} {request.path[:80]}")
            logout(request)                        # invalida a sessão no servidor
            if self._eh_api(request):
                return JsonResponse({"sucesso": False, "sessao_expirada": True,
                                     "erro": "Sessão expirada. Entre novamente."}, status=401)
            return redirect(f"{_url_login()}?expirada=1")
        if not self._passiva(request):
            s["_seg_ultima"] = agora
        return None
