"""Mapping an experiment into MasterInput, writing it, and the command.

Streams D, E and F of `docs/dssat_import_architecture.md` section 9. The
three rules this holds:

* **the delta rule** -- an override exists only when the value differs from
  the resolved dictionary default;
* **the Champ rule** -- a row names the dictionary Champ, never the model
  file's column;
* **the coverage rule** -- every column read ends in one of four states,
  and `build()` refuses an import that left one out.

The end-to-end tests import `Maize/BRPI0202.MZX` for real: 8 treatments, 2
soils, 2 sets of initial conditions, 30 irrigations, a year of weather.
"""

import sqlite3
from pathlib import Path

import pytest

from modfilegen.Importer import repository
from modfilegen.Importer.DssatImporter import conversions as cv
from modfilegen.Importer.DssatImporter import identity, mapping, xfile
from modfilegen.Importer.DssatImporter import solfile, wthfile
from modfilegen.Importer.DssatImporter.defaults import DefaultOracle
from modfilegen.Importer.provenance import Coverage
from modfilegen.parameter_resolver import ParameterResolver
from modfilegen import import_command

CORPUS = Path("/home/midingoyi/projects/dssat-csm-data")
X_FILE = CORPUS / "Maize" / "BRPI0202.MZX"
needs_corpus = pytest.mark.skipif(
    not X_FILE.is_file(), reason="dssat-csm-data is not on this machine"
)


# --- identity --------------------------------------------------------------


def test_the_ids_say_where_they_came_from():
    assert identity.management("BRPI0202MZ", 5) == "BRPI0202MZ_T5"
    # The season is part of a policy and an operation id: two seasons of
    # a rotation may point at the same level, and their dates are stored
    # relative to each one's own sowing, so the same DSSAT application
    # becomes two different offsets. UFGA7804 is the case that showed it.
    assert identity.policy("BRPI0202MZ", "MI", 1) == "BRPI0202MZ_MI1S1"
    assert identity.policy("BRPI0202MZ", "MI", 1, 3) == "BRPI0202MZ_MI1S3"
    assert identity.operation("BRPI0202MZ", "MI", 1, 3) == \
        "BRPI0202MZ_MI1S1_3"
    assert identity.initial_conditions("BRPI0202MZ", 2) == "BRPI0202MZ_IC2"
    assert identity.simulation("BRPI", 2002, "BRPI0202MZ_T5") == \
        "BRPI_2002_BRPI0202MZ_T5_1"


def test_a_shared_entity_is_not_namespaced():
    """A DSSAT soil id and a station code are already namespaced by
    institute and site, and two experiments at one site use the same
    ones."""
    assert identity.soil("BRPI020001") == "BRPI020001"
    assert identity.point("BRPI0201") == "BRPI"


def test_an_id_too_long_for_its_column_is_refused():
    """idMangt is VARCHAR(50); a silently truncated id collides with its
    neighbour."""
    with pytest.raises(ValueError, match="characters, over the 50"):
        identity.management("X" * 60, 1)


# --- conversions, each paired with the export it inverts -------------------


def test_the_century_of_a_two_digit_year():
    """UFGA7601 is a 1976 experiment and BRPI0202 a 2002 one, which is
    what the pivot at 30 says."""
    assert cv.yyddd_to_date("02072") == (2002, 72)
    assert cv.yyddd_to_date("76001") == (1976, 1)
    assert cv.date_to_doy("02072") == 72


def test_the_wind_inverse_loses_representation_and_not_behaviour():
    """173 km/day stores as 2.002315 m/s and not 2.0, because DSSAT never
    held a value in m/s -- and it reprints as 173."""
    stored = cv.wind_from_km_per_day(173)

    assert round(stored, 6) == 2.002315
    assert f"{stored * 86.4:6.0f}".strip() == "173"
    assert cv.wind_from_km_per_day(None) is None


def test_the_fine_earth_inverse_needs_its_context():
    """SLLL, SDUL, SSAT, SLOC and SLNI are all multiplied by the
    fine-earth fraction on the way out, so SLCF must be read first."""
    # dssatsoilconverter: SLLL = wwp / 100 * (1 - cf/100)
    assert cv.from_fine_earth(0.17 * 0.9, 10.0, percent=True) == \
        pytest.approx(17.0)
    assert cv.from_fine_earth(None, 10.0) is None


