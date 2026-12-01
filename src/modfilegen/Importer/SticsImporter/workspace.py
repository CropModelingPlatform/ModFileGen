"""A STICS XML workspace read into typed objects.

``usms.xml`` is the entry point and holds every simulation unit; each one
names the files it needs -- its soil by name, and its initialisation,
station, climate, plant, technical, LAI and observation files by filename.
Nothing else in the workspace lists the USMs, so this file is the index.

**What the XML says, and what it does not.**

*Intercropping* it says plainly: ``nbplantes`` is 2 and the second
``<plante dominance="2">`` block names real files instead of ``null``.
One of the 48 USMs of JavaSTICS' own ``example`` workspace is an
intercrop, ``intercrop_pea_barley``.

*Successive simulations* it does not say at all. There is no
``codesuite`` element in ``usms.xml`` -- the text form has one in
``new_travail.usm``, and the XML form dropped it -- and no other file of
a workspace records the chain either: searching a whole JavaSTICS
installation for ``demo_Wheat1`` finds it in ``usms.xml`` and in the
GUI's own log, nowhere else. The chaining lives in the interface.

It cannot be inferred either, and that is worth stating because it looks
as though it could. The three USMs of the documented successive demo --
``demo_Wheat1``, ``demo_BareSoil2``, ``demo_maize3`` -- share a soil and
a station and run consecutive climate years, 1992 to 1994. So do
``Miscanthus_2006`` through ``Miscanthus_2015``, which are ten
independent simulations of a perennial. No readable criterion separates
them, and reading ten independent years as one ten-season rotation would
change every one of them.

So every USM is read as what the file says it is: one simulation, of one
or two plants. A rotation is declared afterwards, in MasterInput, where a
management carries several ``SeasonOrder`` rows.

``culturean`` is not the chaining: it is 1 or 2 -- 31 and 17 times in
``example`` -- and says whether the harvest falls in the sowing year or
the next, which ``datefin`` over 365 already shows.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET

__all__ = [
    "Plant",
    "Usm",
    "Workspace",
    "read_workspace",
    "climate_file",
    "climate_year",
    "days_in_year",
]

#: What STICS writes in a ``<plante>`` block it does not use.
ABSENT = "null"

#: The scalar elements of a ``<usm>``, and whether one is required. A USM
#: with no soil or no climate is not a simulation, and saying so by name
#: beats a ``KeyError`` from somewhere further in.
REQUIRED = ("datedebut", "datefin", "nomsol", "fclim1", "fclim2")
OPTIONAL = ("finit", "fstation", "culturean", "nbplantes", "codesimul")


def _text(element: Optional[ET.Element]) -> Optional[str]:
    if element is None or element.text is None:
        return None
    value = element.text.strip()
    return None if not value or value == ABSENT else value


@dataclass(frozen=True)
class Plant:
    """One ``<plante>`` of a USM: the files that describe a crop.

    ``dominance`` is 1 for the sole or dominant crop and 2 for the
    dominated one of an intercrop, which is also the ``PlantOrder`` of
    ``CropManagement``.
    """

    dominance: int
    plant_file: Optional[str]
    technical_file: Optional[str]
    lai_file: Optional[str] = None
    observation_file: Optional[str] = None

    @property
    def grown(self) -> bool:
        """Whether this block describes a crop at all.

        A single-crop USM still carries a second block, with every file
        ``null``; it is padding, not a plant.
        """
        return bool(self.plant_file)


@dataclass(frozen=True)
class Usm:
    """One simulation unit, as ``usms.xml`` declares it."""

    name: str
    start_day: int
    end_day: int
    soil_name: str
    climate_first: str
    climate_second: str
    plants: Tuple[Plant, ...] = ()
    initialization_file: Optional[str] = None
    station_file: Optional[str] = None
    harvest_year: Optional[int] = None      # culturean
    declared_plants: Optional[int] = None   # nbplantes
    simulation_code: Optional[str] = None   # codesimul

    @property
    def grown_plants(self) -> Tuple[Plant, ...]:
        """The plant blocks that name a crop, in dominance order."""
        return tuple(plant for plant in self.plants if plant.grown)

    @property
    def is_intercrop(self) -> bool:
        """Two crops grown together, which STICS calls an association."""
        return len(self.grown_plants) > 1

    @property
    def start_year(self) -> int:
        """The calendar year ``datedebut`` counts in, from the climate name."""
        return climate_year(self.climate_first)

    @property
    def crosses_the_year(self) -> bool:
        """Whether the window runs past 31 December into ``climate_second``.

        STICS counts ``datefin`` on from ``datedebut`` without restarting
        at 1, so a ``datefin`` past the end of the starting year is a
        window that ends in a later one -- ``demo_Wheat1`` runs 275 to 577.

        Against the starting year's **own** length, not 365: 2000 has 366
        days, so a ``datefin`` of 366 is still 31 December and not 1
        January.
        """
        return self.end_day > days_in_year(self.start_year)

    @property
    def ends_at(self) -> Tuple[int, int]:
        """The calendar year and day of year the window ends on.

        Each year's own length is taken off in turn, because 365 is not a
        year's length. ``DurumWheat`` runs 243 to 622 from 2000, a leap
        year, so it ends on day **256** of 2001 and not 257 -- and one day
        was enough: its climate file ends exactly on day 256, so the
        weather-coverage check refused the USM for want of a day that was
        never missing.

        It also fixes the year. ``DurumWheat_4years`` names
        ``statio5j.1992`` and ``statio5j.1996`` and runs 270 to 577, which
        is day 211 of **1993**; reading the end year off the second
        climate name put it in 1996, four years past where the window
        actually stops.
        """
        year, day = self.start_year, self.end_day
        while day > days_in_year(year):
            day -= days_in_year(year)
            year += 1
        return year, day

    @property
    def years(self) -> Tuple[int, ...]:
        """Every calendar year the window covers, in order."""
        first = self.start_year
        last = self.ends_at[0]
        return tuple(range(first, last + 1))

    @property
    def climate_files(self) -> Tuple[str, ...]:
        """The climate file of every year the window covers, in order.

        ``usms.xml`` names two however many years a window spans, so the
        years between are reached by the pattern the named ones follow.
        The two named files are kept as given, because a name is the
        authority on itself; only what they do not cover is derived.
        ``DurumWheat_4years`` names 1992 and 1996 and ends in 1993, and
        1993 was going unread -- the whole year the crop grew in.
        """
        named = {}
        for filename in (self.climate_first, self.climate_second):
            if not filename:
                continue
            try:
                named[climate_year(filename)] = filename
            except ValueError:
                continue
        wanted = []
        for year in self.years:
            name = named.get(year) or climate_file(self.climate_first, year)
            if name not in wanted:
                wanted.append(name)
        # A file named outside the window is still read: it was named, and
        # refusing to look at it would lose a year the window may reach
        # through a succession.
        for filename in named.values():
            if filename not in wanted:
                wanted.append(filename)
        return tuple(wanted)


@dataclass(frozen=True)
class Workspace:
    """A directory holding ``usms.xml`` and the files it names."""

    directory: Path
    version: Optional[str]
    usms: Tuple[Usm, ...]
    #: Problems that do not stop the reading, as ``"usm: what"``. Reported
    #: rather than raised, because one malformed USM must not cost the
    #: other 47.
    problems: Tuple[str, ...] = ()

    def by_name(self) -> Dict[str, Usm]:
        return {usm.name: usm for usm in self.usms}

    def path(self, filename: str) -> Path:
        """The file this name refers to, matched on case only if it must be.

        ``usms.xml`` names ``cowpea_tec.xml`` and the file on disk is
        ``Cowpea_tec.xml``. On Windows and on a default macOS volume those
        are one file; on Linux they are two, so the workspace that
        imported on the laptop it was built on was refused in the
        container -- and one refused USM writes no workspace at all, so a
        single letter cost the whole import. JavaSTICS has the same
        trouble with the same file and gives up more quietly still: it
        writes no ``fictec1.txt``, generates no ``ficini.txt`` either, and
        STICS then reads whatever the previous USM left behind.

        The exact name always wins, so nothing changes where the name is
        right. A case-insensitive match is a fallback, and an ambiguous
        one -- two files differing only in case, which only a
        case-sensitive filesystem can even hold -- is left alone rather
        than guessed at, the caller reporting the name as missing.
        """
        exact = self.directory / filename
        if exact.exists():
            return exact
        matches = [
            candidate for candidate in self._listing().get(
                filename.casefold(), ())
        ]
        return matches[0] if len(matches) == 1 else exact

    def _listing(self) -> Dict[str, Tuple[Path, ...]]:
        """The directory's entries by folded name, read once.

        Cached because ``path`` is asked for every file of every USM --
        48 USMs naming six files each in JavaSTICS' ``example`` -- and a
        fallback that listed the directory each time would turn a missing
        name into a directory scan.
        """
        cached = self.__dict__.get("_entries")
        if cached is None:
            cached = {}
            try:
                for entry in self.directory.iterdir():
                    cached.setdefault(entry.name.casefold(), []).append(entry)
            except OSError:
                cached = {}
            cached = {name: tuple(paths) for name, paths in cached.items()}
            # A frozen dataclass, so the cache goes in by the back door
            # rather than making the whole thing mutable for it.
            object.__setattr__(self, "_entries", cached)
        return cached


def days_in_year(year: int) -> int:
    """365, or 366 in a leap year.

    Spelled out because the arithmetic that needed it was written with a
    literal 365, and a leap year is not a rounding error here: it decides
    which calendar day a cumulative ``datefin`` lands on, and so whether
    the weather-coverage check finds the climate it is looking for.
    """
    return 366 if calendar.isleap(int(year)) else 365


def climate_year(filename: str) -> int:
    """The year of a climate file named ``<station>.<year>``.

    STICS names a daily climate file by its station and its year --
    ``statio5j.1992``, ``climaisj.1996`` -- and that suffix is the only
    place the year appears, the file itself carrying day numbers.
    """
    suffix = Path(filename).suffix.lstrip(".")
    if not suffix.isdigit() or len(suffix) != 4:
        raise ValueError(
            f"{filename!r}: a climate file is named <station>.<year>, so its"
            " extension has to be a four-digit year"
        )
    return int(suffix)


def climate_file(filename: str, year: int) -> str:
    """``'statio5j.1992'`` and 1994 as ``'statio5j.1994'``.

    The inverse of :func:`climate_year`, and it is needed because
    ``usms.xml`` names only two climate files however many years a window
    covers. ``DurumWheat_4years`` names 1992 and 1996 and runs into 1993,
    so the year between is reached by the only route there is: the name
    its station files follow.
    """
    return f"{Path(filename).stem}.{int(year)}"


def _read_plants(usm_element: ET.Element) -> Tuple[Tuple[Plant, ...], Tuple[str, ...]]:
    plants: List[Plant] = []
    problems: List[str] = []
    for index, element in enumerate(usm_element.findall("plante"), start=1):
        raw = element.get("dominance")
        try:
            dominance = int(raw) if raw is not None else index
        except ValueError:
            problems.append(f"dominance {raw!r} is not a number")
            dominance = index
        plants.append(Plant(
            dominance=dominance,
            plant_file=_text(element.find("fplt")),
            technical_file=_text(element.find("ftec")),
            lai_file=_text(element.find("flai")),
            observation_file=_text(element.find("fobs")),
        ))
    return tuple(sorted(plants, key=lambda plant: plant.dominance)), tuple(problems)


def _read_usm(element: ET.Element) -> Tuple[Optional[Usm], Tuple[str, ...]]:
    name = (element.get("nom") or "").strip()
    if not name:
        return None, ("a <usm> has no nom",)
    values: Dict[str, Optional[str]] = {
        tag: _text(element.find(tag)) for tag in REQUIRED + OPTIONAL
    }
    missing = [tag for tag in REQUIRED if values[tag] is None]
    if missing:
        return None, (f"{name}: missing {', '.join(missing)}",)
    plants, problems = _read_plants(element)
    problems = tuple(f"{name}: {problem}" for problem in problems)
    try:
        start_day = int(values["datedebut"])
        end_day = int(values["datefin"])
    except ValueError:
        return None, problems + (
            f"{name}: datedebut {values['datedebut']!r} and datefin"
            f" {values['datefin']!r} have to be day numbers",
        )

    def number(tag: str) -> Optional[int]:
        raw = values[tag]
        try:
            return int(raw) if raw is not None else None
        except ValueError:
            return None

    return Usm(
        name=name,
        start_day=start_day,
        end_day=end_day,
        soil_name=values["nomsol"],
        climate_first=values["fclim1"],
        climate_second=values["fclim2"],
        plants=plants,
        initialization_file=values["finit"],
        station_file=values["fstation"],
        harvest_year=number("culturean"),
        declared_plants=number("nbplantes"),
        simulation_code=values["codesimul"],
    ), problems


def read_workspace(directory) -> Workspace:
    """Read ``usms.xml`` and everything it declares about its USMs.

    Only ``usms.xml`` is opened here: the files it names are read by the
    converters that need them, which is what lets a workspace missing one
    technical file still be surveyed.
    """
    root_directory = Path(directory)
    index = root_directory / "usms.xml"
    if not index.is_file():
        raise ValueError(
            f"{root_directory}: no usms.xml, so nothing lists the simulation"
            " units -- a STICS XML workspace always has one"
        )
    root = ET.parse(index).getroot()
    if root.tag != "usms":
        raise ValueError(f"{index}: expected a usms root, found {root.tag!r}")
    usms: List[Usm] = []
    problems: List[str] = []
    for element in root.findall("usm"):
        usm, found = _read_usm(element)
        problems.extend(found)
        if usm is not None:
            usms.append(usm)
    if not usms:
        raise ValueError(
            f"{index}: no readable <usm>"
            + (f"; {problems[0]}" if problems else "")
        )
    return Workspace(
        directory=root_directory,
        version=root.get("version"),
        usms=tuple(usms),
        problems=tuple(problems),
    )
