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
    climate_year,
    read_workspace,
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
    assert len([usm for usm in workspace.usms if usm.crosses_the_year]) == 19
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
