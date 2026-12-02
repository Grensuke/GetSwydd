"""Pydantic v2 to Groq/OpenAI strict=true JSON Schema converter."""

from copy import deepcopy
from typing import Any

from pydantic import BaseModel

_UNSUPPORTED_REF_SIBLING_KEYS = frozenset({"default", "description", "title"})


def _normalize_node(node: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(node)
    out.pop("title", None)
    out.pop("default", None)

    if "$defs" in out and isinstance(out["$defs"], dict):
        out["$defs"] = {
            name: _normalize_node(defn) for name, defn in out["$defs"].items()
        }

    # In strict JSON Schema, $ref nodes must not carry sibling keywords such as default/title.
    if "$ref" in out:
        return {"$ref": out["$ref"]}

    if "anyOf" in out and isinstance(out["anyOf"], list):
        out["anyOf"] = [_normalize_node(sub) for sub in out["anyOf"]]

    if "items" in out and isinstance(out["items"], dict):
        out["items"] = _normalize_node(out["items"])

    node_type = out.get("type")
    if node_type == "object" or "properties" in out:
        props = out.get("properties")
        if not isinstance(props, dict):
            raise ValueError(
                "Strict JSON Schema requires explicit object properties (arbitrary dict maps "
                "must be modeled as explicit fields or list[KeyValue] models)."
            )
        normalized_props = {key: _normalize_node(val) for key, val in props.items()}
        out["type"] = "object"
        out["properties"] = normalized_props
        out["required"] = list(normalized_props.keys())
        out["additionalProperties"] = False

    return out


def to_strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Convert a Pydantic BaseModel to a strict=true JSON Schema compatible with Groq gpt-oss."""
    raw = model.model_json_schema()
    return _normalize_node(raw)
