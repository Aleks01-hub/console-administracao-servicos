# 01 · Visão, requisitos e casos de uso

> Versão do documento: 1.0 · Referência: enunciado "Projeto final – Console integrado e serviços de rede" (seções 2 a 9).

## 1. Visão

### 1.1 Problema
A empresa fictícia `empresa.test` depende de comandos manuais para operar FTP, correio, site e SSH. O conhecimento está concentrado em poucas pessoas, as alterações não deixam rastro e um erro de digitação em um arquivo de configuração pode derrubar um serviço sem que ninguém saiba quem alterou o quê.

### 1.2 Público-alvo
| Perfil | Quem é | O que precisa |
|---|---|---|
| ADMIN | Responsável pela infraestrutura | Operar e configurar tudo, gerir usuários, ver auditoria global |
| OPERADOR | Técnico de suporte | Iniciar/parar/reiniciar serviços, enviar arquivos e mensagens de teste, executar tarefas permitidas dos novos serviços |
| LEITOR | Estagiário, gestor ou auditor | Consultar estado, métricas e logs, sem alterar nada |

### 1.3 Objetivos
1. Operar os serviços da N1 e os novos serviços por um único console web, a partir de outra máquina.
2. Garantir que só tem sucesso na tela o que foi confirmado no servidor.
3. Registrar toda ação com usuário, perfil, recurso, resultado e identificador de correlação.
4. Nunca expor um campo que execute comandos arbitrários; toda alteração passa por lista permitida e validação.
5. Acrescentar DNS, DHCP, laboratório virtual sob demanda e um serviço exclusivo (balanceamento adaptativo).

### 1.4 Escopo
**Dentro:** console Django; agente local de execução; serviços Apache, vsftpd, Postfix, Dovecot, OpenSSH, BIND 9, Kea DHCPv4; agente VirtualBox no host físico; HAProxy; documentação e repositório.
**Fora:** exposição na Internet; alta disponibilidade física; capacidade para uma turma inteira; redimensionamento de VM em execução; migração entre hosts.

### 1.5 Restrições
- Ambiente VirtualBox com Debian 13 (servidor, `192.168.100.10`) e Ubuntu 26.04 LTS (cliente) na rede interna `192.168.100.0/24`, preservada desde a N1.
- Dados fictícios; rede de laboratório isolada.
- O host físico é Windows (VirtualBox 7.2.x). O agente do laboratório virtual roda nele.
- Prazo curto: priorizar integração real sobre acabamento visual.

### 1.6 Funcionalidades existentes (preservadas) e incrementos finais
| Origem | Funcionalidade |
|---|---|
| N1 | Apache com site, vsftpd, Postfix + Dovecot, OpenSSH, configurados e testados com clientes |
| N2 Parte 1 | Console Django com login, perfis, visão geral com métricas, abas FTP, E-mail e SSH, polling |
| Sprint 1 | Agente local `console-agent` (127.0.0.1:9001), ciclo de vida dos serviços com verificação posterior, configuração validada com cópia/restauração, modelos `AuditoriaEvento` e `TarefaOperacao` |
| Sprint 2 | Incrementos 1 (DNS/BIND 9) e 2 (DHCP/Kea), migração do Ubuntu para DHCP e DNS interno |
| Sprint 2.5 | HTTPS (Apache + gunicorn), cookies seguros, expiração de sessão e limite de login. Concluída em 2026-12-04 |
| Sprint 3 | Incremento 3 (laboratório virtual): imagem `BASE-LINUX-v1`, agente VirtualBox no Windows, módulo `/lab/` no console. Concluída em 2026-12-04 |
| Sprint 4 | Incremento 4 (balanceamento adaptativo, opção 11): HAProxy :8088 + web1–3 + controlador `lb-adaptativo`, tela `/lb/`. Experimento feito em 2026-12-04 |

## 2. Requisitos funcionais

Situação: **Concluído** (implementado e com evidência), **Parcial**, **Pendente**. Prioridade: **Alta** (obrigatório no enunciado), **Média**, **Baixa**.

