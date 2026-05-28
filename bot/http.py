from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any


class HttpClient:
    def __init__(self, user_agent: str, timeout: float = 25.0, retries: int = 5):
        self.timeout = timeout
        self.retries = retries
        self.headers = {"User-Agent": user_agent, "Accept": "application/json"}

    def get_json(self, url: str) -> Any:
        last_err: Exception | None = None
        for attempt in range(self.retries):
            try:
                req = urllib.request.Request(url, headers=self.headers)
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read().decode())
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as err:
                last_err = err
                time.sleep(0.4 * (attempt + 1))
        raise RuntimeError(f"GET failed: {url}") from last_err
