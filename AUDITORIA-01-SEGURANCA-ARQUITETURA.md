# AUDITORIA-01 — Segurança, arquitetura e prontidão para reconstrução

**Data:** 2026-12-08  
**Repositório auditado:** https://github.com/Aleks01-hub/console-administracao-servicos  
**Referência:** main, commit e64fc5ed9678dfb0b4132d61f47a40d9c127d2eb  
**Escopo:** configuração Django, rotas, autorização, modelos, agentes Linux/Windows, documentação e testes.  
**Efeito no original:** nenhum. **Código migrado:** nenhum.

> Auditoria estática baseada nos arquivos consultados. Não equivale a pentest, execução de todos os módulos ou validação de produção.

## 1. Resumo executivo

O projeto tem base funcional relevante e documentação consistente: arquitetura em camadas, separação entre Django e agentes privilegiados, allowlists, validação de configurações, backups/rollback, auditoria, idempotência e evidências de integração.

Recomendação: preservar requisitos e lógica de negócio revalidada, mas não copiar os agentes nem a configuração atual sem refatoração. A reconstrução deve começar por um núcleo pequeno, com configuração segura, autenticação/autorização testadas e contratos explícitos entre backend e executores.

### Achados prioritários

| ID | Severidade | Achado | Evidência | Decisão |
|---|---|---|---|---|
| A01 | Alta | Senha de VM armazenada em texto claro | LabInstancia.senha é CharField; usada no provisionamento e devolvida ao dono/ADMIN | Redesenhar credenciais; não migrar o campo |
| A02 | Alta | Django pode iniciar com DEBUG ligado | settings.py define DEBUG=True e só muda para False com CONSOLE_HTTPS=1 | Produção fail-closed |
| A03 | Alta | Agente Linux síncrono e parsing HTTP incompleto | HTTPServer; Content-Length convertido fora do try e só há limite superior | Refatorar protocolo e servidor |
| A04 | Média | Rota /auditoria/ duplicada | Duas entradas com views e nomes diferentes em console/urls.py | Corrigir e testar resolução |
| A05 | Média | Autorização distribuída | Decorators genéricos e verificações internas por view | Centralizar política e testar papéis |
| A06 | Média | Cobertura automatizada pequena | 7 testes Django descritos para escopo amplo | Expandir testes antes da migração |
| A07 | Média | Token do agente Windows depende de ACL local | token.key no diretório do agente; mode 0600 não substitui ACL NTFS | Aplicar/verificar ACL e rotação |
| A08 | Média | Orquestração do laboratório usa threads daemon | _em_segundo_plano cria threads dentro do processo web | Worker/fila persistente |
| A09 | Média | Views concentram integrações e ações de sistema | views.py contém subprocess, FTP, SMTP/IMAP e hostname; pendência P-06 documentada | Separar serviços e executor |
| A10 | Baixa/Média | Documentação operacional precisa reconciliação | Caminhos e nomes citados diferem da árvore em pontos específicos | Atualizar após inventário completo |

## 2. Análise por área

### 2.1 Configuração e ambiente — REFATORAR

Arquivos: core/settings.py, .env.example, .gitignore, requirements.txt e unidades systemd.

Pontos positivos:
- SECRET_KEY é exigida por variável de ambiente.
- ALLOWED_HOSTS é configurável.
- Cookies HttpOnly e SameSite são definidos.
- Há configuração de HTTPS e cookies seguros condicionada a CONSOLE_HTTPS=1.
- .gitignore exclui .env, banco SQLite, chaves e backups.
- Dependências têm versões fixadas.

Riscos:
- DEBUG começa como True; se a variável de implantação não chegar ao processo, o ambiente pode subir em modo debug.
- O carregamento do .env aparece em dois blocos com parsing duplicado.
- MIDDLEWARE, ALLOWED_HOSTS, STATIC_ROOT e cookies recebem atribuições repetidas, tornando a ordem de avaliação relevante.
- O cache de segurança usa caminho absoluto associado a um diretório específico.
- Não há separação clara entre configurações de desenvolvimento, teste e produção.

Decisão: manter Django, mas simplificar e dividir a configuração por ambiente. Produção deve exigir explicitamente DEBUG=False, hosts permitidos, HTTPS e segredo externo. Incluir manage.py check --deploy no processo de release.

### 2.2 URLs e autenticação/autorização — REFATORAR

Arquivos: console/urls.py, decorators.py, models.py, views.py, views_redes.py, views_lab.py, views_lb.py e views_auditoria.py.