### 2.1 Base, acesso e auditoria
| ID | Requisito | Prior. | Critério de aceitação | Situação |
|---|---|---|---|---|
| RF-AUT-01 | Login, logout e indicação do perfil | Alta | Usuário válido entra e vê nome e perfil; senha errada mostra mensagem genérica; logout invalida a sessão e gera evento LOGOUT | Concluído |
| RF-AUT-02 | Perfis ADMIN, OPERADOR e LEITOR aplicados no backend | Alta | LEITOR que envia POST de escrita recebe 403 e o evento NEGADO aparece na auditoria (T-SEG) | Concluído |
| RF-AUT-03 | Sessão expirada retorna ao login sem executar a ação | Alta | Requisição de API sem sessão recebe 401 e a ação não é executada | Concluído: 401 nas APIs; expiração por inatividade (30 min) e absoluta (8 h) com a ação pendente descartada (Sprint 2.5) |
| RF-AUT-04 | Criar usuários e atribuir perfis (só ADMIN) | Alta | Página Usuários acessível só a ADMIN; OPERADOR/LEITOR recebem 403 auditado | Concluído (2026-12-10): `views_usuarios.py` lista, cria com perfil, troca perfil e ativa/desativa; coberto por `console/tests.py` |
| RF-MON-01 | Métricas CPU, memória, disco, uptime e latência com origem, unidade e horário | Alta | Painel atualiza a cada ≤ 5 s e marca "desatualizado" após 3 ciclos sem resposta | Concluído (Parte 1) |
| RF-SVC-01 | Iniciar, parar, reiniciar e consultar serviços permitidos | Alta | Confirmação mostra servidor, serviço e consequência; sucesso só se `systemctl is-active` confirmar o estado esperado | Concluído (Sprint 1); estados ativo, inativo, falha e desconhecido distintos e Parar do Apache bloqueado (2026-12-10) |
| RF-SVC-02 | Alterar uma configuração básica validada por serviço, com cópia e restauração | Alta | Valor fora da faixa é recusado; validador (`sshd -t`, `postfix check`, `doveconf -n`) que falha reverte automaticamente; botão restaurar volta à cópia anterior | Concluído (Sprint 1) |
| RF-FTP-01 | Upload, listagem, download e remoção pelo backend via FTP | Alta | Arquivo enviado aparece no servidor e o hash SHA-256 do download confere com o original; nomes fora do diretório permitido são recusados | Concluído (Parte 1); listagem também pelo protocolo FTP, nome validado e auditoria das operações (2026-12-10) |
| RF-MAIL-01 | Enviar por SMTP, ler por IMAP, salvar cópia em Enviados | Alta | Mensagem identificável enviada, recebida e consultada após nova sessão | Concluído (Parte 1) |
| RF-SSH-01 | Identificar host, alterar `MaxAuthTries` com validação e confirmar nova conexão | Alta | `sshd -t` antes da aplicação; recuperação do SSH parado pelo agente independente | Concluído (Sprint 1) |
| RF-AUD-01 | Auditoria persistente de login, logout, consultas explícitas, recusas e alterações | Alta | Cada evento tem usuário, perfil, recurso, ação, instante, resultado e `correlacao_id`; sem senhas/tokens | Concluído |
| RF-AUD-02 | ADMIN vê auditoria global; OPERADOR só as próprias ações; LEITOR não acessa | Alta | Página `/auditoria/` filtra por perfil; LEITOR recebe 403 e o acesso é auditado | Concluído |
| RF-TAR-01 | Tarefas com estados SOLICITADA, EM_EXECUCAO, CONCLUIDA, FALHA e DESCONHECIDO | Alta | Timeout do agente gera DESCONHECIDO; repetição com o mesmo `tarefa_id` não reaplica; escrita concorrente no mesmo módulo recebe 409 | Concluído |

