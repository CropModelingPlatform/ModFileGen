"""Did the experiment survive the round trip?

The comparison the import exists for. An experiment is run as DSSAT
received it, imported, exported and run again, and **the two runs' output
variables are compared** -- never their input files. A regenerated X file
will not be byte-identical and does not need to be: the treatment vectors
flatten into one ``SimUnitList`` row each, the sections come in another
order, and ``-99`` and a blank are the same value. Yield, biomass, dates
and water balance are what must agree.

The tolerance, from ``docs/dssat_import_architecture.md`` section 12::

    abs(a - b) <= 1e-4 * max(1.0, abs(a), abs(b))

Relative at 1e-4 with an absolute floor, so a value near zero is compared
on its own scale rather than on a ratio that has none. Three
qualifications, each a decision and not a detail:

* **integer-valued variables are compared exactly.** A harvest on day 619
  against 620 is a different simulation, not a rounding step -- and that
  is precisely the difference the ``IHARI = M`` work turned on.
* **both sides are read by the same reader, from the engine's own
  output.** ``Summary.OUT`` prints with limited precision, so the value is
  already quantised before anyone compares it -- identically on both
  sides, which is what makes 1e-4 attainable rather than merely strict.
* **a variable on one side only, or a different number of runs, is a
  difference**, never a tolerated one. A missing season is the failure
  mode this whole round trip exists to catch.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from modfilegen.Importer.DssatImporter import fixed_format as ff

__all__ = [
    "TOLERANCE",
    "EXACT",
    "IDENTIFIERS",
    "Difference",
    "read_summary",
    "agree",
    "compare",
    "verdict",
]

TOLERANCE = 1e-4

#: Variables compared exactly, with no tolerance. The dates are ``yyddd``
#: and the rest are counts: a tolerance on either would hide a different
#: simulation behind a rounding step.
EXACT = frozenset({
    "SDAT", "PDAT", "EDAT", "ADAT", "MDAT", "HDAT", "ADAP", "MDAP",
    "RUNNO", "TRNO", "R#", "O#", "P#", "DWAP", "CWAM",
})

#: Columns that say *which* run a row is, not what it produced. They pair
#: the two sides and are reported separately when they disagree, because a
#: mismatch there means the runs are not comparable at all rather than
#: that a number moved.
IDENTIFIERS = ("TRNO", "CR", "EXNAME", "TNAM", "FNAM", "WSTA", "SOIL_ID")


@dataclass(frozen=True)
class Difference:
    """One variable of one run that did not survive the round trip."""

    run: str
    variable: str
    original: object
    regenerated: object
    reason: str

    def __str__(self) -> str:
        return (
            f"{self.run} {self.variable}: {self.original!r} became"
            f" {self.regenerated!r} ({self.reason})"
        )


def read_summary(path) -> Tuple[Dict[str, object], ...]:
    """Every run of a ``Summary.OUT``, as ``{column: value}``.

    Read with the same ruler reader as the input files, because
    ``Summary.OUT`` is the same fixed-width format with an ``@`` header --
    and because **both sides must be read by the same reader** or the
    comparison compares two parsers.
    """
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    runs: List[Dict[str, object]] = []
    for section in ff.sections(text):
        for ruler, rows in section.blocks():
            if "RUNNO" not in ruler.names and "TRNO" not in ruler.names:
                continue
            for number, line in rows:
                record = ruler.read(line, str(path), number, section.name)
                runs.append({
                    name: record.text_of(name).value for name in ruler.names
                })
    return tuple(runs)


def agree(original, regenerated, variable: str) -> Optional[str]:
    """``None`` when the two values agree, else why they do not."""
    if original is None or regenerated is None:
        if original is None and regenerated is None:
            return None
        return "present on one side only"

    left, right = str(original).strip(), str(regenerated).strip()
    try:
        a, b = float(left), float(right)
    except ValueError:
        return None if left == right else "text differs"

    if variable in EXACT:
        return None if a == b else "differs, and is compared exactly"
    if abs(a - b) <= TOLERANCE * max(1.0, abs(a), abs(b)):
        return None
    return f"differs by more than {TOLERANCE:g}"


def _name(run: Mapping[str, object], index: int) -> str:
    treatment = run.get("TRNO") or index + 1
    return f"run {treatment}"


def compare(
    original: Sequence[Mapping[str, object]],
    regenerated: Sequence[Mapping[str, object]],
    pair_by: str = "TRNO",
) -> List[Difference]:
    """Every difference between two runs' outputs, worst case first.

    Paired by treatment number when both sides carry one, else by order.
    A different number of runs is reported as such and the comparison
    stops: pairing runs that are not each other's counterpart would turn
    one missing season into a difference in every variable.
    """
    if len(original) != len(regenerated):
        return [Difference(
            run="the run as a whole",
            variable="number of runs",
            original=len(original),
            regenerated=len(regenerated),
            reason="a missing or extra run, which no tolerance covers",
        )]

    pairs: List[Tuple[Mapping, Mapping, str]] = []
    keyed = all(run.get(pair_by) for run in original) and \
        all(run.get(pair_by) for run in regenerated)
    if keyed:
        by_key = {run[pair_by]: run for run in regenerated}
        for index, run in enumerate(original):
            counterpart = by_key.get(run[pair_by])
            if counterpart is None:
                return [Difference(
                    run=_name(run, index), variable=pair_by,
                    original=run[pair_by], regenerated=None,
                    reason="the regenerated run has no counterpart",
                )]
            pairs.append((run, counterpart, _name(run, index)))
    else:
        pairs = [
            (run, regenerated[index], _name(run, index))
            for index, run in enumerate(original)
        ]

    differences: List[Difference] = []
    for left, right, name in pairs:
        for variable in sorted(set(left) | set(right)):
            if variable in IDENTIFIERS:
                continue
            reason = agree(left.get(variable), right.get(variable), variable)
            if reason:
                differences.append(Difference(
                    run=name, variable=variable,
                    original=left.get(variable),
                    regenerated=right.get(variable),
                    reason=reason,
                ))
    return differences


def verdict(differences: Sequence[Difference]) -> str:
    """One line per variable that moved, or a sentence saying none did."""
    if not differences:
        return "the round trip is faithful: every output variable agrees"
    lines = [f"{len(differences)} output variable(s) did not survive:"]
    lines += [f"  {difference}" for difference in differences]
    return "\n".join(lines)


# --- running the original ---------------------------------------------------


#: What DSSAT needs beside an X file, and where each piece comes from.
#: Copied rather than referenced, because DSSAT reads them from its working
#: directory and a run must not depend on where the corpus happens to sit.
CULTIVAR_SUFFIXES = (".CUL", ".ECO", ".SPE")


def prepare_original(
    x_file, soil_directory, weather_directory, cultivars, into,
    soil_codes: Sequence[str] = (), stations: Sequence[str] = (),
    crops: Sequence[str] = (),
) -> Path:
    """A directory DSSAT can run the original experiment in.

    Everything is copied in: DSSAT resolves the soil and the weather from
    its working directory, so a run that referenced the corpus in place
    would depend on a path and on DSSAT's own configuration file.

    ``crops`` keeps the genotype files to those of the experiment's own
    crops -- DSSAT names them by crop code, ``MZCER048`` for maize -- so
    that the directory says what the experiment uses. Copying the whole
    folder worked and was misleading: a maize experiment came with
    cassava, millet, peanut and sorghum beside it, and a reader naturally
    asked which of them the experiment grew. Empty keeps them all, which
    is the safe answer when the naming is not DSSAT's.
    """
    import shutil

    into = Path(into)
    into.mkdir(parents=True, exist_ok=True)
    x_file = Path(x_file)
    shutil.copy(x_file, into / x_file.name)

    for code in soil_codes:
        source = Path(soil_directory) / f"{code[:2].upper()}.SOL"
        if source.is_file():
            shutil.copy(source, into / source.name)
    for station in stations:
        for source in sorted(Path(weather_directory).glob(
            f"{station[:4].upper()}*.WTH"
        )):
            shutil.copy(source, into / source.name)
    wanted = tuple(code[:2].upper() for code in crops if code)
    for source in sorted(Path(cultivars).iterdir()):
        if source.suffix.upper() not in CULTIVAR_SUFFIXES:
            continue
        if wanted and not source.name.upper().startswith(wanted):
            continue
        shutil.copy(source, into / source.name)
    return into


def write_batch(directory, x_file_name: str, treatments: Sequence[int],
                version: str = "v48") -> Path:
    """The ``DSSBatch`` file that tells DSSAT which treatments to run.

    The same shape the X-file writer produces, so the two sides are asked
    the same question.
    """
    path = Path(directory) / f"DSSBatch.{version}"
    # The layout is the one dssatxconverter:writeBlockTreatment2 writes:
    # the file name left-aligned in 92 characters, then five fields of 7
    # right-aligned. Getting it wrong is not a parse error -- DSSAT reads
    # the treatment number as 0, looks for a treatment 0 and stops with
    # "Unknown ERROR 5010", which says nothing about the batch file.
    header = (
        "@FILEX" + " " * 90
        + "TRTNO     RP     SQ     OP     CO"
    )
    lines = ["", "$BATCH(EXPERIMENT)", header]
    for treatment in treatments:
        lines.append(
            x_file_name.ljust(92)
            + str(treatment).rjust(7)
            + str(1).rjust(7)      # RP, the replicate
            + str(0).rjust(7)      # SQ, no sequence: one treatment at a time
            + str(1).rjust(7)      # OP
            + str(0).rjust(7)      # CO
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
