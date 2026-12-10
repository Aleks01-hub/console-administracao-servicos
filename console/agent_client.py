import json
import urllib.request
import urllib.error

AGENT_URL = "http://127.0.0.1:9001"
TOKEN_PATH = "/opt/console-agent/token.key"


def _identidade(user):
    """Usuário e perfil que o agente usa para reaplicar a matriz de permissões."""
    if user is None or not getattr(user, "is_authenticated", False):
        return "-", "LEITOR"
    from .models import _perfil_user
    return user.username, _perfil_user(user)


def chamar_agente(rota, payload, timeout=15, user=None):
    """Chama o console-agent. Sem `user`, o agente trata o pedido como LEITOR (só consultas)."""
    token = open(TOKEN_PATH).read().strip()
    usuario, perfil = _identidade(user)
    req = urllib.request.Request(
        f"{AGENT_URL}{rota}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Agent-Token": token,
                 "X-Console-Usuario": usuario, "X-Console-Perfil": perfil},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8") or "{}") or {"sucesso": False, "erro": "Erro HTTP"}
        except ValueError:
            return e.code, {"sucesso": False, "erro": f"Erro HTTP {e.code} do agente."}
    except TimeoutError:
        return 504, {"sucesso": False, "timeout": True, "erro": "Timeout na comunicação com o agente local."}
    except Exception as e:
        return 502, {"sucesso": False, "indisponivel": True, "erro": f"Agente indisponível: {str(e)}"}
