# 07 · Plano e resultados dos testes

## 1. Estratégia

| Nível | Objetivo | Ferramenta | Situação |
|---|---|---|---|
| Unitário / automatizado | Validação (DNS, DHCP, faixas de configuração) e autorização (401/403) | `python manage.py test console`; testes do `redes.py` com BIND real fora das VMs | Validações do `redes.py` exercitadas com BIND 9 real antes da implantação; suíte Django `python manage.py test console`: 24 testes OK em 2026-12-10 (idempotência, e-mail, usuários, estados de serviço, bloqueio do Apache, FTP, auditoria só-inserção e matriz do agente; com mocks do agente, FTP, SMTP e IMAP) |
| Integração | Console → agente → serviço real | Navegador no Ubuntu + `curl` no Debian | Executado (Sprint 2) |
| Ponta a ponta | Ação no painel com efeito observado no cliente | Ubuntu: `dig`, `getent`, `curl`, `networkctl`, `resolvectl` | Executado (Sprint 2) |
| Regressão | Base da N1 preservada | T-BASE | Executado (HTTP, FTP, SSH, ciclo de vida, e-mail; ver §3) |

**Ambiente de todos os testes desta versão:** VirtualBox 7.2.x no host Windows; Debian 13 `servidor-n2-teste` 192.168.100.10 (`enp0s8`); Ubuntu 26.04 `virtual-ubuntu` 192.168.100.20 (`enp0s3`, MAC 08:00:27:2a:65:0c); console em `https://console.empresa.test` (HTTPS desde a Sprint 2.5; os testes de 2026-12-04 da Sprint 2 ainda usaram `http://192.168.100.10:8080`, que foi desativado). Horários das evidências em UTC (terminal) e em horário local UTC−3 (tela de auditoria).

**Versão:** os rótulos `sprint-X` dizem em que sprint o teste passou; o histórico de desenvolvimento até 2026-12-08 ficou no repositório local e entrou no GitHub consolidado no commit `360f135` ("importar baseline"); a partir daí cada mudança tem commit próprio. A versão avaliada é a tag `entrega-final-n2`.

## 2. Resumo

| ID | Requisitos | Resultado | Data (UTC) | Evidência |
|---|---|---|---|---|
| T-BASE | RF-SVC-01/02, RF-FTP-01, RF-MAIL-01, RF-SSH-01 | Passou (FTP, SSH, ciclo de vida, e-mail) | 2026-12-04; e-mail 2026-12-06 18:09–18:15 | `evidencias/sprint2/debian-corrigir2.png`, `evidencias/email/T-BASE-email-*.png` (3) |
| T-DNS-01 | RF-DNS-01, 05, 06, RF-AUD-01 | **Passou** | 2026-12-04 02:19 | `T-DNS-01-console-intranet.png`, `T-DNS-01-ubuntu-dig.png`, `T-SEG-auditoria-2.png` |
| T-DNS-04 | RF-TAR-01 | **Passou** após a correção de 2026-12-06 (antes, o envio simultâneo dava erro de banco) | 2026-12-06 15:38 (defeito) e 21:26 (reteste) | `T-DNS-04-idempotencia-mesmo-tarefa_id.png`, `T-DNS-04-reteste-apos-correcao.png`, `.log`, `console/tests.py` |
| T-DNS-02 | RF-DNS-02, 03, 04 | **Passou** | 2026-12-04 02:36–02:37 | `T-DNS-02-site-restaurado.png`, `T-DNS-02-ubuntu-dig.png`, `T-DNS-03-registro-duplicado.png` |
| Aceitação 8.1 | RF-DNS-06, consultas do PDF | **Passou** | 2026-12-04 01:57 | `T-DNS-ubuntu-consultas.png` |
| T-DHCP-01 | RF-DHCP-01, 02, 06 | **Passou** | 2026-12-04 01:51; tela de concessões 2026-12-06 15:31 | `T-DHCP-01-tcpdump-debian.png`, `ubuntu-migracao-dhcp.png`, `T-DHCP-01-concessao-ubuntu-console.png` |
| T-DHCP-02 | RF-DHCP-03, 04, 07 | **Passou** | 2026-12-04 02:44 | `T-DHCP-02-renovacao.png`, `T-SEG-auditoria-2.png`, `T-DHCP-02-recusa-*.png` (3), `T-DHCP-02-reserva-removida-aviso.png` |
| T-SEG | RF-AUT-02, RF-AUD-02 | **Passou** | 2026-12-04 02:11–02:24 | `T-SEG-auditoria-1.png` |
| T-AUD | RF-AUD-01 | **Passou** (trilha preservada após logout/login do admin) | 2026-12-04 02:24 | `T-SEG-auditoria-1.png`, `T-SEG-auditoria-2.png` |
| T-VDI-01 | RF-VDI-01, 03, 04, 08 | **Passou** (RDP pelo Ubuntu, P2 com `nproc` = 2) | 2026-12-04 e 2026-12-10 | `evidencias/sprint3/e2e.log`, `T-VDI-01-rdp-lab-admin-1.png`, `T-VDI-01-*` |
| T-VDI-02 | RF-VDI-02, 06 | **Passou** | 2026-12-04 | `evidencias/sprint3/e2e.log` |
| T-VDI-03 | RF-VDI-06 | **Passou após correção** (1ª rodada achou clone órfão; reteste adotou e removeu) | 2026-12-10 | `evidencias/sprint3/T-VDI-03-*` |
| T-VDI-04 | RF-VDI-05, 07 | **Passou** (só a `LAB-*` sumiu do `VBoxManage list vms`) | 2026-12-04 e 2026-12-10 | `evidencias/sprint3/e2e.log`, `T-VDI-04-vms-antes.txt`, `T-VDI-04-vms-depois.txt` |
| T-EXT-01/02 | RF-EXT-* | **Passou** (experimento e falha controlada com reteste) | T-EXT-01 2026-12-04; T-EXT-02 2026-12-06 15:20–15:28 | `sprint4/evidencias/`, `evidencias/sprint4/T-EXT-02/` (16) |
| T-DEP | RNF-REP-01 | **Passou** para a aplicação; serviços do Debian não reinstalados do zero | 2026-12-07 | [08 §5](08-implantacao-e-operacao.md) |

