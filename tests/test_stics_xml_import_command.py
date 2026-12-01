"""Importing a STICS XML workspace into MasterInput.

The counts come from JavaSTICS' own ``example`` workspace where one is
installed, and they are the same numbers the readers' own tests measure,
so a row lost between reading and writing shows up here.
"""
from pathlib import Path
import shutil
import sqlite3

import pytest

from types import SimpleNamespace

from modfilegen import cli
from modfilegen import stics_import_command
from modfilegen.Importer.SticsImporter.defaults import DefaultPlan
from modfilegen.parameter_resolver import ParameterResolver
from modfilegen.Importer.SticsImporter import identity

EXAMPLE = Path("/mnt/d/docs/JavaSTICS-v11.0.0/example")
needs_example = pytest.mark.skipif(
    not (EXAMPLE / "usms.xml").is_file(),
    reason="no JavaSTICS example workspace on this machine",
)


@pytest.fixture
def run(modelsdictionary_db, tmp_path):
    """``agriscale import --model stics`` against a private dictionary copy.

    The dictionary is not a read-only input any more: the import records each
    parameter's first imported value in ``Variables.defaultValueOtherSource``,
    so it is the reference every later value is compared against. The copy is
    therefore per test, and ``run.dictionary`` is where an assertion looks for
    the baselines the run established.
    """
    dictionary = Path(
        shutil.copy2(modelsdictionary_db, tmp_path / "ModelsDictionary.db")
    )

    def invoke(database, *extra):
        return cli.main([
            "import", str(EXAMPLE), "--model", "stics",
            "--master-input", str(database),
            "--models-dictionary", str(dictionary), *map(str, extra),
        ])

    invoke.dictionary = dictionary
    return invoke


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
def test_a_dry_run_reads_and_maps_and_writes_nothing(run, masterinput_copy, capsys):
    before = counts(masterinput_copy, "SimUnitList", "RAclimateD")

    assert run(masterinput_copy, "--usm", "maize", "--dry-run") == 0

    assert counts(masterinput_copy, "SimUnitList", "RAclimateD") == before
    # 436 of the USM's own, plus the eight rows a NO_POLICY code points at:
    # four policies of zero operations and the zero operation of each.
    assert "maize: 444 row(s) (dry run)" in capsys.readouterr().out


@needs_example
def test_one_usm_lands_whole(run, masterinput_copy):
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
def test_an_operation_becomes_an_offset_from_its_own_sowing(run, masterinput_copy):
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
def test_a_water_content_and_a_field_capacity_arrive_converted(run, masterinput_copy):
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
def test_an_intercrops_two_crops_are_two_plant_orders(run, masterinput_copy):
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
def test_the_whole_workspace_imports_with_its_observations(run, masterinput_copy):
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
    # 384 irrigations, plus the zero operation a management with no
    # irrigation policy points at.
    assert added["IrrigationFOperations"] == 385
    assert added["PhenologyObs"] == 4
    assert added["ObservationSeries"] == 2074


