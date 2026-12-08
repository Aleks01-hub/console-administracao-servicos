# Teste ponta a ponta do Laboratório Virtual (Sprint 3), rodado no Debian como aleks:
#   cd ~/console-n2 && CONSOLE_HTTPS=1 venv/bin/python manage.py shell < ~/teste_lab_e2e.py
# Usa o Client do Django com force_login (sem digitar senhas) contra o banco real e o agente real
# do host: cria uma VM P1 de verdade, desliga, liga de novo e exclui.
import time, uuid, json
from django.test import Client
from django.contrib.auth import get_user_model
from console.models import AuditoriaEvento
from console.models_lab import LabInstancia

U = get_user_model()
T0 = time.time()
def log(*a): print(f"[{time.time()-T0:6.1f}s]", *a, flush=True)
def cli(nome):
    c = Client(HTTP_HOST="console.empresa.test", secure=True, enforce_csrf_checks=False)
    c.force_login(U.objects.get(username=nome)); return c
def post(c, url, **d):
    r = c.post(url, d); return r.status_code, r.json()
def get(c, url):
    r = c.get(url); return r.status_code, r.json()
RES = []
def conf(cond, txt): RES.append(("OK   " if cond else "FALHA") + " " + txt); log("OK" if cond else "FALHA", txt)

op, leitor, admin = cli("operador"), cli("leitor"), cli("admin")
conf(op.get("/lab/").status_code == 200, "GET /lab/ como operador = 200")
s, d = get(op, "/api/lab/catalogo/"); conf(s == 200 and d["imagens"][0]["id"] == "BASE-LINUX-v1", f"catálogo: {[i['id'] for i in d['imagens']]} perfis {[p['id'] for p in d['perfis']]} sha256 {d['imagens'][0]['sha256_disco'][:16]}…")
s, d = get(op, "/api/lab/capacidade/"); log("capacidade:", json.dumps({k: d[k] for k in ("atribuido", "medido", "cota")}, ensure_ascii=False))
conf(d["medido"] is not None, f"medido do host: {d['medido']['ram_disponivel_mib']} MiB livres de {d['medido']['ram_total_mib']}")

s, d = post(leitor, "/api/lab/instancias/", imagem="BASE-LINUX-v1", perfil="P1", tarefa_id=str(uuid.uuid4()))
conf(s == 403, f"LEITOR solicitando -> {s} {d.get('erro')}")
s, d = post(op, "/api/lab/instancias/", imagem="BASE-LINUX-v1", perfil="P9", tarefa_id=str(uuid.uuid4()))
conf(s == 400, f"perfil inválido -> {s} {d.get('erro')}")

tid = str(uuid.uuid4())
s, d = post(op, "/api/lab/instancias/", imagem="BASE-LINUX-v1", perfil="P1", tarefa_id=tid)
conf(s == 202, f"solicitar P1 -> {s} {d.get('mensagem') or d.get('erro')}")
if s != 202:
    print("\n".join(RES)); raise SystemExit
s2, d2 = post(op, "/api/lab/instancias/", imagem="BASE-LINUX-v1", perfil="P1", tarefa_id=tid)
conf(s2 == 200 and d2.get("repetida"), f"mesmo tarefa_id de novo -> {s2} repetida={d2.get('repetida')} ({d2.get('mensagem')})")
s3, d3 = post(op, "/api/lab/instancias/", imagem="BASE-LINUX-v1", perfil="P1", tarefa_id=str(uuid.uuid4()))
conf(s3 == 409, f"segunda instância do mesmo usuário -> {s3} {d3.get('erro')}")
inst = LabInstancia.objects.get(operacao_id=tid)

