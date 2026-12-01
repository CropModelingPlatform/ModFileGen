"""``*_tec.xml`` read back into the dated operations of a management.

A technical file is organised into ``<formalisme>`` groups -- sowing,
irrigation, fertilisation, soil tillage, supply of organic residues,
harvest, special techniques -- and the dated ones each hold a ``<ta>``
table whose rows are ``<intervention>`` elements of ``<colonne nom=..>``.

Note the shape, because it is not the soil's. In ``sols.xml`` a
``<tableau>`` *is* one row; here the ``<ta>`` is the table and its
``<intervention>`` children are the rows, so reading the columns of a
``<ta>`` in one pass would flatten sixteen irrigations into one.

Two things in the corpus have to be read rather than assumed.

**The date column is a day of year or a sum of degree-days**, and an
option says which: ``codedateappH2O`` for irrigation and
``codedateappN`` for fertilisation, where ``choix="1"`` means "in sum of
upvt" and ``choix="2"`` means "in julian days". All 48 technical files
of JavaSTICS' ``example`` use julian days, so the other mode is refused
by name rather than read as a day -- a degree-day sum stored as a day of
year would place an irrigation at day 1 200.

**The irrigation date column is spelled two ways.** 43 files of that
workspace write ``julapI_or_sum_upvt`` with a capital I and 5 write
``julapl_or_sum_upvt`` with a lower-case L. Accepting only one spelling
would drop every irrigation of the other five in silence.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET

from modfilegen.Importer.SticsImporter.parameters import (
    Block,
    parse_document,
    read_block,
)

__all__ = [
    "FAMILIES",
    "DATE_COLUMNS",
    "DATE_MODE",
    "Intervention",
    "Family",
    "SticsTechnical",
    "read_technical",
]


@dataclass(frozen=True)
class _Family:
    """One dated family: where it lives, and what dates it."""

    formalisme: str
    table: str
    date_columns: Tuple[str, ...]
    date_mode_option: Optional[str]


#: The dated families, by the MasterInput operation they become. ``None``
#: for a date mode means the family has no option and is always dated in
#: days.
FAMILIES: Dict[str, _Family] = {
    "irrigation": _Family(
        "irrigation", "water inputs",
        # A capital I in 43 files of the example workspace and a
        # lower-case L in 5. Both are the same column.
        ("julapI_or_sum_upvt", "julapl_or_sum_upvt"),
        "codedateappH2O",
    ),
    "fertilisation": _Family(
        "fertilisation", "mineral nitrogen inputs",
        ("julapN_or_sum_upvt",),
        "codedateappN",
    ),
    "tillage": _Family("soil tillage", "interventions", ("jultrav",), None),
    "residues": _Family(
        "supply of organic residues", "interventions", ("julres",), None),
    "cutting": _Family(
        "special techniques", "cutting management",
        ("julfauche", "tempfauche"), None),
    "thinning": _Family(
        "special techniques", "thinning management", ("juleclair",), None),
}

#: The date columns of every family, for a reader that only needs to
#: know whether a column is the date.
DATE_COLUMNS: Tuple[str, ...] = tuple(
    column for family in FAMILIES.values() for column in family.date_columns
)

#: What each ``choix`` of a date-mode option means.
DATE_MODE = {"1": "sum of upvt", "2": "julian days"}


@dataclass(frozen=True)
class Intervention:
    """One dated operation: its day, and the rest of its row."""

    day: Optional[int]
    values: Dict[str, str] = field(default_factory=dict)

    def number(self, column: str) -> Optional[float]:
        raw = self.values.get(column)
        if raw is None or not raw.strip():
            return None
        try:
            return float(raw)
        except ValueError:
            return None


@dataclass(frozen=True)
class Family:
    """The operations of one family, and the option that dated them."""

    name: str
    date_column: Optional[str]
    date_mode: Optional[str]
    interventions: Tuple[Intervention, ...] = ()
    columns: Tuple[str, ...] = ()


@dataclass(frozen=True)
class SticsTechnical:
    """One ``*_tec.xml``: its scalars, its options and its operations."""

    source_file: str
    params: Dict[str, str]
    options: Dict[str, str]
    families: Dict[str, Family]
    #: The whole file as a :class:`Block`, which carries the bounds each
    #: parameter declares for itself -- the only way a STICS file says
    #: "not set".
    block: Optional[Block] = None
    problems: Tuple[str, ...] = ()

    @property
    def sowing_day(self) -> Optional[int]:
        """``iplt0``, the day the crop goes in, which dates everything else.

        ``None`` where the file says it was never sown. ``iplt0``
        declares ``min="1" max="731"`` and 11 technical files of
        JavaSTICS' ``example`` carry ``999``, outside its own range --
        bare soil, the same way ``CsurNsol`` writes a ratio nobody
        entered. Taken at face value it would sow a crop on day 999.

        MasterInput stores an operation as an offset from sowing, so a
        season with none has nothing to count from, and the mapping
        treats it as STICS does: bare soil for the whole window.
        """
        value = self.block.within_bounds("iplt0")
        return None if value is None else int(value)

    @property
    def variety_index(self) -> Optional[int]:
        """``variete``, which picks a variety of the plant file by position.

        An integer and not a name: 1 to 4 across JavaSTICS' ``example``,
        and the parameter declares ``min="1" max="200"``. What it points
        at lives in the plant file.
        """
        return self.params_integer("variete")

    def params_number(self, name: str) -> Optional[float]:
        raw = self.params.get(name)
        if raw is None or not raw.strip():
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    def params_integer(self, name: str) -> Optional[int]:
        value = self.params_number(name)
        return None if value is None else int(value)

    def operations(self, family: str) -> Tuple[Intervention, ...]:
        found = self.families.get(family)
        return found.interventions if found else ()


def _rows(table: ET.Element) -> Tuple[Tuple[str, ...], Tuple[Dict[str, str], ...]]:
    """A ``<ta>``'s declared columns and its ``<intervention>`` rows."""
    header = table.find("ta_entete")
    columns = tuple(
        column.get("nom") for column in (header.iter("colonne") if header is not None else ())
        if column.get("nom")
    )
    rows = []
    for intervention in table.findall("intervention"):
        values = {
            column.get("nom"): (column.text or "").strip()
            for column in intervention.findall("colonne")
            if column.get("nom")
        }
        if values:
            rows.append(values)
    return columns, tuple(rows)


