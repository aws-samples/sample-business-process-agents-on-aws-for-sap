# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""TypeScript twins of the runtime data contracts in `types/*.schema.json`, and of the
REST shapes in `openapi.yaml` that the app reads (:data:`OPENAPI_TWINS`, and the
service types with the route list in :data:`API_TWIN`).

`deploy.sh usecase run business-operations types` writes them; `types --check` (and
the drift test) fails when a committed twin differs from what its schema produces.

Stdlib only, and PyYAML for `openapi.yaml`, so the check runs offline in the test suite. It understands the subset
of JSON Schema those files use and refuses any other keyword, so a schema that
outgrows it fails loudly instead of generating a wrong type.

The values more than one language reads (:data:`CONSTANTS`) are emitted too: into the
TypeScript twins, and into `agent/utils/contracts.py`, which the API layer takes by
symlink. So no reader states a status list, an id pattern or the live-run window itself.

`types/pack-spec.schema.json` has one more copy: the authoring MCP's `create_pack` input
schema, inlined between two marker lines in `tools/mcp-authoring/mcp_authoring.py`
(:data:`MCP_TWIN`), because that file travels alone and so cannot read the schema.
"""

from __future__ import annotations

import json
import re
import textwrap
from pathlib import Path

UC = Path(__file__).resolve().parents[1]
SCHEMAS = UC / "types"
TWINS = {
    "cases.schema.json": UC / "frontend" / "src" / "types" / "generated-cases.ts",
    "pack-spec.schema.json": UC / "frontend/src/types/generated-pack-spec.ts",
}
# Keywords that change no TypeScript type are accepted and ignored.
_KNOWN = {
    "$schema", "$comment", "title", "description", "type", "properties", "required",
    "additionalProperties", "items", "$ref", "enum", "definitions",
    "pattern", "minProperties", "minItems", "maxItems", "default",
    "format", "minLength", "maxLength", "minimum", "uniqueItems", "propertyNames",
    "x-stale-after-seconds", "x-set-by-platform",
}  # fmt: skip
_SCALARS = {"string": "string", "integer": "number", "number": "number",
            "boolean": "boolean", "null": "null"}  # fmt: skip
WIDTH = 100

#: Name -> `<schema file>#<JSON pointer>`, the file relative to `types/`.
CONSTANTS = {
    "CASE_STATUSES": "cases.schema.json#/definitions/CaseStatus/enum",
    # The poller creates a case `detected` and the invoker moves it to `processing`;
    # `update_case_state` refuses both, and its tool spec advertises the rest.
    "PLATFORM_CASE_STATUSES": "cases.schema.json#/definitions/CaseStatus/x-set-by-platform",
    "CASE_ID_PATTERN": "cases.schema.json#/properties/case_id/pattern",
    "PACK_ID_PATTERN": "cases.schema.json#/definitions/PackId/pattern",
    "SHORT_ID_PATTERN": "../packs/pack.schema.json#/properties/source/properties/short_id/pattern",
    "LIVE_RUN_STALE_SECONDS": "cases.schema.json#/definitions/LiveRun/x-stale-after-seconds",
}
#: The create form's own checks, in `generated-pack-spec.ts` only.
PACK_SPEC_CONSTANTS = {
    "PACK_SPEC_NAME_PATTERN": "pack-spec.schema.json#/definitions/Name/pattern",
    "PACK_SPEC_MAX_TEXT": "pack-spec.schema.json#/definitions/Text/maxLength",
    "PACK_SPEC_CONSTANT_PATTERN": "pack-spec.schema.json#/properties/constants/propertyNames/pattern",
}
#: The twin of `types/pack-spec.schema.json` that a stdlib-only file carries.
MCP_TWIN = UC / "tools" / "mcp-authoring" / "mcp_authoring.py"
_MCP_BLOCK = re.compile(
    r"(# BEGIN GENERATED from types/pack-spec\.schema\.json[^\n]*\n).*?"
    r"(# END GENERATED\n)",
    re.DOTALL,
)
#: Twin -> the `openapi.yaml` component schemas it holds, in order. Every schema one of
#: them `$ref`s must be listed too.
OPENAPI_TWINS = {
    UC / "frontend" / "src" / "types" / "generated-lessons.ts": (
        "LessonStatus", "LessonReason", "LessonScreen", "LessonProposal",
        "LessonReviewed", "LessonOutcome",
    ),
}  # fmt: skip
#: The app's REST types: each name is a route's 2xx responses, or its request
#: body with a trailing `body`. The components they reference are emitted too, and the
#: file ends with every route the contract declares (`API_ROUTES`).
API_TWIN = UC / "frontend" / "src" / "types" / "generated-api.ts"
API_TYPES = {
    "CaseQueryPage": "GET /cases",
    "ViewCounts": "GET /cases/counts",
    "CaseSummary": "GET /cases/summary",
    "RatingSaved": "PUT /cases/{case_id}/rating",
    "CaseRatings": "GET /cases/{case_id}/ratings",
    "CaseReplyBody": "POST /cases/{case_id}/reply body",
    "CaseReplied": "POST /cases/{case_id}/reply",
    "LessonQueue": "GET /lessons",
    "DeploymentSettings": "GET /deployment/settings",
    "ContactsSaved": "PUT /deployment/settings",
    "DeploymentTriggerMode": "GET /deployment/trigger-mode",
    "DeploymentTriggerModeSaved": "PUT /deployment/trigger-mode",
    "DeploymentStopped": "POST /deployment/stop",
    "Registry": "GET /registry",
    "PackCreateBody": "POST /packs body",
    "PackWritten": "PATCH /packs/{pack_id}",
    "PackStatuses": "GET /packs/status",
    "PackDocument": "GET /packs/{pack_id}",
    "PackSops": "GET /packs/{pack_id}/sops",
    "SopDocument": "GET /packs/{pack_id}/sops/{process_type}",
    "SopSaved": "PUT /packs/{pack_id}/sops/{process_type}",
    "SopChecked": "POST /packs/{pack_id}/sops/{process_type}/check",
    "PackRules": "GET /packs/{pack_id}/rules",
    "PackControls": "GET /packs/{pack_id}/controls",
    "LimitsSaved": "PUT /packs/{pack_id}/controls",
    "PackContacts": "GET /packs/{pack_id}/contacts",
    "PackTriggerMode": "GET /packs/{pack_id}/trigger-mode",
    "PackTriggerModeSaved": "PUT /packs/{pack_id}/trigger-mode",
    "BasePrompt": "GET /packs/{pack_id}/base_prompt",
    "PackVersions": "GET /packs/{pack_id}/versions",
    "PackVersionDocument": "GET /packs/{pack_id}/versions/{version}",
    "PackEvaluations": "GET /packs/{pack_id}/evaluations",
    "ExampleCaseSaved": "PUT /packs/{pack_id}/evaluations/{test_id}",
}
#: Components whose authority is a schema under `types/`: the twin names that type instead.
API_EXTERNAL = {
    "Case": ("WorkItem", "./generated-cases"),
    **{n: (n, "./generated-lessons") for n in OPENAPI_TWINS[next(iter(OPENAPI_TWINS))]},
}
PY_TWIN = UC / "agent" / "utils" / "contracts.py"
#: The run client is its own package, so it gets its own copy of the one value it reads.
RUN_CLIENT_TWIN = UC / "frontend" / "src" / "lib" / "run" / "generated-contract.ts"
_HEAD = (
    "Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.",
    "SPDX-License-Identifier: Apache-2.0",
    "GENERATED from use-cases/business-operations/types/. Do not edit:",
    "change the schema, then run `deploy.sh usecase run business-operations types`.",
)


def _pascal(text: str) -> str:
    return "".join(
        w[:1].upper() + w[1:].lower() for w in re.split(r"[^A-Za-z0-9]+", text) if w
    )


def _doc(text: str | None, indent: str) -> list[str]:
    if not text:
        return []
    lines = [f"{indent}/**"]
    for i, para in enumerate(text.split("\n\n")):
        if i:
            lines.append(f"{indent} *")
        wrapped = textwrap.wrap(para, WIDTH - len(indent) - 3, break_on_hyphens=False)
        lines += [f"{indent} * {line}" for line in wrapped]
    return lines + [f"{indent} */"]


class _Emitter:
    def __init__(self, schema: dict, source: str):
        self.defs = schema.get("definitions", {})
        self.source = source
        self.blocks: list[list[str]] = []
        self.enums: dict[str, list] = {}

    def _check(self, spec: dict, where: str) -> None:
        unknown = set(spec) - _KNOWN
        if unknown:
            raise ValueError(
                f"{self.source} {where}: unsupported keyword(s) {sorted(unknown)}"
            )

    def _enum(self, name: str, spec: dict) -> str:
        values = [v for v in spec["enum"] if v is not None]
        if name in self.enums:
            if self.enums[name] != values:
                raise ValueError(f"{self.source}: two enums would both be named {name}")
            return name
        self.enums[name] = values
        members = [f'  {_pascal(v)} = "{v}",' for v in values]
        self.blocks.append(
            [
                *_doc(spec.get("description"), ""),
                f"export enum {name} {{",
                *members,
                "}",
            ]
        )
        return name

    def type_of(self, spec: dict, where: str, name: str) -> str:
        self._check(spec, where)
        if "$ref" in spec:
            ref = spec["$ref"].rsplit("/", 1)[-1]
            target = self.defs[ref]
            # A named scalar (a string with a pattern) has no TypeScript name of its own.
            named = "properties" in target or "enum" in target
            return ref if named else self.type_of(target, f"definitions/{ref}", ref)
        types = spec.get("type")
        if "enum" in spec:
            enum = self._enum(_pascal(name), spec)
            return (
                "null | " + enum
                if isinstance(types, list) and "null" in types
                else enum
            )
        if isinstance(types, list):
            return " | ".join(
                sorted(self.type_of({**spec, "type": t}, where, name) for t in types)
            )
        if types in _SCALARS:
            return _SCALARS[types]
        if types == "array":
            item = self.type_of(spec["items"], f"{where}/items", name)
            return f"({item})[]" if " " in item else f"{item}[]"
        if types == "object" and "properties" not in spec:
            extra = spec.get("additionalProperties", True)
            value = "any" if extra is True else self.type_of(extra, f"{where}/*", name)
            return f"{{ [key: string]: {value} }}"
        raise ValueError(
            f"{self.source} {where}: name this {types or 'schema'} under definitions"
        )

    def interface(self, name: str, spec: dict, where: str) -> None:
        self._check(spec, where)
        block = [*_doc(spec.get("description"), ""), f"export interface {name} {{"]
        self.blocks.append(block)  # before the enums its properties register
        required = set(spec.get("required", ()))
        for prop, sub in spec["properties"].items():
            ts = self.type_of(sub, f"{where}/{prop}", prop)
            block += [
                *_doc(sub.get("description"), "  "),
                f"  {prop}{'' if prop in required else '?'}: {ts}",
            ]
        extra = spec.get("additionalProperties", True)
        if extra is not False:
            if extra is not True:
                raise ValueError(f"{self.source} {where}: properties plus a typed map")
            block.append("  [property: string]: any")
        block.append("}")

    def emit(self, schema: dict) -> str:
        self.interface(schema["title"], schema, "")
        return self.emit_defs(self.defs, f"types/{self.source}")

    def emit_defs(self, names, source: str) -> str:
        for name in names:
            spec = self.defs[name]
            if "properties" in spec:
                self.interface(name, spec, f"definitions/{name}")
            elif "enum" in spec:
                self._enum(name, spec)
        head = [
            "// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.",
            "// SPDX-License-Identifier: Apache-2.0",
            f"// GENERATED from use-cases/business-operations/{source}. Do not edit:",
            "// change the schema, then run `deploy.sh usecase run business-operations types`.",
        ]
        return "\n\n".join("\n".join(b) for b in [head, *self.blocks]) + "\n"


def constants(table: dict[str, str] = CONSTANTS) -> dict[str, object]:
    """:data:`CONSTANTS` (or another such table), each read from its schema."""
    out = {}
    for name, ref in table.items():
        file, _, pointer = ref.partition("#")
        value = json.loads((SCHEMAS / file).read_text())
        for part in pointer.strip("/").split("/"):
            value = value[part]
        out[name] = (
            [v for v in value if v is not None] if isinstance(value, list) else value
        )
    return out


def _ts_constants(table: dict[str, str]) -> list[str]:
    out = []
    for name, value in constants(table).items():
        if isinstance(value, list):
            items = "".join(f"  {json.dumps(v)},\n" for v in value)
            out.append(f"export const {name} = [\n{items}] as const")
        else:
            out.append(f"export const {name} = {json.dumps(value)} as const")
    return out


def render(schema_name: str) -> str:
    schema = json.loads((SCHEMAS / schema_name).read_text())
    text = _Emitter(schema, schema_name).emit(schema)
    table = {
        "cases.schema.json": CONSTANTS,
        "pack-spec.schema.json": PACK_SPEC_CONSTANTS,
    }.get(schema_name)
    if table:
        text += "\n" + "\n".join(_ts_constants(table)) + "\n"
    return text


def _inline(node, defs: dict):
    """`node` with every `#/definitions/<name>` reference replaced by its target."""
    if isinstance(node, list):
        return [_inline(item, defs) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        siblings = {k: v for k, v in node.items() if k != "$ref"}
        return _inline({**defs[node["$ref"].rsplit("/", 1)[-1]], **siblings}, defs)
    return {key: _inline(value, defs) for key, value in node.items()}


def _render_mcp() -> str:
    """`mcp_authoring.py` with the spec schema, inlined, between its marker lines. Inlined
    because an MCP host is not required to resolve a `$ref`."""
    schema = json.loads((SCHEMAS / "pack-spec.schema.json").read_text())
    keep = {"type", "required", "additionalProperties", "properties", "description"}
    spec = _inline(
        {k: v for k, v in schema.items() if k in keep}, schema["definitions"]
    )
    body = json.dumps(spec, indent=2, ensure_ascii=False)
    block = f'PACK_SPEC: dict = json.loads(\n    r"""\n{body}\n"""\n)\n'
    text, found = _MCP_BLOCK.subn(
        lambda m: m[1] + block + m[2], MCP_TWIN.read_text(), count=1
    )
    if not found:
        raise ValueError(f"{MCP_TWIN.name} has no GENERATED block for the pack spec")
    return text


def render_openapi(names) -> str:
    import yaml

    spec = yaml.safe_load((UC / "openapi.yaml").read_text())
    schemas = spec["components"]["schemas"]
    return _Emitter({"definitions": schemas}, "openapi.yaml").emit_defs(
        names, "openapi.yaml"
    )


_API_KNOWN = _KNOWN | {"nullable", "allOf", "oneOf", "example", "minimum", "maximum"}
_METHODS = ("get", "put", "post", "patch", "delete")


def _group(ts: str) -> str:
    """`ts`, in parentheses when a `[]` or `&` after it would bind to its last member."""
    depth = 0
    for i, ch in enumerate(ts):
        depth += (ch in "{[(") - (ch in "}])")
        if depth == 0 and ts[i : i + 3] in (" | ", " & "):
            return f"({ts})"
    return ts


class _Api:
    """TypeScript for the route shapes in `openapi.yaml`, as openapi-typescript reads them:
    an enum is a union of literals, an inline object is an object type, `nullable` adds
    `| null`, and an object closes unless it sets `additionalProperties`."""

    def __init__(self, spec: dict):
        self.spec = spec
        self.refs: list[str] = []
        #: Twin module -> the type names a file `$ref` takes from it.
        self.files: dict[str, set[str]] = {}

    def _file_ref(self, ref: str, where: str) -> str:
        """A `$ref` to a schema under `types/`: that schema's title, from its own twin."""
        path = (UC / ref).resolve()
        if path.parent != SCHEMAS or path.name not in TWINS:
            raise ValueError(
                f"openapi.yaml {where}: $ref {ref} is not a schema in TWINS"
            )
        title = json.loads(path.read_text())["title"]
        self.files.setdefault(f"./{TWINS[path.name].stem}", set()).add(title)
        return title

    def ts(self, s: dict, where: str, indent: str = "") -> str:
        unknown = set(s) - _API_KNOWN
        if unknown:
            raise ValueError(
                f"openapi.yaml {where}: unsupported keyword(s) {sorted(unknown)}"
            )
        if "$ref" in s and not s["$ref"].startswith("#"):
            out = self._file_ref(s["$ref"], where)
        elif "$ref" in s:
            name = s["$ref"].rsplit("/", 1)[-1]
            if name not in self.refs:
                self.refs.append(name)
            out = API_EXTERNAL.get(name, (name,))[0]
        elif "allOf" in s or "oneOf" in s:
            joint = " & " if "allOf" in s else " | "
            parts = s.get("allOf") or s["oneOf"]
            out = joint.join(
                _group(self.ts(p, f"{where}/{i}", indent)) for i, p in enumerate(parts)
            )
        elif "enum" in s:
            out = " | ".join(json.dumps(v) for v in s["enum"] if v is not None)
        elif s.get("type") == "array":
            item = self.ts(s.get("items", {}), f"{where}/items", indent)
            n = s.get("minItems")
            pair = n is not None and n == s.get("maxItems") and n <= 4
            out = f"[{', '.join([item] * n)}]" if pair else f"{_group(item)}[]"
        elif s.get("type") == "object" or "properties" in s:
            out = self._object(s, where, indent)
        else:
            out = _SCALARS.get(s.get("type"), "any")
        return f"{out} | null" if s.get("nullable") else out

    def _object(self, s: dict, where: str, indent: str) -> str:
        props, extra = s.get("properties") or {}, s.get("additionalProperties")
        value = (
            self.ts(extra, f"{where}/*", indent)
            if isinstance(extra, dict) and extra
            else "any"
        )
        if not props:
            return f"{{ [key: string]: {value} }}"
        inner, required = indent + "  ", set(s.get("required", ()))
        lines = ["{"]
        for name, sub in props.items():
            key = name if re.fullmatch(r"[A-Za-z_$][\w$]*", name) else json.dumps(name)
            optional = "" if name in required else "?"
            lines += _doc(sub.get("description"), inner)
            lines.append(
                f"{inner}{key}{optional}: {self.ts(sub, f'{where}/{name}', inner)}"
            )
        if extra not in (None, False):
            lines.append(f"{inner}[property: string]: any")
        return "\n".join([*lines, f"{indent}}}"])

    def schema_of(self, ref: str) -> dict:
        method, path, *body = ref.split()
        op = self.spec["paths"][path][method.lower()]
        if body:
            return op["requestBody"]["content"]["application/json"]["schema"]
        ok = [r for c, r in op["responses"].items() if str(c).startswith("2")]
        schemas = [r["content"]["application/json"]["schema"] for r in ok]
        return schemas[0] if len(schemas) == 1 else {"oneOf": schemas}

    def block(self, name: str, s: dict, where: str, doc: str | None) -> list[str]:
        ts = self.ts(s, where)
        closed = ts.startswith("{") and _group(ts) == ts and not s.get("nullable")
        head = f"export interface {name} " if closed else f"export type {name} = "
        return [*_doc(doc, ""), head + ts]