### 2.2 Incremento 1 · DNS (BIND 9)
| ID | Requisito | Prior. | Critério de aceitação | Situação |
|---|---|---|---|---|
| RF-DNS-01 | Criar e alterar registro autorizado pelo painel | Alta | Registro criado aparece no `dig @192.168.100.10` e no `getent hosts` do Ubuntu; serial aumenta; evento de auditoria com correlação | Concluído (T-DNS-01) |
| RF-DNS-02 | Remover registro | Alta | Após remoção, o Ubuntu recebe NXDOMAIN | Concluído (T-DNS-02) |
| RF-DNS-03 | Validar nome, tipo, valor, TTL, duplicidade e conflito de CNAME antes de aplicar | Alta | `teste A 8.8.8.8` recusado (fora da rede); zona permanece intacta | Concluído (T-DNS-02) |
| RF-DNS-04 | Manter versões e restaurar | Alta | Restaurar versão anterior traz `site` de volta e o Ubuntu volta a resolver | Concluído (T-DNS-02) |
| RF-DNS-05 | Exibir estado, porta, zona, serial, consulta e logs | Alta | Tela DNS mostra unidade `named`, 53/udp+tcp, latência TCP de saúde e serial publicado | Concluído |
| RF-DNS-06 | Zona direta com SOA/NS/A/MX e zona reversa com PTR coerente | Alta | `dig -x 192.168.100.10` devolve `servidor.empresa.test`; MX `10 mail.empresa.test` | Concluído |
| RF-DNS-07 | Não ser resolvedor aberto | Alta | `allow-query`/`allow-recursion` restritos à ACL `lab`; escuta só em 127.0.0.1 e 192.168.100.10 | Concluído: consulta pelo IP da NAT `10.0.2.15` → "connection refused"; recursão externa → SERVFAIL (2026-12-04) |

### 2.3 Incremento 2 · DHCP (Kea DHCPv4)
| ID | Requisito | Prior. | Critério de aceitação | Situação |
|---|---|---|---|---|
| RF-DHCP-01 | Sub-rede, faixa dinâmica, duração e opção DNS, excluindo infraestrutura | Alta | Ubuntu recebe endereço, máscara /24 e DNS 192.168.100.10 do servidor 192.168.100.10 | Concluído (T-DHCP-01) |
| RF-DHCP-02 | Listar concessões reais | Alta | Concessão do Ubuntu aparece no console com MAC, IP, hostname e validade | Concluído |
| RF-DHCP-03 | Criar, alterar e remover reservas | Alta | Reserva `08:00:27:2a:65:0c → 192.168.100.20` reconhecida na renovação | Concluído (T-DHCP-02) |
| RF-DHCP-04 | Validar MAC, sub-rede, duplicidade, faixa dinâmica, IP de infraestrutura e concessão ativa | Alta | IP já reservado, IP na faixa `.100–.150` e IP `.10` são recusados; serviço segue ativo | Concluído (T-DHCP-02) |
| RF-DHCP-05 | Versões e restauração; configuração inválida não substitui a válida | Alta | `kea-dhcp4 -t` recusa e a versão válida permanece; restaurar reaplica a anterior | Concluído |
| RF-DHCP-06 | Escutar só na interface interna; não anunciar gateway | Alta | `ss -lunp` mostra `192.168.100.10:67`; sem opção `routers` | Concluído |
| RF-DHCP-07 | Distinguir reserva, concessão e renovação | Alta | Ao remover reserva, o console avisa que a concessão ativa segue válida até expirar | Concluído |

