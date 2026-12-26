"""The ``agriscale`` platform command line.

A notebook is a poor way to check an installation: it gives no exit code,
needs its paths edited by hand, and says nothing useful when a model engine
is missing. This gives one command per question instead.

``agriscale engines`` answers the first question a student on a locked-down
machine will ask -- "is my install found?" -- and tells apart the two ways
it can fail: ModFileGen cannot see the engine, or the engine itself is
incomplete.

``agriscale run`` then starts one model, with an exit status something can
act on.
"""

import argparse
import json
import multiprocessing
import sys

from modfilegen import frozen
from modfilegen import (
    convert_stics_cultivars_command,
    engines,
    fixtures,
    import_command,
    paths,
    roundtrip_command,
    run_command,
    selftest,
    stics_xml_command,
    stics_migrate_command,
)
from modfilegen.version import __version__

#: Printed beside an engine, so the line reads on its own.
STATUS_TEXT = {
    "ok": "ok",
    "missing": "not found",
    "incomplete": "incomplete",
    "not executable": "not executable",
}


def engines_report(stream=None, as_json=False):
    """Report where each model engine was found, and whether it can run.

    ``stream`` is resolved at call time: a default of ``sys.stdout`` would be
    bound at import and would keep writing to the original stream whatever
    the caller redirected.
    """
    stream = sys.stdout if stream is None else stream
    findings = [engines.inspect(name) for name in sorted(engines.ENGINES)]

    if as_json:
        json.dump(findings, stream, indent=2)
        stream.write("\n")
        return 0

    width = max(len(finding["label"]) for finding in findings)
    stream.write(f"{'Engine'.ljust(width)}  {'Status'.ljust(14)}  Found via\n")
    stream.write(f"{'-' * width}  {'-' * 14}  {'-' * 40}\n")
    for finding in findings:
        status = STATUS_TEXT.get(finding["status"], finding["status"])
        stream.write(
            f"{finding['label'].ljust(width)}  {status.ljust(14)}  "
            f"{finding['origin']}\n"
        )
        if finding["status"] != "missing":
            stream.write(f"{' ' * width}  {' ' * 14}  {finding['executable']}\n")

    problems = [finding for finding in findings if finding["status"] != "ok"]
    if not problems:
        stream.write("\nAll engines are in place.\n")
        return 0

    for finding in problems:
        status = STATUS_TEXT.get(finding["status"], finding["status"])
        stream.write(f"\n{finding['label']} -- {status}\n")
        if finding["status"] == "missing":
            # One line per shell, not one paragraph: eight engines of wrapped
            # prose is a wall, and the line to run has to be copyable.
            lines = engines.guidance(finding["engine"])
        elif finding["status"] == "incomplete":
            missing = ", ".join(finding["missing_companions"])
            lines = [
                f"found at {finding['executable']},",
                f"but {missing} is not beside it. Point at the executable",
                "inside the engine's own install directory rather than at a",
                "copy of the binary.",
            ]
        else:
            lines = [
                f"{finding['executable']} is not executable.",
                "chmod +x it, or point at the right file.",
            ]
        for line in lines:
            stream.write(f"  {line}\n")
    # Missing engines are a normal state: file generation needs none of them.
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="agriscale",
        description="Generate and run crop model input files.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command")

    engines_command = commands.add_parser(
        "engines",
        help="show where each model engine was found, and what is missing",
    )
    engines_command.add_argument(
        "--json", action="store_true", help="machine-readable output"
    )

    run_command.add_arguments(
        commands.add_parser("run", help="generate the input files and run a model")
    )

    import_command.add_arguments(
        commands.add_parser(
            "import",
            help="read a DSSAT experiment or a STICS workspace into a"
                 " MasterInput database",
        )
    )

    roundtrip_command.add_arguments(
        commands.add_parser(
            "roundtrip",
            help="run an experiment, import it, regenerate it, and compare",
        )
    )

    convert_stics_cultivars_command.add_arguments(
        commands.add_parser(
            "convert-stics-cultivars",
            help="convert STICS v9 plant/cultivar files using a v11 template",
        )
    )

    stics_xml_command.add_arguments(commands.add_parser(
        "stics-txt-to-xml", help="convert text USMs to an XML workspace using JavaSTICS v11",
    ))



    stics_migrate_command.add_arguments(commands.add_parser(
        "stics-migrate", help="migrate a STICS v10 XML workspace using v11 templates",
    ))

    demo = commands.add_parser(
        "fixture", help="build the packaged demo databases"
    )
    demo.add_argument(
        "--out", default="data", help="where to write them (default: data)"
    )

    check = commands.add_parser(
        "selftest", help="check this installation, no engine needed"
    )
    check.add_argument(
        "--out", help="keep the built fixture here instead of a temporary"
    )
    return parser


def main(argv=None):
    # Before the command line is parsed, because a frozen build is how a
    # parallel worker gets started: there is no interpreter to hand it, so
    # loky re-executes this program with an interpreter's arguments. All
    # three calls are no-ops in a normal install.
    #
    # `serve_if_worker` comes first and covers loky's workers and its
    # resource tracker, which no platform exempts. `freeze_support` is kept
    # after it for the stdlib's own convention: it parses `name=value`
    # pairs, so handing it loky's arguments is what raised `not enough
    # values to unpack` rather than running a worker.
    #
    # `install_worker_command_line` acts in the parent instead, and only on
    # Windows: loky's frozen branch there emits a command line nothing can
    # read back, so it is replaced by loky's own `-c` form. See
    # `modfilegen.frozen`.
    frozen.serve_if_worker()
    multiprocessing.freeze_support()
    frozen.install_worker_command_line()
    parser = build_parser()
    # A --config file becomes the run parser's defaults before the real
    # parse, so that a flag on the command line still wins.
    try:
        run_command.apply_configuration(
            parser._subparsers._group_actions[0].choices["run"], argv
        )
    except Exception as problem:      # ConfigProblem, and nothing else
        from modfilegen import run_config

        if not isinstance(problem, run_config.ConfigProblem):
            raise
        print(problem, file=sys.stderr)
        return 2
    arguments = parser.parse_args(argv)

    # Before anything is written: a path whose separators the shell
    # removed is still a usable path on Windows, so nothing downstream
    # objects and the output quietly lands somewhere else.
    damaged = paths.check_arguments(arguments)
    if damaged:
        for option, reason in damaged:
            print(f"--{option}: {reason}", file=sys.stderr)
        return 2

    if arguments.command == "engines":
        return engines_report(as_json=arguments.json)

    if arguments.command == "run":
        return run_command.perform(arguments, sys.stdout)

    if arguments.command == "import":
        return import_command.perform(arguments, sys.stdout)

    if arguments.command == "roundtrip":
        return roundtrip_command.perform(arguments, sys.stdout)

    if arguments.command == "convert-stics-cultivars":
        return convert_stics_cultivars_command.perform(arguments, sys.stdout)

    if arguments.command == "stics-txt-to-xml":
        return stics_xml_command.perform(arguments, sys.stdout)



    if arguments.command == "stics-migrate":
        return stics_migrate_command.perform(arguments, sys.stdout)

    if arguments.command == "fixture":
        fixtures.write_demo(arguments.out, sys.stdout)
        return 0

    if arguments.command == "selftest":
        return selftest.run(sys.stdout, arguments.out)

    parser.print_help()
    return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
