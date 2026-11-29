"""Importing a rotation: a sequence experiment, not eight separate ones.

A `.SQX` differs from an ordinary X file in one structural way that
changes everything downstream: **the treatment number repeats** and the
`R` column numbers the components of the rotation.

    @N R O C TNAME.................... CU FL SA IC MP MI MF MR MC MT ME MH SM
     1 1 1 0 LTER TREAT 1 HI MZ         1  1  0  1  1  0  1  0  0  1  0  1  1
     1 2 1 0 LTER TREAT 1 HI FA         2  1  0  0  2  0  0  0  0  2  0  2  1
     1 3 1 0 LTER TREAT 1 HI SB         3  1  0  0  3  0  0  0  0  0  0  3  2

Keyed on `N`, the nine components of `MSKB8901` became one and the
rotation vanished -- the same defect as `*FERTILIZERS`, with more at
stake. These tests hold the shape: one `idMangt`, a `CropManagement` row
per `SeasonOrder`, one `SimUnitList` for the whole rotation.
"""

import re
import sqlite3
from pathlib import Path

import pytest

from modfilegen.Importer.DssatImporter import (
    applicability,
    conversions as cv,
    mapping,
    solfile,
    wthfile,
    xfile,
)
from modfilegen.Importer.DssatImporter.defaults import DefaultOracle
from modfilegen.parameter_resolver import ParameterResolver

CORPUS = Path("/home/midingoyi/projects/dssat-csm-data")
SEQUENCE = CORPUS / "Sequence" / "MSKB8901.SQX"
needs_corpus = pytest.mark.skipif(
    not SEQUENCE.is_file(), reason="dssat-csm-data is not on this machine"
)

# MSKB8901.SQX, abridged to three components and their levels.
EXCERPT = """*EXP.DETAILS: MSKB8901SQ KELLOGG BIOLOGICAL STATION

*TREATMENTS                        -------------FACTOR LEVELS------------
@N R O C TNAME.................... CU FL SA IC MP MI MF MR MC MT ME MH SM
 1 1 1 0 LTER TREAT 1 HI MZ         1  1  0  1  1  0  0  0  0  0  0  0  1
 1 2 1 0 LTER TREAT 1 HI FA         2  1  0  0  2  0  0  0  0  0  0  0  1
 1 3 1 0 LTER TREAT 1 HI SB         3  1  0  0  3  0  0  0  0  0  0  0  1

*CULTIVARS
@C CR INGENO CNAME
 1 MZ IB0089 GREAT LAKES 582
 2 FA IB0001 FALLOW
 3 SB MS0077 PIO9272 (00)

*FIELDS
@L ID_FIELD WSTA....  FLSA  FLOB  FLDT  FLDD  FLDS  FLST SLTX  SLDP  ID_SOIL    FLNAME
 1 MSKB0001 MSKB8901   -99     0 DR000     0     0 00000 -99    180  MSKB890001 KBS LTER

*INITIAL CONDITIONS
@C   PCR ICDAT  ICRT  ICND  ICRN  ICRE  ICWD ICRES ICREN ICREP ICRIP ICRID ICNAME
 1    MZ 89060   -99   -99     1     1   -99  1000   0.8   -99   100    15 start

*PLANTING DETAILS
@P PDATE EDATE  PPOP  PPOE  PLME  PLDS  PLRS  PLRD  PLDP  PLWT  PAGE  PENV  PLPH  SPRL                        PLNAME
 1 89124   -99   6.2   6.2     S     R    76     0     5   -99   -99   -99   -99     0                        -99
 2 89267   -99   6.2   6.2     S     R    76     0     5   -99   -99   -99   -99     0                        -99
 3 90149   -99    47    47     S     R    20     0     5   -99   -99   -99   -99     0                        -99

*SIMULATION CONTROLS
@N GENERAL     NYERS NREPS START SDATE RSEED SNAME.................... SMODEL
 1 GE              5     1     S 89060  2150 KBS LTER
@N OPTIONS     WATER NITRO SYMBI PHOSP POTAS DISES  CHEM  TILL   CO2
 1 OP              Y     Y     N     N     N     N     N     Y     M
@N MANAGEMENT  PLANT IRRIG FERTI RESID HARVS
 1 MA              R     R     R     N     M
"""


