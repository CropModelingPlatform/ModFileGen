"""A configuration file holding every ``agriscale run`` option.

``agriscale run --config modelconfig.yaml`` reads the options from a file
instead of from seventeen flags, which is what a shared, citable run
looks like: the file travels with its data and says how the outputs were
produced, where a command line lives in one person's shell history.

**The template is generated from the parser, never written by hand.**
Each option's help text becomes its comment, its default becomes its
value, and whether it is required decides which section it lands in. A
hand-written template drifts the first time an option is added -- which
is exactly what the repository's own documentation test caught when
seven options went undocumented -- and a configuration file that lies
about its options is worse than none.

Three rules, each one guarding against a silent loss:

* **The file feeds the parser's defaults, not ``GlobalVariables``.** A
  command-line flag therefore overrides the file, by argparse's own
  rule, and ``settings()`` stays the single place a configuration
  becomes a run. Writing ``GlobalVariables`` here would recreate the
  defect this branch just fixed, where an option took effect at one
  thread and not above it.
* **An unknown key stops the run, named.** ``albedo_stategy`` quietly
  ignored is an afternoon lost to a run that did not do what its file
  said.
* **A relative path resolves against the file**, not the working
  directory, so a folder shared with its data works from anywhere.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple
import argparse

import yaml

__all__ = [
    "ConfigProblem",
    "PATH_OPTIONS",
    "load",
    "template",
    "packaged_template",
    "PACKAGED",
]


#: The configuration the package ships, which ``--write-config`` hands
#: over. Generated and committed rather than built on demand, so that it
#: can be read in the repository and shipped in the wheel; a test asserts
#: it still matches what the parser produces.
PACKAGED = Path(__file__).resolve().parent / "data_fixtures" / "modelconfig.yaml"


def packaged_template() -> str:
    """The shipped configuration, or a freshly generated one without it."""
    if PACKAGED.is_file():
        return PACKAGED.read_text(encoding="utf-8")
    import argparse as _argparse

    from modfilegen import run_command

    parser = _argparse.ArgumentParser(prog="agriscale run")
    run_command.add_arguments(parser)
    return template(parser)


class ConfigProblem(ValueError):
    """The configuration file cannot be used, and the message says why."""


#: The options whose value is a path, and which therefore resolve against
#: the file rather than the working directory.
PATH_OPTIONS = frozenset({
    "master-input", "models-dictionary", "out", "cultivars", "celsius-db",
    "executable", "temp", "manifest", "output-variables",
    "output-selections", "profile-variables",
})


class _UniqueKeyLoader(yaml.SafeLoader):
    """A loader that refuses a duplicated key instead of keeping the last.

    The same choice ``output_configuration`` makes. A file that sets
    ``threads`` twice means its author believes one of the two, and
    guessing which is not ours to do.
    """


def _unique_mapping(loader, node, deep=False):
    mapping: Dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ConfigProblem(
                f"{loader.name}: {key!r} is set twice; one of the two is"
                " being ignored and the file does not say which"
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping,
)


#: Options that configure the configuration itself, and so have no place
#: inside it.
ABOUT_THE_FILE = ("--help", "--config", "--write-config")


def _options(parser: argparse.ArgumentParser):
    """``(key, action)`` for every long option the file can carry."""
    for action in parser._actions:
        for option in action.option_strings:
            if not option.startswith("--") or option in ABOUT_THE_FILE:
                continue
            yield ("selected_time_outputs" if action.dest == "selected_time_outputs"
                   else option[2:]), action
            break


def load(path, parser: argparse.ArgumentParser) -> Dict[str, Any]:
    """The options a configuration file sets, as argparse destinations.

    Returns a mapping suitable for ``parser.set_defaults``, so that a
    flag given on the command line still wins.
    """
    source = Path(path).expanduser()
    if not source.is_file():
        raise ConfigProblem(f"no such configuration file: {source}")
    try:
        with source.open(encoding="utf-8") as stream:
            loader = _UniqueKeyLoader(stream)
            loader.name = str(source)
            try:
                document = loader.get_single_data()
            finally:
                loader.dispose()
    except yaml.YAMLError as error:
        raise ConfigProblem(f"{source}: {error}") from None
    if document is None:
        return {}
    if not isinstance(document, Mapping):
        raise ConfigProblem(
            f"{source}: expected a mapping of options, found"
            f" {type(document).__name__}"
        )

    known = dict(_options(parser))
    unknown = sorted(set(document) - set(known))
    if unknown:
        raise ConfigProblem(
            f"{source}: {', '.join(repr(key) for key in unknown)} is not a"
            f" run option. The options are:"
            f" {', '.join(sorted(known))}"
        )

    values: Dict[str, Any] = {}
    for key, value in document.items():
        action = known[key]
        if value is None:
            # An option left blank in the template is an option not set,
            # which is what a template full of defaults needs in order to
            # stay a template.
            continue
        if key == 'selected_time_outputs':
            if isinstance(value, Mapping):
                values[action.dest] = dict(value)
            elif isinstance(value, str):
                candidate = Path(value).expanduser()
                values[action.dest] = str(candidate if candidate.is_absolute()
                                          else (source.parent / candidate).resolve())
            else:
                raise ConfigProblem(f'{source}: selected_time_outputs must be a mapping or YAML path')
            continue
        if isinstance(action, argparse._StoreTrueAction):
            if not isinstance(value, bool):
                raise ConfigProblem(
                    f"{source}: {key!r} is a switch, so it takes true or"
                    f" false, not {value!r}"
                )
            values[action.dest] = value
            continue
        if action.choices and str(value) not in [str(one) for one in action.choices]:
            raise ConfigProblem(
                f"{source}: {key!r} is {value!r}, and the choices are"
                f" {', '.join(str(one) for one in action.choices)}"
            )
        if key in PATH_OPTIONS:
            candidate = Path(str(value)).expanduser()
            # Relative to the file, so a folder shared with its data works
            # from anywhere. An absolute path is left alone.
            value = str(candidate if candidate.is_absolute()
                        else (source.parent / candidate).resolve())
        elif action.type is int or isinstance(action.default, int) and not isinstance(
            action.default, bool
        ):
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise ConfigProblem(
                    f"{source}: {key!r} is {value!r}, and it has to be a"
                    " whole number"
                ) from None
        values[action.dest] = value
    return values


def _comment(action) -> List[str]:
    """One option's help, wrapped into comment lines."""
    import textwrap

    text = (action.help or "").strip()
    if action.choices:
        text += f" [{', '.join(str(one) for one in action.choices)}]"
    return ["# " + line for line in textwrap.wrap(text, 72)] or ["#"]


