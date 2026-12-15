from langchain.tools import tool
from ml.kg_utils import get_connector
from ml.kg_ingestion import record_deployment as _record_deployment
import logging
import os
import requests
import time
import uuid

logger = logging.getLogger("agent_tools")

def _trigger_airflow_dag(pipeline_name: str, parameters: dict | None = None) -> str:
    """
    Attempts to trigger a real Airflow DAG run via the Airflow REST API
    (POST /api/v1/dags/{dag_id}/dagRuns).

    Airflow connection details must be configured via env vars:
      - AIRFLOW_BASE_URL (e.g. http://localhost:8080)
      - AIRFLOW_USERNAME / AIRFLOW_PASSWORD

    If Airflow isn't configured or isn't reachable, this returns an explicit,
    honest "not triggered" message instead of fabricating a success response -
    the caller must never claim a pipeline was started unless the Airflow API
    actually confirmed it.
    """
    base_url = os.getenv("AIRFLOW_BASE_URL")
    username = os.getenv("AIRFLOW_USERNAME")
    password = os.getenv("AIRFLOW_PASSWORD")

    if not base_url or not username or not password:
        logger.warning(
            f"Airflow trigger requested for '{pipeline_name}' but AIRFLOW_BASE_URL/"
            f"AIRFLOW_USERNAME/AIRFLOW_PASSWORD are not configured. Not triggering."
        )
        return (
            f"Pipeline trigger NOT performed for '{pipeline_name}': Airflow is not "
            f"configured in this deployment (missing AIRFLOW_BASE_URL/AIRFLOW_USERNAME/"
            f"AIRFLOW_PASSWORD). No DAG run was started."
        )

    dag_run_id = f"manual__{time.strftime('%Y-%m-%dT%H:%M:%S')}_{str(uuid.uuid4())[:8]}"
    payload = {"dag_run_id": dag_run_id, "conf": parameters or {}}
    url = f"{base_url.rstrip('/')}/api/v1/dags/{pipeline_name}/dagRuns"

    try:
        resp = requests.post(
            url,
            json=payload,
            auth=(username, password),
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        real_run_id = data.get("dag_run_id", dag_run_id)
        logger.info(f"Triggered Airflow DAG '{pipeline_name}', run id: {real_run_id}")
        return (
            f"Successfully triggered pipeline '{pipeline_name}'. "
            f"Execution ID: {real_run_id}. Monitor status in Airflow UI."
        )
    except Exception as e:
        logger.error(f"Failed to trigger Airflow DAG '{pipeline_name}': {e}")
        return (
            f"Pipeline trigger FAILED for '{pipeline_name}': could not reach the "
            f"Airflow API ({str(e)}). No DAG run was started."
        )


def _get_airflow_dag_run_status(dag_id: str, dag_run_id: str) -> str:
    """
    Polls the Airflow REST API for the status of a specific DAG run
    (GET /api/v1/dags/{dag_id}/dagRuns/{dag_run_id}).

    Mirrors `_trigger_airflow_dag`'s env var checks and honest-failure
    pattern: never fabricates a status if Airflow is unreachable or
    unconfigured.
    """
    base_url = os.getenv("AIRFLOW_BASE_URL")
    username = os.getenv("AIRFLOW_USERNAME")
    password = os.getenv("AIRFLOW_PASSWORD")

    if not base_url or not username or not password:
        logger.warning(
            f"Pipeline status requested for '{dag_id}' run '{dag_run_id}' but "
            f"AIRFLOW_BASE_URL/AIRFLOW_USERNAME/AIRFLOW_PASSWORD are not configured."
        )
        return (
            f"Pipeline status NOT available for '{dag_id}' run '{dag_run_id}': "
            f"Airflow is not configured in this deployment (missing "
            f"AIRFLOW_BASE_URL/AIRFLOW_USERNAME/AIRFLOW_PASSWORD)."
        )

    url = f"{base_url.rstrip('/')}/api/v1/dags/{dag_id}/dagRuns/{dag_run_id}"

    try:
        resp = requests.get(url, auth=(username, password), timeout=10)
        resp.raise_for_status()
        data = resp.json()
        state = data.get("state", "unknown")
        start_date = data.get("start_date", "unknown")
        end_date = data.get("end_date", "unknown")
        logger.info(f"Pipeline '{dag_id}' run '{dag_run_id}' status: {state}")
        return (
            f"Pipeline '{dag_id}' run '{dag_run_id}' is '{state}'. "
            f"Started: {start_date}. Ended: {end_date}."
        )
    except Exception as e:
        logger.error(f"Failed to fetch status for '{dag_id}' run '{dag_run_id}': {e}")
        return (
            f"Pipeline status check FAILED for '{dag_id}' run '{dag_run_id}': "
            f"could not reach the Airflow API ({str(e)})."
        )


@tool
def get_pipeline_status(pipeline_name: str, dag_run_id: str):
    """
    Checks the status of a specific Airflow DAG run via the Airflow REST API.

    Args:
        pipeline_name (str): The DAG ID (e.g. 'enhanced_ml_pipeline' or
            'news_data_pipeline'), the same value passed to
            `trigger_ml_pipeline`/`trigger_news_data_pipeline`.
        dag_run_id (str): The execution ID returned when the pipeline was
            triggered (e.g. 'manual__2026-09-27T...').

    Returns:
        str: The DAG run's state (queued/running/success/failed) and
        start/end times, or an explicit message stating the status could
        not be retrieved (Airflow not configured or unreachable). This
        never fabricates a status.
    """
    return _get_airflow_dag_run_status(pipeline_name, dag_run_id)


@tool
def trigger_ml_pipeline(pipeline_name: str = "enhanced_ml_pipeline", parameters: dict = None):
    """
    Triggers an ML pipeline in Airflow via the Airflow REST API.

    Args:
        pipeline_name (str): The name of the DAG ID to trigger. Defaults to 'enhanced_ml_pipeline'.
        parameters (dict): Optional JSON parameters to pass to the pipeline execution.

    Returns:
        str: A message confirming the real Airflow execution ID, or an explicit
        message stating the trigger was not performed (Airflow not configured
        or unreachable). This never fabricates a success response.
    """
    return _trigger_airflow_dag(pipeline_name, parameters)


@tool
def trigger_news_data_pipeline(pipeline_name: str = "news_data_pipeline", parameters: dict = None):
    """
    Triggers the news ETL/ELT pipeline in Airflow via the Airflow REST API.

    Returns a real Airflow execution ID on success, or an explicit message
    stating the trigger was not performed (Airflow not configured or
    unreachable). This never fabricates a success response.
    """
    return _trigger_airflow_dag(pipeline_name, parameters)

@tool
def get_kg_schema():
    """
    Returns the schema of the Knowledge Graph, including Node Labels and Relationship Types.
    Use this before querying the KG to understand the data model.
    """
    schema_info = """
    **Node Labels:**
    - Model (id, name, version, framework, description)
    - Experiment (id, name, status, created_at)
    - Run (id, name, status, metrics, parameters)
    - Deployment (id, name, cluster, image, replicas)

    **Common Relationships:**
    - (:Run)-[:BELONGS_TO]->(:Experiment)
    - (:Model)-[:PRODUCED_BY]->(:Run)
    - (:Deployment)-[:SERVES]->(:Model)
    """
    return schema_info

@tool
def query_knowledge_graph(query: str):
    """
    Queries the Knowledge Graph (Neo4j) to retrieve information about models, datasets, or deployments.
    
    Args:
        query (str): Cypher query string. e.g., "MATCH (m:Model) RETURN m.name, m.version"
        
    Returns:
        list: A list of records found.
    """
    connector = get_connector()
    try:
        results = connector.run_query(query)
        if not results:
            return "No results found."
        return str(results)
    except Exception as e:
        return f"Error querying KG: {str(e)}"
    finally:
        connector.close()

@tool
def record_deployment(model_name: str, model_version: str, cluster: str,
                       image: str, replicas: int = 1):
    """
    Records that a model has been deployed, creating/updating a Deployment
    node and its (:Deployment)-[:SERVES]->(:Model) relationship in the
    Knowledge Graph.

    This is the ONLY sanctioned write path for the agent - it reuses the
    validated, parameterized write helper in `ml/kg_ingestion.py` (the same
    one the kg_pipeline Airflow DAG trusts for ingestion) instead of
    building or running arbitrary Cypher. `query_knowledge_graph` remains
    strictly read-only.

    Args:
        model_name (str): Name of the already-ingested Model (must already
            exist in the KG, e.g. from a prior training run).
        model_version (str): Version of that Model.
        cluster (str): Target cluster/environment, e.g. 'prod' or 'staging'.
        image (str): Container image reference being deployed.
        replicas (int): Number of replicas. Defaults to 1.

    Returns:
        str: Confirmation naming the created/updated Deployment node, or an
        explicit error if no matching Model exists in the graph yet.
    """
    result = _record_deployment(model_name, model_version, cluster, image, replicas)
    if result["status"] == "ok":
        return (
            f"Recorded deployment '{result['deployment_id']}': "
            f"model '{model_name}' v{model_version} -> cluster '{cluster}' "
            f"(image={image}, replicas={replicas})."
        )
    return result["message"]


@tool
def check_system_health():
    """
    Checks the health of the inference service and other components.
    
    Returns:
        str: Health status report.
    """
    health_status = []
    
    # 1. Check Inference API
    try:
        api_url = os.getenv("API_URL", "http://localhost:8000")
        resp = requests.get(f"{api_url}/health", timeout=2)
        if resp.status_code == 200:
            health_status.append(f"[OK] Inference API: {resp.json()}")
        else:
            health_status.append(f"[WARN] Inference API: Returned {resp.status_code}")
    except Exception as e:
        health_status.append(f"[ERR] Inference API: Unreachable ({str(e)})")

    # 2. Check Database - actually attempt a connection (#18) rather than
    # just confirming the driver object was constructed, which previously
    # reported [OK] even when Neo4j was completely unreachable.
    connector = None
    try:
        connector = get_connector()
        if not connector.driver:
            health_status.append(
                "[ERR] Knowledge Graph Connector: Not configured (no driver)"
            )
        else:
            connector.driver.verify_connectivity()
            health_status.append("[OK] Knowledge Graph Connector: Reachable")
    except Exception as e:
        health_status.append(f"[ERR] Knowledge Graph Connector: Unreachable ({str(e)})")
    finally:
        if connector:
            connector.close()

    # 3. Check Airflow
    health_status.append(_check_airflow_health())

    return " | ".join(health_status)


def _check_airflow_health() -> str:
    """
    Checks Airflow's own REST API health endpoint (GET /api/v1/health) using
    the same env vars and honest-failure pattern as _trigger_airflow_dag: it
    never reports Airflow as healthy unless the API actually confirmed it.
    """
    base_url = os.getenv("AIRFLOW_BASE_URL")
    username = os.getenv("AIRFLOW_USERNAME")
    password = os.getenv("AIRFLOW_PASSWORD")

    if not base_url:
        return "[WARN] Airflow: not configured (missing AIRFLOW_BASE_URL)"

    url = f"{base_url.rstrip('/')}/api/v1/health"
    try:
        auth = (username, password) if username and password else None
        resp = requests.get(url, auth=auth, timeout=5)
        resp.raise_for_status()
        data = resp.json()
        scheduler_status = (
            data.get("scheduler", {}).get("status", "unknown")
            if isinstance(data, dict)
            else "unknown"
        )
        if scheduler_status.lower() == "healthy":
            return f"[OK] Airflow: Scheduler {scheduler_status}"
        return f"[WARN] Airflow: Scheduler status is '{scheduler_status}'"
    except Exception as e:
        return f"[ERR] Airflow: Unreachable ({str(e)})"