Pontos positivos:
- Login e sessão do Django.
- APIs retornam 401/403.
- ADMIN, OPERADOR e LEITOR são considerados no backend.
- DNS/DHCP verificam papel em cada requisição.
- Auditoria registra usuário, perfil, recurso, ação, resultado e correlação.
- A consulta da auditoria limita OPERADOR às próprias ações.
- API do laboratório filtra instâncias por proprietário, exceto ADMIN; tarefas verificam propriedade.

Riscos:
- /auditoria/ está duplicada. A primeira rota tende a ser resolvida antes da segunda; não se deve manter a duplicidade como mecanismo de prioridade.
- A autorização está espalhada entre decorators e views. Uma rota nova pode acabar protegida apenas por login quando exige papel específico.
- api_login_required não diferencia leitura e escrita; algumas views fazem checagem interna, mas o padrão não é uniforme.
- A documentação já registra hostname alterado com sudo diretamente na view.
- Não foi encontrada suíte que teste sistematicamente todos os endpoints para anônimo, LEITOR, OPERADOR e ADMIN.

Decisão: manter os papéis, centralizar permissões por recurso/ação e criar testes parametrizados para cada endpoint e método.

### 2.3 Modelos, tarefas e auditoria — APROVEITAR COM REFATORAÇÃO

Arquivos: console/models.py, console/models_lab.py e migrações.

Pontos positivos:
- UUID para tarefas e instâncias.
- Idempotência trata colisões e evita executar operação repetida.
- Estados explícitos para tarefas e operações.
- Correlação entre tarefa e auditoria.
- Histórico de auditoria mantém o nome do usuário mesmo após remoção da conta.

Riscos:
- LabInstancia.senha armazena credencial da VM em texto claro.
- A senha é enviada ao agente Windows e retornada pela API ao proprietário/ADMIN. A autorização reduz exposição, mas não protege o banco, cópias ou backups.
- Detalhes de auditoria são texto livre; é necessário impedir registro de senhas/tokens.
- Idempotência e transições precisam ser testadas em reinício, timeout e concorrência real.

Decisão: preservar tarefas, UUIDs, estados e auditoria. Redesenhar credenciais com entrega única, redefinição controlada ou criptografia autenticada com chave externa ao banco. Não guardar a chave de descriptografia no mesmo SQLite.

### 2.4 Agente Linux — REIMPLEMENTAR/REFATORAR ANTES DE MIGRAR

Arquivos: infra/console-agent/agent.py, redes.py, balanceador.py, hostname_agente.py, console/agent_client.py e infra/systemd.

Pontos positivos:
- Escuta em loopback e exige token com hmac.compare_digest.
- Rotas, serviços e ações são allowlist.
- Usa subprocess com lista de argumentos, sem shell.
- Configurações têm faixas, validadores, backup e rollback.
- DNS/DHCP têm validação, versionamento e confirmação posterior.

Riscos:
- HTTPServer atende uma requisição por vez; operação lenta bloqueia novas chamadas.
- Content-Length é convertido para inteiro fora do bloco de exceções e só há limite superior. Ausente, inválido ou negativo precisa ser recusado explicitamente.
- O agente roda como root; falha de validação tem impacto elevado.
- A rota que para Apache tenta agendar recuperação automática, mas README registra que o religamento após 90 segundos não funcionou no teste. Considerar não confiável até reteste fora de banda.
- agent_client.py captura exceções amplas e devolve parte do texto da exceção ao cliente.
- É necessário verificar permissões reais dos arquivos de estado, backups, logs e sockets.

Decisão: não migrar o servidor atual como está. Especificar o contrato e reconstruir com servidor concorrente controlado, limites de requisição, timeouts, allowlist tipada, privilégios mínimos e testes de abuso.

### 2.5 Agente Windows / VirtualBox — REFATORAR COM FOCO EM SEGURANÇA

Arquivos: infra/lab-agent/agente.js, iniciar-agente.ps1 e catalogo.json.

Pontos positivos:
- Escuta em loopback, confere origem e token com comparação de tempo constante.
- Usa execFile e argumentos separados para VBoxManage.
- Rotas allowlist, corpo limitado a 10 KiB e validação de nome, UUID, proprietário, senha, CPU e memória.
- Protege VMs externas por nome e metadado de projeto.
- Escritas são serializadas em fila e há idempotência por operacao_id.

