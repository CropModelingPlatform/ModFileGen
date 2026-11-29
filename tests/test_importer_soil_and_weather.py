"""The soil and the weather of an experiment.

Stream C of `docs/dssat_import_architecture.md` section 9. Both are
**shared** between experiments on purpose (section 11): a DSSAT soil id and
a station code are already namespaced by institute and site, and two
experiments at one site really do use the same profile and the same
weather. So the unit here is the profile and the station, not the file.

The excerpts are quoted from `Soil/BR.SOL` and `Weather/BRPI0201.WTH`.
"""

import re
from pathlib import Path

import pytest

from modfilegen.Importer.DssatImporter import fixed_format as ff
from modfilegen.Importer.DssatImporter import solfile, wthfile, xfile

SOL = """*SOILS: General DSSAT Soil Input File
! DSSAT v4.8; 11/22/2024
!
! The following generic information was developed by A.J. Gijsman.

*BRPI020001  ESALQ       C       120 TERRA ROXA (RAINFED)
@SITE        COUNTRY          LAT     LONG SCS FAMILY
 PIRACICABA  BRAZIL       -22.430  -47.250 Typic Eutrudox
@ SCOM  SALB  SLU1  SLDR  SLRO  SLNF  SLPF  SMHB  SMPX  SMKE
     R  0.14   6.0  0.30  83.0  1.00  0.90  IB00  IB00  IB00
@  SLB  SLMH  SLLL  SDUL  SSAT  SRGF  SSKS  SBDM  SLOC  SLCL  SLSI  SLCF  SLNI  SLHW  SLHB  SCEC  SADC
    20     A 0.170 0.280 0.450 1.000  0.10  0.90  1.40  61.0  17.0   0.0 0.100   5.0   -99  10.0   -99
    40    AA 0.180 0.290 0.450 1.000  0.10  0.90  1.10  61.0  19.0   0.0 0.100   5.0   -99   9.0   -99
   120    AB 0.180 0.280 0.460 0.600  0.10  1.10  1.40  61.0  17.0   0.0 0.100   5.0   -99   8.0   -99

*BRPI020003  FAZ AREAO   C       120 TERRA ROXA
@SITE        COUNTRY          LAT     LONG SCS FAMILY
 Piracicaba  Brazil       -22.701  -47.642 Typic Haplodux
@ SCOM  SALB  SLU1  SLDR  SLRO  SLNF  SLPF  SMHB  SMPX  SMKE
     R  0.14   9.1  0.30  72.0  1.00  1.00 IB001 IB001 IB001
@  SLB  SLMH  SLLL  SDUL  SSAT  SRGF  SSKS  SBDM  SLOC  SLCL  SLSI  SLCF  SLNI  SLHW  SLHB  SCEC  SADC
    20     A 0.180 0.300 0.430 1.000  0.10  1.00  1.60  55.0  20.0   0.0 0.120   5.5   -99  11.0   -99
"""

WTH = """*WEATHER DATA : Piracicaba, SP. Brazil

@ INSI      LAT     LONG  ELEV   TAV   AMP REFHT WNDHT
  BRPI  -22.430  -47.250   580  21.6   7.2 -99.0   2.0
@DATE  SRAD  TMAX  TMIN  RAIN
02001  11.3  28.2  19.6  21.6
02002  16.2  31.9  22.5   0.0
02003  22.1  32.0  21.0   0.0
"""


# --- the soil --------------------------------------------------------------


@pytest.fixture
def profiles():
    return {p.code: p for p in solfile.read_profiles(SOL, "Soil/BR.SOL")}


def test_a_sol_file_holds_many_profiles(profiles):
    """One file per region, not one per experiment: BRPI020001 lives in
    BR.SOL with every other Brazilian profile."""
    assert sorted(profiles) == ["BRPI020001", "BRPI020003"]


def test_the_title_line_opens_no_profile(profiles):
    """`*SOILS: General DSSAT Soil Input File` is a title, and the fifty
    lines of `!` under it are a comment."""
    assert "SOILS" not in profiles


