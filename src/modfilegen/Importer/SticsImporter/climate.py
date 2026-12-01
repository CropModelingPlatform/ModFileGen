"""A STICS daily climate file read back into ``RAclimateD`` columns.

The file has no header: thirteen whitespace-separated columns, one line
per day, named ``<station>.<year>``. The column order is not guessed --
it is the inverse of
``Converter/SticsV11Converter/sticsclimatconverter.py``, which writes
these files from ``RAclimateD`` and whose output the fixture's runs
validate.

That writer is also why nothing here converts: every column it writes has
a column of its own in ``RAclimateD``, down to ``Etppm``, ``vapeurp`` and
``co2``. A STICS climate file and a ``RAclimateD`` row hold the same
thirteen numbers, so the import is a transcription and the round trip is
exact -- unlike the DSSAT weather file, where WIND is km/day against m/s
and the date is ``yyddd``.

``-999.9`` is STICS' "not measured", and a day may carry some columns and
not others: a station with no anemometer writes real temperatures and
``-999.9`` for the wind, every day of twenty years.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Tuple

__all__ = [
    "COLUMNS",
    "MEASURED_COLUMNS",
    "MISSING",
    "ClimateDay",
    "ClimateSeries",
    "read_climate",
]

#: The thirteen columns, in the order the writer emits them. The first
#: five identify the day and the last eight are the weather.
COLUMNS: Tuple[str, ...] = (
    "station", "year", "Nmonth", "NdayM", "DOY",
    "tmin", "tmax", "srad", "Etppm", "rain", "wind", "vapeurp", "co2",
)

#: The weather columns, which are the ``RAclimateD`` columns of the same
#: name. Nothing is renamed and nothing is converted.
MEASURED_COLUMNS: Tuple[str, ...] = COLUMNS[5:]

#: What STICS writes where nothing was measured. Compared as text,
#: because a float comparison would also swallow a genuine -999.9 that
#: arrived with more decimals.
MISSING = "-999.9"


@dataclass(frozen=True)
class ClimateDay:
    """One line: the day it is, and the eight numbers measured on it.

    ``values`` carries only what was measured, so a column absent from it
    was ``-999.9`` in the file. That is the difference between "zero
    rain" and "no rain gauge", which a default would erase.
    """

    year: int
    month: int
    day: int
    day_of_year: int
    values: Dict[str, float]
    line: int

    @property
    def calendar_date(self) -> Optional[date]:
        try:
            return date(self.year, self.month, self.day)
        except ValueError:
            return None


@dataclass(frozen=True)
class ClimateSeries:
    """One climate file: its station, its year, and its days."""

    station: str
    year: int
    days: Tuple[ClimateDay, ...]
    source_file: str
    #: Lines no reader could use, as ``"line: what"``. Recorded rather
    #: than raised: one bad line must not lose a year of weather.
    problems: Tuple[str, ...] = ()

    @property
    def measured_columns(self) -> Tuple[str, ...]:
        """The columns at least one day of this series measured."""
        seen: Dict[str, None] = {}
        for day in self.days:
            for name in day.values:
                seen.setdefault(name, None)
        return tuple(name for name in MEASURED_COLUMNS if name in seen)


def _year_from_name(path: Path) -> int:
    suffix = path.suffix.lstrip(".")
    if not suffix.isdigit() or len(suffix) != 4:
        raise ValueError(
            f"{path}: a climate file is named <station>.<year>, so its"
            " extension has to be a four-digit year"
        )
    return int(suffix)


def read_climate(path) -> ClimateSeries:
    """Read one ``<station>.<year>`` file.

    The year appears twice -- in the file name and in the second column --
    and they are required to agree. A file named for one year and holding
    another would be attributed to the wrong simulation, silently, since
    the name is what ``usms.xml`` refers to.
    """
    source = Path(path)
    declared_year = _year_from_name(source)
    text = source.read_text(encoding="utf-8-sig", errors="replace")
    days: List[ClimateDay] = []
    problems: List[str] = []
    station: Optional[str] = None

    for number, line in enumerate(text.splitlines(), start=1):
        fields = line.split()
        if not fields:
            continue
        if len(fields) != len(COLUMNS):
            problems.append(
                f"{number}: {len(fields)} field(s), expected {len(COLUMNS)}"
            )
            continue
        row = dict(zip(COLUMNS, fields))
        if station is None:
            station = row["station"]
        elif row["station"] != station:
            problems.append(
                f"{number}: station {row['station']!r}, expected {station!r}"
            )
            continue
        try:
            year = int(row["year"])
            month = int(row["Nmonth"])
            day = int(row["NdayM"])
            day_of_year = int(row["DOY"])
        except ValueError:
            problems.append(f"{number}: unreadable date {line.strip()!r}")
            continue
        if year != declared_year:
            problems.append(
                f"{number}: year {year}, while the file is named"
                f" for {declared_year}"
            )
            continue
        values: Dict[str, float] = {}
        for name in MEASURED_COLUMNS:
            raw = row[name]
            if raw == MISSING:
                continue
            try:
                values[name] = float(raw)
            except ValueError:
                problems.append(f"{number}: {name} = {raw!r}")
        days.append(ClimateDay(
            year=year, month=month, day=day, day_of_year=day_of_year,
            values=values, line=number,
        ))

    if station is None:
        raise ValueError(f"{source}: no readable climate line")
    return ClimateSeries(
        station=station,
        year=declared_year,
        days=tuple(days),
        source_file=str(source),
        problems=tuple(problems),
    )
