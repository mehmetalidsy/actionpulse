# ActionPulse ⚡

> Real-time GitHub Actions & Workflow Monitor for your terminal.

[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![PyPI](https://img.shields.io/pypi/v/actionpulse.svg)](https://pypi.org/project/actionpulse/)
[![Textual](https://img.shields.io/badge/TUI-Textual-EB6CEE.svg)](https://textual.textualize.io/)

ActionPulse is a sleek terminal user interface (TUI) built with [Textual](https://textual.textualize.io/) for monitoring GitHub Actions workflows in real time — no browser tab required.

## Features

- **Live workflow table** — automatically refreshes every 5 seconds
- **Summary bar** — total, passed, and failed run counts at a glance
- **Rerun workflows** — restart a run directly from the TUI
- **Color-coded statuses** — success, failed, running, and queued states
- **Zero-config auth** — uses `GITHUB_TOKEN` or your existing `gh` CLI session
- **Lightweight** — pure Python, powered by `textual`, `httpx`, and `rich`

## Screenshot

![ActionPulse screenshot](assets/screenshot.png)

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

If `--repo` is omitted, ActionPulse monitors `textualize/textual` by default.

```bash
# Monitor a specific repository
actionpulse --repo textualize/textual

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
| `r`   | Refresh runs   |
| `r,e` | Rerun selected |

## Development

```bash
git clone https://github.com/mehmetalidsy/actionpulse.git
cd actionpulse
poetry install
poetry run actionpulse --repo textualize/textual
```

## License

This project is licensed under the [MIT License](LICENSE).

## Citation

If you use ActionPulse in your research or project, please cite it using the metadata in [CITATION.cff](CITATION.cff).