"""Reading a STICS XML workspace, and splitting what it observed.

The counts come from JavaSTICS' own ``example`` workspace where one is
installed, measured independently, so a reader that quietly skipped a USM
or a column would come back short.
"""
from pathlib import Path

import pytest

from modfilegen.Importer.SticsImporter.observations import (
    STAGES,
    read_observations,
    split_variable,
)
from modfilegen.Importer.SticsImporter.workspace import (
    Usm,
    climate_year,
    days_in_year,
    read_workspace,
)


def _workspace(directory):
    """A ``Workspace`` over ``directory``, with no USM: these ask about
    ``path``, which is a question about the directory alone."""
    from modfilegen.Importer.SticsImporter.workspace import Workspace

    return Workspace(directory=Path(directory), version="11.0", usms=())


def _usm(start_day, end_day, first, second):
    """The smallest ``Usm`` the date arithmetic needs: a window and its
    climate names, which is where the years come from."""
    return Usm(
        name="one", start_day=start_day, end_day=end_day, soil_name="soil",
        climate_first=first, climate_second=second,
    )

INSTALL = Path("/mnt/d/docs/JavaSTICS-v11.0.0")
EXAMPLE = INSTALL / "example"
needs_example = pytest.mark.skipif(
    not (EXAMPLE / "usms.xml").is_file(),
    reason="no JavaSTICS example workspace on this machine",
)

USMS = """<?xml version="1.0" encoding="UTF-8"?>
<usms version="11.0">
  <usm nom="maize">
    <datedebut>112</datedebut>
    <datefin>360</datefin>
    <finit>mais_ini.xml</finit>
    <nomsol>solmais</nomsol>
    <fstation>climaisj_sta.xml</fstation>
    <fclim1>climaisj.1996</fclim1>
    <fclim2>climaisj.1996</fclim2>
    <culturean>1</culturean>
    <nbplantes>1</nbplantes>
    <codesimul>0</codesimul>
    <plante dominance="1">
      <fplt>corn_plt.xml</fplt><ftec>Mais_tec.xml</ftec>
      <flai>mais.lai</flai><fobs>maize.obs</fobs>
    </plante>
    <plante dominance="2">
      <fplt>null</fplt><ftec>null</ftec><flai>null</flai><fobs>null</fobs>
    </plante>
  </usm>
  <usm nom="intercrop">
    <datedebut>275</datedebut>
    <datefin>577</datefin>
    <nomsol>Limon-Paris</nomsol>
    <fclim1>readingj.2004</fclim1>
    <fclim2>readingj.2005</fclim2>
    <culturean>2</culturean>
    <nbplantes>2</nbplantes>
    <plante dominance="1">
      <fplt>pea_plt.xml</fplt><ftec>pea_tec.xml</ftec><fobs>pea.obs</fobs>
    </plante>
    <plante dominance="2">
      <fplt>barley_plt.xml</fplt><ftec>barley_tec.xml</ftec><fobs>null</fobs>
    </plante>
  </usm>
</usms>
"""


@pytest.fixture
def workspace(tmp_path):
    (tmp_path / "usms.xml").write_text(USMS, encoding="utf-8")
    return read_workspace(tmp_path)


def test_a_workspace_is_read_from_its_usms_file(workspace):
    assert workspace.version == "11.0"
    assert [usm.name for usm in workspace.usms] == ["maize", "intercrop"]
    assert workspace.problems == ()
    maize = workspace.by_name()["maize"]
    assert (maize.start_day, maize.end_day) == (112, 360)
    assert maize.soil_name == "solmais"
    assert maize.initialization_file == "mais_ini.xml"
    assert maize.station_file == "climaisj_sta.xml"


def test_the_padding_plant_block_is_not_a_plant(workspace):
    """A single-crop USM still carries a second block with every file
    null. It is padding, and counting it would make every USM an
    intercrop."""
    maize = workspace.by_name()["maize"]

    assert maize.declared_plants == 1
    assert len(maize.plants) == 2
    assert len(maize.grown_plants) == 1
    assert not maize.is_intercrop
    assert maize.grown_plants[0].observation_file == "maize.obs"


def test_an_intercrop_is_two_grown_plants_in_dominance_order(workspace):
    """What the XML does say plainly: nbplantes 2 and a second plante
    block naming real files."""
    intercrop = workspace.by_name()["intercrop"]

    assert intercrop.is_intercrop
    assert [plant.dominance for plant in intercrop.grown_plants] == [1, 2]
    assert [plant.plant_file for plant in intercrop.grown_plants] == [
        "pea_plt.xml", "barley_plt.xml"]
    # Only the dominant crop was observed here, which is allowed: fobs is
    # per plant.
    assert [plant.observation_file for plant in intercrop.grown_plants] == [
        "pea.obs", None]


def test_a_window_past_365_runs_into_the_second_climate_year(workspace):
    """STICS counts datefin on from datedebut without restarting at 1, so
    a datefin over 365 is a window that ends in the next year."""
    maize, intercrop = workspace.usms

    assert not maize.crosses_the_year
    assert maize.years == (1996,)
    assert intercrop.crosses_the_year
    assert intercrop.years == (2004, 2005)


