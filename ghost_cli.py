"""cli-ghost: Full-featured CLI for the Ghost CMS Admin and Content APIs."""

import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import click
import jwt
import requests


# --- Configuration ---

CONFIG_DIR = Path.home() / ".config" / "cli-ghost"
CONFIG_FILE = CONFIG_DIR / "config.json"
DEFAULT_SITE = "default"


def load_config():
    if CONFIG_FILE.exists():
        return json.loads(CONFIG_FILE.read_text())
    return {"sites": {}, "active": None}


def save_config(cfg):
    CONFIG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    CONFIG_DIR.chmod(0o700)
    fd = os.open(CONFIG_FILE, os.O_WRONLY | os.O_CREAT, 0o600)
    with os.fdopen(fd, "w") as config_file:
        if hasattr(os, "fchmod"):
            os.fchmod(config_file.fileno(), 0o600)
        else:
            CONFIG_FILE.chmod(0o600)
        config_file.truncate(0)
        json.dump(cfg, config_file, indent=2)


def get_site_config(site_name=None):
    cfg = load_config()
    name = site_name or cfg.get("active")
    if not name or name not in cfg.get("sites", {}):
        click.echo("No site configured. Run: gcli site add", err=True)
        sys.exit(1)
    return cfg["sites"][name]


# --- Auth ---

def make_admin_token(admin_key):
    """Generate a JWT from a Ghost Admin API key (id:secret format)."""
    key_id, secret = admin_key.split(":")
    iat = int(time.time())
    payload = {"iat": iat, "exp": iat + 300, "aud": "/admin/"}
    header = {"alg": "HS256", "kid": key_id, "typ": "JWT"}
    return jwt.encode(payload, bytes.fromhex(secret), algorithm="HS256", headers=header)


def admin_headers(site):
    token = make_admin_token(site["admin_key"])
    h = {"Authorization": f"Ghost {token}", "Content-Type": "application/json"}
    api_version = site.get("api_version")
    if api_version:
        h["Accept-Version"] = api_version
    return h


def content_params(site, extra=None):
    params = {"key": site["content_key"]}
    if extra:
        params.update(extra)
    return params


# --- API helpers ---

def admin_url(site, path):
    base = site["url"].rstrip("/")
    return f"{base}/ghost/api/admin/{path.lstrip('/')}"


def content_url(site, path):
    base = site["url"].rstrip("/")
    return f"{base}/ghost/api/content/{path.lstrip('/')}"


def api_get(url, headers=None, params=None):
    r = requests.get(url, headers=headers, params=params, timeout=30)
    if r.status_code != 200:
        click.echo(f"Error {r.status_code}: {r.text}", err=True)
        sys.exit(1)
    return r.json()


def api_post(url, headers, data):
    r = requests.post(url, headers=headers, json=data, timeout=30)
    if r.status_code not in (200, 201):
        click.echo(f"Error {r.status_code}: {r.text}", err=True)
        sys.exit(1)
    return r.json()


def api_put(url, headers, data):
    r = requests.put(url, headers=headers, json=data, timeout=30)
    if r.status_code != 200:
        click.echo(f"Error {r.status_code}: {r.text}", err=True)
        sys.exit(1)
    return r.json()


def api_delete(url, headers):
    r = requests.delete(url, headers=headers, timeout=30)
    if r.status_code != 204:
        click.echo(f"Error {r.status_code}: {r.text}", err=True)
        sys.exit(1)


def api_upload(url, headers, file_path, ref=None):
    """Upload a file (image/media/theme) via multipart form."""
    auth_headers = {k: v for k, v in headers.items() if k != "Content-Type"}
    with open(file_path, "rb") as f:
        files = {"file": (Path(file_path).name, f)}
        data = {"ref": ref} if ref else None
        r = requests.post(url, headers=auth_headers, files=files, data=data, timeout=60)
    if r.status_code not in (200, 201):
        click.echo(f"Error {r.status_code}: {r.text}", err=True)
        sys.exit(1)
    return r.json()


# --- Output formatting ---

def fmt_date(iso_str):
    if not iso_str:
        return "-"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M")
    except (ValueError, AttributeError):
        return iso_str


def print_json(data):
    click.echo(json.dumps(data, indent=2))


