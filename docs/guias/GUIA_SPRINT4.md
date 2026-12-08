# Projeto Final N2 · Sprint 4: Incremento 4, Opção 11 (Balanceamento adaptativo)

Tudo desta sprint está em **um único script**: `instalar_sprint4.sh`. Ele extrai os arquivos em `/root/sprint4-arquivos/`, faz backup e instala. No fim, mostra um **RESUMO** de OK e FALHA, igual ao da Sprint 2.

## 0. Ordem para terminar hoje

| # | Onde | O que fazer | Tempo |
|---|---|---|---|
| 1 | Windows → Debian | Copiar o `instalar_sprint4.sh` para o Debian (scp, como na Sprint 2) | 5 min |
| 2 | Debian | `sudo bash instalar_sprint4.sh` e conferir o RESUMO | 10 min |
| 3 | Ubuntu (navegador) | Abrir `http://192.168.100.10:8080/lb/` e ver os 3 servidores UP | 5 min |
| 4 | Ubuntu (terminal) | Baixar o `carga.py` e rodar as 5 rodadas do experimento (seção 4) | 30 min |
| 5 | Ubuntu | Testes T-EXT-01 e T-EXT-02 com capturas de tela (seção 5) | 20 min |
| 6 | Docs | Colar a tabela de resultados, o ADR e o registro do serviço (seções 6 a 8) | 30 min |

```bash
# no Windows (PowerShell), na pasta onde baixou o script:
scp instalar_sprint4.sh aleks@192.168.100.10:~
# no Debian:
sudo bash ~/instalar_sprint4.sh
```

Se algum item der FALHA, me mande o RESUMO inteiro e as 20 últimas linhas do `journalctl` que o próprio item indica.

---

## 1. Arquitetura

```
Ubuntu 192.168.100.20                         Debian 192.168.100.10
───────────────────                           ─────────────────────────────────────────────────────────
navegador ──HTTP :8080──> Django (views_lb.py: perfil, tarefa, auditoria)
                                │ JSON + X-Agent-Token
                                ▼
                          console-agent 127.0.0.1:9001 (root) ── balanceador.py (rota /lb)
                                │ grava config.json / falhas.json, lê estado, socket runtime
                                ▼
carga.py ──HTTP :8088──> HAProxy fe_app ──> be_app ─┬─ web1 127.0.0.1:8081 ┐  lb-backend@webN
                          (health check /health) ├─ web2 127.0.0.1:8082 ├  (python, DynamicUser,
                                ▲                 └─ web3 127.0.0.1:8083 ┘   48 MB máx.)
                                │ set server be_app/webN weight X  (/run/haproxy/admin.sock)
                          lb-adaptativo (usuário lbctl, sem root)
                            sonda GET / em cada backend a cada 2 s → EWMA → peso
```

**Por que backends no próprio Debian:** cada VM tem uns 2 GB de RAM. Três processos Python leves (~15 MB cada) imitam três servidores de aplicação sem abrir outra VM. A limitação está registrada na seção 9.

### O que cada peça faz

| Peça | Arquivo / unidade | Função |
|---|---|---|
| Backends | `/opt/lb-lab/backend.py`, `lb-backend@web1..3` | Respondem `GET /` com o header `X-Backend: webN`. O `/health` nunca sofre atraso (lento não é o mesmo que morto). Leem a falha injetada de `/var/lib/lb-lab/falhas.json` |
| HAProxy | `/etc/haproxy/haproxy.cfg` | Entrada `:8088`, `roundrobin` ponderado, health check HTTP a cada 2 s (DOWN após 3 falhas, UP após 2 sucessos), `retries 2` + `option redispatch`. Estatísticas só em `127.0.0.1:8404` |
| Controlador | `/opt/lb-adaptativo/controlador.py`, `lb-adaptativo` | A cada ciclo, sonda cada backend e lê a taxa de 5xx do ciclo no HAProxy. Suaviza a latência com EWMA, calcula o peso e aplica pelo socket. Grava `estado.json` e `ajustes.log` em `/var/lib/lb-adaptativo/` |
| Configuração | `/etc/lb-adaptativo/config.json` | Modo (`fixo`/`adaptativo`) e parâmetros. Só o agente grava, com versão anterior em `/var/lib/console-agent/lb/versoes/` (guarda 30) |
| Agente | `/opt/console-agent/balanceador.py` | Rota `POST /lb`: lista permitida de operações, validação de faixa, verificação posterior |
| Console | `views_lb.py`, `lb.html`, rotas `/lb/` e `/api/lb/` | Tela com status em polling de 5 s, operações com confirmação, configuração (ADMIN), versões, histórico de ajustes e logs |