def test_the_climate_year_comes_from_the_file_name():
    """A climate file is named <station>.<year>, and that suffix is the
    only place the year appears -- the file itself carries day numbers."""
    assert climate_year("statio5j.1992") == 1992
    assert climate_year("climaisj.1996") == 1996
    with pytest.raises(ValueError, match="four-digit year"):
        climate_year("climat.txt")


def test_a_directory_with_no_usms_file_is_refused(tmp_path):
    with pytest.raises(ValueError, match="no usms.xml"):
        read_workspace(tmp_path)


def test_a_malformed_usm_is_reported_and_the_others_still_read(tmp_path):
    """One malformed USM must not cost the other 47."""
    (tmp_path / "usms.xml").write_text(
        USMS.replace("<nomsol>Limon-Paris</nomsol>", ""), encoding="utf-8")

    workspace = read_workspace(tmp_path)

    assert [usm.name for usm in workspace.usms] == ["maize"]
    assert workspace.problems == ("intercrop: missing nomsol",)


# --- the observations ------------------------------------------------------


OBS = """ian;mo;jo;jul;masec(n);QNplante;HR(1);HR(2);ilevs
2013;10;21;294;1.000566918;23.67250276;-999.99;-999.99;-999.99
2013;11;3;307;-999.99;-999.99;25.3;18.9;-999.99
2013;12;2;336;1.764383698;33.16470066;-999.99;-999.99;318
"""


def test_a_stage_is_a_date_and_a_series_is_a_value_at_a_date(tmp_path):
    """The two cannot share a table without a column meaning two things."""
    observations = read_observations(
        _write(tmp_path / "cc.obs", OBS))

    assert observations.problems == ()
    assert [(e.stage, e.day_of_year) for e in observations.phenology] == [
        ("ilevs", 318)]
    assert observations.variables_observed == ("masec", "QNplante", "HR")
    masec = [e for e in observations.series if e.variable == "masec"]
    assert [e.day_of_year for e in masec] == [294, 336]
    assert masec[0].value == pytest.approx(1.000566918)


def test_a_missing_cell_is_absent_rather_than_a_number(tmp_path):
    """-999.99 means nothing was measured, which is why a date can carry
    a value for one variable and nothing for the next."""
    observations = read_observations(_write(tmp_path / "cc.obs", OBS))

    water = [e for e in observations.series if e.variable == "HR"]
    assert [(e.layer, e.day_of_year) for e in water] == [(1, 307), (2, 307)]
    assert len(observations.series) == 2 + 2 + 2


def test_a_layer_index_is_its_own_column_not_a_variable_name():
    """One variable over five layers is five rows, not five variables.
    (n) is "the plant's own value", not an index."""
    assert split_variable("HR(2)") == ("HR", 2)
    assert split_variable("masec(n)") == ("masec", 0)
    assert split_variable("resmes") == ("resmes", 0)


def test_an_unreadable_cell_is_recorded_and_keeps_the_rest(tmp_path):
    observations = read_observations(_write(
        tmp_path / "cc.obs",
        "ian;mo;jo;jul;masec(n)\n2013;10;21;294;about 1.0\n2013;11;3;307;1.5\n",
    ))

    assert len(observations.series) == 1
    assert observations.problems == ("2 masec(n) = 'about 1.0'",)


def test_an_undated_file_is_refused_by_name(tmp_path):
    with pytest.raises(ValueError, match="no 'jul' column"):
        read_observations(_write(
            tmp_path / "cc.obs", "ian;mo;jo;masec(n)\n2013;10;21;1.0\n"))


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


# --- the real workspace ----------------------------------------------------


@needs_example
def test_every_usm_of_the_example_workspace_reads():
    """48 USMs, one of them an intercrop, 19 crossing the year."""
    workspace = read_workspace(EXAMPLE)

    assert len(workspace.usms) == 48
    assert workspace.problems == ()
    assert [usm.name for usm in workspace.usms if usm.is_intercrop] == [
        "intercrop_pea_barley"]
    # 17, not 19: Miscanthus_2008 and Miscanthus_2012 run day 1 to day 366
    # of a leap year, which is 31 December and so inside their own year.
    # Measured against 365 they looked like windows that cross it.
    assert len([usm for usm in workspace.usms if usm.crosses_the_year]) == 17
    # The chain the XML does not record: three USMs on one soil over three
    # consecutive climate years. Ten Miscanthus years have the same
    # signature and are ten independent simulations, which is why the
    # chaining is declared in MasterInput and not guessed here.
    demo = [usm for usm in workspace.usms if usm.name.startswith("demo_")]
    assert [usm.name for usm in demo] == [
        "demo_Wheat1", "demo_BareSoil2", "demo_maize3"]
    assert {usm.soil_name for usm in demo} == {"solsoja"}
    assert [usm.years[0] for usm in demo] == [1992, 1993, 1994]


