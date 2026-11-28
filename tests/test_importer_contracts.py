"""The two contract files of the import, and the invariants they promise.

`experiment.py` and `changeset.py` are the types every other part of the
import is written against -- six work streams can start once these are
agreed (`docs/dssat_import_architecture.md` section 9). Nothing else of the
import exists yet, so these tests are the specification: they hold the
promises the other streams will rely on.

The last test is the one that will break first and most usefully: it checks
`OverrideLevel` against the real `MasterInput` schema, so a migration that
renames a key column fails here instead of inside a half-written
transaction.
"""

import json
import sqlite3

import pytest

from modfilegen.Importer import changeset as cs
from modfilegen.Importer import provenance as pr
from modfilegen.Importer.DssatImporter import experiment as ex

ORIGIN = pr.Origin("Maize/BRPI0202.MZX", 79, "*PLANTING DETAILS", "PPOE", 1)


def a_value(value=5.0, raw="    5", origin=ORIGIN):
    return pr.sourced(value, raw, origin)


# --- provenance ------------------------------------------------------------


def test_an_origin_prints_where_a_reader_should_look():
    assert str(ORIGIN) == "Maize/BRPI0202.MZX:79 *PLANTING DETAILS PPOE lvl 1"


def test_a_derived_value_keeps_every_origin_once():
    """An irrigation offset is a date minus a sowing date, so it comes from
    both -- and from the sowing date once even if two rules read it."""
    sowing = pr.sourced(150, "02150", pr.Origin("x.MZX", 79, "*P", "PDATE"))
    date = pr.sourced(170, "02170", pr.Origin("x.MZX", 85, "*I", "IDATE"))

    offset = pr.derived(20, date, sowing, sowing)

    assert offset.value == 20
    assert len(offset.origins) == 2
    assert offset.where() == "x.MZX:85 *I IDATE + x.MZX:79 *P PDATE"


def test_a_converted_value_keeps_its_provenance():
    """Every inverse in conversions.py goes through this: the arithmetic
    changes the value and must not change where it came from."""
    original = a_value(0.108, "  .108")

    converted = original.with_value(12.0)

    assert converted.value == 12.0
    assert converted.origins == original.origins
    assert converted.raw == "  .108"


def test_minus_99_is_absent_rather_than_a_number():
    assert pr.sourced(None, "  -99", ORIGIN).absent
    assert not a_value().absent


def test_a_column_read_and_never_declared_is_reported():
    """The rule that makes a quietly incomplete parser impossible."""
    ledger = pr.Ledger("BRPI0202MZ")
    ledger.declare("*PLANTING DETAILS", "PPOE", pr.Coverage.MAPPED)

    missing = ledger.undeclared([
        ("*PLANTING DETAILS", "PPOE"),
        ("*PLANTING DETAILS", "PLWT"),
    ])

    assert missing == ["*PLANTING DETAILS.PLWT"]


def test_a_dropped_column_must_say_why():
    ledger = pr.Ledger("BRPI0202MZ")

    with pytest.raises(ValueError, match="without a reason"):
        ledger.declare("*GENERAL", "NOTES", pr.Coverage.DROPPED)

    assert ledger.declare(
        "*GENERAL", "NOTES", pr.Coverage.DROPPED, reason="held as free text"
    ).reason


def test_the_ledger_separates_derived_values_from_measured_ones():
    """A non-invertible conversion is not a defect, but a reader of the
    database must not mistake its result for a measurement."""
    ledger = pr.Ledger("BRPI0202MZ")
    ledger.record("soil.slll", "SoilLayers.wwp", a_value(12.0))
    ledger.record(
        "soil.ssat", "SoilLayers.ssat", a_value(0.42),
        conversion=pr.Conversion.NOT_INVERTIBLE,
        inverts="dssatsoilconverter:resolve_ssat",
    )

    derived = ledger.derived_values()

    assert [entry.rule for entry in derived] == ["soil.ssat"]
    assert derived[0].inverts == "dssatsoilconverter:resolve_ssat"
    assert ledger.rules() == {"soil.slll": 1, "soil.ssat": 1}


