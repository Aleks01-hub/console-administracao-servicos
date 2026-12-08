# ADR-004 · Django + SQLite para console, auditoria e tarefas

- **Situação:** Aceita (Parte 1, mantida na entrega final) · **Data:** 2026-10-31 (fonte: data de modificação dos arquivos gerados pelo `django-admin startproject`, `manage.py`, `core/asgi.py`, `core/wsgi.py` e `core/__init__.py`, todos 2026-10-31 15:52 −03; não há commit dessa época)
- **Requisitos:** RF-AUT-*, RF-AUD-*, RF-TAR-01

## Contexto
O enunciado deixa livre a escolha de linguagem, framework e banco, desde que justificada. Precisamos de autenticação com hash de senha, sessões, CSRF, ORM parametrizado (contra SQL injection), templates com escape automático (contra XSS) e migrações.

## Alternativas
1. **Flask/FastAPI + SQLAlchemy.** Mais leve, mas login, sessão, CSRF, grupos e admin teriam de ser montados à mão.
2. **Node.js/Express.** Exige outra linguagem além do Python já usado nos scripts e no agente.
3. **Django + PostgreSQL.** Robusto, mas mais um serviço para administrar em uma VM de laboratório.
4. **Django + SQLite.**

## Decisão
Opção 4. Django fornece `auth` (PBKDF2, grupos ADMIN/OPERADOR/LEITOR), sessões, CSRF, ORM e migrações. SQLite guarda usuários, `AuditoriaEvento` e `TarefaOperacao`; a "fila" de tarefas é a própria tabela (o enunciado admite fila no banco).

## Consequências
- (+) Segurança padrão do framework; um único arquivo de banco simples de copiar e restaurar.
- (−) SQLite serializa escritas: adequado a um servidor e poucos usuários simultâneos. A trava de concorrência por módulo (409) reduz conflitos.
- (−) Para a reserva de capacidade do laboratório (Sprint 3) a admissão roda em `transaction.atomic()` e a primeira escrita é um `UPDATE` na linha `LabControle(id=1)` (no SQLite isso trava o banco inteiro para escrita até o fim da transação; `select_for_update` não é usado porque o SQLite o ignora). Aceitável no volume testado: T-VDI-04 passou (cota 409, repetição sem clone duplicado) no roteiro de 21/21 verificações.
- Migrar para PostgreSQL depois exige só trocar `DATABASES` e rodar `migrate` + `dumpdata/loaddata`.