### Fórmula do peso (modo adaptativo)

```
latência_efetiva = latência_da_sonda (ou timeout, se falhar) + taxa_de_erro_5xx × timeout
EWMA            = α × latência_efetiva + (1 − α) × EWMA_anterior          (α = 0,5)
ref             = menor max(EWMA, piso) entre os servidores UP             (piso = 50 ms)
peso            = 100 × (ref / max(EWMA, piso)) ^ expoente                 (expoente = 2)
                  limitado a [peso_min = 1, 100]; só reaplica se mudar mais que a histerese (10 %)
```

- O **piso** evita trocar pesos por ruído: 2 ms contra 4 ms dá peso 100 nos dois.
- O **expoente 2** pune mais o servidor lento. Com web2 a 450 ms: (50/450)² × 100 ≈ 1.
- O **peso mínimo 1** mantém um fio de tráfego no lento. A sonda ativa continua medindo, então ele volta sozinho quando se recupera.
- A **taxa de erro** vem do próprio HAProxy (delta de `hrsp_5xx` e `eresp` por ciclo). Com pouco tráfego, ela decai 20 % por ciclo em vez de zerar de uma vez, o que evita oscilação.

---

## 2. Operações no console (`/lb/`)

| Operação | `op` | Perfis | Verificação posterior antes de mostrar sucesso |
|---|---|---|---|
| Ver status, servidores, pesos | `status` (polling 5 s) | todos | Dado marcado DESATUALIZADO se a medição tiver mais de 3 ciclos ou após 3 falhas de polling |
| Histórico de ajustes, versões | `ajustes`, `versoes` | todos | — |
| Logs, validar haproxy.cfg | `logs`, `validar` | todos (auditado) | `haproxy -c -f` |
| Modo fixo ou adaptativo | `modo` | ADMIN, OPERADOR | O controlador confirma que leu a nova config. No modo fixo, os pesos são conferidos no próprio HAProxy |
| Injetar atraso/erros num backend | `falha` | ADMIN, OPERADOR | Sonda direta no backend confirma o atraso |
| Iniciar/parar/reiniciar webN | `backend` | ADMIN, OPERADOR | `systemctl is-active` |
| Zerar contadores (nova rodada) | `zerar_contadores` | ADMIN, OPERADOR | Resposta vazia do socket |
| Parâmetros do controlador, pesos fixos | `configurar` | só ADMIN | Faixa validada, versão anterior salva, confirmação do controlador |
| Restaurar versão | `restaurar` | só ADMIN | Idem |

Cada escrita gera uma **TarefaOperacao** (UUID do navegador, então repetir não reaplica), bloqueia outra operação concorrente no módulo e grava **AuditoriaEvento** com usuário, ação, resultado, alvo, diff, duração e `correlacao_id`. Recusas por perfil ficam auditadas como `NEGADO`.

---

## 3. Conferências rápidas no Debian

```bash
systemctl is-active haproxy lb-adaptativo lb-backend@web1 lb-backend@web2 lb-backend@web3
for i in $(seq 9); do curl -s http://127.0.0.1:8088/; done          # alterna web1/web2/web3
echo "show stat" | sudo socat - /run/haproxy/admin.sock | cut -d, -f1,2,18,19 | grep be_app
sudo cat /var/lib/lb-adaptativo/estado.json | python3 -m json.tool | head -40
sudo journalctl -u lb-adaptativo -n 20 --no-pager                     # linhas "web2: peso 100 -> 1 ..."
sudo haproxy -c -f /etc/haproxy/haproxy.cfg
```

---

## 4. Roteiro do experimento (fixo × adaptativo)

