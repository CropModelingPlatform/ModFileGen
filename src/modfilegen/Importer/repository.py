"""Writing a :class:`ChangeSet` into a ``MasterInput``.

One transaction per experiment: an import lands whole or does not land. A
partial experiment would compare as a difference in the round trip, and the
difference would be ours.

Knows nothing about DSSAT. It writes rows, and it enforces the one rule
that follows from sharing an entity between experiments (architecture,
section 11): **a shared row that already exists with different values is
refused by name, never overwritten**, because another experiment depends on
it. The message says which columns differ, since "this soil already
exists" is not actionable and "its SLLL differs" is.
"""

from __future__ import annotations

import sqlite3
from typing import Dict, List, Mapping, Optional, Tuple

from modfilegen.Importer.changeset import ChangeSet, Row

__all__ = ["Conflict", "write", "already_imported"]


class Conflict(ValueError):
    """The database already holds something this import would change.

    Not a defect of either side: two experiments disagreeing about a
    shared soil is a real question for the person importing, and
    ``replace=True`` is the explicit way through.
    """


# Experiment data, including dependent lookups populated by the import.
# Models and SoilTypes retain their contents; imported cultivar lists are replaced.
EXPERIMENT_TABLES = frozenset(name.lower() for name in (
    "GeneralInformation", "SimUnitList", "CropManagement",
    "CropManagementParameterOverrides", "InitialConditions",
    "InitialConditionsLayers", "InitialConditionsParameterOverrides",
    "InorganicFOperations", "InorganicFertilizationPolicy",
    "IrrigationFOperations", "IrrigationPolicy", "OrganicFOperations",
    "OrganicFertilizationPolicy", "SoilTillageOperations", "SoilTillPolicy",
    "OperationParameterOverrides", "Coordinates", "Coordinate_years",
    "RAclimateD", "PointParameterOverrides", "Soil", "SoilLayers",
    "SoilParameterOverrides", "ListCultivars", "ListCultOption",
    "dailyobs",
    "SummaryOutput", "SticsProfile", "OutputSynt", "PhenologyObs", "ObservationSeries",
))


def _clear_experiment(connection):
    tables = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    for (name,) in tables:
        if name.lower() in EXPERIMENT_TABLES or name.lower().endswith("dailyoutput"):
            connection.execute(f"DELETE FROM {_quote(name)}")


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _existing(connection, row: Row) -> Optional[Mapping[str, object]]:
    """The row already in the database with this identity, if any."""
    if not row.key:
        return None
    where = " AND ".join(f"{_quote(column)} IS ?" for column in row.key)
    found = connection.execute(
        f"SELECT * FROM {_quote(row.table)} WHERE {where}",
        row.identity(),
    ).fetchone()
    if found is None:
        return None
    columns = [
        description[0] for description in
        connection.execute(f"SELECT * FROM {_quote(row.table)} LIMIT 0")
        .description
    ]
    return dict(zip(columns, found))


def _insert(connection, row: Row) -> None:
    columns = sorted(row.values)
    connection.execute(
        f"INSERT INTO {_quote(row.table)}"
        f" ({', '.join(_quote(column) for column in columns)})"
        f" VALUES ({', '.join('?' for _ in columns)})",
        [row.values[column] for column in columns],
    )


def _update(connection, row: Row) -> None:
    columns = [column for column in sorted(row.values) if column not in row.key]
    if not columns:
        return
    where = " AND ".join(f"{_quote(column)} IS ?" for column in row.key)
    connection.execute(
        f"UPDATE {_quote(row.table)} SET "
        + ", ".join(f"{_quote(column)} = ?" for column in columns)
        + f" WHERE {where}",
        [row.values[column] for column in columns] + list(row.identity()),
    )


def _has_table(connection, table: str) -> bool:
    found = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table'"
        " AND lower(name) = lower(?)",
        (table,),
    ).fetchone()
    return found is not None


def already_imported(connection, experiment: str) -> bool:
    """Whether ``GeneralInformation`` already names this experiment."""
    try:
        found = connection.execute(
            "SELECT 1 FROM GeneralInformation WHERE idExperiment = ?",
            (experiment,),
        ).fetchone()
    except sqlite3.OperationalError:
        return False
    return found is not None


def write(
    change: ChangeSet, connection: sqlite3.Connection,
    replace: bool = False,
    clear_existing: bool = False,
) -> Dict[str, int]:
    """Write ``change`` in one transaction. Returns rows written per table.

    ``clear_existing`` replaces all experiment inputs and outputs atomically;
    this is the policy used by ``import_experiment``. The conflict rules
    below apply only to low-level callers retaining the merge policy.

    ``replace`` is the explicit way past the two refusals: an experiment
    already imported, and a shared row that disagrees. Without it, nothing
    is written and the message says what to look at. Deterministic ids
    make a re-import *possible*; they do not make it *silent*, because a
    re-import that overwrote would destroy whatever was edited by hand
    since.
    """
    if not clear_existing and already_imported(connection, change.experiment) and not replace:
        raise Conflict(
            f"{change.experiment} is already in this database. Pass"
            " --replace to import it again, which overwrites whatever has"
            " been changed by hand since."
        )

    missing = sorted(
        table for table in change.tables() if not _has_table(connection, table)
    )
    if missing:
        raise Conflict(
            "this database has no " + ", ".join(missing)
            + ". It predates a migration the import needs; apply the files"
            " in migrations/ and try again."
        )

    if clear_existing:
        written: Dict[str, int] = {}
        with connection:
            if not connection.in_transaction:
                connection.execute("BEGIN")
            # Validate references at commit, after all replacement rows exist.
            connection.execute("PRAGMA defer_foreign_keys = ON")
            _clear_experiment(connection)
            for row in change.all_rows():
                if _existing(connection, row) is None:
                    _insert(connection, row)
                else:
                    _update(connection, row)
                written[row.table] = written.get(row.table, 0) + 1
        return written

    conflicts: List[str] = []
    plan: List[Tuple[Row, bool]] = []     # (row, it already exists)
    for row in change.all_rows():
        existing = _existing(connection, row)
        if existing is None:
            plan.append((row, False))
            continue
        differing = row.differs_from(existing)
        if differing and change.is_shared(row.table) and not replace:
            conflicts.append(
                f"{row.table} {row.identity()} already exists and differs"
                f" in {', '.join(differing)}"
            )
        plan.append((row, True))

    if conflicts:
        raise Conflict(
            "this import disagrees with rows another experiment may depend"
            " on, so nothing was written:\n  " + "\n  ".join(conflicts)
            + "\nPass --replace to overwrite them."
        )

    written: Dict[str, int] = {}
    with connection:
        for row, exists in plan:
            if exists:
                _update(connection, row)
            else:
                _insert(connection, row)
            written[row.table] = written.get(row.table, 0) + 1
    return written
