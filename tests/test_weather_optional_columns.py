"""The three daily weather columns DSSAT writes and MasterInput now holds.

A DSSAT `.WTH` may carry `DEWP`, `PAR` and `EVAP`, and nearly half the
`dssat-csm-data` corpus does -- 448, 413 and 235 of its 1049 weather files.
None of the three had a column in `RAclimateD`, and the absence was not
benign: DSSAT computes those quantities internally when a file does not
supply them, so a file regenerated without them changes the run.

The writer already read these three names and already fell back when they
were empty. Those branches were unreachable, which is what these tests
hold: unchanged output while the columns are NULL, and the value used as
soon as there is one.
"""

import sqlite3

import pytest

from modfilegen.Converter.DssatConverter import dssatweatherconverter_v2 as weather

POINT = "5.925_6.025"
YEAR = 2001
DIRECTORY = f"tmp/{POINT}/{YEAR}/ROT_MAIZE_PEANUT_3Y"


@pytest.fixture
def connections(masterinput_copy, modelsdictionary_db):
    master = sqlite3.connect(str(masterinput_copy))
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        yield master, dictionary
    finally:
        master.close()
        dictionary.close()


def generated(tmp_path, master, dictionary):
    """The daily header and the daily lines of a generated .WTH."""
    produced = weather.DssatweatherConverter().export_years(
        DIRECTORY, dictionary, master, str(tmp_path), years=[YEAR],
    )
    lines = next(iter(produced.values())).splitlines()
    header = next(line for line in lines if line.startswith("@DATE"))
    return header, [line for line in lines if line[:1].isdigit()]


def daily_lines(tmp_path, master, dictionary):
    return generated(tmp_path, master, dictionary)[1]


def field(header, line, name):
    """The value of column ``name``, located from the header rather than
    from a hard-coded offset.

    .WTH is fixed width, six characters per field, right aligned -- and so
    is its header, so the column name ends where its field ends. Reading
    the ruler is what the import will do too, and for the same reason: a
    hard-coded offset is how a shifted column becomes a silently wrong
    number.
    """
    end = header.index(name) + len(name)
    return line[end - 6:end]


def set_on_the_first_day(master, column, value):
    first, = master.execute(
        "SELECT w_date FROM RAclimateD WHERE idPoint = ? AND year = ?"
        " ORDER BY w_date LIMIT 1",
        (POINT, YEAR),
    ).fetchone()
    master.execute(
        f"UPDATE RAclimateD SET {column} = ? WHERE idPoint = ? AND w_date = ?",
        (value, POINT, first),
    )
    master.commit()


def test_the_three_columns_exist(connections):
    master, _ = connections
    columns = {
        row[1].casefold()
        for row in master.execute("PRAGMA table_info(RAclimateD)")
    }

    assert {"dewp", "par", "evap"} <= columns


def test_the_fixture_leaves_them_empty_so_nothing_changes(connections, tmp_path):
    """Every existing row gets NULL, which the writer treats as absent, so
    the generated file is what it was before the migration."""
    master, dictionary = connections
    empty, = master.execute(
        "SELECT count(*) FROM RAclimateD"
        " WHERE dewp IS NOT NULL OR par IS NOT NULL OR evap IS NOT NULL"
    ).fetchone()

    assert empty == 0
    lines = daily_lines(tmp_path, master, dictionary)
    assert lines, "the fixture has weather for this point and year"


@pytest.mark.parametrize(
    "column, name, value",
    [
        ("par", "PAR", 9.9),
        ("evap", "EVAP", 4.2),
    ],
)
def test_a_supplied_value_reaches_the_weather_file(
    connections, tmp_path, column, name, value
):
    """The writer's own branches, now reachable.

    DEWP is not here because it is never blank in this fixture: the writer
    already fills it from the mean of Tdewmin and Tdewmax, which is the
    subject of its own test below.
    """
    master, dictionary = connections
    header, before = generated(tmp_path, master, dictionary)

    set_on_the_first_day(master, column, value)
    _, after = generated(tmp_path, master, dictionary)

    assert field(header, before[0], name).strip() == ""
    assert float(field(header, after[0], name)) == value
    assert after[1:] == before[1:], "only the day that was given a value moves"


def test_an_explicit_dew_point_wins_over_the_tdew_mean(connections, tmp_path):
    """The writer prefers dewp, else the mean of Tdewmin and Tdewmax. Both
    paths now exist, and the explicit value is the one DSSAT measured."""
    master, dictionary = connections
    first, = master.execute(
        "SELECT w_date FROM RAclimateD WHERE idPoint = ? AND year = ?"
        " ORDER BY w_date LIMIT 1",
        (POINT, YEAR),
    ).fetchone()
    master.execute(
        "UPDATE RAclimateD SET Tdewmin = 8.0, Tdewmax = 12.0"
        " WHERE idPoint = ? AND w_date = ?",
        (POINT, first),
    )
    master.commit()

    header, lines = generated(tmp_path, master, dictionary)
    mean = field(header, lines[0], "DEWP")
    set_on_the_first_day(master, "dewp", 14.5)
    _, lines = generated(tmp_path, master, dictionary)
    explicit = field(header, lines[0], "DEWP")

    assert float(mean) == 10.0
    assert float(explicit) == 14.5


