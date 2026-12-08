# Contributing to ActionPulse

Thank you for considering a contribution. Issues and pull requests are welcome.

## Before you start

- Check existing issues and pull requests to avoid duplicating work.
- For a significant change, open an issue first to discuss the proposed approach.
- Keep changes focused and avoid including unrelated formatting or cleanup.

## Development setup

ActionPulse supports Python 3.10 and later. From a clone of the repository:

```bash
poetry install
poetry run python -m unittest discover -s tests -v
poetry run python -m build
```

You can also use an activated virtual environment and run the test command with
`python` directly. No live GitHub token is needed for the unit tests.

## Code and tests

- Follow the existing Python style and keep code compatible with the supported
  Python versions.
- Prefer small, clear changes and reuse existing patterns.
- Add or update unit tests for behavior changes and bug fixes. Use mocked API
  responses rather than making tests depend on GitHub or network access.
- Update the README or other user documentation when behavior or configuration
  changes.
- Run the full unit test suite before opening a pull request.

## Pull requests

1. Create a focused branch from `main`.
2. Make your changes and run the tests.
3. Use a clear commit message. Conventional Commits are preferred, for example
   `fix(api): handle rate-limit reset responses`.
4. Open a pull request against `main`. Describe the problem and solution,
   mention relevant issues, and include the tests you ran.
5. Keep the pull request focused and respond to review feedback.

Do not include credentials, access tokens, private logs, or other sensitive
information in commits, tests, screenshots, or issue and pull request
descriptions.