def test_the_profile_header_is_read_by_position(profiles):
    """`@SITE` is a ruler and the `*` line is not, so its positions come
    from the format. SL_SOURCE is why they have to: it holds `FAZ AREAO`,
    two words, so splitting on whitespace would put the texture class in
    the institute."""
    assert profiles["BRPI020001"].site.get("SL_SOURCE") == "ESALQ"
    assert profiles["BRPI020003"].site.get("SL_SOURCE") == "FAZ AREAO"
    assert profiles["BRPI020003"].site.get("SLTX") == "C"
    assert profiles["BRPI020003"].site.get("SLDP") == "120"
    assert profiles["BRPI020003"].site.get("SL_NAME") == "TERRA ROXA"


def test_the_two_site_rulers_become_one_level(profiles):
    """`@SITE` and `@ SCOM` are the soil's site properties together."""
    site = profiles["BRPI020001"].site

    assert site.get("COUNTRY") == "BRAZIL"
    assert site.get("LAT") == "-22.430"
    assert site.get("SCS FAMILY") == "Typic Eutrudox"
    assert site.get("SALB") == "0.14"
    assert site.get("SLDR") == "0.30"
    assert site.get("SLPF") == "0.90"


def test_every_layer_is_read_in_order(profiles):
    profile = profiles["BRPI020001"]

    assert len(profile.layers) == 3
    assert [layer.get("SLB") for layer in profile.layers] == ["20", "40", "120"]
    assert [layer.get("SLLL") for layer in profile.layers] == \
        ["0.170", "0.180", "0.180"]
    assert profile.layers[2].get("SSKS") == "0.10"
    assert profile.layers[2].get("SBDM") == "1.10"
    assert profile.layers[0].get("SLHB") is None      # -99 is absent


def test_a_profile_knows_every_column_it_was_read_from(profiles):
    read = profiles["BRPI020001"].read_columns()

    assert ("*SOILS", "SLLL") in read
    assert ("*SOILS", "ID_SOIL") in read


# --- the weather -----------------------------------------------------------


def test_a_station_header_and_its_days():
    series = wthfile.read_series(WTH, "Weather/BRPI0201.WTH")

    assert series.station == "BRPI"
    assert series.header.get("WNDHT") == "2.0"
    assert series.header.get("REFHT") is None         # -99.0 is absent
    assert len(series.days) == 3
    assert series.days[0].date == "02001"
    assert series.days[0].values["RAIN"] == 21.6
    assert series.days[0].line == 6


def test_a_dollar_sign_opens_a_weather_title():
    """99 of the 1049 weather files write `$WEATHER DATA :` instead of
    `*WEATHER DATA :`. A reader that accepted only `*` found no section in
    them at all, so 26 stations came back with no header and 157 000 daily
    rows were quietly missing."""
    series = wthfile.read_series(
        WTH.replace("*WEATHER", "$WEATHER"), "Weather/AZMC8832.WTH"
    )

    assert series is not None
    assert len(series.days) == 3
    assert series.header.get("LAT") == "-22.430"


def test_a_value_with_a_unit_stuck_to_it_still_reads():
    """The corpus writes `-99m` for a missing rainfall, `50.0N` for a
    latitude, `0.4r` for a dew point. Over the weather files that habit
    accounts for about eleven thousand cells."""
    assert ff.as_number("  -99m") is None
    assert ff.as_number("  50.0N") == 50.0
    assert ff.as_number("   0.4r") == 0.4
    assert ff.is_absent("  -99m")
    # WSW is a wind direction, not a number with a letter on it.
    assert ff.as_number("   WSW") is None


def test_a_trailing_note_does_not_become_the_value():
    """The last column of a ruler runs to the end of the line, so a note
    lands in it: `' -99   Wind data from Ames 8 WSW'`. The number is the
    first token there, not the last -- `8` is part of a sentence."""
    assert ff.as_number(" -99   Wind data from Ames 8 WSW", first=True) is None
    # Everywhere else the spill is before the number, so the last wins.
    assert ff.as_number(" Russet Burbank       1") == 1.0