## 3. Casos detalhados

### T-DNS-01 · Criar registro pelo console e consultar do Ubuntu
- **Requisitos:** RF-DNS-01, RF-DNS-05, RF-DNS-06, RF-AUD-01.
- **Preparação:** `named` ativo; Ubuntu usando o DNS entregue pelo DHCP; linha de teste removida do `/etc/hosts`; `resolvectl flush-caches`.
- **Passos:** 1) como `admin`, criar `intranet A 192.168.100.30 TTL 3600` na tela DNS; 2) no Ubuntu: `dig @192.168.100.10 intranet.empresa.test A +noall +answer`, `getent hosts intranet.empresa.test`, `dig @192.168.100.10 -x 192.168.100.30 +noall +answer`, `dig @192.168.100.10 empresa.test SOA +short`; 3) conferir a auditoria.
- **Esperado:** resposta A com o IP; `getent` resolve; PTR gerado; serial maior que o anterior (2026120300); evento DNS_CRIAR SUCESSO.
- **Obtido:** `intranet.empresa.test. 3600 IN A 192.168.100.30`; `getent` → `192.168.100.30 intranet.empresa.test`; `30.100.168.192.in-addr.arpa. 3600 IN PTR intranet.empresa.test.`; SOA serial **2026120301**. Auditoria: `admin ADMIN dns DNS_CRIAR SUCESSO … Serial publicado: 2026120301 | duracao=0.3s`.
- **Resultado:** Passou.

### T-DNS-02 · Nome inexistente, entrada inválida e restauração
- **Requisitos:** RF-DNS-02, RF-DNS-03, RF-DNS-04.
- **Passos:** 1) `dig @192.168.100.10 inexistente.empresa.test A` sem `+short`; 2) no console tentar `teste A 8.8.8.8` e `site CNAME …` (conflito com o A existente); 3) remover `site`, consultar no Ubuntu; 4) como ADMIN restaurar a versão anterior; 5) consultar de novo.
- **Esperado:** NXDOMAIN no cabeçalho; entradas inválidas recusadas sem alterar a zona; `site` some e volta após restauração com serial novo.
- **Obtido:** `status: NXDOMAIN` no cabeçalho; `teste` (8.8.8.8) recusado e continua NXDOMAIN; após restauração a tela mostra "Zona recarregada. Serial publicado: 2026120303. [tarefa ff4a8d86 · CONCLUIDA]" e o Ubuntu resolve `site.empresa.test. 3600 IN A 192.168.100.10` com SOA 2026120303 e `getent` → `192.168.100.10 site.empresa.test`.
- **Duplicidade (2026-12-04):** criar de novo `teste A 192.168.100.50` → "Registro duplicado: já existe com mesmo nome, tipo e valor. [tarefa 7ec78613 · FALHA]"; zona e serial inalterados (`T-DNS-03-registro-duplicado.png`).
- **Resultado:** Passou.

