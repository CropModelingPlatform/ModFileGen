"""`agriscale roundtrip`: the five stages in one command.

    original X file --run--> outputs A
           |                    |
        import                  +-- compare at 1e-4
           v                    |
      MasterInput --export--> --run--> outputs B

The run itself needs DSSAT, so the tests here hold the parts that do not:
the options, the refusals, the copy that protects the given database, and
the pairing of the regenerated runs. The loop is exercised by hand against
`BRPI0202`, where it reports 8 runs on each side and 259 differences.
"""

import sqlite3
from pathlib import Path

import pytest

from modfilegen import cli, roundtrip_command

CORPUS = Path("/home/midingoyi/projects/dssat-csm-data")
X_FILE = CORPUS / "Maize" / "BRPI0202.MZX"


def options(**overrides):
    parser = roundtrip_command.add_arguments(
        __import__("argparse").ArgumentParser()
    )
    given = {
        "x_file": str(X_FILE),
        "--master-input": "nowhere.db",
        "--models-dictionary": "nowhere.db",
        "--cultivars": "nowhere",
    }
    given.update(overrides)
    argv = [given.pop("x_file")]
    for name, value in given.items():
        argv += [name, str(value)]
    return parser.parse_args(argv)


def test_a_missing_x_file_is_reported_and_not_traced(capsys):
    status = cli.main([
        "roundtrip", "nowhere/NOPE0101.MZX",
        "--master-input", "x.db", "--models-dictionary", "y.db",
        "--cultivars", "z",
    ])

    assert status == 2
    assert "no such X file" in capsys.readouterr().out


@pytest.mark.skipif(not X_FILE.is_file(), reason="corpus not on this machine")
def test_a_missing_database_is_reported(capsys):
    status = cli.main([
        "roundtrip", str(X_FILE),
        "--master-input", "nowhere.db", "--models-dictionary", "y.db",
        "--cultivars", "z",
    ])

    assert status == 2
    assert "does not exist" in capsys.readouterr().out


def test_the_defaults_say_where_things_go():
    chosen = options()

    assert chosen.out == "runs/roundtrip"
    assert chosen.version == "v48"
    assert chosen.max_differences == 20


@pytest.mark.skipif(not X_FILE.is_file(), reason="corpus not on this machine")
def test_the_regenerated_runs_are_filtered_by_experiment(tmp_path):
    """A database holds other simulations than the one being round-tripped,
    and one extra would be reported as "8 became 9" -- a shape difference
    that stops the comparison and tells nobody anything."""
    header = "@   RUNNO   TRNO CR    HWAM"
    for name, yield_ in (
        ("BRPI_2002_BRPI0202MZ_T1_1", "4349"),
        ("BRPI_2002_BRPI0202MZ_T2_1", "4358"),
        ("5.925_6.025_2001_FERT_MIN_ORG_2", "269"),
    ):
        directory = tmp_path / "temp" / name
        directory.mkdir(parents=True)
        (directory / "Summary.OUT").write_text(
            f"*SUMMARY\n\n{header}\n        1      1 MZ    {yield_}\n",
            encoding="utf-8",
        )

    found = roundtrip_command.regenerated_runs(tmp_path, "BRPI0202MZ")

    assert [run["TRNO"] for run in found] == ["1", "2"]
    assert [run["HWAM"] for run in found] == ["4349", "4358"]


@pytest.mark.skipif(not X_FILE.is_file(), reason="corpus not on this machine")
def test_the_given_database_is_copied_and_not_touched(
    masterinput_copy, modelsdictionary_db, tmp_path, capsys
):
    """A round trip must never change the database it was handed, and must
    be runnable twice without --replace."""
    before = masterinput_copy.read_bytes()

    cli.main([
        "roundtrip", str(X_FILE),
        "--master-input", str(masterinput_copy),
        "--models-dictionary", str(modelsdictionary_db),
        "--cultivars", "src/modfilegen/data_fixtures/cultivars/dssat",
        "--out", str(tmp_path / "out"),
    ])

    assert masterinput_copy.read_bytes() == before
    copies = list((tmp_path / "out").glob("BRPI0202MZ.db"))
    assert copies, "the import works on a copy, under --out"
    connection = sqlite3.connect(str(copies[0]))
    try:
        assert connection.execute(
            "SELECT count(*) FROM SimUnitList WHERE idExperiment = ?",
            ("BRPI0202MZ",),
        ).fetchone()[0] == 8
    finally:
        connection.close()
