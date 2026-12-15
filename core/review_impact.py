"""Bounded, read-only Python call graph for the two snapshots of one revision.

Direct calls and two-hop caller paths are resolved within this file. This is
an aid to human review, not an execution trace or evidence of safety.
"""

import ast
from collections import Counter, defaultdict
from typing import Any, Dict


_MAX_SOURCE_CHARS = 256 * 1024
_MAX_AST_NODES = 40_000
_MAX_GRAPH_NODES = 120
_MAX_GRAPH_EDGES = 240
_MAX_INDIRECT_PATHS = 120
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_DEFINITIONS = (*_FUNCTIONS, ast.ClassDef)


class _TooLarge(Exception):
    pass


class _Scope(ast.NodeVisitor):
    """Collect bindings and direct calls without attributing nested bodies to the caller."""

    def __init__(self, body):
        self.bindings = Counter()
        self.calls = []
        for stmt in body:
            self.visit(stmt)

    def visit_FunctionDef(self, node):
        self.bindings[node.name] += 1

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef

    def visit_Lambda(self, node):
        pass

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.bindings[node.id] += 1

    def visit_alias(self, node):
        self.bindings[node.asname or node.name.split(".")[0]] += 1

    def visit_ExceptHandler(self, node):
        if node.name:
            self.bindings[node.name] += 1
        self.generic_visit(node)

    # Capture patterns are strings, not Name nodes (Python 3.10+).
    visit_MatchAs = visit_MatchStar = visit_ExceptHandler

    def visit_MatchMapping(self, node):
        if node.rest:
            self.bindings[node.rest] += 1
        self.generic_visit(node)

    def visit_Call(self, node):
        self.calls.append(node.func)
        self.generic_visit(node)


def _targets(fn, owner, module):
    scope = _Scope(fn.body)
    args = fn.args
    positional = [*args.posonlyargs, *args.args]
    params = {arg.arg for arg in (*positional, *args.kwonlyargs, args.vararg, args.kwarg) if arg}
    receiver = None
    if owner and positional:
        decorators = {d.id for d in fn.decorator_list if isinstance(d, ast.Name)}
        expected = "cls" if "classmethod" in decorators else "self"
        if "staticmethod" not in decorators and positional[0].arg == expected and expected not in scope.bindings:
            receiver = expected

    def is_global(name):
        return ("*" not in module.bindings and module.bindings[name] == 1
                and name not in params and name not in scope.bindings)

    for func in scope.calls:
        if isinstance(func, ast.Name) and is_global(func.id):
            yield func.id
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            name = func.value.id
            if name == receiver:
                yield f"{owner}.{func.attr}"
            elif is_global(name):
                yield f"{name}.{func.attr}"


def _snapshot(text):
    tree = ast.parse(text)
    for index, node in enumerate(ast.walk(tree)):
        if index >= _MAX_AST_NODES or (isinstance(node, _DEFINITIONS) and len(node.name) > 200):
            raise _TooLarge
    module = _Scope(tree.body)
    definitions = {}
    ambiguous = set()
    calls = set()

    def collect(body, namespace, owner=""):
        for fn in body:
            if not isinstance(fn, _FUNCTIONS):
                continue
            name = f"{owner}.{fn.name}" if owner else fn.name
            if namespace.bindings[fn.name] != 1 or (owner and module.bindings[owner] != 1):
                ambiguous.add(name)
                continue
            # Ignore comments, formatting and line-number shifts. Include
            # signatures, decorators, defaults, docstrings and nested bodies.
            definitions[name] = (fn.lineno, ast.dump(fn, include_attributes=False))
            calls.update((name, target) for target in _targets(fn, owner, module))

    collect(tree.body, module)
    for cls in tree.body:
        if isinstance(cls, ast.ClassDef):
            collect(cls.body, _Scope(cls.body), cls.name)
    return definitions, {pair for pair in calls if pair[1] in definitions}, ambiguous


