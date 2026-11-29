"""A STICS ``.obs`` file split into phenology dates and measured series.

The file is semicolon-delimited, one header line of variable names and
one line per observation date. The first four columns are the date --
``ian`` the year, ``mo`` the month, ``jo`` the day, ``jul`` the day of
year -- and the rest are measurements. ``-999.99`` means nothing was
measured in that cell, which is why a date can carry a value for one
variable and nothing for the next.

**Why two kinds, and how they are told apart.**

A *phenology* observation's value **is** a date: ``ilevs 128`` reads "it
emerged on day 128". A *series* observation is a value **at** a date:
``masec(n) 1.76`` on day 336, sometimes one value per soil layer. They
cannot share a table without a column that means two things.

Which is which is not a question of spelling. STICS declares 829 output
variables in a JavaSTICS installation's ``config/outputs.csv``, and 49
of them carry the unit ``julian day``. Only 16 are crop stages: the
others are ``date_irrigations(1..30)`` and ``day_cut``, which are
management rather than observation, and ``iflos_minus_150`` /
``iflos_plus_150``, which are windows derived around flowering. Worse
for a rule based on names, ``inns`` and ``innsenes`` have the shape
``i...s`` and are nitrogen stress indices, with unit ``innmin to 1``.

:data:`STAGES` is therefore the 16 names, and a test rebuilds it from
``config/outputs.csv`` wherever an installation is present, so that the
list cannot drift from the model it describes without the suite saying
so.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import re

__all__ = [
    "STAGES",
    "MISSING",
    "PhenologyEntry",
    "SeriesEntry",
    "Observations",
    "read_observations",
    "split_variable",
]

#: What STICS writes where nothing was measured.
MISSING = "-999.99"

#: The crop stage variables: a date is their value. Every one is a
#: ``julian day`` in ``config/outputs.csv``, and every ``julian day``
#: variable that is a crop stage is here.
STAGES: Tuple[str, ...] = (
    "iamfs", "idebdess", "idebdorms", "idrps", "ifindorms", "iflos",
    "igers", "ilans", "ilaxs", "ilevs", "imats", "imontaisons", "inous",
    "iplts", "irecs", "isens",
)

#: The four date columns, which every ``.obs`` opens with.
DATE_COLUMNS: Tuple[str, ...] = ("ian", "mo", "jo", "jul")

_INDEXED = re.compile(r"^(?P<name>.+?)\((?P<index>\d+|n)\)$")


def split_variable(column: str) -> Tuple[str, int]:
    """``"HR(2)"`` as ``("HR", 2)``, and ``"masec(n)"`` as ``("masec", 0)``.

    A bracketed number is a soil layer and belongs in its own column, so
    that one variable over five layers is five rows and not five
    variables. ``(n)`` is STICS' way of writing "the plant's own value"
    rather than an index, so it carries no layer.
    """
    match = _INDEXED.match(column.strip())
    if match is None:
        return column.strip(), 0
    index = match.group("index")
    return match.group("name"), 0 if index == "n" else int(index)


@dataclass(frozen=True)
class PhenologyEntry:
    """One stage, and the day it was observed on."""

    stage: str
    year: int
    day_of_year: int
    observed_on: Optional[date]
    line: int


@dataclass(frozen=True)
class SeriesEntry:
    """One measurement: a variable, a layer, a date and a value."""

    variable: str
    layer: int
    year: int
    day_of_year: int
    observed_on: Optional[date]
    value: float
    line: int


@dataclass(frozen=True)
class Observations:
    """What one ``.obs`` file holds."""

    source_file: str
    columns: Tuple[str, ...]
    phenology: Tuple[PhenologyEntry, ...]
    series: Tuple[SeriesEntry, ...]
    #: Cells no reader could turn into a number, as ``"line COLUMN = raw"``.
    #: Kept rather than raised: one bad cell must not lose a season of
    #: measurements, and reported rather than dropped, because a silent
    #: loss is the thing an import exists to prevent.
    problems: Tuple[str, ...] = ()

    @property
    def stages_observed(self) -> Tuple[str, ...]:
        seen: Dict[str, None] = {}
        for entry in self.phenology:
            seen.setdefault(entry.stage, None)
        return tuple(seen)

    @property
    def variables_observed(self) -> Tuple[str, ...]:
        seen: Dict[str, None] = {}
        for entry in self.series:
            seen.setdefault(entry.variable, None)
        return tuple(seen)


def _calendar_date(year: int, month: Optional[int], day: Optional[int],
                   day_of_year: int) -> Optional[date]:
    """The date a row stands for, from its own month and day when it has
    them and from ``jul`` otherwise.

    ``jul`` can run past 365 in a window that crosses the year, so it is
    counted from 1 January of ``ian`` rather than clamped.
    """
    if month and day:
        try:
            return date(year, month, day)
        except ValueError:
            return None
    try:
        return date.fromordinal(date(year, 1, 1).toordinal() + day_of_year - 1)
    except (ValueError, OverflowError):
        return None


def read_observations(path) -> Observations:
    """Read one ``.obs`` file, splitting stages from measured series."""
    source = Path(path)
    text = source.read_text(encoding="utf-8-sig", errors="replace")
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise ValueError(f"{source}: empty observation file")
    columns = tuple(name.strip() for name in lines[0].split(";"))
    for required in DATE_COLUMNS:
        if required not in columns:
            raise ValueError(
                f"{source}: no {required!r} column, so no observation can be"
                f" dated; the header is {lines[0].strip()!r}"
            )
    positions = {name: index for index, name in enumerate(columns)}
    phenology: List[PhenologyEntry] = []
    series: List[SeriesEntry] = []
    problems: List[str] = []

    for number, line in enumerate(lines[1:], start=2):
        cells = [cell.strip() for cell in line.split(";")]

        def cell(name: str) -> Optional[str]:
            index = positions.get(name)
            if index is None or index >= len(cells):
                return None
            raw = cells[index]
            return None if not raw or raw == MISSING else raw

        def integer(name: str) -> Optional[int]:
            raw = cell(name)
            if raw is None:
                return None
            try:
                return int(float(raw))
            except ValueError:
                problems.append(f"{number} {name} = {raw!r}")
                return None

        year = integer("ian")
        day_of_year = integer("jul")
        if year is None or day_of_year is None:
            problems.append(f"{number} has no readable ian/jul")
            continue
        observed_on = _calendar_date(
            year, integer("mo"), integer("jo"), day_of_year)

        for name in columns:
            if name in DATE_COLUMNS:
                continue
            raw = cell(name)
            if raw is None:
                continue
            variable, layer = split_variable(name)
            try:
                value = float(raw)
            except ValueError:
                problems.append(f"{number} {name} = {raw!r}")
                continue
            if variable in STAGES:
                # The value is the day the stage fell on, which may be
                # past 365 in a window that crosses the year -- STICS
                # counts on from the start rather than restarting at 1.
                phenology.append(PhenologyEntry(
                    stage=variable,
                    year=year,
                    day_of_year=int(value),
                    observed_on=_calendar_date(year, None, None, int(value)),
                    line=number,
                ))
            else:
                series.append(SeriesEntry(
                    variable=variable,
                    layer=layer,
                    year=year,
                    day_of_year=day_of_year,
                    observed_on=observed_on,
                    value=value,
                    line=number,
                ))

    return Observations(
        source_file=str(source),
        columns=columns,
        phenology=tuple(phenology),
        series=tuple(series),
        problems=tuple(problems),
    )
