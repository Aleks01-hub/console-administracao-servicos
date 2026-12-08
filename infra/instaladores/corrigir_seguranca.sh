#!/bin/bash
# Correções de segurança do Console N2 antes de publicar no GitHub (pendências P-03, P-04 e P-06).
#   P-03  Credencial FTP (e IMAP, se houver) fixa no views.py  -> variáveis em /etc/console-n2/console-n2.env
#         (gunicorn) e em ~/console-n2/.env (runserver), ambos fora do Git
#   P-04  Usuário OPERADOR (maiúsculo) é superusuário sem grupo -> usuário comum no grupo OPERADOR
#   P-06  View de hostname chama "sudo hostnamectl"            -> rota /hostname no console-agent (ADR-001)
#         + NoNewPrivileges no console-n2.service (a aplicação web deixa de conseguir usar sudo)
# Uso no Debian:
#   sudo bash corrigir_seguranca.sh --diagnostico   (só mostra o que seria alterado; não grava nada)
#   sudo bash corrigir_seguranca.sh                 (aplica)
# Faz backup antes de alterar, desfaz a etapa que falhar e gera um reverter.sh.
[ "$(id -u)" -eq 0 ] || { echo "Rode com: sudo bash $0"; exit 1; }
MODO="${1:-aplicar}"

U="${SUDO_USER:-aleks}"; [ "$U" = root ] && U=aleks
HOME_U=$(getent passwd "$U" | cut -d: -f6)
PROJ="$HOME_U/console-n2"
APP="$PROJ/console"
VIEWS="$APP/views.py"
ENVF=/etc/console-n2/console-n2.env
ENVL="$PROJ/.env"
AG=/opt/console-agent
DROPIN=/etc/systemd/system/console-n2.service.d/sem-sudo.conf
SRC=/root/correcoes-seguranca-arquivos
BK="/root/backup-correcoes-$(date +%Y%m%d-%H%M%S)"
export no_proxy="127.0.0.1,localhost" NO_PROXY="127.0.0.1,localhost"
mkdir -p "$SRC"; chmod 700 "$SRC"
RES=()
ok()    { echo -e "  \e[32m[OK]\e[0m $1";    RES+=("OK     $1"); }
falha() { echo -e "  \e[31m[FALHA]\e[0m $1"; RES+=("FALHA  $1"); }
aviso() { echo -e "  \e[33m[AVISO]\e[0m $1"; RES+=("AVISO  $1"); }
etapa() { echo; echo "=== $1 ==="; }
resumo() {
  echo; echo "================ RESUMO ================"
  printf '%s\n' "${RES[@]}"
  [ "$MODO" = "--diagnostico" ] || echo "Backups e reverter.sh: $BK"
}

# =====================================================================
# Arquivos auxiliares (gravados em $SRC)
# =====================================================================
cat > "$SRC/corrigir_views.py" <<'__FIM_ARQUIVO__'
# Corrige views.py do Console N2 (P-03 e P-06). Uso:
#   python3 corrigir_views.py ftp      VIEWS SAIDA_JSON   -> credenciais fixas viram os.environ
#   python3 corrigir_views.py hostname VIEWS              -> sudo hostnamectl vira chamada ao agente
#   python3 corrigir_views.py diag     VIEWS              -> só mostra o que seria alterado
# Saída: 0 alterou, 3 nada a fazer, 2 não reconheci o código (nada gravado).
import ast
import json
import os
import re
import sys

MARCA_HOST = "# ==== P-06: hostname pelo agente local"
MARCA_FTP = "P-03: credencial fora do código"


def carregar(p):
    with open(p, encoding="utf-8") as f:
        src = f.read()
    return src, ast.parse(src)


def pais(tree):
    m = {}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            m[c] = n
    return m


def funcao_de(no, mp):
    while no in mp:
        no = mp[no]
        if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return no
    return None


def aplicar(src, trocas):
    """trocas: lista de (no, texto). Offsets do ast são em bytes UTF-8 por linha."""
    linhas = src.encode("utf-8").split(b"\n")
    ini = [0]
    for l in linhas:
        ini.append(ini[-1] + len(l) + 1)
    b = src.encode("utf-8")
    pos = []
    for no, txt in trocas:
        a = ini[no.lineno - 1] + no.col_offset
        z = ini[no.end_lineno - 1] + no.end_col_offset
        pos.append((a, z, txt))
    pos.sort(reverse=True)
    for i in range(len(pos) - 1):
        if pos[i][0] < pos[i + 1][1]:
            raise SystemExit("ERRO: trocas sobrepostas")
    for a, z, txt in pos:
        b = b[:a] + txt.encode("utf-8") + b[z:]
    return b.decode("utf-8")


def garantir_import_os(src, tree):
    for n in tree.body:
        if isinstance(n, ast.Import) and any(a.name == "os" and not a.asname for a in n.names):
            return src
    linhas = src.split("\n")
    alvo = 0
    for n in tree.body:
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            alvo = n.lineno - 1
            break
        if isinstance(n, ast.Expr) and isinstance(getattr(n, "value", None), ast.Constant) and isinstance(n.value.value, str):
            alvo = n.end_lineno
            continue
        alvo = n.lineno - 1
        break
    linhas.insert(alvo, "import os")
    return "\n".join(linhas)


