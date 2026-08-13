# cli-ghost

[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-2ea44f.svg)](LICENSE)

Manage Ghost sites from the terminal. `cli-ghost` talks to Ghost's Admin and Content APIs and covers site configuration, posts, pages, tags, members, newsletters, themes, webhooks, JSON export, and read-only queries.

## Requirements

Use Python 3.9 or later. You also need a Ghost site and the Admin API key, Content API key, or both, depending on the commands you plan to run. [Ghost documents API authentication here.](https://ghost.org/docs/admin-api/)

## Install

```bash
git clone https://github.com/lukeslp/cli-ghost.git
cd cli-ghost
python3 -m pip install -e .
```

The package installs the `gcli` command:

```bash
gcli --help
```

## Quick start

Add a site profile, select it, then query or manage content:

```bash
gcli site add mysite \
  --url https://example.com \
  --admin-key '<id:secret>' \
  --content-key '<content-key>'

gcli site use mysite
gcli post list
gcli page list
gcli tag list
gcli export --output ghost-export.json
```

## What it covers

- Site profiles in `~/.config/cli-ghost/config.json`
- Ghost Admin API authentication with JSON Web Tokens (JWTs)
- Content API reads for public resources
- Post, page, tag, member, newsletter, tier, user, theme, image, and webhook commands
- JSON output for scripts and pipelines

## Notes

`cli-ghost` is a standalone extraction from local tooling. The installed command is `gcli` to avoid colliding with Ghost's official tooling.

## License

[MIT](LICENSE) © Luke Steuber