@needs_example
def test_a_shared_soil_is_stored_once_however_many_usms_stand_on_it(
    run, masterinput_copy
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


# --- the general files, which the example workspace does not have -----------


PARAM_GEN = """<fichierpar nom="param_gen">
  <formalisme nom="pebbles">
    <option nomParam="codetycailloux" nom="Types of pebbles" choix="2">
      <choix code="1" nom="Beauce limestone 1"><param nom="masvolcx">2.20000</param></choix>
      <choix code="2" nom="Beauce limestone 2"><param nom="masvolcx">1.80000</param></choix>
      <choix code="3" nom="Lutetian limestone"><param nom="masvolcx">2.10000</param></choix>
    </option>
  </formalisme>
  <formalisme nom="nitrification">
    <option nomParam="codetypres" nom="Type of residues" choix="1">
      <choix code="1" nom="yes"><param nom="tnitmax">58.0</param></choix>
    </option>
  </formalisme>
</fichierpar>
"""

PARAM_NEWFORM = """<fichierparamgen nom="param_newform">
  <formalisme nom="water stress">
    <option nomParam="code_humirac" nom="humirac" choix="1">
      <choix code="1" nom="yes"/>
      <choix code="2" nom="no"/>
    </option>
  </formalisme>
</fichierparamgen>
"""


def test_a_general_parameter_is_named_by_the_section_it_stands_in(
    tmp_path, masterinput_copy, modelsdictionary_db
):
    """`param_gen.xml` states a parameter once per section, and the
    dictionary names them by the section's position.

    `masvolcx` appears ten times in a real file, one per type of pebble,
    and `akres` twenty-one times, one per type of residue. Read flat, the
    last value wins and the bare name matches no Champ: `stics_data_v11`
    reported 23 such parameters as unmapped. The dictionary declares
    `masvolcx1` to `masvolcx10`, and `akres1` to `akres7` in
    `st_tempopar_2` with `akres8` to `akres21` in `st_tempopar_3`.

    A single-choice section is declared bare -- `tnitmax`, `Kamm`, `fnx` --
    so the indexed name is a candidate and not a rule. And the dictionary
    declares `humirac` where this file writes `code_humirac`, the spelling
    having changed between v11 revisions.

    Written out here because the JavaSTICS `example` workspace carries
    neither general file, which is exactly why the defect survived it.
    """
    (tmp_path / "param_gen.xml").write_text(PARAM_GEN, encoding="utf-8")
    (tmp_path / "param_newform.xml").write_text(PARAM_NEWFORM, encoding="utf-8")

    master = sqlite3.connect(str(masterinput_copy))
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        plan = DefaultPlan(dictionary, master)
        try:
            plan.general(tmp_path)
            baselines = dict(plan.baselines)
            states = {(e["table"], e["parameter"]): e["state"]
                      for e in plan.events}
        finally:
            plan.close()
    finally:
        master.close()
        dictionary.close()

    assert baselines[("st_tempopar", "masvolcx1")] == "2.20000"
    assert baselines[("st_tempopar", "masvolcx2")] == "1.80000"
    assert baselines[("st_tempopar", "masvolcx3")] == "2.10000"
    # Declared bare, so the index is not forced on it.
    assert baselines[("st_tempopar", "tnitmax")] == "58.0"
    assert ("st_tempopar", "masvolcx") not in baselines
    # The option's own value is the code it carries, under the Champ the
    # dictionary declares rather than the spelling the file uses.
    assert baselines[("st_tempoparv6", "humirac")] == "1"

    assert "unmapped" not in set(states.values()), states


# --- where a plant file is looked for ---------------------------------------


PLANT_FILE = """<fichierplt nom="cowpea">
  <tv nom="variete">
    <variete nom="kvx74511P"/>
    <variete nom="Melakh"/>
  </tv>
</fichierplt>
"""


def test_a_plant_file_inside_the_workspace_is_found(tmp_path):
    """``plant/`` sits on either side of the workspace, so both are searched.

    Under a JavaSTICS installation the workspace is a sibling of ``plant/``:
    all 36 plant files of ``example`` are in ``JavaSTICS-v11.0.0/plant``. A
    migrated workspace carries its own instead -- ``stics_data_v11`` holds
    ``usms.xml`` and ``plant/cowpea_plt.xml`` together -- and looking only
    beside it left ``Sorghum_intercropping_F120`` with an unnamed cultivar
    while the file it named was one directory down.
    """
    workspace = SimpleNamespace(directory=tmp_path / "stics_data_v11")
    own = workspace.directory / "plant"
    own.mkdir(parents=True)
    (own / "cowpea_plt.xml").write_text(PLANT_FILE, encoding="utf-8")

    directories = stics_import_command.plant_directories(workspace)
    assert directories == (
        workspace.directory, own, workspace.directory.parent / "plant")

    notes = []
    name = stics_import_command._named_cultivar(
        directories, "cowpea_plt.xml", 2, "Sorghum_intercropping_F120", notes)

    assert (name, notes) == ("Melakh", [])


def test_a_plant_file_nowhere_leaves_the_cultivar_unnamed_and_says_so(tmp_path):
    """A missing plant file costs the name and not the USM: the name makes a
    row readable, not the simulation run."""
    workspace = SimpleNamespace(directory=tmp_path / "stics_data_v11")
    notes = []

    name = stics_import_command._named_cultivar(
        stics_import_command.plant_directories(workspace),
        "cowpea_plt.xml", 2, "Sorghum_intercropping_F120", notes)

    assert name is None
    assert len(notes) == 1
    assert "no cowpea_plt.xml in" in notes[0]
    assert str(workspace.directory / "plant") in notes[0]


# --- the dictionary reference and the differences from it -------------------


@needs_example
def test_the_first_soil_sets_the_reference_and_only_a_difference_is_stored(
    run, masterinput_copy
):
    """One reference per parameter, and an override only where a value differs.

    ``q0`` is 12 mm for solcanne and 25 mm for solbanane. SugarCane comes
    first in ``usms.xml``, so its value becomes the dictionary reference in
    ``defaultValueOtherSource`` and nothing else is written for that soil;
    banana differs, so it -- and only it -- carries a row.

    The reference is deliberately not moved to the latest value: doing so
    would change what every soil already imported against it resolves to.
    The last two assertions are the point of the whole arrangement, and the
    only ones a reader should trust over the two above: each soil comes back
    out holding the value its own file carried, through the same
    ``ParameterResolver`` the exporters use.
    """
    assert run(masterinput_copy, "--usm", "SugarCane", "--usm", "banana") == 0

    reference = rows(
        run.dictionary,
        "SELECT defaultValueOtherSource AS value FROM Variables"
        " WHERE lower(model) = 'sticsv11' AND lower([Table]) = 'paramsol'"
        " AND lower(Champ) = 'q0'")
    assert [one["value"] for one in reference] == ["12.0000"]

    overrides = rows(
        masterinput_copy,
        "SELECT IdSoil, Value FROM SoilParameterOverrides"
        " WHERE lower(Model) = 'sticsv11'"
        " AND lower(TargetTable) = 'paramsol'"
        " AND lower(Parameter) = 'q0'")
    assert [(one["IdSoil"], one["Value"]) for one in overrides] == [
        (identity.soil("solbanane"), "25.0000")]

    soils = [identity.soil("solcanne"), identity.soil("solbanane")]
    master = sqlite3.connect(str(masterinput_copy))
    dictionary = sqlite3.connect(str(run.dictionary))
    try:
        resolver = ParameterResolver(dictionary, master)
        resolver.prefetch("sticsv11", ["paramsol"], soils)
        resolved = [resolver.resolve("sticsv11", "paramsol", one)["q0"]
                    for one in soils]
    finally:
        master.close()
        dictionary.close()

    assert resolved == [12.0, 25.0]


@needs_example
def test_a_density_profile_is_kept_in_part_and_said_so(run, masterinput_copy,
                                                       capsys):
    """Read whole, storable in part, and never silently.

    ``timothy_ini.xml`` declares root densities for two horizons and the v11
    writer emits one density and four zeroes, so the profile cannot be
    carried. Refusing the USM would be worse than it looks: a refusal stops
    the whole workspace being written, and five of the example's USMs declare
    such a profile. The first horizon is kept, the rest is named on the
    output, and the import still succeeds.
    """
    assert run(masterinput_copy, "--usm", "timothy") == 0

    printed = capsys.readouterr().out
    assert "kept in part: ficini.densinitial" in printed
    assert "30.0" in printed and "15.0" in printed
    assert counts(masterinput_copy, "SimUnitList")["SimUnitList"] == 1


@needs_example
def test_a_usm_the_workspace_does_not_have_is_refused(run, masterinput_copy, capsys):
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
def test_a_succession_becomes_one_management_of_several_seasons(run, masterinput_copy):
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
def test_a_season_never_sown_carries_no_sowing_date(run, masterinput_copy):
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
def test_the_overlapping_weather_of_a_succession_is_written_once(run, masterinput_copy):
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
def test_a_chain_on_two_soils_is_refused_by_name(run, masterinput_copy, capsys):
    """A succession runs on one field. Checked rather than trusted,
    because Miscanthus_2006 to Miscanthus_2015 share a soil and a station
    over consecutive years and are ten independent simulations, so a
    chain that merely looks plausible proves nothing."""
    assert run(masterinput_copy, "--successive", "maize,potato") == 2

    message = capsys.readouterr().out
    assert "cannot be one succession" in message
    assert "stands on 2 soils" in message


@needs_example
def test_a_chain_whose_years_go_backwards_is_refused(run, masterinput_copy, capsys):
    assert run(masterinput_copy,
               "--successive", "demo_maize3,demo_BareSoil2") == 2

    message = capsys.readouterr().out
    assert "go backwards" in message
    assert "name the seasons in the order they are grown" in message


@needs_example
def test_a_usm_cannot_be_in_two_successions(run, masterinput_copy, capsys):
    assert run(masterinput_copy,
               "--successive", "demo_Wheat1,demo_BareSoil2",
               "--successive", "demo_BareSoil2,demo_maize3") == 2
    assert "is in more than one succession" in capsys.readouterr().out


@needs_example
def test_a_succession_of_one_is_refused(run, masterinput_copy, capsys):
    assert run(masterinput_copy, "--successive", "maize") == 2
    assert "needs at least two" in capsys.readouterr().out


@needs_example
def test_a_chained_usm_is_not_also_imported_on_its_own(run, masterinput_copy):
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
def test_the_sowing_density_arrives(run, masterinput_copy):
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
def test_a_parameter_that_is_a_shared_column_is_not_also_a_default(
    run, masterinput_copy
):
    """``ACMEinputField`` decides: a Champ naming a MasterInput column is not
    a dictionary parameter, and the column is the one place its value lives.

    ``densitesem`` is ``CropManagement.sdens``, ``iplt0`` is ``SowingDate``,
    ``variete`` is ``IdcultivarStics``, ``profmes`` is ``SoilTotalDepth``.
    Treating one as a parameter wrote the value twice, and the second write
    moved the reference: maize sown at 9.5 plants per m2 turned
    ``fictec1.densitesem``'s 110 into 9.5 for every simulation that falls
    back on the dictionary. The override row it also wrote was dead weight,
    the exporter reading the column.
    """
    assert run(masterinput_copy, "--usm", "maize") == 0

    shared = rows(
        run.dictionary,
        "SELECT [Table], Champ, Default_Value_Datamill AS datamill,"
        " defaultValueOtherSource AS imported FROM Variables"
        " WHERE lower(model) = 'sticsv11'"
        " AND lower(Champ) IN ('densitesem', 'iplt0', 'variete', 'profmes')"
        " ORDER BY [Table], Champ")

    assert shared, "the dictionary declares these four"
    assert all(one["imported"] is None for one in shared), shared
    assert [one for one in shared
            if (one["Table"], one["Champ"]) == ("fictec1", "densitesem")
            ][0]["datamill"] == "110.00000"

    assert rows(
        masterinput_copy,
        "SELECT Parameter FROM CropManagementParameterOverrides"
        " WHERE lower(Parameter) IN"
        " ('densitesem', 'iplt0', 'variete', 'profmes')") == []

    # The one place it does live, and the value the export reads back.
    assert rows(
        masterinput_copy,
        "SELECT sdens FROM CropManagement WHERE idMangt = 'maize'"
    )[0]["sdens"] == 9.5


@needs_example
def test_the_cultivar_is_named_from_both_files(run, masterinput_copy):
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
def test_replacement_preserves_catalogues_and_rolls_back_refused_workspace(run, masterinput_copy, monkeypatch):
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


# --- the five gaps between the import and a run ----------------------------
#
# Each of these was found by running an imported database through STICS v11
# rather than by reading the code. Three stopped the run outright and two
# changed the numbers in silence, and all five are the same mistake: a value
# the writer reads from somewhere the import was not writing.


@needs_example
def test_a_runoff_coefficient_is_named_as_a_runoff_class(run, masterinput_copy):
    """``ruisolnu`` has no column: it is a class of ``RunoffTypes``.

    ``param.sol`` formats ``RunoffCoefBSoil`` unconditionally and reaches it
    through ``Soil.RunoffType``, so a null was not a default but a
    ``TypeError`` before the first USM was written. All but one of the 38
    soils of the example carry 0.0, which is the "no runoff" class.
    """
    assert run(masterinput_copy, "--usm", "maize") == 0

    soil = rows(
        masterinput_copy,
        "SELECT Soil.RunoffType, RunoffTypes.RunoffCoefBSoil AS coefficient"
        " FROM Soil JOIN RunoffTypes"
        " ON RunoffTypes.RunoffType = Soil.RunoffType"
        " WHERE Soil.IdSoil = ?", identity.soil("solmais"))

    assert len(soil) == 1, "the soil names exactly one runoff class"
    assert soil[0]["coefficient"] == 0.0


@needs_example
def test_the_profile_stones_come_from_the_first_layer(run, masterinput_copy):
    """``cailloux`` is a layer's in STICS and the profile's in MasterInput.

    ``param.sol`` writes ``Soil.cf`` on all five layer lines, so there is one
    value to carry and the first layer is it. A null raised the same
    ``TypeError`` the runoff class did, one line further down.
    """
    assert run(masterinput_copy, "--usm", "barley") == 0

    soil = rows(
        masterinput_copy, "SELECT cf FROM Soil WHERE IdSoil = ?",
        identity.soil("soil_barley"))
    layers = rows(
        masterinput_copy,
        "SELECT cf FROM SoilLayers WHERE idsoil = ? ORDER BY NumLayer",
        identity.soil("soil_barley"))

    assert soil[0]["cf"] is not None
    assert soil[0]["cf"] == layers[0]["cf"]


@needs_example
def test_a_profile_of_stones_is_kept_in_part_and_said_so(
    run, masterinput_copy, capsys
):
    """``soil_barley`` goes 0, 0, 0, 15: one value can be carried, not four."""
    assert run(masterinput_copy, "--usm", "barley") == 0

    assert "cailloux differs by layer" in capsys.readouterr().out


@needs_example
def test_the_simulated_altitude_reaches_its_column(run, masterinput_copy):
    """``altisimul`` is ``Coordinates.altitude``, and is not ``altistation``.

    Left null it wrote ``-99`` into ``station.txt``, silently, and with
    ``codaltitude`` at 2 the altitude correction of temperature is live --
    so the whole simulation shifted on a value nobody had entered.
    """
    assert run(masterinput_copy, "--usm", "maize") == 0

    point = rows(
        masterinput_copy, "SELECT altitude, latitudeDD FROM Coordinates")
    assert point[0]["altitude"] is not None
    assert point[0]["latitudeDD"] is not None


@needs_example
def test_a_residue_application_is_named_so_the_writer_keeps_it(
    run, masterinput_copy
):
    """``coderes`` is a row of ``ListResidues``, and the writer inner-joins it.

    A null ``TypeResidues`` did not default: it dropped the whole residue
    block of ``fictec1.txt`` to ``nbjres 0``, so a manure application
    disappeared from the technical file without a word. ``Crespc`` has no
    column either and comes back through ``NFerti``, which the writer reads
    as ``100 * CNferti * NFerti``.
    """
    assert run(masterinput_copy, "--usm", "maize") == 0

    operations = rows(
        masterinput_copy,
        "SELECT TypeResidues, CNferti, NFerti, Qmanure"
        " FROM OrganicFOperations"
        " WHERE OFertiPolicyCode <> '0'")

    assert operations, "the maize management applies a residue"
    for operation in operations:
        assert operation["TypeResidues"] is not None, operation
        # The STICS code the writer reads back has to exist.
        assert rows(
            masterinput_copy,
            "SELECT idresidueStics FROM ListResidues WHERE TypeResidues = ?",
            operation["TypeResidues"])[0]["idresidueStics"] is not None
        if operation["CNferti"] and operation["NFerti"]:
            carbon = 100 * operation["CNferti"] * operation["NFerti"]
            # A carbon content of dry matter, as a percentage: the missing
            # hundred wrote 0.33 where STICS wants 33.
            assert 1 < carbon < 100, carbon


@needs_example
def test_the_plant_file_is_named_in_the_format_the_engine_reads(
    run, masterinput_copy, tmp_path
):
    """``FicPlt`` named the XML, and the writer copies that file verbatim.

    ``sticsficplt1converter`` does a ``shutil.copyfile`` into
    ``ficplt1.txt``, and the engine reads the STICS text format, so naming
    ``maize_plt.xml`` killed every run on its first USM. ``--cultivars``
    writes the text form; the name in the database is the text one either
    way, because that is what the engine will be handed.
    """
    cultivars = tmp_path / "cultivars"
    assert run(masterinput_copy, "--usm", "maize",
               "--cultivars", cultivars) == 0

    named = rows(masterinput_copy, "SELECT FicPlt FROM ListCultOption")
    assert named, "the maize management grows one plant"
    for row in named:
        assert row["FicPlt"].endswith(".txt"), row
        assert (cultivars / row["FicPlt"]).is_file()


@needs_example
def test_the_measurement_depth_is_the_managements_and_not_the_soils(
    run, masterinput_copy
):
    """``profmes`` is ``SoilTotalDepth``, and the two can disagree.

    ``ACMEinputField`` sends it to the soil's depth, so the import stored
    nothing and the writer emitted the soil's: 120 for ``wheat``, whose
    technical file says 60. 33 of the example's USM-plants disagree this
    way. The writer already reads a management override for ``profmes``, so
    the difference has somewhere to go.
    """
    assert run(masterinput_copy, "--usm", "wheat", "--usm", "maize") == 0

    override = rows(
        masterinput_copy,
        "SELECT Value FROM CropManagementParameterOverrides"
        " WHERE Parameter = 'profmes' AND idMangt = ?",
        identity.management("wheat"))
    assert [one["Value"] for one in override] == ["60.00000"]

    # maize measures over its soil's whole depth, so nothing is written:
    # an override is a difference, never a copy.
    assert rows(
        masterinput_copy,
        "SELECT Value FROM CropManagementParameterOverrides"
        " WHERE Parameter = 'profmes' AND idMangt = ?",
        identity.management("maize")) == []


@needs_example
def test_the_rows_a_no_policy_code_points_at_are_written(run, masterinput_copy):
    """``NO_POLICY`` is a code, and a code needs its rows.

    The writers join ``CropManagement`` to each policy table **and
    inner-join its operations**, so a management with no tillage matched
    nothing at all and ``sticsfictec1converter`` raised ``IndexError`` on
    ``dataTill[0]``. The fixture has always carried both rows per family;
    ``repository.write`` clears experiment inputs, so an import that does
    not write them back leaves a database that cannot be exported -- which
    is how importing into an already-imported database stopped running.
    """
    from modfilegen.Importer.SticsImporter.mapping import (
        NO_POLICY, OPERATION_TABLES)

    # barley uses no tillage policy at all, so it is the one that needs them.
    assert run(masterinput_copy, "--usm", "barley") == 0

    for family in OPERATION_TABLES:
        (policy_table, operation_table, policy_key, operation_key,
         count_column, *_) = OPERATION_TABLES[family]
        policy = rows(
            masterinput_copy,
            f"SELECT {count_column} AS count FROM {policy_table}"
            f" WHERE {policy_key} = ?", NO_POLICY)
        assert [one["count"] for one in policy] == [0], policy_table
        operation = rows(
            masterinput_copy,
            f"SELECT {operation_key} AS id FROM {operation_table}"
            f" WHERE {policy_key} = ?", NO_POLICY)
        assert [one["id"] for one in operation] == [NO_POLICY], operation_table

    # And the join the writer makes finds exactly one row.
    assert len(rows(
        masterinput_copy,
        "SELECT SoilTillPolicy.NumTillOperations FROM SoilTillPolicy"
        " INNER JOIN SoilTillageOperations"
        " ON SoilTillPolicy.SoilTillPolicyCode"
        "  = SoilTillageOperations.SoilTillPolicyCode"
        " WHERE SoilTillPolicy.SoilTillPolicyCode = ?", NO_POLICY)) == 1


@needs_example
def test_a_single_layer_soil_carries_the_profile_columns_the_writer_reads(
    run, masterinput_copy
):
    """A one-layer soil is ``simple``, and ``param.sol``'s simple branch
    reads the water contents and the bulk density off ``Soil`` rather than
    off ``SoilLayers``. With one layer the profile *is* the layer; left
    unwritten they were nulls and ``solfraise`` divided None by None."""
    assert run(masterinput_copy, "--usm", "strawberry") == 0

    soil = rows(
        masterinput_copy,
        "SELECT SoilOption, bd, Wfc, Wwp FROM Soil WHERE IdSoil = ?",
        identity.soil("solfraise"))[0]
    layer = rows(
        masterinput_copy,
        "SELECT bd, Wfc, Wwp FROM SoilLayers WHERE idsoil = ?",
        identity.soil("solfraise"))

    assert soil["SoilOption"] == "simple" and len(layer) == 1
    assert (soil["bd"], soil["Wfc"], soil["Wwp"]) == (
        layer[0]["bd"], layer[0]["Wfc"], layer[0]["Wwp"])


@needs_example
def test_a_ratio_nobody_entered_does_not_become_the_dictionary_baseline(
    run, masterinput_copy
):
    """``CsurNsol`` said two things at once: a zero was "never entered" for
    ``Soil.OrganicC`` and "the value" for the dictionary, so the first of
    the example's 36 zeroes became the imported baseline every soil then
    fell back on -- a soil carbon-to-nitrogen ratio of nought."""
    assert run(masterinput_copy) == 0

    baseline = rows(
        run.dictionary,
        "SELECT defaultValueOtherSource AS imported FROM Variables"
        " WHERE lower(model) = 'sticsv11' AND [Table] = 'paramsol'"
        " AND Champ = 'CsurNsol'")[0]["imported"]

    assert baseline is not None and float(baseline) > 0, baseline


# --- what the import says about the plant files it has not written --------

V10_SOURCE = Path("/mnt/d/atelier/Complex_formalisms_Antoine")
needs_v10 = pytest.mark.skipif(
    not (V10_SOURCE / "usms.xml").is_file(),
    reason="no v10 STICS workspace on this machine",
)


def _invoke(workspace, database, dictionary, *extra):
    return cli.main([
        "import", str(workspace), "--model", "stics",
        "--master-input", str(database),
        "--models-dictionary", str(dictionary), *map(str, extra),
    ])


@needs_example
def test_without_cultivars_it_says_what_to_do_about_it(
    run, masterinput_copy, capsys
):
    """The note used to name what was missing and not how to get it. The
    database is complete and the files it names are not there, so the one
    thing worth saying is the option that writes them."""
    assert run(masterinput_copy, "--usm", "maize") == 0

    said = capsys.readouterr().out
    assert "no --cultivars" in said
    assert "--cultivars DIR" in said
    assert "agriscale run --cultivars" in said


@needs_v10
def test_a_v10_workspace_is_warned_about_before_the_option_is_tried(
    modelsdictionary_db, masterinput_copy, tmp_path, capsys
):
    """Saying it now rather than on the next run.

    Importing ``Complex_formalisms_Antoine`` without ``--cultivars``
    printed a note saying the text files had not been written; adding the
    option then refused the whole workspace, its plant files being v10 and
    six parameters short of the height formalism. Knowing that before
    trying is the whole point of saying anything.
    """
    dictionary = Path(
        shutil.copy2(modelsdictionary_db, tmp_path / "ModelsDictionary.db"))

    assert _invoke(V10_SOURCE, masterinput_copy, dictionary, "--replace") == 0

    said = capsys.readouterr().out
    assert "v10 plant file" in said
    assert "--cultivars would refuse this workspace" in said
    assert "stics-migrate" in said


@needs_v10
def test_a_v10_workspace_names_every_file_it_would_refuse(
    modelsdictionary_db, masterinput_copy, tmp_path, capsys
):
    """Checked whole before anything is written, so a workspace that cannot
    be converted leaves no half-filled cultivars folder behind -- and the
    report names every file, not just the first one to fail."""
    dictionary = Path(
        shutil.copy2(modelsdictionary_db, tmp_path / "ModelsDictionary.db"))
    cultivars = tmp_path / "cultivars"

    assert _invoke(V10_SOURCE, masterinput_copy, dictionary,
                   "--cultivars", cultivars, "--replace") == 1

    said = capsys.readouterr().out
    assert said.count("workspace not imported") == 2
    assert "cowpea_plt.xml" in said and "sorghum_plt.xml" in said
    assert not cultivars.exists(), "nothing written where nothing can be"


def test_stics_import_command_supports_python_310_syntax():
    """Our minimum Python must parse the CLI even on a Python 3.12 runner."""
    import ast
    import modfilegen.stics_import_command as command
    source = Path(command.__file__)
    ast.parse(source.read_text(encoding='utf-8'), filename=str(source),
              feature_version=(3, 10))
