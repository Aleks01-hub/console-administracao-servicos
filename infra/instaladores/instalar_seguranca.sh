#!/bin/bash
# Sprint 2.5 do Projeto Final N2 - endurecimento do console (seção 7.1 do enunciado).
#   - Django sob gunicorn como serviço systemd (console-n2, usuário comum, só em 127.0.0.1:8001)
#   - Apache como proxy reverso HTTPS (certificado próprio, CN console.empresa.test) + redirect do HTTP
#   - Registro DNS console.empresa.test conferido no BIND (criado pelo agente se faltar)
#   - Limite de tentativas de login, expiração absoluta e por inatividade, cookies Secure/HttpOnly/SameSite
#   - Auditoria com filtros, paginação e exportação CSV (ADMIN global, OPERADOR só as próprias ações)
#   - Recuperação armada do Apache quando o painel mandar parar o apache2
#   - Conferência (somente leitura) de itens da base: hash no FTP, fila do Postfix e SSH por chave
# Uso no Debian:  sudo bash instalar_seguranca.sh
# Faz backup antes de alterar, desfaz a etapa que falhar e gera um reverter.sh.
# NÃO mexe no sshd_config, no site atual do Apache (porta 80) nem no runserver da 8080.
[ "$(id -u)" -eq 0 ] || { echo "Rode com: sudo bash $0"; exit 1; }

U="${SUDO_USER:-aleks}"; [ "$U" = root ] && U=aleks
HOME_U=$(getent passwd "$U" | cut -d: -f6)
PROJ="$HOME_U/console-n2"
APP="$PROJ/console"
NOME=console.empresa.test
IP=192.168.100.10
PORTA=8001
ENVF=/etc/console-n2/console-n2.env
WWW=/var/www/console-n2
CRT=/etc/ssl/certs/console-n2.crt
KEY=/etc/ssl/private/console-n2.key
CA_CRT=/etc/ssl/certs/console-n2-ca.crt
CA_KEY=/etc/ssl/private/console-n2-ca.key
SITE=/etc/apache2/sites-available/console-n2.conf
export no_proxy="127.0.0.1,localhost,$NOME,$IP,.empresa.test" NO_PROXY="127.0.0.1,localhost,$NOME,$IP,.empresa.test"
UNIT=/etc/systemd/system/console-n2.service
SRC=/root/sprint25-arquivos
BK="/root/backup-seguranca-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BK" "$SRC"
RES=()
ok()    { echo -e "  \e[32m[OK]\e[0m $1";    RES+=("OK     $1"); }
falha() { echo -e "  \e[31m[FALHA]\e[0m $1"; RES+=("FALHA  $1"); }
aviso() { echo -e "  \e[33m[AVISO]\e[0m $1"; RES+=("AVISO  $1"); }
etapa() { echo; echo "=== $1 ==="; }
resumo() {
  echo; echo "================ RESUMO ================"
  printf '%s\n' "${RES[@]}"
  echo "Backups e reverter.sh: $BK"
}

# =====================================================================
# Arquivos novos (gravados em $SRC e depois instalados)
# =====================================================================
cat > "$SRC/seguranca.py" <<'__FIM_ARQUIVO__'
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
__FIM_ARQUIVO__

cat > "$SRC/views_auditoria.py" <<'__FIM_ARQUIVO__'
# ~/console-n2/console/views_auditoria.py
# Sprint 2.5 - Auditoria com filtros, paginação e exportação CSV (seções 4, 7 e 7.3).
# ADMIN consulta tudo; OPERADOR só as próprias ações; LEITOR é recusado (e a recusa é auditada).
# Somente leitura: nenhuma rota edita ou exclui eventos. O modelo é localizado pelos campos
# (recurso/acao/resultado) para não depender do nome da classe.

import csv
import datetime as dt
from urllib.parse import urlencode

from django.apps import apps
from django.core.paginator import Paginator
from django.db import models as m
from django.http import HttpResponse
from django.shortcuts import render

from .models import _perfil_user, registrar_auditoria

POR_PAGINA = 25
LIMITE_CSV = 5000


def _modelo():
    for mod in apps.get_app_config("console").get_models():
        nomes = {f.name for f in mod._meta.fields}
        if {"recurso", "acao", "resultado"} <= nomes:
            return mod
    raise LookupError("Modelo de auditoria não encontrado")


def _campo(mod, *candidatos, tipo=None):
    campos = {f.name: f for f in mod._meta.fields}
    for c in candidatos:
        if c in campos:
            return campos[c]
    if tipo:
        return next((f for f in mod._meta.fields if isinstance(f, tipo)), None)
    return None


def _mapa(mod):
    return {
        "data": _campo(mod, "data_hora", "instante", "criado_em", "data", "timestamp", "momento",
                       tipo=m.DateTimeField),
        "usuario": _campo(mod, "usuario", "user", "username", "autor"),
        "perfil": _campo(mod, "perfil", "papel"),
        "recurso": _campo(mod, "recurso"),
        "acao": _campo(mod, "acao"),
        "resultado": _campo(mod, "resultado"),
        "detalhes": _campo(mod, "detalhes", "detalhe", "descricao", "mensagem", "diferencas"),
        "correlacao": _campo(mod, "correlacao_id", "correlacao", "tarefa_id"),
    }


def _valor(obj, campo):
    if campo is None:
        return ""
    v = getattr(obj, campo.name, "")
    if isinstance(campo, m.ForeignKey):
        return getattr(v, "username", None) or str(v or "")
    if isinstance(v, dt.datetime):
        from django.utils import timezone
        return timezone.localtime(v).strftime("%d/%m/%Y %H:%M:%S") if timezone.is_aware(v) else v.strftime(
            "%d/%m/%Y %H:%M:%S")
    return "" if v is None else str(v)


