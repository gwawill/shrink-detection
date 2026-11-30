"""Where everything lives in Databricks.

Free Edition does not allow new catalogs, so we use its built-in `workspace` catalog with our own
schema inside it.
"""

CATALOG = "workspace"
SCHEMA = "shrink_poc"
VOLUME_PATH = f"/Volumes/{CATALOG}/{SCHEMA}/raw"

# Auto Loader's memory of which files it has loaded. Kept in the Volume, but outside every
# table's source folder, so it is never mistaken for data.
CHECKPOINT_ROOT = f"{VOLUME_PATH}/_checkpoints"

# The raw tables the generator writes. Each one is uploaded into its own folder in the Volume
# and loaded into its own Bronze table. (`answer_key.json` is not a table; the detection steps
# read it straight from the Volume.)
RAW_TABLES = (
    "stock_events",
    "products",
    "warehouses",
    "employees",
    "docks",
    "shifts",
    "foot_traffic",  # T56: weekly visits per warehouse
)


def table_name(layer: str, name: str) -> str:
    """Full table name, e.g. `workspace.shrink_poc.bronze_products`."""
    return f"{CATALOG}.{SCHEMA}.{layer}_{name}"


def source_dir(name: str) -> str:
    """The Volume folder that holds one raw table's files."""
    return f"{VOLUME_PATH}/{name}"


def checkpoint_dir(layer: str, name: str) -> str:
    return f"{CHECKPOINT_ROOT}/{layer}_{name}"


# The risk model in Unity Catalog, and where 05_risk_model leaves the live scorer's starting
# snapshot. `_serving` sits outside every raw table's folder, so Bronze never loads it.
MODEL_NAME = f"{CATALOG}.{SCHEMA}.shrink_risk_model"
SERVING_SNAPSHOT_PATH = f"{VOLUME_PATH}/_serving/latest_features.parquet"

# The Kafka topic on Aiven that carries live stock events.
KAFKA_TOPIC = "stock-events"
