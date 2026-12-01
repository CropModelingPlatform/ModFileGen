"""Importing a STICS XML workspace into MasterInput.

The counts come from JavaSTICS' own ``example`` workspace where one is
installed, and they are the same numbers the readers' own tests measure,
so a row lost between reading and writing shows up here.
"""
from pathlib import Path
import sqlite3

import pytest

from modfilegen import cli
from modfilegen.Importer.SticsImporter import identity

EXAMPLE = Path("/mnt/d/docs/JavaSTICS-v11.0.0/example")
needs_example = pytest.mark.skipif(
    not (EXAMPLE / "usms.xml").is_file(),
    reason="no JavaSTICS example workspace on this machine",
)


def run(database, *extra):
    return cli.main([
        "import", str(EXAMPLE), "--model", "stics",
        "--master-input", str(database), *map(str, extra),
    ])


def counts(database, *tables):
    connection = sqlite3.connect(str(database))
    try:
        return {
            table: connection.execute(
                f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in tables
        }
    finally:
        connection.close()


def rows(database, query, *parameters):
    connection = sqlite3.connect(str(database))
    connection.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in connection.execute(query, parameters)]
    finally:
        connection.close()


@needs_example
def test_a_dry_run_reads_and_maps_and_writes_nothing(masterinput_copy, capsys):
    before = counts(masterinput_copy, "SimUnitList", "RAclimateD")

    assert run(masterinput_copy, "--usm", "maize", "--dry-run") == 0

    assert counts(masterinput_copy, "SimUnitList", "RAclimateD") == before
    assert "maize: 436 row(s) (dry run)" in capsys.readouterr().out


@needs_example
def test_one_usm_lands_whole(masterinput_copy):
    """Every file the USM names, read and written in one transaction."""
    assert run(masterinput_copy, "--usm", "maize") == 0

    simulation = rows(
        masterinput_copy,
        "SELECT * FROM SimUnitList WHERE idsim = ?",
        identity.simulation("maize", 1996))[0]
    assert (simulation["StartYear"], simulation["StartDay"]) == (1996, 112)
    assert (simulation["EndYear"], simulation["EndDay"]) == (1996, 360)
    assert simulation["idsoil"] == "solmais"
    assert simulation["idIni"] == "maize_IC"
    assert simulation["idExperiment"] == "example"

    # The station's own weather, keyed by the station and not by the USM.
    assert simulation["idPoint"] == "climais"
    assert counts(masterinput_copy, "RAclimateD")["RAclimateD"] >= 366
    coordinates = rows(
        masterinput_copy,
        "SELECT * FROM Coordinates WHERE idPoint = 'climais'")[0]
    assert coordinates["latitudeDD"] == 45.0


@needs_example
def test_an_operation_becomes_an_offset_from_its_own_sowing(masterinput_copy):
    """A technical file dates in days of year and MasterInput in days from
    sowing, so each one is converted against that file's own iplt0."""
    assert run(masterinput_copy, "--usm", "maize") == 0

    season = rows(
        masterinput_copy,
        "SELECT * FROM CropManagement WHERE idMangt = 'maize'")[0]
    irrigations = rows(
        masterinput_copy,
        "SELECT DIrrigation FROM IrrigationFOperations"
        " WHERE IrrigationPolicyCode = 'maize_MI1'"
        " ORDER BY IrrigationNumber")

    assert season["sowingdate"] == 117
    assert season["DHarvest"] == 360 - 117
    # The file irrigates on days 178, 185 and 193.
    assert [one["DIrrigation"] for one in irrigations][:3] == [61, 68, 76]


@needs_example
def test_a_water_content_and_a_field_capacity_arrive_converted(masterinput_copy):
    """The two conversions of this import: a gravimetric water content
    becomes a percentage of available water, and a gravimetric field
    capacity becomes a volumetric one."""
    assert run(masterinput_copy, "--usm", "maize") == 0

    layer = rows(
        masterinput_copy,
        "SELECT * FROM SoilLayers WHERE idsoil = 'solmais' AND NumLayer = 1")[0]
    initial = rows(
        masterinput_copy,
        "SELECT * FROM InitialConditionsLayers"
        " WHERE idIni = 'maize_IC' ORDER BY NumLayer")

    assert layer["bd"] == 1.16
    assert layer["Wfc"] == pytest.approx(22.5 * 1.16)
    # Hinitf 23.5 against this layer's Wwp, Wfc and bd.
    assert initial[0]["WStockinit"] == pytest.approx(107.14, abs=0.01)
    assert initial[0]["Ninit"] == 32.0