def test_the_initial_water_inverse():
    """Inverts dssatxconverter:initial_water_content."""
    assert cv.available_water_percent(0.225, 0.17, 0.28) == pytest.approx(50.0)
    assert cv.available_water_percent(0.2, 0.2, 0.2) is None


# --- the delta rule --------------------------------------------------------


@pytest.fixture
def oracle(masterinput_copy, modelsdictionary_db):
    master = sqlite3.connect(str(masterinput_copy))
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        yield DefaultOracle(ParameterResolver(dictionary, master))
    finally:
        master.close()
        dictionary.close()


def test_a_value_equal_to_the_default_is_not_stored(oracle):
    """The override tables hold the delta between an experiment and what
    the model would do anyway."""
    table = "dssat_x_planting_detail"

    assert float(oracle.default(table, "ROWSPC")) == 75.0
    assert not oracle.is_delta(table, "ROWSPC", 75.0)
    assert oracle.is_delta(table, "ROWSPC", 80.0)
    assert not oracle.is_delta(table, "ROWSPC", None)


def test_a_code_is_compared_without_case_or_padding(oracle):
    table = "dssat_x_irrigation_water_data"

    assert not oracle.is_delta(table, "IRRCOD", " ir002 ")
    assert oracle.is_delta(table, "IRRCOD", "IR004")


def test_an_undeclared_champ_fails_where_it_was_named(oracle):
    """An override of a Champ the dictionary does not declare is refused
    at prefetch, so the mistake belongs in the rule that named it."""
    with pytest.raises(KeyError, match="not a 'dssat' parameter"):
        oracle.is_delta("dssat_x_planting_detail", "PLRS", 80.0)


def test_the_oracle_asks_the_resolver_rather_than_the_dictionary(oracle):
    """defaultValueOtherSource has priority over Default_Value_Datamill,
    and the import must not reimplement that rule or the two directions
    drift apart. ICRID is 10 in one column and 0 in the other."""
    assert float(oracle.default("dssat_x_initial_condition", "ICRID")) == 0.0


# --- mapping one experiment ------------------------------------------------


@pytest.fixture
def mapped(masterinput_copy, modelsdictionary_db):
    experiment = xfile.read_x_file(X_FILE)
    soils = {
        code: solfile.find_profile(code, CORPUS / "Soil")
        for code in {
            field.get("ID_SOIL") for field in experiment.fields_.values()
            if field.get("ID_SOIL")
        }
    }
    weather = {
        wthfile.station_key(station): wthfile.read_station(station, CORPUS / "Weather")
        for station in {
            field.get("WSTA") for field in experiment.fields_.values()
            if field.get("WSTA")
        }
    }
    master = sqlite3.connect(str(masterinput_copy))
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        oracle = DefaultOracle(ParameterResolver(dictionary, master))
        yield mapping.map_experiment(
            experiment, oracle, soils, weather,
        ), experiment
    finally:
        master.close()
        dictionary.close()


def _rows(change, table):
    return change.rows_of(table)


@needs_corpus
def test_one_management_and_one_simulation_per_treatment(mapped):
    change, experiment = mapped

    assert len(experiment.treatments) == 8
    assert len(_rows(change, "CropManagement")) == 8
    assert len(_rows(change, "SimUnitList")) == 8
    assert {row.values["idExperiment"] for row
            in _rows(change, "SimUnitList")} == {"BRPI0202MZ"}


@needs_corpus
def test_a_level_several_treatments_share_is_written_once(mapped):
    """Treatments 1 to 4 of BRPI0202 all point at fertiliser level 1, and
    all eight at the same station. The row is produced once."""
    change, _ = mapped

    assert len(_rows(change, "Coordinates")) == 1
    assert len(_rows(change, "RAclimateD")) == 365
    assert len(_rows(change, "IrrigationFOperations")) == 30
    assert len(_rows(change, "Soil")) == 2        # rainfed and irrigated


