"""An X file read into an `Experiment`.

Streams B of `docs/dssat_import_architecture.md` section 9: the section
registry and the file reader. The excerpt below is `Maize/BRPI0202.MZX`,
shortened but not altered -- 8 treatments over 4 cultivars, 2 fields, 2
sets of initial conditions, 30 irrigations.

The corpus test at the end is the one that matters most: all 300 X files
of `dssat-csm-data` must read, and the list of things that had to be
handled to get there is in `TODO.md` -- commented-out lines, the DOS
end-of-file byte, joined header names, inline annotations, left-aligned
fields wider than their header, and a ruler repeated per level.
"""

import re
from pathlib import Path

import pytest

from modfilegen.Importer.DssatImporter import experiment as ex
from modfilegen.Importer.DssatImporter import sections as section_parsers
from modfilegen.Importer.DssatImporter import xfile

EXCERPT = """*EXP.DETAILS: BRPI0202MZ MAIZE IRRIGATED AND RAINFALL

*GENERAL
@PEOPLE
Cecilia M. Tojo Soler, Paulo C. Sentelhas, and Gerrit Hoogenboom
@ADDRESS
ESALQ - University of Sao Paulo
@SITE
Piracicaba, SP. Brazil
@ PAREA  PRNO  PLEN  PLDR  PLSP  PLAY HAREA  HRNO  HLEN  HARM.........
    -99   -99   -99   -99   -99   -99   -99   -99   -99   -99
@NOTES
 Publications
 Soler, C.M.T., Sentelhas, P.C., Hoogenboom, G. 2007.

*TREATMENTS                        -------------FACTOR LEVELS------------
@N R O C TNAME.................... CU FL SA IC MP MI MF MR MC MT ME MH SM
 1 1 0 0 AG9010 - Rainfed           1  1  0  1  1  0  1  0  0  0  0  0  1
 5 1 0 0 AG9010 - IRRIGATED         1  2  0  2  1  1  2  0  0  0  0  0  1

*CULTIVARS
@C CR INGENO CNAME
 1 MZ IB0171 AG9010

*FIELDS
@L ID_FIELD WSTA....  FLSA  FLOB  FLDT  FLDD  FLDS  FLST SLTX  SLDP  ID_SOIL    FLNAME
 1 BRPI0001 BRPI0201   -99     0 DR000     0     0 00000 -99    120  BRPI020001 RAINFED EXPERIMENT
 2 BRPI0002 BRPI0201   -99     0 DR000     0     0 00000 -99    120  BRPI020002 IRRIGATED EXPERIMENT
@L ...........XCRD ...........YCRD .....ELEV .............AREA .SLEN .FLWR .SLAS FLHST FHDUR
 1               0               0         0                 0     0     0     0   -99   -99
 2               0               0         0                 0     0     0     0   -99   -99

*INITIAL CONDITIONS
@C   PCR ICDAT  ICRT  ICND  ICRN  ICRE  ICWD ICRES ICREN ICREP ICRIP ICRID ICNAME
 1    MZ 02060   -99   -99     1     1   -99  5100   1.5   -99   100    15 rainfed
@C  ICBL  SH2O  SNH4  SNO3
 1    20   .25    .4   3.9
 1   120   .26    .4   3.9
@C   PCR ICDAT  ICRT  ICND  ICRN  ICRE  ICWD ICRES ICREN ICREP ICRIP ICRID ICNAME
 2    MZ 02060   -99   -99     1     1   -99  5800   1.5   -99   100    15 irrigated
@C  ICBL  SH2O  SNH4  SNO3
 2    20   .26    .4   3.9
 2   120   .25    .4   3.9

*PLANTING DETAILS
@P PDATE EDATE  PPOP  PPOE  PLME  PLDS  PLRS  PLRD  PLDP  PLWT  PAGE  PENV  PLPH  SPRL                        PLNAME
 1 02072 02078     7     5     S     R    80    45     5   -99   -99   -99   -99     0                        -99

*IRRIGATION AND WATER MANAGEMENT
@I  EFIR  IDEP  ITHR  IEPT  IOFF  IAME  IAMT IRNAME
 1    .9   -99   -99   -99   -99   -99   -99 -99
@I IDATE  IROP IRVAL
 1 02073 IR004    13
 1 02080 IR004    10

*SIMULATION CONTROLS
@N GENERAL     NYERS NREPS START SDATE RSEED SNAME.................... SMODEL
 1 GE              1     1     S 02060  2150 2002 Maize Experiment Ir
@N OPTIONS     WATER NITRO SYMBI PHOSP POTAS DISES  CHEM  TILL   CO2
 1 OP              Y     Y     N     N     N     N     N     Y     M
@N MANAGEMENT  PLANT IRRIG FERTI RESID HARVS
 1 MA              R     R     R     N     M

@  AUTOMATIC MANAGEMENT
@N PLANTING    PFRST PLAST PH2OL PH2OU PH2OD PSTMX PSTMN
 1 PL          02072 02072    40   100    30    40    10
"""