### Aceitação 8.1 · Consultas do enunciado (seção 12.1)
- **Obtido no Ubuntu (01:57 UTC):** `networkctl` mostra `192.168.100.20 (DHCPv4 via 192.168.100.10)` e DNS `192.168.100.10`; A `site` → 192.168.100.10; MX `10 mail.empresa.test.`; consulta por TCP → 192.168.100.10; SOA serial 2026120300; nome inexistente → NXDOMAIN; `getent hosts site.empresa.test` → 192.168.100.10; `curl http://site.empresa.test/` → **200**.
- **Resultado:** Passou. Resolvedor não aberto: consulta pelo IP da NAT (10.0.2.15) → `connection refused`, e `ss` mostra o `named` só em 127.0.0.1 e 192.168.100.10 (`evidencias/sprint2/T-SEG-terminal-https-401-dns-versoes.log`).

### T-DNS-04 · Mesmo `tarefa_id` enviado mais de uma vez
- **Requisitos:** RF-TAR-01.
- **Passos:** `tests/teste_dns_idempotencia.py` no Debian (`manage.py shell`, `force_login` do `admin`, sem senha): dois POST simultâneos de `idempotencia A 192.168.100.51` com o mesmo `tarefa_id`, um reenvio depois de concluída, contagem de tarefas e registros, limpeza pelo próprio console.
- **Esperado:** a operação aplicada uma única vez; os envios repetidos respondem `repetida=true`, sem erro.
- **Obtido (2026-12-06 15:38 UTC, `T-DNS-04-idempotencia-mesmo-tarefa_id.png`):** reenvio → HTTP 200 `repetida=True estado=CONCLUIDA` "Serial publicado: 2026120601"; 1 tarefa com esse `tarefa_id`; 1 registro `idempotencia` na zona; limpeza → serial 2026120602, 0 registros. **Falha encontrada:** os dois envios simultâneos voltaram com `IntegrityError: UNIQUE constraint failed: console_tarefaoperacao.id`. Um deles foi aplicado (por isso há 1 tarefa e 1 registro); o outro passou pela checagem prévia e estourou na gravação, e o `Client` de teste do Django repassou essa exceção às duas threads.
- **Correção (2026-12-06, hoje em `console/models.py`):** `models.criar_tarefa_idempotente` grava a tarefa num savepoint e trata a violação de unicidade como `repetida` com o estado da tarefa existente, sem chamar o agente; vale para DNS, DHCP e balanceamento. `console/tests.py` simula a corrida e o reenvio (OK). O roteiro agora usa `raise_request_exception=False` para cada thread mostrar o próprio status. 
- **Reteste após implantar (2026-12-06 21:26 UTC, `T-DNS-04-reteste-apos-correcao.png` e `.log`):** envio 1 → HTTP 200 `repetida=True estado=EM_EXECUCAO` "Operação já em execução com este tarefa_id."; envio 2 → HTTP 200 `CONCLUIDA` "Serial publicado: 2026120603"; reenvio → HTTP 200 `repetida=True CONCLUIDA`; 1 tarefa, 1 registro; limpeza → serial 2026120604, 0 registros. Nenhum erro.
- **Resultado:** Passou.

