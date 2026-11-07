"""How to connect to Kafka on Aiven, read from `.env`.

Aiven is set up for SASL login (a username and password) over an encrypted connection. The
encryption is checked against Aiven's own certificate authority (the CA file), which is why
`secrets/ca.pem` is needed.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_TOPIC = "stock-events"
DEFAULT_CA_FILE = Path("secrets/ca.pem")


def topic() -> str:
    load_dotenv()
    return os.environ.get("KAFKA_TOPIC", "").strip() or DEFAULT_TOPIC


def kafka_settings() -> dict[str, str]:
    """Connection settings for confluent-kafka's Producer and Consumer."""
    load_dotenv()
    missing = [
        name
        for name in ("KAFKA_BOOTSTRAP_SERVERS", "KAFKA_USERNAME", "KAFKA_PASSWORD")
        if not os.environ.get(name, "").strip()
    ]
    if missing:
        raise RuntimeError(f"Fill these in .env first: {', '.join(missing)} (see README).")
    ca_file = Path(os.environ.get("KAFKA_CA_FILE", "").strip() or DEFAULT_CA_FILE)
    if not ca_file.is_file():
        raise RuntimeError(
            f"No CA certificate at {ca_file}. Download it from Aiven (see README) and save it."
        )
    return {
        "bootstrap.servers": os.environ["KAFKA_BOOTSTRAP_SERVERS"].strip(),
        "security.protocol": "SASL_SSL",  # log in with a password, over an encrypted connection
        "sasl.mechanism": "SCRAM-SHA-256",  # the password method Aiven uses
        "sasl.username": os.environ["KAFKA_USERNAME"].strip(),
        "sasl.password": os.environ["KAFKA_PASSWORD"].strip(),
        "ssl.ca.location": str(ca_file),
    }
