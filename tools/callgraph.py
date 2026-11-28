"""Does a script run a given function? A static look at the calls of a Python script and of the project's files it
imports, used by the exact check for open flags (cards.by_code).

    reach(script, files, target_file, target_function=None) -> (verdict, why)

`files` is {path from the top of the project: source}, as cards.closure(script) gives it. The verdict is one of

    "runs"      the script calls the flagged function (directly or through what it calls), or is the flagged file;
    "imports"   the flagged file is among the files the script reads in, and nothing the script runs reaches the
                flagged function (for a flag without a function: nothing of that file is called);
    "unknown"   the calls cannot be followed far enough to tell (a call through an object whose type is not known,
                getattr, exec, a star import), and the flagged function may be among them.

What the script runs starts at its top level: the statements outside any function, the `if __name__ == "__main__":`
block included. From there every function or class that is called, or named as a value (passed as a callback, kept
in a list), counts as run, and so does everything it calls in turn. A class that is called counts with all its
methods. A call `x.f()` where `x` is not a module or class of the project is followed only by its name: when the
flagged function has that name and lives in a class, the verdict is "unknown".
"""
import ast
import os

DYNAMIC = {"exec", "eval", "__import__", "import_module"}   # getattr is followed when its name is a constant


class Module:
    """The names a file defines and imports."""

    def __init__(self, path, src, mods):
        self.path, self.defs, self.classes, self.alias, self.names, self.star = path, {}, {}, {}, {}, []
        try:
            self.tree = ast.parse(src)
        except (SyntaxError, ValueError):
            self.tree = None
            return
        for n in self.tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.defs[n.name] = n
            elif isinstance(n, ast.ClassDef):
                self.classes[n.name] = n
        for n in ast.walk(self.tree):   # imports anywhere in the file (also inside functions)
            if isinstance(n, ast.Import):
                for a in n.names:
                    f = mods(a.name, path, 0)
                    if f:
                        self.alias[a.asname or a.name.split(".")[0]] = f if a.asname else mods(a.name.split(".")[0], path, 0) or f
            elif isinstance(n, ast.ImportFrom):
                base = mods(n.module or "", path, n.level) if (n.module or n.level) else None
                for a in n.names:
                    if a.name == "*":
                        if base:
                            self.star.append(base)
                        continue
                    sub = mods(((n.module + ".") if n.module else "") + a.name, path, n.level)
                    if sub:   # from package import module
                        self.alias[a.asname or a.name] = sub
                    elif base:
                        self.names[a.asname or a.name] = (base, a.name)


def link_aliases(mods):
    """Names bound at the top level to a module, a function or a class of another file (`B = T.B`, `W, Q = T.W, T.Q`,
    `f = g`): a module of the project is often handed on this way."""
    for _ in range(6):
        changed = False
        for m in mods.values():
            for node in (m.tree.body if m.tree is not None else []):
                if not isinstance(node, ast.Assign):
                    continue
                for tgt in node.targets:
                    pairs = list(zip(tgt.elts, node.value.elts)) if isinstance(tgt, ast.Tuple) and isinstance(node.value, ast.Tuple) and len(tgt.elts) == len(node.value.elts) else [(tgt, node.value)]
                    for t, v in pairs:
                        if not isinstance(t, ast.Name) or t.id in m.alias or t.id in m.names:
                            continue
                        got = None
                        if isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name) and v.value.id in m.alias and m.alias[v.value.id] in mods:
                            o = mods[m.alias[v.value.id]]
                            got = ("alias", o.alias[v.attr]) if v.attr in o.alias else ("name", (o.path, v.attr)) if v.attr in o.defs or v.attr in o.classes else ("name", o.names[v.attr]) if v.attr in o.names else None
                        elif isinstance(v, ast.Name):
                            got = ("alias", m.alias[v.id]) if v.id in m.alias else ("name", m.names[v.id]) if v.id in m.names else ("name", (m.path, v.id)) if v.id in m.defs or v.id in m.classes else None
                        if got:
                            (m.alias if got[0] == "alias" else m.names)[t.id] = got[1]
                            changed = True
        if not changed:
            return


def module_finder(files, root_files):
    """A function (dotted name, importing file, level) -> the path of that module among `files`, or None."""
    keys = set(files)

    def find(dotted, here, level):
        parts = [p for p in dotted.split(".") if p]
        bases = []
        d = os.path.dirname(here)
        if level:
            for _ in range(level - 1):
                d = os.path.dirname(d)
            bases = [d]
        else:
            while True:
                bases.append(d)
                if not d:
                    break
                d = os.path.dirname(d)
            bases.append("src")
        for b in bases:
            for cand in (os.path.join(b, *parts) + ".py", os.path.join(b, *parts, "__init__.py")):
                c = os.path.normpath(cand).replace(os.sep, "/").lstrip("./") if cand else cand
                if c in keys:
                    return c
        return None
    return find


