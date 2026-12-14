"""Generate the Stage 0 schema subset. Use --check to detect stale bindings."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "contracts/schemas.json").read_text())
HEADER = "Generated from contracts/schemas.json by scripts/generate_contracts.py. Do not edit."


def types(field):
    if "$ref" in field:
        name = field["$ref"].split("/")[-1]
        return name, name
    if "enum" in field or "const" in field:
        values = field["enum"] if "enum" in field else [field["const"]]
        return ("Literal[" + ", ".join(map(repr, values)) + "]",
                " | ".join(map(json.dumps, values)))
    if "items" in field:
        py, ts = types(field["items"])
        return f"list[{py}]", f"Array<{ts}>"
    return {"string": ("str", "string"), "integer": ("int", "number"),
            "number": ("float", "number"), "boolean": ("bool", "boolean"),
            "null": ("None", "null")}[field["type"]]


def generate():
    py = [f"# {HEADER}", '''from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Report(Contract):
    @model_validator(mode="after")
    def validate_source(self):
        preview = self.mode == "preview"
        if self.is_contract_preview != preview:
            raise ValueError("preview marker does not match mode")

        def check(obj):
            if isinstance(obj, list):
                for item in obj:
                    check(item)
            if isinstance(obj, dict):
                for name, value in obj.items():
                    if name.endswith("_id"):
                        if value.startswith("FIXTURE_") != preview or value == "FIXTURE_":
                            raise ValueError(f"{name} does not match data source")
                    else:
                        check(value)

        check(self.model_dump())
        return self''']
    ts = [f"// {HEADER}"]
    for name, definition in SCHEMA["$defs"].items():
        base = "Report" if "oneOf" in definition else "Contract"
        py.append(f"\n\nclass {name}({base}):")
        ts.append(f"\nexport interface {name} {{")
        for key, field in definition["properties"].items():
            python, typescript = types(field)
            required = key in definition["required"]
            args = [] if required else ["default=None", "exclude_if=lambda value: value is None"]
            for src, dest in {"minimum": "ge", "maximum": "le", "minLength": "min_length",
                              "minItems": "min_length", "maxItems": "max_length",
                              "pattern": "pattern"}.items():
                if src in field:
                    args.append(f"{dest}={field[src]!r}")
            suffix = f" = Field({', '.join(args)})" if args else ""
            py.append(f"    {key}: {python}{suffix}")
            ts.append(f"  {key}{'' if required else '?'}: {typescript};")
        ts.append("}")
    union = " | ".join(types(f)[0] for f in SCHEMA["oneOf"])
    py.append(f"\n\nPayload = {union}")
    ts.append(f"\nexport type Payload = {union};")
    for path, lines in [(ROOT / "code_harness/contracts.py", py), (ROOT / "contracts/eval.types.ts", ts)]:
        text = "\n".join(lines) + "\n"
        if "--check" in sys.argv:
            if text != path.read_text():
                raise SystemExit(f"Stale generated binding: {path}")
        else:
            path.write_text(text)


if __name__ == "__main__":
    generate()
