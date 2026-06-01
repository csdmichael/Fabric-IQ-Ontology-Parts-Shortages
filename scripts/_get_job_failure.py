"""Fetch a single Fabric job instance details (incl. failureReason).
Usage: python scripts/_get_job_failure.py <jobInstanceUrl>
"""
from __future__ import annotations
import json
import sys

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from azure.identity import DefaultAzureCredential


def _make_session() -> requests.Session:
    s = requests.Session()
    retry = Retry(
        total=5,
        backoff_factor=2.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET", "POST", "DELETE"]),
        respect_retry_after_header=True,
    )
    a = HTTPAdapter(pool_connections=4, pool_maxsize=8, max_retries=retry)
    s.mount("https://", a)
    s.mount("http://", a)
    return s


SESSION = _make_session()


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: python scripts/_get_job_failure.py <jobInstanceUrl>")
        return 2
    url = sys.argv[1]
    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    token = cred.get_token("https://api.fabric.microsoft.com/.default").token
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    r = SESSION.get(url, headers=headers, timeout=30)
    print(f"HTTP {r.status_code}")
    try:
        body = r.json()
        print(json.dumps(body, indent=2)[:6000])
    except Exception:
        print(r.text[:6000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
