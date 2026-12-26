"""Check an installation without needing a model engine.

A student who has just run ``pip install`` has no engine yet, so the useful
check is the one that needs none. This builds the packaged fixture, compares
it against a digest shipped beside it, exercises the platform-sensitive
behaviour the cross-platform work fixed, and reports which engines are
visible.

What it does not do is generate a model's input files: the converters write
a simulation's files and start the engine in the same loop, so there is no
generation-only path to call yet. Adding one is the next step, and it is
what CI will run.
"""

import hashlib
import platform
import sqlite3
import sys
import tempfile
from pathlib import Path

from modfilegen import engines, fixtures, paths, text_files

#: Digests of the databases the packaged sources build, so that a student
#: learns the data arrived intact rather than discovering it three hours
#: later through a wrong result.
REFERENCE = fixtures.SOURCES_DIR / "reference.sha256"


def _tables_of(connection):
    return [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
    ]


def _table_bytes(connection, table):
    """The bytes one table contributes to a digest: header, then rows.

    One generator feeds both the whole-database digest and the per-table
    ones, so a per-table digest can never disagree with the total about
    what it covers.
    """
    columns = [
        row[1] for row in connection.execute(f"PRAGMA table_info([{table}])")
    ]
    order = ", ".join(f"[{name}]" for name in columns)
    yield (", ".join(columns) + "\n").encode("utf-8")
    for row in connection.execute(
        f"SELECT * FROM [{table}] ORDER BY {order}" if columns
        else f"SELECT * FROM [{table}]"
    ):
        yield (repr(row) + "\n").encode("utf-8")


def content_digest(database):
    """A digest of what a database holds, not of its bytes.

    SQLite files are not reproducible -- page order, vacuum state and the
    library version all show through -- so the rows are digested instead:
    every table in name order, every row in column order.
    """
    digest = hashlib.sha256()
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        for table in _tables_of(connection):
            digest.update(f"\n[{table}]\n".encode("utf-8"))
            for chunk in _table_bytes(connection, table):
                digest.update(chunk)
    finally:
        connection.close()
    return digest.hexdigest()


def table_digests(database):
    """``{table: (digest, rows)}``, so a mismatch can say *where*.

    A whole-database digest that differs tells a student nothing they can
    act on. The same digest taken per table turns "the fixture is wrong"
    into "this table holds a different number of rows than it should",
    which is the first fact worth having.
    """
    found = {}
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        for table in _tables_of(connection):
            digest = hashlib.sha256()
            rows = -1  # the header chunk is not a row
            for chunk in _table_bytes(connection, table):
                digest.update(chunk)
                rows += 1
            found[table] = (digest.hexdigest(), rows)
    finally:
        connection.close()
    return found


#: How many differing tables the report names before summarising the rest.
NAMED_TABLES = 6


def explain_difference(database, expected):
    """Lines saying which tables differ, and how.

    "The fixture does not match" is not something a student can act on.
    A missing table, a table with the wrong number of rows and a table
    whose values differ are three different accidents -- a source file
    that did not arrive, a truncated one, and a real change -- and the
    report should not make them look alike.
    """
    if not expected:
        return ["no per-table reference to compare against"]
    built = table_digests(database)
    differing = []
    for table in sorted(set(built) | set(expected)):
        if table not in built:
            differing.append(f"{table}: missing here, {expected[table][1]} rows expected")
        elif table not in expected:
            differing.append(f"{table}: present here ({built[table][1]} rows), not in the reference")
        elif built[table][0] != expected[table][0]:
            rows, wanted = built[table][1], expected[table][1]
            if rows != wanted:
                differing.append(f"{table}: {rows} rows here, {wanted} expected")
            else:
                differing.append(f"{table}: {rows} rows, same count, different values")
    if not differing:
        return ["every table matches, so the difference is in the set of"
                " tables or their column order"]
    lines = differing[:NAMED_TABLES]
    if len(differing) > NAMED_TABLES:
        lines.append(f"... and {len(differing) - NAMED_TABLES} more tables")
    total = len(set(built) | set(expected))
    lines.append(f"{total - len(differing)} of {total} tables match")
    return lines


