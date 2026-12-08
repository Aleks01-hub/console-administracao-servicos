# ADR-002 · DNS com BIND 9 e estado JSON como fonte da verdade

- **Situação:** Aceita (Sprint 2) · **Data:** 2026-12-03
- **Requisitos:** RF-DNS-01 a RF-DNS-07, RNF-CONF-01, RNF-CONF-02

## Contexto
O incremento 1 pede zona direta `empresa.test` (SOA, NS, A, MX) e reversa com PTR, CRUD de registros pelo console com validação, versão anterior, restauração, serial atualizado, confirmação da carga e sem resolvedor aberto.

## Alternativas
1. **Editar o arquivo de zona como texto** (regex por linha). Frágil; difícil detectar duplicidade e conflito de CNAME.
2. **DNS dinâmico (`nsupdate` + TSIG).** Elegante, mas o BIND passa a reescrever o arquivo (journal `.jnl`), o versionamento por arquivo fica confuso e a restauração exige congelar a zona.
3. **Estado estruturado em JSON, zonas geradas a partir dele.** O agente valida o modelo, renderiza as duas zonas, valida com `named-checkzone`, versiona e recarrega.
4. **Outro servidor (dnsmasq, PowerDNS com API).** dnsmasq mistura DNS e DHCP; PowerDNS exige banco próprio.

## Decisão
Opção 3 com BIND 9: `/var/lib/console-agent/dns/registros.json` é a fonte da verdade; `redes._dns_render` gera `db.empresa.test` e `db.192.168.100` (PTR automático a partir do primeiro A de cada IP). Fluxo: validar → candidato → `named-checkzone` (direta e reversa) → salvar versão (estado + zonas + motivo) → troca atômica → `named-checkconf` → `rndc reload` de cada zona → conferir com `dig @127.0.0.1 SOA` que o serial publicado é o novo → senão rollback.

## Justificativa
- Validação semântica (tipos A/CNAME/MX/TXT, IP dentro de 192.168.100.0/24, TTL 60–86400, duplicidade, CNAME exclusivo) antes da validação sintática do BIND.
- Restaurar é reaplicar um JSON antigo pelo mesmo fluxo, com serial novo (sempre crescente).
- Registros de infraestrutura (`servidor`, `ns1`) protegidos contra alteração.
- Segurança: ACL `lab` em `allow-query`/`allow-recursion`, `listen-on` só em 127.0.0.1 e 192.168.100.10, `allow-transfer none`, versão oculta.

## Consequências
- (+) Sucesso só com serial publicado conferido; rollback automático.
- (+) Versões legíveis em disco, com motivo.
- (−) Edição manual das zonas em `/etc/bind/zones/` é sobrescrita na próxima operação do console; documentado no manual.
- (−) Tipos editáveis limitados a A, CNAME, MX e TXT (suficiente para o escopo).
