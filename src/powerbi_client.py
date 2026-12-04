#este es el archivo que va a hablar con PowerBI

import time
import httpx
import msal

from src import config
from src.powerbi_definition import measure_expressions, parse_semantic_model_definition
from pathlib import Path
##################################### PRIMERO VAMOS A COGER EL TOKEN DE CADA PERSONA #############################################
# Esta función hay que adoptarla para que funcione con lo que tenemos nosotros en el config

POWERBI_APP_SCOPES = ["https://analysis.windows.net/powerbi/api/.default"]
POWERBI_DELEGATED_SCOPES = ["https://analysis.windows.net/powerbi/api/Dataset.Read.All"]
POWERBI_API_ROOT = "https://api.powerbi.com/v1.0/myorg"

#conexion API
FABRIC_API_ROOT = "https://api.fabric.microsoft.com/v1"
FABRIC_APP_SCOPES = ["https://api.fabric.microsoft.com/.default"]

_AUTHORITY = f"https://login.microsoftonline.com/{config.TENANT_ID}"

# adaptado de ServicePrincipalTokenProvider y DelegatedDeviceCodeTokenProvider (infrastructure/powerbi.py)
if config.AUTH_MODE == "service_principal":
    _cache = None
    _app = msal.ConfidentialClientApplication(
        client_id=config.CLIENT_ID,
        client_credential=config.CLIENT_SECRET,
        authority=_AUTHORITY,
    )
else:
    # Inicio de sesión de usuario: la sesión se guarda en un archivo para no
    # tener que iniciar sesión cada vez que arranca el servidor.
    _cache = msal.SerializableTokenCache()
    if Path(config.TOKEN_CACHE_PATH).exists():
        _cache.deserialize(Path(config.TOKEN_CACHE_PATH).read_text(encoding="utf-8"))
    _app = msal.PublicClientApplication(
        client_id=config.CLIENT_ID,
        authority=_AUTHORITY,
        token_cache=_cache,
    )
_http = httpx.Client(timeout=config.HTTP_TIMEOUT_SECONDS)


def _token_or_raise(result: dict) -> str:
    token = result.get("access_token")
    if token:
        return token
    code = result.get("error", "token_error")
    description = result.get("error_description", "No error description returned.")
    raise RuntimeError(f"Authentication failed ({code}): {description}")


def _save_cache() -> None:
    if _cache is not None and _cache.has_state_changed:
        Path(config.TOKEN_CACHE_PATH).write_text(_cache.serialize(), encoding="utf-8")


def _delegated_token(scopes: list[str]) -> str:
    # 1) Si ya hay una sesión guardada, la reutiliza sin preguntar nada.
    accounts = _app.get_accounts()
    if accounts:
        result = _app.acquire_token_silent(scopes=scopes, account=accounts[0])
        if result:
            _save_cache()
            return _token_or_raise(result)

    # 2) Si no hay sesión, muestra una dirección y un código para iniciarla.
    flow = _app.initiate_device_flow(scopes=scopes)
    if "user_code" not in flow:
        raise RuntimeError(
            f"No se pudo iniciar el inicio de sesión: {flow.get('error_description', flow)}"
        )
    print(flow["message"], flush=True)
    result = _app.acquire_token_by_device_flow(flow)
    _save_cache()
    return _token_or_raise(result)


def get_access_token() -> str:
    if config.AUTH_MODE == "service_principal":
        return _token_or_raise(_app.acquire_token_for_client(scopes=POWERBI_APP_SCOPES))
    return _delegated_token(POWERBI_DELEGATED_SCOPES)


def get_fabric_access_token() -> str:
    if config.AUTH_MODE == "service_principal":
        return _token_or_raise(_app.acquire_token_for_client(scopes=FABRIC_APP_SCOPES))
    return _delegated_token(FABRIC_APP_SCOPES)


def get_model_definition_raw(format: str = "TMSL") -> httpx.Response:
    token = get_fabric_access_token()
    url = (
        f"{FABRIC_API_ROOT}/workspaces/{config.WORKSPACE_ID}"
        f"/semanticModels/{config.DATASET_ID}/getDefinition"
    )
    return _http.post(
        url,
        headers={"Authorization": f"Bearer {token}"},
        params={"format": format},
    )