@needs_corpus
def test_the_sowing_date_becomes_a_day_of_year_and_a_start_year(mapped):
    change, _ = mapped
    management = _rows(change, "CropManagement")[0]
    simulation = _rows(change, "SimUnitList")[0]

    assert management.values["sowingdate"] == 72      # from PDATE 02072
    assert management.values["sdens"] == 7.0          # PPOP, at seeding
    assert simulation.values["StartYear"] == 2002


@needs_corpus
def test_an_irrigation_date_becomes_an_offset_from_sowing(mapped):
    """DSSAT dates an application absolutely and MasterInput relative to
    sowing, which is a conversion needing the sowing date as context."""
    change, _ = mapped
    first = _rows(change, "IrrigationFOperations")[0]

    assert first.values["DIrrigation"] == 3           # 02075 minus 02072
    assert first.values["IrrigationAmount"] == 7.0


@needs_corpus
def test_a_soil_layer_is_stored_on_fine_earth(mapped):
    """The export multiplies five values by the fine-earth fraction, so
    the import divides -- and BRPI020001 has no coarse fragments, which is
    why 0.170 comes back as 17.0% and not something else."""
    change, _ = mapped
    layers = [
        row for row in _rows(change, "SoilLayers")
        if row.values["idsoil"] == "BRPI020001"
    ]

    assert [row.values["NumLayer"] for row in layers] == [1, 2, 3]
    assert [row.values["Lup"] for row in layers] == [0.0, 20.0, 40.0]
    assert layers[0].values["Wwp"] == pytest.approx(17.0)
    assert layers[0].values["Wfc"] == pytest.approx(28.0)
    assert layers[0].values["OrganicC"] == pytest.approx(1.40)


@needs_corpus
def test_an_override_names_the_champ_and_not_the_file_column(mapped):
    """PLRS in the file is ROWSPC in the database, PPOE is PLTPOP, IROP is
    IRRCOD. The resolver refuses a row naming the file's spelling."""
    change, _ = mapped
    champs = {
        (override.target_table, override.parameter)
        for override in change.overrides
    }

    assert ("dssat_x_planting_detail", "ROWSPC") in champs
    assert ("dssat_x_planting_detail", "PLTPOP") in champs
    assert ("dssat_x_planting_detail", "SDEPHT") in champs
    assert ("dssat_x_fertilizer", "IFTYPE") in champs
    assert not any(parameter in ("PLRS", "PPOE", "PLDP", "IROP", "FMCD")
                   for _, parameter in champs)


@needs_corpus
def test_the_emerged_population_becomes_an_override(mapped):
    """BRPI0202 sows 7 and gets 5 up. PPOP is data on CropManagement and
    PPOE is the PLTPOP override -- the pair that started this work."""
    change, _ = mapped
    pltpop = [
        override for override in change.overrides
        if override.parameter == "PLTPOP"
    ]

    assert {float(override.value) for override in pltpop} == {5.0}
    assert _rows(change, "CropManagement")[0].values["sdens"] == 7.0


@needs_corpus
def test_every_column_read_ends_in_one_of_four_states(mapped):
    """The coverage rule. `build()` has already refused anything left
    out, so this checks the shape of the answer rather than its presence.
    """
    change, experiment = mapped
    declared = change.ledger.declared()

    for section, column in experiment.read_columns():
        assert f"{section}.{column}" in declared, (section, column)
    assert set(declared.values()) <= set(Coverage)


@needs_corpus
def test_a_dropped_column_says_why(mapped):
    change, _ = mapped

    dropped = [
        entry for entry in change.ledger.coverage
        if entry.state is Coverage.DROPPED
    ]
    assert dropped
    assert all(entry.reason for entry in dropped)


@needs_corpus
def test_every_written_value_has_an_origin(mapped):
    """A value that cannot say where it came from is the row nobody can
    audit three years later."""
    change, _ = mapped

    assert len(change.ledger.entries) > 50
    for entry in change.ledger.entries:
        assert entry.origins
        assert entry.origins[0].file.endswith((".MZX", ".SOL", ".WTH"))


# --- writing ---------------------------------------------------------------


