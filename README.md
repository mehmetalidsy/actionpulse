# ActionPulse ⚡

> Real-time GitHub Actions & Workflow Monitor for your terminal.

[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](https://github.com/mehmetalidsy/actionpulse/blob/main/LICENSE)
[![PyPI](https://img.shields.io/pypi/v/actionpulse.svg)](https://pypi.org/project/actionpulse/)
[![Textual](https://img.shields.io/badge/TUI-Textual-EB6CEE.svg)](https://textual.textualize.io/)

ActionPulse is a sleek terminal user interface (TUI) built with [Textual](https://textual.textualize.io/) for monitoring GitHub Actions workflows in real time — no browser tab required.

## Features

- **Live workflow table** — automatically refreshes the 100 newest runs every 5 seconds
- **Summary bar** — total, passed, and failed run counts at a glance
- **Safe reruns** — confirm before rerunning completed workflows
- **Color-coded statuses** — success, failed, running, and queued states
- **Zero-config auth** — uses `GITHUB_TOKEN` or your existing `gh` CLI session
- **Run and job details** — duration, trigger, actor, commit SHA, job and step status
- **Job logs** — load logs for the selected run and filter lines instantly
- **Multi-repository switching** — cycle through repositories from `config.ini`
- **Resilient API requests** — rate-limit-aware retries, pagination, and bounded log downloads
- **Lightweight** — pure Python, powered by `textual`, `httpx`, and `rich`

## Screenshot

![ActionPulse screenshot](https://raw.githubusercontent.com/mehmetalidsy/actionpulse/main/assets/screenshot.png)

## Installation

```bash
pip install actionpulse
```

Or from source:

```bash
pip install git+https://github.com/mehmetalidsy/actionpulse.git
```

## Usage

```bash
actionpulse --repo owner/repo
```

By default, ActionPulse reads the repository from the bundled `config.ini`. Set another repository with `--repo`, or create a user config file to override the bundled default:

```ini
[github]
repository = owner/repo
repositories =
    owner/repo
    owner/other-repo
```

The user config file is `%APPDATA%\actionpulse\config.ini` on Windows and `~/.config/actionpulse/config.ini` on macOS/Linux. If it does not exist, ActionPulse uses the bundled default config. Use `--config path\to\config.ini` to load a different file. `--repo` overrides the repository in the config.

```bash
# Monitor a specific repository
actionpulse --repo textualize/textual

# Load a specific config file
actionpulse --config .\config.ini

# See all options
actionpulse --help
```

## Authentication

ActionPulse reads your GitHub token in this order:

1. `GITHUB_TOKEN` environment variable
2. `gh auth token` (GitHub CLI)

```bash
# Using an environment variable
export GITHUB_TOKEN=ghp_your_token_here
actionpulse --repo owner/repo

# Or use your existing gh CLI login
gh auth login
actionpulse --repo owner/repo
```

A token is required to rerun workflows. Read-only monitoring works without one (subject to GitHub API rate limits).

Rerunning a workflow asks for confirmation and is only enabled for completed runs. GET requests retry transient failures and rate limits with bounded backoff; rerun POST requests are not retried automatically to avoid accidentally triggering duplicate runs.

Select a run in the table to see its trigger, actor, commit SHA, duration, jobs, and job steps.
Use `l` to load a job's logs; downloads and displayed output are size-limited to
keep memory use bounded (up to 20 MiB downloaded per job archive, 2 MiB of
decoded text per job, and 10,000 lines / 5 million characters of displayed
text per run).

## TLS certificates

ActionPulse verifies GitHub's TLS certificate using your operating system's trusted certificate store. If you are behind a corporate proxy or use a custom certificate authority, configure its PEM certificate bundle rather than disabling certificate verification:

```powershell
$env:SSL_CERT_FILE = "C:\path\to\company-ca.pem"
actionpulse --repo owner/repo
```

`GITHUB_CA_BUNDLE` can be used instead of `SSL_CERT_FILE`, and `SSL_CERT_DIR` can point to a directory of trusted certificates. For public networks, keep your operating system's trusted root certificates up to date.

## Keyboard Shortcuts

| Key   | Action         |
| ----- | -------------- |
| `q`   | Quit           |
| `r`   | Refresh all runs |
| `r,e` | Rerun selected |
| `l`   | Load selected run logs |
| `/`   | Filter loaded logs |
| `f`   | Filter workflow runs |
| `s`   | Cycle run sorting (recent, workflow, status) |
| `n`   | Switch to the next configured repository |
| `↑` / `↓` | Move between workflow runs |
| `Ctrl+Home` / `Ctrl+End` | Select the first / last run |
| `Tab` | Move focus between the run list and filters |

## Development

```bash
git clone https://github.com/mehmetalidsy/actionpulse.git
cd actionpulse
poetry install
poetry run actionpulse --repo textualize/textual
python -m unittest discover -s tests
poetry run python -m build
```

`requirements.txt` contains runtime dependencies. The Poetry `dev` group (or
`requirements-dev.txt` when using pip) adds packaging tools used to build and
verify distributions.

## License

This project is licensed under the [MIT License](https://github.com/mehmetalidsy/actionpulse/blob/main/LICENSE).

## Community

- [Contributing](https://github.com/mehmetalidsy/actionpulse/blob/main/CONTRIBUTING.md)
- [Code of Conduct](https://github.com/mehmetalidsy/actionpulse/blob/main/CODE_OF_CONDUCT.md)
- [Security vulnerability reporting](https://github.com/mehmetalidsy/actionpulse/blob/main/SECURITY.md)

## Citation

If you use ActionPulse in your research or project, please cite it using the metadata in [CITATION.cff](https://github.com/mehmetalidsy/actionpulse/blob/main/CITATION.cff).