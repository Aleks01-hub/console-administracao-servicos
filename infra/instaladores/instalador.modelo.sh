#!/bin/bash
# Sprint 3 do Projeto Final N2 - Incremento 3: Laboratório virtual sob demanda.
# Instala no console Django (Debian) o módulo Laboratório Virtual: modelos LabInstancia/LabControle
# (migração), views_lab.py (cota, reserva de capacidade em transação, provisionamento em segundo plano,
# prontidão por handshake RDP, reconciliação), a tela /lab/, as rotas /api/lab/... e o item do menu.
# As VMs rodam no VirtualBox do host Windows; quem executa é o agente-vbox (127.0.0.1:9101 no Windows,
# alcançado pela NAT em 10.0.2.2:9101). Este script NÃO mexe no BIND, no Kea, no HAProxy nem no Apache.
# Uso no Debian:  sudo bash instalar_sprint3.sh
# Faz backup de tudo antes de alterar. Pode ser rodado de novo sem estragar o que já foi feito.
SRC=/root/sprint3-arquivos
rm -rf "$SRC"; mkdir -p "$SRC/django/templates"
@@ARQUIVO:django/models_lab.py@@
@@ARQUIVO:django/views_lab.py@@
@@ARQUIVO:django/templates/lab.html@@
# ============================ AÇÕES ============================
U="${SUDO_USER:-aleks}"; [ "$U" = root ] && U=aleks
HOME_U=$(getent passwd "$U" | cut -d: -f6)
PROJ="$HOME_U/console-n2"
APP="$PROJ/console"
BK="/root/backup-sprint3-$(date +%Y%m%d-%H%M%S)"
TOKDIR=/etc/console-lab
AGENTE=http://10.0.2.2:9101
TOKEN_AGENTE='@@TOKEN@@'
mkdir -p "$BK"
RES=()
ok()    { echo -e "  \e[32m[OK]\e[0m $1";    RES+=("OK     $1"); }
falha() { echo -e "  \e[31m[FALHA]\e[0m $1"; RES+=("FALHA  $1"); }
aviso() { echo -e "  \e[33m[AVISO]\e[0m $1"; RES+=("AVISO  $1"); }
etapa() { echo; echo "=== $1 ==="; }
resumo() {
  echo; echo "================ RESUMO ================"
  printf '%s\n' "${RES[@]}"
  echo "Backups: $BK   (voltar: sudo bash $BK/reverter.sh)"
  echo "Console: https://192.168.100.10/lab/   ·   Agente no Windows: $AGENTE (pela NAT)"
}
[ "$(id -u)" = 0 ] || { echo "Rode com sudo: sudo bash $0"; exit 1; }

etapa "1. Verificando o ambiente"
ip -o -4 addr show | grep -q ' 192\.168\.100\.10/' && ok "Debian com 192.168.100.10 (rede interna lab)" || { falha "Nenhuma interface com 192.168.100.10 (abortando)"; resumo; exit 1; }
[ -f "$APP/models.py" ] && [ -f "$APP/urls.py" ] && ok "Projeto Django em $PROJ" || { falha "Projeto não encontrado em $PROJ (abortando)"; resumo; exit 1; }
grep -q "def registrar_auditoria" "$APP/models.py" && grep -q "def _perfil_user" "$APP/models.py" && grep -q "class TarefaOperacao" "$APP/models.py" \
  && ok "models.py tem registrar_auditoria, _perfil_user e TarefaOperacao" || { falha "models.py sem os auxiliares da Sprint 1 (abortando)"; resumo; exit 1; }
PY=""; for d in venv .venv env; do [ -x "$PROJ/$d/bin/python" ] && sudo -u "$U" "$PROJ/$d/bin/python" -c "import django" 2>/dev/null && { PY="$PROJ/$d/bin/python"; break; }; done
[ -n "$PY" ] || { sudo -u "$U" python3 -c "import django" 2>/dev/null && PY=python3; }
[ -n "$PY" ] && ok "Python do console: $PY (Django $(sudo -u "$U" "$PY" -c 'import django;print(django.get_version())'))" || { falha "Django não encontrado (abortando)"; resumo; exit 1; }
manage() { (cd "$PROJ" && sudo -u "$U" env CONSOLE_HTTPS=1 "$PY" manage.py "$@"); }   # igual à Sprint 2.5
MEM=$(free -m | awk '/^Mem:/{print $7}'); ok "Memória disponível no Debian: ${MEM} MB (o módulo só acrescenta threads curtas ao gunicorn)"

