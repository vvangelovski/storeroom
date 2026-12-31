"""Static inventory, including nested imports; never initializes Django."""

import ast
from pathlib import Path


def signatures(body: list[ast.stmt], prefix: str = "") -> None:
    for node in body:
        if isinstance(
            node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ) and node.name.startswith("_"):
            continue
        if isinstance(node, ast.ClassDef):
            print("class", node.name, *(ast.unparse(b) for b in node.bases))
            signatures(node.body, node.name + ".")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            ret = " -> " + ast.unparse(node.returns) if node.returns else ""
            print(
                ("async " if isinstance(node, ast.AsyncFunctionDef) else "")
                + prefix
                + node.name
                + "("
                + ast.unparse(node.args)
                + ")"
                + ret
            )
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            print("binding", ast.unparse(node.targets[0]), ast.unparse(node.value.func))


for file in sorted(Path("storeroom").rglob("*")):
    if file.is_file() and file.suffix in {".js", ".html"}:
        print(file)
    if file.suffix != ".py":
        continue
    print("\n", file)
    tree = ast.parse(file.read_text())
    for item in ast.walk(tree):
        if isinstance(item, (ast.Import, ast.ImportFrom)):
            print(
                item.lineno, "top" if item in tree.body else "nested", ast.unparse(item)
            )
        if (
            isinstance(item, ast.Assign)
            and ast.unparse(item.targets[0]) == "dependencies"
        ):
            print(ast.unparse(item))
    signatures(tree.body)