def _indirect_callers(visible_edges, changed, ignored, before, after, old_edges, new_edges):
    """Expand only visible incoming edges, never joining different snapshots."""
    def index(edges):
        incoming = defaultdict(set)
        for source, target in edges:
            if source != target and source not in ignored:
                incoming[target].add(source)
        return incoming

    def sources(incoming, via, target):
        if via not in incoming[target]:
            return set()
        # A direct call takes precedence in this snapshot. Exclude cycles back
        # to the changed function as well as self-calls excluded by index().
        return incoming[via].difference(incoming[target], {target})

    old, new = index(old_edges), index(new_edges)
    paths = []
    for via, target in visible_edges:
        if target not in changed or via == target:
            continue
        left, right = sources(old, via, target), sources(new, via, target)
        # Sort only one hop's fan-in at a time, never the full Cartesian product.
        for source in sorted(left | right, key=lambda name: (name in left and name in right, name)):
            if len(paths) >= _MAX_INDIRECT_PATHS:
                return paths, True
            paths.append({
                "source": source, "via": via, "target": target,
                "status": "added" if source not in left else "removed" if source not in right else "unchanged",
                "before_line": before[source][0] if source in left else None,
                "after_line": after[source][0] if source in right else None,
            })
    return paths, False


def build_review_impact(base_text: str, candidate_text: str) -> Dict[str, Any]:
    """Compare changed functions, direct neighbors and two-hop caller paths.

    Methods use Class.method IDs. Dynamic dispatch, aliases, external modules and
    nested functions are not resolved. Nodes and edges stay one hop deep. Each
    indirect path supplies its own source definition lines for eligible sides.
    """
    result = {"status": "empty", "nodes": [], "edges": [], "truncated": False}
    if not isinstance(base_text, str) or not isinstance(candidate_text, str):
        return dict(result, status="invalid")
    try:
        if max(len(base_text), len(candidate_text)) > _MAX_SOURCE_CHARS:
            raise _TooLarge
        before, old_edges, old_ambiguous = _snapshot(base_text)
        after, new_edges, new_ambiguous = _snapshot(candidate_text)
    except (SyntaxError, ValueError):
        return dict(result, status="invalid")
    except (_TooLarge, RecursionError, OverflowError, MemoryError):
        return dict(result, status="too_large")

    # Rebinding a name makes its target uncertain. Do not report a function
    # removal simply because its definition became ambiguous on one side.
    ignored = old_ambiguous | new_ambiguous
    changed = ((before.keys() ^ after.keys()) - ignored) | {
        name for name in before.keys() & after.keys() if before[name][1] != after[name][1]
    }
    if not changed:
        return result
    links = {(a, b) for a, b in old_edges | new_edges
             if (a in changed or b in changed) and a not in ignored and b not in ignored}
    names = changed | {name for pair in links for name in pair}
    # Preserve changed definitions before neighbors, and changed calls before
    # stable ones. The same snapshots always produce the same display order.
    touched = changed | {name for pair in links - (old_edges & new_edges) for name in pair}
    ordered = sorted(names, key=lambda n: (n not in changed, n not in touched, (after.get(n) or before[n])[0], n))
    visible = set(ordered[:_MAX_GRAPH_NODES])
    edges = sorted((e for e in links if e[0] in visible and e[1] in visible),
                   key=lambda e: (e in old_edges and e in new_edges, e))
    for name in ordered[:_MAX_GRAPH_NODES]:
        status = "modified" if name in changed else "unchanged"
        result["nodes"].append({
            "id": name,
            "status": "added" if name not in before else "removed" if name not in after else status,
            "before_line": before[name][0] if name in before else None,
            "after_line": after[name][0] if name in after else None,
        })
    visible_edges = edges[:_MAX_GRAPH_EDGES]
    for pair in visible_edges:
        result["edges"].append({
            "source": pair[0], "target": pair[1],
            "status": "added" if pair not in old_edges else "removed" if pair not in new_edges else "unchanged",
        })
    indirect, partial = _indirect_callers(visible_edges, changed, ignored, before, after, old_edges, new_edges)
    result.update(status="ok", indirect=indirect,
                  truncated=partial or len(visible) < len(names) or len(visible_edges) < len(links))
    return result
