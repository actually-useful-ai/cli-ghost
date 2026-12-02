# cli-ghost

Manage Ghost sites from the terminal. `cli-ghost` talks to Ghost's Admin and Content APIs and covers site configuration, posts, pages, tags, members, newsletters, themes, webhooks, JSON export, and read-only queries.

## Requirements

Use Python 3.9 or later. Site setup requires a Ghost site and both an Admin API key and a Content API key. Management commands use the Admin API key; the read-only `content` commands use the Content API key. [Ghost documents API authentication here.](https://ghost.org/docs/admin-api/)

## Install

```bash
git clone https://github.com/actually-useful-ai/cli-ghost.git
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
gcli site add mysite --url https://example.com
# Enter both API keys at the hidden prompts.

gcli site use mysite
gcli post list
gcli page list
gcli tag list
gcli export --output ghost-export.json
```

The Admin API key uses the `id:secret` format. Omitting `--admin-key` and `--content-key` keeps keys out of shell history and process arguments. These options remain available for scripts.

Keys are stored as plaintext in `~/.config/cli-ghost/config.json`. Saving a profile sets the directory permissions to `0700` and the file permissions to `0600`, including for existing configurations.

## What it covers

- Site profiles in `~/.config/cli-ghost/config.json`
- Ghost Admin API authentication with JSON Web Tokens (JWTs)
- Content API reads for public resources
- Post, page, tag, member, newsletter, tier, user, theme, image, and webhook commands
- JSON output for scripts and pipelines

## Notes

`cli-ghost` is a standalone extraction from local tooling. The installed command is `gcli` to avoid colliding with Ghost's official tooling.

`gcli export` writes posts, pages, and tags as JSON. It does not create a complete site backup or download uploaded files, themes, or member data.

## Tests

With the package dependencies installed, run the offline smoke and mocked request tests:

```bash
python3 -m unittest discover -s tests -v
```

## License

[MIT](LICENSE) © Luke Steuber