def reach(script, files, target_file, target_function=None):
    if script == target_file:
        return "runs", f"the script is the flagged file {target_file}"
    if target_file not in files:
        return None, "the script does not read in the flagged file"
    find = module_finder(files, files)
    mods = {p: Module(p, s, find) for p, s in files.items() if p.endswith(".py")}
    link_aliases(mods)
    if script not in mods or mods[script].tree is None:
        return "unknown", "the script could not be read as Python"
    seen, todo = set(), []   # items: (path, name of a top-level function or class) whose body runs
    unknown = []             # why the calls could not be followed, where it matters
    attr_calls = set()       # names called as x.name() on something not known

    def resolve(m, name):
        """A name used in module m -> (path, top-level name) of the project, or None."""
        if name in m.defs or name in m.classes:
            return (m.path, name)
        if name in m.names:
            p, n = m.names[name]
            t = mods.get(p)
            if t and (n in t.defs or n in t.classes):
                return (p, n)
            if t:   # imported again through that module
                return resolve(t, n) if n in t.names else None
        for p in m.star:
            t = mods.get(p)
            if t and (name in t.defs or name in t.classes):
                return (p, name)
        return None

    def visit(m, body_nodes, cls=None):
        for node in body_nodes:
            for n in ast.walk(node):
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                    r = resolve(m, n.id)
                    if r:
                        todo.append(r)
                    if n.id in DYNAMIC:
                        unknown.append(f"{m.path} uses {n.id}")
                elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr" and len(n.args) >= 2:
                    obj, key = n.args[0], n.args[1]
                    if isinstance(obj, ast.Name) and obj.id in m.alias and m.alias[obj.id] in mods:
                        if isinstance(key, ast.Constant) and isinstance(key.value, str):
                            t = mods[m.alias[obj.id]]
                            r = (t.path, key.value) if key.value in t.defs or key.value in t.classes else resolve(t, key.value)
                            if r:
                                todo.append(r)
                        else:
                            unknown.append(f"{m.path} takes a name of {m.alias[obj.id]} with getattr")
                elif isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load):
                    v = n.value
                    if isinstance(v, ast.Name) and v.id in m.alias:   # module.name
                        t = mods.get(m.alias[v.id])
                        if t and (n.attr in t.defs or n.attr in t.classes):
                            todo.append((t.path, n.attr))
                        elif t and n.attr in t.names:
                            r = resolve(t, n.attr)
                            if r:
                                todo.append(r)
                    elif isinstance(v, ast.Name) and v.id in ("self", "cls") and cls is not None:
                        todo.append((m.path, cls + "." + n.attr))
                    else:
                        r = resolve(m, v.id) if isinstance(v, ast.Name) else None
                        if r and r[1] in mods[r[0]].classes:   # Class.method
                            todo.append((r[0], r[1] + "." + n.attr))
                        else:
                            attr_calls.add(n.attr)

    entry = mods[script]
    visit(entry, [n for n in entry.tree.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
          + [d for n in entry.tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) for d in n.decorator_list])
    # the top level of every imported file runs at import, too
    for p, m in mods.items():
        if p != script and m.tree is not None:
            visit(m, [n for n in m.tree.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom))
                      and not (isinstance(n, ast.If) and "__main__" in ast.dump(n.test))])
    while todo:
        p, name = todo.pop()
        if (p, name) in seen or p not in mods:
            continue
        seen.add((p, name))
        m = mods[p]
        if "." in name:   # a method
            c, meth = name.split(".", 1)
            node = next((x for x in m.classes[c].body if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name == meth), None) if c in m.classes else None
            if node is None and c in m.classes:   # inherited, or an attribute: take the bases as run
                for b in m.classes[c].bases:
                    if isinstance(b, ast.Name):
                        r = resolve(m, b.id)
                        if r:
                            todo.append((r[0], r[1] + "." + meth))
            if node is not None:
                visit(m, [node], c)
            continue
        if name in m.classes:   # a class that is used: all its methods count as run
            seen.update((p, name + "." + x.name) for x in m.classes[name].body if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)))
            visit(m, [m.classes[name]], name)
        elif name in m.defs:
            visit(m, [m.defs[name]])
    tf = target_file
    if target_function:
        hit = next((f"{n}" for p, n in seen if p == tf and (n == target_function or n.endswith("." + target_function))), None)
        if hit:
            return "runs", f"the script runs {target_function} of {tf}"
        in_class = any(isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name == target_function for c in (mods.get(tf).classes.values() if mods.get(tf) else []) for x in c.body)
        if target_function in attr_calls and (in_class or target_function not in (mods.get(tf).defs if mods.get(tf) else {})):
            return "unknown", f"the script calls a function named {target_function} on an object whose type the check cannot follow"
        hit = [u for u in unknown if " uses " in u or tf in u]
        if hit:
            return "unknown", "the calls cannot be followed: " + hit[0]
        return "imports", f"{tf} is in a file this script imports, but the script does not run {target_function}"
    used = sorted({n for p, n in seen if p == tf})
    if used:
        return "unknown", f"the flag names no function, and the script runs {', '.join(used[:4])} of {tf}"
    return "imports", f"{tf} is in a file this script imports, and the script runs nothing of it"
