import json
import urllib.request
import urllib.error

AGENT_URL = "http://127.0.0.1:9001"
TOKEN_PATH = "/opt/console-agent/token.key"

def chamar_agente(rota, payload, timeout=15):
    token = open(TOKEN_PATH).read().strip()
    req = urllib.request.Request(
        f"{AGENT_URL}{rota}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Agent-Token": token},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8") or '{"sucesso":false,"erro":"Erro HTTP"}')
    except TimeoutError:
        return 504, {"sucesso": False, "timeout": True, "erro": "Timeout na comunicação com o agente local."}
    except Exception as e:
        return 502, {"sucesso": False, "erro": f"Agente indisponível: {str(e)}"}