def esperar(alvos, limite):
    visto = None
    for _ in range(limite // 3):
        s, d = get(op, "/api/lab/instancias/")
        i = next(x for x in d["instancias"] if x["id"] == str(inst.id))
        if i["estado"] != visto:
            log(f"  estado {i['estado']:12} | {i['mensagem']}"); visto = i["estado"]
        if i["estado"] in alvos: return i
        time.sleep(3)
    return i

i = esperar(("DISPONIVEL", "FALHA"), 300)
conf(i["estado"] == "DISPONIVEL", f"{i['nome']} disponível: UUID {i['vm_uuid']}, MAC {i['mac']}, IP {i['ip']}, {i['vcpu']} vCPU/{i['ram_mib']} MiB")
conf("conexao" in i and i["conexao"]["porta"] == 3389, "dados de conexão aparecem para o dono após o teste RDP")
s, d = get(leitor, "/api/lab/instancias/")
conf(all(x["id"] != str(inst.id) for x in d["instancias"]), "LEITOR não vê a instância do operador")
s, d = get(admin, "/api/lab/instancias/")
x = next((x for x in d["instancias"] if x["id"] == str(inst.id)), {})
conf(bool(x), "ADMIN vê a instância de todos")
s, d = post(leitor, f"/api/lab/instancias/{inst.id}/acao/", acao="excluir", tarefa_id=str(uuid.uuid4()))
conf(s == 403, f"LEITOR tentando excluir -> {s} {d.get('erro')}")
s, d = get(op, "/api/lab/capacidade/")
conf(d["atribuido"]["reservado_ram_mib"] == 192, f"reservado {d['atribuido']['reservado_ram_mib']}/{d['atribuido']['pool_ram_mib']} MiB; medido instância: {d['medido_instancias']}")
s, d = post(admin, "/api/lab/reconciliar/", tarefa_id=str(uuid.uuid4()))
conf(s == 200, f"reconciliação (ADMIN) -> {d.get('mensagem')} ajustes={d.get('ajustes')} orfas={d.get('orfas')}")

s, d = post(op, f"/api/lab/instancias/{inst.id}/acao/", acao="desligar", tarefa_id=str(uuid.uuid4()))
conf(s == 202, f"desligar -> {s} {d.get('mensagem') or d.get('erro')}")
i = esperar(("DESLIGADA", "DISPONIVEL", "DESCONHECIDO"), 90)
if i["estado"] != "DESLIGADA":
    s, d = post(op, f"/api/lab/instancias/{inst.id}/acao/", acao="desligar", forcar="1", tarefa_id=str(uuid.uuid4()))
    i = esperar(("DESLIGADA",), 60)
conf(i["estado"] == "DESLIGADA", f"desligada; reserva liberada={not i['reserva_ativa']}")

s, d = post(op, f"/api/lab/instancias/{inst.id}/acao/", acao="iniciar", tarefa_id=str(uuid.uuid4()))
conf(s == 202, f"iniciar de novo -> {s} {d.get('mensagem') or d.get('erro')}")
i = esperar(("DISPONIVEL", "FALHA", "DESLIGADA"), 240)
conf(i["estado"] == "DISPONIVEL", f"religada e RDP pronto em {i['ip']}")

s, d = post(op, f"/api/lab/instancias/{inst.id}/acao/", acao="excluir", tarefa_id=str(uuid.uuid4()))
conf(s == 202, f"excluir -> {s} {d.get('mensagem') or d.get('erro')}")
for _ in range(40):
    inst.refresh_from_db()
    if inst.estado in ("EXCLUIDA", "FALHA", "DESCONHECIDO"): break
    time.sleep(3)
conf(inst.estado == "EXCLUIDA", f"excluída: {inst.mensagem}")

ev = AuditoriaEvento.objects.filter(recurso="laboratorio").order_by("-pk")[:25]
log("auditoria (mais recentes):")
for e in ev:
    print("   ", " | ".join(str(getattr(e, f, "")) for f in ("usuario", "acao", "resultado", "correlacao_id")))
print("\n=========== RESUMO TESTE LAB ===========")
print("\n".join(RES))