@pytest.fixture
def experiment():
    return xfile.read_text(EXCERPT, "Sequence/MSKB8901.SQX")


# --- the reader ------------------------------------------------------------


def test_every_component_of_the_rotation_survives(experiment):
    """Keyed on the treatment number, nine components became one."""
    assert len(experiment.treatments) == 3
    assert [t.season for t in experiment.treatments] == [1, 2, 3]
    assert {t.treatment_number for t in experiment.treatments} == {1}


def test_the_components_are_grouped_into_one_rotation(experiment):
    rotations = experiment.rotations()

    assert list(rotations) == [1]
    assert len(rotations[1]) == 3
    assert experiment.is_sequence


def test_an_ordinary_experiment_is_a_rotation_of_one_season():
    """The same shape, so nothing downstream needs two code paths: eight
    treatments of one season each."""
    ordinary = xfile.read_text(
        EXCERPT.replace(" 1 2 1 0", " 2 1 1 0").replace(" 1 3 1 0", " 3 1 1 0"),
        "Maize/X.MZX",
    )

    assert list(ordinary.rotations()) == [1, 2, 3]
    assert all(len(c) == 1 for c in ordinary.rotations().values())
    assert not ordinary.is_sequence


def test_a_component_past_nine_is_not_a_treatment_of_its_own():
    """`R` is one character wide and borrows `N`'s trailing space, so
    ` 110 1 0 ...` is N = 1, R = 10 -- and read as N = 110 it became a
    treatment of its own. 48 rows of the corpus are in that state."""
    sequence = xfile.read_text(
        EXCERPT.replace(" 1 3 1 0 LTER TREAT 1 HI SB",
                        " 110 1 0 LTER TREAT 1 HI SB"),
        "Sequence/X.SQX",
    )

    last = sequence.treatments[-1]
    assert last.treatment_number == 1
    assert last.season == 10
    assert list(sequence.rotations()) == [1]


# --- a fallow season ------------------------------------------------------


def test_a_fallow_season_is_a_season_and_not_a_refusal(experiment):
    """It was refused for a while, and should not have been: DSSAT writes
    it as a component with a cultivar line of its own
    (`FA IB0001 FALLOW`) and a planting record. What it lacks is genotype
    files, which is the export's business."""
    applicability.check(experiment)          # does not raise

    fallow = experiment.treatments[1]
    cultivar = experiment.level_for(fallow, "CU")
    assert cultivar.get("CR") == "FA"
    assert cultivar.get("CNAME") == "FALLOW"
    assert experiment.level_for(fallow, "MP").get("PDATE") == "89267"


def test_fallow_has_a_model_family_even_though_it_grows_nothing():
    """DSSAT forces CROPGRO for a fallow (IPSIM.for:710)."""
    assert mapping.MODEL_FAMILY["FA"] == "CRGRO"


# --- an operation dated across a year boundary ----------------------------


def test_an_offset_is_a_difference_of_dates_and_not_of_days():
    """MSKB8901 tills on 91115 in a season sown 90291: 189 days later,
    while the days of year differ by -176. Taken as days of year, the
    export rebuilt April 1990 and the successive converter refused the
    season -- "Season 4 first operation on 1990-04-25 is not after the
    preceding season operation on 1990-05-29"."""
    assert cv.days_between("90291", "91115") == 189
    assert cv.date_to_doy("91115") - cv.date_to_doy("90291") == -176
    # Negative is normal and meaningful: a pre-sowing tillage.
    assert cv.days_between("89124", "89111") == -13
    assert cv.days_between("89124", None) is None


