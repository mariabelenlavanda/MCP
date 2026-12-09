# Configuración del servidor: todo se lee del .env, nada está escrito a mano.

import os
from dotenv import load_dotenv

load_dotenv()


def _required(name: str) -> str:  # adaptado de required_env (infrastructure/powerbi.py)
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Falta la variable de entorno {name}")
    return value


TENANT_ID = _required("POWERBI_TENANT_ID")
CLIENT_ID = _required("POWERBI_CLIENT_ID")
CLIENT_SECRET = _required("POWERBI_CLIENT_SECRET")



WORKSPACE_ID = _required("POWERBI_WORKSPACE_ID")
DATASET_ID = _required("POWERBI_DATASET_ID")

# Opcionales, con valor por defecto
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8001"))
HTTP_TIMEOUT_SECONDS = float(os.environ.get("POWERBI_HTTP_TIMEOUT_SECONDS", "60"))
RESULT_MAX_ROWS = int(os.environ.get("POWERBI_RESULT_MAX_ROWS", "1000"))

SCHEMA_SOURCE = os.environ.get("POWERBI_SCHEMA_SOURCE", "infoview").strip().lower()
if SCHEMA_SOURCE not in {"infoview", "api"}:
    raise RuntimeError("POWERBI_SCHEMA_SOURCE debe ser 'infoview' o 'api'")