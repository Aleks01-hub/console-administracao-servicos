# CHECKPOINT-00 — Baseline do projeto

**Data:** 2026-12-07  
**Projeto:** Console de Administração de Serviços  
**Repositório de referência:** https://github.com/Aleks01-hub/console-administracao-servicos  
**Repositório novo:** https://github.com/Aleks01-hub/console-administracao-servicos-rebuild

## 1. Objetivo

Reconstruir o projeto em um repositório independente, adotando uma abordagem de limpeza: auditar o que existe, aproveitar o que estiver correto, refatorar o que estiver frágil e reimplementar componentes quando isso for mais seguro ou sustentável.

O repositório original será mantido intacto como referência. Nenhum código foi migrado nesta etapa.

## 2. Referência congelada

- Repositório original: privado.
- Branch de referência: `main`.
- Commit de referência observado: `e64fc5ed9678dfb0b4132d61f47a40d9c127d2eb`.
- Árvore inventariada: 186 itens.

Este commit identifica o estado do projeto consultado durante a auditoria inicial. Caso o original avance, a reconstrução deverá continuar usando esta referência, salvo decisão explícita de atualizar o baseline.

## 3. Inventário funcional identificado

- Autenticação, sessão e perfis ADMIN, OPERADOR e LEITOR.
- Dashboard de métricas e monitoramento.
- Gerenciamento e configuração de serviços Linux.
- Integrações FTP, SMTP/IMAP e SSH.
- Auditoria e tarefas.
- DNS com BIND 9.
- DHCPv4 com Kea.
- HTTPS e Apache como proxy reverso.
- Laboratório VirtualBox por agente Windows.
- Balanceamento adaptativo com HAProxy.
- Testes, evidências, instaladores, documentação e ADRs.

## 4. Arquitetura e tecnologias identificadas

- Aplicação web em Django/Python, com templates, CSS e JavaScript.
- SQLite documentado como banco de dados.
- Agente Linux em Python.
- Agente Windows em Node.js, PowerShell e VBoxManage.
- Integrações com Apache, systemd, BIND, Kea e HAProxy.

## 5. Pontos que exigem auditoria aprofundada

1. Configuração Django com `DEBUG = True`: verificar contexto, exposição e configuração segura para produção.
2. Declarações duplicadas para `/auditoria/` em `console/urls.py`.
3. Dependências e versões registradas em `requirements.txt`.
4. Segurança, autenticação, validação e privilégios dos agentes Linux e Windows.
5. Tratamento de segredos, variáveis de ambiente e arquivos `.env`.
6. Consistência entre caminhos/nomes citados na documentação e a árvore real.
7. Separar funcionalidades comprovadas por testes/evidências de funcionalidades apenas planejadas, parciais ou não verificadas.
8. Verificar licenças de bibliotecas, assets e componentes de terceiros.
9. Revisar o risco operacional de administrar o próprio Apache pelo painel. A documentação registra que parar o Apache pode derrubar o painel e que o religamento automático após 90 segundos não funcionou.

Esses itens são alertas de auditoria, não conclusões definitivas sobre vulnerabilidades ou falhas. Cada um deverá ser confirmado no código e nos testes antes de qualquer correção.

## 6. Critérios para decidir o destino dos componentes

- **Aproveitar:** código compreensível, testável, seguro e alinhado ao desenho desejado.
- **Refatorar:** funcionalidade útil, mas com acoplamento, duplicação, inconsistências ou cobertura insuficiente.
- **Reimplementar:** componente inseguro, não confiável, difícil de manter ou incompatível com a arquitetura escolhida.
- **Descartar:** código sem uso ou funcionalidade sem justificativa no escopo aprovado.

Nenhum componente será migrado apenas por existir no projeto original.

## 7. Integridade e histórico

- O repositório original não deve ser alterado durante a reconstrução.
- O novo repositório terá histórico próprio, registrando o trabalho efetivamente realizado nesta reconstrução.
- Não serão removidos ou adulterados créditos e coautorias do histórico original.
- Antes de mudanças relevantes, criar checkpoints claros e verificáveis.
- Não copiar segredos, credenciais, dados pessoais ou configurações sensíveis para o novo repositório.

## 8. Estado deste checkpoint

- [x] Repositório original identificado.
- [x] Commit de referência registrado.
- [x] Inventário funcional inicial realizado.
- [x] Principais pontos de auditoria registrados.
- [x] Novo repositório privado criado e verificado.
- [x] Baseline registrado no novo repositório.
- [ ] Auditoria aprofundada por módulo.
- [ ] Decisão documentada de aproveitar/refatorar/reimplementar cada módulo.
- [ ] Migração controlada do primeiro módulo.

**Estado atual:** baseline documentado; nenhum código de implementação foi migrado.

## 9. Próxima etapa

Realizar uma auditoria aprofundada da estrutura e dos módulos do repositório original, começando pela configuração, autenticação, permissões e agentes. Produzir uma matriz de avaliação por módulo antes de iniciar a migração.