@needs_example
def test_an_intercrops_two_crops_are_two_plant_orders(masterinput_copy):
    """An intercrop is in the file, unlike a rotation, and its two crops
    have a technical file each -- so each has its own policies, which is
    why the plant is part of a policy key."""
    assert run(masterinput_copy, "--usm", "intercrop_pea_barley") == 0

    seasons = rows(
        masterinput_copy,
        "SELECT * FROM CropManagement WHERE idMangt = 'intercrop_pea_barley'"
        " ORDER BY PlantOrder")

    assert [one["PlantOrder"] for one in seasons] == [1, 2]
    assert [one["SeasonOrder"] for one in seasons] == [1, 1]
    assert [one["Idcultivar"] for one in seasons] == [
        "intercrop_pea_barley_CU1", "intercrop_pea_barley_CU2"]
    assert len({one["sowingdate"] for one in seasons}) == 1


@needs_example
def test_the_whole_workspace_imports_with_its_observations(masterinput_copy):
    """48 USMs, and the observation counts the readers' tests measure --
    so a row lost between reading and writing shows up here."""
    before = counts(
        masterinput_copy, "SimUnitList", "CropManagement", "PhenologyObs",
        "ObservationSeries", "IrrigationFOperations")

    assert run(masterinput_copy) == 0

    after = counts(
        masterinput_copy, "SimUnitList", "CropManagement", "PhenologyObs",
        "ObservationSeries", "IrrigationFOperations")
    added = after  # A workspace replaces all previous experiment rows.

    assert added["SimUnitList"] == 48
    # 48 USMs and one intercrop, which is two crop-seasons.
    assert added["CropManagement"] == 49
    assert added["IrrigationFOperations"] == 384
    assert added["PhenologyObs"] == 4
    assert added["ObservationSeries"] == 2074


@needs_example
def test_a_shared_soil_is_stored_once_however_many_usms_stand_on_it(
    masterinput_copy
):
    """31 stations and 32 soils serve the 48 USMs. Storing them per USM
    would lose the fact that they are one, and leave the repository
    nothing to compare when a later import disagrees."""
    assert run(masterinput_copy) == 0

    soils = rows(masterinput_copy, "SELECT IdSoil FROM Soil")
    points = rows(masterinput_copy, "SELECT idPoint FROM Coordinates")

    assert len(soils) == len({soil["IdSoil"] for soil in soils})
    assert len(points) == len({point["idPoint"] for point in points})
    assert len(points) <= 48


@needs_example
def test_a_usm_the_workspace_does_not_have_is_refused(masterinput_copy, capsys):
    assert run(masterinput_copy, "--usm", "nosuchusm") == 2
    assert "no such USM in this workspace: nosuchusm" in capsys.readouterr().out


def test_a_directory_that_is_not_a_workspace_is_refused(tmp_path, capsys):
    assert cli.main([
        "import", str(tmp_path), "--model", "stics",
        "--master-input", str(tmp_path / "none.db"),
    ]) == 2
    assert "no usms.xml" in capsys.readouterr().out


# --- a succession, named because no file records it -------------------------


@needs_example
def test_a_succession_becomes_one_management_of_several_seasons(masterinput_copy):
    """The chaining is in no file of a workspace, so it is named here.

    demo_Wheat1 / demo_BareSoil2 / demo_maize3 is JavaSTICS' own
    successive demo: one soil, one station, 1992 to 1994.
    """
    assert run(masterinput_copy,
               "--successive", "demo_Wheat1,demo_BareSoil2,demo_maize3") == 0

    simulation = rows(
        masterinput_copy,
        "SELECT * FROM SimUnitList WHERE idMangt = 'demo_Wheat1'")
    seasons = rows(
        masterinput_copy,
        "SELECT * FROM CropManagement WHERE idMangt = 'demo_Wheat1'"
        " ORDER BY SeasonOrder")

    # One simulation spanning the chain, not three.
    assert len(simulation) == 1
    assert (simulation[0]["StartYear"], simulation[0]["StartDay"]) == (1992, 275)
    assert (simulation[0]["EndYear"], simulation[0]["EndDay"]) == (1994, 320)
    assert [one["SeasonOrder"] for one in seasons] == [1, 2, 3]
    # Counted from the first season's climate year, which is what the
    # successive converter reads.
    assert [one["SeasonYearOffset"] for one in seasons] == [0, 1, 2]
    assert [one["Idcultivar"] for one in seasons] == [
        "demo_Wheat1_CU1", "demo_BareSoil2_CU1", "demo_maize3_CU1"]


