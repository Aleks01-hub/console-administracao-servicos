# Evidências pelo próprio console (manage.py shell), sem senha: force_login do admin.
# SSH MaxAuthTries 6->4->6, vsftpd parar/iniciar, 401 sem sessão, exclusão da LAB-admin-1.
import json, socket, subprocess, time
from django.test import Client
from django.contrib.auth import get_user_model
U = get_user_model()
def cli(nome=None):
    c = Client(HTTP_HOST="console.empresa.test", secure=True)
    if nome: c.force_login(U.objects.get(username=nome))
    return c
def j(r):
    try: return json.loads(r.content)
    except Exception: return {"_bruto": r.content[:200].decode("utf-8", "replace")}
def P(*a): print(time.strftime("%H:%M:%S"), *a, flush=True)
def ativo(svc): return subprocess.run(["systemctl", "is-active", svc], capture_output=True, text=True).stdout.strip()
def banner22():
    try:
        s = socket.create_connection(("192.168.100.10", 22), 5); b = s.recv(64).decode().strip(); s.close(); return b
    except Exception as e: return f"erro {e}"

P("===== 1. API sem sessão =====")
r = cli().get("/api/metricas/"); P("GET /api/metricas/ sem login ->", r.status_code, j(r))
r = cli().post("/api/servico/controlar/", {"servico": "vsftpd", "acao": "stop"}); P("POST controlar vsftpd sem login ->", r.status_code, "| vsftpd:", ativo("vsftpd"))

a = cli("admin")
P("===== 2. SSH MaxAuthTries pelo painel =====")
r = a.get("/api/servico/configurar/?servico=ssh"); ler = j(r); P("ler ->", r.status_code, ler)
orig = str(ler.get("valor", "6")); orig = orig if orig.isdigit() else "6"
r = a.post("/api/servico/configurar/", {"servico": "ssh", "valor": "4"}); P("aplicar 4 ->", r.status_code, j(r))
time.sleep(2)
P("ler de novo ->", j(a.get("/api/servico/configurar/?servico=ssh")))
P("sshd:", ativo("ssh"), "| nova conexão TCP 22 ->", banner22())
r = a.post("/api/servico/configurar/", {"servico": "ssh", "valor": orig}); P(f"restaurar {orig} ->", r.status_code, j(r))
time.sleep(2)
P("ler final ->", j(a.get("/api/servico/configurar/?servico=ssh")), "| sshd:", ativo("ssh"), "|", banner22())

P("===== 3. vsftpd parar e iniciar pelo painel =====")
P("antes: vsftpd", ativo("vsftpd"))
r = a.post("/api/servico/controlar/", {"servico": "vsftpd", "acao": "stop"}); P("parar ->", r.status_code, j(r))
time.sleep(1); P("systemctl is-active vsftpd ->", ativo("vsftpd"))
r = a.post("/api/servico/controlar/", {"servico": "vsftpd", "acao": "start"}); P("iniciar ->", r.status_code, j(r))
time.sleep(1); P("systemctl is-active vsftpd ->", ativo("vsftpd"))

P("===== 4. Excluir VMs do laboratório que ainda estão ligadas =====")
from console.models_lab import LabInstancia
for i in LabInstancia.objects.exclude(estado__in=["EXCLUIDA"]):
    dono = i.proprietario if U.objects.filter(username=i.proprietario).exists() else "admin"
    r = cli(dono).post(f"/api/lab/instancias/{i.id}/acao/", {"acao": "excluir"})
    P(f"excluir {i.nome} ({i.estado}) ->", r.status_code, j(r).get("mensagem") or j(r))
    for _ in range(30):
        time.sleep(2); i.refresh_from_db()
        if i.estado in ("EXCLUIDA", "FALHA"): break
    P(f"  {i.nome}: {i.estado} | {i.mensagem}")

P("===== 5. Auditoria (últimos eventos) =====")
from console.models import AuditoriaEvento
for e in AuditoriaEvento.objects.order_by("-id")[:10]:
    P("  ", *[str(getattr(e, c, "")) for c in ("usuario", "acao", "resultado", "correlacao_id")])
