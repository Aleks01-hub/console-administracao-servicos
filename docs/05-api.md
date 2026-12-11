# 05 · Contrato das interfaces

Duas camadas: **API do console** (navegador → Django) e **API do agente** (Django → `console-agent`). Todas as respostas são JSON com o campo `sucesso` (booleano) e, em erro, `erro` (texto sem detalhes internos, nunca traceback).

## 1. Convenções gerais

| Item | API do console | API do agente |
|---|---|---|
| Base | `https://console.empresa.test` (ou `https://192.168.100.10`) | `http://127.0.0.1:9001` (só loopback) |
| Autenticação | Cookie de sessão Django; POST exige cabeçalho `X-CSRFToken` | Cabeçalho `X-Agent-Token` (64 hex), comparado com `hmac.compare_digest`; `X-Console-Usuario` e `X-Console-Perfil` dizem quem pediu |
| Autorização | Perfil verificado a cada requisição (ver [matriz](04-arquitetura-e-dados.md#5-matriz-de-permissões-aplicada-no-backend-e-quando-cabe-no-agente)) | Listas permitidas de serviço, ação, operação e campos; matriz de perfis reaplicada (`autorizacao.py`, 403 `negado_pelo_agente`) |
| Formato de entrada | Leitura: `GET` com query string. Escrita: `POST` `multipart/form-data` ou `x-www-form-urlencoded` | `POST` com corpo JSON, máximo 10 000 bytes |
| Timeout | — | Chamada do Django: 15 s (serviços/config) e 30 s (DNS/DHCP); comandos internos 15–30 s |
| Idempotência | `tarefa_id` (UUID gerado pelo navegador) nas escritas DNS/DHCP | Escritas serializadas por `threading.Lock` |

### Códigos de resposta
| Código | Significado | Onde |
|---|---|---|
| 200 | Sucesso confirmado (ou repetição de tarefa já registrada, com `repetida: true`) | ambos |
| 400 | Entrada inválida: serviço/ação/op fora da lista, valor fora da faixa, nome/IP/MAC inválido, duplicidade, conflito | ambos |
| 401 | Sem sessão (console) / token inválido (agente) | ambos |
| 403 | Perfil insuficiente (console) / registro protegido (agente DNS) | ambos |
| 404 | Rota, registro, reserva ou versão inexistente | ambos |
| 405 | Método errado (consulta via POST, escrita via GET; agente só aceita POST) | ambos |
| 409 | Já existe operação EM_EXECUCAO no mesmo módulo (últimos 60 s) | console |
| 413 | Corpo maior que 10 kB | agente |
| 422 | Validador do serviço recusou (`named-checkzone`, `kea-dhcp4 -t`, `sshd -t`, `postfix check`, `doveconf -n`); versão válida mantida | agente |
| 500 | Ação executada mas não confirmada (estado diferente do esperado, recarga sem serial novo); rollback aplicado quando cabe | agente |
| 502 | Agente inacessível (conexão recusada) | console (`agent_client`) |
| 503 | Arquivo de configuração ausente | agente |
| 504 | Timeout: **resultado desconhecido**, a execução remota pode ter ocorrido; tarefa vai para DESCONHECIDO | console/agente |

### Comportamento em repetição e timeout
1. O navegador gera um `tarefa_id` por envio. Se o mesmo `tarefa_id` chegar de novo, o backend **não reaplica**: devolve `200` com `repetida: true`, `tarefa_estado` e a mensagem original. Isso vale também para dois envios simultâneos: a chave primária da tarefa decide qual executa e o outro recebe `repetida: true` (com `tarefa_estado: EM_EXECUCAO` se o primeiro ainda não terminou), sem erro de banco.
2. Uma segunda escrita no mesmo módulo enquanto outra está EM_EXECUCAO recebe `409`.
3. Em timeout (`504`, `timeout: true`), a tarefa fica DESCONHECIDO. O cliente deve **reconsultar** (`op=listar`/`status`) antes de repetir; nunca reenviar às cegas.
4. Para `/api/servico/controlar/` e `/api/servico/configurar/` (Sprint 1), cada chamada cria uma tarefa nova; a proteção contra repetição é a confirmação no frontend (o `tarefa_id` vindo do navegador não foi estendido a esses dois endpoints).

## 2. API do console (Django)

### 2.1 Autenticação e páginas
| Método | Rota | Perfil | Descrição |
|---|---|---|---|
| GET/POST | `/login/` | público | Formulário de login (`LoginView`); usuário autenticado é redirecionado |
| POST | `/logout/` | autenticado | Encerra a sessão, audita LOGOUT, redireciona ao login |
| GET | `/`, `/arquivos/`, `/email/`, `/ssh/`, `/dns/`, `/dhcp/` | autenticado | Páginas; sem sessão → redireciona ao login |
| GET | `/usuarios/` | ADMIN | Gestão de usuários |
| GET | `/auditoria/` | ADMIN (global), OPERADOR (próprias) | LEITOR → 403 auditado |

### 2.2 Serviços da base
| Método | Rota | Perfil | Parâmetros | Resposta de sucesso |
|---|---|---|---|---|
| GET | `/api/metricas/` | autenticado | — | métricas e estado dos serviços (Parte 1) |
| POST | `/api/servico/controlar/` | ADMIN, OPERADOR | `servico` ∈ {apache2, vsftpd, postfix, dovecot, ssh, named, kea-dhcp4-server}; `acao` ∈ {start, stop, restart, status} | `{"sucesso":true,"servico":"ssh","estado":"active","tarefa_id":"…","tarefa_estado":"CONCLUIDA"}` |
| GET | `/api/servico/configurar/?servico=X` | autenticado | `servico` ∈ {vsftpd, postfix, dovecot, ssh} | `{"chave":"MaxAuthTries","valor":"6","min":1,"max":10,"tem_backup":true}` |
| POST | `/api/servico/configurar/` | ADMIN | `servico`, `modo` ∈ {aplicar, restaurar}, `valor` (inteiro na faixa) | `{"sucesso":true,"mensagem":"MaxAuthTries: 6 -> 4 (estado após restart: active).","tarefa_id":"…"}` |

Faixas autorizadas: vsftpd `max_clients` 1–200; Postfix `message_size_limit` 1 048 576–104 857 600; Dovecot `mail_max_userip_connections` 1–100; OpenSSH `MaxAuthTries` 1–10.

### 2.3 FTP, e-mail e SSH (Parte 1)
| Método | Rota | Perfil | Parâmetros |
|---|---|---|---|
| GET | `/api/ftp/listar/` | autenticado | — |
| GET | `/api/ftp/baixar/` | autenticado | `nome` (só basename; caminhos são recusados) |
| POST | `/api/ftp/upload/` | ADMIN, OPERADOR | `arquivo` (multipart, limite de tamanho) |
| POST | `/api/ftp/remover/` | ADMIN, OPERADOR | `nome` |
| GET | `/api/email/ler/` | autenticado (caixa de teste atribuída) | — |
| POST | `/api/email/enviar/` | ADMIN, OPERADOR | `remetente`, `destinatario`, `assunto`, `corpo`, `senha` (obrigatória; autentica o remetente no IMAP antes do envio e grava a cópia em Enviados; não é registrada). Respostas: `400` sem senha, `401` senha errada (nada é enviado), `200` com `aviso` se a mensagem foi entregue mas a cópia em Enviados falhou |
| GET/POST | `/api/ssh/hostname/` | GET autenticado; POST ADMIN | `novo_nome` ou `acao=restaurar` |

### 2.4 DNS e DHCP (Sprint 2)
`GET /api/dns/?op=…` e `GET /api/dhcp/?op=…` para leitura; `POST /api/dns/` e `POST /api/dhcp/` para escrita. Campos aceitos (o resto é descartado):
- DNS: `id, nome, tipo, valor, ttl, versao, linhas`
- DHCP: `mac, mac_original, ip, hostname, versao, linhas`
- Escrita: `op`, `tarefa_id` (UUID), `csrfmiddlewaretoken`/`X-CSRFToken`.

| `op` | Método | Perfil | Módulo | Efeito |
|---|---|---|---|---|
| `status` | GET | autenticado | dns, dhcp | Estado da unidade, porta, escuta, latência TCP de saúde, zona/serial ou sub-rede/faixa, `coletado_em` |
| `listar` | GET | autenticado | dns: registros e serial · dhcp: reservas e concessões |
| `consultar` | GET | autenticado (auditado) | dns | `dig @127.0.0.1` de `nome`/`tipo` (PTR aceita IPv4); devolve `status_dns` (NOERROR/NXDOMAIN) e saída |
| `logs` | GET | autenticado | ambos | `journalctl -u <unidade> -n linhas` (5–200) |
| `versoes` | GET | autenticado | ambos | Até 30 versões com `id` e `motivo` |
| `validar` | GET | autenticado | dhcp | `kea-dhcp4 -t` da configuração atual |
| `criar` | POST | ADMIN, OPERADOR | ambos | Cria registro / reserva |
| `alterar` | POST | ADMIN, OPERADOR | ambos | DNS por `id`; DHCP por `mac_original` |
| `remover` | POST | ADMIN, OPERADOR | ambos | DNS por `id`; DHCP por `mac`/`mac_original` (com `aviso` sobre a concessão ativa) |
| `restaurar` | POST | ADMIN | ambos | Reaplica `versao` (`AAAAMMDD-HHMMSS-ffffff`) |

Exemplo (criar registro):
```http
POST /api/dns/ HTTP/1.1
X-CSRFToken: <token>
Content-Type: application/x-www-form-urlencoded

op=criar&tarefa_id=6f1c…&nome=intranet&tipo=A&valor=192.168.100.30&ttl=3600
```
```json
{"sucesso": true, "mensagem": "Zona recarregada. Serial publicado: 2026120301.",
 "serial": 2026120301, "versao_anterior": "20261203-230446-123456",
 "tarefa_id": "6f1c…", "tarefa_estado": "CONCLUIDA"}
```
Erros típicos: `400 {"erro":"O IP deve pertencer à rede do laboratório 192.168.100.0/24."}`, `403 {"erro":"Permissão insuficiente para esta operação."}`, `409 {"erro":"Já existe uma operação em execução neste módulo."}`.

Regras de validação DNS: tipos A, CNAME, MX, TXT; nome relativo (`[a-z0-9-]`, sem o sufixo da zona) ou `@`; TTL 60–86400; A dentro de 192.168.100.0/24 (sem rede/broadcast); MX `prioridade alvo`; TXT 1–255 imprimíveis sem aspas/barra; sem duplicidade; CNAME não coexiste com outro tipo nem no apex; `servidor` e `ns1` protegidos.

Regras de validação DHCP: MAC `aa:bb:cc:dd:ee:ff` unicast; IP na sub-rede, ≠ rede/broadcast, ≠ 192.168.100.10, fora de `.100–.150`; hostname válido; MAC e IP não reservados por outro; IP sem concessão ativa de outro MAC.

### 2.5 Laboratório virtual (Sprint 3)
| Método | Rota | Perfil | Descrição |
|---|---|---|---|
| GET | `/api/lab/catalogo/` | autenticado | Imagens e perfis |
| GET | `/api/lab/capacidade/` | autenticado | Capacidade do host, reservado, medido, cota do usuário |
| POST | `/api/lab/instancias/` | ADMIN, OPERADOR | `imagem`, `perfil`, `tarefa_id` → 202 com tarefa; 409/429 sem cota ou capacidade |
| GET | `/api/lab/instancias/` | autenticado | Instâncias do usuário (ADMIN vê todas) |
| GET | `/api/lab/tarefas/<id>/` | dono | Progresso: solicitada, em criação, iniciando, disponível, desligada, falha, em exclusão |
| POST | `/api/lab/reconciliar/` | ADMIN | Compara banco e inventário do host; adota clones pela `operacao_id`, devolve `ajustes` e `orfas` |

Página: `GET /lab/`. Códigos: `400` perfil/imagem inválidos; `403` sem permissão ou instância de outro usuário; `409` cota (1 por usuário) ou pool (512 MiB) esgotados; `429` host com menos de 150 MiB livres (nada é reservado); `503` agente do host não respondeu. Repetir o `tarefa_id` devolve `200 {"repetida": true}` sem novo clone. Os campos `ip`, `usuario` e `senha` só aparecem para o dono ou ADMIN com a instância em `DISPONIVEL` (depois do handshake RDP).
| POST | `/api/lab/instancias/<id>/acao/` | dono ou ADMIN | `acao` ∈ {iniciar, desligar, excluir} |

### 2.6 Balanceador (Sprint 4)
Página `GET /lb/`; API única `/api/lb/` com o campo `op`.

| Método | `op` | Perfil | Descrição |
|---|---|---|---|
| GET | `status` (polling 5 s), `ajustes`, `versoes` | autenticado | Backends, estado, peso, latência EWMA, erros, histórico de ajustes e versões; dado DESATUALIZADO após 3 ciclos sem medição |
| GET | `logs`, `validar` | autenticado (auditado) | Logs do HAProxy/controlador; `haproxy -c -f` |
| POST | `modo`, `falha`, `backend`, `zerar_contadores` | ADMIN, OPERADOR | Fixo/adaptativo (confirmado pelo controlador), atraso/erros num backend, iniciar/parar webN, zerar contadores |
| POST | `configurar`, `restaurar` | só ADMIN | Parâmetros do controlador (faixas validadas, versão anterior salva) e restauração |

Cada escrita cria `TarefaOperacao` com o `tarefa_id` do navegador (repetir não reaplica), bloqueia outra escrita concorrente no módulo e grava auditoria `LB_*`. Perfil sem permissão → 403 auditado como NEGADO.

## 3. API do agente local (`console-agent`)

Todas as rotas: `POST`, cabeçalho `X-Agent-Token`, corpo JSON ≤ 10 kB. `GET` → 405. Rota desconhecida → 404.

### 3.1 `POST /service`
Entrada: `{"servico": "<lista>", "acao": "start|stop|restart|status"}`.
Processo: valida listas → `systemctl <acao> <servico>` (timeout 30 s) → espera 1 s → `systemctl is-active` → sucesso só se o estado for `inactive` (stop) ou `active` (demais).
Saídas: `200 {"sucesso":true,"servico":"ssh","estado":"active"}` · `400` fora da lista · `500 {"sucesso":false,"estado":"failed","erro":"Ação restart não confirmada…"}` · `504 {"timeout":true,"erro":"Timeout: resultado desconhecido; reconsulte o estado."}`.

### 3.2 `POST /config`
Entrada: `{"servico":"vsftpd|postfix|dovecot|ssh","modo":"ler|aplicar|restaurar","valor":<int>}`.
Processo (aplicar): inteiro na faixa → copia o arquivo para `<arquivo>.console-n2.bak` → grava (troca atômica, preserva dono/modo; no `sshd_config`, antes do primeiro `Match`) → validador → restart → `is-active`. Falha → restaura a cópia e reinicia → `422`.
Saídas: `200` ler (`chave`, `valor`, `min`, `max`, `tem_backup`) · `200` aplicar/restaurar (`mensagem`) · `400` valor/modo inválido · `404` sem cópia para restaurar · `422` recusado e revertido.

### 3.3 `POST /dns` e `POST /dhcp`
Mesmas `op` da seção 2.4, recebidas já filtradas pelo Django. Respostas adicionais do agente:
- DNS escrita: `200 {"serial":…, "versao_anterior":…}` · `403` registro protegido · `422 {"validacao":"<saída do named-checkzone>"}` · `500` recarga não confirmada com rollback.
- DHCP escrita: `200 {"mensagem":"Configuração aplicada via config-reload (socket de controle)…", "versao_anterior":…}` · `422 {"validacao":"<saída do kea-dhcp4 -t>"}` · `500 {"logs":…}` Kea não voltou ativo, anterior restaurada.
- `503` quando um arquivo de estado/configuração não existe.

### 3.4 Agente VirtualBox (Sprint 3)
Escuta em `http://127.0.0.1:9101` no Windows; o Debian chama `http://10.0.2.2:9101` (NAT do VirtualBox). Todas as rotas são `POST` com JSON e cabeçalho `X-Agent-Token` (comparação em tempo constante); token errado → 401. Escritas passam por uma fila (uma por vez).

| Rota | Corpo | Faz |
|---|---|---|
| `/inventario` | `{}` | RAM/CPU medidas do host, instâncias `LAB-*` (estado, métricas `CPU/Load/User` e `RAM/Usage/Used`), outras VMs só com nome e ligada |
| `/catalogo` | `{}` | Conteúdo de `catalogo.json` (imagem, snapshot, SHA-256) |
| `/clonar` | `base` (id do catálogo), `nome` (`LAB-<usuario>-<n>`), `proprietario`, `operacao_id`, `perfil` | `clonevm --snapshot v1 --options link --register`; grava marcas `n2lab/*`. Mesmo `operacao_id` devolve a VM existente |
| `/configurar` | `uuid`, `vcpu` (1–2), `ram_mib` (192–1024), `hostname`, `senha` | `modifyvm` (CPU, RAM, MAC novo, rede interna `lab`, sem áudio/USB/clipboard) e DMI com hostname e senha |
| `/iniciar` | `uuid` | `startvm --type headless` |
| `/estado` | `uuid` | Estado, MAC e marcas |
| `/desligar` | `uuid`, `forcar` | Botão ACPI (ou `poweroff`) e espera o estado mudar |
| `/excluir` | `uuid`, `nome`, `proprietario` | Confere prefixo, marca `N2LAB`, nome e dono; desliga se preciso; `unregistervm --delete` |

O agente recusa `BASE-LINUX-v1`, `virtual-debian`, `virtual-ubuntu` e qualquer VM sem a marca do projeto.