def render_api() -> str:
    import yaml

    spec = yaml.safe_load((UC / "openapi.yaml").read_text())
    api = _Api(spec)
    blocks = []
    for name, ref in API_TYPES.items():
        s = api.schema_of(ref)
        doc = f"`{ref}`." + (f"\n\n{s['description']}" if s.get("description") else "")
        blocks.append(api.block(name, s, ref, doc))
    schemas = spec["components"]["schemas"]
    done: set[str] = set()
    while pending := [r for r in api.refs if r not in done and r not in API_EXTERNAL]:
        for name in pending:
            done.add(name)
            blocks.append(
                api.block(name, schemas[name], name, schemas[name].get("description"))
            )
    imports = {f: set(ts) for f, ts in api.files.items()}
    for n, (t, f) in API_EXTERNAL.items():
        if n in api.refs:
            imports.setdefault(f, set()).add(t)
    routes = [
        f"  {json.dumps(p)}: [{', '.join(json.dumps(m.upper()) for m in ops if m in _METHODS)}],"
        for p, ops in spec["paths"].items()
    ]
    head = [
        "// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.",
        "// SPDX-License-Identifier: Apache-2.0",
        "// GENERATED from use-cases/business-operations/openapi.yaml. Do not edit:",
        "// change the contract, then run `deploy.sh usecase run business-operations types`.",
        *(
            f'import type {{ {", ".join(sorted(ts))} }} from "{f}"'
            for f, ts in sorted(imports.items())
        ),
    ]
    tail = [
        "/** Every route the contract declares, with its methods. */",
        "export const API_ROUTES = {",
        *routes,
        "} as const",
    ]
    return "\n\n".join("\n".join(b) for b in [head, *blocks, tail]) + "\n"