etapa "2. Backups em $BK"
cp -a "$APP/models.py" "$APP/urls.py" "$BK/"
DB=$(ls "$PROJ"/db.sqlite3 2>/dev/null | head -1)
[ -n "$DB" ] && cp -a "$DB" "$BK/db.sqlite3"
N2BASE=$(grep -rl "N2_MENU_PRINCIPAL\|n2-desab" --include=n2_base.html "$APP/templates" "$PROJ/templates" 2>/dev/null | head -1)
[ -n "$N2BASE" ] && cp -a "$N2BASE" "$BK/n2_base.html"
cp -a "$APP/migrations" "$BK/migrations"
cat > "$BK/reverter.sh" <<EOF
#!/bin/bash
# Desfaz a Sprint 3 no console (as VMs do laboratório no Windows não são tocadas).
set -x
cp -a "$BK/models.py" "$BK/urls.py" "$APP/"
[ -f "$BK/db.sqlite3" ] && cp -a "$BK/db.sqlite3" "$DB"
[ -f "$BK/n2_base.html" ] && cp -a "$BK/n2_base.html" "$N2BASE"
rm -rf "$APP/migrations" && cp -a "$BK/migrations" "$APP/migrations"
rm -f "$APP/views_lab.py" "$APP/models_lab.py" "$APP/templates/console/lab.html"
systemctl restart console-n2
EOF
chmod 700 "$BK/reverter.sh"
ok "Backups de models.py, urls.py, migrations/, n2_base.html e db.sqlite3 (+ reverter.sh)"

