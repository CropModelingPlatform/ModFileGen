"""Where an imported value came from, and what became of it.

Two halves, and the second is the one that is easy to forget.

The **ledger** records every value that reached the database: the rule that
put it there, the target, the raw text, the converted value and the line of
the file it was read from. When a round trip reports that a yield differs,
the ledger is what turns "a number moved" into "this rule, from this line".

The **coverage report** records every column that was *read*, including the
ones that went nowhere. The ledger alone cannot do that: a field nobody
mapped leaves no entry, and silence is exactly what this import exists to
abolish. So a column must be declared in one of four states, and
:meth:`Ledger.undeclared` is what an import calls before committing --
a column in no state is a defect, not an omission.

See ``docs/dssat_import_architecture.md`` section 5 for the reasoning and
section 7 for the conversion classes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Dict, Generic, Iterable, Iterator, List, Optional, Tuple, TypeVar

T = TypeVar("T")

__all__ = [
    "Origin",
    "Sourced",
    "sourced",
    "derived",
    "Conversion",
    "Coverage",
    "LedgerEntry",
    "CoverageEntry",
    "Ledger",
]


@dataclass(frozen=True)
class Origin:
    """One place in one file: enough to point a reader at it.

    ``level`` is the DSSAT level number the row belongs to -- the ``MP`` of
    a planting row, the ``IC`` of an initial-conditions row -- because a
    section holds several and the line number alone does not say which.
    """

    file: str
    line: int
    section: Optional[str] = None
    column: Optional[str] = None
    level: Optional[int] = None

    def __str__(self) -> str:
        where = f"{self.file}:{self.line}"
        if self.section:
            where += f" {self.section}"
        if self.column:
            where += f" {self.column}"
        if self.level is not None:
            where += f" lvl {self.level}"
        return where


@dataclass(frozen=True)
class Sourced(Generic[T]):
    """A value and its origin, carried together from the parser to the row.

    ``raw`` is the text as the file holds it, spaces included. It is kept
    because a conversion that goes wrong is diagnosed by comparing the raw
    text with the written value, and because ``-99`` and a blank field are
    both absent but not the same thing to a reader.

    ``origins`` is a tuple, not one origin: a value the mapping derived
    from several fields -- an irrigation offset, which is a date minus a
    sowing date -- comes from all of them.
    """

    value: T
    raw: str
    origins: Tuple[Origin, ...]

    @property
    def origin(self) -> Origin:
        """The first origin. Most values have exactly one."""
        return self.origins[0]

    @property
    def absent(self) -> bool:
        """Whether the file said nothing: a blank field, or ``-99``."""
        return self.value is None

    def where(self) -> str:
        return " + ".join(str(origin) for origin in self.origins)

    def with_value(self, value: Any, raw: Optional[str] = None) -> "Sourced[Any]":
        """The same provenance, carrying a converted value.

        Used by every inverse in ``conversions.py``: the arithmetic changes
        the value and must not change where it came from.
        """
        return replace(self, value=value, raw=self.raw if raw is None else raw)


def sourced(value: T, raw: str, origin: Origin) -> Sourced[T]:
    """A value read from one place."""
    return Sourced(value=value, raw=raw, origins=(origin,))


def derived(value: Any, *parts: Sourced[Any], raw: Optional[str] = None) -> Sourced[Any]:
    """A value computed from several sourced values, keeping all origins.

    The origins are concatenated in the order given and de-duplicated, so
    a rule reading the same field twice does not report it twice.
    """
    if not parts:
        raise ValueError("a derived value needs at least one source")
    origins: List[Origin] = []
    for part in parts:
        for origin in part.origins:
            if origin not in origins:
                origins.append(origin)
    if raw is None:
        raw = " | ".join(part.raw for part in parts)
    return Sourced(value=value, raw=raw, origins=tuple(origins))


class Conversion(Enum):
    """How a value crossed from the model's file into ``MasterInput``.

    The classes of section 7 of the architecture. ``NOT_INVERTIBLE`` is not
    a failure: it is a loss of representation and not of behaviour, and it
    is recorded so that a reader of an imported database knows a value was
    derived rather than measured.
    """

    DIRECT = "direct"
    INVERTIBLE = "invertible"
    WITH_CONTEXT = "invertible-with-context"
    NOT_INVERTIBLE = "not-invertible"


class Coverage(Enum):
    """What became of a column that was read.

    Every column of every parsed section must end in one of these. A column
    in none of them fails the import, which is what makes it impossible to
    add a section parser that quietly ignores half of it.
    """

    MAPPED = "mapped"
    EQUAL_TO_DEFAULT = "equal-to-default"
    NOT_APPLICABLE = "not-applicable"
    DROPPED = "dropped"


@dataclass(frozen=True)
class LedgerEntry:
    """One value written, and why.

    ``rule`` is a stable identifier of the mapping decision --
    ``planting.ppoe``, ``weather.wndht`` -- not of the value. A difference
    is then attributable to a rule, and a fix can be written as a test
    against that rule.
    """

    experiment: str
    rule: str
    target: str
    parameter: Optional[str]
    raw: str
    written: Any
    origins: Tuple[Origin, ...]
    conversion: Conversion = Conversion.DIRECT
    inverts: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "experiment": self.experiment,
            "rule": self.rule,
            "target": self.target,
            "parameter": self.parameter,
            "raw": self.raw,
            "written": self.written,
            "origin": " + ".join(str(origin) for origin in self.origins),
            "conversion": self.conversion.value,
            "inverts": self.inverts,
        }


@dataclass(frozen=True)
class CoverageEntry:
    """One column of one section, and what became of it."""

    experiment: str
    section: str
    column: str
    state: Coverage
    reason: Optional[str] = None
    level: Optional[int] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "experiment": self.experiment,
            "section": self.section,
            "column": self.column,
            "state": self.state.value,
            "reason": self.reason,
            "level": self.level,
        }


@dataclass
class Ledger:
    """The provenance of one import: what was written, and what was read.

    Mutable on purpose -- it is built as the mapping runs -- but it is
    carried inside an otherwise immutable :class:`~modfilegen.Importer.changeset.ChangeSet`,
    so a stage that receives a ``ChangeSet`` records against the ledger it
    was handed rather than building another.
    """

    experiment: str
    entries: List[LedgerEntry] = field(default_factory=list)
    coverage: List[CoverageEntry] = field(default_factory=list)

    def record(
        self,
        rule: str,
        target: str,
        value: Sourced[Any],
        parameter: Optional[str] = None,
        conversion: Conversion = Conversion.DIRECT,
        inverts: Optional[str] = None,
    ) -> LedgerEntry:
        """Record a written value. Returns the entry, for a caller's test."""
        entry = LedgerEntry(
            experiment=self.experiment,
            rule=rule,
            target=target,
            parameter=parameter,
            raw=value.raw,
            written=value.value,
            origins=value.origins,
            conversion=conversion,
            inverts=inverts,
        )
        self.entries.append(entry)
        return entry

    def record_bulk(
        self,
        rule: str,
        target: str,
        rows: int,
        origin: Origin,
        last_line: Optional[int] = None,
        parameter: Optional[str] = None,
        conversion: Conversion = Conversion.DIRECT,
        inverts: Optional[str] = None,
    ) -> LedgerEntry:
        """Record one rule applied to many rows, as a single entry.

        For the weather, where a conversion -- ``WIND`` from km/day to m/s,
        ``DATE`` from ``yyddd`` -- runs on every day of a series. Recording
        it per day would add 582 783 entries over the corpus and say
        nothing a reader could use; recording it once, with the row count
        and the line range, says exactly as much.

        ``written`` is the row count, and ``raw`` the range of lines, so an
        entry of this kind is recognisable as a bulk one rather than
        looking like a value.
        """
        span = f"lines {origin.line}" + (
            f"-{last_line}" if last_line is not None else ""
        )
        entry = LedgerEntry(
            experiment=self.experiment,
            rule=rule,
            target=target,
            parameter=parameter,
            raw=f"{rows} rows, {span}",
            written=rows,
            origins=(origin,),
            conversion=conversion,
            inverts=inverts,
        )
        self.entries.append(entry)
        return entry

    def declare(
        self,
        section: str,
        column: str,
        state: Coverage,
        reason: Optional[str] = None,
        level: Optional[int] = None,
    ) -> CoverageEntry:
        """Declare what became of one column of one section."""
        if state is Coverage.DROPPED and not reason:
            raise ValueError(
                f"{section}.{column} is declared dropped without a reason;"
                " a column discarded on purpose says why"
            )
        entry = CoverageEntry(
            experiment=self.experiment,
            section=section,
            column=column,
            state=state,
            reason=reason,
            level=level,
        )
        self.coverage.append(entry)
        return entry

    def declared(self) -> Dict[str, Coverage]:
        """``{"section.column": state}`` for everything declared."""
        return {
            f"{entry.section}.{entry.column}": entry.state
            for entry in self.coverage
        }

    def undeclared(self, read_columns: Iterable[Tuple[str, str]]) -> List[str]:
        """The columns that were read and never declared.

        ``read_columns`` is what the parsers actually saw, as
        ``(section, column)`` pairs. An import calls this before committing
        and refuses on a non-empty answer: see
        ``docs/dssat_import_architecture.md`` section 5.
        """
        declared = set(self.declared())
        missing = []
        for section, column in read_columns:
            name = f"{section}.{column}"
            if name not in declared and name not in missing:
                missing.append(name)
        return missing

    def rules(self) -> Dict[str, int]:
        """How many values each rule wrote. A rule with none never ran."""
        counted: Dict[str, int] = {}
        for entry in self.entries:
            counted[entry.rule] = counted.get(entry.rule, 0) + 1
        return counted

    def derived_values(self) -> List[LedgerEntry]:
        """The values a non-invertible conversion produced.

        What a reader of the imported database must not mistake for a
        measurement.
        """
        return [
            entry for entry in self.entries
            if entry.conversion is Conversion.NOT_INVERTIBLE
        ]

    def to_jsonl(self) -> str:
        """The ledger and the coverage report, one JSON object per line."""
        lines = [
            json.dumps({"kind": "write", **entry.as_dict()}, sort_keys=True)
            for entry in self.entries
        ]
        lines += [
            json.dumps({"kind": "coverage", **entry.as_dict()}, sort_keys=True)
            for entry in self.coverage
        ]
        return "\n".join(lines) + ("\n" if lines else "")

    def __iter__(self) -> Iterator[LedgerEntry]:
        return iter(self.entries)

    def __len__(self) -> int:
        return len(self.entries)