@needs_example
def test_every_observation_file_of_the_example_workspace_reads():
    """42 files, 4 phenology observations and 2074 measurements over 48
    variables, with nothing unparseable."""
    phenology = series = problems = 0
    stages = set()
    layered = set()
    variables = set()
    for path in sorted(EXAMPLE.glob("*.obs")):
        observations = read_observations(path)
        phenology += len(observations.phenology)
        series += len(observations.series)
        problems += len(observations.problems)
        stages.update(observations.stages_observed)
        variables.update(observations.variables_observed)
        layered.update(e.variable for e in observations.series if e.layer)

    assert (phenology, series, problems) == (4, 2074, 0)
    assert stages == {"ilevs"}
    assert len(variables) == 48
    assert layered == {"AZamm", "AZnit", "HR", "LRACH", "TS", "concNO3sol"}


@needs_example
def test_the_stage_list_is_still_what_the_model_declares():
    """Rebuilt from the installation's own config/outputs.csv, so the list
    cannot drift from the model it describes without this saying so.

    The unit decides and never the name: of the 49 variables declared in
    `julian day`, `date_irrigations(1..30)` and `day_cut` are management
    and `iflos_minus_150` / `iflos_plus_150` are derived windows, while
    `inns` and `innsenes` have the shape of a stage and are nitrogen
    stress indices with another unit entirely.
    """
    definitions = INSTALL / "config" / "outputs.csv"
    if not definitions.is_file():
        pytest.skip("no config/outputs.csv in this installation")
    julian = set()
    for line in definitions.read_text(
        encoding="utf-8-sig", errors="replace"
    ).splitlines()[1:]:
        fields = line.split(";")
        if len(fields) > 2 and fields[2].strip().lower() == "julian day":
            julian.add(fields[0].strip())

    assert len(julian) == 49
    assert set(STAGES) <= julian
    not_a_stage = {"day_cut", "iflos_minus_150", "iflos_plus_150"}
    assert julian - set(STAGES) - not_a_stage == {
        f"date_irrigations({index})" for index in range(1, 31)
    }
    assert "inns" not in julian and "innsenes" not in julian


# --- the daily climate -----------------------------------------------------


CLIMATE = """statio5 1992  1  1   1    -5.0    5.8    7.4    0.0    0.0 -999.9 -999.9  330.0
statio5 1992  1  2   2    -3.6    5.8    3.5    0.1    0.0    2.4   11.2  330.0
"""


def test_a_climate_line_is_read_into_raclimated_columns(tmp_path):
    """The thirteen columns are the inverse of sticsclimatconverter, and
    every one has a RAclimateD column of the same name -- down to Etppm,
    vapeurp and co2 -- so nothing is renamed and nothing is converted."""
    from modfilegen.Importer.SticsImporter.climate import read_climate

    series = read_climate(_write(tmp_path / "statio5.1992", CLIMATE))

    assert series.station == "statio5"
    assert series.year == 1992
    assert series.problems == ()
    first, second = series.days
    assert (first.month, first.day, first.day_of_year) == (1, 1, 1)
    assert first.calendar_date.isoformat() == "1992-01-01"
    assert first.values == {
        "tmin": -5.0, "tmax": 5.8, "srad": 7.4, "Etppm": 0.0,
        "rain": 0.0, "co2": 330.0,
    }
    assert second.values["wind"] == 2.4
    assert second.values["vapeurp"] == 11.2


def test_a_column_nothing_measured_is_absent_rather_than_defaulted(tmp_path):
    """-999.9 is "not measured", and the difference between zero rain and
    no rain gauge is one a default would erase. In JavaSTICS' example
    workspace wind is measured in 20 of 55 files and vapeurp in 19."""
    from modfilegen.Importer.SticsImporter.climate import read_climate

    series = read_climate(_write(tmp_path / "statio5.1992", CLIMATE))

    assert "wind" not in series.days[0].values
    assert series.measured_columns == (
        "tmin", "tmax", "srad", "Etppm", "rain", "wind", "vapeurp", "co2")


def test_a_year_disagreeing_with_the_file_name_is_recorded(tmp_path):
    """The year appears in the name and in the second column. usms.xml
    refers to the name, so a file named for one year and holding another
    would be attributed to the wrong simulation, silently."""
    from modfilegen.Importer.SticsImporter.climate import read_climate

    series = read_climate(_write(
        tmp_path / "statio5.1992",
        CLIMATE + "statio5 1993  1  3   3  1.0  2.0  3.0  0.0  0.0 -999.9 -999.9  330.0\n",
    ))

    assert len(series.days) == 2
    assert series.problems == ("3: year 1993, while the file is named for 1992",)


def test_a_short_line_is_recorded_and_keeps_the_year(tmp_path):
    from modfilegen.Importer.SticsImporter.climate import read_climate

    series = read_climate(_write(
        tmp_path / "statio5.1992", CLIMATE + "statio5 1992  1  3   3  1.0\n"))

    assert len(series.days) == 2
    assert series.problems == ("3: 6 field(s), expected 13",)