# --- the mapping ----------------------------------------------------------


@pytest.fixture
def change(masterinput_copy, modelsdictionary_db):
    experiment = xfile.read_text(EXCERPT, "Sequence/MSKB8901.SQX")
    master = sqlite3.connect(str(masterinput_copy))
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        oracle = DefaultOracle(ParameterResolver(dictionary, master))
        yield mapping.map_experiment(experiment, oracle, {}, {})
    finally:
        dictionary.close()
        master.close()


def test_one_management_with_a_row_per_season(change):
    """Not three managements: one, with three seasons -- the shape the
    successive converter reads and what the fixture's
    ROT_MAIZE_PEANUT_3Y looks like."""
    rows = change.rows_of("CropManagement")

    assert len(rows) == 3
    assert {row.values["idMangt"] for row in rows} == {"MSKB8901SQ_T1"}
    assert [row.values["SeasonOrder"] for row in rows] == [1, 2, 3]


def test_the_season_year_offset_is_counted_from_the_first_season(change):
    """The export rebuilds each sowing as StartYear + SeasonYearOffset, so
    89, 89 and 90 give 0, 0 and 1."""
    rows = change.rows_of("CropManagement")

    assert [row.values["SeasonYearOffset"] for row in rows] == [0, 0, 1]
    assert [row.values["sowingdate"] for row in rows] == [124, 267, 149]


def test_the_offset_counts_from_the_start_year_and_not_the_first_sowing(
    masterinput_copy, modelsdictionary_db
):
    """`sowing_year = StartYear + SeasonYearOffset`, and the start year is
    the simulation's. A simulation that starts in 1988 and first sows in
    1989 gives its first season an offset of **1**, not 0.

    Counting from the first sowing gave the same answer on MSKB8901,
    where the simulation starts in the year it first sows, which is why
    nothing revealed it.
    """
    earlier = EXCERPT.replace("ICDAT  ICRT", "ICDAT  ICRT").replace(
        " 1    MZ 89060", " 1    MZ 88330"
    ).replace("     S 89060  2150", "     S 88330  2150")
    experiment = xfile.read_text(earlier, "Sequence/MSKB8901.SQX")
    master = sqlite3.connect(str(masterinput_copy))
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        oracle = DefaultOracle(ParameterResolver(dictionary, master))
        change = mapping.map_experiment(experiment, oracle, {}, {})
    finally:
        dictionary.close()
        master.close()

    rows = change.rows_of("CropManagement")
    assert [row.values["SeasonYearOffset"] for row in rows] == [1, 1, 2]


def test_each_season_keeps_its_own_cultivar(change):
    rows = change.rows_of("CropManagement")
    cultivars = {
        row.values["IdCultivar"]: row.values["IdcultivarDssat"]
        for row in change.rows_of("ListCultivars")
    }

    assert [cultivars[row.values["Idcultivar"]] for row in rows] == \
        ["IB0089", "IB0001", "MS0077"]


def test_no_simulation_without_a_station(change):
    """A simulation needs a point, and this excerpt was mapped without
    the weather, so none is written -- rather than a row whose idPoint is
    null. The window of a real rotation is asserted below, on the file."""
    assert change.rows_of("SimUnitList") == ()


def test_a_per_season_override_names_its_own_season(change):
    """A row-spacing of 20 cm belongs to the soybean season and not to the
    maize ones, so SeasonOrder is part of the key."""
    spacings = {
        override.qualifiers["SeasonOrder"]: override.value
        for override in change.overrides
        if override.parameter == "ROWSPC"
    }

    assert spacings == {1: "76", 2: "76", 3: "20"}


# --- the whole corpus of sequences ----------------------------------------


