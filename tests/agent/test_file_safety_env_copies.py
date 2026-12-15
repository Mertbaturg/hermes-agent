"""The read guard refuses the copies of a ``.env`` that Hermes writes itself.

Regression for #169913: ``get_read_block_error`` refused ``<HERMES_HOME>/.env`` but not
``.env.bak-<stamp>`` (``hermes_cli.post_update`` before a config migration) or
``backups/config/.env.pre-docker-migrate.<stamp>`` (``hermes_cli.config_backups`` from the Docker
image's migration). Both hold the same secrets as the ``.env`` they copy.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agent import file_safety as fs


@pytest.mark.parametrize("name", [
    ".env.bak-20261214T122529Z",            # post_update._backup_path
    ".env.bak-20261214T122529Z.1",          # ... when that name is taken
    ".env.pre-docker-migrate.20261214-122529",  # config_backups.backup_config(reason="pre-docker-migrate")
    ".env.bak",
    ".ENV.BAK-20261214T122529Z",
])
def test_env_copies_are_read_denied(tmp_path, name):
    path = tmp_path / name
    path.write_text("FAKE_KEY=x\n", encoding="utf-8")
    assert fs.is_project_env_basename(name)
    assert fs.get_read_block_error(str(path))


@pytest.mark.parametrize("name", [
    ".env.example", ".env.sample", ".env.template", ".envrc.example", "notes.env.bak",
])
def test_env_templates_and_lookalikes_stay_readable(tmp_path, name):
    path = tmp_path / name
    path.write_text("FAKE_KEY=\n", encoding="utf-8")
    assert not fs.is_project_env_basename(name)
    assert fs.get_read_block_error(str(path)) is None


def _hermes_env(home: Path) -> Path:
    home.mkdir(parents=True, exist_ok=True)
    env = home / ".env"
    env.write_text("FAKE_KEY=x\n", encoding="utf-8")
    return env


def test_post_update_backup_of_env_is_read_denied(tmp_path):
    from hermes_cli.post_update import _backup_existing

    env = _hermes_env(tmp_path / "hermes_home")
    copy = _backup_existing([env])[env]
    assert copy.name.startswith(".env.bak-")
    assert fs.get_read_block_error(str(copy))


def test_config_backup_of_env_is_read_denied(tmp_path):
    from hermes_cli.config_backups import backup_config

    env = _hermes_env(tmp_path / "hermes_home")
    copy = backup_config(env, "pre-docker-migrate")
    assert copy is not None and copy.is_file()
    assert fs.get_read_block_error(str(copy))


@pytest.mark.asyncio
async def test_at_file_reference_refuses_env_copies(tmp_path, monkeypatch):
    """The gateway's ``@file:`` expansion goes through the read guard, so a chat peer can't attach a copy."""
    from agent.context_references import preprocess_context_references_async

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / ".hermes"))
    hermes_home = tmp_path / ".hermes"
    (hermes_home / "backups" / "config").mkdir(parents=True)
    (hermes_home / ".env.bak-20261214T122529Z").write_text("FAKE_KEY=BAK-SECRET\n", encoding="utf-8")
    (hermes_home / "backups" / "config" / ".env.pre-docker-migrate.20261214-122529").write_text(
        "FAKE_KEY=DOCKER-SECRET\n", encoding="utf-8")
    (hermes_home / ".env.example").write_text("FAKE_KEY=TEMPLATE-VISIBLE\n", encoding="utf-8")

    result = await preprocess_context_references_async(
        "inspect @file:.hermes/.env.bak-20261214T122529Z "
        "and @file:.hermes/backups/config/.env.pre-docker-migrate.20261214-122529 "
        "and @file:.hermes/.env.example",
        cwd=tmp_path, allowed_root=tmp_path, context_length=100_000,
    )

    assert "BAK-SECRET" not in result.message
    assert "DOCKER-SECRET" not in result.message
    assert "TEMPLATE-VISIBLE" in result.message
