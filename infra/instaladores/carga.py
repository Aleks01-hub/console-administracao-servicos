#!/usr/bin/env python3
# carga.py - gerador de carga do experimento da Sprint 4 (rodar no Ubuntu 192.168.100.20).
# Só usa a biblioteca padrão. Cada requisição abre conexão nova (o HAProxy decide o backend).
#
# Exemplo:  python3 carga.py --rotulo fixo-lento -c 10 -d 60
# Saída: resumo na tela, linha em resultados.csv e cada requisição em bruto-<rotulo>.csv
import argparse
import csv
import http.client
import os
import statistics
import threading
import time
from collections import Counter

ap = argparse.ArgumentParser(description="Carga HTTP controlada para comparar balanceamento fixo x adaptativo")
ap.add_argument("--alvo", default="192.168.100.10:8088", help="host:porta do HAProxy")
ap.add_argument("-c", "--concorrencia", type=int, default=10, help="clientes simultâneos (1-100)")
ap.add_argument("-d", "--duracao", type=int, default=60, help="segundos de carga (5-600)")
ap.add_argument("--timeout", type=float, default=5.0, help="timeout por requisição (s)")
ap.add_argument("--rotulo", required=True, help="nome da rodada, ex.: fixo-lento, adaptativo-lento")
a = ap.parse_args()
a.concorrencia = max(1, min(a.concorrencia, 100))
a.duracao = max(5, min(a.duracao, 600))
host, _, porta = a.alvo.partition(":")
porta = int(porta or 80)

registros = []          # (t_relativo_s, latencia_ms, status, backend)
trava = threading.Lock()
inicio_txt = time.strftime("%Y-%m-%d %H:%M:%S")
inicio = time.monotonic()
fim = inicio + a.duracao


def cliente():
    while time.monotonic() < fim:
        t0 = time.monotonic()
        status, backend = "ERRO", "-"
        try:
            c = http.client.HTTPConnection(host, porta, timeout=a.timeout)
            c.request("GET", "/", headers={"User-Agent": "carga-sprint4/1.0", "Connection": "close"})
            r = c.getresponse()
            r.read()
            status, backend = str(r.status), r.getheader("X-Backend", "-")
            c.close()
        except (OSError, http.client.HTTPException) as e:
            status = type(e).__name__
        ms = (time.monotonic() - t0) * 1000
        with trava:
            registros.append((round(t0 - inicio, 3), round(ms, 1), status, backend))


print(f"Carga em http://{a.alvo}/ · {a.concorrencia} clientes · {a.duracao} s · rodada '{a.rotulo}'")
ths = [threading.Thread(target=cliente, daemon=True) for _ in range(a.concorrencia)]
for t in ths:
    t.start()
while any(t.is_alive() for t in ths):
    time.sleep(1)
    restante = max(0, fim - time.monotonic())
    print(f"\r  {len(registros)} requisições · faltam {restante:4.0f} s", end="", flush=True)
print()

lat = sorted(r[1] for r in registros)
ok = [r for r in registros if r[2].startswith("2")]
erros = len(registros) - len(ok)


def pct(p):
    if not lat:
        return 0
    k = max(0, min(len(lat) - 1, round(p / 100 * len(lat) + 0.5) - 1))
    return lat[k]


dist = Counter(r[3] for r in registros)
res = {
    "rotulo": a.rotulo,
    "inicio": inicio_txt,
    "concorrencia": a.concorrencia,
    "duracao_s": a.duracao,
    "total": len(registros),
    "vazao_rps": round(len(registros) / a.duracao, 1),
    "erros": erros,
    "erros_pct": round(100 * erros / max(1, len(registros)), 2),
    "media_ms": round(statistics.mean(lat), 1) if lat else 0,
    "p50_ms": pct(50), "p90_ms": pct(90), "p95_ms": pct(95), "p99_ms": pct(99),
    "max_ms": lat[-1] if lat else 0,
    "web1_pct": round(100 * dist.get("web1", 0) / max(1, len(registros)), 1),
    "web2_pct": round(100 * dist.get("web2", 0) / max(1, len(registros)), 1),
    "web3_pct": round(100 * dist.get("web3", 0) / max(1, len(registros)), 1),
}
print("\n=========== RESULTADO ===========")
for k, v in res.items():
    print(f"  {k:<13} {v}")
print("  status       ", dict(Counter(r[2] for r in registros)))

novo = not os.path.exists("resultados.csv")
with open("resultados.csv", "a", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(res))
    if novo:
        w.writeheader()
    w.writerow(res)
with open(f"bruto-{a.rotulo}.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["t_s", "latencia_ms", "status", "backend"])
    w.writerows(registros)

# p95 por janela de 5 s: mostra o tempo de reação do modo adaptativo
print("\n  p95 por janela de 5 s (ms):")
janelas = {}
for t, ms, _, _ in registros:
    janelas.setdefault(int(t // 5) * 5, []).append(ms)
print("  " + " | ".join(f"{k:>3}s:{sorted(v)[max(0, int(len(v) * .95) - 1)]:.0f}" for k, v in sorted(janelas.items())))
print(f"\nGravado: resultados.csv (resumo) e bruto-{a.rotulo}.csv (cada requisição)")