@needs_corpus
def test_every_sequence_experiment_of_the_corpus_reads():
    """Eleven of them, and every one is a rotation with fallow seasons --
    which is why refusing fallow would have refused them all."""
    found = {}
    for path in sorted((CORPUS / "Sequence").glob("*.SQX")):
        experiment = xfile.read_x_file(path)
        found[path.name] = (
            len(experiment.rotations()), len(experiment.treatments),
        )

    assert len(found) == 11
    assert found["MSKB8901.SQX"] == (1, 9)
    assert found["CHWC0012.SQX"] == (1, 17)
    assert found["UFGA7803.SQX"] == (2, 4)
    assert all(seasons > rotations for rotations, seasons in found.values())


@needs_corpus
def test_the_corpus_is_mostly_importable_and_the_rest_says_why():
    """What a survey of 300 experiments reports. The numbers are the
    measure of how much of DSSAT MasterInput covers, and the reasons are
    the work list."""
    experiments = [
        xfile.read_x_file(path)
        for path in sorted(CORPUS.glob("*/*"))
        if re.fullmatch(r"\.\w\wX", path.suffix, re.I)
    ]

    survey = applicability.survey(experiments)

    assert len(survey["importable"]) == 233
    assert len(survey["reject_a_start_before_its_initial_conditions"]) == 42
    assert len(survey["reject_an_unknown_crop"]) == 7
    assert len(survey["reject_an_environment_modification"]) == 9
    # Five sequences lay a season's first operation before the previous
    # season's harvest: CHWC0012, CHWC0014 and QUKY1101 to 1103. A sixth,
    # UFGA7804, does it too and is refused earlier for its start date.
    assert len(survey[
        "reject_an_operation_before_the_previous_season_ends"]) == 5
    assert len(survey["reject_a_chemical_application"]) == 4
    assert sum(len(codes) for codes in survey.values()) == 300


@needs_corpus
def test_a_real_rotation_imports(masterinput_copy, modelsdictionary_db):
    """MSKB8901 end to end: nine seasons under one management, from the
    file on disk."""
    experiment = xfile.read_x_file(SEQUENCE)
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
        change = mapping.map_experiment(experiment, oracle, soils, weather)
    finally:
        dictionary.close()
        master.close()

    seasons = change.rows_of("CropManagement")
    assert len(seasons) == 9
    assert [row.values["SeasonYearOffset"] for row in seasons] == \
        [0, 0, 1, 1, 2, 2, 3, 3, 4]
    simulation, = change.rows_of("SimUnitList")
    assert simulation.values["StartYear"] == 1989
    assert simulation.values["StartDay"] == 60          # ICDAT 89060
    assert simulation.values["idMangt"] == "MSKB8901SQ_T1"
    # Ten tillage passes over seven of the nine seasons: the soybean of
    # season 3 and the maize of season 5 have none.
    assert len(change.rows_of("SoilTillageOperations")) == 10
    assert [
        row.values["DSTill"]
        for row in change.rows_of("SoilTillageOperations")[:4]
    ] == [-13, -3, 243, 243]


# --- a fallow season with no sowing date ----------------------------------


