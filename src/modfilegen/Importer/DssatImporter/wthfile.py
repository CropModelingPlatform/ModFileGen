"""A station's ``.WTH`` files read into a :class:`WeatherSeries`.

Stream C, the weather half. **Every day attached to the experiment is
imported**, whatever the simulated window: a station is a measured record,
it is shared between experiments, and importing only the simulated years
would make it mean something different depending on which experiment
arrived first (architecture, section 12).

A station is a four-character ``WSTA`` code and its record is spread over
as many files as there are years, named ``WSTA`` + ``YY`` + ``01``. So the
unit here is the station, not the file: :func:`read_station` reads every
``WSTA*.WTH`` of a directory and returns one series.

The daily rows are **not** carried as
:class:`~modfilegen.Importer.provenance.Sourced` values, only with their
line number. Not because they cross unchanged -- ``WIND`` is km/day
against ``RaClimateD.wind`` in m/s and ``DATE`` is ``yyddd`` -- but
because the provenance of a weather value is computable: every day goes
through the same rules in the same columns, with no level and no layout
that varies, so ``(file, line, column)`` is the whole of it. The corpus is
582 783 daily rows; one object per field per day would be tens of millions
for no diagnostic gain. The conversions are recorded once per series by
``Ledger.record_bulk``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Mapping, Optional, Tuple

from modfilegen.Importer.DssatImporter import conversions as cv
from modfilegen.Importer.DssatImporter import experiment as ex
from modfilegen.Importer.DssatImporter import fixed_format as ff

__all__ = [
    "STATION_COLUMNS",
    "DAILY_COLUMNS",
    "UNREPRESENTED",
    "read_series",
    "read_station",
    "station_files",
    "station_key",
]

#: The header of a ``.WTH``: where the station is and how it was measured.
STATION_COLUMNS = ex.WeatherStationLevel.COLUMNS

#: The daily columns and the ``RAclimateD`` column each one feeds. ``DEWP``,
#: ``PAR`` and ``EVAP`` were added by
#: ``migrations/20261128_add_raclimated_dewp_par_evap.sql``; before it they
#: had nowhere to go, and DSSAT computes them internally when they are
#: absent, so a regenerated file without them changes the run.
DAILY_COLUMNS: Mapping[str, str] = {
    "DATE": "w_date",
    "SRAD": "srad",
    "TMAX": "tmax",
    "TMIN": "tmin",
    "RAIN": "rain",
    "DEWP": "dewp",
    "WIND": "wind",
    "PAR": "par",
    "EVAP": "evap",
    "RHUM": "rhum",
}

#: Daily columns the corpus writes that ``RAclimateD`` still has nowhere
#: for. Counted over the 1049 weather files: ``TDEW`` in 4, ``VAPR`` in 2,
#: ``RH2M`` in 2, and one file each for the rest. They are reported by the
#: coverage report rather than dropped in silence.
UNREPRESENTED = (
    "TDEW", "VAPR", "RH2M", "SOLAR", "RADIATION", "AVP", "SUNH", "WET",
)

_SECTION = "@DATE"


def _is_daily_ruler(ruler: ff.Ruler) -> bool:
    return ruler.names and ruler.names[0].upper() == "DATE"


def read_series(
    text: str, file: str, station: Optional[str] = None
) -> Optional[ex.WeatherSeries]:
    """One ``.WTH``: its header and every day of it.

    ``None`` when the text holds no daily ruler, which is what a file of
    nothing but a comment header amounts to.
    """
    header_fields: Dict[str, object] = {}
    header_line = 0
    days: List[ex.WeatherDay] = []
    problems: List[str] = []
    for section in ff.sections(text):
        for ruler, rows in section.blocks():
            if _is_daily_ruler(ruler):
                for number, line in rows:
                    raw = ruler.raw(line)
                    date = ff.as_text(raw.get("DATE", ""))
                    if date is None:
                        continue
                    values: Dict[str, Optional[float]] = {}
                    for name in ruler.names:
                        if name == "DATE":
                            continue
                        cell = raw.get(name)
                        values[name] = ff.as_number(
                            cell, first=name == ruler.columns[-1].name,
                        )
                        if values[name] is None and cell and cell.strip() \
                                and not ff.has_number(cell):
                            # The field said something and no reader could
                            # make a number of it -- not merely something
                            # that reads as absent, which `-99m` spilling
                            # its letter into the next field does. Kept as
                            # a problem
                            # rather than raised, because one bad cell must
                            # not lose twenty years of weather -- and
                            # recorded rather than dropped, because a
                            # silent loss is what this import exists to
                            # prevent.
                            problems.append(
                                f"{file}:{number} {name} = {cell!r}"
                            )
                    days.append(ex.WeatherDay(
                        date=date, line=number, values=values,
                    ))
            elif "INSI" in ruler.names:
                for number, line in rows:
                    record = ruler.read(line, file, number, "@ INSI")
                    header_fields.update(record.fields(
                        [n for n in ruler.names if n in STATION_COLUMNS]
                    ))
                    header_line = number
                    break
    if not days and not header_fields:
        return None

    code = station
    if code is None:
        insi = header_fields.get("INSI")
        code = (insi.value if insi is not None else None) or Path(file).stem[:4]
    return ex.WeatherSeries(
        station=code.upper(),
        header=ex.WeatherStationLevel(
            number=header_line or 1, fields=header_fields,
        ),
        days=tuple(days),
        source_files=(file,),
        problems=tuple(problems),
    )


def station_key(wsta: str) -> str:
    """The identity of the weather record a ``WSTA`` field names.

    One ``WSTA`` is one record, because DSSAT opens one file per
    simulation (``IPWTH_alt.for:245``). So the key is the whole field
    when it names a file -- ``UFJA0219`` -- and the four-letter code when
    it does not, which is the case ``ipexp.for`` format 75 covers by
    building ``<code><yy>01``.

    Keying on the four-letter code alone made ``UFJA0219`` and
    ``UFJA1701`` one station and merged nineteen years of one record into
    another's. See :func:`station_files`.
    """
    field = wsta.upper()
    if len(field) >= 8 and field[7] != " ":
        return field[:8]
    return field[:4]


def _spans_one_year(path: Path) -> bool:
    """Whether a ``.WTH`` holds a single calendar year.

    ``IPWTH_alt.for:235`` works this out from the file's own first and
    last day, and the answer decides whether DSSAT walks the
    ``<station><yy>01`` names for the other years of a run
    (``NYEAR == 1 .AND. MULTI > 1``, line 257) or reads this one file
    alone. So it is the content that decides, not the name:
    ``UFJA1701.WTH`` holds 2017 and is extended, ``UFJA0219.WTH`` holds
    nineteen years and is not.
    """
    years = set()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if ff.is_blank(line) or ff.is_comment(line) or line[:1] in ff.OPENERS:
            continue
        if line.startswith("@"):
            continue
        raw = line.split()[0] if line.split() else ""
        try:
            years.add(cv.yyddd_to_date(raw)[0])
        except (ValueError, IndexError):
            continue
        if len(years) > 1:
            return False
    return len(years) <= 1


def station_files(station: str, directory) -> Tuple[Path, ...]:
    """The ``.WTH`` files the ``WSTA`` of a ``*FIELDS`` row names.

    DSSAT's rule turns on the **eighth character** of the field, not on
    how long the name looks (``ipexp.for:697``). ``WSTA`` is split into
    its first four characters and ``WSTA1``, the next four:

    * ``WSTA1(4:4)`` blank -- so the field is a four-letter station --
      gives ``FORMAT (A4,I2.2,A6)``: ``<station><yy>01.WTH``, one file per
      year, with the year rewritten for each year of a run
      (``IPWTH_alt.for:260``). Every such file is a year of one record,
      and all of them are imported, whatever the simulated window.
    * otherwise ``FORMAT (3A4)``: ``<WSTA>.WTH`` exactly, one file, which
      is how a multi-year record is named -- ``UFJA0219.WTH`` is UFJA
      from 2002 for 19 years.
    * if the name built that way does not exist, ``ipexp.for:760`` falls
      back on ``<station>.WTH``.

    This used to take the first four characters and return every file
    beginning with them, which merged records DSSAT keeps apart: the 22
    ``UFJA*`` files became one station, and the 19 years of
    ``UFJA0219.WTH`` then contradicted the per-year files covering the
    same years. 8 618 days of the corpus collided that way, and the
    duplicate-day guard refused 10 stations for a disagreement the
    experiments never had -- DSSAT opens exactly one of those files
    (``IPWTH_alt.for:245``, ``WFile = FILEW``) and never sees two.
    """
    directory = Path(directory)
    field = station.upper()
    code = field[:4]
    # The eighth character decides, so a field padded to eight blanks is
    # still a four-letter station.
    named_file = len(field) >= 8 and field[7] != " "
    # Only positions 5-6 are rewritten for another year
    # (``IPWTH_alt.for:260``), so the last two characters are kept as the
    # field gave them: from ``IUAM9702`` the sibling years are
    # ``IUAM<yy>02`` and never ``IUAM9701``, which is a different record
    # of the same years.
    suffix = field[6:8] if named_file else "01"

    def sibling_years() -> Tuple[Path, ...]:
        return tuple(
            path for path in sorted(directory.glob("*.WTH"))
            if len(path.stem) == 8
            and path.stem[:4].upper() == code
            and path.stem[4:6].isdigit()
            and path.stem[6:8].upper() == suffix
        )

    if named_file:
        exact = tuple(
            path for path in sorted(directory.glob("*.WTH"))
            if path.stem.upper() == field[:8]
        )
        if exact:
            if not _spans_one_year(exact[0]):
                return exact
            # A single-season file: DSSAT rewrites the year for each year
            # of the run, so the other years of the record belong to it.
            return tuple(dict.fromkeys(exact + sibling_years()))
    else:
        found = sibling_years()
        if found:
            return found
    # ipexp.for:760, the four-letter fallback.
    return tuple(
        path for path in sorted(directory.glob("*.WTH"))
        if path.stem.upper() == code
    )


def _days_not_already_measured(days, path, seen):
    """``days`` without a repeat that agrees, refusing one that does not.

    ``RAclimateD`` is keyed by ``(idPoint, w_date)``, so two records of one
    day cannot both be stored. Without this the collision surfaced far
    downstream, as ``ChangeSetBuilder`` refusing a duplicate identity and
    blaming ``identity.py`` -- a message that says nothing about the file
    that actually holds the two rows. Raising here names both lines.

    A repeat the two records *agree* about loses nothing, so it is
    dropped and the import goes on -- the rule the override guard already
    follows (``changeset.py:320``). Dropping it is what makes it harmless:
    left in, it would reach the same ``(idPoint, w_date)`` guard and be
    refused for a disagreement it does not have. The refusal is for a real
    disagreement, where one value would silently win.

    DSSAT is no help in choosing between them. It reads one file per
    simulation, not a station's files concatenated, and within a file
    ``IPWTH_alt.for:1120`` rejects only a date that goes *backwards*, so a
    repeated day passes and the first record is the one found. Deciding
    which of two files is authoritative is a judgement about the data, and
    the corpus shows why it cannot be made here: 8 622 days of it are
    repeated with different values, most of them a multi-year file and a
    per-year file of the same station disagreeing.
    """
    kept = []
    for day in days:
        try:
            key = cv.yyddd_to_date(day.date)
        except ValueError:
            # An unreadable date is recorded as a cell problem where it
            # was read; keep the row and let the mapping refuse it.
            kept.append(day)
            continue
        first = seen.get(key)
        if first is None:
            seen[key] = (path, day)
            kept.append(day)
            continue
        first_path, first_day = first
        if day.values == first_day.values:
            continue
        year, doy = key
        raise ValueError(
            f"{year}-{doy:03d} is measured twice and the two records"
            f" disagree: {first_path}:{first_day.line} gives"
            f" {first_day.values} and {path}:{day.line} gives {day.values}."
            " One of the two would silently win, so neither is imported;"
            " correct the station's files and import again"
        )
    return kept


def read_station(station: str, directory) -> ex.WeatherSeries:
    """Every day of ``station``, from every file that holds one.

    The days are concatenated in file order and the header comes from the
    first file that has one: a station's position and its measurement
    heights do not change from year to year, and where a later file
    disagrees the first is kept rather than the last, so the result does
    not depend on how the directory happens to sort.
    """
    paths = station_files(station, directory)
    if not paths:
        raise KeyError(
            f"no .WTH file for station {station_key(station)!r}"
            f" in {directory}"
        )
    header = None
    header_line = 1
    days: List[ex.WeatherDay] = []
    problems: List[str] = []
    # Every calendar day the station has given so far, and where from.
    seen: Dict[Tuple[int, int], Tuple[str, ex.WeatherDay]] = {}
    for path in paths:
        series = read_series(
            path.read_text(encoding="utf-8", errors="replace"),
            str(path),
            # The four-letter code, which is what a file's INSI holds.
            station.upper()[:4],
        )
        if series is None:
            continue
        if header is None and series.header.fields:
            header = series.header
            header_line = series.header.number
        days.extend(
            _days_not_already_measured(series.days, str(path), seen))
        problems.extend(series.problems)
    if header is None:
        raise ValueError(
            f"station {station_key(station)!r} has {len(paths)} file(s) and"
            " none of them carries an '@ INSI' header, so nothing says"
            " where it is"
        )
    del header_line
    return ex.WeatherSeries(
        station=station_key(station),
        header=header,
        days=tuple(days),
        source_files=tuple(str(path) for path in paths),
        problems=tuple(problems),
    )
