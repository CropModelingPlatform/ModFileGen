"""Every parallel worker takes its configuration as one explicit object.

A worker is a separate process. ``GlobalVariables`` does not cross into
it, so a worker that reads a setting there gets the module default, never
what the caller asked for -- and nothing fails, which is how the STICS
v11 routed path spent four months running every simulation with
``albedoStrategy = "measured"``.

The earlier test of this named a single mechanism (``options[1]``) in a
single file, and gave a green verdict on STICS v11 by reading a
dispatcher that had had no caller since July. So this one starts from the
call sites: it walks every ``delayed(...)`` in every converter, follows
the chain of worker functions underneath, and checks each one. A worker
added tomorrow is covered without touching this file; a worker that
starts reading ``GlobalVariables`` is caught wherever it lives.
"""
import ast
import inspect
import pathlib
import re

import pytest

CONVERTERS = pathlib.Path(__file__).resolve().parents[1] / "src" / "modfilegen" / "Converter"

#: Functions reached from a worker that are themselves part of the worker:
#: they build or run a simulation and so need the run's configuration.
WORKER_PREFIXES = ("process_", "create_context")


def _module_name(path):
    parts = path.relative_to(CONVERTERS.parents[1]).with_suffix("").parts
    return ".".join(parts)


def _delayed_targets():
    """(module, function name) for every ``delayed(...)`` in a converter."""
    targets = []
    for path in sorted(CONVERTERS.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "delayed"
                    and node.args):
                continue
            target = node.args[0]
            if isinstance(target, ast.Name):
                targets.append((_module_name(path), target.id))
            elif isinstance(target, ast.Attribute):
                targets.append((_module_name(path), target.attr))
    return targets


def _resolve(module_name, function_name):
    """The function object, whichever converter module defines it."""
    import importlib

    module = importlib.import_module(module_name)
    function = getattr(module, function_name, None)
    if function is not None:
        return function
    for path in sorted(CONVERTERS.rglob("*.py")):
        candidate = getattr(importlib.import_module(_module_name(path)),
                            function_name, None)
        if candidate is not None:
            return candidate
    raise AssertionError(f"{function_name} is not defined anywhere")


def _called_workers(function):
    """Worker functions this one calls, resolved to objects."""
    source = inspect.getsource(function)
    tree = ast.parse(re.sub(r"^\s+", "", source.split("\n")[0]) and
                     inspect.cleandoc("\n" + source))
    names = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        callee = node.func
        name = callee.id if isinstance(callee, ast.Name) else (
            callee.attr if isinstance(callee, ast.Attribute) else None)
        if name and name.startswith(WORKER_PREFIXES) and name != function.__name__:
            names.add(name)
    return [_resolve(function.__module__, name) for name in sorted(names)]


def _worker_chain():
    """Every function a worker runs, reached from the ``delayed`` calls."""
    seen = {}
    pending = [_resolve(module, name) for module, name in _delayed_targets()]
    while pending:
        function = pending.pop()
        key = (function.__module__, function.__qualname__)
        if key in seen:
            continue
        seen[key] = function
        pending.extend(_called_workers(function))
    return seen


CHAIN = _worker_chain()


def _code_lines(function):
    """The function's source without its comments or its docstring."""
    source = inspect.getsource(function)
    body = ast.parse(inspect.cleandoc("\n" + source)).body[0]
    if (body.body and isinstance(body.body[0], ast.Expr)
            and isinstance(body.body[0].value, ast.Constant)):
        body.body = body.body[1:]
    return ast.unparse(body)


def test_the_call_sites_reach_every_worker():
    """The walk itself is worth checking: an empty chain would pass silently."""
    names = {qualname for _, qualname in CHAIN}
    assert {"process_chunk", "process_routed_chunk", "process_simulation",
            "process_simulation_batch", "process_successive_group",
            "create_context"} <= names
    # Each engine's own worker, found through its own dispatcher.
    modules = {module for module, _ in CHAIN}
    for engine in ("ApsimConverter", "CelsiusConverter", "DssatConverter",
                   "SticsConverter", "SticsV11Converter"):
        assert any(engine in module for module in modules), engine


@pytest.mark.parametrize("key", sorted(CHAIN), ids=lambda key: key[1])
def test_the_worker_is_given_its_configuration(key):
    function = CHAIN[key]
    parameters = inspect.signature(function).parameters
    assert "options" in parameters, (
        f"{key[1]} takes no `options`: a worker is handed the run's"
        " configuration, it does not look it up"
    )
    assert not any(
        parameter.kind is inspect.Parameter.VAR_POSITIONAL
        for parameter in parameters.values()
    ), (
        f"{key[1]} takes *args: a missing argument then becomes a default"
        " three layers down instead of a TypeError here"
    )
    assert parameters["options"].default is inspect.Parameter.empty, (
        f"{key[1]} defaults its `options`, which puts a fourth copy of the"
        " defaults in play"
    )


@pytest.mark.parametrize("key", sorted(CHAIN), ids=lambda key: key[1])
def test_the_worker_does_not_read_global_variables(key):
    assert "GlobalVariables" not in _code_lines(CHAIN[key]), (
        f"{key[1]} reads GlobalVariables, which in a loky worker is the"
        " module default and not what the caller configured"
    )


def test_the_test_factory_covers_every_field(run_options):
    """The fixture must stay in step with the dataclass.

    ``RunOptions`` has no field default on purpose. The factory supplies
    one for each, so a field added without touching the factory would make
    every test using it fail with a ``TypeError``; this names the cause.
    """
    from dataclasses import fields

    from modfilegen.run_options import RunOptions

    built = run_options()
    for field in fields(RunOptions):
        assert hasattr(built, field.name), field.name
