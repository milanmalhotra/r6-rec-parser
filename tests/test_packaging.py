import importlib
import tomllib
from pathlib import Path

from recparser import PARSER_VERSION

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def _pyproject():
    with PYPROJECT.open("rb") as f:
        return tomllib.load(f)


def test_pyproject_declares_no_static_version():
    project = _pyproject()["project"]
    assert "version" not in project
    assert "version" in project.get("dynamic", [])


def test_pyproject_version_attr_resolves_to_parser_version():
    attr = _pyproject()["tool"]["setuptools"]["dynamic"]["version"]["attr"]
    module_name, _, attr_name = attr.rpartition(".")
    assert getattr(importlib.import_module(module_name), attr_name) == PARSER_VERSION
