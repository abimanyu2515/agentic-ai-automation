"""Safety rules for Selenium Python scripts (spec 0029).

The script is parsed with `ast` and never imported or run. Only an allow-list
of modules may be imported, and anything that reaches the file system,
processes, the network, or the interpreter's own machinery is refused. The
platform's harness supplies the browser, so a script never builds a driver.
"""

from __future__ import annotations

import ast

from backend.services.script_safety import ScriptSafetyResult, ScriptViolation

# Modules a script may import whole, or import names from.
_MODULES = {
    "os", "re", "time", "json", "datetime", "random", "string", "math", "typing", "pytest",
    "selenium.webdriver.common.by",
    "selenium.webdriver.common.keys",
    "selenium.webdriver.common.action_chains",
    "selenium.webdriver.support.ui",
    "selenium.webdriver.support.select",
    "selenium.webdriver.support.expected_conditions",
    "selenium.webdriver.support.wait",
    "selenium.common.exceptions",
}
# Packages a script may import allowed submodules from (`from selenium.webdriver.support import ui`).
_PACKAGES = {"selenium", "selenium.webdriver", "selenium.webdriver.support", "selenium.webdriver.common", "selenium.common"}
# Names a package may give that are not modules of their own.
_PACKAGE_NAMES = {
    "selenium": {"webdriver"},
    "selenium.webdriver": {"Keys", "ActionChains"},
}
# Per module, the only names that may be imported from it or read off it. None means any.
_MODULE_NAMES: dict[str, set[str] | None] = {
    "os": {"environ", "getenv"},
    "pytest": {"fixture", "mark", "raises", "skip", "fail", "approx", "param", "xfail", "warns"},
}

_BLOCKED_BUILTINS = {
    "exec", "eval", "compile", "open", "__import__", "getattr", "setattr", "delattr",
    "globals", "locals", "vars", "input", "breakpoint", "help", "exit", "quit", "memoryview",
    "__builtins__", "__loader__", "__spec__",
}
# Attributes refused on any object: building or configuring a browser, files, and debugging protocols.
_BLOCKED_ATTRIBUTES = {
    "Chrome", "ChromeOptions", "ChromeService", "ChromiumEdge", "Edge", "EdgeOptions", "Firefox",
    "FirefoxOptions", "FirefoxProfile", "Ie", "Safari", "Remote", "WebKitGTK", "WPEWebKit",
    "Service", "DesiredCapabilities", "Proxy",
    "executable_path", "binary_location", "service", "command_executor", "service_log_path",
    "add_extension", "add_encoded_extension", "save_screenshot", "get_screenshot_as_file",
    "execute_cdp_cmd", "execute_cdp", "download_file", "get_downloadable_files",
    "delete_downloadable_files", "file_detector", "start_devtools", "bidi_connection",
}
_BLOCKED_KEYWORDS = {"executable_path", "service", "command_executor", "binary_location", "service_log_path"}
# Dunder attributes that are harmless and common in ordinary classes.
_ALLOWED_DUNDERS = {"__init__", "__name__", "__doc__"}


def _is_dunder(name: str) -> bool:
    return len(name) > 4 and name.startswith("__") and name.endswith("__")


class _Checker(ast.NodeVisitor):
    def __init__(self) -> None:
        self.violations: list[ScriptViolation] = []
        # Local name -> module it stands for, for modules whose names are limited.
        self.aliases: dict[str, str] = {}
        # Name nodes read as `alias.attr`, which the attribute check covers.
        self.attribute_bases: set[int] = set()

    def refuse(self, node: ast.AST, rule: str, message: str) -> None:
        self.violations.append(ScriptViolation(
            line=getattr(node, "lineno", 0), column=getattr(node, "col_offset", 0) + 1, rule=rule, message=message,
        ))

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.name not in _MODULES:
                self.refuse(node, "import", f"import of '{alias.name}' is not allowed")
                continue
            local = alias.asname or alias.name.split(".")[0]
            if alias.name in _MODULE_NAMES:
                self.aliases[local] = alias.name
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        if node.level:
            self.refuse(node, "import", "relative imports are not allowed")
            return
        for alias in node.names:
            if alias.name == "*":
                self.refuse(node, "import", f"'from {module} import *' is not allowed")
            elif module in _MODULES:
                allowed = _MODULE_NAMES.get(module)
                if allowed is not None and alias.name not in allowed:
                    self.refuse(node, "import", f"'{alias.name}' from '{module}' is not allowed")
            elif module in _PACKAGES:
                if f"{module}.{alias.name}" not in _MODULES and alias.name not in _PACKAGE_NAMES.get(module, set()):
                    self.refuse(node, "import", f"'{alias.name}' from '{module}' is not allowed")
            else:
                self.refuse(node, "import", f"import from '{module}' is not allowed")
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if _is_dunder(node.attr) and node.attr not in _ALLOWED_DUNDERS:
            self.refuse(node, "dunder", f"access to '{node.attr}' is not allowed")
        if node.attr in _BLOCKED_ATTRIBUTES:
            self.refuse(node, "driver", f"'{node.attr}' is not allowed; the platform supplies the browser")
        if isinstance(node.value, ast.Name) and node.value.id in self.aliases:
            self.attribute_bases.add(id(node.value))
            module = self.aliases[node.value.id]
            allowed = _MODULE_NAMES[module]
            if allowed is not None and node.attr not in allowed:
                self.refuse(node, "module", f"'{module}.{node.attr}' is not allowed")
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id in _BLOCKED_BUILTINS:
            self.refuse(node, "builtin", f"'{node.id}' is not allowed")
        elif _is_dunder(node.id) and node.id not in _ALLOWED_DUNDERS:
            self.refuse(node, "dunder", f"'{node.id}' is not allowed")
        elif node.id in self.aliases and id(node) not in self.attribute_bases and isinstance(node.ctx, ast.Load):
            # `x = os` would let a later `x.system` past the module check.
            self.refuse(node, "module", f"'{node.id}' may only be used as '{node.id}.<name>'")

    def visit_keyword(self, node: ast.keyword) -> None:
        if node.arg in _BLOCKED_KEYWORDS:
            self.refuse(node.value, "driver", f"the '{node.arg}' argument is not allowed")
        self.generic_visit(node)


def check(script: str) -> ScriptSafetyResult:
    try:
        tree = ast.parse(script)
    except SyntaxError as exc:
        violation = ScriptViolation(
            line=exc.lineno or 0, column=exc.offset or 0, rule="syntax", message=f"the script does not parse: {exc.msg}",
        )
        return ScriptSafetyResult(safe=False, violations=[violation], guarded=script)
    checker = _Checker()
    # Aliases first, so a module used above its import (inside a function) is still limited.
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in _MODULE_NAMES:
                    checker.aliases[alias.asname or alias.name.split(".")[0]] = alias.name
    checker.visit(tree)
    violations = sorted(checker.violations, key=lambda v: (v.line, v.column))
    return ScriptSafetyResult(safe=not violations, violations=violations, guarded=script)
