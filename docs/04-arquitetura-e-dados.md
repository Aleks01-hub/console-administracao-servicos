# 04 · Arquitetura, dados e segurança

## 1. Componentes

```mermaid
flowchart LR
  subgraph NAV["Navegador (Ubuntu) · zona não confiável"]
    FE["Frontend<br/>templates Django + JS<br/>(polling 5 s, confirmação de ações)"]
  end
  subgraph WEB["Debian · usuário aleks (sem root)"]
    BE["Backend Django<br/>console/views.py · views_redes.py<br/>decorators.py (perfil)<br/>agent_client.py"]
    DB[("SQLite db.sqlite3<br/>auth_user, auth_group<br/>AuditoriaEvento<br/>TarefaOperacao")]
  end
  subgraph PRIV["Debian · root, só 127.0.0.1"]
    AG["console-agent (agent.py)<br/>/service /config /dns /dhcp<br/>redes.py"]
  end
  subgraph SRV["Serviços gerenciados"]
    N1["apache2 · vsftpd · postfix · dovecot · ssh"]
    BIND["BIND 9 (named)"]
    KEA["Kea DHCPv4"]
    HAP["HAProxy [Sprint 4]"]
  end
  subgraph HOSTF["Host físico · usuário alexs"]
    AGV["Agente VirtualBox (Node, 127.0.0.1:9101)<br/>VBoxManage"]
    VMS["VMs LAB-*"]
  end
  FE -- "HTTP(S), cookie de sessão + CSRF" --> BE
  BE -- ORM parametrizado --> DB
  BE -- "HTTP JSON + X-Agent-Token, timeout 15–30 s" --> AG
  BE -. "FTP 21 · SMTP 25 · IMAP 143" .-> N1
  AG -- "systemctl, validadores, rndc" --> N1
  AG --> BIND
  AG -- "socket unix de controle" --> KEA
  AG -- "Runtime API [4]" --> HAP
  BE -- "HTTP + token via NAT 10.0.2.2:9101 [3]" --> AGV
  AGV --> VMS
```

| Componente | Responsabilidade | Tecnologia |
|---|---|---|
| Frontend | Sessão, apresentação, confirmação de ações (servidor, serviço, consequência), polling, estados de feedback | Templates Django, CSS próprio, JavaScript sem framework |
| Backend / API | Autenticação, autorização por perfil e recurso a cada requisição, validação de entrada, registro da tarefa e da auditoria antes/depois da execução, idempotência | Django 6.1.2 sob gunicorn 27.0.1, Python 3.13.5 |
| Persistência | Usuários, grupos, auditoria e tarefas | SQLite 3 ([ADR-004](adr/ADR-004-django-sqlite.md)) |
| Executor (agente local) | Fila implícita (lock por módulo), limites, validação final, execução com privilégio, verificação posterior e reconciliação | `http.server` da biblioteca padrão, Python 3, systemd ([ADR-001](adr/ADR-001-comunicacao-agente-local.md)) |
| Adaptador DNS | Gera zonas a partir do estado JSON, valida, versiona, recarrega, confere serial | `redes.py` + BIND 9 ([ADR-002](adr/ADR-002-dns-bind-fonte-da-verdade.md)) |
| Adaptador DHCP | Edita JSON do Kea, valida, versiona, recarrega, lê concessões | `redes.py` + Kea DHCPv4 ([ADR-003](adr/ADR-003-dhcp-kea.md)) |
| Agente VirtualBox | Inventário, clonagem, configuração, início, consulta, desligamento e exclusão de instâncias autorizadas | Node.js no Windows, `127.0.0.1:9101`, `VBoxManage` 7.2 via `execFile` sem shell ([ADR-005](adr/ADR-005-provisionamento-vms.md)) |
| Balanceador | Distribuição e ajuste adaptativo de pesos | HAProxy 3.0.11 + controlador `lb-adaptativo` (Python, usuário `lbctl`) ([ADR-006](adr/ADR-006-servico-exclusivo-balanceamento.md)) |

## 2. Implantação e fronteiras de confiança

```mermaid
flowchart TB
  subgraph Z0["Zona 0 · rede interna (cliente)"]
    U["Ubuntu / navegador"]
  end
  subgraph Z1["Zona 1 · aplicação web (usuário aleks)"]
    G["Apache TLS :443 → Django/gunicorn 127.0.0.1:8001"]
    S[("db.sqlite3 (0600)")]
  end
  subgraph Z2["Zona 2 · privilegiada (root, loopback)"]
    A["console-agent :9001"]
    T["/opt/console-agent/token.key"]
  end
  subgraph Z3["Zona 3 · host físico"]
    V["Agente VirtualBox"]
  end
  U -- "fronteira 1: sessão + CSRF + perfil" --> G
  G -- "fronteira 2: token + lista permitida" --> A
  G -- "fronteira 3: token + loopback do host (via NAT)" --> V
```

