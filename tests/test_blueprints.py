"""Блюпринти мають бути коректним YAML і викликати сервіс інтеграції з правильними полями."""
import pathlib

import pytest
import yaml

BLUEPRINTS = sorted(
    (pathlib.Path(__file__).parent.parent / "blueprints" / "automation" / "homeos").glob("*.yaml")
)
SERVICE_FIELDS = {"title", "description", "due_date", "priority", "config_entry_id"}


class _Loader(yaml.SafeLoader):
    pass


# !input name → рядок-маркер, щоб файл можна було розібрати без Home Assistant.
_Loader.add_constructor("!input", lambda loader, node: f"INPUT:{loader.construct_scalar(node)}")


def load(path):
    return yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)


def test_there_are_blueprints():
    assert len(BLUEPRINTS) == 2


@pytest.mark.parametrize("path", BLUEPRINTS, ids=lambda p: p.name)
def test_blueprint_structure(path):
    doc = load(path)
    assert doc["blueprint"]["domain"] == "automation"
    inputs = doc["blueprint"]["input"]
    # кожен !input з тіла посилається на оголошений вхід
    used = {
        value.split(":", 1)[1]
        for value in _walk_strings(doc)
        if value.startswith("INPUT:")
    }
    assert used and used <= set(inputs), used - set(inputs)
    # …і кожен вхід використано
    assert set(inputs) <= used, set(inputs) - used


@pytest.mark.parametrize("path", BLUEPRINTS, ids=lambda p: p.name)
def test_blueprint_calls_the_integration_service(path):
    doc = load(path)
    (action,) = doc["action"]
    assert action["service"] == "homeos.create_task"
    assert set(action["data"]) <= SERVICE_FIELDS
    assert "title" in action["data"]
    assert action["data"]["priority"] == "{{ priority }}"


def _walk_strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _walk_strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk_strings(value)
