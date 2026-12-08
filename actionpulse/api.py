import asyncio
import email.utils
import os
import ssl
import subprocess
import time
from datetime import timezone
from typing import Any, Dict, List

import httpx
import truststore


class GitHubAPIError(Exception):
    """Raised when the GitHub API cannot be reached or returns an error."""


def _create_ssl_context() -> ssl.SSLContext:
    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ca_file = os.getenv("SSL_CERT_FILE") or os.getenv("GITHUB_CA_BUNDLE")
    ca_dir = os.getenv("SSL_CERT_DIR")
    if ca_file or ca_dir:
        context.load_verify_locations(cafile=ca_file, capath=ca_dir)
    return context


class GitHubService:
    BASE_URL = "https://api.github.com"

    def __init__(
        self,
        token: str | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        max_retries: int = 3,
        retry_sleep=asyncio.sleep,
        max_retry_wait: float = 60.0,
    ):
        self.token = token or os.getenv("GITHUB_TOKEN")
        if not self.token:
            try:
                self.token = subprocess.check_output(
                    ["gh", "auth", "token"], text=True, stderr=subprocess.DEVNULL
                ).strip() or None
            except (OSError, subprocess.SubprocessError):
                self.token = None

        self.headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            self.headers["Authorization"] = "Bearer " + self.token
        self.transport = transport
        self.max_retries = max(0, max_retries)
        self.retry_sleep = retry_sleep
        self.max_retry_wait = max(0.0, max_retry_wait)

    @property
    def has_token(self) -> bool:
        return bool(self.token)

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            verify=_create_ssl_context(),
            timeout=10.0,
            transport=self.transport,
            follow_redirects=True,
        )

    @staticmethod
    def _is_rate_limited(response: httpx.Response) -> bool:
        return response.status_code == 429 or (
            response.status_code == 403
            and (
                response.headers.get("X-RateLimit-Remaining") == "0"
                or "rate limit" in response.text.lower()
            )
        )

    def _retry_delay(self, response: httpx.Response | None, attempt: int) -> float:
        delay = min(2**attempt, 8)
        if response is not None:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                try:
                    delay = max(0.0, float(retry_after))
                except ValueError:
                    try:
                        retry_at = email.utils.parsedate_to_datetime(retry_after)
                        if retry_at.tzinfo is None:
                            retry_at = retry_at.replace(tzinfo=timezone.utc)
                        delay = max(0.0, retry_at.timestamp() - time.time())
                    except (TypeError, ValueError, OverflowError):
                        pass
            elif self._is_rate_limited(response):
                reset = response.headers.get("X-RateLimit-Reset")
                if reset:
                    try:
                        delay = max(0.0, float(reset) - time.time())
                    except ValueError:
                        pass
        return min(delay, self.max_retry_wait)

    @classmethod
    def _raise_for_status(cls, response: httpx.Response) -> None:
        status = response.status_code
        if status < 400:
            return

        try:
            message = response.json().get("message", "")
        except (ValueError, AttributeError):
            message = ""

        if status == 401:
            detail = "GitHub rejected the token. Check GITHUB_TOKEN or run `gh auth login`."
        elif status == 404:
            detail = "Repository or workflow run not found (or private without a token)."
        elif cls._is_rate_limited(response):
            detail = "GitHub API rate limit exceeded."
            detail += " Wait for the rate limit to reset before retrying."
        elif status == 403:
            detail = "GitHub denied access. Check token permissions and repository access."
        elif status == 409:
            detail = "The workflow run is not in a state that can be rerun."
        elif status == 422:
            detail = "GitHub could not process the request."
        elif status >= 500:
            detail = f"GitHub API is temporarily unavailable (HTTP {status})."
        else:
            detail = f"GitHub API error: HTTP {status}."

        if message and status not in (401, 403):
            detail += f" {message}"
        raise GitHubAPIError(detail)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        expected_statuses: tuple[int, ...],
        retry: bool,
        params: Dict[str, Any] | None = None,
    ) -> httpx.Response:
        url = f"{self.BASE_URL}{path}"
        for attempt in range(self.max_retries + 1):
            try:
                async with self._client() as client:
                    response = await client.request(
                        method, url, headers=self.headers, params=params
                    )
            except httpx.HTTPError as exc:
                if retry and attempt < self.max_retries:
                    await self.retry_sleep(
                        min(min(2**attempt, 8), self.max_retry_wait)
                    )
                    continue
                raise GitHubAPIError(f"Could not reach GitHub API: {exc}") from exc

            if response.status_code in expected_statuses:
                return response

            retryable = (
                response.status_code in (429, 500, 502, 503, 504)
                or self._is_rate_limited(response)
            )
            if retry and retryable and attempt < self.max_retries:
                await self.retry_sleep(self._retry_delay(response, attempt))
                continue
            self._raise_for_status(response)
            raise GitHubAPIError(f"Unexpected GitHub API response: HTTP {response.status_code}.")

        raise GitHubAPIError("GitHub API request failed after retries.")

    async def get_workflow_runs(self, owner: str, repo: str) -> List[Dict[str, Any]]:
        response = await self._request(
            "GET",
            f"/repos/{owner}/{repo}/actions/runs",
            expected_statuses=(200,),
            retry=True,
            params={"per_page": 100},
        )
        try:
            return response.json()["workflow_runs"]
        except (ValueError, KeyError, TypeError) as exc:
            raise GitHubAPIError(
                "GitHub returned an invalid workflow runs response."
            ) from exc

    async def get_workflow_jobs(
        self, owner: str, repo: str, run_id: int
    ) -> List[Dict[str, Any]]:
        response = await self._request(
            "GET",
            f"/repos/{owner}/{repo}/actions/runs/{run_id}/jobs",
            expected_statuses=(200,),
            retry=True,
            params={"per_page": 100},
        )
        try:
            return response.json()["jobs"]
        except (ValueError, KeyError, TypeError) as exc:
            raise GitHubAPIError(
                "GitHub returned an invalid workflow jobs response."
            ) from exc

    async def rerun_workflow(self, owner: str, repo: str, run_id: int) -> bool:
        await self._request(
            "POST",
            f"/repos/{owner}/{repo}/actions/runs/{run_id}/rerun",
            expected_statuses=(201,),
            retry=False,
        )
        return True

    async def get_job_logs(self, owner: str, repo: str, job_id: int) -> str:
        response = await self._request(
            "GET",
            f"/repos/{owner}/{repo}/actions/jobs/{job_id}/logs",
            expected_statuses=(200,),
            retry=True,
        )
        return response.text
