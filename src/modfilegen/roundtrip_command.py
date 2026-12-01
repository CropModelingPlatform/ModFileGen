"""``agriscale roundtrip``: the whole loop, in one command.

The five stages of ``docs/dssat_import_architecture.md`` section 2, end to
end, on one experiment::

    original X file --run--> outputs A
           |                    |
        import                  +-- compare at 1e-4
           v                    |
      MasterInput --export--> --run--> outputs B

**The verdict is on the outputs, never on the input files.** A regenerated
X file is not meant to be byte-identical: the treatment vectors flatten
into one simulation each, the sections come in another order, and ``-99``
and a blank are the same value. Yield, biomass, dates and water balance
are what must agree.

Exit status: ``0`` when every output variable agrees, ``1`` when one does
not or a step failed, ``2`` when the options were wrong. So it can be run
over a corpus and the failures counted.
"""

from __future__ import annotations

import re
import shutil
import sqlite3
from argparse import ArgumentParser
from pathlib import Path
from typing import List, Optional, Sequence

from modfilegen import import_command, run_command
from modfilegen.Converter.DssatConverter import dssatrunner
from modfilegen.Importer import repository, roundtrip
from modfilegen.Importer.DssatImporter import xfile

__all__ = ["add_arguments", "perform"]


def add_arguments(parser):
    parser.add_argument(
        "x_file", help="the experiment to round-trip, a .??X file"
    )
    parser.add_argument(
        "--master-input", required=True,
        help="the MasterInput to import into; a copy is made, so the"
             " original is left alone",
    )
    parser.add_argument(
        "--models-dictionary", required=True, help="the ModelsDictionary"
    )
    parser.add_argument(
        "--cultivars", required=True,
        help="the genotype files, used by both runs",
    )
    parser.add_argument(
        "--out", default="runs/roundtrip",
        help="where the two runs and the copy go (default: runs/roundtrip)",
    )
    parser.add_argument("--soil", help="the .SOL directory")
    parser.add_argument("--weather", help="the .WTH directory")
    parser.add_argument("--version", default="v48", help="v47 or v48")
    parser.add_argument(
        "--executable", help="the DSSAT to run, overriding the search"
    )
    parser.add_argument(
        "--ledger", help="write the import's provenance here, as JSONL"
    )
    parser.add_argument(
        "--max-differences", type=int, default=20,
        help="how many differences to print (default: 20)",
    )
    return parser


def _codes(experiment) -> Sequence[str]:
    return sorted({
        field.get("ID_SOIL") for field in experiment.fields_.values()
        if field.get("ID_SOIL")
    })


def _stations(experiment) -> Sequence[str]:
    return sorted({
        field.get("WSTA") for field in experiment.fields_.values()
        if field.get("WSTA")
    })


def _crops(experiment) -> Sequence[str]:
    return sorted({
        cultivar.get("CR") or experiment.crop
        for cultivar in experiment.cultivars.values()
    } or {experiment.crop})


def run_original(experiment, x_file, options, into, stream) -> Optional[Path]:
    """Stage 1 and the first run: the experiment as DSSAT received it."""
    roundtrip.prepare_original(
        x_file,
        options.soil or x_file.resolve().parent.parent / "Soil",
        options.weather or x_file.resolve().parent.parent / "Weather",
        options.cultivars, into,
        soil_codes=_codes(experiment), stations=_stations(experiment),
        crops=_crops(experiment),
    )
    treatments = [
        treatment.get("N", treatment.number)
        for treatment in experiment.treatments
    ]
    roundtrip.write_batch(into, x_file.name, treatments, options.version)
    result = dssatrunner.run_batch(
        str(into), str(into), dt=0, dssat_version=options.version,
        executable=options.executable,
    )
    summary = into / "Summary.OUT"
    if result.returncode != 0 or not summary.is_file():
        print(f"  the original run stopped with {result.returncode};"
              f" see {into / 'ERROR.OUT'}", file=stream)
        return None
    return summary