### T-DHCP-01 · Obter parâmetros por DHCP e identificar o servidor
- **Requisitos:** RF-DHCP-01, RF-DHCP-06.
- **Preparação:** Kea ativo em `enp0s8` (`ss -lunp` → `192.168.100.10:67 kea-dhcp4`); Ubuntu migrado para `dhcp4: true`.
- **Passos:** Debian `sudo tcpdump -ni enp0s8 -c 12 'udp port 67 or udp port 68'`; Ubuntu força nova obtenção.
- **Esperado:** troca DHCP entre `08:00:27:2a:65:0c` e `192.168.100.10`; cliente com `.20/24` e DNS `.10`.
- **Obtido:** 9 pacotes: Requests de `0.0.0.0.68 → 255.255.255.255.67` do MAC `08:00:27:2a:65:0c` e Replies de `192.168.100.10.67 → 192.168.100.20.68`. No Ubuntu: `enp0s3 UP 192.168.100.20/24 metric 100`, `DNS Servers: 192.168.100.10`. Como o cliente já tinha concessão, a sequência foi REQUEST/ACK (renovação); DISCOVER/OFFER não aparece nesta captura.
- **Tela do console (2026-12-06 15:31 UTC):** `/dhcp/` lê `/var/lib/kea/kea-leases4.csv` e mostra `192.168.100.20 · 08:00:27:2a:65:0c · virtual-ubuntu · expira 12:40:17 (local) · 9 min 18 s · ativa`, Kea `Ativo` em `67/udp · enp0s8`, faixa `.100–.150`, concessão de 600 s (`T-DHCP-01-concessao-ubuntu-console.png`, RF-DHCP-02).
- **Resultado:** Passou. Opcional: repetir com a concessão apagada para mostrar DISCOVER/OFFER.

### T-DHCP-02 · Reserva, renovação e conflito
- **Requisitos:** RF-DHCP-03, RF-DHCP-04, RF-DHCP-07.
- **Passos:** 1) tentar reservar `.20` para outro MAC; 2) tentar `.120` (faixa dinâmica); 3) tentar `.10` (infraestrutura); 4) entrada malformada; 5) `sudo networkctl renew enp0s3` no Ubuntu e conferir o endereço.
- **Esperado:** recusas com mensagem clara; serviço continua ativo; cliente mantém o `.20` pela reserva.
- **Obtido:** entrada malformada recusada ("IPv4 inválido", auditada como DHCP_CRIAR FALHA); após renovação o Ubuntu mostra `Address: 192.168.100.20 (DHCPv4 via 192.168.100.10)`, `DNS: 192.168.100.10`, MAC `08:00:27:2a:65:0c`. Recusas pelo console em 2026-12-04 (MAC de teste `08:00:27:AA:BB:01`): `.20` → "IP já reservado para 08:00:27:2a:65:0c" (`T-DHCP-02-recusa-ip-reservado.png`); `.120` → "IP dentro da faixa dinâmica 192.168.100.100-192.168.100.150; reserve fora dela" (`T-DHCP-02-recusa-faixa-dinamica.png`); `.10` → "IP de infraestrutura (Debian) não pode ser reservado" (`T-DHCP-02-recusa-ip-infraestrutura.png`); cada uma como tarefa FALHA e o Kea seguiu Ativo. Remoção de reserva: "Reserva removida. A concessão ativa do cliente NÃO é revogada: ela vale até expirar" (`T-DHCP-02-reserva-removida-aviso.png`).
- **Resultado:** Passou.

### T-SEG · Leitor tenta escrita
- **Requisitos:** RF-AUT-02, RF-AUD-02.
- **Passos:** entrar como `leitor`; forçar `POST` de criação em `/api/dns/` e `/api/dhcp/` (formulário oculto reexibido pelo DevTools); abrir `/auditoria/`; sair; entrar como `admin` e abrir a auditoria.
- **Esperado:** 403 nas escritas, 403 na auditoria, todos registrados como NEGADO, sem segredos nos detalhes.
- **Obtido:** eventos `leitor LEITOR dhcp CRIAR NEGADO perfil=LEITOR` (23:11:47 local), `leitor LEITOR dns CRIAR NEGADO perfil=LEITOR` (23:11:54), `leitor LEITOR auditoria ACESSO_PAGINA NEGADO Perfil LEITOR bloqueado` (23:24:40), seguidos de LOGOUT do leitor e LOGIN do admin.
- **Resultado:** Passou.

### T-AUD · Trilha após sair e entrar
- **Obtido:** eventos de 19:18 a 23:24 (horário local) visíveis ao admin após novo login, incluindo DNS_CRIAR com a mesma duração e serial da tarefa.
- **Resultado:** Passou.