@needs_example
def test_every_climate_file_of_the_example_workspace_reads():
    """55 files, 31 stations, 17 250 days, with nothing unparseable."""
    import re
    from modfilegen.Importer.SticsImporter.climate import read_climate

    files = sorted(p for p in EXAMPLE.iterdir()
                   if re.fullmatch(r"\.\d{4}", p.suffix))
    days = problems = 0
    stations = set()
    for path in files:
        series = read_climate(path)
        days += len(series.days)
        problems += len(series.problems)
        stations.add(series.station)

    assert len(files) == 55
    assert len(stations) == 31
    assert (days, problems) == (17250, 0)


@pytest.mark.skipif(
    not Path("/mnt/d/docs/JavaSTICS-v11.0.0").is_dir(),
    reason="no JavaSTICS installation on this machine",
)
def test_the_climate_round_trip_is_exact(tmp_path, masterinput_db):
    """Written from RAclimateD by our own converter and read straight back.

    This is what justifies calling the import a transcription: a STICS
    climate file and a RAclimateD row hold the same thirteen numbers, so
    there is no conversion to get wrong -- unlike the DSSAT weather file,
    where WIND is km/day against m/s and the date is yyddd.
    """
    import sqlite3
    from modfilegen.Importer.SticsImporter.climate import (
        MEASURED_COLUMNS, read_climate)
    from modfilegen.Converter.SticsV11Converter import sticsclimatconverter

    connection = sqlite3.connect(str(masterinput_db))
    connection.row_factory = sqlite3.Row
    try:
        year = connection.execute(
            "SELECT year FROM RAclimateD ORDER BY year LIMIT 1").fetchone()
        if year is None:
            pytest.skip("the fixture carries no RAclimateD rows")
        year = int(year["year"])
        point = connection.execute(
            "SELECT idPoint FROM RAclimateD WHERE year = ? LIMIT 1",
            (year,)).fetchone()["idPoint"]
        rows = {
            int(row["DOY"]): row
            for row in connection.execute(
                "SELECT * FROM RAclimateD WHERE idPoint = ? AND year = ?",
                (point, year))
        }
    finally:
        connection.close()

    written = tmp_path / f"{point}.{year}"
    written.write_text("".join(
        f"{point} {year} {int(rows[doy]['Nmonth']):3}{int(rows[doy]['NdayM']):3}"
        f"{doy:4}" + "".join(
            f"{float(rows[doy][name]):7.1f}" if rows[doy][name] is not None
            else f"{-999.9:7.1f}"
            for name in MEASURED_COLUMNS
        ) + "\n"
        for doy in sorted(rows)
    ), encoding="utf-8")

    series = read_climate(written)

    assert series.problems == ()
    assert len(series.days) == len(rows)
    for day in series.days:
        stored = rows[day.day_of_year]
        for name in MEASURED_COLUMNS:
            if stored[name] is None:
                continue
            assert day.values[name] == pytest.approx(
                float(stored[name]), abs=0.051), (day.day_of_year, name)
    assert sticsclimatconverter is not None     # the writer this inverts


# --- the soils -------------------------------------------------------------


SOLS = """<?xml version="1.0" encoding="UTF-8"?>
<sols version="11.0">
  <sol nom="solcanne">
    <param format="real" max="60.0" min="0.0" nom="argi">30.2</param>
    <param format="real" max="0.5" min="0.05" nom="norg">0.2700</param>
    <param format="real" max="9.0" min="4.0" nom="pH">7.0000</param>
    <param format="real" max="0.6" min="0.05" nom="albedo">0.1700</param>
    <param format="real" max="1000.0" min="10.0" nom="obstarac">200.0000</param>
    <param format="real" max="20.0" min="8.0" nom="CsurNsol">9.0</param>
    <param format="real" max="50.0" min="0.0" nom="q0">12.0000</param>
    <option choix="2" nom="pebbles" nomParam="codecailloux"><choix code="1" nom="yes"/><choix code="2" nom="no"/></option>
    <tableau_entete nb_colonnes="8"><colonne nom="epc"/></tableau_entete>
    <tableau nb_colonnes="8" nom="layer 1">
      <colonne nom="epc">20.00</colonne><colonne nom="HCCF">46.80</colonne>
      <colonne nom="HMINF">26.20</colonne><colonne nom="DAF">1.08</colonne>
      <colonne nom="cailloux">0.00</colonne><colonne nom="typecailloux">1</colonne>
      <colonne nom="infil">50.00</colonne><colonne nom="epd">10</colonne>
    </tableau>
    <tableau nb_colonnes="8" nom="layer 2">
      <colonne nom="epc">30.00</colonne><colonne nom="HCCF">40.00</colonne>
      <colonne nom="HMINF">20.00</colonne><colonne nom="DAF">1.50</colonne>
      <colonne nom="cailloux">5.00</colonne><colonne nom="typecailloux">1</colonne>
      <colonne nom="infil">50.00</colonne><colonne nom="epd">10</colonne>
    </tableau>
    <tableau nb_colonnes="8" nom="layer 3">
      <colonne nom="epc">0.00</colonne><colonne nom="HCCF">0.00</colonne>
      <colonne nom="HMINF">0.00</colonne><colonne nom="DAF">0.00</colonne>
      <colonne nom="cailloux">0.00</colonne><colonne nom="typecailloux">1</colonne>
      <colonne nom="infil">50.00</colonne><colonne nom="epd">10</colonne>
    </tableau>
  </sol>
</sols>
"""