etapa "3. Token do agente do laboratório"
mkdir -p "$TOKDIR"; chown root:"$U" "$TOKDIR"; chmod 750 "$TOKDIR"
printf '%s\n' "$TOKEN_AGENTE" > "$TOKDIR/agente.key"; chown root:"$U" "$TOKDIR/agente.key"; chmod 640 "$TOKDIR/agente.key"
unset TOKEN_AGENTE
ok "Token em $TOKDIR/agente.key (root:$U 640; fora do Git e do frontend)"
TK=$(cat "$TOKDIR/agente.key")
R=$(curl -s -m 15 -H "X-Agent-Token: $TK" -d '{}' "$AGENTE/inventario")
if echo "$R" | grep -q '"sucesso":true'; then
  ok "Agente do host responde em $AGENTE: $(echo "$R" | python3 -c 'import sys,json;d=json.load(sys.stdin)["host"];print(f"{d[\"ram_disponivel_mib\"]} de {d[\"ram_total_mib\"]} MiB livres no Windows")')"
else
  aviso "Agente do host não respondeu em $AGENTE (inicie no Windows: iniciar-agente.ps1). O módulo instala mesmo assim."
fi
C=$(curl -s -o /dev/null -w '%{http_code}' -m 10 -H "X-Agent-Token: errado" -d '{}' "$AGENTE/inventario")
[ "$C" = 401 ] && ok "Agente recusa token errado (401)" || aviso "Teste de token errado: HTTP $C (agente parado?)"
unset TK

etapa "4. Modelos e migração"
install -o "$U" -g "$U" -m 644 "$SRC/django/models_lab.py" "$APP/models_lab.py"
grep -q "from .models_lab import" "$APP/models.py" || printf '\n\n# Sprint 3 - Laboratório virtual\nfrom .models_lab import LabControle, LabInstancia  # noqa: E402,F401\n' >> "$APP/models.py"
if manage makemigrations console >/tmp/sprint3-mig.txt 2>&1 && manage migrate console >>/tmp/sprint3-mig.txt 2>&1; then
  ok "Migração aplicada: $(grep -E 'Create model|No changes|Applying' /tmp/sprint3-mig.txt | tr '\n' ' ' | head -c 200)"
  grep -q "Create model" /tmp/sprint3-mig.txt && ! grep -qE "Create model (Lab|LabControle|LabInstancia)" /tmp/sprint3-mig.txt && aviso "makemigrations criou outros modelos além dos do laboratório (veja /tmp/sprint3-mig.txt)"
else
  falha "Migração falhou: $(tail -3 /tmp/sprint3-mig.txt | tr '\n' ' ')"; cp -a "$BK/models.py" "$APP/models.py"; resumo; exit 1
fi

etapa "5. Views, tela e rotas"
install -o "$U" -g "$U" -m 644 "$SRC/django/views_lab.py" "$APP/views_lab.py"
mkdir -p "$APP/templates/console"
install -o "$U" -g "$U" -m 644 "$SRC/django/templates/lab.html" "$APP/templates/console/lab.html"
python3 - "$APP/urls.py" <<'EOF'
import sys, re
p = sys.argv[1]; s = open(p).read()
if "views_lab" in s:
    print("  urls.py já integrado"); sys.exit(0)
m = re.search(r"^from \. import ([^\n]*)$", s, re.M)
if not m or "urlpatterns = [\n" not in s:
    print("  ERRO: urls.py diferente do esperado"); sys.exit(2)
s = s[:m.end()] + ", views_lab" + s[m.end():]
dec = "api_login_required" if "api_login_required" in s else "login_required"
s = s.replace("urlpatterns = [\n", f'''urlpatterns = [
    # Sprint 3 - Laboratório virtual (perfil e dono verificados dentro das views)
    path("lab/", login_required(views_lab.pagina_lab), name="pagina_lab"),
    path("api/lab/catalogo/", {dec}(views_lab.api_catalogo), name="api_lab_catalogo"),
    path("api/lab/capacidade/", {dec}(views_lab.api_capacidade), name="api_lab_capacidade"),
    path("api/lab/instancias/", {dec}(views_lab.api_instancias), name="api_lab_instancias"),
    path("api/lab/instancias/<uuid:inst_id>/acao/", {dec}(views_lab.api_acao), name="api_lab_acao"),
    path("api/lab/tarefas/<uuid:tarefa_id>/", {dec}(views_lab.api_tarefa), name="api_lab_tarefa"),
    path("api/lab/reconciliar/", {dec}(views_lab.api_reconciliar), name="api_lab_reconciliar"),
''', 1)
open(p, "w").write(s); print("  urls.py integrado")
EOF
[ $? -eq 0 ] && ok "views_lab.py, lab.html e rotas /lab/ e /api/lab/... instalados" || falha "urls.py (me mande o início do arquivo)"

etapa "6. Menu lateral"
if [ -n "$N2BASE" ]; then
  python3 - "$N2BASE" <<'EOF'
import sys, re
p = sys.argv[1]; s = open(p).read()
if 'href="/lab/"' in s:
    print("  menu já tem o Laboratório Virtual"); sys.exit(0)
m = re.search(r'<span class="n2-item n2-desab"[^>]*>(<svg.*?</svg>)<span>Laborat[^<]*<br><small>em breve</small></span></span>', s, re.S)
if not m:
    print("  ERRO: item 'Laboratório Virtual - em breve' não encontrado"); sys.exit(2)
novo = ('<a href="/lab/" class="{% if request.path == \'/lab/\' %}ativo{% endif %}">' + m.group(1)
        + '<span>Laboratório Virtual</span></a>')
s = s[:m.start()] + novo + s[m.end():]
open(p, "w").write(s); print("  item Laboratório Virtual ativado")
EOF
  [ $? -eq 0 ] && ok "Menu lateral: Laboratório Virtual agora é link para /lab/" || falha "Menu (n2_base.html)"
else falha "n2_base.html não encontrado (o layout do mockup foi aplicado?)"; fi

etapa "7. Verificações"
if manage check >/tmp/sprint3-check.txt 2>&1; then ok "python manage.py check"
else falha "manage.py check: $(tail -3 /tmp/sprint3-check.txt)"; fi
[ -r /var/lib/kea/kea-leases4.csv ] && sudo -u "$U" test -r /var/lib/kea/kea-leases4.csv \
  && ok "Console lê as concessões do Kea (IP da VM pelo MAC)" \
  || ok "Console sem leitura do arquivo de concessões do Kea: o IP da VM será achado por ARP na faixa .100-.150 (sem mudar permissões do Kea)"
systemctl restart console-n2; sleep 4
[ "$(systemctl is-active console-n2)" = active ] && ok "console-n2 reiniciado" || falha "console-n2 não subiu (journalctl -u console-n2 -n 30)"
H="-H Host:console.empresa.test -H X-Forwarded-Proto:https"
C=$(curl -s -o /dev/null -w '%{http_code}' -m 10 $H http://127.0.0.1:8001/lab/)
[[ "$C" =~ ^(302|200)$ ]] && ok "/lab/ responde ($C; sem sessão vai para o login)" || falha "/lab/ respondeu $C"
C=$(curl -s -o /dev/null -w '%{http_code}' -m 10 $H http://127.0.0.1:8001/api/lab/instancias/)
[[ "$C" =~ ^(401|302|403)$ ]] && ok "API sem sessão recusada ($C)" || falha "API sem sessão respondeu $C"
TOT=$(manage shell -c "from console.models_lab import LabInstancia;print(LabInstancia.objects.count())" 2>/dev/null | tail -1)
[[ "$TOT" =~ ^[0-9]+$ ]] && ok "Tabela console_labinstancia acessível ($TOT registro(s))" || falha "Tabela do laboratório não acessível"
resumo