@needs_example
def test_a_season_never_sown_carries_no_sowing_date(masterinput_copy):
    """iplt0 declares min 1 max 731 and 11 technical files of the example
    carry 999 -- bare soil, the same way CsurNsol writes a ratio nobody
    entered. Taken at face value it would sow a crop on day 999."""
    assert run(masterinput_copy,
               "--successive", "demo_Wheat1,demo_BareSoil2,demo_maize3") == 0

    seasons = rows(
        masterinput_copy,
        "SELECT * FROM CropManagement WHERE idMangt = 'demo_Wheat1'"
        " ORDER BY SeasonOrder")
    bare = seasons[1]

    assert bare["sowingdate"] is None
    # DHarvest carries the window's own end day rather than a duration,
    # there being no sowing to count one from.
    assert bare["DHarvest"] == 424
    # Its operations are kept all the same, counted from the window's
    # own first day: iplt0 999 does not only mean bare soil, and ten of
    # the eleven files that carry it are Miscanthus years -- a perennial,
    # already established and irrigated. Dropping them for want of a
    # sowing would have lost 207 irrigations in silence.
    assert bare["SoilTillPolicyCode"] == "demo_BareSoil2_MT1"
    tillage = rows(
        masterinput_copy,
        "SELECT DSTill FROM SoilTillageOperations"
        " WHERE SoilTillPolicyCode = 'demo_BareSoil2_MT1'")
    assert tillage, "the tillage of a bare-soil season is still stored"


@needs_example
def test_the_overlapping_weather_of_a_succession_is_written_once(masterinput_copy):
    """A succession's seasons overlap by construction: demo_Wheat1 runs
    1992 into 1993 and demo_BareSoil2 1993 into 1994, so 1993 would be
    written twice and refused as a duplicate identity."""
    assert run(masterinput_copy,
               "--successive", "demo_Wheat1,demo_BareSoil2,demo_maize3") == 0

    days = rows(
        masterinput_copy,
        "SELECT year, COUNT(*) AS days FROM RAclimateD"
        " WHERE idPoint = 'statio5' GROUP BY year ORDER BY year")

    chain = {one["year"]: one["days"] for one in days
             if 1992 <= one["year"] <= 1994}
    assert sorted(chain) == [1992, 1993, 1994]
    # 1993 is read by two of the three seasons and written once.
    assert all(count in (365, 366) for count in chain.values()), chain


@needs_example
def test_a_chain_on_two_soils_is_refused_by_name(masterinput_copy, capsys):
    """A succession runs on one field. Checked rather than trusted,
    because Miscanthus_2006 to Miscanthus_2015 share a soil and a station
    over consecutive years and are ten independent simulations, so a
    chain that merely looks plausible proves nothing."""
    assert run(masterinput_copy, "--successive", "maize,potato") == 2

    message = capsys.readouterr().out
    assert "cannot be one succession" in message
    assert "stands on 2 soils" in message


@needs_example
def test_a_chain_whose_years_go_backwards_is_refused(masterinput_copy, capsys):
    assert run(masterinput_copy,
               "--successive", "demo_maize3,demo_BareSoil2") == 2

    message = capsys.readouterr().out
    assert "go backwards" in message
    assert "name the seasons in the order they are grown" in message


@needs_example
def test_a_usm_cannot_be_in_two_successions(masterinput_copy, capsys):
    assert run(masterinput_copy,
               "--successive", "demo_Wheat1,demo_BareSoil2",
               "--successive", "demo_BareSoil2,demo_maize3") == 2
    assert "is in more than one succession" in capsys.readouterr().out


@needs_example
def test_a_succession_of_one_is_refused(masterinput_copy, capsys):
    assert run(masterinput_copy, "--successive", "maize") == 2
    assert "needs at least two" in capsys.readouterr().out


@needs_example
def test_a_chained_usm_is_not_also_imported_on_its_own(masterinput_copy):
    """A season belongs to one management."""
    assert run(masterinput_copy,
               "--successive", "demo_Wheat1,demo_BareSoil2,demo_maize3") == 0

    managements = {
        one["idMangt"] for one in rows(
            masterinput_copy, "SELECT idMangt FROM CropManagement")
    }

    assert "demo_Wheat1" in managements
    assert "demo_BareSoil2" not in managements
    assert "demo_maize3" not in managements