**Hipótese:** com um backend lento (+400 ms), o round-robin de pesos fixos manda 1/3 das requisições para ele, e o p95 fica acima de 400 ms. O modo adaptativo detecta a lentidão em poucos ciclos (2 s cada), derruba o peso do lento para cerca de 1 % e traz o p95 para perto do normal, sem erros. Com 30 % de erros HTTP 500 num backend, o modo fixo entrega cerca de 10 % de erros ao cliente, e o adaptativo deve ficar abaixo de 1 %.

**Carga controlada:** `carga.py` no Ubuntu, 10 clientes simultâneos, 60 s por rodada, conexão nova por requisição, timeout de 5 s. É uma carga de **malha fechada**: cada cliente só manda a próxima requisição depois da resposta. Por isso a vazão também cai quando um backend fica lento, e isso entra na análise.

**Métricas:** latência média, p50, p90, p95, p99 e máxima; taxa de erros; vazão (req/s); distribuição por backend (header `X-Backend`). Do lado do servidor: pesos e `rtime` do HAProxy (tela do console) e `ajustes.log`.

### Preparação no Ubuntu

```bash
mkdir -p ~/sprint4 && cd ~/sprint4
wget http://192.168.100.10/sprint4/carga.py
curl -s http://192.168.100.10:8088/          # deve responder "Atendido por webN ..."
```

### Rodadas (console aberto no navegador do Ubuntu, logado como ADMIN ou OPERADOR)

Antes de **cada** rodada, clique em **Zerar contadores (nova rodada)**. Ao fim de cada uma, tire um print da tela `/lb/` (tabela de servidores) e do terminal.

| Rodada | No console (`/lb/`) | No Ubuntu |
|---|---|---|
| A · referência | Modo **Fixo**. Falha em web2: atraso 0, erros 0 | `python3 carga.py --rotulo A-fixo-normal -c 10 -d 60` |
| B · fixo com lento | Falha em web2: **atraso 400**, erros 0 | `python3 carga.py --rotulo B-fixo-web2-400ms -c 10 -d 60` |
| C · adaptativo com lento | Modo **Adaptativo** (espere uns 6 s: o peso de web2 cai para 1 a 2) | `python3 carga.py --rotulo C-adapt-web2-400ms -c 10 -d 60` |
| D · fixo com erros | Falha em web2: atraso 0, **erros 30**. Modo **Fixo** | `python3 carga.py --rotulo D-fixo-web2-30err -c 10 -d 60` |
| E · adaptativo com erros | Modo **Adaptativo** (espere uns 6 s) | `python3 carga.py --rotulo E-adapt-web2-30err -c 10 -d 60` |
| F · reação (opcional) | Modo Adaptativo, sem falha. **Durante** a carga, aos ~20 s, aplique atraso 400 em web2 | `python3 carga.py --rotulo F-reacao -c 10 -d 60`. A linha "p95 por janela de 5 s" mostra quantos segundos o controlador levou para reagir |
| G · queda (opcional) | Modo Adaptativo. Durante a carga, **Parar** web3; depois **Iniciar** | `python3 carga.py --rotulo G-queda-web3 -c 10 -d 60`. Mostra o health check tirando e devolvendo web3 |

No fim, remova a falha de web2. O arquivo `~/sprint4/resultados.csv` terá uma linha por rodada. Para ver a tabela no terminal:

```bash
cut -d, -f1,5,6,8,9,12,13,15,16,17 resultados.csv | column -ts,
```

### Tabela para o relatório (preencha com os números do laboratório)

| Rodada | Total req. | Vazão (req/s) | Erros % | Média (ms) | p95 (ms) | p99 (ms) | web1 % | web2 % | web3 % |
|---|---|---|---|---|---|---|---|---|---|
| A-fixo-normal | | | | | | | | | |
| B-fixo-web2-400ms | | | | | | | | | |
| C-adapt-web2-400ms | | | | | | | | | |
| D-fixo-web2-30err | | | | | | | | | |
| E-adapt-web2-30err | | | | | | | | | |

### Ensaio de desenvolvimento (NÃO é evidência do laboratório)

Rodei os mesmos cenários num Linux de teste, com o mesmo HAProxy, controlador e agente, e carga local (10 clientes, 25 s). Serve só para saber o que esperar. Na VM do laboratório os números absolutos serão menores, porque a rede e a CPU são outras.

