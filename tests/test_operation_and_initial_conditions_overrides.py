"""Two more override levels: one cultural operation, and one set of
initial conditions.

The DSSAT X file carries values that belong to a single application --
``IRRCOD``, the method of one watering, written ``IROP`` -- and values that
describe the field before the first season: ``PRCROP``, ``IDAYIC``,
``ICRES``, ``ICREN``, ``ICRIP``, ``ICRID``, written ``PCR``, ``ICDAT`` and
their own names. The three existing levels are the wrong grain for both: a
crop-season override cannot say that the third watering of thirty used
another method, and a soil override describes the soil, not the residue
lying on it in a given year.

These tests hold the two new tables to the contract the other three
follow: the override names the ModelsDictionary ``Champ``, a parameter no
row names keeps the dictionary default, and a database older than the
migration still resolves.
"""

import sqlite3

import pytest

from modfilegen.Converter.DssatConverter import dssatsoilconverter, dssatxconverter
from modfilegen.parameter_resolver import ParameterResolver

IRRIGATION_TABLE = "dssat_x_irrigation_water_data"
INITIAL_TABLE = "dssat_x_initial_condition"

#: An operation and a set of initial conditions the fixture really has.
OPERATION = "IRR_ROT_TEST_1"
OTHER_OPERATION = "IRR_ROT_TEST_2"
INI = "1"


@pytest.fixture
def connections(masterinput_copy, modelsdictionary_db):
    master = sqlite3.connect(str(masterinput_copy))
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        yield master, dictionary
    finally:
        master.close()
        dictionary.close()


def same_value(resolved, written):
    """The resolver converts a stored string to the Champ's own type, so a
    number is compared as a number and a code as text."""
    try:
        return float(resolved) == float(written)
    except (TypeError, ValueError):
        return str(resolved).strip() == str(written).strip()


def override_an_operation(master, operation_id, table, parameter, value):
    master.execute(
        "INSERT OR REPLACE INTO OperationParameterOverrides"
        " (idOperation, Model, TargetTable, Parameter, Value)"
        " VALUES (?, 'dssat', ?, ?, ?)",
        (operation_id, table, parameter, value),
    )
    master.commit()


def override_the_initial_conditions(master, ini_id, parameter, value):
    master.execute(
        "INSERT OR REPLACE INTO InitialConditionsParameterOverrides"
        " (idIni, Model, TargetTable, Parameter, Value)"
        " VALUES (?, 'dssat', ?, ?, ?)",
        (ini_id, INITIAL_TABLE, parameter, value),
    )
    master.commit()


# --- the tables exist, and the fixture ships them empty --------------------


def test_the_fixture_carries_both_tables_empty(connections):
    """The migration is in the fixture schema, and adds no rows: every
    existing run keeps its numbers."""
    master, _ = connections
    for table in (
        "OperationParameterOverrides", "InitialConditionsParameterOverrides"
    ):
        count, = master.execute(f"SELECT count(*) FROM {table}").fetchone()
        assert count == 0


# --- the operation level ---------------------------------------------------


def test_an_operation_override_reaches_that_operation(connections):
    """Thirty waterings under one policy, and the first one alone sprinkled.
    IRRCOD is the dictionary Champ; the file writes it as IROP."""
    master, dictionary = connections
    override_an_operation(
        master, OPERATION, IRRIGATION_TABLE, "IRRCOD", "IR004"
    )

    resolver = ParameterResolver(dictionary, master)
    resolver.prefetch_operation(
        "dssat", [IRRIGATION_TABLE], [OPERATION, OTHER_OPERATION]
    )

    assert resolver.resolve_operation(
        "dssat", IRRIGATION_TABLE, OPERATION
    )["irrcod"] == "IR004"
    assert resolver.has_operation_override(
        "dssat", IRRIGATION_TABLE, "IRRCOD", OPERATION
    )


def test_a_sibling_operation_keeps_the_dictionary_default(connections):
    """The delta rule: a row describes one operation, not its policy."""
    master, dictionary = connections
    default, = dictionary.execute(
        "SELECT IFNULL(defaultValueOtherSource, Default_Value_Datamill)"
        " FROM Variables WHERE model = 'dssat' AND [Table] = ?"
        " AND Champ = 'IRRCOD'",
        (IRRIGATION_TABLE,),
    ).fetchone()
    override_an_operation(
        master, OPERATION, IRRIGATION_TABLE, "IRRCOD", "IR004"
    )

    resolver = ParameterResolver(dictionary, master)
    resolver.prefetch_operation(
        "dssat", [IRRIGATION_TABLE], [OPERATION, OTHER_OPERATION]
    )

    assert resolver.resolve_operation(
        "dssat", IRRIGATION_TABLE, OTHER_OPERATION
    )["irrcod"] == default
    assert not resolver.has_operation_override(
        "dssat", IRRIGATION_TABLE, "IRRCOD", OTHER_OPERATION
    )


