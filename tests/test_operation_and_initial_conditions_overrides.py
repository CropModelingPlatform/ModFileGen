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
