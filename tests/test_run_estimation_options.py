"""The estimation and output choices, and that they survive the workers.

`GlobalVariables` does not cross into a loky worker: the converters read
it in the parent and hand a worker what it needs as an explicit tuple.
So an option the CLI does not carry takes effect at one thread and not
above it, which `albedoStrategy` did -- the generated `SALB` came out
0.28 at `--threads 1` and 0.30 at 4, for the same request. These tests
pin the carrying, not the arithmetic.
"""
import argparse
import sqlite3

import pytest

from modfilegen import run_command, soil_repository


def parsed(*extra, **paths):
    parser = argparse.ArgumentParser()
    run_command.add_arguments(parser)
    return parser.parse_args([
        "--model", "dssat", "--version", "v48", "--mode", "standard",
        "--master-input", str(paths["master"]),
        "--models-dictionary", str(paths["dictionary"]),
        "--cultivars", "src/modfilegen/data_fixtures/cultivars/dssat",
        "--out", str(paths["out"]), *map(str, extra),
    ])


@pytest.fixture
def arguments(masterinput_db, modelsdictionary_db, tmp_path):
    def build(*extra):
        return parsed(*extra, master=masterinput_db,
                      dictionary=modelsdictionary_db, out=tmp_path / "out")
    return build


def test_the_defaults_are_the_library_defaults(arguments):
    """Exposing an option must not change what a run without it does."""
    values = run_command.settings(arguments())

    assert values["albedoStrategy"] == "measured"
    assert values["sticsv11Q0Strategy"] == "default"
    assert values["thirdyear"] == 0
    assert values["outputSelection"] == "legacy"
    assert values["outputVariablesConfig"] is None
    assert values["outputSelectionsConfig"] is None
    assert values["profileVariablesConfig"] is None


def test_every_choice_reaches_the_settings(arguments):
    """settings() is what reaches a worker, so an option absent from it is
    an option that only works at one thread."""
    values = run_command.settings(arguments(
        "--albedo-strategy", "texture",
        "--q0-strategy", "computed",
        "--third-year",
        "--output-selection", "shared",
    ))

    assert values["albedoStrategy"] == "texture"
    assert values["sticsv11Q0Strategy"] == "computed"
    assert values["thirdyear"] == 1
    assert values["outputSelection"] == "shared"


def test_an_unknown_strategy_is_refused_before_anything_is_generated(arguments):
    """argparse refuses it against the library's own tuple, so the run
    stops before a file is written rather than at the first soil read."""
    with pytest.raises(SystemExit):
        arguments("--albedo-strategy", "guessed")
    assert sorted(soil_repository.ALBEDO_STRATEGIES) == ["measured", "texture"]


def test_a_catalogue_that_does_not_exist_is_refused_by_name(arguments):
    with pytest.raises(run_command.Problem, match="the catalogue file"):
        run_command.settings(arguments("--output-variables", "nowhere.csv"))


def test_the_dssat_worker_takes_the_strategy_rather_than_looking_it_up():
    """A worker that looked albedoStrategy up would read the module
    default, whatever the caller asked for.

    This used to assert the string ``albedo_strategy = options[1]``. That
    pinned one line and not the mechanism: it passed while the STICS v11
    routed path handed its worker a short tuple and silently took the
    default. What is asserted now is that the option arrives as a named
    field of one object, which has no index to drift.
    """
    import inspect
    from modfilegen.Converter.DssatConverter import dssatconverter

    source = inspect.getsource(dssatconverter.process_chunk)
    assert "options" in inspect.signature(dssatconverter.process_chunk).parameters
    assert "options.albedo_strategy" in source
    assert "albedo_strategy=albedo_strategy" in source
    # No positional tail left to read by index.
    assert "*args" not in source and "options[" not in source
    # And nothing in the worker falls back to the global: the only
    # mention of it is the comment saying why.
    code = "\n".join(
        line for line in source.splitlines() if not line.lstrip().startswith("#"))
    assert "GlobalVariables" not in code


def test_the_soil_repository_honours_an_explicit_strategy(masterinput_db):
    """What the tuple carries has to change the answer, or carrying it
    would be theatre."""
    connection = sqlite3.connect(str(masterinput_db))
    try:
        connection.execute("UPDATE Soil SET SoilTextureType = 'clay'")
        measured = soil_repository.SoilDataRepository(
            connection, albedo_strategy="measured")
        textured = soil_repository.SoilDataRepository(
            connection, albedo_strategy="texture")
        soil_id = connection.execute(
            "SELECT IdSoil FROM Soil LIMIT 1").fetchone()[0]
        for repository in (measured, textured):
            repository.prefetch({soil_id})
        assert measured.get_soil(soil_id)["albedo"] == 0.3
        assert textured.get_soil(soil_id)["albedo"] == 0.28
    finally:
        connection.rollback()
        connection.close()
