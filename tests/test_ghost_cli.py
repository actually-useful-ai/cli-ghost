import json
import os
import stat
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

import click
from click.testing import CliRunner

import ghost_cli


class GhostCliTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        temp_dir = stack.enter_context(tempfile.TemporaryDirectory())
        self.config_dir = Path(temp_dir) / "cli-ghost"
        self.config_file = self.config_dir / "config.json"
        stack.enter_context(patch.object(ghost_cli, "CONFIG_DIR", self.config_dir))
        stack.enter_context(patch.object(ghost_cli, "CONFIG_FILE", self.config_file))
        stack.enter_context(patch("requests.sessions.Session.request",
                                  side_effect=AssertionError("Unexpected network request")))
        self.runner = CliRunner()
        self.site = {
            "url": "https://example.com",
            "admin_key": "test-id:" + "00" * 32,
            "content_key": "test-content-key",
        }
        self.config = {"sites": {"test": self.site}, "active": "test"}

    def test_help_for_all_commands(self):
        def check_help(command, args):
            with self.subTest(command=args):
                result = self.runner.invoke(ghost_cli.cli, args + ["--help"])
                self.assertEqual(result.exit_code, 0, result.output)
                self.assertIn("Usage:", result.output)
            if isinstance(command, click.Group):
                for name, child in command.commands.items():
                    check_help(child, args + [name])

        check_help(ghost_cli.cli, [])

    def test_save_creates_private_config_under_permissive_umask(self):
        old_umask = os.umask(0)
        try:
            ghost_cli.save_config(self.config)
        finally:
            os.umask(old_umask)
        self.assertEqual(stat.S_IMODE(self.config_dir.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.config_file.stat().st_mode), 0o600)
        self.assertEqual(ghost_cli.load_config(), self.config)

    def test_save_restricts_existing_config_before_writing(self):
        self.config_dir.mkdir()
        self.config_dir.chmod(0o755)
        self.config_file.write_text(" " * 2000)
        self.config_file.chmod(0o644)
        dump = json.dump

        def check_permissions(*args, **kwargs):
            self.assertEqual(stat.S_IMODE(self.config_dir.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(self.config_file.stat().st_mode), 0o600)
            return dump(*args, **kwargs)

        with patch.object(ghost_cli.json, "dump", side_effect=check_permissions):
            ghost_cli.save_config(self.config)
        self.assertEqual(ghost_cli.load_config(), self.config)

    def test_site_add_prompts_without_echoing_keys(self):
        result = self.runner.invoke(
            ghost_cli.cli, ["site", "add", "test", "--url", self.site["url"]],
            input=self.site["admin_key"] + "\n" + self.site["content_key"] + "\n",
        )
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("Admin API key:", result.output)
        self.assertIn("Content API key:", result.output)
        self.assertNotIn(self.site["admin_key"], result.output)
        self.assertNotIn(self.site["content_key"], result.output)
        saved = ghost_cli.load_config()["sites"]["test"]
        self.assertEqual(saved["admin_key"], self.site["admin_key"])
        self.assertEqual(saved["content_key"], self.site["content_key"])

    def test_site_add_accepts_explicit_keys(self):
        result = self.runner.invoke(ghost_cli.cli, [
            "site", "add", "test", "--url", self.site["url"],
            "--admin-key", self.site["admin_key"],
            "--content-key", self.site["content_key"],
        ])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertNotIn("API key:", result.output)
        self.assertEqual(ghost_cli.load_config()["active"], "test")

    def test_site_management_without_fchmod(self):
        with patch.dict(os.__dict__):
            os.__dict__.pop("fchmod", None)
            result = self.runner.invoke(ghost_cli.cli, [
                "site", "add", "test", "--url", self.site["url"],
                "--admin-key", self.site["admin_key"],
                "--content-key", self.site["content_key"],
            ])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(ghost_cli.load_config()["sites"]["test"]["admin_key"],
                             self.site["admin_key"])

            result = self.runner.invoke(ghost_cli.cli, ["site", "use", "test"])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(ghost_cli.load_config()["active"], "test")

            result = self.runner.invoke(ghost_cli.cli, ["site", "remove", "test"])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(ghost_cli.load_config(), {"sites": {}, "active": None})

    def test_site_add_aborts_without_saving_incomplete_credentials(self):
        result = self.runner.invoke(
            ghost_cli.cli, ["site", "add", "test", "--url", self.site["url"]],
            input=self.site["admin_key"] + "\n",
        )
        self.assertNotEqual(result.exit_code, 0)
        self.assertFalse(self.config_file.exists())

    def test_missing_site_suggests_installed_command(self):
        result = self.runner.invoke(ghost_cli.cli, ["post", "list"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn("Run: gcli site add", result.output)

    def test_post_get_routes_hex_ids_and_slugs(self):
        ghost_cli.save_config(self.config)
        identifiers = [
            ("0123456789abcdef01234567", False),
            ("ABCDEF0123456789ABCDEF01", False),
            ("6" + "a" * 23, False),
            ("6" + "z" * 23, True),
            ("a" * 23, True),
            ("a" * 25, True),
            ("a" * 23 + "\n", True),
            ("hello-world", True),
        ]
        for identifier, is_slug in identifiers:
            with self.subTest(identifier=identifier):
                response = Mock(status_code=200)
                response.json.return_value = {"posts": [{"id": identifier}]}
                with patch.object(ghost_cli.requests, "get", return_value=response) as get:
                    result = self.runner.invoke(ghost_cli.cli, ["-j", "post", "get", identifier])
                self.assertEqual(result.exit_code, 0, result.output)
                path = "posts/" + ("slug/" if is_slug else "") + identifier + "/"
                self.assertEqual(get.call_args.args[0], self.site["url"] + "/ghost/api/admin/" + path)
                self.assertEqual(get.call_args.kwargs["params"],
                                 {"formats": "html", "include": "tags,authors"})
                self.assertEqual(get.call_args.kwargs["timeout"], 30)
                self.assertTrue(get.call_args.kwargs["headers"]["Authorization"].startswith("Ghost "))
                self.assertEqual(json.loads(result.output), response.json.return_value)

    def test_api_get_reports_http_error(self):
        ghost_cli.save_config(self.config)
        response = Mock(status_code=403, text="Forbidden")
        with patch.object(ghost_cli.requests, "get", return_value=response):
            result = self.runner.invoke(ghost_cli.cli, ["post", "get", "hello-world"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn("Error 403: Forbidden", result.output)

    def test_export_paginates_posts_and_exports_pages_and_tags(self):
        ghost_cli.save_config(self.config)
        payloads = [
            {"posts": [{"id": "first"}], "meta": {"pagination": {"pages": 2}}},
            {"posts": [{"id": "second"}], "meta": {"pagination": {"pages": 2}}},
            {"pages": [{"id": "page"}]},
            {"tags": []},
        ]
        responses = []
        for payload in payloads:
            response = Mock(status_code=200)
            response.json.return_value = payload
            responses.append(response)
        output_file = self.config_dir.parent / "export.json"
        with patch.object(ghost_cli.requests, "get", side_effect=responses) as get:
            result = self.runner.invoke(ghost_cli.cli, ["export", "--output", str(output_file)])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(json.loads(output_file.read_text()), {
            "posts": [{"id": "first"}, {"id": "second"}],
            "pages": [{"id": "page"}], "tags": [],
        })
        self.assertEqual([(call.args[0].split("/")[-2], call.kwargs["params"]["page"])
                          for call in get.call_args_list],
                         [("posts", 1), ("posts", 2), ("pages", 1), ("tags", 1)])


if __name__ == "__main__":
    unittest.main()