@needs_corpus
def test_an_import_lands_whole(masterinput_copy, modelsdictionary_db, mapped):
    change, _ = mapped
    connection = sqlite3.connect(str(masterinput_copy))
    try:
        written = repository.write(change, connection)

        assert written["RAclimateD"] == 365
        assert connection.execute(
            "SELECT count(*) FROM SimUnitList WHERE idExperiment = ?",
            ("BRPI0202MZ",),
        ).fetchone()[0] == 8
    finally:
        connection.close()


@needs_corpus
def test_a_second_import_is_refused_rather_than_doubling_the_rows(
    masterinput_copy, mapped
):
    """Deterministic ids make a re-import possible; they do not make it
    silent, because it would destroy whatever was edited by hand since."""
    change, _ = mapped
    connection = sqlite3.connect(str(masterinput_copy))
    try:
        repository.write(change, connection)

        with pytest.raises(repository.Conflict, match="already in this"):
            repository.write(change, connection)
        repository.write(change, connection, replace=True)

        assert connection.execute(
            "SELECT count(*) FROM CropManagement WHERE idMangt LIKE 'BRPI%'"
        ).fetchone()[0] == 8
    finally:
        connection.close()


@needs_corpus
def test_a_shared_soil_that_disagrees_is_refused_by_name(
    masterinput_copy, mapped
):
    """Another experiment depends on that row, so changing it would alter
    a simulation nobody touched. The message names the columns."""
    change, _ = mapped
    connection = sqlite3.connect(str(masterinput_copy))
    try:
        # As if a previous import had put this soil there with another
        # albedo. The experiment itself has not been imported, so the
        # refusal is about the shared row and not about the experiment.
        connection.execute(
            "INSERT INTO Soil (IdSoil, albedo, SoilOption)"
            " VALUES ('BRPI020001', 0.99, 'detailed')"
        )
        connection.commit()

        with pytest.raises(repository.Conflict, match="albedo"):
            repository.write(change, connection)
        assert connection.execute(
            "SELECT count(*) FROM GeneralInformation"
        ).fetchone()[0] == 0, "nothing was written"
    finally:
        connection.close()


def test_a_database_older_than_a_migration_says_so(
    masterinput_copy, modelsdictionary_db
):
    from modfilegen.Importer.changeset import ChangeSetBuilder
    builder = ChangeSetBuilder("X")
    builder.add_row("GeneralInformation", {"idExperiment": "X"},
                    key=("idExperiment",))
    change = builder.build()
    connection = sqlite3.connect(str(masterinput_copy))
    try:
        connection.execute("DROP TABLE GeneralInformation")
        connection.commit()

        with pytest.raises(repository.Conflict, match="predates a migration"):
            repository.write(change, connection)
    finally:
        connection.close()


# --- the command -----------------------------------------------------------


@needs_corpus
def test_the_command_imports_and_reports(
    masterinput_copy, modelsdictionary_db, tmp_path, capsys
):
    from modfilegen import cli

    status = cli.main([
        "import", str(X_FILE),
        "--model", "dssat",
        "--master-input", str(masterinput_copy),
        "--models-dictionary", str(modelsdictionary_db),
        "--ledger", str(tmp_path / "ledger.jsonl"),
    ])
    printed = capsys.readouterr().out

    assert status == 0
    assert "BRPI0202MZ" in printed
    assert "8 treatments" in printed
    assert "coverage:" in printed
    assert (tmp_path / "ledger.jsonl").read_text().count("\n") > 100


@needs_corpus
def test_a_dry_run_writes_nothing(
    masterinput_copy, modelsdictionary_db, capsys
):
    from modfilegen import cli

    status = cli.main([
        "import", str(X_FILE),
        "--model", "dssat",
        "--master-input", str(masterinput_copy),
        "--models-dictionary", str(modelsdictionary_db),
        "--dry-run",
    ])
    connection = sqlite3.connect(str(masterinput_copy))
    try:
        remaining = connection.execute(
            "SELECT count(*) FROM GeneralInformation"
        ).fetchone()[0]
    finally:
        connection.close()

    assert status == 0
    assert "dry run" in capsys.readouterr().out
    assert remaining == 0


