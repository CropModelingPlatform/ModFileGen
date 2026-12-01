#!/usr/bin/env python3
"""Build the versioned ``MasterInput_usms_test.db`` from a full MasterInput.

Why this exists
---------------
``test_usm_directory_generates_usms_associated_xml_and_yearly_climates``
converts the JavaSTICS workspace under ``usms/``, and to fill the summary
workbook it needs a MasterInput database. The development database that
produced this workspace is 54 MB, which is why the whole fixture used to
live outside the repository and the test could only be skipped on a fresh
clone.

Almost none of those 54 MB are read. ``convert_usm_directory_to_xml``
touches four tables:

===================  ========  =====================================
table                 rows      what the conversion does with it
===================  ========  =====================================
``SimUnitList``           143   ``StartYear`` per simulation
``dailyobs``              143   maturity dates, for the ``.obs`` files
``SummaryOutput``         143   dumped whole into sheet ``rapport``
``SticsDailyOutput``   26 635   dumped whole into sheet ``dailyOutput``
===================  ========  =====================================

``SticsProfile`` (405 268 rows, 19.9 MB) and ``RAclimateD`` (47 843 rows,
5.0 MB) are never read by this conversion: the yearly climate files come
from each USM's own ``climat.txt``, not from the database.

What is kept, and why
---------------------
The three small tables are copied **whole**, all 143 simulations, even
though only 8 USM directories exist on disk. That is deliberate:
``QN_STICS.xlsx`` is a campaign-wide summary, the conversion dumps those
tables without a ``WHERE`` clause, and the test asserts
``workbook["rapport"].max_row == 144`` -- the header plus every row.
Keeping them entire costs 48 KB and preserves what the workbook means.

``SticsDailyOutput`` is restricted to the 8 USM on disk, 1 439 rows of
26 635, because the test only asserts that the sheet has more than a
header row. This is the one place where the fixture holds less than the
development database.

The result is 500 KB instead of 54 MB, and the twenty tests in
``tests/test_stics_txt_to_xml.py`` pass unchanged.

Rebuilding it
-------------
The output is versioned, so it only needs rebuilding when a schema or a
value it carries changes -- and that is a documented fixture migration::

    python tests/stics_txt_to_xml/trim_masterinput.py path/to/MasterInput.db

The source database is never opened for writing.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

#: Copied whole: the summary workbook is campaign-wide (see the docstring).
WHOLE_TABLES = ("SimUnitList", "dailyobs", "SummaryOutput")

#: Restricted to the USM directories present in the workspace.
PER_USM_TABLES = ("SticsDailyOutput",)

DEFAULT_OUTPUT_NAME = "MasterInput_usms_test.db"


def usm_names(workspace):
    """The USM directory names in ``workspace``, which select the rows kept."""
    return sorted(entry.name for entry in Path(workspace).iterdir() if entry.is_dir())


def _idsim_column(connection, table):
    for row in connection.execute(f"PRAGMA table_info([{table}])"):
        if row[1].lower() == "idsim":
            return row[1]
    raise ValueError(f"{table} has no idsim column")


def _create_like(source, destination, table):
    definition = source.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()
    if definition is None:
        raise ValueError(f"{table} is absent from the source database")
    destination.execute(definition[0])
    return [row[1] for row in source.execute(f"PRAGMA table_info([{table}])")]


def trim(source_database, workspace, output):
    """Write the reduced database and return ``{table: rows}``."""
    names = usm_names(workspace)
    if not names:
        raise ValueError(f"{workspace} holds no USM directory")

    output = Path(output)
    if output.exists():
        output.unlink()

    source = sqlite3.connect(f"file:{Path(source_database)}?mode=ro", uri=True)
    destination = sqlite3.connect(output)
    written = {}
    try:
        for table in WHOLE_TABLES:
            columns = _create_like(source, destination, table)
            rows = source.execute(f"SELECT * FROM [{table}]").fetchall()
            destination.executemany(
                f"INSERT INTO [{table}] VALUES ({','.join('?' * len(columns))})", rows
            )
            written[table] = len(rows)

        placeholders = ",".join("?" * len(names))
        lowered = [name.lower() for name in names]
        for table in PER_USM_TABLES:
            columns = _create_like(source, destination, table)
            key = _idsim_column(source, table)
            rows = source.execute(
                f"SELECT * FROM [{table}] WHERE lower([{key}]) IN ({placeholders})",
                lowered,
            ).fetchall()
            destination.executemany(
                f"INSERT INTO [{table}] VALUES ({','.join('?' * len(columns))})", rows
            )
            written[table] = len(rows)

        destination.commit()
        destination.execute("VACUUM")
    finally:
        destination.close()
        source.close()
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", help="a full MasterInput.db to reduce")
    parser.add_argument(
        "--workspace",
        default=str(Path(__file__).resolve().parent / "usms"),
        help="the JavaSTICS workspace whose USM directories select the rows",
    )
    parser.add_argument(
        "--output",
        default=None,
        help=f"where to write it (default: <workspace>/{DEFAULT_OUTPUT_NAME})",
    )
    arguments = parser.parse_args(argv)

    workspace = Path(arguments.workspace)
    output = Path(arguments.output or workspace / DEFAULT_OUTPUT_NAME)

    names = usm_names(workspace)
    written = trim(arguments.source, workspace, output)

    print(f"{len(names)} USM directories in {workspace}")
    for table, rows in written.items():
        scope = "whole" if table in WHOLE_TABLES else "the USM on disk"
        print(f"  {table}: {rows} rows ({scope})")
    print(f"{output} is {os.path.getsize(output)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