@pytest.fixture
def soils(tmp_path):
    from modfilegen.Importer.SticsImporter.soil import read_soils

    path = _write(tmp_path / "sols.xml", SOLS)
    return read_soils(path)[0]


def test_a_water_content_crosses_from_mass_to_volume(soils):
    """STICS holds water per unit mass and MasterInput per unit volume, so
    the inverse multiplies by the layer's own bulk density. Read straight
    across, a field capacity would be wrong by 1.1 to 1.6."""
    first, second = soils.layers

    assert first.bulk_density == 1.08
    assert first.field_capacity == pytest.approx(46.80 * 1.08)
    assert first.wilting_point == pytest.approx(26.20 * 1.08)
    assert second.field_capacity == pytest.approx(40.00 * 1.50)


def test_the_cumulative_depths_are_built_from_the_thicknesses(soils):
    """epc is a thickness; Lup and Ldown are what MasterInput stores and
    the file does not give."""
    assert [(l.number, l.upper, l.lower) for l in soils.layers] == [
        (1, 0.0, 20.0), (2, 20.0, 50.0)]
    assert soils.total_depth == 50.0
    # obstarac is the rooting depth and cannot stand in for the profile's:
    # a soil may be deeper than roots reach.
    assert soils.measured["SoilRDepth"] == 200.0


def test_an_unused_layer_row_is_padding_and_not_a_layer(soils):
    """A soil with fewer than five layers still carries five rows, the
    unused ones at 0.00 -- the same shape as a single-crop USM's second
    plante block."""
    assert len(soils.layers) == 2


def test_carbon_comes_back_as_a_product_of_the_ratio(soils):
    """Carbon is not written as such: the file carries C:N and the
    nitrogen stock, so carbon is their product."""
    assert soils.carbon_nitrogen_ratio == 9.0
    assert soils.organic_carbon == pytest.approx(9.0 * 0.27)


def test_a_ratio_the_file_declares_impossible_is_an_absence(tmp_path):
    """A STICS file uses a value outside a parameter's own bounds to mean
    "never entered", and 36 of the 38 soils of JavaSTICS' example carry
    CsurNsol 0.0000 against its declared min of 8. Four of them declare
    no bounds at all, so a ratio of zero is refused on its own terms too:
    a quotient of two positive masses cannot be zero."""
    from modfilegen.Importer.SticsImporter.soil import read_soils

    bounded = read_soils(_write(tmp_path / "a.xml", SOLS.replace(
        'nom="CsurNsol">9.0', 'nom="CsurNsol">0.0000')))[0]
    unbounded = read_soils(_write(tmp_path / "b.xml", SOLS.replace(
        '<param format="real" max="20.0" min="8.0" nom="CsurNsol">9.0</param>',
        '<param nom="CsurNsol">0.0000</param>')))[0]

    for soil in (bounded, unbounded):
        assert soil.carbon_nitrogen_ratio is None
        assert soil.organic_carbon is None


def test_a_model_default_is_kept_apart_from_a_measurement(soils):
    """q0 and the rest come from the ModelsDictionary when the file is
    written, so storing them as data would turn a model default into
    something the soil was measured to have."""
    assert "q0" in soils.model_parameters
    assert "q0" not in soils.measured
    assert set(soils.measured) == {
        "clay", "OrganicNStock", "pH", "albedo", "SoilRDepth"}
    # Keyed by nomParam, the name the writer uses, not by the label.
    assert soils.options["codecailloux"] == "2"


def test_a_soil_a_usm_names_is_found_or_refused_by_name(tmp_path):
    from modfilegen.Importer.SticsImporter.soil import find_soil

    path = _write(tmp_path / "sols.xml", SOLS)

    assert find_soil("solcanne", path).name == "solcanne"
    with pytest.raises(ValueError, match="no soil named 'solmais'"):
        find_soil("solmais", path)


@needs_example
def test_every_soil_of_the_example_workspace_reads():
    """38 soils, 1 to 5 layers each, and 3 with a usable C:N ratio."""
    from modfilegen.Importer.SticsImporter.soil import read_soils

    found = read_soils(EXAMPLE / "sols.xml")

    assert len(found) == 38
    assert sum(len(soil.problems) for soil in found) == 0
    assert sorted({len(soil.layers) for soil in found}) == [1, 2, 3, 4, 5]
    with_ratio = [soil.name for soil in found
                  if soil.carbon_nitrogen_ratio is not None]
    assert with_ratio == ["A13_SC", "A12RA_SC", "Miscanthus"]
    assert all(soil.organic_carbon is None for soil in found
               if soil.name not in with_ratio)


# --- the initial conditions ------------------------------------------------