def test_a_missing_file_is_reported_and_not_traced(
    masterinput_copy, modelsdictionary_db, capsys
):
    from modfilegen import cli

    status = cli.main([
        "import", "nowhere/NOPE0101.MZX",
        "--model", "dssat",
        "--master-input", str(masterinput_copy),
        "--models-dictionary", str(modelsdictionary_db),
    ])

    assert status == 2
    assert "no such X file" in capsys.readouterr().out


def test_the_soil_and_weather_default_to_the_dssat_layout():
    """dssat-csm-data puts them in Soil/ and Weather/ beside the crop
    directories, which is the layout DSSAT itself installs."""
    x_file = Path("/corpus/Maize/BRPI0202.MZX")

    assert import_command._companion(None, x_file, "Soil").name == "Soil"
    assert import_command._companion("/elsewhere", x_file, "Soil") == \
        Path("/elsewhere")


# --- a date written as days after planting ---------------------------------


def test_a_relative_date_is_already_the_offset():
    """With the switch at 'D' the field is a DAP, which is what MasterInput
    stores, so the conversion is the identity. IPMAN.for:120 skips Y4K_DOY
    for IIRRI == 'D', and OM_Place.for:347 makes 0 the planting day."""
    assert cv.day_offset("08215", "0", True, "FERTI") == 0
    assert cv.day_offset("08215", "30", True, "FERTI") == 30
    # With 'R' the same field is a yyddd date and needs the arithmetic.
    assert cv.day_offset("08215", "08245", False, "FERTI") == 30
    assert cv.day_offset("08215", None, True, "FERTI") is None


def test_a_relative_date_that_is_not_a_count_is_refused():
    with pytest.raises(ValueError, match="should be a count of days"):
        cv.day_offset("08215", "early", True, "FERTI")


def test_a_negative_relative_date_is_refused_rather_than_stored():
    """DSSAT discards the record (IPMAN.for:126 jumps back to the read), so
    the operation does not happen -- which MasterInput cannot express. No
    row of the corpus takes this branch."""
    with pytest.raises(ValueError, match="negative day"):
        cv.day_offset("08215", "-99", True, "IRRIG")


@needs_corpus
def test_a_relative_fertiliser_and_irrigation_date_survive_the_import(
    masterinput_copy, modelsdictionary_db
):
    """UNSB0301.BGX writes FERTI D and IRRIG D, with FDATE 0 and IDATE 0, 4.

    Before this, days_between could not read '0' as a date and returned
    None: the fertiliser lost its date in silence, and the irrigation hit
    the NOT NULL on DIrrigation and raised a bare sqlite3.IntegrityError
    out of the import.
    """
    path = next(CORPUS.rglob("UNSB0301.BGX"))
    experiment = xfile.read_x_file(path)
    soils = {
        code: solfile.find_profile(code, CORPUS / "Soil")
        for code in {f.get("ID_SOIL") for f in experiment.fields_.values()
                     if f.get("ID_SOIL")}
    }
    weather = {
        wthfile.station_key(station): wthfile.read_station(station, CORPUS / "Weather")
        for station in {f.get("WSTA") for f in experiment.fields_.values()
                        if f.get("WSTA")}
    }
    master = sqlite3.connect(str(masterinput_copy))
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        oracle = DefaultOracle(ParameterResolver(dictionary, master))
        change = mapping.map_experiment(experiment, oracle, soils, weather)
    finally:
        master.close()
        dictionary.close()

    fertiliser = [row.values["Dferti"]
                  for row in change.rows_of("InorganicFOperations")]
    irrigation = [row.values["DIrrigation"]
                  for row in change.rows_of("IrrigationFOperations")]

    assert fertiliser[:3] == [0, 0, 0]
    assert irrigation[:3] == [0, 4, 8]
    assert None not in fertiliser and None not in irrigation


