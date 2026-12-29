import io
import unittest
import zipfile
from unittest.mock import patch

import httpx

from actionpulse.api import GitHubAPIError, GitHubService, _create_ssl_context


class GitHubServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_authorization_header_uses_token(self):
        async def handler(request):
            self.assertEqual(request.headers["Authorization"], "Bearer test-token")
            return httpx.Response(200, json={"workflow_runs": []})

        service = GitHubService(
            "test-token", transport=httpx.MockTransport(handler), max_retries=0
        )
        self.assertEqual(await service.get_workflow_runs("owner", "repo"), [])

    async def test_rate_limit_retries_using_retry_after(self):
        responses = iter(
            [
                httpx.Response(
                    429, headers={"Retry-After": "3"}, json={"message": "slow down"}
                ),
                httpx.Response(200, json={"workflow_runs": [{"id": 42}]}),
            ]
        )
        delays = []

        async def handler(request):
            return next(responses)

        async def sleep(delay):
            delays.append(delay)

        service = GitHubService(
            transport=httpx.MockTransport(handler), retry_sleep=sleep
        )
        runs = await service.get_workflow_runs("owner", "repo")

        self.assertEqual(runs, [{"id": 42}])
        self.assertEqual(delays, [3.0])

    async def test_rate_limited_403_is_retried(self):
        responses = iter(
            [
                httpx.Response(
                    403,
                    headers={"X-RateLimit-Remaining": "0", "Retry-After": "0"},
                    json={"message": "API rate limit exceeded"},
                ),
                httpx.Response(200, json={"workflow_runs": []}),
            ]
        )
        calls = 0

        async def handler(request):
            nonlocal calls
            calls += 1
            return next(responses)

        service = GitHubService(
            transport=httpx.MockTransport(handler),
            retry_sleep=self.no_wait,
        )
        await service.get_workflow_runs("owner", "repo")
        self.assertEqual(calls, 2)

    async def test_permission_403_is_not_retried(self):
        calls = 0

        async def handler(request):
            nonlocal calls
            calls += 1
            return httpx.Response(403, json={"message": "Resource not accessible"})

        service = GitHubService(
            transport=httpx.MockTransport(handler), retry_sleep=self.no_wait
        )
        with self.assertRaisesRegex(GitHubAPIError, "denied access"):
            await service.get_workflow_runs("owner", "repo")
        self.assertEqual(calls, 1)

    async def test_server_error_uses_exponential_backoff_then_succeeds(self):
        responses = iter(
            [
                httpx.Response(503),
                httpx.Response(502),
                httpx.Response(200, json={"workflow_runs": []}),
            ]
        )
        delays = []

        async def handler(request):
            return next(responses)

        async def sleep(delay):
            delays.append(delay)

        service = GitHubService(
            transport=httpx.MockTransport(handler), retry_sleep=sleep
        )
        await service.get_workflow_runs("owner", "repo")
        self.assertEqual(delays, [1, 2])

    async def test_401_and_404_have_distinct_errors(self):
        for status, expected in ((401, "rejected the token"), (404, "not found")):
            with self.subTest(status=status):
                async def handler(request):
                    return httpx.Response(status, json={"message": "details"})

                service = GitHubService(
                    transport=httpx.MockTransport(handler), max_retries=0
                )
                with self.assertRaisesRegex(GitHubAPIError, expected):
                    await service.get_workflow_runs("owner", "repo")

    async def test_network_failure_is_retried_then_reported(self):
        calls = 0

        async def handler(request):
            nonlocal calls
            calls += 1
            raise httpx.ConnectError("offline", request=request)

        delays = []

        async def sleep(delay):
            delays.append(delay)

        service = GitHubService(
            transport=httpx.MockTransport(handler),
            max_retries=2,
            retry_sleep=sleep,
        )
        with self.assertRaisesRegex(GitHubAPIError, "Could not reach GitHub API"):
            await service.get_workflow_runs("owner", "repo")
        self.assertEqual(calls, 3)
        self.assertEqual(delays, [1, 2])

    async def test_job_details_are_returned(self):
        async def handler(request):
            self.assertIn("/runs/9/jobs", request.url.path)
            return httpx.Response(200, json={"jobs": [{"name": "build"}]})

        service = GitHubService(
            transport=httpx.MockTransport(handler), max_retries=0
        )
        self.assertEqual(
            await service.get_workflow_jobs("owner", "repo", 9),
            [{"name": "build"}],
        )

    async def test_workflow_runs_follow_pagination_links(self):
        requested_pages = []

        async def handler(request):
            page = int(request.url.params["page"])
            requested_pages.append(page)
            headers = {}
            if page == 1:
                headers["Link"] = (
                    '<https://api.github.com/repos/owner/repo/actions/runs'
                    '?per_page=100&page=2>; rel="next"'
                )
            return httpx.Response(
                200,
                headers=headers,
                json={"workflow_runs": [{"id": page}]},
            )

        service = GitHubService(
            transport=httpx.MockTransport(handler), max_retries=0
        )
        runs = await service.get_workflow_runs("owner", "repo")
        self.assertEqual([run["id"] for run in runs], [1, 2])
        self.assertEqual(requested_pages, [1, 2])

    async def test_recent_workflow_runs_use_a_single_request(self):
        requested_pages = []

        def handler(request):
            requested_pages.append(int(request.url.params["page"]))
            return httpx.Response(
                200,
                headers={
                    "Link": "<https://api.github.com/repos/owner/repo/actions/runs"
                    '?per_page=100&page=2>; rel="next"'
                },
                json={"workflow_runs": [{"id": 1}]},
            )

        service = GitHubService(token="test", transport=httpx.MockTransport(handler))
        runs = await service.get_recent_workflow_runs("owner", "repo")
        self.assertEqual(runs, [{"id": 1}])
        self.assertEqual(requested_pages, [1])

    async def test_jobs_follow_pagination_links(self):
        requested_pages = []

        async def handler(request):
            page = int(request.url.params["page"])
            requested_pages.append(page)
            headers = {}
            if page == 1:
                headers["Link"] = (
                    '<https://api.github.com/repos/owner/repo/actions/runs/9/jobs'
                    '?per_page=100&page=2>; rel="next"'
                )
            return httpx.Response(200, headers=headers, json={"jobs": [{"id": page}]})

        service = GitHubService(
            transport=httpx.MockTransport(handler), max_retries=0
        )
        jobs = await service.get_workflow_jobs("owner", "repo", 9)
        self.assertEqual([job["id"] for job in jobs], [1, 2])
        self.assertEqual(requested_pages, [1, 2])

    async def test_invalid_pagination_link_is_reported(self):
        async def handler(request):
            return httpx.Response(
                200,
                headers={
                    "Link": (
                        '<https://api.github.com/repos/owner/repo/actions/runs'
                        '?per_page=100&page=1>; rel="next"'
                    )
                },
                json={"workflow_runs": []},
            )

        service = GitHubService(
            transport=httpx.MockTransport(handler), max_retries=0
        )
        with self.assertRaisesRegex(GitHubAPIError, "non-advancing"):
            await service.get_workflow_runs("owner", "repo")

    async def test_invalid_page_payload_is_reported(self):
        async def handler(request):
            return httpx.Response(200, json={"workflow_runs": "invalid"})

        service = GitHubService(
            transport=httpx.MockTransport(handler), max_retries=0
        )
        with self.assertRaisesRegex(GitHubAPIError, "invalid workflow_runs"):
            await service.get_workflow_runs("owner", "repo")

    async def test_job_logs_are_returned_as_text(self):
        async def handler(request):
            self.assertIn("/jobs/42/logs", request.url.path)
            return httpx.Response(
                200,
                text="2026-12-08T10:00:00Z build started\n2026-12-08T10:01:00Z done",
            )

        service = GitHubService(
            transport=httpx.MockTransport(handler), max_retries=0
        )
        logs = await service.get_job_logs("owner", "repo", 42)
        self.assertIn("build started", logs)

    async def test_job_log_zip_is_decoded(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("build.txt", "step started\nstep finished\n")

        async def handler(request):
            return httpx.Response(200, content=buffer.getvalue())

        service = GitHubService(
            transport=httpx.MockTransport(handler), max_retries=0
        )
        logs = await service.get_job_logs("owner", "repo", 42)
        self.assertEqual(logs, "step started\nstep finished\n")

    async def test_job_log_output_is_bounded(self):
        async def handler(request):
            return httpx.Response(200, text="x" * 100)

        service = GitHubService(
            transport=httpx.MockTransport(handler), max_retries=0
        )
        service.MAX_JOB_LOG_BYTES = 16
        logs = await service.get_job_logs("owner", "repo", 42)
        self.assertTrue(logs.startswith("x" * 16))
        self.assertIn("truncated at 2 MiB", logs)

    async def test_decompressed_job_log_output_is_bounded(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("a.txt", "a" * 10)
            archive.writestr("b.txt", "b" * 10)

        async def handler(request):
            return httpx.Response(200, content=buffer.getvalue())

        service = GitHubService(
            transport=httpx.MockTransport(handler), max_retries=0
        )
        service.MAX_JOB_LOG_BYTES = 16
        logs = await service.get_job_logs("owner", "repo", 42)
        self.assertTrue(logs.startswith("a" * 10 + "\n" + "b" * 5))
        self.assertIn("truncated at 2 MiB", logs)

    async def test_job_log_download_limit_is_enforced_while_streaming(self):
        async def handler(request):
            return httpx.Response(200, content=b"x" * 100)

        service = GitHubService(
            transport=httpx.MockTransport(handler), max_retries=0
        )
        service.MAX_LOG_ARCHIVE_BYTES = 16
        with self.assertRaisesRegex(GitHubAPIError, "download limit"):
            await service.get_job_logs("owner", "repo", 42)

    async def test_rerun_does_not_retry_non_idempotent_request(self):
        calls = 0

        async def handler(request):
            nonlocal calls
            calls += 1
            return httpx.Response(503)

        service = GitHubService(transport=httpx.MockTransport(handler))
        with self.assertRaisesRegex(GitHubAPIError, "temporarily unavailable"):
            await service.rerun_workflow("owner", "repo", 9)
        self.assertEqual(calls, 1)

    def test_custom_certificate_authorities_are_loaded(self):
        with (
            patch.dict(
                "os.environ",
                {
                    "SSL_CERT_FILE": "custom.pem",
                    "GITHUB_CA_BUNDLE": "fallback.pem",
                    "SSL_CERT_DIR": "certs",
                },
                clear=True,
            ),
            patch("actionpulse.api.truststore.SSLContext") as ssl_context,
        ):
            expected_context = ssl_context.return_value
            self.assertIs(_create_ssl_context(), expected_context)
            expected_context.load_verify_locations.assert_called_once_with(
                cafile="custom.pem", capath="certs"
            )

    def test_github_ca_bundle_is_used_when_ssl_cert_file_is_missing(self):
        with (
            patch.dict(
                "os.environ",
                {"GITHUB_CA_BUNDLE": "github-ca.pem"},
                clear=True,
            ),
            patch("actionpulse.api.truststore.SSLContext") as ssl_context,
        ):
            _create_ssl_context()
            ssl_context.return_value.load_verify_locations.assert_called_once_with(
                cafile="github-ca.pem", capath=None
            )

    @staticmethod
    async def no_wait(delay):
        return None


if __name__ == "__main__":
    unittest.main()
