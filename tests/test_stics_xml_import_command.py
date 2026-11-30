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
        "stics-xml-import", str(EXAMPLE),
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
    added = {name: after[name] - before[name] for name in after}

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
        "stics-xml-import", str(tmp_path),
        "--master-input", str(tmp_path / "none.db"),
    ]) == 2
    assert "no usms.xml" in capsys.readouterr().out