def _filtro_usuario(campo, valor, exato=False):
    if isinstance(campo, m.ForeignKey):
        return {f"{campo.name}__username" + ("" if exato else "__icontains"): valor}
    return {campo.name + ("" if exato else "__icontains"): valor}


def _consulta(request, perfil):
    mod = _modelo()
    mp = _mapa(mod)
    qs = mod.objects.all()
    g = request.GET
    filtros = {k: (g.get(k) or "").strip()[:80] for k in ("usuario", "recurso", "acao", "resultado", "de", "ate", "q")}

    if perfil == "OPERADOR" and mp["usuario"] is not None:   # próprias ações, decidido no backend
        qs = qs.filter(**_filtro_usuario(mp["usuario"], request.user.username, exato=True))
        filtros["usuario"] = ""
    elif filtros["usuario"] and mp["usuario"] is not None:
        qs = qs.filter(**_filtro_usuario(mp["usuario"], filtros["usuario"]))

    for chave in ("recurso", "resultado"):
        if filtros[chave] and mp[chave] is not None:
            qs = qs.filter(**{mp[chave].name: filtros[chave]})
    if filtros["acao"] and mp["acao"] is not None:
        qs = qs.filter(**{mp["acao"].name + "__icontains": filtros["acao"]})
    if filtros["q"] and mp["detalhes"] is not None:
        qs = qs.filter(**{mp["detalhes"].name + "__icontains": filtros["q"]})
    for chave, op in (("de", "gte"), ("ate", "lte")):
        if filtros[chave] and mp["data"] is not None:
            try:
                dia = dt.date.fromisoformat(filtros[chave])
                qs = qs.filter(**{f"{mp['data'].name}__date__{op}": dia})
            except ValueError:
                filtros[chave] = ""
    ordem = "-" + (mp["data"].name if mp["data"] is not None else "pk")
    return mod, mp, qs.order_by(ordem, "-pk"), filtros


def _linhas(objs, mp):
    return [{k: _valor(o, c) for k, c in mp.items()} for o in objs]


def pagina_auditoria(request):
    perfil = _perfil_user(request.user)
    if perfil not in ("ADMIN", "OPERADOR"):
        registrar_auditoria(request.user, "auditoria", "ACESSO_PAGINA", "NEGADO", f"Perfil {perfil} bloqueado")
        return render(request, "console/auditoria_filtros.html", {"perfil": perfil, "negado": True}, status=403)

    mod, mp, qs, filtros = _consulta(request, perfil)
    ativos = {k: v for k, v in filtros.items() if v}

    if request.GET.get("formato") == "csv":
        registrar_auditoria(request.user, "auditoria", "EXPORTAR", "SUCESSO",
                            f"CSV filtros={ativos or 'nenhum'} (máx. {LIMITE_CSV})")
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="auditoria-{dt.datetime.now():%Y%m%d-%H%M%S}.csv"'
        resp.write("\ufeff")
        w = csv.writer(resp, delimiter=";")
        cab = ["data", "usuario", "perfil", "recurso", "acao", "resultado", "detalhes", "correlacao"]
        w.writerow(cab)
        for linha in _linhas(qs[:LIMITE_CSV], mp):
            # evita injeção de fórmula ao abrir no Excel/LibreOffice
            w.writerow([("'" + v) if v[:1] in ("=", "+", "-", "@") else v for v in (linha[c] for c in cab)])
        return resp

    if ativos:
        registrar_auditoria(request.user, "auditoria", "CONSULTA", "SUCESSO", f"filtros={ativos}")

    pagina = Paginator(qs, POR_PAGINA).get_page(request.GET.get("pagina"))
    base = mod.objects.all()
    opcoes = {}
    for chave in ("recurso", "resultado"):
        c = mp[chave]
        opcoes[chave] = list(base.order_by(c.name).values_list(c.name, flat=True).distinct()[:60]) if c else []
    return render(request, "console/auditoria_filtros.html", {
        "perfil": perfil, "negado": False, "pagina": pagina, "linhas": _linhas(pagina.object_list, mp),
        "filtros": filtros, "opcoes": opcoes, "qs": urlencode(ativos), "total": pagina.paginator.count,
        "escopo": "global" if perfil == "ADMIN" else "somente as suas ações",
    })
__FIM_ARQUIVO__

cat > "$SRC/auditoria_filtros.html" <<'__FIM_ARQUIVO__'
{% extends "console/_redes_base.html" %}
{% block titulo %}Auditoria · Console N2{% endblock %}
{% block h1 %}Auditoria persistente{% endblock %}
{% block sub %}Registros somente leitura{% if not negado %} · escopo: {{ escopo }}{% endif %}{% endblock %}
{% block conteudo %}
{% if negado %}
<section class="card" role="alert"><h2>Não autorizado</h2>
  <p>O perfil {{ perfil }} não consulta a auditoria. A tentativa foi registrada.</p></section>
{% else %}
<section class="card" aria-labelledby="t-filtros">
  <h2 id="t-filtros">Filtros</h2>
  <form method="get" class="linha" aria-label="Filtrar eventos">
    {% if perfil == "ADMIN" %}<label>Usuário <input name="usuario" value="{{ filtros.usuario }}" size="10"></label>{% endif %}
    <label>Recurso <select name="recurso"><option value="">todos</option>
      {% for o in opcoes.recurso %}<option {% if o == filtros.recurso %}selected{% endif %}>{{ o }}</option>{% endfor %}</select></label>
    <label>Ação <input name="acao" value="{{ filtros.acao }}" size="12" placeholder="LOGIN"></label>
    <label>Resultado <select name="resultado"><option value="">todos</option>
      {% for o in opcoes.resultado %}<option {% if o == filtros.resultado %}selected{% endif %}>{{ o }}</option>{% endfor %}</select></label>
    <label>De <input type="date" name="de" value="{{ filtros.de }}"></label>
    <label>Até <input type="date" name="ate" value="{{ filtros.ate }}"></label>
    <label>Texto <input name="q" value="{{ filtros.q }}" size="12" placeholder="nos detalhes"></label>
    <button type="submit">Filtrar</button>
    <a href="/auditoria/">Limpar</a>
    <a href="?{{ qs }}{% if qs %}&amp;{% endif %}formato=csv">Exportar CSV</a>
  </form>