Riscos:
- token.key fica no diretório do agente. No Windows, mode 0600 não substitui ACL NTFS explícita; a instalação deve aplicar e verificar ACL.
- A senha do usuário da VM é colocada em extra-data DMI. A alegação de que apenas root no convidado consegue ler precisa ser testada e tratada como segredo acessível ao administrador do host.
- Nem todos os comandos VBoxManage encadeados têm resultado verificado individualmente; falhas parciais podem deixar VM incompleta.
- Logs precisam garantir que senha, token e dados sensíveis nunca sejam gravados.
- A exclusão deve continuar exigindo identidade e estado consistentes antes de remover discos.

Decisão: aproveitar allowlist e execução sem shell; refatorar ACL, segredos, verificação de etapas, logs e recuperação.

### 2.6 Laboratório virtual — REFATORAR ORQUESTRADOR

Arquivos: console/views_lab.py, console/models_lab.py e infra/lab-agent/agente.js.

Pontos positivos:
- Instâncias filtradas por proprietário, exceto ADMIN.
- Ações exigem ADMIN/OPERADOR e verificam propriedade.
- Há cota, reserva de RAM, confirmação RDP e reconciliação banco/host.
- Operações demoradas não ficam presas ao request HTTP.

Riscos:
- Threads daemon dentro do processo Django não são fila durável. Reinício do Gunicorn pode interromper fluxo; reconciliação ajuda, mas não substitui worker persistente.
- A senha da VM é persistida em texto claro.
- Criação/configuração/início são múltiplas chamadas remotas e cada transição precisa ser retomável e idempotente.
- A API de capacidade inclui nomes de outras VMs do host para usuários autenticados; avaliar restrição a ADMIN.

Decisão: preservar regras de negócio; mover orquestração para worker/fila persistente ou máquina de estados recuperável; redesenhar credenciais e testar reinício/timeout.

### 2.7 Balanceador — APROVEITAR LÓGICA, REFATORAR EXECUÇÃO

Arquivos: console/views_lb.py, infra/console-agent/balanceador.py e ADR-006.

A documentação registra experimentos de carga e testes de falha/retorno, incluindo melhora de p95 em cenário de backend lento. É evidência funcional relevante, mas não prova robustez de produção.

Decisão: aproveitar lógica adaptativa e limites de parâmetros se os testes forem reproduzíveis. Refatorar execução privilegiada, persistência, timeouts e isolamento de falhas.

### 2.8 DNS e DHCP — APROVEITAR COM TESTES DE REGRESSÃO

Arquivos: console/views_redes.py, infra/console-agent/redes.py e configurações BIND/Kea.

Pontos positivos:
- Validação de nomes, tipos, IPs, TTL, MAC e faixas.
- Geração e validação antes da aplicação.
- Versionamento, rollback e verificação posterior.
- Subprocess com argumentos separados.
- Evidências reais de consultas DNS e concessões DHCP.

Decisão: preservar regras de domínio e versionamento; separar validação/renderização pura da execução privilegiada; adicionar testes unitários e integração isolada.

### 2.9 FTP, e-mail, SSH e métricas — REFATORAR

Arquivo principal: console/views.py.

A view central concentra métricas, subprocessos, FTP, SMTP/IMAP, SSH e hostname. Isso cria acoplamento e dificulta testes e limites de privilégio. Há respostas que retornam exceções de serviço diretamente ao cliente e entradas de arquivo/nome que exigem validação rigorosa.

Decisão: separar serviços por domínio; validar nomes de arquivos e cabeçalhos; padronizar mensagens públicas e logs internos; mover ações privilegiadas para o agente.

## 3. Testes e evidências

A documentação registra:
- 7 testes Django automatizados em console/tests.py, principalmente idempotência e envio de e-mail com mocks.
- 21 verificações automáticas ponta a ponta do laboratório.
- Testes de integração DNS/DHCP e experimentos de balanceador com evidências.
- Clone limpo com dependências, migrações, manage.py check, 7 testes e endpoints básicos.
- Reinstalação de todos os serviços externos a partir de zero não foi comprovada no T-DEP.

Interpretação: há evidência funcional de laboratório, mas a cobertura automatizada da aplicação e dos agentes é insuficiente para migração segura. Testes manuais documentados não substituem testes repetíveis em CI.