@needs_corpus
def test_a_relative_harvest_date_is_not_the_two_hundred_day_default(
    masterinput_copy, modelsdictionary_db
):
    """TRKO1501.SUX writes HARVS D and HDATE 136, sown 15125. days_between
    could not read '136', so DHarvest fell back on DEFAULT_HARVEST_DAYS and
    the season was harvested 64 days early."""
    path = next(CORPUS.rglob("TRKO1501.SUX"))
    experiment = xfile.read_x_file(path)
    soils = {
        code: solfile.find_profile(code, CORPUS / "Soil")
        for code in {f.get("ID_SOIL") for f in experiment.fields_.values()
                     if f.get("ID_SOIL")}
    }
    weather = {
        wthfile.station_key(station): wthfile.read_station(station, CORPUS / "Weather")
        for station in {f.get("WSTA") for f in experiment.fields_.values()
                        if f.get("WSTA")}
    }
    master = sqlite3.connect(str(masterinput_copy))
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        oracle = DefaultOracle(ParameterResolver(dictionary, master))
        change = mapping.map_experiment(experiment, oracle, soils, weather)
    finally:
        master.close()
        dictionary.close()

    season = change.rows_of("CropManagement")[0].values

    assert season["sowingdate"] == 125
    assert season["DHarvest"] == 136
    assert season["DHarvest"] != mapping.DEFAULT_HARVEST_DAYS


# --- the residues ----------------------------------------------------------


def test_a_concentration_crosses_as_a_fraction():
    """Inverts the 100 * NFerti of writeBlockResidues. Rounded, because
    2.00 / 100 is not exactly 0.02 in binary and a round-trip comparison
    would fail on the last digit."""
    assert mapping._percent_as_fraction(0.8) == 0.008
    assert mapping._percent_as_fraction(2.0) == 0.02
    assert mapping._percent_as_fraction(None) is None


def _map(path, masterinput_copy, modelsdictionary_db):
    experiment = xfile.read_x_file(path)
    soils = {
        code: solfile.find_profile(code, CORPUS / "Soil")
        for code in {f.get("ID_SOIL") for f in experiment.fields_.values()
                     if f.get("ID_SOIL")}
    }
    weather = {
        wthfile.station_key(station): wthfile.read_station(station, CORPUS / "Weather")
        for station in {f.get("WSTA") for f in experiment.fields_.values()
                        if f.get("WSTA")}
    }
    master = sqlite3.connect(str(masterinput_copy))
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        oracle = DefaultOracle(ParameterResolver(dictionary, master))
        return mapping.map_experiment(experiment, oracle, soils, weather)
    finally:
        master.close()
        dictionary.close()


@needs_corpus
def test_an_organic_application_becomes_a_policy_and_an_operation(
    masterinput_copy, modelsdictionary_db
):
    """UFGA8401.CPX applies 1000 kg/ha of RE001 on 84146, 0.8 % N, no P
    measured, incorporated to 15 cm, sown 84164.

    Before this the ten columns of *RESIDUES AND ORGANIC FERTILIZER were
    read and never used, so none of them reached a coverage state and the
    import was refused -- for 32 experiments of the corpus, under the
    message "read columns it never declared".
    """
    change = _map(next(CORPUS.rglob("UFGA8401.CPX")),
                  masterinput_copy, modelsdictionary_db)

    policy = change.rows_of("OrganicFertilizationPolicy")[0].values
    operation = change.rows_of("OrganicFOperations")[0].values

    assert policy["NumOrganicFerti"] == 1
    assert operation["OFertiPolicyCode"] == policy["OFertiPolicyCode"]
    assert operation["Dferti"] == -18              # 84146 is 18 days before
    assert operation["Qmanure"] == 1000.0
    assert operation["NFerti"] == 0.008            # RESN 0.8 %
    assert operation["PFerti"] is None             # RESP -99
    assert operation["In_OnManure"] == "in"        # RDEP 15, so incorporated
    # No carbon percentage in a DSSAT X file, so no C:N ratio to store.
    assert operation["CNferti"] is None


