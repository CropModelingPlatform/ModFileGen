"""The daily variable catalogue, its own selection axis, and the schema.

The property that matters most here is the first one: `legacy` has to
reproduce, name for name and in order, the list that `common_var()` wrote
in both converters. Every database written before this catalogue existed
has columns in that order, and a silent reordering would be invisible
until somebody compared two runs.
"""
import sqlite3

import pandas as pd
import pytest
import yaml

from modfilegen.output_configuration import (
    DailyOutputConfiguration, OutputConfigurationError)


LEGACY = (
    "lai(n) masec(n) mafruit HR(1) HR(2) HR(3) HR(4) HR(5) resmes drain esol"
    " et zrac tcult AZnit(1) AZnit(2) AZnit(3) AZnit(4) AZnit(5) Qles"
    " QNplante azomes inn chargefruit AZamm(1) AZamm(2) AZamm(3) AZamm(4)"
    " AZamm(5) CNgrain concNO3les drat fapar hauteur Hmax humidite LRACH(1)"
    " LRACH(2) LRACH(3) LRACH(4) LRACH(5) mafrais pdsfruitfrais Qdrain rnet"
    " QNapp ces cep Chumt Cb Cr Cmulch Cbmulch"
).split()


@pytest.fixture
def configuration():
    return DailyOutputConfiguration.from_file()


def write(tmp_path, document):
    path = tmp_path / "daily.yml"
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    return str(path)


def minimal_document(**overrides):
    document = {
        "version": 1,
        "daily_output": {
            "table": "SticsDailyOutput",
            "identity_columns": {"Model": "TEXT", "Idsim": "TEXT", "jul": "INTEGER"},
        },
        "variables": {
            "lai(n)": {"models": ["stics", "sticsv11"]},
            "et": {"models": ["stics", "sticsv11"]},
            "Cmulch": {"models": ["sticsv11"]},
        },
        "selections": {"all": {"variables": ["lai(n)", "et", "Cmulch"]}},
    }
    document.update(overrides)
    return document


def test_legacy_reproduces_the_hardcoded_list_in_order(configuration):
    assert list(configuration.variable_names("legacy", "sticsv11")) == LEGACY


def test_legacy_var_mod_is_the_file_the_converter_used_to_write(configuration):
    assert configuration.var_mod("legacy", "sticsv11") == "".join(
        f"{name}\n" for name in LEGACY
    )


def test_v9_and_v11_agree_on_legacy(configuration):
    assert configuration.variable_names(
        "legacy", "stics"
    ) == configuration.variable_names("legacy", "sticsv11")


def test_the_shipped_catalogue_offers_more_than_one_selection(configuration):
    assert {"legacy", "minimal", "water", "nitrogen"} <= set(
        configuration.selection_names()
    )


def test_a_narrower_selection_is_a_subset_of_legacy(configuration):
    assert set(configuration.variable_names("water", "stics")) < set(LEGACY)


def test_unknown_selection_names_the_available_ones(configuration):
    with pytest.raises(OutputConfigurationError) as error:
        configuration.var_mod("daily", "stics")
    assert "legacy" in str(error.value)


def test_a_variable_a_model_lacks_is_dropped_and_reported(tmp_path):
    configuration = DailyOutputConfiguration.from_file(
        write(tmp_path, minimal_document())
    )
    assert configuration.variable_names("all", "stics") == ("lai(n)", "et")
    assert configuration.unsupported_names("all", "stics") == ("Cmulch",)
    assert configuration.var_mod("all", "stics") == "lai(n)\net\n"


def test_an_unverified_variable_is_announced_not_hidden(tmp_path):
    document = minimal_document()
    document["variables"]["et"]["status"] = "unverified"
    configuration = DailyOutputConfiguration.from_file(write(tmp_path, document))
    assert configuration.unverified_names("all", "stics") == ("et",)
    # Announced, but still written: the point is to warn, not to refuse.
    assert "et" in configuration.var_mod("all", "stics")


def test_nothing_shipped_is_unverified(configuration):
    """Every catalogued name was checked against JavaSTICS' own
    `config/outputs.csv`, for both 9.0 and 11.0, so none is a guess.

    `soilN` used to sit here. It appears in neither official list: it is
    not a STICS variable at all, which is why `common_var()` carried it
    commented out. It was removed rather than catalogued, because a
    catalogue that offers a name the engine will refuse is a trap."""
    assert not [
        name for name, definition in configuration.variables.items()
        if str(definition.get("status", "")).lower() == "unverified"
    ]
    assert "soilN" not in configuration.variables


def test_every_shipped_variable_carries_its_official_description(configuration):
    for name, definition in configuration.variables.items():
        assert definition.get("description"), name
        assert definition.get("models"), name


def test_leaching_from_plt_is_offered_though_no_selection_uses_it(configuration):
    """It was commented out in `common_var()` without a recorded reason,
    but it is a real variable in both versions, so it stays reachable."""
    assert "leaching_from_plt" in configuration.variables
    for selection in configuration.selection_names():
        assert "leaching_from_plt" not in configuration.selected_keys(selection)