</section>
<section class="card" aria-labelledby="t-ev">
  <h2 id="t-ev">Eventos ({{ total }})</h2>
  {% if linhas %}
  <table><thead><tr><th>Data/hora</th><th>Usuário</th><th>Perfil</th><th>Recurso</th><th>Ação</th><th>Resultado</th><th>Detalhes</th><th>Correlação</th></tr></thead>
  <tbody>{% for l in linhas %}<tr><td>{{ l.data }}</td><td><b>{{ l.usuario }}</b></td><td>{{ l.perfil }}</td><td>{{ l.recurso }}</td>
    <td>{{ l.acao }}</td><td>{{ l.resultado }}</td><td>{{ l.detalhes|truncatechars:220 }}</td><td>{{ l.correlacao|truncatechars:10 }}</td></tr>{% endfor %}</tbody></table>
  <nav aria-label="Paginação" style="margin-top:12px;display:flex;gap:12px;align-items:center;font-size:13px">
    {% if pagina.has_previous %}<a href="?{{ qs }}{% if qs %}&amp;{% endif %}pagina=1">« primeira</a>
      <a href="?{{ qs }}{% if qs %}&amp;{% endif %}pagina={{ pagina.previous_page_number }}">‹ anterior</a>{% endif %}
    <span>Página {{ pagina.number }} de {{ pagina.paginator.num_pages }}</span>
    {% if pagina.has_next %}<a href="?{{ qs }}{% if qs %}&amp;{% endif %}pagina={{ pagina.next_page_number }}">próxima ›</a>
      <a href="?{{ qs }}{% if qs %}&amp;{% endif %}pagina={{ pagina.paginator.num_pages }}">última »</a>{% endif %}
  </nav>
  {% else %}<p>Nenhum evento encontrado com esses filtros.</p>{% endif %}
</section>
{% endif %}
{% endblock %}
__FIM_ARQUIVO__

cat > "$SRC/settings_bloco.py" <<'__FIM_ARQUIVO__'

# ==== Sprint 2.5 - endurecimento (instalar_seguranca.sh) - NÃO EDITAR ESTE BLOCO À MÃO ====
# Valores sensíveis vêm de /etc/console-n2/console-n2.env (fora do Git), carregado pelo systemd.
# Sem CONSOLE_HTTPS=1 (ex.: runserver de desenvolvimento) os cookies não exigem HTTPS.
import os as _os25
SECRET_KEY = _os25.environ.get("DJANGO_SECRET_KEY") or SECRET_KEY
_CONSOLE_HTTPS = _os25.environ.get("CONSOLE_HTTPS") == "1"

ALLOWED_HOSTS = list(globals().get("ALLOWED_HOSTS") or [])
if "*" not in ALLOWED_HOSTS:
    for _h in ("__NOME__", "__IP__", "127.0.0.1", "localhost"):
        if _h not in ALLOWED_HOSTS:
            ALLOWED_HOSTS.append(_h)

MIDDLEWARE = list(MIDDLEWARE)
if "django.middleware.security.SecurityMiddleware" not in MIDDLEWARE:
    MIDDLEWARE.insert(0, "django.middleware.security.SecurityMiddleware")
if "console.seguranca.SegurancaMiddleware" not in MIDDLEWARE:
    MIDDLEWARE.append("console.seguranca.SegurancaMiddleware")

