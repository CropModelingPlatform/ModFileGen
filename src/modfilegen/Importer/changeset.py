"""What an import produces: rows to write, and nothing written yet.

The contract between the mapping and the repository. The mapping builds a
:class:`ChangeSet` and never touches a connection; the repository writes one
in a single transaction and knows nothing about DSSAT. That separation is
what makes an import either land whole or not land at all -- a partial
experiment would compare as a difference, and the difference would be ours
(``docs/dssat_import_architecture.md`` sections 2 and 3).

A :class:`ChangeSet` is immutable. :class:`ChangeSetBuilder` accumulates
one, validating as it goes, and :meth:`ChangeSetBuilder.build` freezes it.
The ledger travels inside, so the repository records what it wrote against
the ledger it was handed rather than building another.

This module is model-neutral: a STICS import produces the same type.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from modfilegen.Importer.provenance import (
    Conversion,
    Ledger,
    Sourced,
)

__all__ = [
    "OverrideLevel",
    "Row",
    "OverrideRow",
    "ChangeSet",
    "ChangeSetBuilder",
]


class OverrideLevel(Enum):
    """The five override tables, with the columns that qualify a row.

    The grain of each one is a real decision recorded in the migrations:
    a soil with an optional layer, a crop-season, a point, an operation,
    a set of initial conditions. ``value`` is the table; ``keys`` is what
    identifies a row besides ``(Model, TargetTable, Parameter)``.
    """

    SOIL = "SoilParameterOverrides"
    CROP_SEASON = "CropManagementParameterOverrides"
    POINT = "PointParameterOverrides"
    OPERATION = "OperationParameterOverrides"
    INITIAL_CONDITIONS = "InitialConditionsParameterOverrides"

    @property
    def keys(self) -> Tuple[str, ...]:
        return _OVERRIDE_KEYS[self]


_OVERRIDE_KEYS: Dict["OverrideLevel", Tuple[str, ...]] = {
    OverrideLevel.SOIL: ("IdSoil", "NumLayer"),
    OverrideLevel.CROP_SEASON: ("idMangt", "SeasonOrder", "PlantOrder"),
    OverrideLevel.POINT: ("idPoint",),
    OverrideLevel.OPERATION: ("idOperation",),
    OverrideLevel.INITIAL_CONDITIONS: ("idIni",),
}


@dataclass(frozen=True)
class Row:
    """One row of one ``MasterInput`` table, not yet written.

    ``key`` names the columns that identify it, so the repository can
    refuse a duplicate or honour ``--replace`` without knowing the schema,
    and so a shared entity -- a soil, a station -- can be compared against
    what the database already holds rather than overwritten (architecture,
    section 11).
    """

    table: str
    values: Mapping[str, Any]
    key: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        missing = [column for column in self.key if column not in self.values]
        if missing:
            raise ValueError(
                f"{self.table} row names {missing} as key columns but does"
                f" not carry them; it has {sorted(self.values)}"
            )

    def identity(self) -> Tuple[Any, ...]:
        """The values of the key columns, in the order ``key`` gives."""
        return tuple(self.values[column] for column in self.key)

    def differs_from(self, existing: Mapping[str, Any]) -> Tuple[str, ...]:
        """The columns whose value disagrees with ``existing``.

        What the repository reports when a shared row is already present:
        the message names the id *and* the fields that differ, because
        "this soil already exists" is not actionable and "its SLLL differs"
        is.
        """
        differing = []
        for column, value in self.values.items():
            if column not in existing:
                continue
            if _unequal(value, existing[column]):
                differing.append(column)
        return tuple(differing)


def _unequal(left: Any, right: Any) -> bool:
    """Whether two stored values disagree, numbers compared as numbers.

    SQLite is loose about types -- a REAL column can hold the string
    ``"7"`` -- so a textual comparison would report differences that are
    not any.
    """
    if left is None or right is None:
        return left is not right
    try:
        return float(left) != float(right)
    except (TypeError, ValueError):
        return str(left).strip() != str(right).strip()


@dataclass(frozen=True)
class OverrideRow:
    """One override, which is a delta and not a value.

    ``parameter`` is the **ModelsDictionary ``Champ``**, never the name the
    model's file uses: ``ROWSPC`` and not ``PLRS``, ``PLTPOP`` and not
    ``PPOE``, ``IRRCOD`` and not ``IROP``, ``PRCROP`` and not ``PCR``. The
    writer translates; the database stores the Champ, and
    ``ParameterResolver`` refuses a row that names the file's spelling.

    A row exists only because the value differs from the resolved
    dictionary default -- that decision belongs to ``defaults.py`` and is
    made before this row is built.
    """

    level: OverrideLevel
    model: str
    target_table: str
    parameter: str
    value: Any
    qualifiers: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        missing = [name for name in self.level.keys if name not in self.qualifiers]
        # NumLayer defaults to 0, the whole profile, as the migration does.
        missing = [name for name in missing if name != "NumLayer"]
        if missing:
            raise ValueError(
                f"an override of {self.level.value} must say {missing};"
                f" it was given {sorted(self.qualifiers)}"
            )
        unknown = [
            name for name in self.qualifiers if name not in self.level.keys
        ]
        if unknown:
            raise ValueError(
                f"{self.level.value} is not qualified by {sorted(unknown)};"
                f" its keys are {list(self.level.keys)}"
            )

    def as_row(self) -> Row:
        """The override as a plain row of its own table."""
        values: Dict[str, Any] = {
            "Model": self.model,
            "TargetTable": self.target_table,
            "Parameter": self.parameter,
            "Value": self.value,
        }
        for name in self.level.keys:
            if name == "NumLayer":
                values[name] = self.qualifiers.get(name, 0)
            else:
                values[name] = self.qualifiers[name]
        return Row(
            table=self.level.value,
            values=values,
            key=("Model", "TargetTable", "Parameter") + self.level.keys,
        )


@dataclass(frozen=True)
class ChangeSet:
    """One experiment, ready to be written and not written.

    ``rows`` keeps the order the mapping produced, which the repository
    writes in: a referenced row before the row that references it.
    """

    experiment: str
    rows: Tuple[Row, ...] = ()
    overrides: Tuple[OverrideRow, ...] = ()
    ledger: Optional[Ledger] = None
    #: Rows that may already exist, shared with other experiments: soils,
    #: stations, weather. Compared rather than overwritten.
    shared_tables: Tuple[str, ...] = (
        "Soil", "SoilLayers", "Coordinates", "Coordinate_years", "RAclimateD",
    )

    def tables(self) -> Tuple[str, ...]:
        """The tables touched, in the order they are first written."""
        seen: Dict[str, None] = {}
        for row in self.rows:
            seen.setdefault(row.table, None)
        for override in self.overrides:
            seen.setdefault(override.level.value, None)
        return tuple(seen)

    def rows_of(self, table: str) -> Tuple[Row, ...]:
        return tuple(row for row in self.rows if row.table == table)

    def all_rows(self) -> Tuple[Row, ...]:
        """Every row, the overrides turned into rows of their own tables."""
        return self.rows + tuple(
            override.as_row() for override in self.overrides
        )

    def is_shared(self, table: str) -> bool:
        return table in self.shared_tables

    def __len__(self) -> int:
        return len(self.rows) + len(self.overrides)


class ChangeSetBuilder:
    """Accumulates a :class:`ChangeSet`, refusing what cannot be written.

    Two refusals matter, and both are cheaper here than in the database:
    a row whose identity collides with another row of the same import, and
    an override of a level the import has no key for. Both would otherwise
    surface as a constraint error in the middle of a transaction, naming a
    table instead of a rule.
    """

    def __init__(self, experiment: str, ledger: Optional[Ledger] = None):
        self.experiment = experiment
        self.ledger = ledger if ledger is not None else Ledger(experiment)
        self._rows: List[Row] = []
        self._overrides: List[OverrideRow] = []
        self._overrides_seen: Dict[Tuple[Any, ...], OverrideRow] = {}
        self._seen: Dict[Tuple[str, Tuple[Any, ...]], Row] = {}

    # --- rows --------------------------------------------------------------

    def add_row(
        self,
        table: str,
        values: Mapping[str, Any],
        key: Sequence[str] = (),
        rule: Optional[str] = None,
        sources: Optional[Mapping[str, Sourced[Any]]] = None,
    ) -> Row:
        """Add a row, and record its sourced columns in the ledger.

        ``sources`` maps a column to the value it came from, so a column
        whose provenance matters is traceable without making every column
        a ``Sourced``: an id the import invented has no origin, and
        pretending otherwise would be a lie in the ledger.
        """
        row = Row(table=table, values=dict(values), key=tuple(key))
        if row.key:
            identity = (table, row.identity())
            if identity in self._seen:
                raise ValueError(
                    f"{table} {row.identity()} is produced twice by the"
                    f" import of {self.experiment}; identity.py must give"
                    " distinct ids, or the mapping is visiting a level twice"
                )
            self._seen[identity] = row
        self._rows.append(row)
        if rule and sources:
            for column, value in sources.items():
                self.ledger.record(
                    rule=rule, target=f"{table}.{column}", value=value
                )
        return row

    # --- overrides ---------------------------------------------------------

    def add_override(
        self,
        level: OverrideLevel,
        target_table: str,
        parameter: str,
        value: Sourced[Any],
        model: str = "dssat",
        rule: Optional[str] = None,
        conversion: Conversion = Conversion.DIRECT,
        inverts: Optional[str] = None,
        **qualifiers: Any,
    ) -> OverrideRow:
        """Add an override, recording the Champ it names and its origin.

        ``value`` is a :class:`~modfilegen.Importer.provenance.Sourced`,
        not a bare value: an override that cannot say where it came from is
        exactly the row nobody can audit three years later.
        """
        override = OverrideRow(
            level=level,
            model=model,
            target_table=target_table,
            parameter=parameter,
            value=value.value,
            qualifiers=dict(qualifiers),
        )
        # The same override reached twice is normal: several treatments
        # share a level, so treatments 5 to 8 of BRPI0202 all point at
        # irrigation level 1 and all thirty of its applications are
        # visited four times. An identical repetition is one row; a
        # repetition carrying a *different* value is a real collision and
        # says so, because one of the two would silently win.
        identity = override.as_row().identity()
        previous = self._overrides_seen.get(identity)
        if previous is not None:
            if _unequal(previous.value, override.value):
                raise ValueError(
                    f"{level.value} {identity} is produced twice by the"
                    f" import of {self.experiment}, with {previous.value!r}"
                    f" and then {override.value!r}; one would silently win"
                )
            return previous
        self._overrides_seen[identity] = override
        self._overrides.append(override)
        self.ledger.record(
            rule=rule or f"{target_table}.{parameter.casefold()}",
            target=level.value,
            parameter=parameter,
            value=value,
            conversion=conversion,
            inverts=inverts,
        )
        return override

    # --- finishing ---------------------------------------------------------

    def build(self, read_columns: Iterable[Tuple[str, str]] = ()) -> ChangeSet:
        """Freeze the change set, after the coverage check.

        ``read_columns`` is what the parsers saw. A column read and never
        declared refuses the import here, before anything is written --
        which is the rule that makes a quietly incomplete section parser
        impossible (architecture, section 5).
        """
        undeclared = self.ledger.undeclared(read_columns)
        if undeclared:
            raise ValueError(
                f"the import of {self.experiment} read columns it never"
                " declared, so nobody can tell whether they were mapped,"
                " equal to a default, absent or dropped: "
                + ", ".join(undeclared)
            )
        return ChangeSet(
            experiment=self.experiment,
            rows=tuple(self._rows),
            overrides=tuple(self._overrides),
            ledger=self.ledger,
        )