- **Fronteira 1 (navegador → backend):** nada que vem do navegador é confiável; o backend refaz a autorização a cada requisição (esconder botão não é controle) e descarta campos não previstos (`CAMPOS` em `views_redes.py`).
- **Fronteira 2 (backend → agente):** o agente não confia no backend para validar; repete a validação de serviço, ação, faixa, nome, IP e MAC. Escuta só em 127.0.0.1, exige token comparado em tempo constante (`hmac.compare_digest`), limita o corpo a 10 kB e nunca devolve traceback.
- **Fronteira 3 (backend → host):** mesmo contrato (JSON + `X-Agent-Token`). O agente escuta só no loopback do Windows; o Debian chega a ele pela NAT do VirtualBox (`10.0.2.2:9101`), que não é alcançável da rede física nem da rede interna `lab`.

## 3. Fluxo de uma alteração

```mermaid
sequenceDiagram
  participant N as Navegador
  participant D as Django
  participant BD as SQLite
  participant A as Agente
  participant S as Serviço
  N->>D: POST /api/dns/ op=criar, tarefa_id=UUID, CSRF
  D->>D: sessão? perfil ADMIN/OPERADOR? op permitida?
  alt perfil insuficiente
    D->>BD: AuditoriaEvento NEGADO
    D-->>N: 403
  end
  D->>BD: tarefa_id já existe? → devolve a existente (repetida)
  D->>BD: há tarefa EM_EXECUCAO no módulo (<60 s)? → 409
  D->>BD: TarefaOperacao EM_EXECUCAO
  D->>A: POST /dns {op, nome, tipo, valor, ttl} + token (timeout 30 s)
  A->>A: valida, gera candidato, named-checkzone
  A->>A: salva versão anterior, troca atômica
  A->>S: rndc reload
  A->>S: dig @127.0.0.1 SOA (serial novo?)
  alt confirmado
    A-->>D: 200 sucesso, serial
  else não confirmado
    A->>A: rollback para a versão salva
    A-->>D: 500 erro
  end
  D->>BD: tarefa CONCLUIDA/FALHA/DESCONHECIDO (timeout) + duração
  D->>BD: AuditoriaEvento com correlacao_id = tarefa.id
  D-->>N: resposta + tarefa_id + tarefa_estado
```

## 4. Modelo de dados

### 4.1 Dados da aplicação (SQLite, migrações Django)

```mermaid
erDiagram
  auth_user ||--o{ auth_user_groups : pertence
  auth_group ||--o{ auth_user_groups : agrupa
  auth_user ||..o{ AuditoriaEvento : "usuario (texto)"
  auth_user ||..o{ TarefaOperacao : "usuario (texto)"
  TarefaOperacao ||..o{ AuditoriaEvento : "id = correlacao_id"
  auth_user {
    int id PK
    string username
    string password "hash PBKDF2"
    bool is_superuser
  }
  auth_group {
    int id PK
    string name "ADMIN | OPERADOR | LEITOR"
  }
  AuditoriaEvento {
    int id PK
    string correlacao_id "UUID, indexado"
    string usuario
    string perfil
    string recurso
    string acao
    string resultado "SUCESSO|FALHA|NEGADO|DESCONHECIDO"
    text detalhes "sanitizado, max 1000"
    datetime criado_em
  }
  TarefaOperacao {
    uuid id PK
    string usuario
    string servidor "192.168.100.10"
    string recurso
    string acao
    string estado "SOLICITADA|EM_EXECUCAO|CONCLUIDA|FALHA|DESCONHECIDO"
    text mensagem
    datetime criada_em
    datetime atualizada_em
  }
```