def _value(action) -> str:
    """How an option's default is written in the template."""
    if isinstance(action, argparse._StoreTrueAction):
        return "false"
    default = action.default
    if default is None:
        return "null"
    if isinstance(default, bool):
        return "true" if default else "false"
    return str(default)


def template(parser: argparse.ArgumentParser) -> str:
    """Every option of ``parser``, with its default and its help.

    Generated so that it cannot drift: an option added to the parser
    appears here on the next call, in the right section, with its own
    help as its comment.
    """
    from modfilegen.run_command import NEEDED

    needed = {name.replace("_", "-") for name in NEEDED}
    required: List[Tuple[str, Any]] = []
    optional: List[Tuple[str, Any]] = []
    for key, action in _options(parser):
        # Not ``action.required``: these are not argparse-required, so
        # that this file can supply them. run_command.NEEDED is where
        # "a run does not start without it" actually lives.
        (required if key in needed else optional).append((key, action))

    lines = [
        "# agriscale run configuration.",
        "#",
        "# Every option of `agriscale run`, with the value it takes when",
        "# nothing says otherwise. Generated from the command itself, so it",
        "# is complete and cannot drift from the options that exist.",
        "#",
        "# A flag on the command line overrides what this file says:",
        "#   agriscale run --config this.yaml --threads 1",
        "#",
        "# A path is read relative to this file, so a folder shared with its",
        "# data works from wherever it is run. `null` means not set.",
        "",
        "# ---------------------------------------------------------------",
        "# Required. A run does not start without these.",
        "# ---------------------------------------------------------------",
    ]
    for key, action in required:
        lines.append("")
        lines.extend(_comment(action))
        lines.append(f"{key}: {_value(action)}")
    lines += [
        "",
        "# ---------------------------------------------------------------",
        "# Optional. Each one shown with its default, so that changing a",
        "# line is the whole of changing a run.",
        "# ---------------------------------------------------------------",
    ]
    for key, action in optional:
        lines.append("")
        lines.extend(_comment(action))
        lines.append(f"{key}: {_value(action)}")
    return "\n".join(lines) + "\n"