def gravar(p, novo):
    compile(novo, p, "exec")  # nunca grava código que não compila
    st = os.stat(p)
    tmp = p + ".tmp-p06"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(novo)
    os.chown(tmp, st.st_uid, st.st_gid)
    os.chmod(tmp, st.st_mode & 0o7777)
    os.replace(tmp, p)


# ------------------------------------------------------------------ P-03
RX_NOME = re.compile(r"(?i)^_?(ftp|imap|smtp|email|mail)?_?(user|usuario|username|login|pass|password|passwd|senha|pwd)(_?(ftp|imap|smtp|teste|test))?$")


def tipo_por_texto(*textos):
    t = " ".join(x.lower() for x in textos if x)
    for k in ("imap", "smtp", "ftp"):
        if k in t:
            return k.upper()
    if "mail" in t:
        return "IMAP"
    return None


def campo_por_nome(nome):
    n = nome.lower()
    if any(k in n for k in ("pass", "senha", "pwd")):
        return "SENHA"
    return "USUARIO"


def achar_credenciais(src, tree):
    mp = pais(tree)
    atribs = {}   # nome -> [Assign com valor str]
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    atribs.setdefault(t.id, []).append(n)
    achados = []  # (no_constante, tipo, campo, valor, origem)
    vistos = set()

    def add(no, tipo, campo, origem):
        if id(no) in vistos or not no.value.strip():
            return
        vistos.add(id(no))
        achados.append((no, tipo, campo, no.value, origem))

    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "login"):
            continue
        rec = ast.get_source_segment(src, n.func.value) or ""
        if rec.split(".")[-1] in ("auth", "django") or (n.args and isinstance(n.args[0], ast.Name) and n.args[0].id == "request"):
            continue
        f = funcao_de(n, mp)
        tipo = tipo_por_texto(rec, f.name if f else "") or tipo_por_texto(src[:2000] if "ftplib" in src else "") or "FTP"
        pares = []
        if len(n.args) >= 1:
            pares.append((n.args[0], "USUARIO"))
        if len(n.args) >= 2:
            pares.append((n.args[1], "SENHA"))
        for kw in n.keywords:
            if kw.arg in ("user", "username", "usuario"):
                pares.append((kw.value, "USUARIO"))
            elif kw.arg in ("passwd", "password", "senha"):
                pares.append((kw.value, "SENHA"))
        for arg, campo in pares:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                add(arg, tipo, campo, f"linha {arg.lineno}: argumento de {rec}.login()")
            elif isinstance(arg, ast.Name):
                for a in atribs.get(arg.id, []):
                    add(a.value, tipo, campo, f"linha {a.lineno}: {arg.id} = '...' (usado em {rec}.login())")
    # rede de segurança: constantes com nome de credencial
    for nome, lst in atribs.items():
        if RX_NOME.match(nome) and (tipo_por_texto(nome) or campo_por_nome(nome) == "SENHA"):
            for a in lst:
                f = funcao_de(a, mp)
                add(a.value, tipo_por_texto(nome, f.name if f else "") or "FTP", campo_por_nome(nome), f"linha {a.lineno}: {nome} = '...'")
    return achados


def cmd_ftp(views, saida):
    src, tree = carregar(views)
    achados = achar_credenciais(src, tree)
    if not achados:
        if MARCA_FTP in src:
            print("  credenciais já estavam fora do código (mantido)")
        else:
            print("  nenhuma credencial fixa reconhecida em views.py")
        return 3
    nomes = {}   # (tipo,campo,valor) -> var
    usados = {}
    trocas = []
    for no, tipo, campo, valor, origem in achados:
        chave = (tipo, campo, valor)
        if chave not in nomes:
            base = f"CONSOLE_{tipo}_{campo}"
            k = usados.get(base, 0) + 1
            usados[base] = k
            nomes[chave] = base if k == 1 else f"{base}_{k}"
        var = nomes[chave]
        trocas.append((no, f'os.environ.get("{var}", "")'))
        print(f"  {origem} -> os.environ[\"{var}\"]")
    novo = aplicar(src, trocas)
    novo = garantir_import_os(novo, ast.parse(novo))
    novo = novo.rstrip("\n") + f"\n\n# {MARCA_FTP}: valores em /etc/console-n2/console-n2.env e no .env do projeto (fora do Git).\n"
    with open(saida, "w") as f:
        os.chmod(saida, 0o600)
        json.dump({v: val for (t, c, val), v in nomes.items()}, f)
    gravar(views, novo)
    return 0


# ------------------------------------------------------------------ P-06
SUBPROC = {"run", "call", "check_call", "check_output", "Popen"}
HELPER = '''

''' + MARCA_HOST + ''' (sem sudo na aplicação web) ====
# A view não chama mais o hostnamectl com sudo: pede ao console-agent (root, 127.0.0.1:9001),
# que valida o nome (RFC 1123) e confere o resultado. Devolve o mesmo tipo que o subprocess
# devolvia, para o restante da view continuar igual.
def _hostname_via_agente(nome, variante="run", texto=True):
    import subprocess as _sp
    from .agent_client import chamar_agente as _chamar
    try:
        code, resp = _chamar("/hostname", {"op": "alterar", "hostname": str(nome)}, timeout=30)
    except Exception as e:  # agente fora do ar: falha controlada, sem traceback
        code, resp = 502, {"sucesso": False, "erro": f"Agente indisponível ({type(e).__name__})."}
    resp = resp if isinstance(resp, dict) else {}
    rc = 0 if (code == 200 and resp.get("sucesso")) else 1
    out = str(resp.get("mensagem", "")) if rc == 0 else ""
    err = "" if rc == 0 else str(resp.get("erro", "Falha no agente."))
    if not texto:
        out, err = out.encode(), err.encode()
    args = ["console-agent", "/hostname", str(nome)]
    if variante == "call":
        return rc
    if variante in ("check_call", "check_output"):
        if rc:
            raise _sp.CalledProcessError(rc, args, out, err)
        return 0 if variante == "check_call" else out
    return _sp.CompletedProcess(args, rc, out, err)
'''