### 2.4 Incremento 3 · Laboratório virtual sob demanda
| ID | Requisito | Prior. | Critério de aceitação | Situação |
|---|---|---|---|---|
| RF-VDI-01 | Catálogo com ao menos uma imagem Linux versionada (`BASE-LINUX-v1`, checksum) e dois perfis | Alta | Catálogo e perfis visíveis no console | Concluído: `BASE-LINUX-v1` (Alpine 3.25 + xrdp), SHA-256 do disco no catálogo, perfis P1 1 vCPU/192 MiB e P2 2 vCPU/384 MiB (T-VDI-01). P2 ainda não foi criado num teste |
| RF-VDI-02 | Admissão com reserva de capacidade em transação e cota por usuário | Alta | Solicitação acima da cota/capacidade é recusada ou aguarda; concorrentes não reservam a mesma capacidade | Concluído: reserva em `transaction.atomic` com trava na linha `LabControle`; cota 1/usuário (409), pool 512 MiB (409), RAM livre do host < 150 MiB (429) (T-VDI-02) |
| RF-VDI-03 | Provisionamento automático: clone, CPU/RAM, MAC novo, hostname próprio, início headless | Alta | VM com UUID e proprietário próprios; `hostnamectl`, `nproc`, `free -h` conferem com o perfil | Concluído: clone linkado do snapshot `v1`, `modifyvm --cpus/--memory/--macaddress1 auto`, hostname `lab-<usuario>-<n>` via DMI, `startvm --type headless` (T-VDI-01) |
| RF-VDI-04 | Validação de prontidão do desktop remoto antes de liberar acesso | Alta | Dados de conexão só aparecem após teste da porta RDP | Concluído: handshake RDP (X.224) na porta 3389 antes de mostrar IP/usuário/senha (T-VDI-01) |
| RF-VDI-05 | Iniciar, desligar e excluir instâncias do projeto | Alta | Exclusão confere proprietário e UUID; nunca remove a base nem VMs existentes | Concluído: agente recusa VM sem prefixo `LAB-`, sem marca `N2LAB` ou de outro dono; base e Debian/Ubuntu protegidas (T-VDI-04; falta registrar `VBoxManage list vms` antes e depois) |
| RF-VDI-06 | Idempotência e recuperação de provisionamento incompleto | Alta | Repetir solicitação não gera clone duplicado; após queda do agente o estado é reconciliado | Implementado: `tarefa_id` repetido devolve a mesma tarefa (T-VDI-02); clone marcado com `operacao_id` é adotado na reconciliação; falha limpa o clone parcial e libera a reserva. queda do agente durante a clonagem testada em 2026-12-10 (T-VDI-03, com reteste após correção) |
| RF-VDI-07 | Autorização por proprietário e auditoria | Alta | Outro usuário recebe acesso negado | Concluído: dono ou ADMIN; outro usuário recebe 403 e evento NEGADO na auditoria (T-VDI-04) |
| RF-VDI-08 | Indicadores reais do host e das instâncias, separando atribuído de medido | Média | Painel mostra origem e intervalo da coleta | Concluído: painel separa "atribuído" (banco) de "medido" (GlobalMemoryStatusEx e `VBoxManage metrics`), com origem e intervalo de 5 s (T-VDI-01) |

### 2.5 Incremento 4 · Balanceamento adaptativo (opção 11)
| ID | Requisito | Prior. | Critério de aceitação | Situação |
|---|---|---|---|---|
| RF-EXT-01 | Distribuir requisições HTTP entre ao menos dois servidores de aplicação de teste | Alta | Cliente real recebe respostas de backends distintos | Concluído: HAProxy :8088 com web1–3; na rodada A cada backend recebeu 33,2 % |
| RF-EXT-02 | Detectar lentidão ou falha de um backend e ajustar pesos automaticamente | Alta | Backend lento perde peso; backend em falha sai do pool e volta após recuperar | Concluído: com +400 ms em web2 o peso caiu e a fatia foi a 2,2 %; com 30 % de erros, a 2,7 % |
| RF-EXT-03 | Operar pelo console: estado, pesos, habilitar/drenar backend, logs | Alta | Ação no painel muda o peso no HAProxy (Runtime API) e gera auditoria | Concluído: tela `/lb/` (modo, falha, backends, configurar/restaurar) via agente, com tarefa e auditoria `LB_*` |
| RF-EXT-04 | Experimento: comparar latência e erros sob carga com e sem política adaptativa | Alta | Tabela com p50/p95/erros por cenário e limites observados | Concluído: 5 rodadas de 60 s (tabela em [07](07-testes.md)); p95 415 → 120 ms e erros 8,83 → 0,87 % |
| RF-EXT-05 | Falha controlada, correção e reteste (T-EXT-02) | Alta | Diagnóstico e reversão reproduzíveis | Parcial: falha controlada (atraso/erros) usada no experimento; prints do T-EXT-02 (alfa inválido, web3 DOWN/UP, restaurar) a tirar |

## 3. Requisitos não funcionais

