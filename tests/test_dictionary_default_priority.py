"""Which of the two ModelsDictionary default columns wins.

`Variables` carries two defaults for every Champ:
`Default_Value_Datamill` and `defaultValueOtherSource`. **The other source
has priority**: when it holds a value that value is used, and only when it
is empty does the datamill value apply. Every query in the package writes
that as `IFNULL(defaultValueOtherSource, Default_Value_Datamill) AS dv`,
and `ParameterResolver` as the equivalent `COALESCE`.

These tests hold the rule where it is decided -- the resolver -- and guard
the one way it can quietly break. `IFNULL` falls back on SQL NULL alone, so
a Champ whose other-source cell holds an empty string, or the four letters
`NULL`, would resolve to that instead of to the datamill value, and the
real default would be silently lost. Both shipped dictionaries hold only
true NULLs today; the invariant test is there so an edit that breaks it
fails loudly rather than changing a simulation.
"""

import sqlite3

import pytest

from modfilegen.parameter_resolver import ParameterResolver

SOIL_SITE = "dssat_soil_site"
WEATHER_SITE = "dssat_weather_site"


@pytest.fixture
def dictionary(modelsdictionary_db):
    connection = sqlite3.connect(str(modelsdictionary_db))
    try:
        yield connection
    finally:
        connection.close()


def stored_defaults(dictionary, table, champ):
    return dictionary.execute(
        "SELECT Default_Value_Datamill, defaultValueOtherSource"
        " FROM Variables WHERE model = 'dssat' AND [Table] = ? AND Champ = ?",
        (table, champ),
    ).fetchone()


# --- the rule itself -------------------------------------------------------


def test_the_other_source_wins_when_it_has_a_value(
    dictionary, masterinput_copy
):
    """SLPF is 0.8 from the datamill and 1 from the other source, and 1 is
    the one a simulation gets."""
    datamill, other = stored_defaults(dictionary, SOIL_SITE, "slpf")
    master = sqlite3.connect(str(masterinput_copy))
    try:
        soil, = master.execute("SELECT IdSoil FROM Soil LIMIT 1").fetchone()
        resolver = ParameterResolver(dictionary, master)
        resolver.prefetch("dssat", [SOIL_SITE], [soil])

        assert other is not None
        assert float(datamill) != float(other)
        assert float(resolver.resolve("dssat", SOIL_SITE, soil)["slpf"]) \
            == float(other)
    finally:
        master.close()


def test_the_datamill_value_applies_when_the_other_source_is_empty(
    dictionary, masterinput_copy
):
    """TAV has no other-source value, so the datamill one is the default --
    the second half of the rule, which a COALESCE in the wrong order would
    break without breaking the first."""
    datamill, other = stored_defaults(dictionary, WEATHER_SITE, "tav")
    master = sqlite3.connect(str(masterinput_copy))
    try:
        point, = master.execute(
            "SELECT idPoint FROM Coordinates LIMIT 1"
        ).fetchone()
        resolver = ParameterResolver(dictionary, master)
        resolver.prefetch_point("dssat", [WEATHER_SITE], [point])

        assert other is None
        assert float(resolver.resolve_point(
            "dssat", WEATHER_SITE, point
        )["tav"]) == float(datamill)
    finally:
        master.close()


def test_an_override_still_wins_over_both(dictionary, masterinput_copy):
    """The priority is between the two default columns. An override row
    sits above both of them."""
    master = sqlite3.connect(str(masterinput_copy))
    try:
        soil, = master.execute("SELECT IdSoil FROM Soil LIMIT 1").fetchone()
        master.execute(
            "INSERT OR REPLACE INTO SoilParameterOverrides"
            " (IdSoil, Model, TargetTable, Parameter, Value, NumLayer)"
            " VALUES (?, 'dssat', ?, 'slpf', '0.5', 0)",
            (soil, SOIL_SITE),
        )
        master.commit()
        resolver = ParameterResolver(dictionary, master)
        resolver.prefetch("dssat", [SOIL_SITE], [soil])

        assert float(
            resolver.resolve("dssat", SOIL_SITE, soil)["slpf"]
        ) == 0.5
    finally:
        master.close()


# --- the invariant the fallback depends on --------------------------------


def test_no_other_source_value_is_blank_or_the_word_null(dictionary):
    """IFNULL falls back on SQL NULL only. A cell holding '' or 'NULL'
    would win over a real datamill default and lose it silently, which is
    what a spreadsheet edit produces most easily."""
    offenders = dictionary.execute(
        "SELECT model, [Table], Champ, defaultValueOtherSource"
        " FROM Variables"
        " WHERE defaultValueOtherSource IS NOT NULL"
        "   AND (trim(defaultValueOtherSource) = ''"
        "        OR upper(trim(defaultValueOtherSource)) = 'NULL')"
    ).fetchall()

    assert offenders == [], (
        "these Champs would resolve to an empty other-source value instead"
        f" of their datamill default: {offenders}"
    )