def test_a_fallow_without_a_sowing_date_carries_its_harvest_day():
    """`DHarvest` is days from sowing -- except where there is no sowing.

    23 of the 58 fallow seasons of `dssat-csm-data` declare no planting
    level at all, so there is nothing to count days from. All 23 declare
    their own `HDATE`, so that is what `DHarvest` carries, as a day of
    year, and the export reads it that way when `sowingdate` is null.

    The alternative was to derive the fallow's sowing from the previous
    season's harvest. It is a better idea on paper -- `DHarvest` would
    keep one meaning everywhere -- and the corpus defeats it: only 16 of
    the 23 follow a season with a declared harvest date, while the other
    7 follow one harvested at maturity (`HARVS = M`), whose date the
    simulation decides and nothing can know at import time.

    The discriminator is therefore the missing sowing and not the crop: a
    dated fallow, which 35 of the 58 are, goes through the ordinary path.
    """
    from modfilegen.Importer.DssatImporter.defaults import DefaultOracle
    # Three components, the middle one a fallow with no MP pointer and a
    # harvest of its own. Quoted from UFGA7804.SQX's shape.
    excerpt = EXCERPT.replace(
        " 1 2 1 0 LTER TREAT 1 HI FA         2  1  0  0  2  0  0  0  0  0  0  0  1",
        " 1 2 1 0 LTER TREAT 1 HI FA         2  1  0  0  0  0  0  0  0  0  0  1  1",
    ) + """
*HARVEST DETAILS
@H HDATE  HSTG  HCOM HSIZE   HPC  HBPC HNAME
 1 90100 GS000   -99   -99   100     0 fallow ends
"""
    experiment = xfile.read_text(excerpt, "Sequence/X.SQX")
    fallow = experiment.treatments[1]

    assert experiment.level_for(fallow, "MP") is None
    assert experiment.level_for(fallow, "MH").get("HDATE") == "90100"


def test_a_four_digit_year_is_read_too():
    """DSSAT 4.8 reads a four-digit year as well as two -- `Y4K_DOY` in
    ipexp.for -- and newer files use it: UFGA7804.SQX writes 2021001."""
    assert cv.yyddd_to_date("2021001") == (2021, 1)
    assert cv.yyddd_to_date("21001") == (2021, 1)
    assert cv.yyddd_to_date("76001") == (1976, 1)
    with pytest.raises(ValueError, match="yyddd or yyyyddd"):
        cv.yyddd_to_date("1")


@needs_corpus
def test_the_soil_must_be_known_before_the_simulation_begins():
    """Measuring the soil **before** the run is normal and accepted -- 16
    experiments do it, one 49 years earlier with a generic profile, and
    the start is then SDATE. Measuring it **after** is the contradiction,
    and 42 experiments do that: UFGA7804 starts on 78110, sows on 78120
    and samples its soil on 78166, after the crop is in the ground.
    """
    refused = xfile.read_x_file(CORPUS / "Sequence" / "UFGA7804.SQX")
    accepted = xfile.read_x_file(CORPUS / "Maize" / "BRPI0202.MZX")

    with pytest.raises(applicability.NotImportable, match="56 day"):
        applicability.reject_a_start_before_its_initial_conditions(refused)
    applicability.reject_a_start_before_its_initial_conditions(accepted)


@needs_corpus
def test_ten_of_the_eleven_sequence_experiments_import(tmp_path):
    """The eleventh, EBAF1101, names a weather station the corpus has no
    file for, and is refused by name rather than imported without it."""
    from modfilegen.Importer.DssatImporter import solfile, wthfile

    imported = {}
    refused = {}
    for path in sorted((CORPUS / "Sequence").glob("*.SQX")):
        experiment = xfile.read_x_file(path)
        try:
            soils = {
                code: solfile.find_profile(code, CORPUS / "Soil")
                for code in {
                    field.get("ID_SOIL")
                    for field in experiment.fields_.values()
                    if field.get("ID_SOIL")
                }
            }
            weather = {
                wthfile.station_key(station): wthfile.read_station(
                    station, CORPUS / "Weather"
                )
                for station in {
                    field.get("WSTA")
                    for field in experiment.fields_.values()
                    if field.get("WSTA")
                }
            }
        except KeyError as missing:
            refused[path.name] = str(missing)
            continue
        assert soils and weather
        imported[path.name] = len(experiment.treatments)

    assert len(imported) == 10
    assert imported["MSKB8902.SQX"] == 56
    assert list(refused) == ["EBAF1101.SQX"]


