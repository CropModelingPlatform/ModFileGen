"""``agriscale import``: a DSSAT experiment into a ``MasterInput``.

The five stages of ``docs/dssat_import_architecture.md`` section 2, in
order and nothing else: parse the X file and the soil and weather it names,
map it to a change set, write that in one transaction, and report the
ledger and the coverage.

What it prints is the point as much as what it writes. An import that said
only "done" would leave the person with a database and no way to ask where
a number came from, which is the state this whole design exists to leave
behind.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

from modfilegen.Importer import repository
from modfilegen.Importer.DssatImporter import (
    applicability,
    mapping,
    solfile,
    wthfile,
    xfile,
)
from modfilegen.Importer.DssatImporter.defaults import DefaultOracle
from modfilegen.Importer.provenance import Coverage
from modfilegen.parameter_resolver import ParameterResolver

__all__ = ["add_arguments", "perform", "import_experiment"]


def add_arguments(parser):
    parser.add_argument(
        "x_file", help="the DSSAT X file to import, for example BRPI0202.MZX"
    )
    parser.add_argument(
        "--master-input", required=True, help="the MasterInput database"
    )
    parser.add_argument(
        "--models-dictionary", required=True, help="the ModelsDictionary"
    )
    parser.add_argument(
        "--soil",
        help="the directory of .SOL files (default: ../Soil of the X file)",
    )
    parser.add_argument(
        "--weather",
        help="the directory of .WTH files (default: ../Weather of the X file)",
    )
    parser.add_argument(
        "--replace", action="store_true",
        help="compatibility option; imports now always replace experiment data",
    )
    parser.add_argument(
        "--ledger", help="write the provenance of every value here, as JSONL"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="read and map, report, and write nothing",
    )
    return parser


def _companion(given: Optional[str], x_file: Path, name: str) -> Path:
    """Where the soil or weather files are.

    ``dssat-csm-data`` puts them in ``Soil/`` and ``Weather/`` beside the
    crop directories, which is the layout DSSAT itself installs, so that
    is the default and ``--soil``/``--weather`` are for anything else.
    """
    if given:
        return Path(given)
    return x_file.resolve().parent.parent / name


def import_experiment(
    x_file,
    master_input: sqlite3.Connection,
    models_dictionary: sqlite3.Connection,
    soil_directory,
    weather_directory,
    replace: bool = False,
    write: bool = True,
):
    """Read, map and write one experiment. Returns the change set.

    Existing experiment data and outputs are replaced atomically. Parsing
    or mapping failures and dry runs leave the destination unchanged.

    The soils and stations are read by **key**, not by path: ``*FIELDS``
    names a profile and a station, and both are looked up across the files
    of their directory, because both are shared between experiments.
    """
    experiment = xfile.read_x_file(x_file)
    # Stage 2, before anything is read from the soil or the weather and
    # long before anything is written: what MasterInput cannot hold is
    # refused by name, not discovered halfway through the mapping.
    applicability.check(experiment)

    soils: Dict[str, object] = {}
    weather: Dict[str, object] = {}
    for field in experiment.fields_.values():
        code = field.get("ID_SOIL")
        if code and code not in soils:
            soils[code] = solfile.find_profile(code, soil_directory)
        station = field.get("WSTA")
        if station and wthfile.station_key(station) not in weather:
            weather[wthfile.station_key(station)] = wthfile.read_station(
                station, weather_directory,
            )

    oracle = DefaultOracle(ParameterResolver(models_dictionary, master_input))
    change = mapping.map_experiment(experiment, oracle, soils, weather)

    for row in change.rows_of("GeneralInformation"):
        row.values["imported_at"] = datetime.now(timezone.utc).isoformat(
            timespec="seconds",
        )
    written = (
        repository.write(change, master_input, replace, clear_existing=True)
        if write else {}
    )
    return change, experiment, weather, written


def _report(change, experiment, weather, written, stream) -> None:
    states = {state: 0 for state in Coverage}
    for entry in change.ledger.coverage:
        states[entry.state] += 1
    rows: Dict[str, int] = dict(written)
    if not rows:
        for row in change.all_rows():
            rows[row.table] = rows.get(row.table, 0) + 1

    print(f"{experiment.code}  {experiment.title or ''}", file=stream)
    print(f"  from {experiment.source_file}", file=stream)
    if written:
        print("  replaced previous experiment data and outputs", file=stream)
    if experiment.declared_code_disagrees:
        print(
            f"  note: the file declares {experiment.declared_code}, which is"
            " another experiment's code; the file name decides",
            file=stream,
        )
    print(f"  {len(experiment.treatments)} treatments,"
          f" {len(change.rows)} rows, {len(change.overrides)} overrides",
          file=stream)
    for table, count in sorted(rows.items(), key=lambda pair: -pair[1]):
        print(f"    {count:6}  {table}", file=stream)
    print("  coverage: " + ", ".join(
        f"{states[state]} {state.value}" for state in Coverage
    ), file=stream)
    derived = change.ledger.derived_values()
    if derived:
        print(f"  {len(derived)} value(s) derived rather than measured:",
              file=stream)
        for entry in derived[:5]:
            print(f"    {entry.rule} ({entry.inverts})", file=stream)
    problems = [
        problem for series in weather.values() for problem in series.problems
    ]
    if problems:
        print(f"  {len(problems)} weather cell(s) no reader could parse,"
              " kept as empty:", file=stream)
        for problem in problems[:3]:
            print(f"    {problem}", file=stream)


def perform(arguments, stream) -> int:
    x_file = Path(arguments.x_file)
    if not x_file.is_file():
        print(f"no such X file: {x_file}", file=stream)
        return 2
    master = Path(arguments.master_input)
    if not master.is_file():
        print(f"the MasterInput database does not exist: {master}",
              file=stream)
        return 2

    master_input = sqlite3.connect(str(master))
    models_dictionary = sqlite3.connect(str(arguments.models_dictionary))
    try:
        change, experiment, weather, written = import_experiment(
            x_file, master_input, models_dictionary,
            _companion(arguments.soil, x_file, "Soil"),
            _companion(arguments.weather, x_file, "Weather"),
            replace=arguments.replace,
            write=not arguments.dry_run,
        )
    except repository.Conflict as conflict:
        print(f"nothing was written: {conflict}", file=stream)
        return 1
    except applicability.NotImportable as refusal:
        # An outcome, not a failure: the experiment is outside what the
        # database can hold, and the message says which construction.
        print(f"declined: {refusal}", file=stream)
        return 1
    except (KeyError, ValueError) as refusal:
        print(f"{x_file.name} was not imported: {refusal}", file=stream)
        return 1
    finally:
        models_dictionary.close()
        master_input.close()

    _report(change, experiment, weather, written, stream)
    if arguments.dry_run:
        print("  dry run: nothing was written", file=stream)
    if arguments.ledger:
        Path(arguments.ledger).write_text(
            change.ledger.to_jsonl(), encoding="utf-8",
        )
        print(f"  provenance written to {arguments.ledger}", file=stream)
    return 0