- `usuario` é gravado como texto (e não chave estrangeira) de propósito: a trilha continua legível mesmo se o usuário for removido.
- Migrações: `console/migrations/0001_initial.py` (AuditoriaEvento, TarefaOperacao). Sprint 3 acrescentou `0002_labcontrole_labinstancia`: `LabControle(seq)` (linha travada para serializar a admissão) e `LabInstancia(id, operacao_id único, nome único, hostname, proprietario, imagem, perfil, vcpu, ram_mib, senha, vm_uuid, mac, ip, estado, reserva_ativa, mensagem, criada_em, atualizada_em, disponivel_em)`. Imagens e perfis ficam no `catalogo.json` do agente e no código (P1/P2); a reserva é o campo `reserva_ativa` e a cota é uma constante (1 instância por usuário). A Sprint 4 não acrescentou tabelas: versões e histórico de ajustes do balanceador ficam no diretório de estado do controlador (`/var/lib/lb-adaptativo`), e as operações usam `TarefaOperacao` e `AuditoriaEvento`.
- Reversão de versão: migrações novas só acrescentam tabelas; voltar o código para uma tag anterior mantém o banco compatível (tabelas extras são ignoradas). Antes de qualquer `migrate`, copiar `db.sqlite3` (ver [08](08-implantacao-e-operacao.md)).

### 4.2 Configurações dos servidores (fora do banco, no Debian)

| Dado | Local | Dono/modo | Versões |
|---|---|---|---|
| Estado do DNS (fonte da verdade) | `/var/lib/console-agent/dns/registros.json` | root, 0600 | `/var/lib/console-agent/dns/versoes/<AAAAMMDD-HHMMSS-us>/` (estado + zonas + `motivo.txt`) |
| Zonas geradas | `/etc/bind/zones/db.empresa.test`, `db.192.168.100` | root:bind, 0644 | idem |
| Configuração do Kea | `/etc/kea/kea-dhcp4.conf` | preservado do pacote | `/var/lib/console-agent/dhcp/versoes/<id>/` |
| Configurações da base | `vsftpd.conf`, `main.cf`, `20-imap.conf`, `sshd_config` | originais | cópia única `<arquivo>.console-n2.bak` |

### 4.3 Concessões DHCP (dado do serviço, não da aplicação)
Ficam no memfile do Kea, `/var/lib/kea/kea-leases4.csv` (e `.1`/`.2` do LFC). O console só lê; a linha mais recente de cada endereço é a vigente. Reserva (configuração) ≠ concessão (estado do serviço) ≠ renovação (evento do cliente).

### 4.4 Retenção
| Dado | Retenção | Observação |
|---|---|---|
| AuditoriaEvento | 180 dias | Expurgo só por `python manage.py expurgar_auditoria` no Debian (o gatilho recusa apagar eventos mais novos); o expurgo gera um evento EXPURGO; nenhuma rota do painel edita ou apaga |
| TarefaOperacao | 180 dias | |
| Versões DNS/DHCP | 30 mais recentes listadas; pasta mantida até limpeza manual | |
| Logs dos serviços | Política do journald do Debian | Lidos pelo agente, no máximo 200 linhas |

## 5. Matriz de permissões (aplicada no backend e, quando cabe, no agente)

| Ação | ADMIN | OPERADOR | LEITOR | Onde é verificado |
|---|---|---|---|---|
| Consultar métricas, estados e logs | Sim | Sim | Sim | `api_login_required` |
| Iniciar/parar/reiniciar serviços | Sim | Sim | Não (403) | `api_write_required` + lista `SERVICOS_PAINEL`; agente (`autorizacao.py`). Parar o Apache é recusado para todos (hospeda o console) |
| Enviar arquivo FTP / e-mail de teste | Sim | Sim | Não | `api_write_required` |
| Alterar configuração de serviço | Sim | Não | Não | `api_configurar_servico` (checagem ADMIN) |
| Criar/alterar/remover registro DNS e reserva DHCP | Sim | Sim (tarefa permitida) | Não | `views_redes._api_modulo` |
| Restaurar versão DNS/DHCP | Sim | Não | Não | `views_redes._api_modulo` (`OPS_ADMIN`) |
| Criar usuários e atribuir perfis | Sim | Não (403) | Não (403) | `views_usuarios.pagina_usuarios` (tela Usuários) |
| Consultar auditoria | Global | Próprias ações | Não | `pagina_auditoria` |
| Solicitar/usar desktop virtual | Sim (vê todas) | Sim (cota 1) | Não (403) | `views_lab._solicitar` / `api_acao` + agente confere marca `N2LAB` e proprietário |
| Alterar pesos/drenar backend do balanceador | Sim | Sim (permitido) | Não | `views_lb.api_lb` (`OPS_OPERACAO`); configurar/restaurar só ADMIN; agente (`autorizacao.py`) |

O perfil é derivado por `_perfil_user`: superusuário ou grupo ADMIN → ADMIN; grupo OPERADOR → OPERADOR; demais → LEITOR.