def test_the_ledger_is_readable_as_jsonl():
    ledger = pr.Ledger("BRPI0202MZ")
    ledger.record("planting.ppoe", "CropManagementParameterOverrides",
                  a_value(), parameter="PLTPOP")
    ledger.declare("*PLANTING DETAILS", "PPOE", pr.Coverage.MAPPED)

    lines = [json.loads(line) for line in ledger.to_jsonl().splitlines()]

    assert [line["kind"] for line in lines] == ["write", "coverage"]
    assert lines[0]["parameter"] == "PLTPOP"
    assert lines[0]["origin"] == str(ORIGIN)


# --- the intermediate representation ---------------------------------------


def test_a_section_refuses_a_column_it_does_not_declare():
    """A typo in a mapping rule must fail, not resolve to nothing and let
    the writer fall back to a dictionary default."""
    with pytest.raises(ex.UnknownColumn, match="PPEO"):
        ex.PlantingLevel(number=1, fields={"PPEO": a_value()})

    level = ex.PlantingLevel(number=1, fields={"PPOE": a_value()})
    with pytest.raises(ex.UnknownColumn, match="PPEO"):
        level["PPEO"]
    with pytest.raises(ex.UnknownColumn, match="PPEO"):
        level.get("PPEO")


def test_a_declared_but_absent_column_is_told_apart_from_an_unknown_one():
    level = ex.PlantingLevel(number=1, fields={"PPOE": a_value()})

    with pytest.raises(ex.UnknownColumn, match="did not write it"):
        level["PLWT"]
    assert level.get("PLWT") is None
    assert level.get("PLWT", 0.0) == 0.0
    assert "PLWT" not in level
    assert level.present() == ("PPOE",)


def test_a_minus_99_column_reads_as_absent():
    level = ex.PlantingLevel(
        number=1,
        fields={"PPOE": a_value(), "PLWT": pr.sourced(None, "  -99", ORIGIN)},
    )

    assert "PLWT" not in level
    assert level.get("PLWT", "none") == "none"
    assert level.present() == ("PPOE",)


def test_a_treatment_is_a_vector_of_pointers():
    treatment = ex.Treatment(number=5, fields={
        "N": a_value(5, "5"), "TNAME": a_value("AG9010 - IRRIGATED", "x"),
        "CU": a_value(1, "1"), "FL": a_value(2, "2"), "MI": a_value(1, "1"),
        "MR": a_value(0, "0"),
    })

    assert treatment.name == "AG9010 - IRRIGATED"
    assert treatment.points_at("FL") == 2
    assert treatment.uses("MI")
    assert not treatment.uses("MR")       # 0 means no level
    assert not treatment.uses("MC")       # absent means no level
    with pytest.raises(ex.UnknownColumn, match="not a treatment pointer"):
        treatment.points_at("TNAME")


def test_an_experiment_resolves_a_pointer_to_its_level():
    planting = ex.PlantingLevel(number=1, fields={"PPOE": a_value()})
    treatment = ex.Treatment(number=1, fields={
        "MP": a_value(1, "1"), "MI": a_value(0, "0"), "MF": a_value(3, "3"),
    })
    experiment = ex.Experiment(
        code="BRPI0202MZ", crop="MZ", source_file="Maize/BRPI0202.MZX",
        treatments=(treatment,), planting={1: planting},
    )

    assert experiment.level_for(treatment, "MP") is planting
    assert experiment.level_for(treatment, "MI") is None
    with pytest.raises(KeyError, match="does not define"):
        experiment.level_for(treatment, "MF")


def test_the_declared_code_is_kept_and_the_mismatch_reported():
    """Five files of dssat-csm-data declare a code that is not their own,
    four of them colliding with another experiment. The file name is the
    key; the header is data."""
    experiment = ex.Experiment(
        code="AGZG1502AL", crop="AL",
        source_file="Alfalfa/AGZG1502.ALX", declared_code="AGZG1501AL",
    )

    assert experiment.declared_code_disagrees
    assert not ex.Experiment(
        code="BRPI0202MZ", crop="MZ", source_file="x",
        declared_code="brpi0202mz",
    ).declared_code_disagrees


