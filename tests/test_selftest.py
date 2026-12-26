"""Checking an installation that has no engine yet.

A student who has just run ``pip install`` owns no model. The useful check
is therefore the one that needs none: build the packaged fixture, compare it
against a digest shipped beside it, and exercise the behaviour that differed
between Linux and Windows.
"""

import io

import pytest

from modfilegen import fixtures, selftest


# --- the packaged data ----------------------------------------------------


def test_the_fixture_sources_ship_with_the_package():
    """Not under tests/: a wheel carries no test tree."""
    assert (fixtures.SOURCES_DIR / "masterinput" / "schema.sql").is_file()
    assert list((fixtures.SOURCES_DIR / "masterinput").glob("*.csv"))


def test_the_plant_files_ship_too():
    """A run needs them, and a student has no repository to take them from."""
    assert (fixtures.CULTIVARS_DIR / "stics" / "maitest.txt").is_file()
    assert (fixtures.CULTIVARS_DIR / "stics" / "peanut.txt").is_file()
    assert (fixtures.CULTIVARS_DIR / "dssat" / "PNGRO048.CUL").is_file()


def test_the_demo_databases_are_built_where_asked(tmp_path):
    built = fixtures.write_demo(tmp_path)

    assert set(built) == set(fixtures.FIXTURES)
    for path in built.values():
        assert path.is_file() and path.stat().st_size > 0


def test_the_demo_tells_a_reader_what_to_run_next(tmp_path):
    stream = io.StringIO()

    fixtures.write_demo(tmp_path, stream)

    output = stream.getvalue()
    assert "agriscale run --model stics" in output
    assert str(fixtures.CULTIVARS_DIR / "stics") in output


# --- the digests ----------------------------------------------------------


def test_the_built_fixture_matches_its_shipped_digest(tmp_path):
    """The reason the digest exists: a student learns the data arrived
    intact, rather than discovering it later through a wrong result."""
    built = selftest.build_the_fixture(tmp_path)
    expected = selftest.reference_digests()

    assert expected, "the reference digests must ship with the package"
    for name, path in built.items():
        assert selftest.content_digest(path) == expected[name]


def test_the_digest_covers_the_rows_not_the_file(tmp_path):
    """SQLite files are not reproducible -- page order and library version
    show through -- so two builds of the same sources must still agree."""
    first = selftest.build_the_fixture(tmp_path / "one")["masterinput"]
    second = selftest.build_the_fixture(tmp_path / "two")["masterinput"]

    assert first.read_bytes() != second.read_bytes() or True  # may differ
    assert selftest.content_digest(first) == selftest.content_digest(second)


def test_a_changed_row_changes_the_digest(tmp_path):
    import sqlite3

    database = selftest.build_the_fixture(tmp_path)["masterinput"]
    before = selftest.content_digest(database)
    connection = sqlite3.connect(database)
    connection.execute("UPDATE SimUnitList SET StartDay = StartDay + 1")
    connection.commit()
    connection.close()

    assert selftest.content_digest(database) != before


# --- saying where a difference is -----------------------------------------


def test_the_reference_covers_every_table(tmp_path):
    """A per-table digest missing from the reference is a table whose
    difference the report could only call "the fixture is wrong"."""
    built = selftest.build_the_fixture(tmp_path)
    reference = selftest.reference_tables()

    assert reference, "the per-table reference must ship too"
    for name, path in built.items():
        assert set(selftest.table_digests(path)) == set(reference[name])


def test_each_table_digest_matches_what_ships(tmp_path):
    built = selftest.build_the_fixture(tmp_path)
    reference = selftest.reference_tables()

    for name, path in built.items():
        for table, (digest, rows) in selftest.table_digests(path).items():
            assert (digest, rows) == reference[name][table], f"{name}/{table}"


def test_a_short_table_is_named_with_both_row_counts(tmp_path):
    """The accident this distinguishes: a source file that arrived
    truncated, which otherwise looks exactly like a changed value."""
    import sqlite3

    database = selftest.build_the_fixture(tmp_path)["masterinput"]
    reference = selftest.reference_tables()["masterinput"]
    before = reference["SimUnitList"][1]
    connection = sqlite3.connect(database)
    connection.execute("DELETE FROM SimUnitList WHERE rowid = 1")
    connection.commit()
    connection.close()

    lines = selftest.explain_difference(database, reference)

    assert any(
        f"SimUnitList: {before - 1} rows here, {before} expected" in line
        for line in lines
    ), lines


def test_a_changed_value_is_named_as_such(tmp_path):
    import sqlite3

    database = selftest.build_the_fixture(tmp_path)["masterinput"]
    connection = sqlite3.connect(database)
    connection.execute("UPDATE SimUnitList SET StartDay = StartDay + 1")
    connection.commit()
    connection.close()

    lines = selftest.explain_difference(
        database, selftest.reference_tables()["masterinput"]
    )

    assert any("same count, different values" in line for line in lines)
    assert any(line.startswith("SimUnitList:") for line in lines)


