"""Container health probe: exit 0 if the URL answers 2xx within the timeout, else 1.
Used by the Docker HEALTHCHECK (the slim image has no curl).   python scripts/healthcheck.py [URL]"""
import sys
import urllib.request


def is_healthy(url: str, timeout: float = 3.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:      # raises on 4xx/5xx and on network errors
            return 200 <= response.status < 300
    except Exception:
        return False


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000/ready"
    sys.exit(0 if is_healthy(target) else 1)