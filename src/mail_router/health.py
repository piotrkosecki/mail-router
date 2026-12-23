import sys
import time
from pathlib import Path
from urllib.request import urlopen

from mail_router.config import Settings


def heartbeat() -> None:
    Path("/tmp/worker-alive").touch()


def healthy(component: str) -> bool:
    if component == "api":
        with urlopen("http://127.0.0.1:8000/health/ready", timeout=3) as response:
            return bool(response.status == 200)
    if component == "worker":
        last_poll = Path("/tmp/worker-alive").stat().st_mtime
        return time.time() - last_poll < Settings().lease_seconds + 30
    return False


if __name__ == "__main__":
    sys.exit(0 if healthy(sys.argv[1]) else 1)