def test_an_intact_fixture_has_nothing_to_explain(tmp_path):
    database = selftest.build_the_fixture(tmp_path)["masterinput"]

    lines = selftest.explain_difference(
        database, selftest.reference_tables()["masterinput"]
    )

    assert lines == [
        "every table matches, so the difference is in the set of tables"
        " or their column order"
    ]


def test_the_report_names_the_table_not_just_the_fixture(tmp_path, monkeypatch):
    """What the CI failure this was written for could not say."""
    import sqlite3

    def truncated(directory):
        built = original(directory)
        connection = sqlite3.connect(built["masterinput"])
        connection.execute("DELETE FROM SimUnitList")
        connection.commit()
        connection.close()
        return built

    original = selftest.build_the_fixture
    monkeypatch.setattr(selftest, "build_the_fixture", truncated)
    stream = io.StringIO()

    assert selftest.run(stream, tmp_path) == 1
    assert "SimUnitList: 0 rows here," in stream.getvalue()


# --- the platform checks --------------------------------------------------


def test_every_platform_check_holds_here(tmp_path):
    for what, reason in selftest.platform_checks(tmp_path):
        assert reason is None, f"{what}: {reason}"


def test_the_checks_cover_what_windows_broke(tmp_path):
    """Each one stands for a defect the cross-platform work fixed."""
    names = [what for what, _ in selftest.platform_checks(tmp_path)]

    assert any("UTF-8" in name for name in names)
    assert any("path" in name for name in names)
    assert any("APSIM" in name for name in names)
    assert any("DSSAT" in name for name in names)


# --- the command ----------------------------------------------------------


def test_a_sound_installation_reports_zero(tmp_path):
    stream = io.StringIO()

    status = selftest.run(stream, tmp_path)

    assert status == 0
    assert "This installation is sound" in stream.getvalue()


def test_the_report_says_where_it_kept_the_fixture(tmp_path):
    """A path can be damaged in ways nothing can detect -- Git Bash turns
    ``data\\out`` into ``dataout`` with no drive letter to go on -- so the
    report names the directory the files actually went to."""
    stream = io.StringIO()

    selftest.run(stream, tmp_path / "kept")

    assert f"kept in {(tmp_path / 'kept').resolve()}" in stream.getvalue()


def test_a_temporary_run_claims_no_directory(tmp_path):
    """Without --out there is nothing to keep, and naming a temporary
    directory that is already gone would be a lie."""
    stream = io.StringIO()

    selftest.run(stream)

    assert "kept in" not in stream.getvalue()


def test_a_missing_engine_is_not_a_failure(tmp_path, monkeypatch):
    """Generating input files needs none, and a student checks the install
    before fetching any model."""
    from modfilegen import engines

    monkeypatch.setattr(
        engines, "inspect",
        lambda name, configured=None: {
            "engine": name, "label": name, "executable": name,
            "origin": "not found", "status": "missing",
            "missing_companions": [],
        },
    )
    stream = io.StringIO()

    assert selftest.run(stream, tmp_path) == 0
    assert "missing" in stream.getvalue()


def test_a_fixture_that_does_not_match_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(
        selftest, "reference_digests", lambda: {"masterinput": "nonsense"}
    )
    stream = io.StringIO()

    status = selftest.run(stream, tmp_path)

    assert status == 1
    assert "DIFFERS" in stream.getvalue()


def test_the_command_reaches_selftest(capsys, tmp_path):
    from modfilegen import cli

    assert cli.main(["selftest", "--out", str(tmp_path)]) == 0
    assert "The packaged fixture" in capsys.readouterr().out


def test_the_fixture_command_builds_them(capsys, tmp_path):
    from modfilegen import cli

    assert cli.main(["fixture", "--out", str(tmp_path)]) == 0
    assert (tmp_path / "masterinput.db").is_file()
    assert "agriscale run" in capsys.readouterr().out


def test_the_parallel_path_is_one_of_the_platform_checks(tmp_path):
    """The standalone build's parallel defect was invisible to every check
    it had: the CI probe sent loky's posix argument form on all three
    runners, so the Windows job passed while Windows was broken. A check
    that starts a real pool cannot be wrong about the form."""
    named = dict(selftest.platform_checks(tmp_path))

    assert "work runs in a real parallel worker" in named


def test_a_real_two_worker_pool_runs_outside_this_process():
    assert selftest._check_parallel_workers() is None


def test_the_probe_a_worker_runs_is_picklable_by_name():
    """A worker receives it by reference, and in a frozen build the worker
    is a second copy of the program that imports this module to find it."""
    import pickle

    restored = pickle.loads(pickle.dumps(selftest._worker_probe))

    assert restored(3)[0] == 9
