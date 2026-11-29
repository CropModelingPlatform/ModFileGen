"""The intermediate representation: a DSSAT experiment, in DSSAT's words.

This is the contract between the parsers and the mapping, and the first
file to read. Three properties, each of which earns its keep
(``docs/dssat_import_architecture.md`` section 3):

*Frozen.* A stage cannot repair its input in place, so a surprising value
is traced to the parser that produced it and not to whoever touched it
last.

*Keyed by the file's own level numbers.* A :class:`Treatment` holds
``cu = 2``, ``fl = 1``, ``ic = 2`` exactly as the file does. Flattening
that vector of pointers into ``SimUnitList`` rows is the *mapping's*
decision, made once and visibly, not the parser's.

*DSSAT's vocabulary throughout.* ``PPOE``, never ``sdens``. The
translation to ModelsDictionary ``Champ`` names happens in one module, which
is the module a maintainer opens when a number comes out wrong.

Why levels hold a mapping of columns rather than typed attributes: the
columns are known at run time from the section's ``@`` ruler, so declaring
them a second time as attributes invites the two declarations to drift. A
:class:`Level` subclass declares its columns once, in ``COLUMNS``, which is
also the universe the coverage report needs; an undeclared column is
refused at construction, and reading one raises. That keeps a typo as loud
as a missing attribute without duplicating the file format.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Mapping, Optional, Tuple

from modfilegen.Importer.provenance import Origin, Sourced

__all__ = [
    "Level",
    "SoilSiteLevel",
    "SoilLayerLevel",
    "WeatherStationLevel",
    "GeneralInformation",
    "Treatment",
    "Cultivar",
    "FieldLevel",
    "SoilAnalysisLevel",
    "InitialConditionLevel",
    "PlantingLevel",
    "IrrigationLevel",
    "FertiliserLevel",
    "ResidueLevel",
    "ChemicalLevel",
    "TillageLevel",
    "EnvironmentLevel",
    "HarvestLevel",
    "SimulationControlLevel",
    "SoilProfile",
    "WeatherDay",
    "WeatherSeries",
    "Experiment",
]


class UnknownColumn(KeyError):
    """A column the section does not declare.

    Raised at construction and on access, so a typo in a mapping rule --
    ``PPEO`` for ``PPOE`` -- fails immediately instead of resolving to
    nothing and writing a default.
    """


@dataclass(frozen=True)
class Level:
    """One numbered row of one X-file section.

    ``number`` is the level number the file gives it, which is what a
    :class:`Treatment` points at. ``fields`` maps the section's own column
    names to :class:`~modfilegen.Importer.provenance.Sourced` values; an
    absent column may be omitted, or present with ``value is None``, which
    is what ``-99`` and a blank field both mean.

    ``rows`` carries the sub-rows of a section that has them -- the
    applications of an irrigation level, the layers of an initial
    conditions level -- each itself a :class:`Level` numbered within its
    parent.
    """

    #: The columns this section declares. Subclasses override it.
    COLUMNS: Tuple[str, ...] = ()
    #: The section header, as the file writes it, for the coverage report.
    SECTION: str = ""

    number: int = 0
    fields: Mapping[str, Sourced[Any]] = field(default_factory=dict)
    rows: Tuple["Level", ...] = ()

    def __post_init__(self) -> None:
        if not self.COLUMNS:
            return
        unknown = [name for name in self.fields if name not in self.COLUMNS]
        if unknown:
            raise UnknownColumn(
                f"{type(self).__name__} does not declare {sorted(unknown)};"
                f" its columns are {list(self.COLUMNS)}."
                " Add the column to COLUMNS if the file really has it."
            )

    def __getitem__(self, column: str) -> Sourced[Any]:
        if self.COLUMNS and column not in self.COLUMNS:
            raise UnknownColumn(
                f"{type(self).__name__} has no column {column!r};"
                f" its columns are {list(self.COLUMNS)}"
            )
        try:
            return self.fields[column]
        except KeyError:
            raise UnknownColumn(
                f"{column!r} is declared by {type(self).__name__} but absent"
                f" from this level ({self.number}); the file did not write it"
            ) from None

    def get(self, column: str, default: Any = None) -> Any:
        """The *value* of a column, or ``default`` when absent or ``-99``.

        For a mapping rule that wants the number and not the provenance.
        Use ``level[column]`` to keep the origin, which every written value
        must.
        """
        if self.COLUMNS and column not in self.COLUMNS:
            raise UnknownColumn(
                f"{type(self).__name__} has no column {column!r};"
                f" its columns are {list(self.COLUMNS)}"
            )
        value = self.fields.get(column)
        if value is None or value.value is None:
            return default
        return value.value

    def __contains__(self, column: str) -> bool:
        value = self.fields.get(column)
        return value is not None and value.value is not None

    def __iter__(self) -> Iterator[str]:
        return iter(self.fields)

    def present(self) -> Tuple[str, ...]:
        """The declared columns this level actually carries a value for."""
        return tuple(name for name in self.COLUMNS if name in self)

    def read_columns(self) -> Tuple[Tuple[str, str], ...]:
        """``(section, column)`` for everything the parser read here.

        What :meth:`modfilegen.Importer.provenance.Ledger.undeclared` is
        given: a column read and never declared fails the import.
        """
        own = tuple((self.SECTION, name) for name in self.fields)
        for row in self.rows:
            own += row.read_columns()
        return own

    def origin(self) -> Optional[Origin]:
        """Where this level was read from, if it carries anything."""
        for value in self.fields.values():
            return value.origin
        return None


# --- the sections ----------------------------------------------------------
#
# One class per X-file section, declaring its columns once. A parser of a
# new section adds a class here and a module of its own; nothing shared is
# edited, which is what lets two people add two sections at once.


@dataclass(frozen=True)
class GeneralInformation(Level):
    """``*GENERAL``: nothing that enters the simulation, everything that
    makes it citable."""

    SECTION: str = "*GENERAL"
    COLUMNS: Tuple[str, ...] = (
        "PEOPLE", "ADDRESS", "SITE", "NOTES",
        "PAREA", "PRNO", "PLEN", "PLDR", "PLSP", "PLAY",
        "HAREA", "HRNO", "HLEN", "HARM",
    )


@dataclass(frozen=True)
class Cultivar(Level):
    SECTION: str = "*CULTIVARS"
    COLUMNS: Tuple[str, ...] = ("CR", "INGENO", "CNAME")


@dataclass(frozen=True)
class FieldLevel(Level):
    """``*FIELDS``: the pairing of a weather station and a soil profile.

    Both sub-headers of the section are one level here: the ``ID_FIELD``
    line and the ``XCRD``/``YCRD`` line share the ``L`` number.
    """

    SECTION: str = "*FIELDS"
    COLUMNS: Tuple[str, ...] = (
        "ID_FIELD", "WSTA", "FLSA", "FLOB", "FLDT", "FLDD", "FLDS", "FLST",
        "SLTX", "SLDP", "ID_SOIL", "FLNAME",
        "XCRD", "YCRD", "ELEV", "AREA", "SLEN", "FLWR", "SLAS",
        "FLHST", "FHDUR",
    )


@dataclass(frozen=True)
class SoilAnalysisLevel(Level):
    """``*SOIL ANALYSIS``: per-layer measurements, which are per-layer soil
    overrides in ``MasterInput`` -- so ``SoilParameterOverrides.NumLayer``
    and no new table."""

    SECTION: str = "*SOIL ANALYSIS"
    COLUMNS: Tuple[str, ...] = (
        "SADAT", "SMHB", "SMPX", "SMKE", "SANAME",
        "SABL", "SADM", "SAOC", "SANI", "SAPHW", "SAPHB", "SAPX", "SAKE",
        "SASC",
    )


@dataclass(frozen=True)
class InitialConditionLevel(Level):
    """``*INITIAL CONDITIONS``. The profile line, with the per-layer
    ``ICBL`` rows in :attr:`Level.rows`."""

    SECTION: str = "*INITIAL CONDITIONS"
    COLUMNS: Tuple[str, ...] = (
        "PCR", "ICDAT", "ICRT", "ICND", "ICRN", "ICRE", "ICWD",
        "ICRES", "ICREN", "ICREP", "ICRIP", "ICRID", "ICNAME",
        "ICBL", "SH2O", "SNH4", "SNO3",
    )


@dataclass(frozen=True)
class PlantingLevel(Level):
    SECTION: str = "*PLANTING DETAILS"
    COLUMNS: Tuple[str, ...] = (
        "PDATE", "EDATE", "PPOP", "PPOE", "PLME", "PLDS", "PLRS", "PLRD",
        "PLDP", "PLWT", "PAGE", "PENV", "PLPH", "SPRL", "PLNAME",
    )


@dataclass(frozen=True)
class IrrigationLevel(Level):
    """``*IRRIGATION AND WATER MANAGEMENT``: the policy line, with the
    dated applications in :attr:`Level.rows`.

    The applications are what ``OperationParameterOverrides`` is keyed by,
    one row per ``idIrrigation``.
    """

    SECTION: str = "*IRRIGATION AND WATER MANAGEMENT"
    COLUMNS: Tuple[str, ...] = (
        "EFIR", "IDEP", "ITHR", "IEPT", "IOFF", "IAME", "IAMT", "IRNAME",
        "IDATE", "IROP", "IRVAL",
    )


@dataclass(frozen=True)
class FertiliserLevel(Level):
    SECTION: str = "*FERTILIZERS (INORGANIC)"
    COLUMNS: Tuple[str, ...] = (
        "FDATE", "FMCD", "FACD", "FDEP", "FAMN", "FAMP", "FAMK", "FAMC",
        "FAMO", "FOCD", "FERNAME",
    )


@dataclass(frozen=True)
class ResidueLevel(Level):
    SECTION: str = "*RESIDUES AND ORGANIC FERTILIZER"
    COLUMNS: Tuple[str, ...] = (
        "RDATE", "RCOD", "RAMT", "RESN", "RESP", "RESK", "RINP", "RDEP",
        "RMET", "RENAME",
    )


@dataclass(frozen=True)
class ChemicalLevel(Level):
    """``*CHEMICAL APPLICATIONS``, which ``MasterInput`` cannot hold.

    Parsed all the same, so that applicability can refuse an experiment
    that uses it by name instead of importing a silently different
    management.
    """

    SECTION: str = "*CHEMICAL APPLICATIONS"
    COLUMNS: Tuple[str, ...] = (
        "CDATE", "CHCOD", "CHAMT", "CHME", "CHDEP", "CHT", "CHNAME",
    )


@dataclass(frozen=True)
class TillageLevel(Level):
    SECTION: str = "*TILLAGE AND ROTATIONS"
    COLUMNS: Tuple[str, ...] = ("TDATE", "TIMPL", "TDEP", "TNAME")


@dataclass(frozen=True)
class EnvironmentLevel(Level):
    """``*ENVIRONMENT MODIFICATIONS``: also outside ``MasterInput``, also
    parsed so that it can be refused by name."""

    SECTION: str = "*ENVIRONMENT MODIFICATIONS"
    COLUMNS: Tuple[str, ...] = (
        "ODATE", "EDAY", "ERAD", "EMAX", "EMIN", "ERAIN", "ECO2", "EDEW",
        "EWIND", "ENVNAME",
    )


@dataclass(frozen=True)
class HarvestLevel(Level):
    SECTION: str = "*HARVEST DETAILS"
    COLUMNS: Tuple[str, ...] = (
        "HDATE", "HSTG", "HCOM", "HSIZE", "HPC", "HBPC", "HNAME",
    )


@dataclass(frozen=True)
class SimulationControlLevel(Level):
    """``*SIMULATION CONTROLS``: the six sub-blocks and the automatic
    management, which are one numbered level together.

    DSSAT numbers them as one block -- ``SM`` in the treatment vector --
    and the export writes them as the five ``dssat_x_simulation_*`` tables
    plus the automatic ones. They are one level here because that is what
    the file says.
    """

    SECTION: str = "*SIMULATION CONTROLS"
    COLUMNS: Tuple[str, ...] = (
        # GENERAL
        "NYERS", "NREPS", "START", "SDATE", "RSEED", "SNAME", "SMODEL",
        # OPTIONS
        "WATER", "NITRO", "SYMBI", "PHOSP", "POTAS", "DISES", "CHEM",
        "TILL", "CO2",
        # METHODS
        "WTHER", "INCON", "LIGHT", "EVAPO", "INFIL", "PHOTO", "HYDRO",
        "NSWIT", "MESOM", "MESEV", "MESOL",
        # MANAGEMENT
        "PLANT", "IRRIG", "FERTI", "RESID", "HARVS",
        # OUTPUTS
        "FNAME", "OVVEW", "SUMRY", "FROPT", "GROUT", "CAOUT", "WAOUT",
        "NIOUT", "MIOUT", "DIOUT", "VBOSE", "CHOUT", "OPOUT", "FMOPT",
        # AUTOMATIC MANAGEMENT
        "PFRST", "PLAST", "PH2OL", "PH2OU", "PH2OD", "PSTMX", "PSTMN",
        "IMDEP", "ITHRL", "ITHRU", "IROFF", "IMETH", "IRAMT", "IREFF",
        "NMDEP", "NMTHR", "NAMNT", "NCODE", "NAOFF",
        "RIPCN", "RTIME", "RIDEP",
        "HFRST", "HLAST", "HPCNP", "HPCNR",
        # The mowing block of a perennial -- alfalfa, bahia, bermudagrass.
        "HMFRQ", "HMGDD", "HMCUT", "HMMOW", "HRSPL", "HMVS", "AMVS",
        # The forecast block, in five files of the corpus.
        "ENDAT", "SDUR", "FODAT", "FSTRYR", "FENDYR", "FWFILE", "FONAME",
        # A variant spelling of SMODEL, in four files.
        "MODEL",
        # The former spelling of VBOSE, in the OUTPUTS block of one file.
        "LONG",
    )


@dataclass(frozen=True)
class Treatment(Level):
    """One ``*TREATMENTS`` row: a name and a vector of pointers.

    The pointers are typed attributes here, unlike every other section,
    because they *are* the structure: the mapping reads them by name to
    assemble a management, and a missing one is a different experiment.
    ``0`` means "no level", which DSSAT writes for a section a treatment
    does not use.
    """

    SECTION: str = "*TREATMENTS"
    COLUMNS: Tuple[str, ...] = (
        "N", "R", "O", "C", "TNAME",
        "CU", "FL", "SA", "IC", "MP", "MI", "MF", "MR", "MC", "MT", "ME",
        "MH", "SM",
    )

    #: The pointer columns, in the file's order.
    POINTERS: Tuple[str, ...] = (
        "CU", "FL", "SA", "IC", "MP", "MI", "MF", "MR", "MC", "MT", "ME",
        "MH", "SM",
    )

    @property
    def name(self) -> str:
        return str(self.get("TNAME", "")).strip()

    @property
    def treatment_number(self) -> int:
        """``N``: which treatment this row belongs to.

        A sequence experiment repeats it for every component of the
        rotation, so it identifies the rotation and not the row.
        """
        return int(self.get("N", self.number) or self.number)

    @property
    def season(self) -> int:
        """``R``: which season of the rotation this row is.

        1 for an experiment that is not a sequence, which is every
        treatment of an ordinary X file.
        """
        return int(self.get("R", 1) or 1)

    def points_at(self, pointer: str) -> int:
        """The level this treatment points at, or 0 for none."""
        if pointer not in self.POINTERS:
            raise UnknownColumn(
                f"{pointer!r} is not a treatment pointer;"
                f" they are {list(self.POINTERS)}"
            )
        return int(self.get(pointer, 0) or 0)

    def uses(self, pointer: str) -> bool:
        return self.points_at(pointer) != 0


# --- the soil and the weather, which are files of their own ----------------


@dataclass(frozen=True)
class SoilSiteLevel(Level):
    """The whole-profile properties of a ``.SOL`` entry.

    Three rulers' worth, as one level: the ``*`` line that introduces the
    profile, ``@SITE``, and ``@ SCOM``. Together they are the soil's site
    properties, which is how ``dssat_soil_site`` holds them.
    """

    SECTION: str = "*SOILS"
    COLUMNS: Tuple[str, ...] = (
        "ID_SOIL", "SL_SOURCE", "SLTX", "SLDP", "SL_NAME",
        "SITE", "COUNTRY", "LAT", "LONG", "SCS FAMILY",
        "SCOM", "SALB", "SLU1", "SLDR", "SLRO", "SLNF", "SLPF",
        "SMHB", "SMPX", "SMKE",
    )


@dataclass(frozen=True)
class SoilLayerLevel(Level):
    """One layer of a ``.SOL`` profile. ``number`` is its depth order."""

    SECTION: str = "*SOILS"
    COLUMNS: Tuple[str, ...] = (
        "SLB", "SLMH", "SLLL", "SDUL", "SSAT", "SRGF", "SSKS", "SBDM",
        "SLOC", "SLCL", "SLSI", "SLCF", "SLNI", "SLHW", "SLHB", "SCEC",
        "SADC",
    )


@dataclass(frozen=True)
class WeatherStationLevel(Level):
    """The header of a ``.WTH``: where the station is and how it measured.

    ``WNDHT`` is the one that matters most: the height the wind was
    measured at, which STICS calls ``zr``, and whose dictionary default
    sits below a maize canopy.
    """

    SECTION: str = "@ INSI"
    COLUMNS: Tuple[str, ...] = (
        "INSI", "LAT", "LONG", "ELEV", "TAV", "AMP", "REFHT", "WNDHT",
    )


@dataclass(frozen=True)
class SoilProfile:
    """One profile of a ``.SOL`` file, keyed by its ``ID_SOIL``.

    Shared between experiments on purpose: a DSSAT soil id is already
    namespaced by institute and site, and two experiments at one site use
    the same profile. See the architecture, section 11.
    """

    code: str
    site: Level
    layers: Tuple[Level, ...]
    source_file: str = ""

    def read_columns(self) -> Tuple[Tuple[str, str], ...]:
        own = self.site.read_columns()
        for layer in self.layers:
            own += layer.read_columns()
        return own


@dataclass(frozen=True)
class WeatherDay:
    """One daily row of a ``.WTH``.

    Deliberately **not** a mapping of
    :class:`~modfilegen.Importer.provenance.Sourced` values -- but not
    because a weather row crosses unchanged. It does not: ``WIND`` is
    km/day against ``RaClimateD.wind`` in m/s, ``DATE`` is ``yyddd``
    against a real date, and ``DEWP`` is derived from ``Tdewmin`` and
    ``Tdewmax`` on the way out (architecture, section 7).

    The reason is that the provenance of a weather value is *computable*
    and carries no information a ``Sourced`` would add. Every day of a
    series goes through the same handful of rules, in the same columns, with
    no level and no layout that varies from row to row, so ``(file, line,
    column)`` -- which :attr:`line` and the series' header already give --
    is the whole of it. An X-file field is the opposite case: its section,
    its level and its column all vary, which is why those are ``Sourced``.

    The conversions are still recorded, once per series rather than once
    per day, through
    :meth:`~modfilegen.Importer.provenance.Ledger.record_bulk`. 582 783
    daily rows over the corpus is a size at which per-value entries would
    make the ledger unreadable and tell nobody anything.
    """

    date: str
    line: int
    values: Mapping[str, Optional[float]] = field(default_factory=dict)


@dataclass(frozen=True)
class WeatherSeries:
    """One station: its header, and every day of it.

    Every day attached to the experiment is imported, whatever the
    simulated window -- a station is a measured record, and it is shared
    between experiments, so importing only the simulated years would make
    it mean something different depending on the import order
    (architecture, section 12).
    """

    station: str
    header: Level
    days: Tuple[WeatherDay, ...]
    source_files: Tuple[str, ...] = ()
    #: Daily values the file wrote and no reader could turn into a number,
    #: as ``"file:line COLUMN = raw"``. Kept rather than raised, because
    #: one bad cell must not lose twenty years of weather, and reported
    #: rather than dropped, because a silent loss is the thing this import
    #: exists to prevent. The corpus has a handful: an elevation written
    #: ``-99m``, a longitude ``16.0E``, a wind direction ``WSW``.
    problems: Tuple[str, ...] = ()

    @property
    def years(self) -> Tuple[int, ...]:
        seen = []
        for day in self.days:
            year = day.date[:2]
            if year not in seen:
                seen.append(year)
        return tuple(int(year) for year in seen)

    def read_columns(self) -> Tuple[Tuple[str, str], ...]:
        return self.header.read_columns()


# --- the experiment --------------------------------------------------------


@dataclass(frozen=True)
class Experiment:
    """Everything one X file and its companions hold.

    ``code`` is the identity the mapping uses: ``<stem><crop>`` from the
    *file name*, upper case -- ``BRPI0202`` + ``MZ``. Not
    ``declared_code``, which is what ``*EXP.DETAILS`` says and which five
    files of ``dssat-csm-data`` get wrong, four of them colliding with
    another experiment (architecture, section 11). The declared code is
    carried as data so that the mismatch can be reported.
    """

    code: str
    crop: str
    source_file: str
    declared_code: Optional[str] = None
    title: Optional[str] = None
    general: Optional[GeneralInformation] = None

    treatments: Tuple[Treatment, ...] = ()
    cultivars: Mapping[int, Cultivar] = field(default_factory=dict)
    fields_: Mapping[int, FieldLevel] = field(default_factory=dict)
    soil_analyses: Mapping[int, SoilAnalysisLevel] = field(default_factory=dict)
    initial_conditions: Mapping[int, InitialConditionLevel] = field(default_factory=dict)
    planting: Mapping[int, PlantingLevel] = field(default_factory=dict)
    irrigation: Mapping[int, IrrigationLevel] = field(default_factory=dict)
    fertilisers: Mapping[int, FertiliserLevel] = field(default_factory=dict)
    residues: Mapping[int, ResidueLevel] = field(default_factory=dict)
    chemicals: Mapping[int, ChemicalLevel] = field(default_factory=dict)
    tillage: Mapping[int, TillageLevel] = field(default_factory=dict)
    environment: Mapping[int, EnvironmentLevel] = field(default_factory=dict)
    harvest: Mapping[int, HarvestLevel] = field(default_factory=dict)
    simulation_controls: Mapping[int, SimulationControlLevel] = field(default_factory=dict)

    soils: Mapping[str, SoilProfile] = field(default_factory=dict)
    weather: Mapping[str, WeatherSeries] = field(default_factory=dict)

    #: Which pointer of a treatment selects which section mapping.
    SECTION_OF_POINTER: Mapping[str, str] = field(
        default_factory=lambda: {
            "CU": "cultivars",
            "FL": "fields_",
            "SA": "soil_analyses",
            "IC": "initial_conditions",
            "MP": "planting",
            "MI": "irrigation",
            "MF": "fertilisers",
            "MR": "residues",
            "MC": "chemicals",
            "MT": "tillage",
            "ME": "environment",
            "MH": "harvest",
            "SM": "simulation_controls",
        },
        repr=False,
    )

    def rotations(self) -> "Mapping[int, Tuple[Treatment, ...]]":
        """``{treatment number: its components, in season order}``.

        One entry per treatment. An ordinary X file gives one component
        each -- eight treatments of one season for ``BRPI0202`` -- and a
        sequence gives the rotation: ``MSKB8901`` is one treatment of nine
        seasons, maize and soybean alternating with fallow.

        This is the shape ``CropManagement`` wants: one ``idMangt`` with a
        row per ``SeasonOrder``, which is what the successive converter
        reads and what the fixture's ``ROT_MAIZE_PEANUT_3Y`` looks like.
        """
        grouped: Dict[int, List[Treatment]] = {}
        for treatment in self.treatments:
            grouped.setdefault(treatment.treatment_number, []).append(
                treatment
            )
        return {
            number: tuple(sorted(components, key=lambda row: row.season))
            for number, components in sorted(grouped.items())
        }

    @property
    def is_sequence(self) -> bool:
        """Whether any treatment runs more than one season."""
        return any(
            len(components) > 1
            for components in self.rotations().values()
        )

    @property
    def declared_code_disagrees(self) -> bool:
        """Whether ``*EXP.DETAILS`` disagrees with the file name.

        True for five files of ``dssat-csm-data``, because a file copied to
        start a new experiment keeps the original's header. Reported, never
        preferred.
        """
        return (
            self.declared_code is not None
            and self.declared_code.upper() != self.code.upper()
        )

    def level_for(self, treatment: Treatment, pointer: str) -> Optional[Level]:
        """The level ``treatment`` points at through ``pointer``.

        ``None`` when the treatment uses no level for that section, which
        is what a ``0`` in the vector means. A pointer naming a level the
        file does not define is a defect of the file and raises, because
        importing it would silently drop a section.
        """
        number = treatment.points_at(pointer)
        if number == 0:
            return None
        section = self.SECTION_OF_POINTER[pointer]
        levels: Mapping[int, Level] = getattr(self, section)
        try:
            return levels[number]
        except KeyError:
            raise KeyError(
                f"treatment {treatment.get('N', treatment.number)}"
                f" points at {pointer} level {number}, which {self.code}"
                f" does not define (it has {sorted(levels)})"
            ) from None

    def read_columns(self) -> Tuple[Tuple[str, str], ...]:
        """Every ``(section, column)`` any parser read, for the coverage
        report. A column in here and in no declared state fails the
        import."""
        own: Tuple[Tuple[str, str], ...] = ()
        if self.general is not None:
            own += self.general.read_columns()
        for treatment in self.treatments:
            own += treatment.read_columns()
        for section in self.SECTION_OF_POINTER.values():
            for level in getattr(self, section).values():
                own += level.read_columns()
        for soil in self.soils.values():
            own += soil.read_columns()
        for series in self.weather.values():
            own += series.read_columns()
        seen: Dict[Tuple[str, str], None] = {}
        for pair in own:
            seen.setdefault(pair, None)
        return tuple(seen)