FILE = "Maize/BRPI0202.MZX"


@pytest.fixture
def experiment():
    return xfile.read_text(EXCERPT, FILE)


# --- identity --------------------------------------------------------------


def test_the_code_comes_from_the_file_name():
    """Over the 300 X files, four *EXP.DETAILS codes are declared by two
    files each and five files disagree with their own name, because a file
    copied to start a new experiment keeps the original's header. Keying on
    the header would merge two experiments in silence."""
    assert xfile.code_of("Maize/BRPI0202.MZX") == "BRPI0202MZ"
    assert xfile.code_of("Soybean/UFGA8401.SBX") == "UFGA8401SB"
    assert xfile.crop_of("Peanut/UFGA8401.PNX") == "PN"


def test_a_file_that_is_not_an_x_file_is_refused():
    with pytest.raises(ValueError, match="not a DSSAT X file"):
        xfile.code_of("Weather/BRPI0201.WTH")


def test_the_declared_code_and_title_are_kept(experiment):
    assert experiment.declared_code == "BRPI0202MZ"
    assert experiment.title == "MAIZE IRRIGATED AND RAINFALL"
    assert not experiment.declared_code_disagrees


def test_a_lying_header_is_reported_and_not_obeyed():
    """Alfalfa/AGZG1502.ALX declares AGZG1501AL, which is its neighbour."""
    experiment = xfile.read_text(
        EXCERPT.replace("BRPI0202MZ", "BRPI0201MZ", 1), FILE
    )

    assert experiment.code == "BRPI0202MZ"
    assert experiment.declared_code == "BRPI0201MZ"
    assert experiment.declared_code_disagrees


# --- the sections ----------------------------------------------------------


def test_every_section_of_the_excerpt_lands_somewhere(experiment):
    assert len(experiment.treatments) == 2
    assert sorted(experiment.cultivars) == [1]
    assert sorted(experiment.fields_) == [1, 2]
    assert sorted(experiment.initial_conditions) == [1, 2]
    assert sorted(experiment.planting) == [1]
    assert sorted(experiment.irrigation) == [1]
    assert sorted(experiment.simulation_controls) == [1]
    assert experiment.general is not None


def test_a_treatment_points_at_its_levels(experiment):
    rainfed, irrigated = experiment.treatments

    assert rainfed.name == "AG9010 - Rainfed"
    assert irrigated.name == "AG9010 - IRRIGATED"
    assert rainfed.points_at("FL") == 1
    assert irrigated.points_at("FL") == 2
    assert not rainfed.uses("MI")
    assert irrigated.points_at("MI") == 1


def test_the_pointers_resolve_to_the_right_level(experiment):
    irrigated = experiment.treatments[1]

    assert experiment.level_for(irrigated, "FL").get("ID_SOIL") == "BRPI020002"
    assert experiment.level_for(irrigated, "IC").get("ICRES") == "5800"
    assert experiment.level_for(experiment.treatments[0], "IC").get("ICRES") \
        == "5100"
    assert experiment.level_for(irrigated, "MR") is None


def test_a_left_aligned_field_wider_than_its_header_is_read_whole(experiment):
    """ID_SOIL is seven characters of header over ten of value, and FLNAME
    begins after it. Reading each column independently gave BRPI020 and
    then '002 IRRIGATED EXPERIMENT'."""
    field = experiment.fields_[2]

    assert field.get("ID_SOIL") == "BRPI020002"
    assert field.get("WSTA") == "BRPI0201"
    assert field.get("FLNAME") == "IRRIGATED EXPERIMENT"


def test_the_second_ruler_of_fields_joins_the_same_level(experiment):
    """*FIELDS has one ruler for the soil and station and another for the
    coordinates of the same L."""
    assert experiment.fields_[1].get("XCRD") == "0"
    assert experiment.fields_[1].get("ID_FIELD") == "BRPI0001"


def test_initial_conditions_keep_their_layers_with_their_level(experiment):
    """The ruler pair repeats per level -- profile 1, its layers, profile
    2, its layers -- so deciding head from tail by position put level 2's
    profile among level 1's layers and lost the level."""
    first = experiment.initial_conditions[1]
    second = experiment.initial_conditions[2]

    assert [row.get("ICBL") for row in first.rows] == ["20", "120"]
    assert [row.get("SH2O") for row in first.rows] == [".25", ".26"]
    assert [row.get("SH2O") for row in second.rows] == [".26", ".25"]