def _str(n):
    return n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else None


def analisar_lista(lst):
    """['sudo', '-n', 'hostnamectl', 'set-hostname', X] -> X (nó) | None ; tem_sudo"""
    el = list(lst.elts)
    tex = [os.path.basename(_str(e)) if _str(e) else None for e in el]
    if not tex or tex[0] != "sudo":
        return None, False
    try:
        i = tex.index("hostnamectl")
        j = tex.index("set-hostname", i)
    except ValueError:
        return None, True
    resto = [e for e in el[j + 1:] if not (_str(e) or "").startswith("-")]
    return (resto[0] if len(resto) == 1 else None), True


def cmd_hostname(views, so_mostrar=False):
    src, tree = carregar(views)
    mp = pais(tree)
    listas = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and isinstance(n.value, (ast.List, ast.Tuple)):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    listas.setdefault(t.id, []).append(n)
    trocas, nao_tratados = [], []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        fn = n.func.attr if isinstance(n.func, ast.Attribute) else (n.func.id if isinstance(n.func, ast.Name) else "")
        if fn in ("system", "popen", "getoutput", "getstatusoutput") or (fn in SUBPROC and n.args and isinstance(n.args[0], (ast.Constant, ast.JoinedStr))):
            seg = ast.get_source_segment(src, n) or ""
            if "sudo" in seg:
                nao_tratados.append(f"linha {n.lineno}: comando em texto/shell com sudo: {seg[:120]}")
            continue
        if fn not in SUBPROC or not n.args:
            continue
        a0, lst_assign = n.args[0], None
        if isinstance(a0, ast.Name):
            f = funcao_de(n, mp)
            cands = [a for a in listas.get(a0.id, []) if funcao_de(a, mp) is f and a.lineno <= n.lineno]
            if not cands:
                continue
            lst_assign = cands[-1]
            lst = lst_assign.value
        elif isinstance(a0, (ast.List, ast.Tuple)):
            lst = a0
        else:
            continue
        alvo, tem_sudo = analisar_lista(lst)
        if not tem_sudo:
            continue
        if alvo is None or fn == "Popen":
            nao_tratados.append(f"linha {n.lineno}: {ast.get_source_segment(src, n)[:120]}")
            continue
        kws = {k.arg: k.value for k in n.keywords}
        texto = any(isinstance(kws.get(k), ast.Constant) and kws[k].value is True for k in ("text", "universal_newlines")) or "encoding" in kws
        arg = ast.get_source_segment(src, alvo)
        trocas.append((n, f'_hostname_via_agente({arg}, "{fn}", texto={texto})'))
        if lst_assign is not None:
            trocas.append((lst_assign.value, f'["console-agent", "/hostname", {arg}]'))
        print(f"  linha {n.lineno}: {fn}([... 'sudo', 'hostnamectl', 'set-hostname', {arg}]) -> _hostname_via_agente({arg})")
    for t in nao_tratados:
        print(f"  NÃO TRATADO {t}")
    if so_mostrar:
        return 0
    if nao_tratados:
        return 2
    if not trocas:
        print("  views.py já não chama sudo hostnamectl" + (" (helper do agente presente)" if MARCA_HOST in src else ""))
        return 3
    novo = aplicar(src, trocas)
    if MARCA_HOST not in novo:
        novo = novo.rstrip("\n") + "\n" + HELPER
    gravar(views, novo)
    return 0


if __name__ == "__main__":
    modo, views = sys.argv[1], sys.argv[2]
    if modo == "ftp":
        sys.exit(cmd_ftp(views, sys.argv[3]))
    if modo == "hostname":
        sys.exit(cmd_hostname(views))
    if modo == "diag":
        src, tree = carregar(views)
        print("  Credenciais fixas reconhecidas:")
        for no, tipo, campo, valor, origem in achar_credenciais(src, tree):
            print(f"    {origem} -> CONSOLE_{tipo}_{campo} (valor com {len(valor)} caracteres, não exibido)")
        print("  Chamadas com sudo:")
        cmd_hostname(views, so_mostrar=True)
        sys.exit(0)
    sys.exit(2)
__FIM_ARQUIVO__
cat > "$SRC/corrigir_usuarios.py" <<'__FIM_ARQUIVO__'
# P-04 - Rebaixa o usuário OPERADOR (superusuário sem grupo) a operador comum.
# Executado com o Python do console:  python corrigir_usuarios.py PKG ARQ_ANTES_JSON [reverter]
import json
import os
import sys

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", sys.argv[1] + ".settings")
import django  # noqa: E402
django.setup()
from django.contrib.auth import get_user_model  # noqa: E402
from django.contrib.auth.models import Group  # noqa: E402
from django.contrib.sessions.models import Session  # noqa: E402
from console.models import _perfil_user  # noqa: E402

U = get_user_model()
arq = sys.argv[2]


