# ADR-006 · Serviço exclusivo: balanceamento adaptativo com HAProxy (opção 11)

- **Situação:** Aceita (implementada e testada na Sprint 4, 2026-12-04) · **Validação do professor:** pelo Google Classroom. O Prof. Matias publicou a atividade do Projeto Final, e cada aluno registrou o seu serviço exclusivo num comentário da postagem; este projeto registrou a opção 11 (balanceamento adaptativo com HAProxy). Comentário feito em 2026-11-26, antes da implementação (2026-12-04) (exigida antes da implementação, seção 8.4)
- **Requisitos:** RF-EXT-01 a RF-EXT-05

## Registro do serviço exclusivo (seção 8.4)
| Campo | Valor |
|---|---|
| Responsável | Alex (`Aleks01-hub`) |
| Categoria | 11 · Balanceamento adaptativo |
| Software | HAProxy 3.0.11-1+deb13u5 (Debian 13) + controlador próprio `lb-adaptativo` (Python) |
| Problema | Um único servidor de aplicação degrada sob carga ou falha sem aviso; o balanceador distribui requisições, detecta lentidão/falha e ajusta pesos sozinho |
| Utilidade empresarial | Manter o site/intranet respondendo durante picos e manutenção de um nó, sem intervenção manual |
| Operações do console | Ver estado e pesos dos backends, latência medida, habilitar/drenar backend, alterar peso manual, ligar/desligar política adaptativa, logs |
| Recursos necessários | HAProxy no Debian; 2 ou 3 backends HTTP de teste (3 processos `lb-backend@web1..3` no próprio Debian, portas 8081–8083, ~80 MB de RAM no total); gerador de carga próprio `carga.py` no Ubuntu |
| Testes | T-EXT-01 (operação pelo console com efeito no cliente), T-EXT-02 (falha controlada, correção e reteste), experimento de carga |
| Validação | Experimento de 5 rodadas em 2026-12-04 (ver [07](../07-testes.md#t-ext-01-e-t-ext-02-sprint-4)) |

## Contexto
O incremento 4 deve ser exclusivo na turma, ter operação real pelo console, configuração persistente, validação, logs, autorização, auditoria e um experimento com hipótese, carga controlada, métricas, comparação e limites.

## Alternativas
1. **Nginx upstream.** Pesos estáticos; ajuste em tempo de execução exige recarga.
2. **HAProxy com health checks e Runtime API.** `set server ... weight`, `disable/enable server` e `show stat` sem recarga, pelo socket administrativo.
3. **LVS/keepalived.** Camada 4, sem métricas HTTP por requisição.

## Decisão
Opção 2, com o laço num serviço próprio (`lb-adaptativo`, usuário `lbctl`) em vez de dentro do agente. A cada 2 s ele mede cada backend com uma sonda ativa, soma a taxa de erros 5xx lida do `show stat`, calcula uma EWMA (α = 0,5) e define `peso = 100 × (ref / max(EWMA, 50 ms))²`, entre 1 e 100, com histerese de 10 %; o console só pede operações da lista. Alterações de configuração persistente passam por `haproxy -c -f` antes de recarregar, com versão anterior.

## Hipótese do experimento
Com um backend artificialmente lento (atraso injetado), a política adaptativa reduz a latência p95 e a taxa de erros em relação ao round-robin estático, sob a mesma carga. Esperado: p95 do fixo acima de 400 ms com +400 ms em web2 e ~10 % de erros com 30 % de falhas em web2; adaptativo perto do normal e abaixo de 1 % de erros. Carga: `carga.py`, 10 clientes em malha fechada, 60 s por rodada, timeout 5 s. **Obtido:** p95 415 → 120 ms e vazão 75 → 150 req/s (lento); erros 8,83 → 0,87 % (falhas); fatia de web2 33 % → 2–3 %. **Limites:** p99 segue alto (436 ms) pelo peso mínimo; reação leva 1–3 ciclos (2–6 s); backends no mesmo Debian; uma pausa de ~15 s do ambiente na rodada A por falta de RAM no host.

## Consequências
- (+) Ajuste sem recarga; métricas nativas.
- (−) Um único HAProxy é ponto único de falha (fora do escopo).
- (−) O laço de controle precisa de histerese para não oscilar pesos.
