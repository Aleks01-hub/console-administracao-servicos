# /opt/console-agent/autorizacao.py
# Autorização também no executor (seção 2: "autorização aplicada pelo backend e pelo executor remoto").
# O token autentica o backend; o backend informa em X-Console-Usuario / X-Console-Perfil quem pediu a ação,
# e o agente reaplica a matriz de permissões da seção 7. Sem cabeçalho de perfil o pedido é tratado como
# LEITOR (só consultas). Isso não substitui o token: protege contra um defeito do backend que deixe
# passar uma escrita de quem não pode, e deixa o usuário registrado no journal do agente.
LEITURA = {
    "/service": ("acao", {"status"}),
    "/config": ("modo", {"ler"}),
    "/dns": ("op", {"status", "listar", "logs", "versoes", "consultar", "validar"}),
    "/dhcp": ("op", {"status", "listar", "logs", "versoes", "consultar", "validar"}),
    "/lb": ("op", {"status", "logs", "ajustes", "validar", "versoes"}),
    "/hostname": ("op", {"ler"}),
}
SO_ADMIN = {
    "/config": ("modo", None),                      # qualquer alteração de configuração
    "/hostname": ("op", None),
    "/dns": ("op", {"restaurar"}),
    "/dhcp": ("op", {"restaurar"}),
    "/lb": ("op", {"configurar", "restaurar"}),
}
PERFIS_VALIDOS = {"ADMIN", "OPERADOR", "LEITOR"}


def autorizar(rota, p, perfil):
    """Devolve None se o perfil pode executar o pedido; senão a mensagem de recusa."""
    perfil = perfil if perfil in PERFIS_VALIDOS else "LEITOR"
    campo, leituras = LEITURA.get(rota, ("op", set()))
    valor = str(p.get(campo, "ler" if rota in ("/config", "/hostname") else "")).strip().lower()
    if valor in leituras:
        return None
    if perfil not in ("ADMIN", "OPERADOR"):
        return f"Perfil {perfil} não pode executar '{valor or '?'}' em {rota}."
    if rota in SO_ADMIN:
        campo_a, ops_admin = SO_ADMIN[rota]
        if (ops_admin is None or valor in ops_admin) and perfil != "ADMIN":
            return f"Somente ADMIN pode executar '{valor}' em {rota}."
    return None
