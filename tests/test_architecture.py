import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "i_love_open_converter"
FORBIDDEN = {"api", "main", "worker", "conversion_dispatch", "http_runtime"}


def test_format_modules_do_not_depend_on_application_layers():
    modules = sorted(
        set(PACKAGE.glob("*_ops.py"))
        | set(PACKAGE.glob("*_worker.py"))
        | set(PACKAGE.glob("pdf_*.py"))
    )
    violations = []
    for module in modules:
        for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                names = (node.module or "").split(".")
                if node.level and not node.module:
                    names = [alias.name for alias in node.names]
            elif isinstance(node, ast.Import):
                names = [part for alias in node.names for part in alias.name.split(".")]
            else:
                continue
            if forbidden := FORBIDDEN.intersection(names):
                violations.append(f"{module.name}:{node.lineno}: {sorted(forbidden)}")
    assert not violations, "\n".join(violations)