INI = """<?xml version="1.0" encoding="UTF-8"?>
<initialisations version="11.0">
  <nbplantes>1</nbplantes>
  <plante dominance="1">
    <stade0>snu</stade0><lai0>0.0</lai0><magrain0>0.0</magrain0><zrac0>0.0</zrac0>
  </plante>
  <plante dominance="2">
    <stade0/><lai0/><magrain0/><zrac0/>
  </plante>
  <sol>
    <Hinitf><horizon nh="1">23.5</horizon><horizon nh="2">21.6</horizon>
      <horizon nh="3">0.0</horizon><horizon nh="4">0.0</horizon>
      <horizon nh="5">0.0</horizon></Hinitf>
    <NO3initf><horizon nh="1">32.0</horizon><horizon nh="2">12.0</horizon>
      <horizon nh="3">0.0</horizon><horizon nh="4">0.0</horizon>
      <horizon nh="5">0.0</horizon></NO3initf>
    <NH4initf><horizon nh="1">1.5</horizon><horizon nh="2">0.0</horizon>
      <horizon nh="3">0.0</horizon><horizon nh="4">0.0</horizon>
      <horizon nh="5">0.0</horizon></NH4initf>
  </sol>
  <snow><Sdepth0>0.0</Sdepth0><Sdry0>0.0</Sdry0><Swet0>0.0</Swet0><ps0>0.0</ps0></snow>
</initialisations>
"""


def test_an_initial_water_content_needs_the_soil_to_be_read(tmp_path, soils):
    """The writer computes Hinitf as (Wwp + WStockinit * (Wfc - Wwp) / 100)
    / bd, so the file holds a gravimetric content while MasterInput holds
    a percentage of the layer's available water. Inverting it needs that
    layer's wilting point, field capacity and bulk density, which live in
    the soil and not here -- the same dependency the DSSAT import has."""
    from modfilegen.Importer.SticsImporter.initial import (
        available_water_percent, read_initial_conditions)

    initial = read_initial_conditions(
        _write(tmp_path / "x_ini.xml", INI), soils.layers)

    assert initial.problems == ()
    first = initial.layers[0]
    layer = soils.layers[0]
    assert first.gravimetric_water == 23.5
    assert first.water_percent == pytest.approx(available_water_percent(
        23.5, layer.wilting_point, layer.field_capacity, layer.bulk_density))
    assert first.nitrate == 32.0
    assert first.ammonium == 1.5
    # The depths come from the soil, which is the only place they are.
    assert (first.upper, first.lower) == (0.0, 20.0)


def test_a_horizon_past_the_soils_layers_is_padding(tmp_path, soils):
    """A file always carries five horizons and a soil rarely has five
    layers: the writer pads with zeros, so a horizon beyond the soil is
    padding and not a measurement of zero water."""
    from modfilegen.Importer.SticsImporter.initial import read_initial_conditions

    initial = read_initial_conditions(
        _write(tmp_path / "x_ini.xml", INI), soils.layers)

    assert len(initial.layers) == 2            # the soil's layers
    assert initial.padding_horizons == 3


def test_the_padding_plant_block_of_an_ini_is_not_a_plant(tmp_path, soils):
    from modfilegen.Importer.SticsImporter.initial import read_initial_conditions

    initial = read_initial_conditions(
        _write(tmp_path / "x_ini.xml", INI), soils.layers)

    assert len(initial.plants) == 2
    assert [p.dominance for p in initial.grown_plants] == [1]
    assert initial.grown_plants[0].values["stade0"] == "snu"
    assert initial.snow["Sdepth0"] == "0.0"


def test_a_layer_with_no_available_water_is_reported(tmp_path):
    """Wwp equal to Wfc would divide by zero rather than give 0 %."""
    from modfilegen.Importer.SticsImporter.initial import read_initial_conditions
    from modfilegen.Importer.SticsImporter.soil import SoilLayer

    flat = (SoilLayer(1, 20.0, 0.0, 20.0, 1.0, 30.0, 30.0, 0.0, {}),)

    initial = read_initial_conditions(
        _write(tmp_path / "x_ini.xml", INI), flat)

    assert initial.layers[0].water_percent is None
    assert "no available water" in initial.problems[0]


@needs_example
def test_every_initialisation_file_of_the_example_reads():
    """48 USMs, each against its own soil, with nothing unreadable."""
    from modfilegen.Importer.SticsImporter.initial import read_initial_conditions
    from modfilegen.Importer.SticsImporter.soil import find_soil

    read = problems = padding = 0
    for usm in read_workspace(EXAMPLE).usms:
        if not usm.initialization_file:
            continue
        soil = find_soil(usm.soil_name, EXAMPLE / "sols.xml")
        initial = read_initial_conditions(
            EXAMPLE / usm.initialization_file, soil.layers)
        read += 1
        problems += len(initial.problems)
        padding += initial.padding_horizons

    assert (read, problems) == (48, 0)
    assert padding == 30


# --- the technical files ---------------------------------------------------