def test_read_columns_reaches_sub_rows_and_reports_each_once():
    """An irrigation level's applications are sub-rows, and their columns
    must reach the coverage check too."""
    application = ex.IrrigationLevel(number=1, fields={
        "IDATE": a_value("02072", "02072"), "IRVAL": a_value(20.0, "  20"),
    })
    level = ex.IrrigationLevel(
        number=1,
        fields={"EFIR": a_value(1.0, "   1")},
        rows=(application, application),
    )
    experiment = ex.Experiment(
        code="BRPI0202MZ", crop="MZ", source_file="x", irrigation={1: level},
    )

    read = experiment.read_columns()

    assert read.count(("*IRRIGATION AND WATER MANAGEMENT", "IDATE")) == 1
    assert ("*IRRIGATION AND WATER MANAGEMENT", "EFIR") in read


def test_weather_days_are_not_sourced_field_by_field():
    """Not because a weather row crosses unchanged -- WIND is km/day
    against m/s and DATE is yyddd -- but because the provenance of a
    weather value is computable: every day of a series goes through the
    same rules in the same columns, with no level and no layout that
    varies, so (file, line, column) is the whole of it."""
    day = ex.WeatherDay(date="02001", line=5, values={"SRAD": 20.1, "RAIN": 0.0})
    series = ex.WeatherSeries(
        station="BRPI",
        header=ex.Level(number=1, fields={}),
        days=(day, ex.WeatherDay(date="03001", line=366, values={})),
    )

    assert day.line == 5
    assert series.years == (2, 3)


def test_a_weather_conversion_is_recorded_once_for_the_whole_series():
    """The conversions are recorded, just not per day: one entry per rule
    per series, with the row count and the line range. Per day it would be
    582 783 entries over the corpus, saying nothing a reader could use."""
    ledger = pr.Ledger("BRPI0202MZ")

    entry = ledger.record_bulk(
        rule="weather.wind",
        target="RAclimateD.wind",
        rows=365,
        origin=pr.Origin("Weather/BRPI0201.WTH", 6, "@DATE", "WIND"),
        last_line=370,
        conversion=pr.Conversion.INVERTIBLE,
        inverts="dssatweatherconverter_v2:_append_weather_rows",
    )

    assert entry.written == 365
    assert entry.raw == "365 rows, lines 6-370"
    assert entry.inverts == "dssatweatherconverter_v2:_append_weather_rows"
    assert len(ledger) == 1


def test_the_wind_conversion_loses_representation_and_not_behaviour():
    """DSSAT holds km/day as a whole number, MasterInput m/s. 173 km/day
    stores as 2.002315 m/s and not 2.0 -- but it reprints as 173, so the
    regenerated file is identical and the run cannot differ. That is the
    difference between losing a representation and losing a behaviour,
    which is why the round trip compares outputs."""
    for printed in (1, 173, 500):
        stored = printed / 86.4
        assert f"{stored * 86.4:6.0f}".strip() == str(printed)
    assert 173 / 86.4 != 2.0


# --- the change set --------------------------------------------------------


def test_a_row_must_carry_the_columns_it_calls_its_key():
    with pytest.raises(ValueError, match="key columns"):
        cs.Row(table="Soil", values={"albedo": 0.13}, key=("IdSoil",))


def test_the_same_identity_twice_is_refused_before_the_database_sees_it():
    builder = cs.ChangeSetBuilder("BRPI0202MZ")
    builder.add_row("CropManagement", {"idMangt": "T1", "SeasonOrder": 1},
                    key=("idMangt", "SeasonOrder"))

    with pytest.raises(ValueError, match="produced twice"):
        builder.add_row("CropManagement", {"idMangt": "T1", "SeasonOrder": 1},
                        key=("idMangt", "SeasonOrder"))


def test_a_shared_row_reports_which_fields_differ():
    """"This soil already exists" is not actionable; "its SLLL differs"
    is."""
    row = cs.Row(table="Soil", values={"IdSoil": "BRPI020001", "albedo": 0.13,
                                       "ph": 5.8}, key=("IdSoil",))

    assert row.differs_from({"IdSoil": "BRPI020001", "albedo": 0.13,
                             "ph": 5.8}) == ()
    assert row.differs_from({"IdSoil": "BRPI020001", "albedo": 0.2,
                             "ph": 5.8}) == ("albedo",)
    # SQLite is loose about types; a textual comparison would invent a
    # difference here.
    assert row.differs_from({"IdSoil": "BRPI020001", "albedo": "0.13",
                             "ph": "5.80"}) == ()