| Rodada | Vazão (req/s) | Erros % | Média (ms) | p95 (ms) | p99 (ms) | web2 % |
|---|---|---|---|---|---|---|
| A-fixo-normal | 1807 | 0,00 | 5,5 | 13,0 | 16,2 | 33,3 |
| B-fixo-web2-400ms | 74 | 0,00 | 135,0 | 402,6 | 404,5 | 33,4 |
| C-adapt-web2-400ms | 1320 | 0,00 | 7,6 | 8,5 | 21,7 | 1,0 |
| D-fixo-web2-30err | 1797 | 9,91 | 5,6 | 12,7 | 15,7 | 33,3 |
| E-adapt-web2-30err | 1315 | 0,15 | 7,6 | 16,5 | 19,0 | 0,5 |

Leitura: com o backend lento, o adaptativo derrubou o p95 de ~403 ms para ~9 ms e multiplicou a vazão por ~18. Com 30 % de erros em web2, a taxa de erro no cliente caiu de ~10 % para 0,15 %. Na queda de um backend (web3 parado no meio da carga), o health check + `redispatch` tiraram web3 do pool com só 3 erros em ~19 mil requisições.

### Limites observados (escreva os do laboratório também)

- O adaptativo só reage depois de 1 a 3 ciclos (2 a 6 s). Picos mais curtos que isso não são corrigidos.
- O peso mínimo 1 é proposital: ~0,5 a 1 % das requisições ainda vão para o lento. Por isso o p99 e o máximo não caem a zero.
- Os backends são processos no mesmo Debian. O experimento comprova a lógica de distribuição e a reação, não a capacidade de servidores físicos separados.
- A carga sai de uma única VM cliente com 2 GB. Mais de ~20 clientes simultâneos passam a medir o limite do próprio Ubuntu.

---

## 5. Testes do enunciado

| ID | Passos | Esperado | Evidência |
|---|---|---|---|
| **T-EXT-01** | Logado como OPERADOR, aplicar atraso 400 ms em web2 e mudar para Adaptativo. No Ubuntu, `for i in $(seq 20); do curl -s http://192.168.100.10:8088/; done` | Quase todas as respostas vêm de web1/web3. Na tela, web2 aparece LENTO com peso 1 a 2. Na auditoria, `LB_FALHA` e `LB_MODO` com SUCESSO | Print da tela `/lb/`, print do terminal do Ubuntu e print da auditoria |
| **T-EXT-02** | (a) Como ADMIN, tentar configurar Alfa = 7: recusado, versão atual mantida. (b) Parar web3 pelo console: o HAProxy mostra DOWN em ~6 s e o tráfego segue em web1/web2. (c) Iniciar web3: volta UP em ~4 s. (d) Mudar um parâmetro e usar Restaurar | (a) "alfa fora da faixa 0.1–1.0". (b, c) estado na tabela + `ajustes.log`. (d) versão restaurada e confirmada pelo controlador | Prints + `sudo journalctl -u haproxy -n 20` mostrando "web3 is DOWN" e "is UP" |
| **T-SEG-LB** | Logado como LEITOR, tentar mudar o modo (os botões ficam escondidos; force com o DevTools ou com `curl` usando a sessão) e como OPERADOR tentar "Validar e aplicar" a configuração | 403 nos dois casos, auditados como `NEGADO` | Print da auditoria |

---

## 6. Registro do serviço exclusivo (seção 8.4)

| Campo | Conteúdo |
|---|---|
| Responsável | Alex (preencher nome completo e matrícula) |
| Categoria | 11 · Balanceamento adaptativo |
| Software | HAProxy (Debian 13) + controlador próprio `lb-adaptativo` (Python) |
| Problema | Um servidor de aplicação degradado (lento ou com erros, mas ainda "vivo") continua recebendo a mesma fatia de tráfego no balanceamento estático, e todos os usuários sentem. O health check só pega a falha total |
| Operações do console | Ver estado, latência, pesos e erros por servidor; alternar modo fixo/adaptativo; injetar falha controlada; iniciar/parar backends; configurar e restaurar parâmetros; consultar histórico de ajustes e logs |
| Recursos | ~80 MB de RAM no Debian existente; portas 8088 (entrada), 8081-8083 e 8404 (só locais) |
| Testes | T-EXT-01, T-EXT-02, T-SEG-LB e o experimento da seção 4 |
| Validação do professor | (data e forma da validação) |

