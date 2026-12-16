import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("NMAI_DATA_DIR", BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_URL = os.environ.get(
    "NMAI_DATABASE_URL", f"sqlite:///{(DATA_DIR / 'netmind.db').as_posix()}"
)
SECRET_FILE = DATA_DIR / "secret.key"

APP_NAME = "NetMind AI"
VERSION = "1.0.0"

# How often the live collector samples the host network / router (seconds).
SAMPLE_INTERVAL = float(os.environ.get("NMAI_SAMPLE_INTERVAL", "2"))
# How often devices are re-discovered (seconds).
DISCOVERY_INTERVAL = float(os.environ.get("NMAI_DISCOVERY_INTERVAL", "60"))
# How often the automation engine runs (seconds).
AUTOMATION_INTERVAL = float(os.environ.get("NMAI_AUTOMATION_INTERVAL", "15"))
# How many days of raw traffic samples to keep.
SAMPLE_RETENTION_DAYS = int(os.environ.get("NMAI_SAMPLE_RETENTION_DAYS", "7"))