def test_an_override_must_be_qualified_by_its_own_level():
    with pytest.raises(ValueError, match="idOperation"):
        cs.OverrideRow(cs.OverrideLevel.OPERATION, "dssat",
                       "dssat_x_fertilizer", "IFTYPE", "FE005")

    with pytest.raises(ValueError, match="not qualified by"):
        cs.OverrideRow(cs.OverrideLevel.POINT, "dssat", "dssat_weather_site",
                       "WNDHT", 2.0, {"idPoint": "BRPI", "idMangt": "T1"})


def test_a_soil_override_defaults_to_the_whole_profile():
    """NumLayer 0 is the whole profile, as the migration declares."""
    row = cs.OverrideRow(
        cs.OverrideLevel.SOIL, "dssat", "dssat_soil_site", "SLPF", 1.0,
        {"IdSoil": "BRPI020001"},
    ).as_row()

    assert row.values["NumLayer"] == 0
    assert row.key == ("Model", "TargetTable", "Parameter", "IdSoil",
                       "NumLayer")


def test_an_override_records_the_champ_and_its_origin():
    builder = cs.ChangeSetBuilder("BRPI0202MZ")

    builder.add_override(
        cs.OverrideLevel.CROP_SEASON, "dssat_x_planting_detail", "PLTPOP",
        a_value(), idMangt="BRPI0202MZ_T1", SeasonOrder=1, PlantOrder=1,
        rule="planting.ppoe",
    )
    builder.ledger.declare("*PLANTING DETAILS", "PPOE", pr.Coverage.MAPPED)
    change = builder.build([("*PLANTING DETAILS", "PPOE")])

    entry, = change.ledger.entries
    assert entry.rule == "planting.ppoe"
    assert entry.parameter == "PLTPOP"          # the Champ, not PPOE
    assert entry.origins[0].column == "PPOE"    # and the file's own name
    assert change.tables() == ("CropManagementParameterOverrides",)
    assert len(change) == 1


def test_building_refuses_an_import_with_an_undeclared_column():
    builder = cs.ChangeSetBuilder("BRPI0202MZ")

    with pytest.raises(ValueError, match="never *declared"):
        builder.build([("*PLANTING DETAILS", "PLWT")])


def test_a_change_set_is_frozen_once_built():
    builder = cs.ChangeSetBuilder("BRPI0202MZ")
    builder.add_row("Soil", {"IdSoil": "S1"}, key=("IdSoil",))
    change = builder.build()

    with pytest.raises(Exception):
        change.rows = ()
    builder.add_row("Soil", {"IdSoil": "S2"}, key=("IdSoil",))
    assert len(change.rows) == 1, "a built change set does not follow its builder"


def test_shared_tables_are_named_so_the_repository_can_compare_them():
    change = cs.ChangeSetBuilder("BRPI0202MZ").build()

    assert change.is_shared("Soil")
    assert change.is_shared("RAclimateD")
    assert not change.is_shared("CropManagement")


# --- the contract against the real schema ----------------------------------


def test_every_override_level_matches_the_masterinput_schema(masterinput_copy):
    """The test that should break first when a migration moves something.

    Each OverrideLevel names a real table, and every key column it claims
    exists on that table -- so a renamed column fails here and not inside
    a half-written transaction.
    """
    connection = sqlite3.connect(str(masterinput_copy))
    try:
        for level in cs.OverrideLevel:
            columns = {
                row[1].casefold()
                for row in connection.execute(
                    f"PRAGMA table_info({level.value})"
                )
            }
            assert columns, f"{level.value} is not a table of MasterInput"
            for shared in ("Model", "TargetTable", "Parameter", "Value"):
                assert shared.casefold() in columns, (level, shared)
            for key in level.keys:
                assert key.casefold() in columns, (level, key)
    finally:
        connection.close()
