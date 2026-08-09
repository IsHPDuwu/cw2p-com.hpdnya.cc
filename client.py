from __future__ import annotations

from typing import Any

import requests


class CentralControlClient:
    def __init__(self, server_url: str, token: str = "", timeout: tuple[int, int] = (5, 15)):
        self.server_url = server_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.session = requests.Session()

    @property
    def headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def pair(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = self.session.post(
            f"{self.server_url}/api/v1/device/pair",
            json=payload,
            headers=self.headers,
            timeout=self.timeout,
        )
        self._raise_for_status(response)
        return response.json()

    def sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = self.session.post(
            f"{self.server_url}/api/v1/device/sync",
            json=payload,
            headers=self.headers,
            timeout=self.timeout,
        )
        self._raise_for_status(response)
        return response.json()

    def unpair(self) -> None:
        response = self.session.post(
            f"{self.server_url}/api/v1/device/unpair",
            headers=self.headers,
            timeout=self.timeout,
        )
        if response.status_code not in {204, 401}:
            self._raise_for_status(response)

    def upload_diagnostics(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = self.session.post(
            f"{self.server_url}/api/v1/device/diagnostics",
            json=payload,
            headers=self.headers,
            timeout=self.timeout,
        )
        self._raise_for_status(response)
        return response.json()

    @staticmethod
    def _raise_for_status(response: requests.Response) -> None:
        if response.ok:
            return
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise RuntimeError(f"HTTP {response.status_code}: {detail}")
