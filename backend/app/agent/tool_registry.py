"""Strict MCP allowlist and a small JSON Schema validator for model arguments."""
from typing import Any

from app.llm.base import LLMToolDefinition
from app.mcp_client.client import ALLOWED_TOOLS, MCPToolSpec


class ToolArgumentError(ValueError):
    pass


MODEL_VISIBLE_TOOLS = ALLOWED_TOOLS - {"place_order"}


def to_llm_tools(specs: list[MCPToolSpec]) -> list[LLMToolDefinition]:
    return [LLMToolDefinition(name=spec.name, description=spec.description, input_schema=spec.input_schema)
            for spec in specs if spec.name in MODEL_VISIBLE_TOOLS]


def _valid_type(expected: str, value: Any) -> bool:
    return {
        "object": lambda v: isinstance(v, dict),
        "array": lambda v: isinstance(v, list),
        "string": lambda v: isinstance(v, str),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
        "boolean": lambda v: isinstance(v, bool),
        "null": lambda v: v is None,
    }.get(expected, lambda _: True)(value)


def _validate(schema: dict[str, Any], value: Any, path: str) -> None:
    for union_key in ("anyOf", "oneOf"):
        options = schema.get(union_key)
        if options:
            successes = 0
            for option in options:
                try:
                    _validate(option, value, path)
                    successes += 1
                except ToolArgumentError:
                    pass
            if successes == 0 or (union_key == "oneOf" and successes != 1):
                raise ToolArgumentError(f"{path} does not match the declared schema")
            break
    if "enum" in schema and value not in schema["enum"]:
        raise ToolArgumentError(f"{path} has an unsupported value")
    expected = schema.get("type")
    if isinstance(expected, str) and not _valid_type(expected, value):
        raise ToolArgumentError(f"{path} has the wrong type")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        missing = [name for name in schema.get("required", []) if name not in value]
        if missing:
            raise ToolArgumentError(f"{path} is missing required fields")
        if schema.get("additionalProperties") is False:
            extras = value.keys() - properties.keys()
            if extras:
                raise ToolArgumentError(f"{path} contains unrecognized fields")
        for name, child in value.items():
            if name in properties:
                _validate(properties[name], child, f"{path}.{name}")
        return
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            _validate(schema["items"], item, f"{path}[{index}]")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if schema.get("minimum") is not None and value < schema["minimum"]:
            raise ToolArgumentError(f"{path} is below the allowed minimum")
        if schema.get("maximum") is not None and value > schema["maximum"]:
            raise ToolArgumentError(f"{path} is above the allowed maximum")
    if isinstance(value, str):
        if schema.get("minLength") is not None and len(value) < schema["minLength"]:
            raise ToolArgumentError(f"{path} is too short")
        if schema.get("maxLength") is not None and len(value) > schema["maxLength"]:
            raise ToolArgumentError(f"{path} is too long")


def validate_tool_arguments(spec: MCPToolSpec, arguments: Any) -> dict[str, Any]:
    if spec.name not in ALLOWED_TOOLS:
        raise ToolArgumentError("tool is not allowed")
    if not isinstance(arguments, dict):
        raise ToolArgumentError("tool arguments must be an object")
    _validate(spec.input_schema, arguments, "arguments")
    return arguments