def build_the_fixture(directory):
    """The three packaged databases, built into ``directory``."""
    built = {}
    for name, (_, build, sources) in sorted(fixtures.FIXTURES.items()):
        destination = Path(directory) / f"{name}.db"
        build(destination, sources)
        built[name] = destination
    return built


def _reference_lines():
    """``(name, digest, rows)`` for every entry of the reference file.

    A line is ``<digest>  <fixture>`` for a whole database, or
    ``<digest>  <fixture>/<table>  <rows>`` for one of its tables. The
    table lines were added later and an older file simply has none, so
    the report degrades to "it differs" rather than refusing to run.
    """
    if not REFERENCE.is_file():
        return
    for line in REFERENCE.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split()
        if len(fields) == 2:
            yield fields[1], fields[0], None
        elif len(fields) == 3:
            yield fields[1], fields[0], int(fields[2])


def reference_digests():
    """The digest of each packaged database, by fixture name."""
    return {
        name: digest
        for name, digest, _ in _reference_lines() if "/" not in name
    }


def reference_tables():
    """``{fixture: {table: (digest, rows)}}``."""
    tables = {}
    for name, digest, rows in _reference_lines():
        if "/" not in name:
            continue
        fixture, _, table = name.partition("/")
        tables.setdefault(fixture, {})[table] = (digest, rows)
    return tables


def write_reference(directory=None):
    """Recompute the shipped digests. For a maintainer, after a migration."""
    with tempfile.TemporaryDirectory() as scratch:
        built = build_the_fixture(directory or scratch)
        lines = [
            "# Digests of the rows the packaged fixture sources build.",
            "# Regenerate with modfilegen.selftest.write_reference after a",
            "# documented fixture migration.",
        ]
        for name, path in sorted(built.items()):
            lines.append(f"{content_digest(path)}  {name}")
        lines.append("")
        lines.append("# Per table, so that a mismatch can name where it is:")
        lines.append("# <digest>  <fixture>/<table>  <rows>")
        for name, path in sorted(built.items()):
            for table, (digest, rows) in sorted(table_digests(path).items()):
                lines.append(f"{digest}  {name}/{table}  {rows}")
    REFERENCE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return REFERENCE


# --- the platform-sensitive behaviour -------------------------------------


def platform_checks(directory):
    """What differed between Linux and Windows, checked where it runs.

    Each returns a reason when it fails and None when it holds.
    """
    return [
        ("text files are UTF-8 with LF", _check_text_files(directory)),
        ("paths split into components", _check_paths()),
        ("APSIM dates are month names", _check_apsim_dates()),
        ("DSSAT dates survive a year boundary", _check_dssat_dates()),
        ("work runs in a real parallel worker", _check_parallel_workers()),
    ]


def _worker_probe(number):
    """Squared, and the process that squared it.

    At module level because a worker receives it by name: a closure or a
    local would not pickle, and in a frozen build the worker is a second
    copy of the program that has to import this module to find it.
    """
    import os

    return number * number, os.getpid()


def _check_parallel_workers():
    """A real loky pool, because nothing short of one catches this.

    This is the check the standalone build needed and did not have. A
    frozen build has no interpreter to hand a worker, so loky re-executes
    the program with an interpreter's arguments, and the forms differ by
    platform: ``-m`` on Linux and macOS, ``--multiprocessing-fork`` on
    Windows. The CI probe that guarded this sent the Linux form on all
    three runners, so the Windows job passed while every parallel run on
    Windows died in `freeze_support` with ``not enough values to unpack``.

    A probe cannot be trusted to imitate the right argument form, then.
    Starting an actual pool asks the question that matters -- did the work
    leave this process -- in whatever form the platform uses.

    Four tiny tasks on two workers: enough for the pool to be real,
    little enough to keep ``selftest`` quick.
    """
    import os

    try:
        from joblib import Parallel, delayed
    except ImportError:
        return "joblib is missing, so no parallel run is possible"
    try:
        results = Parallel(n_jobs=2, backend="loky")(
            delayed(_worker_probe)(number) for number in range(4)
        )
    except Exception as problem:
        return (
            f"a two-worker run failed: {type(problem).__name__}: {problem}"
        )
    squares = [value for value, _ in results]
    if squares != [0, 1, 4, 9]:
        return f"a worker returned {squares} instead of [0, 1, 4, 9]"
    # Not "two distinct process ids": loky reuses a worker, so four tasks
    # may legitimately run in one. What has to be true is that none of them
    # ran here.
    if any(pid == os.getpid() for _, pid in results):
        return "the work ran in this process, so no worker was started"
    return None