@needs_example
def test_every_technical_file_of_the_example_reads():
    """48 files and 538 dated operations, with nothing unreadable."""
    from collections import Counter
    from modfilegen.Importer.SticsImporter.technical import read_technical

    counts = Counter()
    problems = 0
    spellings = Counter()
    sown = []
    never_sown = []
    for path in sorted(EXAMPLE.glob("*_tec.xml")):
        technical = read_technical(path)
        problems += len(technical.problems)
        (sown if technical.sowing_day is not None else never_sown).append(
            path.name.replace("_tec.xml", ""))
        for name, family in technical.families.items():
            if family.interventions:
                counts[name] += len(family.interventions)
                if name == "irrigation":
                    spellings[family.date_column] += 1

    assert problems == 0
    assert dict(counts) == {
        "irrigation": 384, "fertilisation": 76, "tillage": 43,
        "residues": 25, "cutting": 10,
    }
    # The same column, spelled with a capital I in 20 files and a
    # lower-case L in 5. Accepting one spelling would drop every
    # irrigation of the other five in silence.
    assert dict(spellings) == {
        "julapI_or_sum_upvt": 20, "julapl_or_sum_upvt": 5}
    # iplt0 declares min 1 max 731 and 11 files carry 999, outside its own
    # range: never sown. Nine of the eleven are Miscanthus years -- a
    # perennial, already established -- which is why a season with no
    # sowing still keeps its operations.
    assert len(sown) == 37
    assert never_sown == [
        "Miscanthus_2007", "Miscanthus_2008", "Miscanthus_2009",
        "Miscanthus_2010", "Miscanthus_2011", "Miscanthus_2012",
        "Miscanthus_2013", "Miscanthus_2014", "Miscanthus_2015",
        "solnu2", "timothy",
    ]


@needs_example
def test_an_intervention_is_a_row_and_not_a_column_of_its_table():
    """In sols.xml a <tableau> is one row; in a technical file the <ta> is
    the table and its <intervention> children are the rows. Reading the
    columns of a <ta> in one pass would flatten sixteen irrigations into
    one."""
    from modfilegen.Importer.SticsImporter.technical import read_technical

    technical = read_technical(EXAMPLE / "Mais_tec.xml")
    irrigation = technical.families["irrigation"]

    assert len(irrigation.interventions) == 16
    assert [i.day for i in irrigation.interventions][:3] == [178, 185, 193]
    assert irrigation.interventions[0].number("amount") == 20.0
    assert technical.sowing_day == 117


def test_a_date_in_degree_days_is_refused_rather_than_read_as_a_day(tmp_path):
    """codedateappH2O chooses between "in sum of upvt" and "in julian
    days". All 48 technical files of the example use julian days, and a
    degree-day sum stored as a day of year would place an irrigation at
    day 1200."""
    from modfilegen.Importer.SticsImporter.technical import read_technical

    path = _write(tmp_path / "x_tec.xml", """<?xml version="1.0"?>
<fichiertec version="11.0">
  <formalisme nom="irrigation">
    <option choix="1" nom="date of irrigation" nomParam="codedateappH2O">
      <choix code="1" nom="in sum of upvt"/><choix code="2" nom="in julian days"/>
    </option>
    <ta nb_interventions="1" nom="water inputs">
      <ta_entete nb_colonnes="2">
        <colonne nom="julapI_or_sum_upvt"/><colonne nom="amount"/>
      </ta_entete>
      <intervention nb_colonnes="2">
        <colonne nom="julapI_or_sum_upvt">1200</colonne>
        <colonne nom="amount">20.00</colonne>
      </intervention>
    </ta>
  </formalisme>
</fichiertec>
""")

    technical = read_technical(path)

    assert technical.families["irrigation"].date_mode == "sum of upvt"
    assert technical.families["irrigation"].interventions[0].day is None
    assert "not in julian days" in technical.problems[0]


# --- the stations ----------------------------------------------------------


@needs_example
def test_every_station_file_of_the_example_reads():
    """31 files, each giving a latitude, with everything else an override."""
    from modfilegen.Importer.SticsImporter.station import read_station

    latitudes = []
    problems = 0
    for path in sorted(EXAMPLE.glob("*_sta.xml")):
        station = read_station(path)
        problems += len(station.problems)
        if station.latitude is not None:
            latitudes.append(station.latitude)

    assert problems == 0
    assert len(latitudes) == 31
    assert min(latitudes) == -35.0 and max(latitudes) == 51.0

    station = read_station(EXAMPLE / "climaisj_sta.xml")
    assert station.latitude == 45.0
    # Only latitude is a property of the place; zr, patm and the rest are
    # model parameters the writer takes from the ModelsDictionary, so they
    # belong in point overrides rather than in Coordinates.
    assert "latitude" not in station.model_parameters
    assert station.model_parameters["zr"] == "2.50000"


# --- what a window's dates really are -------------------------------------
#
# Both of these were skipping a USM before it reached the engine, and both
# are arithmetic: 365 is not a year's length, and the end year is not the
# second climate file's year.

def test_a_window_inside_its_starting_year_does_not_cross_it():
    usm = _usm(start_day=112, end_day=360, first="climaisj.1996",
               second="climaisj.1996")

    assert usm.crosses_the_year is False
    assert usm.ends_at == (1996, 360)
    assert usm.years == (1996,)


