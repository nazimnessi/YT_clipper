
import json
import uuid
from pathlib import Path

STATE_FILE = Path(__file__).resolve().parent.parent / "worker_state.json"


def get_worker_identity():
    """Load existing worker identity or create a new one."""

    if STATE_FILE.exists():
        with STATE_FILE.open("r", encoding="utf-8") as file:
            return json.load(file)

    identity = {
        "worker_id": str(uuid.uuid4()),
        "worker_name": "My Laptop",
    }

    with STATE_FILE.open("w", encoding="utf-8") as file:
        json.dump(identity, file, indent=4)

    return identity
