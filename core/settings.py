
"""
Django settings for core project.
"""

from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parent.parent

# =====================================================
# CARREGAR VARIÁVEIS DO ARQUIVO .env
# =====================================================

ENV_FILE = BASE_DIR / '.env'

if ENV_FILE.exists():
    with open(ENV_FILE, encoding='utf-8') as arquivo:
        for linha in arquivo:
            linha = linha.strip()

            if not linha or linha.startswith('#') or '=' not in linha:
                continue

            chave, valor = linha.split('=', 1)
            chave = chave.strip()
            valor = valor.strip().strip('"').strip("'")

            os.environ.setdefault(chave, valor)

# =====================================================
# SEGURANÇA
# =====================================================

SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY')

if not SECRET_KEY:
    raise RuntimeError(
        'DJANGO_SECRET_KEY não foi configurada no arquivo .env'
    )

DEBUG = True

ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get(
        'DJANGO_ALLOWED_HOSTS',
        '192.168.100.10,localhost,127.0.0.1'
    ).split(',')
    if host.strip()
]

# =====================================================
# APLICAÇÕES
# =====================================================

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'console',
]

# =====================================================
# MIDDLEWARE
# =====================================================

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'core.urls'

# =====================================================
# TEMPLATES
# =====================================================

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'

# =====================================================
# BANCO DE DADOS
# =====================================================

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

# =====================================================
# VALIDAÇÃO DE SENHAS
# =====================================================

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': (
            'django.contrib.auth.password_validation.'
            'UserAttributeSimilarityValidator'
        ),
    },
    {
        'NAME': (
            'django.contrib.auth.password_validation.'
            'MinimumLengthValidator'
        ),
    },
    {
        'NAME': (
            'django.contrib.auth.password_validation.'
            'CommonPasswordValidator'
        ),
    },
    {
        'NAME': (
            'django.contrib.auth.password_validation.'
            'NumericPasswordValidator'
        ),
    },
]

# =====================================================
# IDIOMA E FUSO HORÁRIO
# =====================================================

LANGUAGE_CODE = 'pt-br'

TIME_ZONE = 'America/Sao_Paulo'

USE_I18N = True

USE_TZ = True

# =====================================================
# ARQUIVOS ESTÁTICOS
# =====================================================

STATIC_URL = 'static/'

# =====================================================
# AUTENTICAÇÃO
# =====================================================

LOGIN_URL = '/login/'

LOGIN_REDIRECT_URL = '/'

LOGOUT_REDIRECT_URL = '/login/'

# =====================================================
# PROTEÇÕES ADICIONAIS
# =====================================================

X_FRAME_OPTIONS = 'DENY'

SECURE_CONTENT_TYPE_NOSNIFF = True

SESSION_COOKIE_HTTPONLY = True

SESSION_COOKIE_SAMESITE = 'Lax'

CSRF_COOKIE_SAMESITE = 'Lax'

# O laboratório utiliza HTTP. Não ativar cookies Secure
# até configurar HTTPS, pois isso impediria o login via HTTP.

SESSION_COOKIE_SECURE = False

CSRF_COOKIE_SECURE = False

# =====================================================
# PADRÃO DOS MODELOS
# =====================================================

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

STATIC_ROOT = BASE_DIR / 'staticfiles'

# Segurança de Sessão (Sprint 1 - N2)
SESSION_COOKIE_AGE = 1800
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = 'Lax'

# ==== Sprint 2.5 - endurecimento (instalar_seguranca.sh) - NÃO EDITAR ESTE BLOCO À MÃO ====
# Valores sensíveis vêm de /etc/console-n2/console-n2.env (fora do Git), carregado pelo systemd.
# Sem CONSOLE_HTTPS=1 (ex.: runserver de desenvolvimento) os cookies não exigem HTTPS.
import os as _os25
SECRET_KEY = _os25.environ.get("DJANGO_SECRET_KEY") or SECRET_KEY
_CONSOLE_HTTPS = _os25.environ.get("CONSOLE_HTTPS") == "1"

ALLOWED_HOSTS = list(globals().get("ALLOWED_HOSTS") or [])
if "*" not in ALLOWED_HOSTS:
    for _h in ("console.empresa.test", "192.168.100.10", "127.0.0.1", "localhost"):
        if _h not in ALLOWED_HOSTS:
            ALLOWED_HOSTS.append(_h)

MIDDLEWARE = list(MIDDLEWARE)
if "django.middleware.security.SecurityMiddleware" not in MIDDLEWARE:
    MIDDLEWARE.insert(0, "django.middleware.security.SecurityMiddleware")
if "console.seguranca.SegurancaMiddleware" not in MIDDLEWARE:
    MIDDLEWARE.append("console.seguranca.SegurancaMiddleware")

CACHES = dict(globals().get("CACHES") or {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
CACHES["seguranca"] = {"BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
                       "LOCATION": "/home/aleks/console-n2/.cache_seguranca", "TIMEOUT": 3600}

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
    STATIC_ROOT = "/var/www/console-n2/static"
STATIC_URL = globals().get("STATIC_URL") or "/static/"

if _CONSOLE_HTTPS:
    DEBUG = False                                   # erros sem detalhes internos
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = False                     # o redirect é feito pelo Apache
    CSRF_TRUSTED_ORIGINS = list(globals().get("CSRF_TRUSTED_ORIGINS") or [])
    for _o in ("https://console.empresa.test", "https://192.168.100.10"):
        if _o not in CSRF_TRUSTED_ORIGINS:
            CSRF_TRUSTED_ORIGINS.append(_o)
# ==== fim Sprint 2.5 ====

# N2 static: Apache serve /var/www/console-n2/static (o STATIC_ROOT = BASE_DIR / 'staticfiles' acima fazia o collectstatic gravar no lugar errado)
STATIC_ROOT = "/var/www/console-n2/static"

# ==== P-03: variáveis locais do .env (fora do Git) ====
# No gunicorn elas já chegam pelo EnvironmentFile do systemd (que tem prioridade);
# no runserver são lidas do .env na raiz do projeto.
def _carregar_env_local():
    import os as _o
    from pathlib import Path as _P
    try:
        linhas = (_P(__file__).resolve().parent.parent / ".env").read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for _l in linhas:
        _l = _l.strip()
        if not _l or _l.startswith("#") or "=" not in _l:
            continue
        _k, _v = _l.split("=", 1)
        _v = _v.strip()
        if len(_v) >= 2 and _v[0] == _v[-1] and _v[0] in "\"'":
            _v = _v[1:-1]
        _o.environ.setdefault(_k.strip(), _v)


_carregar_env_local()
# ==== fim P-03 ====