@needs_corpus
def test_the_residue_material_and_its_placement_become_a_reference_row(
    masterinput_copy, modelsdictionary_db
):
    """ListResidues says what a residue is called in each model, so a
    material DSSAT names has to become a row in it. The key carries the
    placement too, because MasterInput separates them -- the fixture pairs
    RE001 on the surface with RE001 ploughed in."""
    change = _map(next(CORPUS.rglob("UFGA8401.CPX")),
                  masterinput_copy, modelsdictionary_db)

    reference = change.rows_of("ListResidues")[0].values
    operation = change.rows_of("OrganicFOperations")[0].values

    assert reference["TypeResidues"] == "RE001_in"
    assert operation["TypeResidues"] == reference["TypeResidues"]
    assert reference["idresidueDssat"] == "RE001"
    # DSSAT says nothing about the other models' codes, and a guess here
    # would enter a table their converters read as fact.
    assert "Celsius" not in reference and "idresidueStics" not in reference


@needs_corpus
def test_the_incorporation_depth_is_kept_as_an_operation_override(
    masterinput_copy, modelsdictionary_db
):
    """In_OnManure models the placement and not the depth, so RDEP is
    stored twice: as the placement, and as DEPRES, which carries the
    number back. RINP is not stored, because 100 is its dictionary
    default -- the delta rule."""
    change = _map(next(CORPUS.rglob("UFGA8401.CPX")),
                  masterinput_copy, modelsdictionary_db)

    stored = {
        override.parameter: override.value
        for override in change.overrides
        if override.target_table == mapping.RESIDUE_TABLE
    }

    assert stored["DEPRES"] == "15"
    assert "RINP" not in stored
    assert "RESK" not in stored                    # -99, the default


@needs_corpus
def test_a_level_several_soils_share_becomes_one_set_per_conversion(
    masterinput_copy, modelsdictionary_db
):
    """GLOB1632.LTX, counted from the file: 36 treatments, 34 pointing at
    IC 1 and 2 at IC 2, their 9 fields naming 8 distinct profiles. The
    (IC, soil) pairs that actually occur are 9, so 9 sets -- not 36, not
    the 8 x 3 cross product, and nothing at all for IC 3, which the file
    defines and no treatment uses."""
    path = next(CORPUS.rglob("GLOB1632.LTX"))
    experiment = xfile.read_x_file(path)

    assert len(experiment.treatments) == 36
    assert sorted(experiment.initial_conditions) == [1, 2, 3]
    pointed = {t.points_at("IC") for t in experiment.treatments}
    assert pointed == {1, 2}
    pairs = {
        (t.points_at("IC"),
         experiment.fields_[t.points_at("FL")].get("ID_SOIL"))
        for t in experiment.treatments
    }
    assert len(pairs) == 9

    change = _map(path, masterinput_copy, modelsdictionary_db)
    sets = [row.values["idIni"] for row in change.rows_of("InitialConditions")]

    assert len(sets) == len(pairs)
    # The first conversion keeps the plain name; only the rest are suffixed.
    assert "GLOB1632LT_IC1" in sets and "GLOB1632LT_IC2" in sets
    assert "GLOB1632LT_IC3" not in sets


@needs_corpus
def test_import_replaces_the_whole_experiment(masterinput_copy, modelsdictionary_db):
    with sqlite3.connect(masterinput_copy) as connection, sqlite3.connect(modelsdictionary_db) as dictionary:
        connection.execute('DROP TABLE IF EXISTS SummaryOutput')
        connection.execute('CREATE TABLE SummaryOutput (old_value TEXT)')
        connection.execute("INSERT INTO SummaryOutput VALUES ('old')")
        connection.execute('CREATE TABLE DssatDailyOutput (old_value TEXT)')
        connection.execute("INSERT INTO DssatDailyOutput VALUES ('old')")
        connection.commit()
        models = connection.execute('SELECT * FROM Models').fetchall()
        change, *_ = import_command.import_experiment(
            X_FILE, connection, dictionary, CORPUS / 'Soil', CORPUS / 'Weather',
        )
        # No fixture rows survive, including operations and old overrides.
        for table in repository.EXPERIMENT_TABLES:
            exists = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND lower(name)=?", (table,),
            ).fetchone()
            if exists:
                expected = sum(row.table.lower() == table for row in change.all_rows())
                assert connection.execute(f'SELECT count(*) FROM "{exists[0]}"').fetchone()[0] == expected, table
        assert connection.execute('SELECT * FROM DssatDailyOutput').fetchall() == []
        assert connection.execute('SELECT * FROM Models').fetchall() == models
        # Re-import requires no flag and removes rows added since the last import.
        connection.execute("INSERT INTO SummaryOutput VALUES ('stale')")
        connection.commit()
        import_command.import_experiment(
            X_FILE, connection, dictionary, CORPUS / 'Soil', CORPUS / 'Weather',
        )
        assert connection.execute('SELECT count(*) FROM SummaryOutput').fetchone()[0] == 0