def test_the_year_of_a_season_is_walked_and_not_read_from_its_date():
    """A season's own date can carry a stale year.

    `UFGA7804` reuses planting level 1 for its first and fifth seasons, so
    the fifth carries `78120` while it happens in 1979 -- bean, fallow and
    bean in 1978, then fallow and soybean in 1979, then fallow in 1980.
    Read from the year digits, two seasons a year apart came out with the
    same offset and the export put them in the same year.

    So the year is found by advancing through the rotation: each season's
    reference day is its sowing, or its harvest when it has none, and the
    year is the first in which that day falls after the season before.
    """
    excerpt = EXCERPT.replace(
        "@N R O C TNAME.................... CU FL SA IC MP MI MF MR MC MT ME MH SM\n"
        " 1 1 1 0 LTER TREAT 1 HI MZ         1  1  0  1  1  0  0  0  0  0  0  0  1\n"
        " 1 2 1 0 LTER TREAT 1 HI FA         2  1  0  0  2  0  0  0  0  0  0  0  1\n"
        " 1 3 1 0 LTER TREAT 1 HI SB         3  1  0  0  3  0  0  0  0  0  0  0  1\n",
        "@N R O C TNAME.................... CU FL SA IC MP MI MF MR MC MT ME MH SM\n"
        " 1 1 1 0 Bean                       1  1  0  1  1  0  0  0  0  0  0  0  1\n"
        " 1 2 1 0 Bean again                 1  1  0  0  2  0  0  0  0  0  0  0  1\n"
        " 1 3 1 0 Bean a third time          1  1  0  0  1  0  0  0  0  0  0  0  1\n",
    )
    experiment = xfile.read_text(excerpt, "Sequence/X.SQX")
    mapper = _mapper_for(experiment)

    # Levels 1, 2 then 1 again: days 124, 267, 124. The third repeats a
    # day already past, so it is the following year.
    assert mapper.rotation_offsets(experiment.treatments) == [0, 0, 1]


def _mapper_for(experiment):
    """A mapper with no database, for the parts that need none."""
    from modfilegen.Importer.DssatImporter.mapping import _Mapper

    return _Mapper(experiment, oracle=None)


# --- a season that starts before the one before it ends --------------------


@needs_corpus
def test_an_operation_before_the_previous_harvest_is_declined_by_name():
    """CHWC0012.SQX sows its wheat 11304 and prepares its seedbed 11298,
    before the cotton of the season before is taken off on 11300.

    A season owns the operations that precede its own sowing, which is why
    the successive converter closes a season the day before the next
    season's first operation -- and STICS v11 states the same rule, the
    two agreeing being the invariant the comparison between models rests
    on. That leaves no boundary for a season whose first operation falls
    before the previous harvest: it would have to begin before the one
    before it ends. The field operation is ordinary, the layout as a
    sequence is not, and the experiment is declined before anything is
    written rather than halfway through the export.
    """
    experiment = xfile.read_x_file(
        next(CORPUS.rglob("CHWC0012.SQX"))
    )

    with pytest.raises(applicability.NotImportable) as refusal:
        applicability.reject_an_operation_before_the_previous_season_ends(
            experiment
        )

    message = str(refusal.value)
    assert "season 3 has an operation on 11298" in message
    assert "season 2 is harvested on 11303" in message


@needs_corpus
def test_a_rotation_whose_seasons_do_not_overlap_is_still_importable():
    """The rule must not refuse MSKB8901, whose nine seasons till 13 and 3
    days before each sowing without ever reaching back past a harvest."""
    for name in ("MSKB8901.SQX", "MSKB8902.SQX"):
        experiment = xfile.read_x_file(next(CORPUS.rglob(name)))
        applicability.reject_an_operation_before_the_previous_season_ends(
            experiment
        )


@needs_corpus
def test_the_rule_only_looks_at_rotations():
    """An ordinary X file gives each treatment one component, so there is
    no previous season to reach back past."""
    experiment = xfile.read_x_file(CORPUS / "Maize" / "BRPI0202.MZX")

    assert all(len(c) == 1 for c in experiment.rotations().values())
    applicability.reject_an_operation_before_the_previous_season_ends(
        experiment
    )