def estado(u):
    return {"is_superuser": u.is_superuser, "is_staff": u.is_staff, "is_active": u.is_active,
            "grupos": sorted(u.groups.values_list("name", flat=True))}


def encerrar_sessoes(u):
    n = 0
    for s in Session.objects.all():
        try:
            if str(s.get_decoded().get("_auth_user_id")) == str(u.pk):
                s.delete(); n += 1
        except Exception:
            pass
    return n


def tabela():
    print("  usuário        super  staff  ativo  grupos                perfil")
    for u in U.objects.order_by("username"):
        g = ",".join(u.groups.values_list("name", flat=True)) or "-"
        print(f"  {u.username:<14} {str(u.is_superuser):<6} {str(u.is_staff):<6} {str(u.is_active):<6} {g:<21} {_perfil_user(u)}")


if len(sys.argv) > 3 and sys.argv[3] == "reverter":
    antes = json.load(open(arq))
    for nome, e in antes.items():
        u = U.objects.filter(username=nome).first()
        if not u:
            continue
        u.is_superuser, u.is_staff, u.is_active = e["is_superuser"], e["is_staff"], e["is_active"]
        u.save()
        u.groups.set(Group.objects.filter(name__in=e["grupos"]))
        print(f"  {nome}: estado anterior restaurado")
    sys.exit(0)

# grupo de operadores: o mesmo do usuário 'operador' (minúsculo), senão o grupo chamado OPERADOR
op_min = U.objects.filter(username="operador").first()
g_oper = None
if op_min:
    for g in op_min.groups.all():
        if g.name.upper() == "OPERADOR":
            g_oper = g
g_oper = g_oper or Group.objects.filter(name__iexact="OPERADOR").first()
if g_oper is None:
    print("  ERRO: não existe grupo OPERADOR no banco; nada alterado"); sys.exit(2)

# alvos: o 'OPERADOR' maiúsculo e qualquer membro dos grupos OPERADOR/LEITOR que seja superusuário
alvos = list(U.objects.filter(username="OPERADOR"))
for u in U.objects.filter(is_superuser=True, groups__name__iregex=r"^(operador|leitor)$").distinct():
    if u not in alvos:
        alvos.append(u)
antes = {u.username: estado(u) for u in alvos}
json.dump(antes, open(arq, "w"), indent=1)

if not alvos:
    print("  Nenhum usuário a rebaixar (OPERADOR não existe ou já é comum)")
falhou = False
for u in alvos:
    era = estado(u)
    g_destino = g_oper
    if u.username != "OPERADOR" and any(x.upper() == "LEITOR" for x in era["grupos"]) and not any(x.upper() == "OPERADOR" for x in era["grupos"]):
        g_destino = Group.objects.filter(name__iexact="LEITOR").first()
    u.is_superuser = False
    u.is_staff = False
    u.save()
    u.groups.set([g_destino])
    n = encerrar_sessoes(u)
    perfil = _perfil_user(U.objects.get(pk=u.pk))
    esperado = g_destino.name.upper()
    if perfil != esperado:
        print(f"  ERRO: {u.username} ficou com perfil {perfil} (esperado {esperado}); revertendo este usuário")
        u.is_superuser, u.is_staff = era["is_superuser"], era["is_staff"]; u.save()
        u.groups.set(Group.objects.filter(name__in=era["grupos"]))
        falhou = True
        continue
    print(f"  {u.username}: superusuário={era['is_superuser']} staff={era['is_staff']} grupos={era['grupos'] or '-'}"
          f" -> comum, grupo {g_destino.name}, perfil {perfil} ({n} sessão(ões) encerrada(s))")

supers = list(U.objects.filter(is_superuser=True).values_list("username", flat=True))
print(f"  Superusuários restantes: {', '.join(supers) or 'nenhum'}")
tabela()
sys.exit(1 if falhou else 0)
__FIM_ARQUIVO__
cat > "$SRC/hostname_agente.py" <<'__FIM_ARQUIVO__'
# /opt/console-agent/hostname_agente.py
# P-06 - Alteração do hostname feita pelo agente (root), e não pela aplicação web com sudo.
# Rota POST /hostname:
#   {"op": "ler"}                              -> hostname atual
#   {"op": "alterar", "hostname": "novo-nome"} -> valida (RFC 1123), aplica com hostnamectl,
#                                                 confere /etc/hostname e ajusta a linha 127.0.1.1 do /etc/hosts
import os
import re
import shutil
import subprocess