| ID | Requisito | Prior. | Critério de aceitação | Situação |
|---|---|---|---|---|
| RNF-SEG-01 | Painel por HTTPS; cookies `HttpOnly`, `Secure`, `SameSite`; CSRF | Alta | `curl -I https://console.empresa.test/` responde; HTTP redireciona | Concluído: Apache 443 (certificado próprio CN `console.empresa.test`, SAN com o IP) → gunicorn 127.0.0.1:8001; `http://console.empresa.test` → 301 HTTPS; cookies `Secure`, `HttpOnly`, `SameSite=Lax`. A porta 80 por IP mantém o site da N1 (proposital) |
| RNF-SEG-02 | Senhas com hash (PBKDF2 do Django); limite de tentativas de login | Alta | Após N falhas o login é bloqueado temporariamente | Concluído: 5 falhas em 15 min por (IP, usuário) ou 20 por IP → bloqueio de 15 min (429), auditado como `LOGIN_BLOQUEIO` |
| RNF-SEG-03 | Segredos fora do frontend, do Git e dos logs | Alta | `.env`, `token.key`, `db.sqlite3` no `.gitignore`; auditoria não guarda senha nem token | Concluído; credencial FTP saiu do `views.py` para o arquivo de ambiente do serviço (2026-12-04); backups antigos com a senha retirados de `~/console-n2` |
| RNF-SEG-04 | Listas permitidas e argumentos estruturados, nunca shell | Alta | Agente usa `subprocess.run([...])` sem `shell=True`; serviço/ação fora da lista recebe 400 | Concluído |
| RNF-SEG-05 | Aplicação web sem root e sem sudo irrestrito | Alta | Django roda como `aleks`; só o agente (127.0.0.1) tem privilégio | Concluído (ver [ADR-001](adr/ADR-001-comunicacao-agente-local.md)); a troca de hostname passou à rota `/hostname` do agente (2026-12-04) |
| RNF-SEG-06 | Agente autenticado e restrito à origem | Alta | Token inválido → 401; escuta só em 127.0.0.1 | Concluído |
| RNF-CONF-01 | Sucesso só após confirmação do resultado | Alta | Serviços: estado reconsultado; DNS: serial publicado conferido; DHCP: `is-active` conferido | Concluído |
| RNF-CONF-02 | Configuração inválida nunca substitui a válida | Alta | Validação em arquivo candidato antes da troca atômica | Concluído |
| RNF-DES-01 | Coleta a cada ≤ 5 s e marcação de dado desatualizado após 3 ciclos | Alta | Ver RF-MON-01 | Concluído (Parte 1) |
| RNF-DES-02 | Limites de entrada | Média | Corpo do agente ≤ 10 kB (413); logs limitados a 200 linhas; upload limitado | Concluído |
| RNF-USA-01 | Operável por teclado, estados por texto além da cor | Média | Estados "Ativo/Inativo/Falha/Desconhecido" escritos | Concluído |
| RNF-REP-01 | Implantação reproduzível a partir de clone limpo | Alta | T-DEP executado conforme [08](08-implantacao-e-operacao.md) | Concluído para a aplicação (clone limpo, dependências, migrações, testes e saúde); serviços do Debian validados no ambiente implantado, não reinstalados do zero |
| RNF-AUD-01 | Auditoria sem edição/exclusão pelo painel; retenção documentada | Alta | Nenhuma rota altera ou apaga `AuditoriaEvento`; retenção de 180 dias | Concluído (ver [04](04-arquitetura-e-dados.md#6-auditoria)) |

## 4. Casos de uso

### UC-01 · Criar registro DNS (incremento 1)
- **Ator:** OPERADOR ou ADMIN.
- **Precondições:** sessão válida; `named` ativo; agente ativo.
- **Fluxo principal:** 1) abre DNS; 2) informa `intranet`, `A`, `192.168.100.30`; 3) o navegador envia `op=criar` com `tarefa_id` novo; 4) backend autoriza e cria a tarefa EM_EXECUCAO; 5) agente valida, gera a zona candidata, roda `named-checkzone`, guarda versão, grava, `rndc reload`, confere o serial; 6) backend marca CONCLUIDA e audita; 7) Ubuntu resolve `intranet.empresa.test`.
- **Alternativa de falha:** valor inválido → 400, nada alterado. `named-checkzone` recusa → 422, versão válida mantida. Recarga sem novo serial → rollback automático, 500. Timeout → tarefa DESCONHECIDO; operador reconsulta a lista antes de repetir.
- **Resultado esperado:** registro publicado, serial incrementado, evento com `correlacao_id` igual ao da tarefa.