CACHES = dict(globals().get("CACHES") or {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
CACHES["seguranca"] = {"BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
                       "LOCATION": "__PROJ__/.cache_seguranca", "TIMEOUT": 3600}

# Login: 5 falhas em 15 min por (IP, usuário) ou 20 por IP -> bloqueio de 15 min
CONSOLE_LOGIN_MAX_FALHAS = int(_os25.environ.get("CONSOLE_LOGIN_MAX_FALHAS", 5))
CONSOLE_LOGIN_MAX_FALHAS_IP = int(_os25.environ.get("CONSOLE_LOGIN_MAX_FALHAS_IP", 20))
CONSOLE_LOGIN_JANELA = int(_os25.environ.get("CONSOLE_LOGIN_JANELA", 900))
CONSOLE_LOGIN_BLOQUEIO = int(_os25.environ.get("CONSOLE_LOGIN_BLOQUEIO", 900))
# Sessão: expiração absoluta (8 h) e por inatividade (30 min)
CONSOLE_SESSAO_ABSOLUTA = int(_os25.environ.get("CONSOLE_SESSAO_ABSOLUTA", 8 * 3600))
CONSOLE_SESSAO_INATIVIDADE = int(_os25.environ.get("CONSOLE_SESSAO_INATIVIDADE", 30 * 60))
SESSION_COOKIE_AGE = CONSOLE_SESSAO_ABSOLUTA
SESSION_EXPIRE_AT_BROWSER_CLOSE = True

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
if "STATIC_ROOT" not in globals() or not globals().get("STATIC_ROOT"):
    STATIC_ROOT = "__WWW__/static"
STATIC_URL = globals().get("STATIC_URL") or "/static/"

if _CONSOLE_HTTPS:
    DEBUG = False                                   # erros sem detalhes internos
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = False                     # o redirect é feito pelo Apache
    CSRF_TRUSTED_ORIGINS = list(globals().get("CSRF_TRUSTED_ORIGINS") or [])
    for _o in ("https://__NOME__", "https://__IP__"):
        if _o not in CSRF_TRUSTED_ORIGINS:
            CSRF_TRUSTED_ORIGINS.append(_o)
# ==== fim Sprint 2.5 ====
__FIM_ARQUIVO__

# =====================================================================
# AÇÕES
# =====================================================================
etapa "0. Pré-checagem"
[ -f "$PROJ/manage.py" ] && [ -d "$APP" ] || { falha "Projeto Django não encontrado em $PROJ (abortando)"; resumo; exit 1; }
PKG=$(grep -oP 'DJANGO_SETTINGS_MODULE["'"'"']\s*,\s*["'"'"']\K[A-Za-z0-9_.]+(?=\.settings)' "$PROJ/manage.py" | head -1)
SETTINGS="$PROJ/${PKG//.//}/settings.py"
[ -n "$PKG" ] && [ -f "$SETTINGS" ] && [ -f "${SETTINGS%settings.py}wsgi.py" ] || { falha "Não achei o settings.py pelo manage.py (abortando)"; resumo; exit 1; }
ok "Projeto $PROJ | settings: $PKG.settings | WSGI: $PKG.wsgi | usuário: $U"
PY=""
for d in venv .venv env; do
  [ -x "$PROJ/$d/bin/python" ] && sudo -u "$U" "$PROJ/$d/bin/python" -c "import django" 2>/dev/null && { PY="$PROJ/$d/bin/python"; VENV="$PROJ/$d"; break; }
done
if [ -z "$PY" ]; then sudo -u "$U" python3 -c "import django" 2>/dev/null && PY=python3; fi
[ -n "$PY" ] || { falha "Nenhum Python com Django encontrado (venv ou sistema) (abortando)"; resumo; exit 1; }
ok "Python do console: $PY (Django $(sudo -u "$U" "$PY" -c 'import django;print(django.get_version())'))"
if ss -lntH | awk '{print $4}' | grep -q ":$PORTA\$" && ! systemctl is-active -q console-n2; then
  falha "Porta $PORTA já está em uso por outro processo (abortando)"; resumo; exit 1; fi
for f in "$APP/models.py" "$APP/urls.py" "$APP/templates/console/_redes_base.html"; do
  [ -f "$f" ] || { falha "Arquivo esperado não existe: $f (rode a Sprint 2 antes)"; resumo; exit 1; }
done
grep -q "def registrar_auditoria" "$APP/models.py" && grep -q "def _perfil_user" "$APP/models.py" \
  || { falha "models.py sem registrar_auditoria/_perfil_user (abortando)"; resumo; exit 1; }
HTTP_SITE_ANTES=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 -H "Host: site.empresa.test" http://127.0.0.1/)
ok "Site atual na porta 80 responde HTTP $HTTP_SITE_ANTES (será preservado)"

etapa "1. Backups em $BK"
cp -a "$SETTINGS" "$BK/settings.py"; cp -a "$APP/urls.py" "$BK/urls.py"
cp -a /etc/apache2 "$BK/apache2"
[ -f /opt/console-agent/agent.py ] && cp -a /opt/console-agent/agent.py "$BK/agent.py"
[ -f "$UNIT" ] && cp -a "$UNIT" "$BK/console-n2.service"
cat > "$BK/reverter.sh" <<EOF
#!/bin/bash
# Desfaz a Sprint 2.5 (gerado por instalar_seguranca.sh). Uso: sudo bash $BK/reverter.sh
a2dissite -q console-n2 2>/dev/null; apache2ctl configtest && systemctl reload apache2
systemctl disable --now console-n2 2>/dev/null; rm -f $UNIT; systemctl daemon-reload
cp -a $BK/settings.py "$SETTINGS"; cp -a $BK/urls.py "$APP/urls.py"
[ -f $BK/agent.py ] && cp -a $BK/agent.py /opt/console-agent/agent.py && systemctl restart console-agent
echo "Revertido. O console volta a ser o runserver: cd $PROJ && python manage.py runserver 0.0.0.0:8080"
EOF
chmod 700 "$BK/reverter.sh"
ok "Backups de settings.py, urls.py, /etc/apache2 e agent.py + $BK/reverter.sh"

etapa "2. Segredos fora do código ($ENVF)"
mkdir -p /etc/console-n2; chmod 755 /etc/console-n2
if [ ! -f "$ENVF" ]; then
  USO_KEY=$(grep -rl --include=*.py "SECRET_KEY" "$PROJ" 2>/dev/null | grep -v -e "/settings.py$" -e "/venv/" -e "/.venv/" -e "/env/" | head -3)
  {
    echo "# Console N2 - variáveis do serviço (fora do Git). Lido pelo systemd (console-n2.service)."
    echo "CONSOLE_HTTPS=1"
    if [ -z "$USO_KEY" ]; then
      echo "DJANGO_SECRET_KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(50))')"
    else
      echo "# DJANGO_SECRET_KEY não definida: a chave atual é usada em $USO_KEY"
    fi
    echo "# Para demonstrar a expiração por inatividade, baixe para 60 e reinicie: systemctl restart console-n2"
    echo "CONSOLE_SESSAO_INATIVIDADE=1800"
    echo "CONSOLE_SESSAO_ABSOLUTA=28800"
    echo "CONSOLE_LOGIN_MAX_FALHAS=5"
    echo "CONSOLE_LOGIN_BLOQUEIO=900"
  } > "$ENVF"
  chown root:root "$ENVF"; chmod 600 "$ENVF"
  [ -z "$USO_KEY" ] && ok "Nova SECRET_KEY gerada em $ENVF (600, root)" \
    || aviso "SECRET_KEY mantida no settings.py porque é usada em: $USO_KEY"
else ok "$ENVF já existia (mantido)"; fi

etapa "3. Django: middleware, cookies, sessão e auditoria com filtros"
DJ_OK=1
install -o "$U" -g "$U" -m 644 "$SRC/seguranca.py" "$APP/seguranca.py"
install -o "$U" -g "$U" -m 644 "$SRC/views_auditoria.py" "$APP/views_auditoria.py"
install -o "$U" -g "$U" -m 644 "$SRC/auditoria_filtros.html" "$APP/templates/console/auditoria_filtros.html"
install -d -o "$U" -g "$U" -m 700 "$PROJ/.cache_seguranca"
install -d -o "$U" -g www-data -m 750 "$WWW" "$WWW/static"
if grep -q "Sprint 2.5 - endurecimento" "$SETTINGS"; then ok "settings.py já tinha o bloco da Sprint 2.5 (mantido)"
else
  sed -e "s#__NOME__#$NOME#g" -e "s#__IP__#$IP#g" -e "s#__PROJ__#$PROJ#g" -e "s#__WWW__#$WWW#g" "$SRC/settings_bloco.py" >> "$SETTINGS"
  ok "Bloco de segurança acrescentado ao fim do settings.py"
fi
python3 - "$APP/urls.py" <<'EOF'
import sys
p = sys.argv[1]; s = open(p).read()
if "views_auditoria" in s:
    print("  urls.py já integrado"); sys.exit(0)
if "urlpatterns = [\n" not in s:
    print("  ERRO: urls.py diferente do esperado"); sys.exit(2)
s = s.replace("urlpatterns = [\n", '''# Sprint 2.5 - auditoria com filtros/paginação (tem prioridade sobre a rota antiga)
from django.contrib.auth.decorators import login_required as _lr25
from . import views_auditoria
urlpatterns = [
    path("auditoria/", _lr25(views_auditoria.pagina_auditoria), name="auditoria_filtros"),
''', 1)
open(p, "w").write(s); print("  urls.py integrado")
EOF
[ $? -eq 0 ] || DJ_OK=0
if [ $DJ_OK -eq 1 ] && (cd "$PROJ" && sudo -u "$U" env CONSOLE_HTTPS=1 "$PY" manage.py check >/tmp/seg-check.txt 2>&1); then
  ok "python manage.py check (modo HTTPS)"
  N_DEPLOY=$(cd "$PROJ" && sudo -u "$U" env CONSOLE_HTTPS=1 "$PY" manage.py check --deploy 2>&1 | grep -c "security.W")
  aviso "check --deploy: $N_DEPLOY aviso(s) restante(s) (HSTS fica desligado de propósito com certificado próprio)"
  (cd "$PROJ" && sudo -u "$U" env CONSOLE_HTTPS=1 "$PY" -c "
import os, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE', '$PKG.settings'); django.setup()
from django.apps import apps
from console.views_auditoria import _modelo, _mapa
from django.urls import resolve
mod = _modelo(); mp = _mapa(mod)
rota = resolve('/auditoria/').func
rota = getattr(rota, '__wrapped__', rota)
assert rota.__module__.endswith('views_auditoria'), 'a rota /auditoria/ antiga ainda tem prioridade: ' + rota.__module__
print(mod.__name__, {k: (v.name if v else None) for k, v in mp.items()})
" >/tmp/seg-aud.txt 2>&1) && ok "Auditoria: modelo $(cut -c1-160 /tmp/seg-aud.txt)" \
    || falha "Auditoria: não reconheci o modelo ($(tail -1 /tmp/seg-aud.txt)); a página nova pode falhar"
else
  falha "manage.py check: $(tail -3 /tmp/seg-check.txt) -> settings.py e urls.py restaurados"
  cp -a "$BK/settings.py" "$SETTINGS"; cp -a "$BK/urls.py" "$APP/urls.py"; DJ_OK=0
fi
if [ $DJ_OK -eq 1 ]; then
  (cd "$PROJ" && sudo -u "$U" env CONSOLE_HTTPS=1 "$PY" manage.py collectstatic --noinput >/tmp/seg-static.txt 2>&1) \
    && ok "collectstatic -> $WWW/static" || aviso "collectstatic: $(tail -1 /tmp/seg-static.txt)"
  chmod -R g+rX "$WWW/static" 2>/dev/null
fi
[ $DJ_OK -eq 1 ] || { aviso "Sem as alterações do Django o resto não faz sentido: parando aqui."; resumo; exit 1; }

etapa "4. gunicorn como serviço systemd (console-n2)"
if [ -n "$VENV" ]; then
  if [ ! -x "$VENV/bin/gunicorn" ]; then sudo -u "$U" "$VENV/bin/pip" install -q gunicorn >/tmp/seg-pip.txt 2>&1; fi
  GUNI="$VENV/bin/gunicorn"
else
  command -v gunicorn >/dev/null || DEBIAN_FRONTEND=noninteractive apt-get install -y -qq gunicorn >/tmp/seg-pip.txt 2>&1
  GUNI=$(command -v gunicorn)
fi
if [ -x "$GUNI" ]; then ok "gunicorn: $GUNI ($("$GUNI" --version 2>&1 | head -1))"
else falha "gunicorn não instalado (sem internet? veja /tmp/seg-pip.txt)"; resumo; exit 1; fi
NNP="NoNewPrivileges=true"
if grep -rqs --include=*.py -E "['\"]sudo['\"]|sudo " "$APP"; then
  NNP="# NoNewPrivileges desligado: o código do console chama sudo"; aviso "O código do console usa sudo; NoNewPrivileges não foi aplicado"
fi
cat > "$UNIT" <<EOF
# Sprint 2.5 - Console N2 (Django) servido pelo gunicorn. Só escuta em 127.0.0.1; o acesso é pelo Apache HTTPS.
[Unit]
Description=Console N2 (Django + gunicorn)
After=network.target console-agent.service

[Service]
Type=simple
User=$U
Group=$U
WorkingDirectory=$PROJ
EnvironmentFile=$ENVF
Environment=HOME=$HOME_U
ExecStart=$GUNI --workers 3 --bind 127.0.0.1:$PORTA --timeout 120 --access-logfile - --error-logfile - --forwarded-allow-ips 127.0.0.1 $PKG.wsgi:application
Restart=on-failure
RestartSec=3
$NNP
ProtectSystem=full

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload; systemctl enable -q console-n2; systemctl restart console-n2; sleep 3
if [ "$(systemctl is-active console-n2)" = active ]; then
  C=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -H "Host: $NOME" -H "X-Forwarded-Proto: https" http://127.0.0.1:$PORTA/login/)
  [[ "$C" =~ ^(200|302)$ ]] && ok "console-n2 ativo como $U em 127.0.0.1:$PORTA (/login/ -> $C)" \
    || falha "console-n2 ativo, mas /login/ respondeu $C (journalctl -u console-n2 -n 30)"
else
  falha "console-n2 não subiu: $(journalctl -u console-n2 -n 3 --no-pager | tail -1)"; resumo; exit 1
fi

etapa "5. Certificado (CA própria do laboratório + certificado do console)"
if [ ! -f "$CRT" ] || [ ! -f "$KEY" ]; then
  T=$(mktemp -d)
  openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -keyout "$CA_KEY" -out "$CA_CRT" \
    -subj "/C=BR/O=Console N2 Laboratorio/CN=Console N2 CA do laboratorio" \
    -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" 2>/dev/null
  openssl req -newkey rsa:2048 -nodes -keyout "$KEY" -out "$T/req.csr" -subj "/C=BR/O=Console N2/CN=$NOME" 2>/dev/null
  printf 'basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:%s,IP:%s\n' "$NOME" "$IP" > "$T/ext.cnf"
  openssl x509 -req -in "$T/req.csr" -CA "$CA_CRT" -CAkey "$CA_KEY" -CAcreateserial -days 825 -sha256 \
    -extfile "$T/ext.cnf" -out "$CRT" 2>/dev/null
  rm -rf "$T"; chmod 600 "$KEY" "$CA_KEY"; chmod 644 "$CRT" "$CA_CRT"
fi
if openssl verify -CAfile "$CA_CRT" "$CRT" >/dev/null 2>&1; then
  ok "Certificado: $(openssl x509 -in "$CRT" -noout -subject -enddate | tr '\n' ' ')"
  install -o root -g www-data -m 644 "$CA_CRT" "$WWW/certificado.crt"
else falha "Certificado inválido (openssl verify)"; resumo; exit 1; fi

etapa "6. DNS: $NOME no BIND"
if dig +short @127.0.0.1 "$NOME" A | grep -qx "$IP"; then ok "dig $NOME -> $IP (registro já existia)"
else
  R=$(python3 - "$IP" <<'EOF'
import sys
sys.path.insert(0, "/opt/console-agent")
import redes
print(redes.tratar("/dns", {"op": "criar", "nome": "console", "tipo": "A", "valor": sys.argv[1], "ttl": 3600}))
EOF
)
  sleep 1
  dig +short @127.0.0.1 "$NOME" A | grep -qx "$IP" && ok "Registro console A $IP criado pelo agente (versionado)" \
    || falha "Não consegui criar o registro DNS: $R (crie pelo painel DNS: console A $IP)"
fi

etapa "7. Apache: proxy reverso HTTPS + redirect do HTTP"
cat > "$SITE" <<EOF
# Sprint 2.5 - Console N2 por HTTPS (Apache -> gunicorn 127.0.0.1:$PORTA).
# O site existente (000-default) continua sendo o padrão da porta 80.

<VirtualHost *:80>
    ServerName $NOME
    # Certificado da CA do laboratório para importar no navegador do Ubuntu
    Alias /certificado.crt $WWW/certificado.crt
    <Directory $WWW>
        Require all granted
        Options -Indexes
    </Directory>
    RedirectMatch permanent "^/(?!certificado\.crt\$)(.*)\$" "https://$NOME/\$1"
    ErrorLog \${APACHE_LOG_DIR}/console-n2-error.log
    CustomLog \${APACHE_LOG_DIR}/console-n2-access.log combined
</VirtualHost>

<VirtualHost *:443>
    ServerName $NOME
    ServerAlias $IP
    SSLEngine on
    SSLCertificateFile $CRT
    SSLCertificateKeyFile $KEY
    SSLProtocol -all +TLSv1.2 +TLSv1.3
    SSLHonorCipherOrder off
    # HSTS fica desligado: com certificado próprio ele impediria aceitar o aviso do navegador

    # Limite de upload (FTP pelo painel): 50 MB
    LimitRequestBody 52428800

    Alias /static/ $WWW/static/
    <Directory $WWW/static>
        Require all granted
        Options -Indexes
    </Directory>

    ProxyRequests Off
    ProxyPreserveHost On
    ProxyTimeout 120
    RequestHeader set X-Forwarded-Proto "https"
    ProxyPass /static/ !
    ProxyPass / http://127.0.0.1:$PORTA/
    ProxyPassReverse / http://127.0.0.1:$PORTA/

    ErrorLog \${APACHE_LOG_DIR}/console-n2-ssl-error.log
    CustomLog \${APACHE_LOG_DIR}/console-n2-ssl-access.log combined
</VirtualHost>
EOF
a2enmod -q ssl proxy proxy_http headers >/dev/null 2>&1
a2ensite -q console-n2 >/dev/null 2>&1
if apache2ctl configtest >/tmp/seg-apache.txt 2>&1; then
  systemctl reload apache2 || systemctl restart apache2; sleep 2
  if [ "$(systemctl is-active apache2)" = active ] && ss -lntH | awk '{print $4}' | grep -q ':443$'; then
    ok "Apache ativo com o site console-n2 (443 aberto; módulos ssl, proxy, proxy_http, headers)"
  else falha "Apache não ficou ativo/ouvindo 443 -> restaurando /etc/apache2"
    a2dissite -q console-n2; rm -rf /etc/apache2; cp -a "$BK/apache2" /etc/apache2; systemctl restart apache2; fi
else
  falha "apache2ctl configtest: $(grep -v '^$' /tmp/seg-apache.txt | tail -1) -> site desativado"
  a2dissite -q console-n2 >/dev/null 2>&1; systemctl reload apache2
fi
if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  ufw allow from 192.168.100.0/24 to any port 443 proto tcp >/dev/null && ok "ufw: 443/tcp liberado só para 192.168.100.0/24"
fi

etapa "8. Agente: recuperação armada ao parar o apache2 (seção 6)"
if [ -f /opt/console-agent/agent.py ]; then
python3 - <<'EOF'
p = "/opt/console-agent/agent.py"
s = open(p).read()
if "Sprint 2.5" in s:
    print("agent.py já tinha a recuperação do Apache"); raise SystemExit
if "def tratar_service" not in s:
    print("ERRO: agent.py sem tratar_service"); raise SystemExit(2)
linhas = s.split("\n")
idx = next((i for i, l in enumerate(linhas) if l.startswith("if __name__")), None)
if idx is None:
    print("ERRO: não achei o if __name__"); raise SystemExit(2)
bloco = '''
# ---- Sprint 2.5: o Apache hospeda o console (HTTPS). Parar o apache2 pelo painel
# arma antes um timer do systemd que o religa em 90 s (recuperação local verificável).
_tratar_service_original = tratar_service
def tratar_service(p):
    if str(p.get("servico", "")).strip() == "apache2" and str(p.get("acao", "")).strip() == "stop":
        unidade = "console-n2-religa-apache-" + time.strftime("%Y%m%d%H%M%S")
        rc, out = run(["systemd-run", "--unit", unidade, "--on-active=90", "--timer-property=AccuracySec=1s",
                       "/usr/bin/systemctl", "start", "apache2"])
        if rc != 0:
            return 409, {"sucesso": False, "erro": "Recuperação do Apache não pôde ser armada; parada recusada. " + out[:200]}
        code, d = _tratar_service_original(p)
        d["recuperacao"] = f"Apache hospeda o console: ele será religado automaticamente em 90 s ({unidade}.timer)."
        return code, d
    return _tratar_service_original(p)
# ---- fim Sprint 2.5 ----
'''
linhas.insert(idx, bloco)
open(p, "w").write("\n".join(linhas))
print("agent.py integrado")
EOF
  RC=$?
  if [ $RC -eq 0 ] && python3 -m py_compile /opt/console-agent/agent.py; then
    systemctl restart console-agent; sleep 1
    [ "$(systemctl is-active console-agent)" = active ] && ok "console-agent: parar apache2 arma religamento em 90 s" \
      || { falha "console-agent não subiu; agent.py restaurado"; cp -a "$BK/agent.py" /opt/console-agent/agent.py; systemctl restart console-agent; }
  else falha "Integração no agent.py; restaurado"; cp -a "$BK/agent.py" /opt/console-agent/agent.py; systemctl restart console-agent; fi
else aviso "/opt/console-agent/agent.py não existe (etapa pulada)"; fi

etapa "9. Itens da base cobrados pelo PDF (somente conferência, nada é alterado)"
CODIGO=$(find "$APP" /opt/console-agent -name '*.py' -not -path '*/migrations/*' 2>/dev/null)
if grep -lE "sha256|hashlib" $CODIGO 2>/dev/null | xargs -r grep -liE "ftp" >/dev/null; then
  ok "FTP: o código calcula hash (sha256/hashlib) junto do módulo FTP (5.1)"
else falha "FTP: não achei comparação de hash no módulo FTP (5.1 pede comparar o hash do arquivo recebido com o original)"; fi
if grep -qE "postqueue|mailq" $CODIGO 2>/dev/null; then ok "Postfix: o console consulta a fila (postqueue/mailq) (5.2)"
else falha "Postfix: não achei resumo da fila no console (5.2). Fila agora: $(postqueue -p 2>/dev/null | tail -1)"; fi
SSHD=$(sshd -T 2>/dev/null)
PUB=$(awk '$1=="pubkeyauthentication"{print $2}' <<<"$SSHD"); ALLOW=$(awk '$1=="allowusers"{$1="";print}' <<<"$SSHD" | xargs)
MAXA=$(awk '$1=="maxauthtries"{print $2}' <<<"$SSHD"); PASS=$(awk '$1=="passwordauthentication"{print $2}' <<<"$SSHD")
[ "$PUB" = yes ] && ok "sshd: PubkeyAuthentication yes | AllowUsers: ${ALLOW:-(todos)} | MaxAuthTries $MAXA | PasswordAuthentication $PASS (sshd_config não foi alterado)" \
  || falha "sshd: PubkeyAuthentication=$PUB"
ADM_H=$(getent passwd administrador | cut -d: -f6)
if [ -n "$ADM_H" ] && [ -s "$ADM_H/.ssh/authorized_keys" ]; then ok "administrador tem $(grep -c '^ssh-\|^ecdsa-' "$ADM_H/.ssh/authorized_keys") chave(s) em authorized_keys"
else falha "administrador sem ~/.ssh/authorized_keys (o teste por chave do painel não funciona)"; fi
SSH_OK=""
for alvo in "$IP" 127.0.0.1 localhost; do
  if sudo -u "$U" ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes "administrador@$alvo" true 2>/dev/null; then SSH_OK=$alvo; break; fi
done
[ -n "$SSH_OK" ] && ok "SSH por chave: $U -> administrador@$SSH_OK funciona com host conhecido (known_hosts)" \
  || falha "SSH por chave: $U não entra em administrador@$IP sem senha/sem aviso de host. Confira a chave do console e o known_hosts de $U"
if grep -qE "paramiko|\"ssh\"|'ssh'" $CODIGO 2>/dev/null; then
  grep -lE "AutoAddPolicy|StrictHostKeyChecking=no" $CODIGO 2>/dev/null | head -1 | grep -q . \
    && falha "O código aceita host SSH desconhecido (AutoAddPolicy/StrictHostKeyChecking=no); 7.1 pede verificar a identidade do servidor" \
    || ok "O código SSH do console não desliga a verificação de host"
fi
sudo -l -U "$U" 2>/dev/null | grep -q "(ALL.*) NOPASSWD: ALL" && aviso "$U tem sudo NOPASSWD: ALL; o serviço do console usa NoNewPrivileges, mas registre isso na documentação"

etapa "10. Verificações finais"
R="--resolve $NOME:443:127.0.0.1 --resolve $NOME:80:127.0.0.1 --cacert $CA_CRT -s --max-time 10"
C=$(curl $R -o /dev/null -w '%{http_code}' https://$NOME/login/)
[[ "$C" =~ ^(200|302)$ ]] && ok "https://$NOME/login/ -> $C com certificado verificado pela CA" || falha "https://$NOME/login/ -> $C"
C=$(curl -s --max-time 10 --cacert "$CA_CRT" -o /dev/null -w '%{http_code}' https://$IP/login/)
[[ "$C" =~ ^(200|302)$ ]] && ok "https://$IP/login/ -> $C (SAN com o IP)" || falha "https://$IP/login/ -> $C"
L=$(curl $R -o /dev/null -w '%{http_code} %{redirect_url}' http://$NOME/painel?x=1)
[[ "$L" == 301\ https://$NOME/* ]] && ok "http://$NOME redireciona: $L" || falha "Redirect do HTTP: $L"
C=$(curl $R -o /dev/null -w '%{http_code}' http://$NOME/certificado.crt)
[ "$C" = 200 ] && ok "Certificado da CA disponível em http://$NOME/certificado.crt" || falha "certificado.crt -> $C"
C=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 -H "Host: site.empresa.test" http://127.0.0.1/)
[ "$C" = "$HTTP_SITE_ANTES" ] && ok "Site da porta 80 preservado (HTTP $C, igual ao de antes)" || falha "Site da porta 80 mudou: antes $HTTP_SITE_ANTES, agora $C"
J=$(mktemp); H=$(curl $R -c "$J" -b "$J" -D - https://$NOME/login/)
grep -i '^set-cookie: csrftoken' <<<"$H" | grep -qi 'secure' && grep -i '^set-cookie: csrftoken' <<<"$H" | grep -qi 'samesite=lax' \
  && ok "Cookie CSRF com Secure e SameSite=Lax" || aviso "Não vi o cookie csrftoken na página de login para conferir as flags"
(cd "$PROJ" && sudo -u "$U" env CONSOLE_HTTPS=1 "$PY" manage.py shell -c "
from django.conf import settings as s
print(f'SESSION_COOKIE_SECURE={s.SESSION_COOKIE_SECURE} HTTPONLY={s.SESSION_COOKIE_HTTPONLY} SAMESITE={s.SESSION_COOKIE_SAMESITE} CSRF_SECURE={s.CSRF_COOKIE_SECURE} DEBUG={s.DEBUG} inatividade={s.CONSOLE_SESSAO_INATIVIDADE}s absoluta={s.CONSOLE_SESSAO_ABSOLUTA}s')
" >/tmp/seg-set.txt 2>&1) && ok "Configuração efetiva: $(tail -1 /tmp/seg-set.txt)" || falha "Leitura das configurações: $(tail -1 /tmp/seg-set.txt)"
HTML=$(curl $R -c "$J" -b "$J" https://$NOME/login/)
TOK=$(grep -o 'name="csrfmiddlewaretoken" value="[^"]*"' <<<"$HTML" | head -1 | sed 's/.*value="//;s/"$//')
UF=$(grep -oiE 'name="(username|usuario|user|login|email)"' <<<"$HTML" | head -1 | cut -d'"' -f2)
PF=$(grep -oiE 'name="(password|senha)"' <<<"$HTML" | head -1 | cut -d'"' -f2)
if [ -n "$TOK" ] && [ -n "$UF" ] && [ -n "$PF" ]; then
  CODS=""
  for i in 1 2 3 4 5 6; do
    CODS+="$(curl $R -c "$J" -b "$J" -o /dev/null -w '%{http_code}' -e "https://$NOME/login/" \
      --data-urlencode "csrfmiddlewaretoken=$TOK" --data-urlencode "$UF=teste.bloqueio" --data-urlencode "$PF=errada$i" https://$NOME/login/) "
  done
  [[ "$CODS" == *429* ]] && ok "Limite de login: 6 tentativas erradas de 'teste.bloqueio' -> $CODS(429 = bloqueado por 15 min)" \
    || falha "Limite de login não bloqueou: $CODS"
else aviso "Não achei o formulário de login (/login/) para testar o bloqueio; teste à mão errando a senha 6 vezes"; fi
C=$(curl $R -o /dev/null -w '%{http_code} %{redirect_url}' https://$NOME/auditoria/)
[[ "$C" == 302* ]] && ok "/auditoria/ sem login -> $C" || aviso "/auditoria/ sem login -> $C"
rm -f "$J"
if pgrep -f "manage.py runserver" >/dev/null; then
  aviso "O runserver antigo ainda roda na 8080 (HTTP sem TLS). Ele virou só contingência: feche-o (Ctrl+C) antes da apresentação"
fi

resumo
echo
echo "Abra no Ubuntu: https://$NOME/  (ou https://$IP/)"
echo "Para tirar o aviso de certificado no Firefox do Ubuntu: baixe http://$NOME/certificado.crt e importe em"
echo "  Configurações > Privacidade e Segurança > Certificados > Ver certificados > Autoridades > Importar"
echo "  (marque 'Confiar nesta CA para identificar sites'). Sem importar, basta aceitar o aviso uma vez."
echo "Logs: journalctl -u console-n2 -f   |   /var/log/apache2/console-n2-ssl-*.log"