def _check_text_files(directory):
    sample = Path(directory) / "encoding.txt"
    with open(sample, "w", **text_files.WRITE) as stream:
        stream.write("degré 20\nligne 2\n")
    raw = sample.read_bytes()
    if b"\r\n" in raw:
        return "a line ending was translated to CRLF"
    if "degré".encode("utf-8") not in raw:
        return "the file was not written as UTF-8"
    return None


def _check_paths():
    import os

    native = os.path.join("tmp", "sim-1", "5.925_6.025", "2000")
    for spelling in (native, "tmp/sim-1/5.925_6.025/2000"):
        if paths.path_parts(spelling)[-3:] != ("sim-1", "5.925_6.025", "2000"):
            return f"{spelling!r} did not split into its components"
    return None


def _check_apsim_dates():
    import datetime

    from modfilegen.Converter.ApsimConverter import apsimmanagementconverter

    months = apsimmanagementconverter.APSIM_MONTHS
    if len(months) != 12 or months[0] != "jan":
        return "the month names are not the twelve APSIM expects"
    if months[datetime.date(2000, 3, 1).month - 1] != "mar":
        return "a month name did not match its number"
    return None


def _check_dssat_dates():
    from modfilegen.Converter.DssatConverter.dssatxconverter import (
        format_dssat_yyddd,
    )

    for year, day, expected in (
        (2001, 150, "01150"),
        (2000, 367, "01001"),
        (2001, -5, "00361"),
    ):
        if format_dssat_yyddd(year, day) != expected:
            return f"{year}/{day} formatted as {format_dssat_yyddd(year, day)}"
    return None


# --- the report -----------------------------------------------------------


def run(stream, directory=None):
    """Check this installation. Returns the process exit status."""
    problems = []

    with tempfile.TemporaryDirectory() as scratch:
        workspace = Path(directory or scratch)
        workspace.mkdir(parents=True, exist_ok=True)

        stream.write("The packaged fixture\n")
        if directory is not None:
            # Said in full, and resolved. A path typed in a shell that ate
            # its separators is still a path: naming where the files
            # actually went is what turns "the output is wrong" into a
            # fact the reader can check.
            stream.write(f"  kept in {workspace.resolve()}\n")
        expected = reference_digests()
        expected_tables = reference_tables()
        try:
            built = build_the_fixture(workspace)
        except Exception as error:
            stream.write(f"  could not be built: {type(error).__name__}: {error}\n")
            return 1
        for name, path in sorted(built.items()):
            digest = content_digest(path)
            if name not in expected:
                stream.write(f"  {name}: built, no reference to compare\n")
            elif digest == expected[name]:
                stream.write(f"  {name}: built and matches\n")
            else:
                stream.write(f"  {name}: built but DIFFERS from the reference\n")
                for line in explain_difference(path, expected_tables.get(name)):
                    stream.write(f"    {line}\n")
                problems.append(f"{name} does not match its shipped digest")

        stream.write("\nThis platform\n")
        # Named because a digest that differs on one runner and not
        # another is first of all a question about which libraries built
        # it, and a report that does not say is a report that cannot be
        # read from a CI log.
        stream.write(
            f"  python {platform.python_version()} on {sys.platform}"
            f" ({platform.machine()}), sqlite {sqlite3.sqlite_version}\n"
        )
        for what, reason in platform_checks(workspace):
            stream.write(f"  {what}: {'ok' if reason is None else reason}\n")
            if reason is not None:
                problems.append(f"{what}: {reason}")

        stream.write("\nModel engines\n")
        for name in sorted(engines.ENGINES):
            finding = engines.inspect(name)
            stream.write(f"  {finding['label']}: {finding['status']}\n")

    stream.write("\n")
    if problems:
        for problem in problems:
            stream.write(f"FAILED: {problem}\n")
        return 1
    # A missing engine is not a failure: generating input files needs none,
    # and a student checks the install before fetching any model.
    stream.write(
        "This installation is sound. Engines reported as missing are not a"
        " failure: see the documentation on obtaining them.\n"
    )
    return 0