def regenerated_runs(directory, code: str) -> List[dict]:
    """The runs of the regenerated side that belong to this experiment.

    One X file per simulation, so each ``Summary.OUT`` holds treatment 1;
    the treatment it stands for is in the directory name. Filtered by the
    experiment's code, because the database holds other simulations and
    one extra would be reported as a shape difference that stops the
    comparison and tells nobody anything.
    """
    found = []
    for path in sorted(Path(directory).glob("temp/*/Summary.OUT")):
        if code.upper() not in path.parent.name.upper():
            continue
        treatment = re.search(r"_T(\d+)_", path.parent.name)
        for run in roundtrip.read_summary(path):
            if treatment:
                run["TRNO"] = treatment.group(1)
            found.append(run)
    return sorted(found, key=lambda run: int(run.get("TRNO") or 0))


def perform(arguments, stream) -> int:
    x_file = Path(arguments.x_file)
    if not x_file.is_file():
        print(f"no such X file: {x_file}", file=stream)
        return 2
    source = Path(arguments.master_input)
    if not source.is_file():
        print(f"the MasterInput database does not exist: {source}",
              file=stream)
        return 2

    out = Path(arguments.out)
    out.mkdir(parents=True, exist_ok=True)
    experiment = xfile.read_x_file(x_file)
    print(f"{experiment.code}  {experiment.title or ''}", file=stream)

    print("1/4  running the original", file=stream)
    original_summary = run_original(
        experiment, x_file, arguments, out / "original", stream,
    )
    if original_summary is None:
        return 1
    original = roundtrip.read_summary(original_summary)
    print(f"     {len(original)} run(s)", file=stream)

    # A copy, so a round trip never changes the database it was given --
    # and so it can be run twice without --replace.
    print("2/4  importing", file=stream)
    database = out / f"{experiment.code}.db"
    shutil.copy(source, database)
    master = sqlite3.connect(str(database))
    dictionary = sqlite3.connect(str(arguments.models_dictionary))
    try:
        change, _, weather, _ = import_command.import_experiment(
            x_file, master, dictionary,
            arguments.soil or x_file.resolve().parent.parent / "Soil",
            arguments.weather or x_file.resolve().parent.parent / "Weather",
            replace=True,
        )
    except (repository.Conflict, KeyError, ValueError) as refusal:
        print(f"     not imported: {refusal}", file=stream)
        return 1
    finally:
        dictionary.close()
        master.close()
    print(f"     {len(change.rows)} rows, {len(change.overrides)} overrides",
          file=stream)
    if arguments.ledger:
        Path(arguments.ledger).write_text(
            change.ledger.to_jsonl(), encoding="utf-8",
        )

    print("3/4  exporting and running again", file=stream)
    # The options are parsed by ``agriscale run``'s own parser rather
    # than assembled by hand, so every default is the one the command
    # documents -- and an option added there needs nothing here. Built by
    # hand, --threads and --parts came through as None and the run died
    # multiplying them.
    options = ["--model", "dssat", "--mode", "standard",
               "--version", arguments.version,
               "--master-input", str(database),
               "--models-dictionary", str(arguments.models_dictionary),
               "--cultivars", str(arguments.cultivars),
               "--out", str(out / "regenerated")]
    if arguments.executable:
        options += ["--executable", str(arguments.executable)]
    status = run_command.perform(
        run_command.add_arguments(ArgumentParser()).parse_args(options),
        stream,
    )
    regenerated = regenerated_runs(out / "regenerated", experiment.code)
    if not regenerated:
        print(f"     nothing of {experiment.code} ran"
              f" (agriscale run returned {status})", file=stream)
        return 1
    print(f"     {len(regenerated)} run(s)", file=stream)

    print("4/4  comparing", file=stream)
    differences = roundtrip.compare(original, regenerated)
    if not differences:
        print("     the round trip is faithful: every output variable agrees",
              file=stream)
        return 0
    print(f"     {len(differences)} output variable(s) did not survive",
          file=stream)
    for difference in differences[:arguments.max_differences]:
        print(f"       {difference}", file=stream)
    if len(differences) > arguments.max_differences:
        print(f"       ... and {len(differences) - arguments.max_differences}"
              " more; raise --max-differences to see them", file=stream)
    return 1