### UC-02 · Restaurar versão DNS
- **Ator:** ADMIN. **Precondições:** existe versão salva.
- **Fluxo:** escolhe a versão na lista → `op=restaurar` → agente recarrega o `registros.json` da versão pelo mesmo fluxo de UC-01.
- **Falha:** OPERADOR tenta → 403 e evento NEGADO. Versão inexistente → 404.
- **Resultado:** zona volta ao conteúdo da versão com serial novo (maior que o atual).

### UC-03 · Gerir reserva DHCP (incremento 2)
- **Ator:** OPERADOR ou ADMIN. **Precondições:** `kea-dhcp4-server` ativo.
- **Fluxo:** informa MAC, IP fora da faixa dinâmica e hostname → agente valida, gera configuração candidata, `kea-dhcp4 -t` (como `_kea`), guarda versão, grava, `config-reload` pelo socket de controle (ou restart), confere `is-active`.
- **Falha:** IP já reservado, na faixa dinâmica, de infraestrutura ou em concessão ativa de outro MAC → 400. Kea não volta ativo → restauração automática, 500.
- **Resultado:** cliente recebe o IP reservado na próxima renovação/obtenção. Remover a reserva não revoga a concessão ativa.

### UC-04 · Obter endereço por DHCP (cliente)
- **Ator:** Ubuntu (systemd-networkd). **Precondições:** reserva ou faixa livre.
- **Fluxo:** DISCOVER/OFFER/REQUEST/ACK com `192.168.100.10` → cliente aplica IP, máscara e DNS → console lista a concessão.
- **Falha:** nenhum servidor responde → cliente fica sem IPv4; reverter para o netplan estático salvo (ver [03](03-infraestrutura-e-topologia.md#6-migração-do-cliente-para-dhcp-e-reversão)).

### UC-05 · Solicitar desktop virtual (incremento 3) · implementado na Sprint 3
- **Ator:** usuário com permissão no laboratório. **Precondições:** base `BASE-LINUX-v1` desligada; cota disponível; agente do host ativo.
- **Fluxo:** escolhe imagem e perfil → backend reserva capacidade em transação e cria tarefa → agente clona, aplica perfil, gera MAC e hostname, inicia headless → backend verifica porta RDP → libera dados de conexão → usuário conecta pelo Ubuntu.
- **Falha:** sem cota/capacidade → recusa ou espera. Queda do agente → tarefa DESCONHECIDO; reconciliação consulta o host antes de repetir; recursos parciais da operação são limpos e a reserva liberada.
- **Resultado:** instância com UUID e proprietário próprios e desktop funcional.
- **Como ficou:** tela `/lab/`; o agente roda no Windows em `127.0.0.1:9101` e o Debian o alcança pela NAT (`10.0.2.2:9101`). Primeira instância ficou pronta em 34 s no teste de 2026-12-04 (ver [07](07-testes.md)).

### UC-06 · Ajustar backend do balanceador (incremento 4) · implementado na Sprint 4
- **Ator:** ADMIN ou OPERADOR permitido.
- **Fluxo:** vê pesos e latências → drena ou altera peso → agente aplica pela Runtime API do HAProxy → painel reconsulta o estado.
- **Falha:** HAProxy indisponível → erro e estado desconhecido; configuração inválida recusada por `haproxy -c`.

### UC-07 · Consultar auditoria
- **Ator:** ADMIN (global) ou OPERADOR (próprias ações).
- **Fluxo:** abre Auditoria → vê eventos ordenados do mais recente, com correlação.
- **Falha:** LEITOR → 403 e evento `ACESSO_PAGINA NEGADO`.
- **Resultado:** trilha preservada após logout/login (T-AUD).

### UC-08 · Recuperar o SSH parado pelo painel
- **Ator:** ADMIN/OPERADOR. **Precondições:** `console-agent` ativo (independe do SSH).
- **Fluxo:** SSH aparece "Inativo" → operador aciona Iniciar → Django chama o agente local por HTTP em 127.0.0.1 (não por SSH) → agente executa `systemctl start ssh` e reconsulta → painel mostra "Ativo".
- **Falha:** agente indisponível → painel mostra "desconhecido" (ausência de comunicação não significa serviço parado). Contingência: console da VM no VirtualBox, `sudo systemctl start ssh console-agent`.
- **Resultado:** SSH restabelecido sem depender do próprio SSH.