def test_an_operation_override_names_the_dictionary_champ(connections):
    """IROP is what the X file prints; IRRCOD is what the database says.
    A row naming the file's spelling is refused at prefetch, not silently
    ignored."""
    master, dictionary = connections
    override_an_operation(
        master, OPERATION, IRRIGATION_TABLE, "IROP", "IR004"
    )

    resolver = ParameterResolver(dictionary, master)
    with pytest.raises(KeyError) as raised:
        resolver.prefetch_operation(
            "dssat", [IRRIGATION_TABLE], [OPERATION]
        )

    message = str(raised.value)
    assert "IROP" in message
    assert "irrcod" in message


# --- the initial-conditions level -----------------------------------------


@pytest.mark.parametrize(
    "parameter, value",
    [
        ("PRCROP", "MZ"),
        ("IDAYIC", "1001"),
        ("ICRES", "2500"),
        ("ICREN", "0.8"),
        ("ICRIP", "50"),
        ("ICRID", "15"),
    ],
)
def test_each_initial_condition_field_is_overridable(
    connections, parameter, value
):
    """The six fields of the DSSAT *INITIAL CONDITIONS section that have no
    column in InitialConditions. PCR and ICDAT are the file's names for
    PRCROP and IDAYIC."""
    master, dictionary = connections
    override_the_initial_conditions(master, INI, parameter, value)

    resolver = ParameterResolver(dictionary, master)
    resolver.prefetch_initial_conditions("dssat", [INITIAL_TABLE], [INI])
    resolved = resolver.resolve_initial_conditions(
        "dssat", INITIAL_TABLE, INI
    )

    assert same_value(resolved[parameter.casefold()], value)
    assert resolver.has_initial_conditions_override(
        "dssat", INITIAL_TABLE, parameter, INI
    )


def test_an_unnamed_initial_condition_keeps_its_default(connections):
    master, dictionary = connections
    override_the_initial_conditions(master, INI, "ICRES", "2500")

    resolver = ParameterResolver(dictionary, master)
    resolver.prefetch_initial_conditions("dssat", [INITIAL_TABLE], [INI])

    assert not resolver.has_initial_conditions_override(
        "dssat", INITIAL_TABLE, "ICRID", INI
    )
    default, = dictionary.execute(
        "SELECT IFNULL(defaultValueOtherSource, Default_Value_Datamill)"
        " FROM Variables WHERE model = 'dssat' AND [Table] = ?"
        " AND Champ = 'ICRID'",
        (INITIAL_TABLE,),
    ).fetchone()
    assert same_value(resolver.resolve_initial_conditions(
        "dssat", INITIAL_TABLE, INI
    )["icrid"], default)


# --- a database older than the migration ----------------------------------


@pytest.mark.parametrize(
    "table, prefetch, resolve",
    [
        (
            "OperationParameterOverrides",
            "prefetch_operation",
            IRRIGATION_TABLE,
        ),
        (
            "InitialConditionsParameterOverrides",
            "prefetch_initial_conditions",
            INITIAL_TABLE,
        ),
    ],
)
def test_a_database_without_the_table_still_resolves(
    connections, table, prefetch, resolve
):
    """A database that predates the migration has no overrides at that
    level, which is not an error -- the same tolerance the point level
    already has."""
    master, dictionary = connections
    master.execute(f"DROP TABLE {table}")
    master.commit()

    resolver = ParameterResolver(dictionary, master)
    getattr(resolver, prefetch)("dssat", [resolve], ["anything"])

    resolved = resolver.resolve_operation(
        "dssat", resolve, "anything"
    ) if prefetch == "prefetch_operation" else (
        resolver.resolve_initial_conditions("dssat", resolve, "anything")
    )
    assert resolved  # the dictionary defaults, and nothing else


# --- the levels do not leak into one another -------------------------------


def test_the_levels_are_separate(connections):
    """An operation override is not a point override and not an
    initial-conditions override, even with the same table and parameter."""
    master, dictionary = connections
    override_an_operation(
        master, OPERATION, IRRIGATION_TABLE, "IRRCOD", "IR004"
    )

    resolver = ParameterResolver(dictionary, master)
    resolver.prefetch_operation("dssat", [IRRIGATION_TABLE], [OPERATION])
    resolver.prefetch_point("dssat", [IRRIGATION_TABLE], [OPERATION])

    assert resolver.has_operation_override(
        "dssat", IRRIGATION_TABLE, "IRRCOD", OPERATION
    )
    assert not resolver.has_point_override(
        "dssat", IRRIGATION_TABLE, "IRRCOD", OPERATION
    )


# --- the writers read them -------------------------------------------------
#
# Up to here the tests hold the resolver. These hold the two DSSAT writers
# that ask it, which is what makes the levels do anything.


ROTATION = "ROT_MAIZE_PEANUT_3Y"
SIM = "5.925_6.025_2000_ROT_MAIZE_PEANUT_3Y_2"


@pytest.fixture
def one_season(masterinput_copy):
    """The fixture recast on season 2 of the rotation, as the successive
    converter's ``configure_season_connection`` leaves it for the legacy
    writers."""
    connection = sqlite3.connect(str(masterinput_copy))
    connection.execute(
        "DELETE FROM CropManagement WHERE NOT"
        " (idMangt = ? AND SeasonOrder = 2)",
        (ROTATION,),
    )
    connection.execute(
        "UPDATE SimUnitList SET StartYear = 2001, StartDay = 140,"
        " EndYear = 2002, EndDay = 149 WHERE idMangt = ?",
        (ROTATION,),
    )
    connection.commit()
    try:
        yield connection
    finally:
        connection.close()


