# T-DNS idempotência: o mesmo tarefa_id enviado duas vezes não reaplica a operação.
# Rodado no Debian como aleks (sem senha; force_login do admin):
#   cd ~/console-n2 && CONSOLE_HTTPS=1 venv/bin/python manage.py shell < ~/teste_dns_idempotencia.py
import json, uuid, threading
from django.test import Client
from django.contrib.auth import get_user_model
from console.models import TarefaOperacao

ADMIN = get_user_model().objects.get(username="admin")
def novo_cliente():
    # raise_request_exception=False: cada thread recebe o próprio status HTTP; com o
    # padrão, o Client repassa exceções de qualquer thread (sinal global do Django)
    k = Client(HTTP_HOST="console.empresa.test", secure=True, raise_request_exception=False)
    k.force_login(ADMIN)
    return k
c = novo_cliente()
API = "/api/dns/"
REG = {"op": "criar", "nome": "idempotencia", "tipo": "A", "valor": "192.168.100.51", "ttl": "3600"}

def criar(tid, saida, i):
    try:
        r = novo_cliente().post(API, {**REG, "tarefa_id": tid})
        try:
            saida[i] = (r.status_code, r.json())
        except ValueError:
            saida[i] = (r.status_code, {"erro": "resposta não JSON (erro 500)"})
    except Exception as e:
        saida[i] = ("EXC", {"erro": f"{type(e).__name__}: {e}"})

def registros():
    d = c.get(API, {"op": "listar"}).json()
    return [r for r in d.get("registros", []) if r.get("nome") == "idempotencia"]

print("=" * 70)
print("T-DNS idempotencia: mesmo tarefa_id enviado 2 vezes")
tid = str(uuid.uuid4())
print("tarefa_id:", tid)

# 1) dois cliques quase simultaneos (duas threads, mesmo tarefa_id)
res = [None, None]
th = [threading.Thread(target=criar, args=(tid, res, i)) for i in range(2)]
[t.start() for t in th]; [t.join() for t in th]
for i, (st, d) in enumerate(res, 1):
    print(f"envio {i}: HTTP {st} sucesso={d.get('sucesso')} repetida={d.get('repetida', False)} "
          f"estado={d.get('tarefa_estado')} msg={(d.get('mensagem') or d.get('erro'))!r}")

# 2) reenvio depois de concluida (mesmo tarefa_id)
res3 = [None]
criar(tid, res3, 0)
st, d = res3[0]
print(f"envio 3 (reenvio): HTTP {st} sucesso={d.get('sucesso')} repetida={d.get('repetida', False)} "
      f"estado={d.get('tarefa_estado')} msg={(d.get('mensagem') or d.get('erro'))!r}")

regs = registros()
print("tarefas gravadas com esse tarefa_id:", TarefaOperacao.objects.filter(id=tid).count())
print("registros 'idempotencia' na zona:", len(regs), [(r.get('tipo'), r.get('valor')) for r in regs])
print("RESULTADO:", "OK - aplicado uma unica vez" if len(regs) == 1 else "VERIFICAR")

# limpeza: remove o registro de teste pelo proprio console
for r in regs:
    rr = c.post(API, {"op": "remover", "id": r["id"], "tarefa_id": str(uuid.uuid4())}).json()
    print("limpeza (remover):", rr.get("sucesso"), rr.get("mensagem") or rr.get("erro"))
print("registros 'idempotencia' apos limpeza:", len(registros()))
print("=" * 70)
