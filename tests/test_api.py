import unittest

import httpx

from actionpulse.api import GitHubAPIError, GitHubService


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

    @staticmethod
    async def no_wait(delay):
        return None


if __name__ == "__main__":
    unittest.main()
