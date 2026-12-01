"""Run a DSSAT experiment as DSSAT received it, and compare if asked.

The other half of the round trip. ``agriscale run`` runs what ModFileGen
generates; this runs the original X file, so that the two can be compared
on their outputs -- which is the only comparison that means anything,
since a regenerated file is not meant to be byte-identical.

    uv run python tools/run_original.py C:\\DSSAT48\\Maize\\BRPI0202.MZX

    uv run python tools/run_original.py C:\\DSSAT48\\Maize\\BRPI0202.MZX ^
        --compare runs\\importe

Everything DSSAT needs is copied into the output directory first: it
resolves the soil and the weather from its working directory, so a run
that referenced them in place would depend on a path and on DSSAT's own
configuration file.
"""

import argparse
import re
import sys
from pathlib import Path

from modfilegen.Converter.DssatConverter import dssatrunner
from modfilegen.Importer import roundtrip
from modfilegen.Importer.DssatImporter import xfile


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("x_file", help="the experiment to run, a .??X file")
    parser.add_argument(
        "--out", help="where to run it (default: runs/original/<code>)"
    )
    parser.add_argument(
        "--soil", help="the .SOL directory (default: ../Soil of the X file)"
    )
    parser.add_argument(
        "--weather",
        help="the .WTH directory (default: ../Weather of the X file)",
    )
    parser.add_argument(
        "--cultivars",
        default="src/modfilegen/data_fixtures/cultivars/dssat",
        help="the genotype files (.CUL, .ECO, .SPE)",
    )
    parser.add_argument("--version", default="v48", help="v47 or v48")
    parser.add_argument(
        "--compare",
        help="the --out of an agriscale run, to compare this against",
    )
    return parser.parse_args(argv)


def regenerated_runs(directory, experiment):
    """The runs of an ``agriscale run`` output that belong to ``experiment``.

    One X file per simulation, so each ``Summary.OUT`` holds treatment 1;
    the treatment it stands for is in the directory name, which the
    import built as ``..._T<n>_<option>``.

    The filter on the experiment code matters: a database usually holds
    other simulations too, and a run directory with one extra would be
    reported as "8 became 9" -- a shape difference that stops the
    comparison and tells nobody anything.
    """
    found = []
    for path in sorted(Path(directory).glob("temp/*/Summary.OUT")):
        if experiment.upper() not in path.parent.name.upper():
            continue
        treatment = re.search(r"_T(\d+)_", path.parent.name)
        for run in roundtrip.read_summary(path):
            if treatment:
                run["TRNO"] = treatment.group(1)
            found.append(run)
    return sorted(found, key=lambda run: int(run.get("TRNO") or 0))


def main(argv=None):
    options = arguments(argv)
    x_file = Path(options.x_file)
    if not x_file.is_file():
        print(f"no such X file: {x_file}")
        return 2

    experiment = xfile.read_x_file(x_file)
    into = Path(options.out or Path("runs") / "original" / experiment.code)
    soil = Path(options.soil or x_file.resolve().parent.parent / "Soil")
    weather = Path(
        options.weather or x_file.resolve().parent.parent / "Weather"
    )

    roundtrip.prepare_original(
        x_file, soil, weather, options.cultivars, into,
        soil_codes=sorted({
            field.get("ID_SOIL") for field in experiment.fields_.values()
            if field.get("ID_SOIL")
        }),
        stations=sorted({
            field.get("WSTA") for field in experiment.fields_.values()
            if field.get("WSTA")
        }),
        crops=sorted({
            cultivar.get("CR") or experiment.crop
            for cultivar in experiment.cultivars.values()
        } or {experiment.crop}),
    )
    treatments = [
        treatment.get("N", treatment.number)
        for treatment in experiment.treatments
    ]
    roundtrip.write_batch(into, x_file.name, treatments, options.version)

    print(f"{experiment.code}: {len(treatments)} treatment(s) in {into}")
    result = dssatrunner.run_batch(
        str(into), str(into), dt=0, dssat_version=options.version,
    )
    summary = into / "Summary.OUT"
    if result.returncode != 0 or not summary.is_file():
        print(f"DSSAT stopped with {result.returncode}; see {into/'ERROR.OUT'}")
        return 1

    original = roundtrip.read_summary(summary)
    print(f"  {len(original)} run(s) in {summary}")
    for run in original:
        print(f"    treatment {run.get('TRNO'):>3}"
              f"  yield {run.get('HWAM'):>7}"
              f"  maturity {run.get('MDAT')}")

    if not options.compare:
        print("\nPass --compare <the --out of an agriscale run> to compare.")
        return 0

    regenerated = regenerated_runs(options.compare, experiment.code)
    if not regenerated:
        print(f"no simulation of {experiment.code} under"
              f" {options.compare}/temp; import it and run it first")
        return 1
    differences = roundtrip.compare(original, regenerated)
    print()
    print(roundtrip.verdict(differences))
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main())