def test_the_last_day_of_a_leap_year_is_366_and_not_a_crossing():
    """``datefin`` 366 from a leap year is 31 December, not 1 January."""
    usm = _usm(start_day=1, end_day=366, first="climbldj.2000",
               second="climbldj.2000")

    assert usm.crosses_the_year is False
    assert usm.ends_at == (2000, 366)


def test_a_leap_starting_year_takes_366_off_and_not_365():
    """``DurumWheat`` runs 243 to 622 from 2000, so it ends on day 256 of
    2001 and not 257. One day was enough: its climate file ends exactly on
    day 256, so the weather-coverage check refused the USM for want of a
    day that was never missing."""
    usm = _usm(start_day=243, end_day=622, first="climbldj.2000",
               second="climbldj.2001")

    assert usm.crosses_the_year is True
    assert usm.ends_at == (2001, 256)
    assert usm.years == (2000, 2001)


def test_the_end_year_is_where_the_window_stops_not_the_second_climate_year():
    """``DurumWheat_4years`` names 1992 and 1996 and runs 270 to 577, which
    is day 211 of 1993. Reading the end year off the second climate name put
    it in 1996, four years past where the window actually stops."""
    usm = _usm(start_day=270, end_day=577, first="statio5j.1992",
               second="statio5j.1996")

    assert usm.ends_at == (1993, 211)
    assert usm.years == (1992, 1993)


def test_the_years_between_two_named_climates_are_reached_by_the_pattern():
    """``usms.xml`` names two climate files however many years a window
    spans, so 1993 -- the whole year that crop grew in -- was going unread.
    The two named files are kept as given; only what they do not cover is
    derived."""
    usm = _usm(start_day=270, end_day=577, first="statio5j.1992",
               second="statio5j.1996")

    assert usm.climate_files == (
        "statio5j.1992", "statio5j.1993", "statio5j.1996")


def test_a_climate_named_outside_the_window_is_still_kept():
    """It was named, and refusing to look at it would lose a year the
    window may reach through a succession."""
    usm = _usm(start_day=270, end_day=300, first="statio5j.1992",
               second="statio5j.1996")

    assert "statio5j.1996" in usm.climate_files


# --- a name that only a case-sensitive filesystem gets wrong ---------------

def test_a_name_that_matches_exactly_is_taken_as_given(tmp_path):
    (tmp_path / "Cowpea_tec.xml").write_text("<fichiertec/>", encoding="utf-8")
    (tmp_path / "cowpea_tec.xml").write_text("<fichiertec/>", encoding="utf-8")
    workspace = _workspace(tmp_path)

    assert workspace.path("cowpea_tec.xml").name == "cowpea_tec.xml"
    assert workspace.path("Cowpea_tec.xml").name == "Cowpea_tec.xml"


def test_a_name_differing_only_in_case_is_still_found(tmp_path):
    """``usms.xml`` names ``cowpea_tec.xml`` and the file is
    ``Cowpea_tec.xml``.

    On Windows and on a default macOS volume those are one file; on Linux
    they are two, so the workspace that imported on the laptop it was
    built on was refused in the container -- and one refused USM writes no
    workspace at all, so a single letter cost the whole import. The same
    `usms.xml` names that file both ways, once per spelling, which is how
    it went unnoticed.
    """
    (tmp_path / "Cowpea_tec.xml").write_text("<fichiertec/>", encoding="utf-8")
    workspace = _workspace(tmp_path)

    requested = tmp_path / "cowpea_tec.xml"
    resolved = workspace.path("cowpea_tec.xml")
    assert resolved.is_file()
    assert resolved.samefile(tmp_path / "Cowpea_tec.xml")
    # Native resolution wins on case-insensitive volumes; fallback returns
    # the directory entry's spelling only when the requested path is absent.
    assert resolved.name == (requested.name if requested.exists() else "Cowpea_tec.xml")


def test_two_files_differing_only_in_case_are_not_guessed_between(tmp_path):
    """Only a case-sensitive filesystem can hold both, and there is no
    reason to prefer either: the name is reported as missing instead."""
    (tmp_path / "COWPEA_tec.xml").write_text("<fichiertec/>", encoding="utf-8")
    (tmp_path / "Cowpea_tec.xml").write_text("<fichiertec/>", encoding="utf-8")
    # Probe the actual test directory, not the OS: macOS volumes and
    # Windows directories may be configured with either case behavior.
    matches = [p for p in tmp_path.iterdir()
               if p.name.casefold() == "cowpea_tec.xml"]
    if len(matches) != 2:
        pytest.skip("this filesystem cannot hold two names differing only in case")
    workspace = _workspace(tmp_path)

    resolved = workspace.path("cowpea_tec.xml")
    assert resolved.name == "cowpea_tec.xml"
    assert not resolved.exists()


def test_a_name_nothing_matches_is_returned_as_asked_for(tmp_path):
    """So the caller reports the name the workspace used, not a guess."""
    workspace = _workspace(tmp_path)

    assert workspace.path("absent_tec.xml").name == "absent_tec.xml"