def get_measure_dax(measure_name: str) -> dict:
    for m in measure_expressions(get_model_definition()):
        if m["name"] == measure_name:
            return m
    raise RuntimeError(
        f"The measure '{measure_name}' does not exist. "
        "Use describe_table_schema with the table that contains the measures."
    )




_LRO_SLEEP_CAP_SECONDS = 5


def _retry_after_seconds(response: httpx.Response) -> float:
    raw = response.headers.get("Retry-After")
    try:
        seconds = float(raw) if raw is not None else 0.0
    except ValueError:
        seconds = 1.0
    if seconds <= 0:
        return 0.0
    return min(seconds, _LRO_SLEEP_CAP_SECONDS)


def _fabric_get(url: str) -> httpx.Response:
    token = get_fabric_access_token()
    return _http.get(url, headers={"Authorization": f"Bearer {token}"})


def get_model_definition(format: str = "TMSL") -> dict:
    response = get_model_definition_raw(format)
    if response.status_code == 200:
        return response.json()
    if response.status_code != 202:
        raise RuntimeError(
            f"Fabric returned HTTP {response.status_code}: {response.text[:500]}"
        )

    operation_id = response.headers.get("x-ms-operation-id", "").strip()
    retry_after = _retry_after_seconds(response)
    deadline = time.monotonic() + config.HTTP_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if retry_after:
            time.sleep(retry_after)
        state_response = _fabric_get(f"{FABRIC_API_ROOT}/operations/{operation_id}")
        if state_response.is_error:
            raise RuntimeError(
                f"Fabric returned HTTP {state_response.status_code}: {state_response.text[:500]}"
            )
        status = state_response.json().get("status")
        if status == "Succeeded":                    
            result = _fabric_get(f"{FABRIC_API_ROOT}/operations/{operation_id}/result")
            if result.is_error:
                raise RuntimeError(
                    f"Fabric returned HTTP {result.status_code}: {result.text[:500]}"
                )
            return result.json()
        if status in {"Failed", "Cancelled"}:
            raise RuntimeError(f"Fabric: the operation ended with status {status}: {state_response.text[:500]}")
        retry_after = _retry_after_seconds(state_response) or 1
    raise RuntimeError("Timed out waiting for Fabric.")

###################################### SEGUNDO PASO PARA PODER VER LAS CONSULTAS ################################################

## Ahora vamos a limpiar la respuesta que nos da
def _normalize_result(payload: dict) -> dict:
    results = payload.get("results")
    if not isinstance(results, list) or not results:
        raise RuntimeError("Power BI returned no results.")

    first_result = results[0]
    if first_result.get("error"):
        raise RuntimeError(f"DAX query failed: {first_result['error']}")

    tables = first_result.get("tables") or []
    if not tables:
        return {"rows": [], "row_count": 0, "truncated": False}

    rows = tables[0].get("rows") or []
    truncated = len(rows) > config.RESULT_MAX_ROWS        
    return {
        "rows": rows[:config.RESULT_MAX_ROWS],             
        "row_count": min(len(rows), config.RESULT_MAX_ROWS),               
        "truncated": truncated,
    }


def execute_query(dax_query: str) -> dict:
    dax_query = dax_query.strip() #comprobación de si es un query correctamente formado
    if not dax_query:
        raise RuntimeError("dax_query es obligatorio.")
    if "EVALUATE" not in dax_query.upper():
        raise RuntimeError("dax_query must contain an EVALUATE statement.")

    token = get_access_token()
    url = (
        f"{POWERBI_API_ROOT}/groups/{config.WORKSPACE_ID}"
        f"/datasets/{config.DATASET_ID}/executeQueries"
    )
    response = _http.post(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        json={
            "queries": [{"query": dax_query}],
            "serializerSettings": {"includeNulls": True},
        },
    )
    if response.is_error:
        raise RuntimeError(
            f"Power BI returned HTTP {response.status_code}: {response.text[:500]}"
        )
    return _normalize_result(response.json())

############ VER LA LISTA DE LAS TABLAS #######################
_AUTO_DATE_PREFIXES = ("LocalDateTable_", "DateTableTemplate_")
_API_TYPES = {
    "dateTime": "Date",
    "double": "Number",
    "int64": "Integer",
    "string": "Text",
}