**No agente:** o backend envia `X-Console-Usuario` e `X-Console-Perfil` em cada chamada e o `console-agent` reaplica esta matriz (`infra/console-agent/autorizacao.py`): consultas para qualquer perfil, escritas só ADMIN/OPERADOR, configuração, hostname e restaurações só ADMIN. Sem o cabeçalho o pedido vale como LEITOR. O token continua sendo a autenticação do backend; a checagem no agente protege contra um defeito do backend e deixa o usuário registrado no journal do agente. Não há atribuição de servidor por operador: o console controla um único servidor (192.168.100.10), então "servidor atribuído" é sempre esse.

## 6. Auditoria

- **Eventos registrados:** LOGIN, LOGOUT (sinais do Django), ACESSO_PAGINA (DNS, DHCP, LB, Lab, auditoria e usuários negados), CONSULTA explícita de DNS, exportação CSV, toda escrita (`<MODULO>_<OP>`, `SERVICE_<ACAO>`, `CONFIG_<MODO>`, `LB_*`, `LAB_*`), `FTP_UPLOAD/DOWNLOAD/REMOVER`, `EMAIL_ENVIAR/LER`, `HOSTNAME_ALTERAR` e `USUARIO_*`, com sucesso, falha ou negação. Polling de status não é auditado, para não afogar a trilha.
- **Campos:** usuário, perfil, recurso, ação, instante (`criado_em`), resultado, `correlacao_id` (igual ao `id` da tarefa) e `detalhes` com o alvo sanitizado e a duração.
- **Nunca registrado:** senhas, token do agente, chaves, corpo de mensagens de e-mail.
- **Proteção:** nenhuma view altera ou exclui `AuditoriaEvento` e o modelo não é registrado no `/admin/`; `save()`/`delete()` do modelo recusam alteração e exclusão; os gatilhos `auditoria_sem_update` e `auditoria_sem_delete` (migração `0003`) fazem o SQLite recusar `UPDATE` e `DELETE` diretos, salvo a exclusão de eventos com mais de 180 dias pelo comando `python manage.py expurgar_auditoria` (que registra um evento EXPURGO). O banco é `0600` do usuário da aplicação. **Esta proteção não torna o registro inviolável** por quem administra o banco ou o sistema operacional: quem tem o arquivo pode remover os gatilhos.

## 7. Segredos

| Segredo | Onde fica | Quem lê | No Git? |
|---|---|---|---|
| `SECRET_KEY` do Django e senhas de teste | `~/console-n2/.env` | Django | Não (`.env.example` com valores fictícios) |
| Token do agente | `/opt/console-agent/token.key` (gerado com `openssl rand -hex 32`) | agente (root) e Django (grupo `aleks`) | Não |
| Token do agente VirtualBox | `agente-vbox	oken.key` no Windows; `/etc/console-lab/agente.key` no Debian (root:aleks 640) | | Não |
| Certificado/chave TLS | `/etc/ssl/private/` (certificado próprio CN `console.empresa.test`, válido até 2029; só root lê) | Apache | Não |
| Credenciais das instâncias LAB | Geradas pelo console a cada criação, gravadas no DMI da VM e mostradas só ao proprietário (ou ADMIN) depois do teste RDP | | Não |

Se algum segredo entrar no histórico, revogar e trocar; apagar o arquivo depois não resolve.

## 8. Recuperação

| Situação | Mecanismo |
|---|---|
| SSH parado | O console fala com o agente por HTTP em loopback, não por SSH; Iniciar SSH pelo painel funciona com o SSH parado. Contingência: console da VM |
| Apache parado (quando hospedar o console após a 2.5) | Agente independe do Apache; o console-agent deveria religar o Apache 90 s depois de ele ser parado pelo painel, mas no teste de 2026-12-04 isso não aconteceu (o console ficou fora do ar por mais de 3 min); contingência manual pelo console da VM: `sudo systemctl start apache2`. Pendência: corrigir o religamento ou bloquear o Parar do Apache no painel |
| Agente indisponível | Painel mostra "desconhecido"; `systemctl restart console-agent` (Restart=on-failure na unidade) |
| Configuração inválida | Recusada antes da troca; a válida permanece |
| Recarga não confirmada | Rollback automático para a versão salva (DNS e Kea) |
| Timeout | Tarefa DESCONHECIDO; reconsultar estado antes de repetir |
| Provisionamento incompleto | Falha limpa o clone parcial e libera a reserva; botão Reconciliar (ADMIN) compara o banco com o inventário do agente, adota clones pela `operacao_id` e lista VMs órfãs |