def _render_py() -> str:
    lines = [
        *(f"# {h}" for h in _HEAD),
        "",
        '"""Constants the runtime data contracts declare."""',
        "",
    ]
    for name, value in constants().items():
        if isinstance(value, list):
            lines += [f"{name} = (", *(f"    {json.dumps(v)}," for v in value), ")"]
        else:
            lines.append(f"{name} = {json.dumps(value)}")
    return "\n".join(lines) + "\n"


def _render_run_client() -> str:
    head = [f"// {h}" for h in _HEAD]
    live_run = {"LIVE_RUN_STALE_SECONDS": CONSTANTS["LIVE_RUN_STALE_SECONDS"]}
    return "\n".join([*head, "", *_ts_constants(live_run)]) + "\n"


def _outputs() -> dict[Path, str]:
    return {
        **{out: render(name) for name, out in TWINS.items()},
        **{out: render_openapi(names) for out, names in OPENAPI_TWINS.items()},
        API_TWIN: render_api(),
        PY_TWIN: _render_py(),
        RUN_CLIENT_TWIN: _render_run_client(),
        MCP_TWIN: _render_mcp(),
    }


def write() -> list[Path]:
    outputs = _outputs()
    for out, text in outputs.items():
        out.write_text(text)
    return list(outputs)


def stale() -> list[Path]:
    """Twins that differ from what their schema produces now."""
    return [
        out
        for out, text in _outputs().items()
        if not out.exists() or out.read_text() != text
    ]