def _touches_auto_date(relationship: dict) -> bool:
    return relationship["from"].startswith(_AUTO_DATE_PREFIXES) or relationship["to"].startswith(_AUTO_DATE_PREFIXES)


def _list_tables_infoview() -> list[dict]:
    result = execute_query("EVALUATE INFO.VIEW.TABLES()")
    tables = []
    for row in result["rows"]:
        if row["[IsHidden]"]:
            continue
        tables.append({
            "name": row["[Name]"],
            "description": row.get("[Description]"),
        })
    return tables


def _describe_table_infoview(table_name: str) -> dict:
    columns_result = execute_query("EVALUATE INFO.VIEW.COLUMNS()")
    measures_result = execute_query("EVALUATE INFO.VIEW.MEASURES()")

    columns = []
    for row in columns_result["rows"]:
        if row["[Table]"] != table_name or row["[IsHidden]"]:
            continue
        columns.append({
            "name": row["[Name]"],
            "data_type": row["[DataType]"],
            "description": row.get("[Description]"),
        })

    measures = []
    for row in measures_result["rows"]:
        if row["[Table]"] != table_name or row["[IsHidden]"]:
            continue
        measures.append({
            "name": row["[Name]"],
            "data_type": row["[DataType]"],
            "description": row.get("[Description]"),
        })

    relationships_result = execute_query("EVALUATE INFO.VIEW.RELATIONSHIPS()")
    relationships = []
    for row in relationships_result["rows"]:
        if not row["[IsActive]"]:
            continue
        if row["[FromTable]"] != table_name and row["[ToTable]"] != table_name:
            continue
        relationships.append({
            "from": f"{row['[FromTable]']}[{row['[FromColumn]']}]",
            "to": f"{row['[ToTable]']}[{row['[ToColumn]']}]",
            "from_cardinality": row["[FromCardinality]"],
            "to_cardinality": row["[ToCardinality]"],
        })
    relationships = [r for r in relationships if not _touches_auto_date(r)]

    if not columns and not measures:
        raise RuntimeError(
            f"The table '{table_name}' does not exist or has no visible columns or measures. "
            "Use list_available_tables."
        )

    return {
        "table": table_name,
        "columns": columns,
        "measures": measures,
        "relationships": relationships,
    }




def _get_schema() -> dict:
    return parse_semantic_model_definition(get_model_definition())

def _list_tables_api() -> list[dict]:
    schema = _get_schema()
    tables = []
    for t in schema["tables"]:               
        tables.append({
            "name": t["name"],
            "description": t.get("description"),
        })
    return tables

"""
“El repo original obtiene el esquema con la API de Fabric, que exige permisos de escritura sobre el modelo. 
Probé alternativas y INFO.VIEW.* funciona con permisos de solo lectura, así que lo sustituí por consultas DAX y 
mantuve el formato de salida del original.”
"""

def _describe_table_api(table_name: str) -> dict:
    schema = _get_schema()

    table = None
    for t in schema["tables"]:
        if t["name"] == table_name:
            table = t
    if table is None:
        raise RuntimeError(
            f"La tabla '{table_name}' no existe. Usa list_available_tables."
        )

    measures = []
    for m in schema["measures"]:
        if m["table"] == table_name:       
            measures.append(m)

    relationships = []
    for r in schema["relationships"]:
        if r["from"].startswith(f"{table_name}[") or r["to"].startswith(f"{table_name}["):
            relationships.append(r)
    relationships = [r for r in relationships if not _touches_auto_date(r)]
    for item in table["columns"] + measures:
        if "data_type" in item:
            item["data_type"] = _API_TYPES.get(item["data_type"], item["data_type"])
    return {
        "table": table_name,
        "columns": table["columns"],
        "measures": measures,
        "relationships": relationships,
    }

def list_tables() -> list[dict]:
    if config.SCHEMA_SOURCE == "api":
        return _list_tables_api()
    return _list_tables_infoview()


def describe_table(table_name: str) -> dict:
    if config.SCHEMA_SOURCE == "api":
        return _describe_table_api(table_name)
    return _describe_table_infoview(table_name)