### T-BASE · Regressão da base
| Verificação | Comando / ação | Esperado | Obtido |
|---|---|---|---|
| HTTP | `curl -I http://site.empresa.test/` | 200 | 200 (ver Aceitação 8.1) |
| FTP | Upload pelo painel, download, `sha256sum` | hashes iguais | Passou em 2026-12-04: "Upload concluído: teste.txt" em /srv/portal/arquivos; baixado pelo painel; `sha256sum` de `~/teste.txt` e `~/Downloads/teste.txt` = `b553c4c8…8b1ce5da` nos dois (`T-BASE-ftp-upload.png`, `T-BASE-ftp-sha256.png`) |
| SMTP/IMAP/Enviados | Enviar pelo painel, ler na caixa destino, conferir Enviados após nova sessão | três evidências distintas | Passou em 2026-12-06 com as caixas `aluno` e `suporte` (o servidor de e-mail não tem caixas `admin` nem `operador`; esses nomes são perfis do painel): `aluno@empresa.test` → `suporte@empresa.test`, assunto "Teste N2 Console", tela "E-mail enviado com sucesso!" (`T-BASE-email-1-envio-aluno-para-suporte.png`); INBOX do `suporte` com a mensagem de `aluno` (`T-BASE-email-2-caixa-entrada-suporte.png`); Enviados do `aluno` com 1 mensagem para `suporte` (`T-BASE-email-3-enviados-aluno.png`). **Falha encontrada:** a INBOX do suporte tem 3 mensagens de `aluno` e Enviados só 1, o que bate com o defeito: com senha errada o console mostrava sucesso, o SMTP entregava e a cópia em Enviados falhava em silêncio. Corrigido em 2026-12-06 (`views.api_enviar_email`): o remetente é autenticado no IMAP antes do envio, senha errada → 401 "Nada foi enviado" e falha ao gravar em Enviados gera aviso. **Reteste após implantar (2026-12-06 21:29 UTC, `tests/teste_email_console.py`, `T-BASE-email-4-reteste-senha-errada-401.png` e `T-BASE-email-4-reteste.log`):** senha errada → HTTP 401 "Usuário ou senha do remetente incorretos. Nada foi enviado.", Enviados do aluno continuou com 1. Nesse boot o Postfix não subiu ("Erro SMTP: [Errno 111] Connection refused"). **Reteste completo após reiniciar o Debian (2026-12-08 10:54 UTC, `T-BASE-email-5-reteste-senha-certa.png` e `.log`):** senha errada → HTTP 401 e Enviados continuou com 1; senha certa → HTTP 200 "E-mail enviado com sucesso e gravado em Enviados.", sem aviso, Enviados do aluno passou para 2 com o assunto "Reteste N2 Console c53a83". Passou |
| SSH | `MaxAuthTries` 6→4 pelo painel, `sshd -t`, nova conexão, restaurar | conexão ok, valor restaurado | Passou em 2026-12-04 pelo painel (ADMIN): `MaxAuthTries` "não definido" (padrão 6) → 4, "estado após restart: active", nova conexão na 22 respondeu `SSH-2.0-OpenSSH_10.0p2`; restaurado para 6 (agora explícito). O agente valida com `sshd -t` antes de reiniciar e reverte se falhar. Tarefas `f9c49b9b` e `e7e5c712` CONCLUIDA (`sprint2/evidencias/T-BASE-painel-ssh-vsftpd-401.log`) |
| Ciclo de vida | Parar e iniciar vsftpd pelo painel; `systemctl show vsftpd -p ActiveState` | estado confirmado | Passou em 2026-12-04: Parar → `inactive` (tarefa `b360667b` CONCLUIDA), Iniciar → `active` (tarefa `a56bd1f3`), conferido com `systemctl is-active`; auditoria `SERVICE_STOP`/`SERVICE_START` SUCESSO (`sprint2/evidencias/T-BASE-painel-ssh-vsftpd-401.log`). Painel de serviços: `T-BASE-servicos-apache-parado-pelo-painel.png` |
| Agente | `/service` e `/config` direto | JSON de sucesso | Passou (`debian-corrigir2.png`) |