### Testes mínimos antes da primeira migração funcional
1. Matriz de acesso anônimo/LEITOR/OPERADOR/ADMIN por endpoint e método.
2. Configuração de produção: DEBUG=False, hosts, HTTPS, cookies, CSRF e check --deploy.
3. Agente Linux: token inválido, JSON inválido, corpo excessivo, Content-Length inválido/negativo, timeout, concorrência e rota desconhecida.
4. Agente Windows: origem não permitida, token inválido, JSON inválido, corpo excessivo, UUID externo e falhas parciais do VBoxManage.
5. Credenciais: nenhuma senha/token em banco, logs, respostas não autorizadas, backups ou histórico Git.
6. Laboratório: reinício do Django/worker em cada estado intermediário; reconciliação sem excluir VMs erradas.
7. DNS/DHCP: validação, rollback, concorrência, falha de reload e recuperação.
8. Apache: não permitir ação que derrube o painel sem recuperação testada fora de banda.
9. Instalação: clone limpo e instalação automatizada de todos os componentes com verificação de versões e permissões.

## 4. Matriz de decisão consolidada

| Módulo | Decisão | Condição para migrar |
|---|---|---|
| Configuração Django | Refatorar | Ambientes separados; produção fail-closed; deploy checks |
| Login/sessão | Aproveitar + refatorar | Testes de autorização, CSRF e sessão |
| Papéis/permissões | Refatorar | Política central e testes por endpoint |
| Auditoria/tarefas | Aproveitar + refatorar | Sanitização, retenção, correlação e concorrência |
| Agente Linux | Reimplementar/refatorar | Protocolo robusto, privilégio mínimo e testes |
| Agente Windows | Refatorar | ACL NTFS, segredos, verificação de etapas |
| Laboratório VirtualBox | Refatorar | Worker persistente e credenciais seguras |
| DNS/BIND | Aproveitar + refatorar | Testes puros e integração isolada |
| DHCP/Kea | Aproveitar + refatorar | Testes puros e integração isolada |
| Balanceador | Aproveitar lógica + refatorar execução | Reproduzir experimentos e testar falhas |
| FTP/e-mail/SSH | Refatorar | Separar serviços e validar entradas |
| Dashboard/métricas | Refatorar | Isolar coleta e controlar timeouts |
| Templates/CSS/JS | Avaliar depois da API | Acessibilidade, segurança e regressão visual |
| Instaladores/systemd/docs | Refatorar | Instalação limpa e rollback reproduzíveis |
| Evidências/ADRs | Aproveitar como histórico | Reconciliar caminhos, datas e versões |

## 5. Plano de reconstrução recomendado

### Fase 1 — Fundamentos seguros
1. Estrutura Django mínima e configuração por ambiente.
2. Usuários, grupos, autenticação e política de autorização central.
3. Modelos de tarefa e auditoria com testes.
4. CI com lint, testes e verificação de dependências.
5. Documentação de arquitetura e decisões.

### Fase 2 — Executor seguro
1. Especificar contrato backend ↔ agente.
2. Implementar agente mínimo apenas com status de serviços.
3. Autenticação, limites, concorrência, logs e timeouts.
4. Testes de abuso e falhas.
5. Adicionar ações de serviço somente após os testes passarem.

### Fase 3 — Módulos funcionais
Migrar um por vez: métricas → serviços base → FTP/e-mail/SSH → DNS → DHCP → balanceador → laboratório. Cada módulo precisa de testes, evidência e checkpoint antes do próximo.

### Fase 4 — Instalação e release
1. Instalação limpa reproduzível.
2. Segredos fora do repositório e rotação documentada.
3. Backups/rollback testados.
4. Revisão de licenças e créditos.
5. Tag de release e checklist operacional.

## 6. Decisão desta auditoria

**Aprovado:** usar o projeto original como referência funcional e documental; preservar requisitos, regras de negócio, evidências e conceitos arquiteturais revalidados.

**Não aprovado nesta etapa:** copiar diretamente o agente Linux, o campo de senha do laboratório, a configuração Django atual ou a orquestração baseada em threads daemon.

**Próximo checkpoint:** documentar a arquitetura-alvo e contratos de segurança; depois criar estrutura mínima e testes do núcleo de autenticação/autorização.

## 7. Referência externa

A checklist oficial de deploy do Django recomenda executar manage.py check --deploy, não habilitar DEBUG em produção, manter SECRET_KEY fora do controle de versão e configurar ALLOWED_HOSTS, HTTPS e cookies seguros: https://docs.djangoproject.com/en/6.0/howto/deployment/checklist/.

---
**Resultado:** auditoria estática da primeira rodada documentada. Nenhum arquivo do repositório original foi alterado e nenhum código de implementação foi migrado.