# --- the defect adding the columns exposed ---------------------------------


def test_a_partly_measured_column_does_not_write_nan(connections, tmp_path):
    """The guards were `row[name] is not None`, which a NaN passes.

    A column some days fill and others leave empty comes back from pandas
    as a float column whose empty cells are NaN -- not None -- so every
    other day was written as the six characters `   nan` in a field DSSAT
    reads by position. It cost nothing while dewp, par and evap did not
    exist, because an all-NULL column stays an object column and keeps its
    None; it was already reachable through rhum and wind, which a partly
    measured series fills the same way.
    """
    master, dictionary = connections
    set_on_the_first_day(master, "evap", 4.2)

    header, lines = generated(tmp_path, master, dictionary)

    assert "nan" not in "".join(lines)
    assert float(field(header, lines[0], "EVAP")) == 4.2
    assert field(header, lines[1], "EVAP").strip() == ""


def test_a_measurement_of_zero_is_a_measurement(connections, tmp_path):
    """The dew point guard was a truthiness test, so 0.0 degC read as not
    measured and the writer fell back to the Tdew mean -- a plausible
    number in place of the real one."""
    master, dictionary = connections
    set_on_the_first_day(master, "dewp", 0.0)

    header, lines = generated(tmp_path, master, dictionary)

    assert float(field(header, lines[0], "DEWP")) == 0.0


# --- the fixture must not drift from the migrations ------------------------


MIGRATED_COLUMNS = [
    # (table, column, the migration that added it)
    ("Soil", "Ssat", "20260911_add_soil_ssat.sql"),
    ("Soil", "DrainFAO", "20261024_add_soil_drainfao.sql"),
    ("Soil", "Ssks", "20261024_add_soil_ssks.sql"),
    ("SoilLayers", "Ssat", "20261008_add_soil_layer_ssat.sql"),
    ("Coordinates", "tav", "20261023_add_coordinates_tav_amp.sql"),
    ("Coordinates", "amp", "20261023_add_coordinates_tav_amp.sql"),
    ("SoilParameterOverrides", "NumLayer",
     "20261023_soil_parameter_overrides_numlayer.sql"),
    ("InitialConditions", "option",
     "20261003_align_masterinput_with_lowinput_schema.sql"),
    ("InitialConditions", "NH4initf",
     "20261003_align_masterinput_with_lowinput_schema.sql"),
    ("RAclimateD", "dewp", "20261128_add_raclimated_dewp_par_evap.sql"),
    ("RAclimateD", "par", "20261128_add_raclimated_dewp_par_evap.sql"),
    ("RAclimateD", "evap", "20261128_add_raclimated_dewp_par_evap.sql"),
]

MIGRATED_TABLES = [
    ("IrrigationFOperations", "20260908_add_irrigation_operations.sql"),
    ("CropManagementParameterOverrides",
     "20260909_add_crop_management_parameter_overrides.sql"),
    ("PointParameterOverrides", "20260909_add_point_parameter_overrides.sql"),
    ("SoilParameterOverrides", "20260911_add_parameter_override_tables.sql"),
    ("OperationParameterOverrides",
     "20261127_add_operation_and_initial_conditions_overrides.sql"),
    ("InitialConditionsParameterOverrides",
     "20261127_add_operation_and_initial_conditions_overrides.sql"),
]


@pytest.mark.parametrize("table, column, migration", MIGRATED_COLUMNS)
def test_the_fixture_carries_every_migrated_column(
    connections, table, column, migration
):
    """The packaged fixture is built from its own schema.sql, not by
    replaying the migrations, so the two can drift apart in silence -- and
    a converter would then be tested against a schema no real database
    has."""
    master, _ = connections
    columns = {
        row[1].casefold()
        for row in master.execute(f"PRAGMA table_info({table})")
    }

    assert column.casefold() in columns, (
        f"{table}.{column} was added by migrations/{migration} and is"
        " missing from src/modfilegen/data_fixtures/masterinput/schema.sql"
    )


@pytest.mark.parametrize("table, migration", MIGRATED_TABLES)
def test_the_fixture_carries_every_migrated_table(connections, table, migration):
    master, _ = connections
    found, = master.execute(
        "SELECT count(*) FROM sqlite_master WHERE type = 'table'"
        " AND lower(name) = lower(?)",
        (table,),
    ).fetchone()

    assert found == 1, (
        f"{table} was added by migrations/{migration} and is missing from"
        " src/modfilegen/data_fixtures/masterinput/schema.sql"
    )
