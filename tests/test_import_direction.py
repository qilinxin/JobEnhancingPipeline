"""Keep project packages importing in one direction, from orchestration down to core."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {
    "core": set(),
    "storage": {"core"},
    "scoring": {"core", "storage"},
    "documents": {"core", "storage", "scoring"},
    "collector": {"core", "storage"},
    "web": {"core", "storage", "scoring", "documents", "collector"},
    "workflow": {"core", "storage", "scoring", "documents", "collector"},
}


def imported_packages(path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node.module.split(".")[0]


class ImportDirectionTests(unittest.TestCase):
    def test_packages_import_only_lower_layers(self):
        violations = []
        for package, allowed in ALLOWED.items():
            for path in sorted((ROOT / package).rglob("*.py")):
                for target in imported_packages(path):
                    if target in ALLOWED and target != package and target not in allowed:
                        violations.append(f"{path.relative_to(ROOT)} imports {target}")
        self.assertEqual(violations, [])


if __name__ == "__main__":
    unittest.main()