def test_the_two_word_column_name_of_a_sol_file_is_one_column():
    """`SCS FAMILY` is the only DSSAT column name holding a space, so a
    tokeniser splits it in two and `Typic Eutrudox` lands in neither."""
    ruler = ff.Ruler.from_header(
        "@SITE        COUNTRY          LAT     LONG SCS FAMILY"
    )

    assert "SCS FAMILY" in ruler.names
    assert "FAMILY" not in ruler.names


def test_an_unparseable_cell_is_recorded_and_does_not_lose_the_series():
    """One bad cell must not lose twenty years of weather, and must not be
    dropped in silence either."""
    series = wthfile.read_series(
        WTH.replace("  11.3", "  wrong"), "Weather/BRPI0201.WTH"
    )

    assert len(series.days) == 3
    assert series.days[0].values["SRAD"] is None
    assert len(series.problems) == 1
    assert "SRAD" in series.problems[0]


def test_a_file_with_no_header_is_refused_by_name(tmp_path):
    """Nothing says where the station is, so nothing can write its .WTH
    header back. 26 stations of the corpus are in this state."""
    (tmp_path / "ZZZZ0101.WTH").write_text(
        "*WEATHER DATA : nowhere\n@DATE  SRAD  TMAX  TMIN  RAIN\n"
        "02001  11.3  28.2  19.6  21.6\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="none of them carries"):
        wthfile.read_station("ZZZZ", tmp_path)


def test_every_file_of_a_station_belongs_to_the_station(tmp_path):
    """A station's record is split by year -- WSTA + YY + 01 -- and the
    corpus has between 1 and 41 files per station. All of them are
    imported, whatever the simulated window."""
    for year in ("01", "02"):
        # Every date of the file, not just the first: a year's file holds
        # that year, and two files giving the same day are a different
        # case, covered just below.
        (tmp_path / f"BRPI{year}01.WTH").write_text(
            WTH.replace("\n02", f"\n{year}"), encoding="utf-8"
        )
    (tmp_path / "OTHR0101.WTH").write_text(WTH, encoding="utf-8")

    paths = wthfile.station_files("BRPI0201", tmp_path)
    series = wthfile.read_station("BRPI0201", tmp_path)

    # The file WSTA names comes first -- it is the record -- and its
    # sibling years follow.
    assert [path.name for path in paths] == ["BRPI0201.WTH", "BRPI0101.WTH"]
    assert len(series.days) == 6
    assert len(series.source_files) == 2


def test_a_day_measured_twice_with_the_same_values_is_read_once(tmp_path):
    """Two files of one station may overlap; where they agree nothing is
    lost, so the repeat is dropped rather than refused."""
    (tmp_path / "BRPI0101.WTH").write_text(WTH, encoding="utf-8")
    (tmp_path / "BRPI0201.WTH").write_text(WTH, encoding="utf-8")

    series = wthfile.read_station("BRPI0201", tmp_path)

    assert [day.date for day in series.days] == ["02001", "02002", "02003"]
    assert len(series.source_files) == 2


def test_a_day_measured_twice_with_different_values_is_refused_by_line(tmp_path):
    """DSSAT 4.8 ships MSKB0701.WTH with 07253 and 07325 four times each,
    a cross of two TMAX and two TMIN candidates. RAclimateD is keyed by
    (idPoint, w_date), so one of the two would silently win."""
    (tmp_path / "BRPI0201.WTH").write_text(
        WTH + "02003  22.1  99.9  21.0   0.0\n", encoding="utf-8")

    with pytest.raises(ValueError) as refusal:
        wthfile.read_station("BRPI0201", tmp_path)

    message = str(refusal.value)
    assert "2002-003 is measured twice" in message
    # Both lines are named, which the downstream duplicate-identity guard
    # could not do: it sees a RAclimateD key and blames identity.py.
    assert "BRPI0201.WTH:8" in message and "BRPI0201.WTH:9" in message
    assert "'TMAX': 32.0" in message and "'TMAX': 99.9" in message


def test_a_station_with_no_file_is_refused(tmp_path):
    with pytest.raises(KeyError, match="no .WTH file"):
        wthfile.read_station("ZZZZ", tmp_path)


# --- the whole corpus ------------------------------------------------------


CORPUS = Path("/home/midingoyi/projects/dssat-csm-data")


@pytest.mark.skipif(
    not CORPUS.is_dir(), reason="dssat-csm-data is not on this machine"
)
def test_every_soil_profile_of_the_corpus_reads():
    directory = CORPUS / "Soil"
    profiles = layers = 0
    for path in sorted(directory.glob("*.SOL")):
        found = solfile.read_sol_file(path)
        profiles += len(found)
        layers += sum(len(profile.layers) for profile in found.values())

    assert profiles == 3828
    assert layers == 36137


@pytest.mark.skipif(
    not CORPUS.is_dir(), reason="dssat-csm-data is not on this machine"
)
def test_every_station_the_corpus_asks_for_reads_every_day():
    """230 WSTA values, 597 658 daily rows, with nothing unparseable.

    Enumerated from what the X files **ask for** and not from the file
    names on disk, because one WSTA is one record: a four-letter field
    resolves to its ``<code><yy>01`` years and an eight-character one to
    the file it names. Scanning the directory for four-letter prefixes --
    which this test used to do -- is the very assumption that merged
    ``UFJA0219`` into the other 21 ``UFJA`` files.

    The count is the whole point: it is what the corpus holds, measured
    independently, so a reader that quietly skipped a file or a column
    would come back short. Days are counted per record, so a file two
    WSTA values both resolve to is counted in each -- they are two
    records that happen to share a year.
    """
    directory = CORPUS / "Weather"
    asked = set()
    for path in sorted(CORPUS.rglob("*")):
        if not re.fullmatch(r"\.[A-Za-z]{2}X", path.suffix):
            continue
        for field in xfile.read_x_file(path).fields_.values():
            station = (field.get("WSTA") or "").strip()
            if station:
                asked.add(wthfile.station_key(station))
    days = problems = 0
    refused = []
    for station in sorted(asked):
        try:
            series = wthfile.read_station(station, directory)
        except Exception as exc:
            refused.append(f"{station}: {exc}")
            continue
        days += len(series.days)
        problems += len(series.problems)

    assert len(asked) == 230
    assert days == 597658
    # Three records measure a calendar day twice and disagree about it,
    # which is a defect of the files themselves: BUCH9801 writes 1998-091
    # as all -99 and then as real values, IUAF9701 and TUPA2001 give two
    # readings of one day. Before the WSTA key these were ten, because a
    # multi-year file and the per-year files of the same prefix were read
    # as one record -- a contradiction DSSAT never sees, since it opens
    # exactly one file.
    measured_twice = [entry.split(":")[0] for entry in refused
                      if "measured twice" in entry]
    assert measured_twice == ["BUCH", "IUAF9901", "TUPA"]
    # The other 24 name a file the corpus does not ship -- 14 of them
    # TRKO variants. DSSAT would stop on them too: ipexp.for:775 reports
    # "Neither <file> nor <code>.WTH" and there is no TRKO.WTH either.
    assert len(refused) == 27
    # 483 cells are malformed in the corpus itself: three values jammed
    # into one field with no separator (`'   5.25-10.00-13.00'`), a
    # sentence in the last column (`'Wind data from Ames 8 WSW'`), an
    # inline note. They are recorded, which is the point -- a reader that
    # returned None for them without a word would lose them and nobody
    # would know.
    assert problems == 483


@pytest.mark.skipif(
    not CORPUS.is_dir(), reason="dssat-csm-data is not on this machine"
)
def test_the_soil_and_station_of_brpi0202_are_found_where_the_x_file_says():
    """The join an import makes: *FIELDS names a station and a profile,
    and both live in files of their own, under a key and not a path."""
    profile = solfile.find_profile("BRPI020001", CORPUS / "Soil")
    series = wthfile.read_station("BRPI0201", CORPUS / "Weather")

    assert Path(profile.source_file).name == "BR.SOL"
    assert len(profile.layers) == 3
    # The series is named by the WSTA field, which is the record.
    assert series.station == "BRPI0201"
    assert len(series.days) == 365
    assert series.header.get("WNDHT") == "2.0"