def test_a_selection_retaining_nothing_is_refused(tmp_path):
    document = minimal_document()
    document["selections"] = {"only_v11": {"variables": ["Cmulch"]}}
    configuration = DailyOutputConfiguration.from_file(write(tmp_path, document))
    with pytest.raises(OutputConfigurationError) as error:
        configuration.var_mod("only_v11", "stics")
    assert "aucune variable" in str(error.value)


@pytest.mark.parametrize("document, message", [
    ({"version": 2}, "Version"),
    ({"selections": {"x": {"variables": []}}}, "liste non vide"),
    ({"selections": {"x": {"variables": ["absente"]}}}, "inconnue"),
    ({"selections": {"x": {"variables": ["et", "et"]}}}, "dupliquee"),
])
def test_a_broken_catalogue_is_refused_with_its_reason(tmp_path, document, message):
    with pytest.raises(OutputConfigurationError) as error:
        DailyOutputConfiguration.from_file(
            write(tmp_path, minimal_document(**document))
        )
    assert message in str(error.value)


def test_a_variable_shadowing_an_identity_column_is_refused(tmp_path):
    document = minimal_document()
    document["variables"]["jul"] = {"models": ["stics"]}
    document["selections"]["all"]["variables"].append("jul")
    with pytest.raises(OutputConfigurationError) as error:
        DailyOutputConfiguration.from_file(write(tmp_path, document))
    assert "identite" in str(error.value)


# --- the schema, which is where a changed selection used to break


def existing_table(path, columns):
    connection = sqlite3.connect(path)
    pd.DataFrame(columns).to_sql("SticsDailyOutput", connection, index=False)
    return connection


def test_adding_a_variable_no_longer_kills_the_insertion(tmp_path, configuration):
    """The defect this whole change exists for.

    Before the reconciliation, this raised `table SticsDailyOutput has no
    column named et` and the run died after the engine had already run.
    """
    connection = existing_table(
        tmp_path / "m.db",
        {"Model": ["Stics"], "Idsim": ["1"], "jul": [1], "lai(n)": [0.5]},
    )
    wider = pd.DataFrame(
        {"Model": ["Stics"], "Idsim": ["1"], "jul": [2], "lai(n)": [0.6],
         "et": [2.1]}
    )
    added = configuration.replace_model_daily_rows(connection, wider, "Stics")
    assert "et" in added
    rows = connection.execute(
        'SELECT jul, "lai(n)", et FROM SticsDailyOutput'
    ).fetchall()
    assert rows == [(2, 0.6, 2.1)]


def test_only_this_model_is_replaced(tmp_path, configuration):
    connection = existing_table(
        tmp_path / "m.db",
        {"Model": ["Stics", "Dssat"], "Idsim": ["1", "1"], "jul": [1, 1],
         "lai(n)": [0.5, 0.9]},
    )
    frame = pd.DataFrame(
        {"Model": ["Stics"], "Idsim": ["1"], "jul": [7], "lai(n)": [0.1]}
    )
    configuration.replace_model_daily_rows(connection, frame, "Stics")
    assert connection.execute(
        "SELECT Model, jul FROM SticsDailyOutput ORDER BY Model"
    ).fetchall() == [("Dssat", 1), ("Stics", 7)]


def test_a_missing_table_is_created_with_the_identity_columns(tmp_path, configuration):
    connection = sqlite3.connect(tmp_path / "m.db")
    frame = pd.DataFrame(
        {"Model": ["Stics"], "Idsim": ["1"], "SeasonOrder": [1], "Texte": [""],
         "jul": [1], "lai(n)": [0.4]}
    )
    configuration.replace_model_daily_rows(connection, frame, "Stics")
    columns = [
        row[1] for row in connection.execute('PRAGMA table_info("SticsDailyOutput")')
    ]
    assert columns[:5] == ["Model", "Idsim", "SeasonOrder", "Texte", "jul"]
    assert "lai(n)" in columns


def test_the_schema_follows_the_frame_not_the_selection(tmp_path, configuration):
    """A variable asked for but not produced must not create an empty column."""
    connection = sqlite3.connect(tmp_path / "m.db")
    frame = pd.DataFrame(
        {"Model": ["Stics"], "Idsim": ["1"], "jul": [1], "lai(n)": [0.4]}
    )
    configuration.replace_model_daily_rows(connection, frame, "Stics")
    columns = {
        row[1] for row in connection.execute('PRAGMA table_info("SticsDailyOutput")')
    }
    assert "Cmulch" not in columns


def test_ensure_daily_columns_widens_without_deleting(tmp_path, configuration):
    """The v9 resume path: rows from an earlier run must survive."""
    connection = existing_table(
        tmp_path / "m.db",
        {"Model": ["Stics"], "Idsim": ["1"], "jul": [1], "lai(n)": [0.5]},
    )
    chunk = pd.DataFrame(
        {"Model": ["Stics"], "Idsim": ["1"], "jul": [2], "lai(n)": [0.6],
         "et": [2.1]}
    )
    assert "et" in configuration.ensure_daily_columns(connection, chunk)
    chunk.to_sql("SticsDailyOutput", connection, if_exists="append", index=False)
    assert connection.execute(
        "SELECT count(*) FROM SticsDailyOutput"
    ).fetchone()[0] == 2