def prefetched(master, dictionary):
    """A resolver prefetched the way the parent process does it.

    The soil level comes too, because the initial-conditions block writes
    its per-layer section from the soil, and a resolver that was handed in
    unprefetched for that level raises rather than falling back.
    """
    resolver = ParameterResolver(dictionary, master)
    soil_ids = {
        row[0] for row in master.execute("SELECT DISTINCT idsoil FROM SimUnitList")
    }
    resolver.prefetch("dssat", dssatsoilconverter.PARAMETER_TABLES, soil_ids)
    dssatxconverter.prefetch_operation_levels(resolver, master, [ROTATION])
    return resolver


def irrigation_lines(dictionary, master, resolver):
    block = dssatxconverter.writeBlockIrrigationWaterData(
        IRRIGATION_TABLE, dictionary, SIM, master, "R", resolver
    )
    return [
        line for line in block.splitlines()
        if line.strip() and not line.startswith("@")
    ]


def initial_conditions_line(dictionary, master, resolver):
    block = dssatxconverter.writeBlockInitialCondition(
        INITIAL_TABLE, SIM, dictionary, master, resolver
    )
    return next(
        line for line in block.splitlines()
        if line.strip() and not line.startswith(("@", "*"))
    )


def test_one_irrigation_of_three_can_use_another_method(
    one_season, modelsdictionary_db
):
    """The point of the operation level: a sprinkled watering among flooded
    ones. IRR_ROT_TEST declares three, and only the second is overridden."""
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        override_an_operation(
            one_season, "IRR_ROT_TEST_2", IRRIGATION_TABLE, "IRRCOD", "IR004"
        )
        lines = irrigation_lines(
            dictionary, one_season, prefetched(one_season, dictionary)
        )

        assert len(lines) == 3
        assert [line.split()[2] for line in lines] == [
            "IR002", "IR004", "IR002",
        ]
    finally:
        dictionary.close()


def test_without_an_override_every_irrigation_keeps_the_default(
    one_season, modelsdictionary_db
):
    """No row, no change -- the state the fixture ships in."""
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        with_resolver = irrigation_lines(
            dictionary, one_season, prefetched(one_season, dictionary)
        )
        without = irrigation_lines(dictionary, one_season, None)

        assert with_resolver == without
        assert {line.split()[2] for line in with_resolver} == {"IR002"}
    finally:
        dictionary.close()


@pytest.mark.parametrize(
    "parameter, written, column",
    [
        ("ICRES", "2500", 8),
        ("ICRIP", "50", 11),
        ("ICRID", "15", 12),
    ],
)
def test_an_initial_condition_override_reaches_the_file(
    one_season, modelsdictionary_db, parameter, written, column
):
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        ini, = one_season.execute(
            "SELECT idIni FROM SimUnitList WHERE idsim = ?", (SIM,)
        ).fetchone()
        override_the_initial_conditions(one_season, ini, parameter, written)
        line = initial_conditions_line(
            dictionary, one_season, prefetched(one_season, dictionary)
        )

        assert float(line.split()[column]) == float(written)
    finally:
        dictionary.close()


def test_the_previous_crop_is_data_an_override_can_replace(
    one_season, modelsdictionary_db
):
    """PCR comes from ListCultOption, so here the override wins over a real
    value rather than over a default -- which is what an imported
    experiment needs."""
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        ini, = one_season.execute(
            "SELECT idIni FROM SimUnitList WHERE idsim = ?", (SIM,)
        ).fetchone()
        before = initial_conditions_line(dictionary, one_season, None)
        override_the_initial_conditions(one_season, ini, "PRCROP", "WH")
        after = initial_conditions_line(
            dictionary, one_season, prefetched(one_season, dictionary)
        )

        assert before.split()[1] != "WH"
        assert after.split()[1] == "WH"
    finally:
        dictionary.close()


def test_the_measurement_date_keeps_five_digits(
    one_season, modelsdictionary_db
):
    """IDAYIC is stored as a number, so an override of 1001 must come out
    as 01001 and not 1001 -- a yyddd field DSSAT reads by position."""
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        ini, = one_season.execute(
            "SELECT idIni FROM SimUnitList WHERE idsim = ?", (SIM,)
        ).fetchone()
        override_the_initial_conditions(one_season, ini, "IDAYIC", "1001")
        line = initial_conditions_line(
            dictionary, one_season, prefetched(one_season, dictionary)
        )

        assert line.split()[2] == "01001"
    finally:
        dictionary.close()


def test_the_initial_conditions_are_unchanged_without_an_override(
    one_season, modelsdictionary_db
):
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        assert initial_conditions_line(
            dictionary, one_season, prefetched(one_season, dictionary)
        ) == initial_conditions_line(dictionary, one_season, None)
    finally:
        dictionary.close()