---

## 7. ADR-04 · Serviço exclusivo: balanceamento adaptativo com HAProxy e controlador próprio

- **Contexto:** o incremento 4 pede um serviço exclusivo com experimento e comparação. O ambiente tem pouca RAM (2 GB por VM).
- **Alternativas:** (1) Nginx com `least_conn`: não ajusta pesos por latência sem módulo comercial. (2) HAProxy com `balance leastconn` sozinho: reage à fila, mas não a erro nem a latência medida. (3) Envoy com *outlier detection*: mais pesado e sem integração simples com o agente atual. (4) **HAProxy + controlador próprio pelo socket de runtime.**
- **Escolha:** opção 4.
- **Justificativa:** o HAProxy é leve e permite mudar pesos sem recarregar a configuração (`set server ... weight`). A lógica adaptativa (sonda ativa + erro passivo + EWMA + histerese) fica no nosso código, que é o que o enunciado avalia. Os backends no próprio Debian evitam mais VMs.
- **Consequências:** o controlador vira um ponto a monitorar. Se ele parar, os pesos ficam congelados no último valor, e o health check continua tirando servidores mortos. Os pesos de runtime se perdem num reload do HAProxy, mas o controlador os reaplica no ciclo seguinte. O socket `level admin` só é acessível a root e ao grupo `haproxy` (usuário técnico `lbctl`).

---

## 8. Rastreabilidade (para a tabela da seção 9.1)

| Requisito | Componente | Teste | Evidência |
|---|---|---|---|
| RF-LB-01 Distribuir requisições entre 3 servidores com health check | `haproxy.cfg` (be_app) | T-EXT-02 (b, c) | Prints + journal do haproxy |
| RF-LB-02 Detectar lentidão/erro e ajustar pesos | `controlador.py` | T-EXT-01, rodadas C e E | `ajustes.log`, tela `/lb/` |
| RF-LB-03 Alternar modo e configurar pelo console, com versão e restauração | `balanceador.py`, `views_lb.py` | T-EXT-02 (a, d) | Auditoria `LB_CONFIGURAR`/`LB_RESTAURAR` |
| RF-LB-04 Falha controlada para experimento | `balanceador.py` op `falha`/`backend` | Rodadas B a G | Auditoria `LB_FALHA`/`LB_BACKEND` |
| RNF-LB-01 Reagir em até 3 ciclos (≤ 6 s) | `controlador.py` | Rodada F | Linha "p95 por janela de 5 s" |
| RNF-LB-02 Controlador sem root, estatísticas só locais | unidades systemd | Conferir `ps -o user` e `ss -lnt` | Print |

---

## 9. Reverter tudo (se precisar)

```bash
sudo systemctl disable --now lb-adaptativo haproxy lb-backend@web1 lb-backend@web2 lb-backend@web3
BK=$(ls -d /root/backup-sprint4-* | head -1)        # o PRIMEIRO backup tem o estado de antes da Sprint 4
sudo cp -a $BK/agent.py /opt/console-agent/agent.py && sudo systemctl restart console-agent
cp -a $BK/urls.py ~/console-n2/console/urls.py
cp -a $BK/_redes_base.html ~/console-n2/console/templates/console/_redes_base.html
```

## 10. Problemas comuns

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| "Porta 8088 ocupada" no passo 1 | Outro serviço na porta | `sudo ss -lntp | grep 8088` e me mande a linha |
| Controlador ativo, mas "socket indisponível" | `lbctl` fora do grupo `haproxy` ou socket com outro dono | `ls -l /run/haproxy/admin.sock` (deve ser `root haproxy 660`) e `id lbctl` |
| Tela mostra DESATUALIZADA | Controlador parado ou travado | `sudo systemctl restart lb-adaptativo; sudo journalctl -u lb-adaptativo -n 20` |
| Ubuntu não alcança `:8088` | HAProxy não subiu no IP interno | `sudo ss -lntp | grep 8088` precisa mostrar `192.168.100.10:8088` |
| Mudar o modo dá "resultado desconhecido" | O controlador não confirmou em ~9 s | Reconsulte a tela. A config já foi gravada; veja o journal do `lb-adaptativo` |