@needs_corpus
def test_replacement_rolls_back_the_cleanup_on_write_failure(masterinput_copy, mapped):
    change, _ = mapped
    with sqlite3.connect(masterinput_copy) as connection:
        before = list(connection.iterdump())
        connection.execute("""CREATE TEMP TRIGGER fail_import BEFORE INSERT ON GeneralInformation
                            BEGIN SELECT RAISE(ABORT, 'test import failure'); END""")
        with pytest.raises(sqlite3.IntegrityError, match='test import failure'):
            repository.write(change, connection, clear_existing=True)
        assert list(connection.iterdump()) == before


def test_replacement_with_valid_foreign_keys():
    from modfilegen.Importer.changeset import ChangeSetBuilder
    builder = ChangeSetBuilder("new")
    builder.add_row("GeneralInformation", {"idExperiment": "new"}, key=("idExperiment",))
    with sqlite3.connect(":memory:") as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("CREATE TABLE GeneralInformation (idExperiment TEXT PRIMARY KEY)")
        connection.execute("CREATE TABLE DssatDailyOutput (experiment TEXT REFERENCES GeneralInformation)")
        connection.execute("INSERT INTO GeneralInformation VALUES ('old')")
        connection.execute("INSERT INTO DssatDailyOutput VALUES ('old')")
        connection.commit()
        repository.write(builder.build(), connection, clear_existing=True)
        assert connection.execute("SELECT * FROM GeneralInformation").fetchall() == [("new",)]
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


@needs_corpus
def test_ic_zero_creates_one_default_set_and_exports_field_capacity(
    masterinput_copy, modelsdictionary_db,
):
    from modfilegen.Converter.DssatConverter import dssatxconverter
    from modfilegen.parameter_resolver import ParameterResolver
    with sqlite3.connect(masterinput_copy) as master, sqlite3.connect(modelsdictionary_db) as dictionary:
        change, *_ = import_command.import_experiment(
            CORPUS / 'Alfalfa' / 'AGZG1219.ALX', master, dictionary,
            CORPUS / 'Soil', CORPUS / 'Weather',
        )
        assert master.execute(
            'SELECT idIni, WStockinit, Ninit, NH4initf, option FROM InitialConditions'
        ).fetchall() == [('0', 100.0, 0.0, 0.0, 'simple')]
        assert master.execute('SELECT DISTINCT idIni FROM SimUnitList').fetchall() == [('0',)]
        assert master.execute('SELECT count(*) FROM InitialConditionsLayers').fetchone()[0] == 0
        resolver = ParameterResolver(dictionary, master)
        resolver.prefetch_initial_conditions('dssat', ['dssat_x_initial_condition'], ['0'])
        params = resolver.resolve_initial_conditions('dssat', 'dssat_x_initial_condition', '0')
        for champ in ('icres', 'icren', 'icrep', 'icrid', 'wresr', 'wresnd'):
            assert float(params[champ]) == 0
        sim, = master.execute('SELECT idsim FROM SimUnitList LIMIT 1').fetchone()
        block = dssatxconverter.writeBlockInitialConditionData(
            'dssat_x_initial_condition_data', sim, dictionary, master,
        )
        exported = [line.split() for line in block.splitlines() if line and not line.startswith('@')]
        layers = master.execute('SELECT Wfc, cf FROM SoilLayers ORDER BY NumLayer').fetchall()
        assert len(exported) == len(layers)
        for line, (wfc, cf) in zip(exported, layers):
            assert float(line[2]) == pytest.approx(wfc / 100 * (1 - (cf or 0) / 100), abs=0.00051)
            assert float(line[3]) == float(line[4]) == 0
        assert any(entry.rule == 'initial.ic_zero_defaults' for entry in change.ledger.entries)
