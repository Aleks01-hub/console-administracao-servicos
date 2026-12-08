# Sprint 4 · Experimento fixo × adaptativo (laboratório, 04/12/2026)

Ambiente: Debian 13 (servidor-n2-teste, 2 vCPU, 2 GB) com HAProxy :8088 + web1–3; cliente Ubuntu 192.168.100.20 (carga.py, 10 clientes, 60 s por rodada, conexão nova por requisição, timeout 5 s). PC hospedeiro com 5,7 GB de RAM, VirtualBox sobre Hyper-V.
Falhas e modos aplicados pelo agente (/lb) em horário sincronizado; contadores zerados antes de cada rodada.

| Rodada | Total req. | Vazão (req/s) | Erros % | Média (ms) | p95 (ms) | p99 (ms) | web1 % | web2 % | web3 % |
|---|---|---|---|---|---|---|---|---|---|
| A-fixo-normal | 9319 | 155,3 | 0,43 | 69,5 | 84,7 | 152,4 | 33,2 | 33,2 | 33,2 |
| B-fixo-web2-400ms | 4508 | 75,1 | 0,00 | 133,4 | 415,0 | 448,6 | 33,3 | 33,3 | 33,3 |
| C-adapt-web2-400ms | 8978 | 149,6 | 0,00 | 66,7 | 120,4 | 436,2 | 47,2 | 2,2 | 50,6 |
| D-fixo-web2-30err | 11574 | 192,9 | 8,83 | 51,7 | 90,0 | 166,4 | 35,0 | 30,1 | 35,0 |
| E-adapt-web2-30err | 8424 | 140,4 | 0,87 | 71,0 | 135,2 | 268,5 | 47,1 | 2,7 | 50,2 |

## Leitura
- Backend lento (+400 ms em web2): o adaptativo derrubou o p95 de 415 ms para 120 ms e dobrou a vazão (75 → 150 req/s). A fatia de web2 caiu de 33 % para 2,2 %. O p99 continua alto (436 ms) porque o peso mínimo mantém ~1–2 % das requisições no lento.
- 30 % de erros em web2: a taxa de erros no cliente caiu de 8,83 % para 0,87 % (cerca de 10×). A fatia de web2 caiu para 2,7 %.

## Limites observados no laboratório
- Rodada A teve 40 timeouts (0,43 %), todos entre 45 s e 60 s (p95 por janela ≈ 5 s): uma pausa de ~15 s do ambiente, sem falha injetada. Coincide com a RAM do PC hospedeiro no limite (≈ 0,1 GB livre com as duas VMs ligadas).
- Os números absolutos são bem menores que no ensaio de desenvolvimento por causa da CPU/RAM das VMs e do Hyper-V.
- Rodadas F (reação) e G (queda) não foram executadas.

Evidências: resultados-tabela.png, rodada-A.png, rodada-E.png; no Ubuntu ~/sprint4/resultados.csv e bruto-*.csv; no Debian ~/sprint4-evid/status-*.json e ajustes.json.