def print_table(rows, headers):
    """Simple table printer with dynamic column widths."""
    if not rows:
        click.echo("No results.")
        return
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(str(cell)))
    header_line = "  ".join(h.ljust(widths[i]) for i, h in enumerate(headers))
    click.echo(header_line)
    click.echo("  ".join("-" * w for w in widths))
    for row in rows:
        click.echo("  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(row)))


# --- CLI ---

@click.group()
@click.option("--site", "-s", default=None, help="Site alias to use (default: active site)")
@click.option("--json-output", "-j", is_flag=True, help="Output raw JSON")
@click.pass_context
def cli(ctx, site, json_output):
    """cli-ghost: manage Ghost CMS from the command line."""
    ctx.ensure_object(dict)
    ctx.obj["site_name"] = site
    ctx.obj["json"] = json_output


# ========== Site Management ==========

@cli.group()
def site():
    """Manage Ghost site configurations."""
    pass


@site.command("add")
@click.argument("name")
@click.option("--url", required=True, help="Ghost site URL (e.g. https://mysite.com)")
@click.option("--admin-key", required=True, prompt="Admin API key", hide_input=True,
              help="Admin API key (id:secret); prompts if omitted")
@click.option("--content-key", required=True, prompt="Content API key", hide_input=True,
              help="Content API key; prompts if omitted")
@click.option("--api-version", default=None, help="API version header (e.g. v5.0)")
def site_add(name, url, admin_key, content_key, api_version):
    """Add a new Ghost site configuration."""
    cfg = load_config()
    if "sites" not in cfg:
        cfg["sites"] = {}
    cfg["sites"][name] = {
        "url": url.rstrip("/"),
        "admin_key": admin_key,
        "content_key": content_key,
        "api_version": api_version,
    }
    if not cfg.get("active"):
        cfg["active"] = name
    save_config(cfg)
    click.echo(f"Site '{name}' added and {'activated' if cfg['active'] == name else 'saved'}.")


@site.command("list")
def site_list():
    """List configured sites."""
    cfg = load_config()
    active = cfg.get("active")
    for name, s in cfg.get("sites", {}).items():
        marker = " *" if name == active else ""
        click.echo(f"  {name}{marker}  {s['url']}")


@site.command("use")
@click.argument("name")
def site_use(name):
    """Set the active site."""
    cfg = load_config()
    if name not in cfg.get("sites", {}):
        click.echo(f"Site '{name}' not found.", err=True)
        sys.exit(1)
    cfg["active"] = name
    save_config(cfg)
    click.echo(f"Active site: {name}")


@site.command("remove")
@click.argument("name")
def site_remove(name):
    """Remove a site configuration."""
    cfg = load_config()
    if name not in cfg.get("sites", {}):
        click.echo(f"Site '{name}' not found.", err=True)
        sys.exit(1)
    del cfg["sites"][name]
    if cfg.get("active") == name:
        cfg["active"] = next(iter(cfg["sites"]), None)
    save_config(cfg)
    click.echo(f"Site '{name}' removed.")


@site.command("info")
@click.pass_context
def site_info(ctx):
    """Show site information from the Ghost API."""
    s = get_site_config(ctx.obj.get("site_name"))
    data = api_get(admin_url(s, "site/"), headers=admin_headers(s))
    if ctx.obj.get("json"):
        print_json(data)
    else:
        info = data.get("site", data)
        for key in ("title", "description", "url", "version", "accent_color"):
            if key in info:
                click.echo(f"  {key}: {info[key]}")


# ========== Posts ==========

@cli.group()
def post():
    """Manage posts."""
    pass


@post.command("list")
@click.option("--status", "-S", default="all", help="Filter: published, draft, scheduled, sent, all")
@click.option("--tag", "-t", default=None, help="Filter by tag slug")
@click.option("--limit", "-l", default=15, help="Results per page")
@click.option("--page", "-p", default=1, help="Page number")
@click.option("--include", default="tags,authors", help="Include related resources")
@click.pass_context
def post_list(ctx, status, tag, limit, page, include):
    """List posts."""
    s = get_site_config(ctx.obj.get("site_name"))
    params = {"limit": limit, "page": page, "include": include}
    if status != "all":
        params["filter"] = f"status:{status}"
    if tag:
        existing_filter = params.get("filter", "")
        tag_filter = f"tag:{tag}"
        params["filter"] = f"{existing_filter}+{tag_filter}" if existing_filter else tag_filter
    data = api_get(admin_url(s, "posts/"), headers=admin_headers(s), params=params)
    if ctx.obj.get("json"):
        print_json(data)
        return
    rows = []
    for p in data.get("posts", []):
        tags = ", ".join(t["name"] for t in p.get("tags", []))
        rows.append([
            p["id"][:8],
            p.get("status", "-"),
            p.get("title", "(untitled)")[:50],
            tags[:30] or "-",
            fmt_date(p.get("published_at") or p.get("updated_at")),
        ])
    meta = data.get("meta", {}).get("pagination", {})
    print_table(rows, ["ID", "STATUS", "TITLE", "TAGS", "DATE"])
    if meta:
        click.echo(f"\nPage {meta.get('page')}/{meta.get('pages')} ({meta.get('total')} total)")


@post.command("get")
@click.argument("post_id")
@click.option("--formats", default="html", help="Content formats: html, mobiledoc, lexical")
@click.option("--include", default="tags,authors", help="Include related resources")
@click.pass_context
def post_get(ctx, post_id, formats, include):
    """Get a single post by ID or slug."""
    s = get_site_config(ctx.obj.get("site_name"))
    # Ghost IDs contain exactly 24 hexadecimal characters.
    path = f"posts/{post_id}/"
    if not re.fullmatch(r"[0-9a-fA-F]{24}", post_id):
        path = f"posts/slug/{post_id}/"
    params = {"formats": formats, "include": include}
    data = api_get(admin_url(s, path), headers=admin_headers(s), params=params)
    if ctx.obj.get("json"):
        print_json(data)
        return
    p = data.get("posts", [{}])[0]
    click.echo(f"Title:     {p.get('title')}")
    click.echo(f"ID:        {p.get('id')}")
    click.echo(f"Slug:      {p.get('slug')}")
    click.echo(f"Status:    {p.get('status')}")
    click.echo(f"Published: {fmt_date(p.get('published_at'))}")
    click.echo(f"Updated:   {fmt_date(p.get('updated_at'))}")
    click.echo(f"URL:       {p.get('url')}")
    tags = ", ".join(t["name"] for t in p.get("tags", []))
    if tags:
        click.echo(f"Tags:      {tags}")
    authors = ", ".join(a["name"] for a in p.get("authors", []))
    if authors:
        click.echo(f"Authors:   {authors}")
    if "html" in formats and p.get("html"):
        click.echo(f"\n--- Content ({len(p['html'])} chars) ---")
        click.echo(p["html"][:2000])
        if len(p["html"]) > 2000:
            click.echo(f"\n... truncated ({len(p['html'])} total chars)")


@post.command("create")
@click.option("--title", "-t", required=True, help="Post title")
@click.option("--html", default=None, help="HTML content")
@click.option("--markdown", "-m", default=None, help="Markdown content (converted to mobiledoc)")
@click.option("--file", "-f", "file_path", default=None, help="Read content from file (.html or .md)")
@click.option("--status", "-S", default="draft", help="Status: draft, published, scheduled")
@click.option("--tags", default=None, help="Comma-separated tag names")
@click.option("--slug", default=None, help="Custom slug")
@click.option("--excerpt", default=None, help="Custom excerpt")
@click.option("--featured", is_flag=True, help="Mark as featured")
@click.option("--published-at", default=None, help="Publish date (ISO 8601, for scheduling)")
@click.pass_context
def post_create(ctx, title, html, markdown, file_path, status, tags, slug, excerpt, featured, published_at):
    """Create a new post."""
    s = get_site_config(ctx.obj.get("site_name"))
    post_data = {"title": title, "status": status}

    # Content source priority: file > html > markdown > empty
    if file_path:
        content = Path(file_path).read_text()
        if file_path.endswith(".md"):
            markdown = content
        else:
            html = content

    if html:
        post_data["html"] = html
    elif markdown:
        post_data["lexical"] = _markdown_to_lexical(markdown)

    if tags:
        post_data["tags"] = [{"name": t.strip()} for t in tags.split(",")]
    if slug:
        post_data["slug"] = slug
    if excerpt:
        post_data["custom_excerpt"] = excerpt
    if featured:
        post_data["featured"] = True
    if published_at:
        post_data["published_at"] = published_at

    data = api_post(admin_url(s, "posts/"), headers=admin_headers(s), data={"posts": [post_data]})
    if ctx.obj.get("json"):
        print_json(data)
        return
    p = data["posts"][0]
    click.echo(f"Created: {p['title']}")
    click.echo(f"ID:      {p['id']}")
    click.echo(f"Status:  {p['status']}")
    click.echo(f"URL:     {p.get('url', '-')}")


@post.command("edit")
@click.argument("post_id")
@click.option("--title", "-t", default=None, help="New title")
@click.option("--html", default=None, help="New HTML content")
@click.option("--markdown", "-m", default=None, help="New markdown content")
@click.option("--file", "-f", "file_path", default=None, help="Read content from file")
@click.option("--status", "-S", default=None, help="New status")
@click.option("--tags", default=None, help="Replace tags (comma-separated)")
@click.option("--slug", default=None, help="New slug")
@click.option("--excerpt", default=None, help="New excerpt")
@click.option("--featured/--no-featured", default=None, help="Toggle featured")
@click.pass_context
def post_edit(ctx, post_id, title, html, markdown, file_path, status, tags, slug, excerpt, featured):
    """Edit an existing post."""
    s = get_site_config(ctx.obj.get("site_name"))
    headers = admin_headers(s)

    # Fetch current post to get updated_at (required for edits)
    current = api_get(admin_url(s, f"posts/{post_id}/"), headers=headers)
    existing = current["posts"][0]

    post_data = {"updated_at": existing["updated_at"]}

    if file_path:
        content = Path(file_path).read_text()
        if file_path.endswith(".md"):
            markdown = content
        else:
            html = content

    if title:
        post_data["title"] = title
    if html:
        post_data["html"] = html
    elif markdown:
        post_data["lexical"] = _markdown_to_lexical(markdown)
    if status:
        post_data["status"] = status
    if tags is not None:
        post_data["tags"] = [{"name": t.strip()} for t in tags.split(",")]
    if slug:
        post_data["slug"] = slug
    if excerpt:
        post_data["custom_excerpt"] = excerpt
    if featured is not None:
        post_data["featured"] = featured

    data = api_put(admin_url(s, f"posts/{post_id}/"), headers=headers, data={"posts": [post_data]})
    if ctx.obj.get("json"):
        print_json(data)
        return
    p = data["posts"][0]
    click.echo(f"Updated: {p['title']}")
    click.echo(f"Status:  {p['status']}")


@post.command("delete")
@click.argument("post_id")
@click.option("--yes", "-y", is_flag=True, help="Skip confirmation")
@click.pass_context
def post_delete(ctx, post_id, yes):
    """Delete a post."""
    s = get_site_config(ctx.obj.get("site_name"))
    headers = admin_headers(s)
    if not yes:
        current = api_get(admin_url(s, f"posts/{post_id}/"), headers=headers)
        title = current["posts"][0].get("title", post_id)
        if not click.confirm(f"Delete '{title}'?"):
            return
    api_delete(admin_url(s, f"posts/{post_id}/"), headers=headers)
    click.echo(f"Deleted post {post_id}")


@post.command("publish")
@click.argument("post_id")
@click.pass_context
def post_publish(ctx, post_id):
    """Publish a draft post."""
    s = get_site_config(ctx.obj.get("site_name"))
    headers = admin_headers(s)
    current = api_get(admin_url(s, f"posts/{post_id}/"), headers=headers)
    existing = current["posts"][0]
    data = api_put(
        admin_url(s, f"posts/{post_id}/"),
        headers=headers,
        data={"posts": [{"status": "published", "updated_at": existing["updated_at"]}]},
    )
    p = data["posts"][0]
    click.echo(f"Published: {p['title']}")
    click.echo(f"URL:       {p.get('url', '-')}")


@post.command("unpublish")
@click.argument("post_id")
@click.pass_context
def post_unpublish(ctx, post_id):
    """Revert a published post to draft."""
    s = get_site_config(ctx.obj.get("site_name"))
    headers = admin_headers(s)
    current = api_get(admin_url(s, f"posts/{post_id}/"), headers=headers)
    existing = current["posts"][0]
    data = api_put(
        admin_url(s, f"posts/{post_id}/"),
        headers=headers,
        data={"posts": [{"status": "draft", "updated_at": existing["updated_at"]}]},
    )
    click.echo(f"Unpublished: {data['posts'][0]['title']}")


# ========== Pages ==========

@cli.group()
def page():
    """Manage pages."""
    pass


@page.command("list")
@click.option("--status", "-S", default="all", help="Filter: published, draft, all")
@click.option("--limit", "-l", default=15, help="Results per page")
@click.option("--page", "page_num", default=1, help="Page number")
@click.pass_context
def page_list(ctx, status, limit, page_num):
    """List pages."""
    s = get_site_config(ctx.obj.get("site_name"))
    params = {"limit": limit, "page": page_num}
    if status != "all":
        params["filter"] = f"status:{status}"
    data = api_get(admin_url(s, "pages/"), headers=admin_headers(s), params=params)
    if ctx.obj.get("json"):
        print_json(data)
        return
    rows = []
    for p in data.get("pages", []):
        rows.append([
            p["id"][:8],
            p.get("status", "-"),
            p.get("title", "(untitled)")[:50],
            fmt_date(p.get("published_at") or p.get("updated_at")),
        ])
    print_table(rows, ["ID", "STATUS", "TITLE", "DATE"])


@page.command("create")
@click.option("--title", "-t", required=True, help="Page title")
@click.option("--html", default=None, help="HTML content")
@click.option("--file", "-f", "file_path", default=None, help="Read content from file")
@click.option("--status", "-S", default="draft", help="Status: draft, published")
@click.option("--slug", default=None, help="Custom slug")
@click.pass_context
def page_create(ctx, title, html, file_path, status, slug):
    """Create a new page."""
    s = get_site_config(ctx.obj.get("site_name"))
    page_data = {"title": title, "status": status}
    if file_path:
        html = Path(file_path).read_text()
    if html:
        page_data["html"] = html
    if slug:
        page_data["slug"] = slug
    data = api_post(admin_url(s, "pages/"), headers=admin_headers(s), data={"pages": [page_data]})
    if ctx.obj.get("json"):
        print_json(data)
        return
    p = data["pages"][0]
    click.echo(f"Created page: {p['title']} ({p['id']})")


@page.command("edit")
@click.argument("page_id")
@click.option("--title", "-t", default=None)
@click.option("--html", default=None)
@click.option("--file", "-f", "file_path", default=None)
@click.option("--status", "-S", default=None)
@click.option("--slug", default=None)
@click.pass_context
def page_edit(ctx, page_id, title, html, file_path, status, slug):
    """Edit a page."""
    s = get_site_config(ctx.obj.get("site_name"))
    headers = admin_headers(s)
    current = api_get(admin_url(s, f"pages/{page_id}/"), headers=headers)
    existing = current["pages"][0]
    page_data = {"updated_at": existing["updated_at"]}
    if file_path:
        html = Path(file_path).read_text()
    if title:
        page_data["title"] = title
    if html:
        page_data["html"] = html
    if status:
        page_data["status"] = status
    if slug:
        page_data["slug"] = slug
    data = api_put(admin_url(s, f"pages/{page_id}/"), headers=headers, data={"pages": [page_data]})
    if ctx.obj.get("json"):
        print_json(data)
        return
    click.echo(f"Updated page: {data['pages'][0]['title']}")


@page.command("delete")
@click.argument("page_id")
@click.option("--yes", "-y", is_flag=True)
@click.pass_context
def page_delete(ctx, page_id, yes):
    """Delete a page."""
    s = get_site_config(ctx.obj.get("site_name"))
    headers = admin_headers(s)
    if not yes:
        current = api_get(admin_url(s, f"pages/{page_id}/"), headers=headers)
        title = current["pages"][0].get("title", page_id)
        if not click.confirm(f"Delete page '{title}'?"):
            return
    api_delete(admin_url(s, f"pages/{page_id}/"), headers=headers)
    click.echo(f"Deleted page {page_id}")


# ========== Tags ==========

@cli.group()
def tag():
    """Manage tags."""
    pass


@tag.command("list")
@click.option("--limit", "-l", default=50, help="Results per page")
@click.option("--include", default="count.posts", help="Include metadata")
@click.pass_context
def tag_list(ctx, limit, include):
    """List tags."""
    s = get_site_config(ctx.obj.get("site_name"))
    params = {"limit": limit, "include": include, "order": "name ASC"}
    data = api_get(admin_url(s, "tags/"), headers=admin_headers(s), params=params)
    if ctx.obj.get("json"):
        print_json(data)
        return
    rows = []
    for t in data.get("tags", []):
        count = t.get("count", {}).get("posts", "-")
        rows.append([t["id"][:8], t["name"], t.get("slug", "-"), str(count)])
    print_table(rows, ["ID", "NAME", "SLUG", "POSTS"])


@tag.command("create")
@click.argument("name")
@click.option("--slug", default=None, help="Custom slug")
@click.option("--description", "-d", default=None, help="Tag description")
@click.pass_context
def tag_create(ctx, name, slug, description):
    """Create a tag."""
    s = get_site_config(ctx.obj.get("site_name"))
    tag_data = {"name": name}
    if slug:
        tag_data["slug"] = slug
    if description:
        tag_data["description"] = description
    data = api_post(admin_url(s, "tags/"), headers=admin_headers(s), data={"tags": [tag_data]})
    if ctx.obj.get("json"):
        print_json(data)
        return
    t = data["tags"][0]
    click.echo(f"Created tag: {t['name']} ({t['id']})")


@tag.command("edit")
@click.argument("tag_id")
@click.option("--name", "-n", default=None)
@click.option("--slug", default=None)
@click.option("--description", "-d", default=None)
@click.pass_context
def tag_edit(ctx, tag_id, name, slug, description):
    """Edit a tag."""
    s = get_site_config(ctx.obj.get("site_name"))
    headers = admin_headers(s)
    current = api_get(admin_url(s, f"tags/{tag_id}/"), headers=headers)
    existing = current["tags"][0]
    tag_data = {"updated_at": existing["updated_at"]}
    if name:
        tag_data["name"] = name
    if slug:
        tag_data["slug"] = slug
    if description:
        tag_data["description"] = description
    data = api_put(admin_url(s, f"tags/{tag_id}/"), headers=headers, data={"tags": [tag_data]})
    if ctx.obj.get("json"):
        print_json(data)
        return
    click.echo(f"Updated tag: {data['tags'][0]['name']}")


@tag.command("delete")
@click.argument("tag_id")
@click.option("--yes", "-y", is_flag=True)
@click.pass_context
def tag_delete(ctx, tag_id, yes):
    """Delete a tag."""
    s = get_site_config(ctx.obj.get("site_name"))
    headers = admin_headers(s)
    if not yes:
        current = api_get(admin_url(s, f"tags/{tag_id}/"), headers=headers)
        name = current["tags"][0].get("name", tag_id)
        if not click.confirm(f"Delete tag '{name}'?"):
            return
    api_delete(admin_url(s, f"tags/{tag_id}/"), headers=headers)
    click.echo(f"Deleted tag {tag_id}")


# ========== Members ==========

@cli.group()
def member():
    """Manage members."""
    pass


@member.command("list")
@click.option("--limit", "-l", default=15)
@click.option("--page", "-p", default=1)
@click.option("--filter", "member_filter", default=None, help="Filter expression")
@click.pass_context
def member_list(ctx, limit, page, member_filter):
    """List members."""
    s = get_site_config(ctx.obj.get("site_name"))
    params = {"limit": limit, "page": page}
    if member_filter:
        params["filter"] = member_filter
    data = api_get(admin_url(s, "members/"), headers=admin_headers(s), params=params)
    if ctx.obj.get("json"):
        print_json(data)
        return
    rows = []
    for m in data.get("members", []):
        rows.append([
            m["id"][:8],
            m.get("name", "-") or "-",
            m.get("email", "-"),
            m.get("status", "-"),
            fmt_date(m.get("created_at")),
        ])
    print_table(rows, ["ID", "NAME", "EMAIL", "STATUS", "JOINED"])
    meta = data.get("meta", {}).get("pagination", {})
    if meta:
        click.echo(f"\nPage {meta.get('page')}/{meta.get('pages')} ({meta.get('total')} total)")


@member.command("get")
@click.argument("member_id")
@click.pass_context
def member_get(ctx, member_id):
    """Get member details."""
    s = get_site_config(ctx.obj.get("site_name"))
    data = api_get(admin_url(s, f"members/{member_id}/"), headers=admin_headers(s))
    if ctx.obj.get("json"):
        print_json(data)
        return
    m = data["members"][0]
    click.echo(f"Name:    {m.get('name', '-')}")
    click.echo(f"Email:   {m.get('email', '-')}")
    click.echo(f"Status:  {m.get('status', '-')}")
    click.echo(f"ID:      {m['id']}")
    click.echo(f"Joined:  {fmt_date(m.get('created_at'))}")


# ========== Users ==========

@cli.group()
def user():
    """View users/staff."""
    pass


@user.command("list")
@click.option("--include", default="roles", help="Include related resources")
@click.pass_context
def user_list(ctx, include):
    """List staff users."""
    s = get_site_config(ctx.obj.get("site_name"))
    data = api_get(admin_url(s, "users/"), headers=admin_headers(s), params={"include": include})
    if ctx.obj.get("json"):
        print_json(data)
        return
    rows = []
    for u in data.get("users", []):
        roles = ", ".join(r["name"] for r in u.get("roles", []))
        rows.append([u["id"][:8], u.get("name", "-"), u.get("email", "-"), roles])
    print_table(rows, ["ID", "NAME", "EMAIL", "ROLES"])


# ========== Images ==========

@cli.group()
def image():
    """Upload images."""
    pass


@image.command("upload")
@click.argument("file_path", type=click.Path(exists=True))
@click.option("--ref", default=None, help="Reference name for the image")
@click.pass_context
def image_upload(ctx, file_path, ref):
    """Upload an image to Ghost."""
    s = get_site_config(ctx.obj.get("site_name"))
    data = api_upload(admin_url(s, "images/upload/"), admin_headers(s), file_path, ref)
    if ctx.obj.get("json"):
        print_json(data)
        return
    img = data.get("images", [{}])[0]
    click.echo(f"Uploaded: {img.get('url', '-')}")
    click.echo(f"Ref:     {img.get('ref', '-')}")


# ========== Themes ==========

@cli.group()
def theme():
    """Manage themes."""
    pass


@theme.command("upload")
@click.argument("file_path", type=click.Path(exists=True))
@click.pass_context
def theme_upload(ctx, file_path):
    """Upload a theme zip file."""
    s = get_site_config(ctx.obj.get("site_name"))
    data = api_upload(admin_url(s, "themes/upload/"), admin_headers(s), file_path)
    if ctx.obj.get("json"):
        print_json(data)
        return
    themes = data.get("themes", [])
    if themes:
        click.echo(f"Uploaded theme: {themes[0].get('name', '-')}")


@theme.command("activate")
@click.argument("theme_name")
@click.pass_context
def theme_activate(ctx, theme_name):
    """Activate a theme by name."""
    s = get_site_config(ctx.obj.get("site_name"))
    data = api_put(admin_url(s, f"themes/{theme_name}/activate/"), headers=admin_headers(s), data={})
    if ctx.obj.get("json"):
        print_json(data)
        return
    themes = data.get("themes", [])
    if themes:
        click.echo(f"Activated: {themes[0].get('name', '-')}")


# ========== Newsletters ==========

@cli.group()
def newsletter():
    """Manage newsletters."""
    pass


@newsletter.command("list")
@click.pass_context
def newsletter_list(ctx):
    """List newsletters."""
    s = get_site_config(ctx.obj.get("site_name"))
    data = api_get(admin_url(s, "newsletters/"), headers=admin_headers(s))
    if ctx.obj.get("json"):
        print_json(data)
        return
    rows = []
    for n in data.get("newsletters", []):
        rows.append([
            n["id"][:8],
            n.get("name", "-"),
            n.get("status", "-"),
            str(n.get("subscribe_on_signup", "-")),
        ])
    print_table(rows, ["ID", "NAME", "STATUS", "AUTO-SUBSCRIBE"])


# ========== Tiers ==========

@cli.group()
def tier():
    """Manage tiers."""
    pass


@tier.command("list")
@click.pass_context
def tier_list(ctx):
    """List tiers."""
    s = get_site_config(ctx.obj.get("site_name"))
    data = api_get(admin_url(s, "tiers/"), headers=admin_headers(s))
    if ctx.obj.get("json"):
        print_json(data)
        return
    rows = []
    for t in data.get("tiers", []):
        price = "-"
        if t.get("monthly_price"):
            price = f"${t['monthly_price'] / 100:.0f}/mo"
        rows.append([t["id"][:8], t.get("name", "-"), t.get("type", "-"), price])
    print_table(rows, ["ID", "NAME", "TYPE", "PRICE"])


# ========== Webhooks ==========

@cli.group()
def webhook():
    """Manage webhooks."""
    pass


@webhook.command("create")
@click.option("--event", required=True, help="Event name (e.g. post.published)")
@click.option("--target-url", required=True, help="URL to send webhook to")
@click.option("--name", default=None, help="Webhook name")
@click.pass_context
def webhook_create(ctx, event, target_url, name):
    """Create a webhook."""
    s = get_site_config(ctx.obj.get("site_name"))
    # Need integration_id - get from the API key
    wh_data = {"event": event, "target_url": target_url}
    if name:
        wh_data["name"] = name
    data = api_post(admin_url(s, "webhooks/"), headers=admin_headers(s), data={"webhooks": [wh_data]})
    if ctx.obj.get("json"):
        print_json(data)
        return
    wh = data["webhooks"][0]
    click.echo(f"Created webhook: {wh.get('event')} → {wh.get('target_url')}")
    click.echo(f"ID: {wh['id']}")


@webhook.command("delete")
@click.argument("webhook_id")
@click.pass_context
def webhook_delete(ctx, webhook_id):
    """Delete a webhook."""
    s = get_site_config(ctx.obj.get("site_name"))
    api_delete(admin_url(s, f"webhooks/{webhook_id}/"), headers=admin_headers(s))
    click.echo(f"Deleted webhook {webhook_id}")


# ========== Content API (read-only public data) ==========

@cli.group()
def content():
    """Read-only Content API (public data)."""
    pass


@content.command("posts")
@click.option("--limit", "-l", default=15)
@click.option("--page", "-p", default=1)
@click.option("--tag", "-t", default=None)
@click.option("--include", default="tags,authors")
@click.pass_context
def content_posts(ctx, limit, page, tag, include):
    """List published posts via Content API."""
    s = get_site_config(ctx.obj.get("site_name"))
    params = content_params(s, {"limit": limit, "page": page, "include": include})
    if tag:
        params["filter"] = f"tag:{tag}"
    data = api_get(content_url(s, "posts/"), params=params)
    if ctx.obj.get("json"):
        print_json(data)
        return
    rows = []
    for p in data.get("posts", []):
        tags = ", ".join(t["name"] for t in p.get("tags", []))
        rows.append([p.get("title", "(untitled)")[:50], tags[:30] or "-", fmt_date(p.get("published_at"))])
    print_table(rows, ["TITLE", "TAGS", "PUBLISHED"])


@content.command("tags")
@click.option("--include", default="count.posts")
@click.pass_context
def content_tags(ctx, include):
    """List tags via Content API."""
    s = get_site_config(ctx.obj.get("site_name"))
    data = api_get(content_url(s, "tags/"), params=content_params(s, {"include": include}))
    if ctx.obj.get("json"):
        print_json(data)
        return
    rows = []
    for t in data.get("tags", []):
        count = t.get("count", {}).get("posts", "-")
        rows.append([t["name"], t.get("slug", "-"), str(count)])
    print_table(rows, ["NAME", "SLUG", "POSTS"])


@content.command("authors")
@click.option("--include", default="count.posts")
@click.pass_context
def content_authors(ctx, include):
    """List authors via Content API."""
    s = get_site_config(ctx.obj.get("site_name"))
    data = api_get(content_url(s, "authors/"), params=content_params(s, {"include": include}))
    if ctx.obj.get("json"):
        print_json(data)
        return
    rows = []
    for a in data.get("authors", []):
        count = a.get("count", {}).get("posts", "-")
        rows.append([a.get("name", "-"), a.get("slug", "-"), str(count)])
    print_table(rows, ["NAME", "SLUG", "POSTS"])


@content.command("settings")
@click.pass_context
def content_settings(ctx):
    """Show site settings via Content API."""
    s = get_site_config(ctx.obj.get("site_name"))
    data = api_get(content_url(s, "settings/"), params=content_params(s))
    if ctx.obj.get("json"):
        print_json(data)
        return
    settings = data.get("settings", data)
    for key in ("title", "description", "logo", "url", "codeinjection_head", "codeinjection_foot",
                "navigation", "secondary_navigation", "meta_title", "meta_description", "og_title",
                "og_description", "twitter_title", "twitter_description", "timezone", "lang"):
        val = settings.get(key)
        if val:
            display = json.dumps(val) if isinstance(val, (list, dict)) else str(val)
            if len(display) > 100:
                display = display[:100] + "..."
            click.echo(f"  {key}: {display}")


# ========== Export ==========

@cli.command("export")
@click.option("--output", "-o", default=None, help="Output file path")
@click.pass_context
def export_content(ctx, output):
    """Export posts, pages, and tags as JSON."""
    s = get_site_config(ctx.obj.get("site_name"))
    headers = admin_headers(s)
    result = {}
    for resource in ("posts", "pages", "tags"):
        all_items = []
        page = 1
        while True:
            data = api_get(admin_url(s, f"{resource}/"), headers=headers,
                          params={"limit": 100, "page": page, "formats": "html,mobiledoc,lexical"})
            items = data.get(resource, [])
            if not items:
                break
            all_items.extend(items)
            meta = data.get("meta", {}).get("pagination", {})
            if page >= meta.get("pages", 1):
                break
            page += 1
        result[resource] = all_items
        click.echo(f"  Exported {len(all_items)} {resource}", err=True)

    output_json = json.dumps(result, indent=2)
    if output:
        Path(output).write_text(output_json)
        click.echo(f"Saved to {output}", err=True)
    else:
        click.echo(output_json)


# ========== Search ==========

@cli.command("search")
@click.argument("query")
@click.option("--type", "resource_type", default="posts", help="Resource: posts, pages, tags")
@click.option("--limit", "-l", default=10)
@click.pass_context
def search(ctx, query, resource_type, limit):
    """Search posts, pages, or tags by title/name."""
    s = get_site_config(ctx.obj.get("site_name"))
    headers = admin_headers(s)
    # Ghost doesn't have a search endpoint in Admin API, so we filter
    if resource_type == "tags":
        filter_str = f"name:~'{query}'"
    else:
        filter_str = f"title:~'{query}'"
    params = {"filter": filter_str, "limit": limit}
    data = api_get(admin_url(s, f"{resource_type}/"), headers=headers, params=params)
    if ctx.obj.get("json"):
        print_json(data)
        return
    items = data.get(resource_type, [])
    if not items:
        click.echo("No results.")
        return
    rows = []
    for item in items:
        name = item.get("title") or item.get("name", "-")
        rows.append([item["id"][:8], name[:60], item.get("status", item.get("slug", "-"))])
    print_table(rows, ["ID", "TITLE/NAME", "STATUS/SLUG"])


# ========== Helpers ==========

def _markdown_to_lexical(md_text):
    """Wrap markdown in a lexical document structure using Ghost's markdown card."""
    return json.dumps({
        "root": {
            "children": [{
                "type": "markdown",
                "version": 1,
                "markdown": md_text,
            }],
            "direction": None,
            "format": "",
            "indent": 0,
            "type": "root",
            "version": 1,
        }
    })


# ========== Entry point ==========

def main():
    cli(obj={})


if __name__ == "__main__":
    main()