@needs_example
def test_the_sowing_density_arrives(masterinput_copy):
    """densitesem, written straight across: the export formats sdens into
    it with no conversion, and an intercrop's two crops have one each."""
    assert run(masterinput_copy, "--usm", "maize",
               "--usm", "intercrop_pea_barley") == 0

    assert rows(
        masterinput_copy,
        "SELECT sdens FROM CropManagement WHERE idMangt = 'maize'"
    )[0]["sdens"] == 9.5
    densities = [
        one["sdens"] for one in rows(
            masterinput_copy,
            "SELECT sdens FROM CropManagement"
            " WHERE idMangt = 'intercrop_pea_barley' ORDER BY PlantOrder")
    ]
    assert densities == [110.0, 200.0]


@needs_example
def test_the_cultivar_is_named_from_both_files(masterinput_copy):
    """Neither file names the crop on its own: the technical file gives an
    index -- variete 4 -- and the plant file the varieties it counts in."""
    assert run(masterinput_copy, "--usm", "SugarCane", "--usm", "potato") == 0

    named = {
        one["IdCultivar"]: one["CodCultivar"] for one in rows(
            masterinput_copy,
            "SELECT IdCultivar, CodCultivar FROM ListCultivars"
            " WHERE IdCultivar LIKE '%\\_CU%' ESCAPE '\\'")
    }

    assert named["SugarCane_CU1"] == "R570"
    assert named["potato_CU1"] == "bintje"

    from modfilegen.Importer.SticsImporter.workspace import read_workspace
    from modfilegen.stics_import_command import read_usm_sources
    workspace = read_workspace(EXAMPLE)
    for usm in workspace.usms:
        if usm.name not in ('SugarCane', 'potato'):
            continue
        sources = read_usm_sources(workspace, usm, None, [])
        expected = sources.technical[0].variety_index
        stored = rows(masterinput_copy,
                      'SELECT idcultivarStics FROM ListCultivars WHERE IdCultivar = ?',
                      identity.cultivar(usm.name, 1))[0]['idcultivarStics']
        assert int(stored) == expected
        assert str(stored) != named[identity.cultivar(usm.name, 1)]



def test_long_generated_keys_are_stable_bounded_and_distinct():
    name = 'Sorghum_intercropping_F120'
    key = identity.operation(name, 'MF', 1, 1)
    assert len(key) <= 30
    assert key == identity.operation(name, 'MF', 1, 1)
    variants = {identity.operation(n, kind, plant, number)
                for n in (name, name + '_other')
                for kind in ('MF', 'MI') for plant in (1, 2)
                for number in (1, 2)}
    assert len(variants) == 16
    for generated in (identity.management(name * 3),
                      identity.initial_conditions(name * 3),
                      identity.cultivar(name * 3, 1),
                      identity.simulation(name * 3, 2018)):
        assert len(generated) <= 30
    assert identity.operation('short', 'MF', 1, 1) == 'short_MF1_1'


@needs_example
def test_replacement_preserves_catalogues_and_rolls_back_refused_workspace(masterinput_copy, monkeypatch):
    from modfilegen import stics_import_command
    with sqlite3.connect(masterinput_copy) as connection:
        catalogues = {table: connection.execute(f'SELECT * FROM {table}').fetchall()
                      for table in ('Models',)}
    assert run(masterinput_copy, '--usm', 'maize') == 0
    assert counts(masterinput_copy, 'SimUnitList')['SimUnitList'] == 1
    assert counts(masterinput_copy, 'ListCultivars', 'ListCultOption') == {
        'ListCultivars': 1, 'ListCultOption': 1}
    with sqlite3.connect(masterinput_copy) as connection:
        for table, original in catalogues.items():
            current = connection.execute(f'SELECT * FROM {table}').fetchall()
            assert all(row in current for row in original), table
        before = list(connection.iterdump())
    original_reader = stics_import_command.read_usm_sources
    def failing_reader(workspace, usm, plants, notes):
        if usm.name == 'maize':
            raise ValueError('test refusal')
        return original_reader(workspace, usm, plants, notes)
    monkeypatch.setattr(stics_import_command, 'read_usm_sources', failing_reader)
    assert run(masterinput_copy, '--usm', 'maize', '--usm', 'sorghum') == 1
    with sqlite3.connect(masterinput_copy) as connection:
        assert list(connection.iterdump()) == before
