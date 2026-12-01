"""JSON-Schema helpers shared by adapters: $ref inlining for every protocol and the OpenAPI-subset conversion Gemini needs.

Gemini's function-declaration schema is an OpenAPI subset: no $ref, no additionalProperties, and OBJECT types need named
properties. Free-form maps (e.g. `inputs: {"Sheet!C5": {...}}`) are therefore re-expressed as arrays of {key, value} pairs, and
`restore_maps` converts the model's arguments back before the application validates them with the ORIGINAL contract.
"""
import copy

GEMINI_KEYS = {'type', 'format', 'description', 'nullable', 'enum', 'properties', 'required', 'items', 'minItems', 'maxItems',
               'minimum', 'maximum', 'minLength', 'maxLength', 'pattern', 'anyOf', 'propertyOrdering'}


def inline_refs(schema: dict) -> dict:
    defs = schema.get('$defs') or schema.get('definitions') or {}

    def walk(node, depth=0):
        if depth > 40: return {}
        if isinstance(node, dict):
            if '$ref' in node:
                name = node['$ref'].split('/')[-1]
                merged = {**walk(copy.deepcopy(defs.get(name, {})), depth + 1), **{k: v for k, v in node.items() if k != '$ref'}}
                return walk(merged, depth + 1)
            return {k: walk(v, depth + 1) for k, v in node.items() if k not in ('$defs', 'definitions')}
        if isinstance(node, list): return [walk(v, depth + 1) for v in node]
        return node
    return walk(schema)


def to_gemini(schema: dict) -> tuple[dict, list[tuple[str, ...]]]:
    """Returns (OpenAPI-subset schema, list of property paths that were maps converted to key/value arrays)."""
    maps: list[tuple[str, ...]] = []

    def conv(node, path):
        if not isinstance(node, dict): return node
        node = dict(node)
        any_of = node.pop('anyOf', None)
        if any_of:
            non_null = [a for a in any_of if a.get('type') != 'null']
            nullable = len(non_null) < len(any_of)
            if len(non_null) == 1:
                out = conv({**non_null[0], **{k: v for k, v in node.items() if k in ('description',)}}, path)
                if nullable: out['nullable'] = True
                return out
            node['anyOf'] = [conv(a, path) for a in non_null]
            if nullable: node['nullable'] = True
        t = node.get('type')
        if isinstance(t, list):
            non_null = [x for x in t if x != 'null']
            node['type'] = non_null[0] if non_null else 'string'
            if 'null' in t: node['nullable'] = True
        if 'const' in node: node['enum'] = [node.pop('const')]
        if node.get('type') == 'object' and not node.get('properties') and isinstance(node.get('additionalProperties'), dict):
            maps.append(path)
            return {'type': 'array', 'description': (node.get('description', '') + ' (list of key/value pairs)').strip(),
                    'items': {'type': 'object', 'properties': {'key': {'type': 'string'}, 'value': conv(node['additionalProperties'], path + ('*',))},
                              'required': ['key', 'value']}}
        if node.get('type') == 'object' and not node.get('properties'):
            return {'type': 'object', 'description': node.get('description', 'free-form object'), 'properties': {'_': {'type': 'string', 'nullable': True}}}
        if 'properties' in node:
            node['properties'] = {k: conv(v, path + (k,)) for k, v in node['properties'].items()}
        if 'items' in node: node['items'] = conv(node['items'], path + ('[]',))
        if node.get('enum') is not None: node['enum'] = [str(e) for e in node['enum']] if node.get('type') == 'string' else node['enum']
        return {k: v for k, v in node.items() if k in GEMINI_KEYS}

    return conv(inline_refs(schema), ()), maps


def restore_maps(args, maps: list[tuple[str, ...]]):
    """Convert [{key, value}] arrays back into objects at the recorded paths (top-level argument properties)."""
    if not isinstance(args, dict) or not maps: return args
    out = dict(args)
    for path in maps:
        if len(path) == 1 and isinstance(out.get(path[0]), list):
            pairs = out[path[0]]
            if all(isinstance(p, dict) and 'key' in p for p in pairs):
                out[path[0]] = {str(p['key']): p.get('value') for p in pairs}
    return out
