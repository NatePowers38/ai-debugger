"""
disguise.py - remove the "intent" from a program without changing its logic.

    from disguise import disguise
    new_source, names = disguise(buggy_source("quicksort"), "quicksort")
    names["quicksort"]   # -> "f1", the new name of the main function

What it does:
  - removes docstrings and comments
  - renames every function the file defines to f1, f2, ...
  - renames every parameter and variable to v1, v2, ...
  - leaves built-ins (len, range, ...) and imported modules alone

The code still runs exactly the same way, bug included. The only clue left
about what it's supposed to do is the failing test.
"""

import ast
import builtins

_BUILTINS = set(dir(builtins))


def _strip_docstring(body):
    if (body and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)):
        body = body[1:] or [ast.Pass()]
    return body


class _Collector(ast.NodeVisitor):
    """Find every name the file itself defines, in order of appearance."""

    def __init__(self):
        self.functions, self.variables, self.imported = [], [], set()

    def _add(self, lst, name):
        if name not in lst:
            lst.append(name)

    def visit_FunctionDef(self, node):
        self._add(self.functions, node.name)
        for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
            self._add(self.variables, a.arg)
        for a in (node.args.vararg, node.args.kwarg):
            if a:
                self._add(self.variables, a.arg)
        self.generic_visit(node)

    def visit_Lambda(self, node):
        for a in node.args.args:
            self._add(self.variables, a.arg)
        self.generic_visit(node)

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Store):
            self._add(self.variables, node.id)

    def visit_ExceptHandler(self, node):
        if node.name:
            self._add(self.variables, node.name)
        self.generic_visit(node)

    def visit_Import(self, node):
        for a in node.names:
            self.imported.add((a.asname or a.name).split(".")[0])

    visit_ImportFrom = visit_Import


class _Renamer(ast.NodeTransformer):
    def __init__(self, mapping):
        self.mapping = mapping

    def _new(self, name):
        return self.mapping.get(name, name)

    def visit_FunctionDef(self, node):
        node.name = self._new(node.name)
        node.body = _strip_docstring(node.body)
        self.generic_visit(node)
        return node

    def visit_arg(self, node):
        node.arg = self._new(node.arg)
        return node

    def visit_Name(self, node):
        node.id = self._new(node.id)
        return node

    def visit_ExceptHandler(self, node):
        if node.name:
            node.name = self._new(node.name)
        self.generic_visit(node)
        return node

    def visit_Global(self, node):
        node.names = [self._new(n) for n in node.names]
        return node

    visit_Nonlocal = visit_Global


def disguise(source, entry_name):
    """Return (disguised_source, mapping from old names to new names)."""
    tree = ast.parse(source)
    # Drop module-level strings (QuixBugs puts its docstring at the bottom).
    tree.body = [n for n in tree.body
                 if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                         and isinstance(n.value.value, str))]

    c = _Collector()
    c.visit(tree)
    keep = _BUILTINS | c.imported
    mapping = {}
    for i, f in enumerate(c.functions, 1):
        mapping[f] = f"f{i}"
    n = 0
    for v in c.variables:
        if v in mapping or v in keep or v == "_":
            continue
        n += 1
        mapping[v] = f"v{n}"

    tree = _Renamer(mapping).visit(tree)
    ast.fix_missing_locations(tree)
    new_source = ast.unparse(tree) + "\n"
    mapping.setdefault(entry_name, entry_name)
    return new_source, mapping