### T-VDI-01 a T-VDI-04 (Sprint 3)
A numeração segue a tabela da seção 11 do enunciado. A maior parte foi exercitada pelo roteiro automático de 2026-12-04. Em 2026-12-10 os quatro testes foram repetidos nas VMs reais com o console atualizado (roteiro em [08 §4.6](08-implantacao-e-operacao.md#46-repetir-os-testes)); as saídas estão em `evidencias/sprint3/` com o prefixo `T-VDI-0x-`.

**Preparação comum:** agente `agente-vbox` ligado no Windows; base `BASE-LINUX-v1` desligada; Debian com 1536 MiB; nenhuma VM `LAB-*`. Roteiro automático `tests/teste_lab_e2e.py`, executado no Debian com `manage.py shell` (usuários `operador`, `leitor` e `admin` com `force_login`, sem senha no script), contra o agente e o VirtualBox reais. Host medido no início: 738 MiB livres de 5877, 8 CPUs lógicas, 21% de uso. **Sessões testadas:** uma instância por vez (P1) em 2026-12-04; em 2026-12-10, um P2 (`operador`) e, ao mesmo tempo, a tentativa de um P1 (`admin`) no T-VDI-03. Para a rodada de 2026-12-10 o Ubuntu passou de 1024 para 1536 MiB, porque o cliente RDP travou o Ubuntu por falta de memória.

**T-VDI-01 · Solicitar perfil pelo console e acessar a VM (RF-VDI-01, 03, 04, 08)**
- **Esperado:** instância com UUID e proprietário próprios, recursos do perfil e desktop funcional acessado pelo Ubuntu cliente.
- **Obtido (2026-12-04, `e2e.log`):** catálogo `BASE-LINUX-v1` com SHA-256 `0a3ed21a97a6a66f…`, perfis P1 e P2; capacidade separa `atribuido` (pool 512 MiB, origem "banco do console") de `medido` (GlobalMemoryStatusEx, intervalo 5 s). `operador` pede P1 → 202 → EM_CRIACAO (0 s) → INICIANDO (3 s) → DISPONIVEL em **34 s** ("handshake RDP confirmado em 192.168.100.101:3389"); VM `LAB-operador-1`, UUID `b659aa78-4196-412c-83c9-f318354ff4db`, MAC `08:00:27:60:4b:e7`, 1 vCPU/192 MiB; desligar (ACPI) em 6 s com reserva liberada; religar pronto em 25 s.
- **Dentro do desktop (`T-VDI-01-rdp-lab-admin-1.png`):** instância `LAB-admin-1` criada pelo `admin`; `hostname` = `lab-admin-1`, `nproc` = 1, `free -m` total 151 MiB (192 MiB do perfil menos o reservado pelo kernel). **Adaptação:** esta sessão foi aberta pelo Debian (app Conexões), não pelo Ubuntu.
- **Reteste pelo Ubuntu com P2 (2026-12-10):** `operador` pediu P2 em `/lab/` → DISPONIVEL em **26,4 s** (outra rodada no mesmo dia: 27,3 s); VM `LAB-operador-4`, UUID `475c98c1-a9b7-4021-aa1c-f120b0c38ee9`, MAC `08:00:27:72:dc:6d`, IP `192.168.100.101`, dono `operador`. Sessão RDP aberta **a partir do Ubuntu** (192.168.100.20, `xfreerdp`). Dentro da VM: `hostname` = `lab-operador-4`, `nproc` = **2**, cerca de 340 MiB visíveis (384 MiB do perfil menos o reservado pelo kernel), porta 3389 ouvindo com a conexão vinda de 192.168.100.20. **Adaptação:** a base é Alpine, que não tem `hostnamectl`, `ss` nem `ip -br`; usados `hostname; nproc; free -h; ip -o address; netstat -lnt`.
- **Resultado:** Passou.

**T-VDI-02 · Repetir solicitação e exceder cota/capacidade (RF-VDI-02, 06)**
- **Esperado:** sem VM duplicada nem reserva concorrente acima do limite.
- **Obtido (`e2e.log`):** mesmo `tarefa_id` → 200 `repetida=True` ("Solicitação já registrada"), uma única VM; segunda instância do mesmo usuário → 409 "Cota atingida"; perfil inválido → 400. A reserva é feita em `transaction.atomic` com trava na linha `LabControle`. Com RAM do host abaixo de 150 MiB a solicitação é recusada com 429 antes de reservar (observado na preparação).
- **Resultado:** Passou.

**T-VDI-03 · Interromper o agente e retomar a tarefa (RF-VDI-06)**
- **Esperado:** estado reconciliado, recursos parciais tratados e auditoria preservada.
- **Obtido em 2026-12-04:** reconciliação manual sem divergência ("0 ajuste(s), 0 VM(s) órfã(s)") com o agente no ar.
- **1ª rodada (2026-12-10, versão `2d4763f`), falha encontrada:** `admin` pediu P1 e o agente do Windows foi fechado durante a clonagem. A tarefa foi para DESCONHECIDO em 0,6 s, mas o clone parcial `LAB-admin-2` ficou no VirtualBox sem dono no console: o agente só gravava as marcas depois de clonar, então a reconciliação não o reconhecia. O clone foi removido à mão (só ele; base e demais VMs intactas).
- **Correção (PRs 3 e 4):** o agente grava um diário `operacoes-pendentes.json` **antes** de clonar e, ao voltar, adota os clones `LAB-*` desse diário (também os que ficaram com marcas incompletas); a reconciliação do console liga o clone adotado à instância, marca FALHA, libera a reserva e remove o clone parcial em segundo plano, auditando `LAB_LIMPAR_PARCIAL` como `sistema`.
- **Reteste (2026-12-10, versão `58aa3cf`):** mesmo procedimento. Agente religado → inventário com `ADOTAR LAB-admin-3`; Reconciliar (ADMIN) → "1 ajuste(s), 0 VM(s) órfã(s)"; instância em FALHA, reserva liberada, clone parcial removido; auditoria com `LAB_RECONCILIAR` e `LAB_LIMPAR_PARCIAL`. O P2 do `operador` continuou no ar o tempo todo.
- **Observação:** P2 (384 MiB) + P1 (192 MiB) passam do pool de 512 MiB; o roteiro manda desligar o P2 antes deste teste.
- **Resultado:** Passou após correção.

**T-VDI-04 · Outro usuário tenta acesso; proprietário exclui (RF-VDI-05, 07)**
- **Esperado:** acesso negado; exclusão controlada preserva a base e as VMs anteriores.
- **Obtido (`e2e.log`):** `leitor` não vê a instância do `operador`; tentar excluir → 403 "a instância é de outro usuário" com `LAB_EXCLUIR NEGADO`; `admin` vê todas; o dono exclui → "VM LAB-operador-1 e seu disco diferencial removidos" em 3 s.
- **Reteste (2026-12-10):** `leitor` tentou excluir a instância do `operador` → 403; o dono excluiu `LAB-operador-4` em 1,6 a 1,7 s. `VBoxManage list vms` antes e depois (`T-VDI-04-vms-antes.txt` e `-depois.txt`): só a `LAB-*` sumiu; `BASE-LINUX-v1`, Debian e Ubuntu continuaram.
- **Resultado:** Passou.

**Limites observados:** no roteiro automático as métricas por instância vieram vazias; o agente foi corrigido para configurar a coleta por VM e, com `LAB-admin-1` ligada, o inventário mostrou `cpu_pct` 3,78 e `ram_usada_mib` 228 (medido pelo VirtualBox no host, inclui a sobrecarga da VM). Um único host de 5,7 GB comporta uma instância P1 com folga; duas ao mesmo tempo dependem de fechar programas no Windows. Em 2026-12-10 o agente do Windows parou sozinho uma vez (entre 23:07 e 23:31, causa não identificada) e foi religado; antes da apresentação, conferir se a janela do agente está aberta.

### T-EXT-01 e T-EXT-02 (Sprint 4)
**Hipótese:** com um backend lento (+400 ms) o round-robin fixo manda 1/3 das requisições para ele e o p95 passa de 400 ms; o modo adaptativo derruba o peso do lento e traz o p95 para perto do normal. Com 30 % de erros HTTP 500 num backend, o fixo entrega ~10 % de erros e o adaptativo menos de 1 %.

**Carga:** `carga.py` no Ubuntu 192.168.100.20, 10 clientes simultâneos em malha fechada, 60 s por rodada, conexão nova por requisição, timeout 5 s. Falhas e modos aplicados pelo console (agente `/lb`); contadores zerados antes de cada rodada. Debian 2 vCPU/2 GB, HAProxy :8088 com web1–3.

| Rodada | Total req. | Vazão (req/s) | Erros % | Média (ms) | p95 (ms) | p99 (ms) | web1 % | web2 % | web3 % |
|---|---|---|---|---|---|---|---|---|---|
| A-fixo-normal | 9319 | 155,3 | 0,43 | 69,5 | 84,7 | 152,4 | 33,2 | 33,2 | 33,2 |
| B-fixo-web2-400ms | 4508 | 75,1 | 0,00 | 133,4 | 415,0 | 448,6 | 33,3 | 33,3 | 33,3 |
| C-adapt-web2-400ms | 8978 | 149,6 | 0,00 | 66,7 | 120,4 | 436,2 | 47,2 | 2,2 | 50,6 |
| D-fixo-web2-30err | 11574 | 192,9 | 8,83 | 51,7 | 90,0 | 166,4 | 35,0 | 30,1 | 35,0 |
| E-adapt-web2-30err | 8424 | 140,4 | 0,87 | 71,0 | 135,2 | 268,5 | 47,1 | 2,7 | 50,2 |

- **Resultado:** hipótese confirmada. Lento: p95 415 → 120 ms e vazão 75 → 150 req/s; fatia de web2 33 % → 2,2 %. Erros: 8,83 % → 0,87 % no cliente; fatia de web2 → 2,7 %.
- **Limites observados:** o p99 segue alto (436 ms) porque o peso mínimo 1 mantém ~1–2 % no lento; a rodada A teve 40 timeouts numa pausa de ~15 s do ambiente (RAM do PC no limite), sem falha injetada; rodadas F (reação) e G (queda) não executadas.
- **Evidência:** `sprint4/evidencias/RESULTADOS_SPRINT4.md`, `resultados-tabela.png`, `rodada-A.png`, `rodada-E.png`.
- **T-EXT-02 (falha controlada e reteste, 2026-12-06, horários locais UTC−3 como nas telas):** prints em `evidencias/sprint4/T-EXT-02/`.
  1. *Entrada inválida:* alfa = 7 → "alfa fora da faixa 0.1–1.0. [tarefa 76f368f6 · FALHA]" (`a1-alfa7-recusado.png`); lista de versões continua com as 4 de 2026-12-04 (`a2-alfa7-versoes-inalteradas.png`); auditoria `LB_CONFIGURAR FALHA` às 12:20:56.
  2. *Queda:* Parar web3 pelo console (`b1`) → "lb-backend@web3: stop confirmado (estado inactive) … [tarefa 4c43c0f1 · CONCLUIDA]"; web3 `DOWN · LENTO · processo inativo`, sonda `ConnectionRefusedError`, peso 100 → 1 (`b2-web3-down.png`, `b3-web3-stop-confirmado-down.png`). Log do HAProxy: `be_app/web3 is DOWN, reason: Layer4 connection problem` às 12:21:51 (`e1-log-haproxy-web3-down-up.png`).
  3. *Reteste:* Iniciar web3 (`c1`) → web3 `UP` (`c2-web3-up.png`); HAProxy `be_app/web3 is UP, reason: Layer7 check passed, code: 200` às 12:23:40; o controlador devolve o peso aos poucos 1 → 4 → 15 → 57 → 100 entre 12:23:43 e 12:23:49 (`c3-historico-ajustes-web3.png`, `e2-log-lb-adaptativo.png`).
  4. *Configuração e restauração:* histerese 10 → 15 cria a versão `20261206-122542-904028` (`d1`, `d2-histerese15-aplicada-nova-versao.png`); Restaurar essa versão (`d3`) → "confirmado pelo controlador às 2026-12-06T12:26:31. [tarefa 2b901328 · CONCLUIDA]" e histerese de volta a 10, com a restauração registrada como nova versão `20261206-122629-767964` (`d4-restaurado-histerese10.png`, `d5-restaurar-mensagem.png`).
  5. *Auditoria:* `LB_CONFIGURAR FALHA`, `LB_BACKEND` stop (1,2 s) e start (1,1 s), `LB_CONFIGURAR SUCESSO`, `LB_RESTAURAR SUCESSO` (2,0 s), cada um com ID de correlação (`f1-auditoria-lb.png`).
  - **Resultado:** Passou.

### T-DEP · Implantação a partir de clone limpo
- **Obtido:** Executado em 2026-12-07 num clone limpo (Windows, Python 3.13 via `uv`): `pip install -r requirements.txt`, `.env` a partir do `.env.example`, `migrate` (2 migrações do console), grupos criados, `manage.py check` sem erros, `manage.py test console.tests` 7/7 OK; `runserver`: `/login/` 200, `/` 302 para o login, `/api/dns/` sem sessão 401. Achado e corrigido: caminhos de `infra/` citados no 08 que não estavam no repositório (2026-12-07). Serviços do Debian (agente, BIND, Kea, HTTPS, laboratório, balanceador) não foram reinstalados do zero; estão validados no ambiente implantado pelos testes do 07.
- **Resultado:** Passou para a aplicação.

#### Procedimento
Clonar a tag em diretório limpo (`/tmp/teste-dep`), seguir [08](08-implantacao-e-operacao.md), registrar o que foi validado e o que continua manual.