def test_an_irrigation_keeps_its_applications(experiment):
    level = experiment.irrigation[1]

    assert level.get("EFIR") == ".9"
    assert [row.get("IDATE") for row in level.rows] == ["02073", "02080"]
    assert [row.get("IRVAL") for row in level.rows] == ["13", "10"]


def test_the_six_simulation_control_blocks_are_one_level(experiment):
    """DSSAT numbers them together -- SM in the treatment vector -- and
    each block's ruler names the block in its second column, which is
    structure and not a value."""
    controls = experiment.simulation_controls[1]

    assert controls.get("NYERS") == "1"
    assert controls.get("WATER") == "Y"
    assert controls.get("HARVS") == "M"
    assert controls.get("PFRST") == "02072"     # automatic management
    assert "GENERAL" not in controls.fields
    assert "OPTIONS" not in controls.fields


def test_general_keeps_its_free_text_blocks(experiment):
    assert experiment.general.get("PEOPLE").startswith("Cecilia M. Tojo Soler")
    assert experiment.general.get("SITE") == "Piracicaba, SP. Brazil"
    assert "Publications" in experiment.general.get("NOTES")
    # Every PAREA value is -99 in this experiment, which is absent.
    assert experiment.general.get("PAREA") is None


def test_the_level_number_is_not_also_a_value(experiment):
    """`@P` numbers the planting levels and that number is Level.number.
    Holding it twice would let the two disagree."""
    planting = experiment.planting[1]

    assert planting.number == 1
    assert "P" not in planting.fields


# --- the registry ----------------------------------------------------------


def test_a_section_has_at_most_one_parser():
    with pytest.raises(ValueError, match="already has a parser"):
        section_parsers.register("*TREATMENTS")(lambda section, file: {})


def test_a_section_with_no_parser_falls_back_to_numbered_levels():
    assert section_parsers.parser_for("*PLANTING DETAILS") is \
        section_parsers.parse_levels


def test_every_level_class_is_reachable_from_a_section_name():
    """The registry derives its classes from the IR, so the two cannot
    disagree about what a section is called -- for the X file. A `.SOL`
    profile and a `.WTH` have layouts of their own and their own
    readers."""
    declared = {
        klass.SECTION for klass in vars(ex).values()
        if isinstance(klass, type) and issubclass(klass, ex.Level)
        and klass is not ex.Level and klass.SECTION
        and klass.SECTION not in section_parsers.NOT_X_FILE
    }

    assert set(section_parsers.LEVEL_CLASSES) == declared
    assert len(declared) == 15


def test_an_undeclared_column_refuses_the_file():
    """A column nobody declared cannot be reported in any of the four
    coverage states, so reading it would be a silent drop."""
    broken = EXCERPT.replace("  PLPH  SPRL", "  PLPH  ZZZZ")

    with pytest.raises(KeyError, match="ZZZZ"):
        xfile.read_text(broken, FILE)


# --- the whole corpus ------------------------------------------------------


CORPUS = Path("/home/midingoyi/projects/dssat-csm-data")


@pytest.mark.skipif(
    not CORPUS.is_dir(), reason="dssat-csm-data is not on this machine"
)
def test_every_x_file_of_the_corpus_reads():
    """300 files, 1818 treatments, and a refusal is a failure here.

    Anything this cannot read is a column nobody declared or a shape
    nobody handled, and both are the kind of silence the coverage rule
    exists to prevent -- so the reader is held to the whole corpus rather
    than to the one experiment we happen to be working on.
    """
    failures = []
    treatments = 0
    read = 0
    disagree = 0
    for path in sorted(CORPUS.glob("*/*")):
        if not re.fullmatch(r"\.\w\wX", path.suffix, re.I):
            continue
        try:
            experiment = xfile.read_x_file(path)
        except Exception as exc:
            failures.append(f"{path.name}: {type(exc).__name__}: {exc}")
            continue
        read += 1
        treatments += len(experiment.treatments)
        disagree += experiment.declared_code_disagrees

    assert failures == [], failures[:5]
    assert read == 300
    # Treatment *rows*, not treatments: a sequence experiment repeats its
    # treatment number for every component of the rotation and numbers
    # them in R, so 1866 rows make 1755 treatments. It was 1818 rows while
    # a rotation component past 9 overflowed its field and read as a
    # treatment of its own -- `N = 110` for `N = 1, R = 10`.
    assert treatments == 1866
    assert disagree == 5, "five files declare a code that is not their own"
