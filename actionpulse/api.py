import os
import ssl
import subprocess
from typing import Any, Dict, List

import httpx

_ssl_context = ssl.create_default_context()


class GitHubAPIError(Exception):
    """Raised when the GitHub API cannot be reached or returns an error."""


class GitHubService:
    def __init__(self, token: str | None = None):
        self.token = token or os.getenv("GITHUB_TOKEN")

        if not self.token:
            try:
                self.token = subprocess.check_output(
                    ["gh", "auth", "token"], text=True, stderr=subprocess.DEVNULL
                ).strip()
            except Exception:
                self.token = None

        self.headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            self.headers["Authorization"] = f"Bearer {self.token}"

    @property
    def has_token(self) -> bool:
        return bool(self.token)

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(verify=_ssl_context, timeout=10.0)

    async def get_workflow_runs(self, owner: str, repo: str) -> List[Dict[str, Any]]:
        url = f"https://api.github.com/repos/{owner}/{repo}/actions/runs"
        try:
            async with self._client() as client:
                response = await client.get(url, headers=self.headers)
        except httpx.HTTPError as exc:
            raise GitHubAPIError(f"Could not reach GitHub API: {exc}") from exc

        if response.status_code == 404:
            raise GitHubAPIError(f"Repository '{owner}/{repo}' not found (or private without a token).")
        if response.status_code in (401, 403):
            raise GitHubAPIError(
                "GitHub API denied access (rate limit or invalid token). "
                "Set GITHUB_TOKEN or run `gh auth login`."
            )
        if response.status_code != 200:
            raise GitHubAPIError(f"GitHub API error: HTTP {response.status_code}")

        return response.json().get("workflow_runs", [])

    async def rerun_workflow(self, owner: str, repo: str, run_id: int) -> bool:
        url = f"https://api.github.com/repos/{owner}/{repo}/actions/runs/{run_id}/rerun"
        try:
            async with self._client() as client:
                response = await client.post(url, headers=self.headers)
        except httpx.HTTPError:
            return False
        return response.status_code == 201