def _find_table(root: ET.Element, formalisme: str, table: str) -> Optional[ET.Element]:
    for group in root.iter("formalisme"):
        if (group.get("nom") or "").strip() != formalisme:
            continue
        for candidate in group.iter("ta"):
            if (candidate.get("nom") or "").strip() == table:
                return candidate
    return None


def read_technical(path) -> SticsTechnical:
    """Read one ``*_tec.xml`` into its scalars and its dated families."""
    source = Path(path)
    root = parse_document(source, "fichiertec")
    block = read_block(root, name=source.stem)
    options = block.options
    problems: List[str] = []
    families: Dict[str, Family] = {}

    for name, definition in FAMILIES.items():
        table = _find_table(root, definition.formalisme, definition.table)
        if table is None:
            continue
        columns, rows = _rows(table)
        date_column = next(
            (column for column in definition.date_columns if column in columns),
            None,
        )
        if rows and date_column is None:
            problems.append(
                f"{name}: none of {list(definition.date_columns)} is a column"
                f" of its table, which has {list(columns)}"
            )
        mode = None
        if definition.date_mode_option is not None:
            choice = options.get(definition.date_mode_option)
            mode = DATE_MODE.get(choice or "")
            if rows and mode is None:
                problems.append(
                    f"{name}: {definition.date_mode_option} is"
                    f" {choice!r}, which is neither of"
                    f" {sorted(DATE_MODE.values())}"
                )
            elif rows and mode != "julian days":
                problems.append(
                    f"{name}: dated in {mode}, not in julian days -- a sum of"
                    " degree-days stored as a day of year would place the"
                    " operation at day 1200"
                )

        interventions: List[Intervention] = []
        for position, values in enumerate(rows, start=1):
            day: Optional[int] = None
            if date_column is not None and mode in (None, "julian days"):
                raw = values.get(date_column)
                try:
                    day = int(float(raw)) if raw else None
                except ValueError:
                    problems.append(
                        f"{name} intervention {position}: {date_column} ="
                        f" {raw!r}"
                    )
            interventions.append(Intervention(day=day, values=values))

        families[name] = Family(
            name=name,
            date_column=date_column,
            date_mode=mode,
            interventions=tuple(interventions),
            columns=columns,
        )

    return SticsTechnical(
        source_file=str(source),
        params=block.params,
        options=options,
        families=families,
        block=block,
        problems=tuple(problems),
    )