RX = re.compile(r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")
HOSTS = "/etc/hosts"


def _run(args):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=20,
                           env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"})
        return p.returncode, (p.stdout + p.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except FileNotFoundError:
        return 127, "hostnamectl não encontrado"


def atual():
    try:
        with open("/etc/hostname") as f:
            return f.read().strip()
    except OSError:
        return os.uname().nodename


def _ajustar_hosts(nome):
    """Mantém 127.0.1.1 apontando para o nome novo (evita 'sudo: unable to resolve host')."""
    with open(HOSTS) as f:
        linhas = f.readlines()
    nova = f"127.0.1.1\t{nome}\n"
    achou = False
    for i, l in enumerate(linhas):
        if re.match(r"^\s*127\.0\.1\.1\s", l):
            linhas[i] = nova
            achou = True
            break
    if not achou:
        linhas.insert(1 if linhas else 0, nova)
    shutil.copy2(HOSTS, HOSTS + ".console-n2.bak")
    tmp = HOSTS + ".tmp-console"
    with open(tmp, "w") as f:
        f.writelines(linhas)
    st = os.stat(HOSTS)
    os.chown(tmp, st.st_uid, st.st_gid)
    os.chmod(tmp, st.st_mode & 0o7777)
    os.replace(tmp, HOSTS)


def tratar(p):
    op = str(p.get("op", "ler")).strip().lower()
    if op == "ler":
        return 200, {"sucesso": True, "hostname": atual()}
    if op != "alterar":
        return 400, {"sucesso": False, "erro": "Operação não permitida."}
    nome = str(p.get("hostname", "")).strip().lower()
    if not RX.match(nome):
        return 400, {"sucesso": False, "erro": "Hostname inválido: use letras minúsculas, números e hífen "
                                               "(até 63 por parte, sem começar/terminar com hífen)."}
    anterior = atual()
    if nome == anterior:
        return 200, {"sucesso": True, "hostname": nome, "anterior": anterior,
                     "mensagem": f"O hostname já era {nome}; nada foi alterado."}
    rc, out = _run(["hostnamectl", "set-hostname", nome])
    depois = atual()
    if rc != 0 or depois != nome:  # só há sucesso se a verificação posterior confirmar
        return 500, {"sucesso": False, "hostname": depois,
                     "erro": f"Alteração não confirmada (hostname atual: {depois}). {out[:200]}"}
    try:
        _ajustar_hosts(nome)
        aviso = ""
    except OSError as e:
        aviso = f" Atenção: /etc/hosts não foi ajustado ({type(e).__name__})."
    return 200, {"sucesso": True, "hostname": nome, "anterior": anterior,
                 "mensagem": f"Hostname alterado: {anterior} -> {nome}.{aviso}"}
__FIM_ARQUIVO__
cat > "$SRC/integrar_agente_hostname.py" <<'__FIM_ARQUIVO__'
# Integra a rota /hostname ao /opt/console-agent/agent.py. Idempotente.
import sys
p = sys.argv[1]
s = open(p).read()
if "hostname_agente" in s:
    print("agent.py já tinha a rota /hostname"); sys.exit(0)
A1 = "import redes  # noqa: E402\n"
A2 = '            elif self.path in ("/dns", "/dhcp"):\n'
if A1 in s and A2 in s:
    s = s.replace(A1, A1 + "import hostname_agente  # noqa: E402  (P-06)\n", 1)
    s = s.replace(A2, '            elif self.path == "/hostname":\n                code, d = hostname_agente.tratar(p)\n' + A2, 1)
    s = s.replace("#   /dhcp     -> adaptador Kea     (redes.py)\n",
                  "#   /dhcp     -> adaptador Kea     (redes.py)\n#   /hostname -> alteração validada do hostname (hostname_agente.py)\n", 1)
    open(p, "w").write(s); print("agent.py integrado (rota /hostname no do_POST)"); sys.exit(0)
linhas = s.split("\n")
idx = next((i for i, l in enumerate(linhas) if l.startswith("if __name__")), None)
if idx is None or "class Handler" not in s:
    print("ERRO: formato do agent.py desconhecido"); sys.exit(2)
bloco = '''
# ---- P-06: rota /hostname (hostname_agente.py) ----
import hmac as _hmac6, json as _json6, sys as _sys6
_sys6.path.insert(0, "/opt/console-agent")
import hostname_agente
_do_post_ant6 = Handler.do_POST
def _do_post_hostname(self):
    if self.path != "/hostname":
        return _do_post_ant6(self)
    if not _hmac6.compare_digest(self.headers.get("X-Agent-Token", ""), TOKEN):
        return self._resp(401, {"sucesso": False, "erro": "Token inválido."})
    n = int(self.headers.get("Content-Length") or 0)
    if n > 10000:
        return self._resp(413, {"sucesso": False, "erro": "Requisição grande demais."})
    try:
        payload = _json6.loads(self.rfile.read(n) or b"{}")
    except ValueError:
        return self._resp(400, {"sucesso": False, "erro": "JSON inválido."})
    try:
        code, dados = hostname_agente.tratar(payload)
    except Exception as e:
        code, dados = 500, {"sucesso": False, "erro": f"Falha interna do agente: {type(e).__name__}"}
    return self._resp(code, dados)
Handler.do_POST = _do_post_hostname
# ---- fim P-06 ----
'''
linhas.insert(idx, bloco)
open(p, "w").write("\n".join(linhas)); print("agent.py integrado (bloco P-06)")
__FIM_ARQUIVO__

# =====================================================================
# AÇÕES
# =====================================================================
etapa "0. Pré-checagem"
[ -f "$PROJ/manage.py" ] && [ -f "$VIEWS" ] || { falha "Projeto Django/views.py não encontrado em $PROJ (abortando)"; resumo; exit 1; }
PKG=$(grep -oP 'DJANGO_SETTINGS_MODULE["'"'"']\s*,\s*["'"'"']\K[A-Za-z0-9_.]+(?=\.settings)' "$PROJ/manage.py" | head -1)
SETTINGS="$PROJ/${PKG//.//}/settings.py"
[ -n "$PKG" ] && [ -f "$SETTINGS" ] || { falha "Não achei o settings.py pelo manage.py (abortando)"; resumo; exit 1; }
PY=""
for d in venv .venv env; do
  [ -x "$PROJ/$d/bin/python" ] && sudo -u "$U" "$PROJ/$d/bin/python" -c "import django" 2>/dev/null && { PY="$PROJ/$d/bin/python"; break; }
done
[ -z "$PY" ] && sudo -u "$U" python3 -c "import django" 2>/dev/null && PY=python3
[ -n "$PY" ] || { falha "Nenhum Python com Django encontrado (abortando)"; resumo; exit 1; }
grep -q "def chamar_agente" "$APP/agent_client.py" 2>/dev/null || { falha "console/agent_client.py sem chamar_agente (abortando)"; resumo; exit 1; }
[ -f "$AG/agent.py" ] && [ -r "$AG/token.key" ] || { falha "console-agent não encontrado em $AG (abortando)"; resumo; exit 1; }
TOKEN=$(cat "$AG/token.key")
ok "Projeto $PROJ | settings $PKG.settings | Python $PY | usuário $U"
WEB=""; systemctl is-active -q console-n2 && WEB=console-n2
[ -n "$WEB" ] && ok "Serviço web console-n2 (gunicorn) ativo" || aviso "console-n2 (gunicorn) não está ativo; os testes pela web serão pulados"

if [ "$MODO" = "--diagnostico" ]; then
  etapa "Diagnóstico (nada será alterado)"
  python3 "$SRC/corrigir_views.py" diag "$VIEWS"
  echo "  Outras ocorrências de sudo no código do console:"
  grep -rn --include=*.py -E "sudo" "$APP" | grep -v -e "/migrations/" -e "^\s*#" | sed 's/^/    /' | head -20
  echo "  Usuários (antes):"
  (cd "$PROJ" && sudo -u "$U" "$PY" -c "
import os,sys,django; sys.path.insert(0,'.'); os.environ.setdefault('DJANGO_SETTINGS_MODULE','$PKG.settings'); django.setup()
from django.contrib.auth import get_user_model; from console.models import _perfil_user
for u in get_user_model().objects.order_by('username'):
    print(f'    {u.username:<14} super={u.is_superuser!s:<5} staff={u.is_staff!s:<5} grupos={\",\".join(u.groups.values_list(\"name\",flat=True)) or \"-\":<18} perfil={_perfil_user(u)}')")
  echo "  Regras de sudoers que citam hostnamectl:"
  grep -rln "hostnamectl" /etc/sudoers /etc/sudoers.d 2>/dev/null | sed 's/^/    /'
  resumo; exit 0
fi

etapa "1. Backups em $BK"
mkdir -p "$BK"; chmod 700 "$BK"
cp -a "$VIEWS" "$BK/views.py"; cp -a "$SETTINGS" "$BK/settings.py"; cp -a "$AG/agent.py" "$BK/agent.py"
[ -f "$ENVF" ] && cp -a "$ENVF" "$BK/console-n2.env"
[ -f "$ENVL" ] && cp -a "$ENVL" "$BK/dot.env"
[ -f "$PROJ/.gitignore" ] && cp -a "$PROJ/.gitignore" "$BK/gitignore"
[ -f "$PROJ/db.sqlite3" ] && cp -a "$PROJ/db.sqlite3" "$BK/db.sqlite3"
cp -a /etc/hosts "$BK/hosts"
cat > "$BK/reverter.sh" <<REV
#!/bin/bash
# Desfaz corrigir_seguranca.sh. Uso: sudo bash $BK/reverter.sh
cp -a $BK/views.py "$VIEWS"; cp -a $BK/settings.py "$SETTINGS"
cp -a $BK/agent.py $AG/agent.py; rm -f $AG/hostname_agente.py; systemctl restart console-agent
if [ -f $BK/console-n2.env ]; then cp -a $BK/console-n2.env $ENVF; fi
if [ -f $BK/dot.env ]; then cp -a $BK/dot.env "$ENVL"; else rm -f "$ENVL"; fi
if [ -f $BK/gitignore ]; then cp -a $BK/gitignore "$PROJ/.gitignore"; fi
if [ -f $BK/usuarios_antes.json ]; then T=\$(mktemp -d); cp $BK/usuarios_antes.json \$T/; chown -R $U \$T; (cd "$PROJ" && sudo -u $U $PY - $PKG \$T/usuarios_antes.json reverter < $SRC/corrigir_usuarios.py); fi
rm -f $DROPIN; systemctl daemon-reload
systemctl is-enabled -q console-n2 2>/dev/null && systemctl restart console-n2
echo "Revertido (o /etc/hosts anterior está em $BK/hosts, se precisar)."
REV
chmod 700 "$BK/reverter.sh"
ok "Backups de views.py, settings.py, agent.py, .env, db.sqlite3, /etc/hosts + reverter.sh"

# ---------------------------------------------------------------------
etapa "2. P-03: credenciais fora do código"
JS="$SRC/segredos.json"; rm -f "$JS"
python3 "$SRC/corrigir_views.py" ftp "$VIEWS" "$JS"; RC=$?
grava_env() {  # grava_env ARQUIVO DONO MODO  (lê $JS; substitui a chave se já existir)
  python3 - "$JS" "$1" <<'PYENV'
import json, os, re, sys
seg = json.load(open(sys.argv[1])); arq = sys.argv[2]
linhas = open(arq).read().splitlines() if os.path.exists(arq) else []
def fmt(v):
    if re.fullmatch(r"[A-Za-z0-9._@%+=:,/-]*", v): return v
    if "'" not in v: return "'" + v + "'"
    sys.exit("ERRO: valor com aspas simples; ajuste manualmente")
for k, v in seg.items():
    nova = f"{k}={fmt(v)}"
    for i, l in enumerate(linhas):
        if re.match(rf"^\s*{k}\s*=", l): linhas[i] = nova; break
    else:
        if not any("P-03" in l for l in linhas):
            linhas.append("# P-03 - credenciais de teste dos protocolos (fora do código e do Git)")
        linhas.append(nova)
open(arq, "w").write("\n".join(linhas) + "\n")
PYENV
  chown "$2" "$1"; chmod "$3" "$1"
}
if [ $RC -eq 0 ]; then
  mkdir -p /etc/console-n2
  if grava_env "$ENVF" root:root 600 && grava_env "$ENVL" "$U:$U" 600; then
    ok "Valores gravados em $ENVF (600, root) e $ENVL (600, $U): $(python3 -c "import json;print(', '.join(json.load(open('$JS'))))")"
  else falha "Não consegui gravar os arquivos .env; views.py restaurado"; cp -a "$BK/views.py" "$VIEWS"; RC=2; fi
elif [ $RC -eq 3 ]; then ok "Nada a mover no views.py"
else falha "Não reconheci a credencial no views.py (nada alterado). Me mande: grep -n 'login\|FTP' $VIEWS"; fi

if ! grep -q "P-03: variáveis locais do .env" "$SETTINGS"; then
  cat >> "$SETTINGS" <<'PYSET'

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
PYSET
  ok "settings.py lê o .env do projeto (para o runserver)"
fi
touch "$PROJ/.gitignore"
for pad in ".env" "*.bak" "db.sqlite3"; do grep -qxF "$pad" "$PROJ/.gitignore" || echo "$pad" >> "$PROJ/.gitignore"; done
chown "$U:$U" "$PROJ/.gitignore"; ok ".gitignore contém .env, *.bak e db.sqlite3"
if [ -s "$JS" ]; then
  VAZOU=$(python3 - "$JS" "$PROJ" <<'PYV'
import json, os, sys
seg = json.load(open(sys.argv[1])); raiz = sys.argv[2]
senhas = [v for k, v in seg.items() if k.endswith("SENHA") or "_SENHA_" in k]
pular = {".git", "venv", ".venv", "env", "__pycache__", ".cache_seguranca", "node_modules"}
for d, ds, fs in os.walk(raiz):
    ds[:] = [x for x in ds if x not in pular]
    for f in fs:
        if f in (".env", "db.sqlite3") or f.endswith((".bak", ".pyc", ".sqlite3")): continue
        p = os.path.join(d, f)
        try: txt = open(p, errors="ignore").read()
        except OSError: continue
        if any(s in txt for s in senhas): print(p)
PYV
)
  [ -z "$VAZOU" ] && ok "A senha não aparece mais em nenhum arquivo do projeto (fora .env/backup)" \
    || aviso "A senha ainda aparece em: $(echo $VAZOU) — tire de lá antes do push"
  if [ -d "$PROJ/.git" ]; then
    SENHA1=$(python3 -c "import json;d=json.load(open('$JS'));print(next((v for k,v in d.items() if 'SENHA' in k),''))")
    NCOM=$(sudo -u "$U" git -C "$PROJ" log --all --oneline -S"$SENHA1" 2>/dev/null | wc -l)
    [ "$NCOM" = 0 ] && ok "Histórico do Git: a senha não aparece em commits" \
      || aviso "A senha aparece em $NCOM commit(s) do histórico local: não faça push desse histórico (troque a senha ou recrie o repositório)"
  fi
fi

# ---------------------------------------------------------------------
etapa "3. P-04: usuário OPERADOR vira operador comum"
TMPU=$(mktemp -d); chown "$U" "$TMPU"
if (cd "$PROJ" && sudo -u "$U" "$PY" - "$PKG" "$TMPU/antes.json" < "$SRC/corrigir_usuarios.py"); then
  cp "$TMPU/antes.json" "$BK/usuarios_antes.json" 2>/dev/null
  ok "Perfis conferidos: OPERADOR sem superusuário, no grupo de operadores"
else
  cp "$TMPU/antes.json" "$BK/usuarios_antes.json" 2>/dev/null
  falha "Ajuste de usuários (veja as linhas acima; o usuário que falhou foi revertido)"
fi

# ---------------------------------------------------------------------
etapa "4. P-06: hostname pelo agente, sem sudo na aplicação web"
install -m 644 "$SRC/hostname_agente.py" "$AG/hostname_agente.py"
AG_OK=0
if python3 "$SRC/integrar_agente_hostname.py" "$AG/agent.py" && python3 -m py_compile "$AG/agent.py" "$AG/hostname_agente.py"; then
  systemctl restart console-agent; sleep 2
  if systemctl is-active -q console-agent; then AG_OK=1; ok "console-agent com a rota /hostname"
  else falha "console-agent não subiu; agent.py restaurado"; cp -a "$BK/agent.py" "$AG/agent.py"; systemctl restart console-agent; fi
else
  falha "Integração do agent.py (me mande: grep -n 'import\|self.path\|__main__' $AG/agent.py)"; cp -a "$BK/agent.py" "$AG/agent.py"
fi
HN=$(cat /etc/hostname)
if [ $AG_OK -eq 1 ]; then
  ag() { curl -s -m 10 -H "X-Agent-Token: $TOKEN" -d "$1" http://127.0.0.1:9001/hostname; }
  ag '{"op":"ler"}' | grep -q "\"$HN\"" && ok "Agente /hostname lê o nome atual ($HN)" || falha "Agente /hostname (ler)"
  ag '{"op":"alterar","hostname":"a;reboot"}' | grep -q "Hostname inv" && ok "Agente recusa 'a;reboot'" || falha "Validação do agente (a;reboot)"
  ag '{"op":"alterar","hostname":"-x"}' | grep -q "Hostname inv" && ok "Agente recusa '-x' (opção disfarçada)" || falha "Validação do agente (-x)"
  ag "{\"op\":\"alterar\",\"hostname\":\"$HN\"}" | grep -q "nada foi alterado" && ok "Agente aceita o nome atual sem alterar nada" || falha "Agente (alterar para o mesmo nome)"
  [ "$(curl -s -o /dev/null -w '%{http_code}' -H 'X-Agent-Token: errado' -d '{"op":"ler"}' http://127.0.0.1:9001/hostname)" = 401 ] && ok "Token errado recusado (401)" || falha "Token errado não foi recusado"
  python3 "$SRC/corrigir_views.py" hostname "$VIEWS"; RC=$?
  if [ $RC -eq 0 ]; then ok "views.py: sudo hostnamectl substituído pela chamada ao agente"
  elif [ $RC -eq 3 ]; then ok "views.py já não usava sudo hostnamectl"
  else falha "Não consegui trocar todas as chamadas com sudo (linhas NÃO TRATADO acima; views.py não foi alterado nesta etapa)"; fi
  if (cd "$PROJ" && sudo -u "$U" "$PY" -c "
import os,sys,django; sys.path.insert(0,'.'); os.environ.setdefault('DJANGO_SETTINGS_MODULE','$PKG.settings'); django.setup()
from console import views
r = views._hostname_via_agente('$HN')
assert r.returncode == 0, r.stderr
print(r.stdout)" >/tmp/p06.txt 2>&1); then ok "Django -> agente: $(tail -1 /tmp/p06.txt)"
  else aviso "Teste Django -> agente: $(tail -1 /tmp/p06.txt)"; fi
fi
SUDO_RESTO=$(grep -rn --include=*.py -E "['\"](/usr/bin/)?sudo['\"]|['\"]sudo " "$APP" | grep -v "/migrations/" | grep -vE ':[0-9]+:\s*#')
[ -z "$SUDO_RESTO" ] && ok "Nenhuma chamada a sudo no código do console" || aviso "Ainda há sudo no código: $(echo "$SUDO_RESTO" | cut -c1-200)"
REGRA=$(grep -rln "hostnamectl" /etc/sudoers.d 2>/dev/null)
[ -n "$REGRA" ] && aviso "Regra de sudoers para hostnamectl em $REGRA: não é mais usada; pode remover com: sudo rm $REGRA"

# ---------------------------------------------------------------------
etapa "5. Conferência do Django e reinício do serviço web"
if (cd "$PROJ" && sudo -u "$U" "$PY" manage.py check >/tmp/corr-check.txt 2>&1); then ok "python manage.py check"
else
  falha "manage.py check: $(tail -2 /tmp/corr-check.txt) -> views.py e settings.py restaurados"
  cp -a "$BK/views.py" "$VIEWS"; cp -a "$BK/settings.py" "$SETTINGS"
fi
if [ -n "$WEB" ]; then
  if [ -z "$SUDO_RESTO" ] && ! grep -rqn --include=*.py -E "['\"]ping['\"]" "$APP"; then
    mkdir -p "$(dirname $DROPIN)"
    printf '[Service]\n# A aplicação web não usa sudo (ADR-001): o kernel passa a recusar qualquer elevação.\nNoNewPrivileges=true\n' > "$DROPIN"
    systemctl daemon-reload
  else aviso "NoNewPrivileges não aplicado (ainda há sudo/ping no código)"; fi
  systemctl restart console-n2; sleep 3
  CODE=$(curl -s -o /dev/null -w '%{http_code}' -m 10 http://127.0.0.1:8001/login/)
  if systemctl is-active -q console-n2 && [ "$CODE" = 200 ]; then
    ok "console-n2 reiniciado (/login/ -> 200)$( [ -f $DROPIN ] && echo ' com NoNewPrivileges=true')"
  else
    falha "console-n2 não respondeu ($CODE); tirando o NoNewPrivileges e reiniciando"
    rm -f "$DROPIN"; systemctl daemon-reload; systemctl restart console-n2
  fi
  PID=$(systemctl show -p MainPID --value console-n2)
  if [ -n "$PID" ] && [ "$PID" != 0 ] && [ -s "$JS" ]; then
    for k in $(python3 -c "import json;print(' '.join(json.load(open('$JS'))))"); do
      tr '\0' '\n' < /proc/$PID/environ | grep -q "^$k=" && ok "gunicorn recebeu $k" || falha "gunicorn sem $k (confira $ENVF)"
    done
  fi
fi
[ -n "$(ss -lntpH 2>/dev/null | grep ':8080 ')" ] && aviso "Há um runserver na 8080: reinicie-o para ler o .env (Ctrl+C e rode de novo)"

resumo
echo
echo "Teste manual sugerido: entre como 'OPERADOR' (agora sem acesso de ADMIN), envie um arquivo pela aba FTP"
echo "e, como admin, altere o hostname pelo painel e volte ao nome original ($HN)."
