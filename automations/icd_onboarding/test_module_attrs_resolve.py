"""Every `ALIAS.NAME` in this package really exists on that module.

WHY THIS EXISTS. On 2026-12-05 `board.FINAL_STATUS` was removed (Megan had
said she did not want a Final Status column) and one reference to it survived
in `eco_steps.from_ownerville`. 1,119 tests passed: that function opens a
browser, so it is only ever SOURCE-INSPECTED here and the line never ran. The
box found it instead -- the ownerville step died with AttributeError on every
pass until it was fixed, which looked exactly like "Charter's read found
nothing".

A name that does not exist is not a judgement call, so nothing here needs a
browser to check it: resolve the aliases from each file's own imports and ask
the module. Cheap, and it covers every line, run or not.
"""
import ast
import importlib
import pathlib
import unittest

HERE = pathlib.Path(__file__).parent
# Attributes that genuinely appear at runtime only (set by a caller, or on an
# object this cannot know the type of). Each one is a deliberate exception.
SKIP = {
    ("board", "_fold"),          # private, exists; kept out of the public list
}


def alias_map(tree):
    """{local alias: the one dotted module it always means}.

    AN ALIAS THAT MEANS TWO THINGS IS DROPPED. These files import inside
    functions as well as at the top, and `BC` is `board_chrome` in one
    function and `blueink_docs.config` in another -- perfectly fine, and
    unresolvable without full scope tracking. Checking it anyway reported ten
    failures that were all this. Dropping it loses a little coverage and
    keeps every answer trustworthy, which is the trade this test needs.
    """
    seen = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            for a in node.names:
                seen.setdefault(a.asname or a.name, set()).add(
                    "%s.%s" % (node.module, a.name))
        elif isinstance(node, ast.Import):
            for a in node.names:
                # `import urllib.request` binds `urllib`, not the submodule.
                local = a.asname or a.name.split(".")[0]
                seen.setdefault(local, set()).add(
                    a.name if a.asname else a.name.split(".")[0])
    return {k: next(iter(v)) for k, v in seen.items() if len(v) == 1}


def shadowed(tree):
    """Names the file assigns to, which may not be the module any more."""
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    out.add(t.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for a in node.args.args + node.args.kwonlyargs:
                out.add(a.arg)
    return out


class EveryModuleAttributeResolves(unittest.TestCase):
    def test_it(self):
        checked = bad = 0
        for path in sorted(HERE.glob("*.py")):
            if path.name.startswith("test_"):
                continue
            tree = ast.parse(path.read_text())
            aliases, skip_names = alias_map(tree), shadowed(tree)
            mods = {}
            for alias, dotted in aliases.items():
                if alias in skip_names:
                    continue
                try:
                    mods[alias] = importlib.import_module(dotted)
                except Exception:        # not a module (a class, a function)
                    continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Attribute):
                    continue
                if not isinstance(node.value, ast.Name):
                    continue
                mod = mods.get(node.value.id)
                if mod is None:
                    continue
                name = mod.__name__.split(".")[-1]
                if (name, node.attr) in SKIP:
                    continue
                checked += 1
                with self.subTest(file=path.name, ref="%s.%s"
                                  % (node.value.id, node.attr)):
                    if not hasattr(mod, node.attr):
                        bad += 1
                        self.fail(
                            "%s:%d -- %s.%s does not exist on %s"
                            % (path.name, node.lineno, node.value.id,
                               node.attr, mod.__name__))
        self.assertGreater(checked, 200,
                           "it checked almost nothing -- the alias resolution "
                           "has probably broken rather than the code passing")


if __name__ == "__main__":
    unittest.main()
