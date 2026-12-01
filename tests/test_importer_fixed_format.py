"""Reading a DSSAT file by its own ruler.

Stream A of `docs/dssat_import_architecture.md` section 9: the module every
parser depends on. Its one idea is that the `@` line *is* the column
layout -- it names each column and, by where the name ends, says where the
column's field ends, because DSSAT right-aligns the header over the same
fields it right-aligns the numbers in.

Reading the ruler rather than writing offsets down is not fastidiousness.
A hard-coded offset is how a file with a shifted column becomes a silently
wrong number, and the corpus is not uniform: of its 1049 weather files,
some carry four daily columns and some ten.

The excerpts here are quoted from real files of `dssat-csm-data`, never
copied into the repository.
"""

import re
from pathlib import Path

import pytest

from modfilegen.Importer.DssatImporter import experiment as ex
from modfilegen.Importer.DssatImporter import fixed_format as ff

# Maize/BRPI0202.MZX, *PLANTING DETAILS, lines 78-79.
PLANTING_RULER = (
    "@P PDATE EDATE  PPOP  PPOE  PLME  PLDS  PLRS  PLRD  PLDP  PLWT  PAGE"
    "  PENV  PLPH  SPRL                        PLNAME"
)
PLANTING_ROW = (
    " 1 02072 02078     7     5     S     R    80    45     5   -99   -99"
    "   -99   -99     0                        -99"
)

# Maize/BRPI0202.MZX, *TREATMENTS, lines 31 and 36. The dots are padding.
TREATMENT_RULER = (
    "@N R O C TNAME.................... CU FL SA IC MP MI MF MR MC MT ME"
    " MH SM"
)
TREATMENT_ROW = (
    " 5 1 0 0 AG9010 - IRRIGATED         1  2  0  2  1  1  2  0  0  0  0"
    "  0  1"
)

# Weather/BRPI0201.WTH, lines 3-4: a ruler whose first token is a bare '@'
# over a column that is not numbered.
STATION_RULER = "@ INSI      LAT     LONG  ELEV   TAV   AMP REFHT WNDHT"
STATION_ROW = "  BRPI  -22.430  -47.250   580  21.6   7.2 -99.0   2.0"

FILE = "Maize/BRPI0202.MZX"


def read(ruler_text, row_text, section="*PLANTING DETAILS", number=79):
    ruler = ff.Ruler.from_header(ruler_text)
    return ruler, ruler.read(row_text, FILE, number, section)


# --- the ruler -------------------------------------------------------------


def test_a_ruler_names_every_column_in_order():
    ruler = ff.Ruler.from_header(PLANTING_RULER)

    assert ruler.names == (
        "P", "PDATE", "EDATE", "PPOP", "PPOE", "PLME", "PLDS", "PLRS",
        "PLRD", "PLDP", "PLWT", "PAGE", "PENV", "PLPH", "SPRL", "PLNAME",
    )


def test_the_padding_dots_are_not_part_of_a_name():
    """`TNAME....................` is TNAME, padded to its field width --
    which is DSSAT saying the width out loud."""
    ruler = ff.Ruler.from_header(TREATMENT_RULER)

    assert "TNAME" in ruler.names
    assert not any("." in name for name in ruler.names)


def test_a_bare_at_sign_names_no_column():
    """The station line of a .WTH, and the PAREA line of *GENERAL, start
    with '@' alone: there is no level number to read."""
    ruler = ff.Ruler.from_header(STATION_RULER)

    assert ruler.names[0] == "INSI"


def test_the_last_column_runs_to_the_end_of_the_line():
    """A name column is left-aligned and routinely longer than the header
    that introduces it, so its field cannot stop where the header does."""
    ruler = ff.Ruler.from_header(PLANTING_RULER)
    long_name = PLANTING_ROW[:-3] + "Sowing date of the second season"

    assert ruler.column("PLNAME").end is None
    assert ruler.raw(long_name)["PLNAME"].strip() == (
        "Sowing date of the second season"
    )


def test_a_line_that_is_not_a_ruler_is_refused():
    with pytest.raises(ValueError, match="starts with '@'"):
        ff.Ruler.from_header(PLANTING_ROW)


def test_an_unknown_column_is_refused_by_name():
    ruler = ff.Ruler.from_header(PLANTING_RULER)

    with pytest.raises(KeyError, match="PPEO"):
        ruler.column("PPEO")


# --- reading a data line ---------------------------------------------------


def test_every_field_lands_where_the_ruler_says():
    """The whole point, on the real planting line of BRPI0202: 7 sown and
    5 up, 80 cm rows, 5 cm deep."""
    _, record = read(PLANTING_RULER, PLANTING_ROW)

    assert record.integer_of("P").value == 1
    assert record.text_of("PDATE").value == "02072"
    assert record.number_of("PPOP").value == 7.0
    assert record.number_of("PPOE").value == 5.0
    assert record.text_of("PLME").value == "S"
    assert record.number_of("PLRS").value == 80.0
    assert record.number_of("PLDP").value == 5.0


def test_a_date_keeps_the_file_spelling():
    """02072 read as a number would lose the leading zero, and yyddd is a
    field DSSAT reads by position."""
    _, record = read(PLANTING_RULER, PLANTING_ROW)

    assert record.text_of("PDATE").value == "02072"
    assert record.raw("PDATE") == " 02072"


@pytest.mark.parametrize("raw", ["", "   ", "-99", " -99.0", "-99."])
def test_minus_99_and_a_blank_both_say_nothing(raw):
    assert ff.is_absent(raw)
    assert ff.as_number(raw) is None
    assert ff.as_text(raw) is None


def test_an_absent_field_keeps_its_raw_text():
    """A caller that must tell a blank from a -99 still can."""
    _, record = read(PLANTING_RULER, PLANTING_ROW)
    value = record.number_of("PLWT")

    assert value.value is None
    assert value.raw.strip() == "-99"
    assert "PLWT" not in record.present()


def test_a_read_value_knows_where_it_came_from():
    _, record = read(PLANTING_RULER, PLANTING_ROW)

    origin = record.number_of("PPOE").origin
    assert origin.file == FILE
    assert origin.line == 79
    assert origin.section == "*PLANTING DETAILS"
    assert origin.column == "PPOE"


def test_a_treatment_row_reads_its_name_and_its_pointers():
    """The vector of pointers, from the file's own layout: treatment 5 is
    AG9010 under irrigation, so FL and IC are level 2 and MI is level 1."""
    _, record = read(TREATMENT_RULER, TREATMENT_ROW, "*TREATMENTS", 36)

    assert record.text_of("TNAME").value == "AG9010 - IRRIGATED"
    assert record.integer_of("N").value == 5
    assert record.integer_of("FL").value == 2
    assert record.integer_of("IC").value == 2
    assert record.integer_of("MI").value == 1
    assert record.integer_of("MR").value == 0


def test_a_station_line_reads_its_negative_coordinates():
    _, record = read(STATION_RULER, STATION_ROW, "@ INSI", 4)

    assert record.text_of("INSI").value == "BRPI"
    assert record.number_of("LAT").value == -22.43
    assert record.number_of("LONG").value == -47.25
    assert record.number_of("WNDHT").value == 2.0
    # REFHT is -99.0 here, which is absent and not a height.
    assert record.number_of("REFHT").value is None


# --- sections --------------------------------------------------------------


EXCERPT = """*EXP.DETAILS: BRPI0202MZ MAIZE IRRIGATED AND RAINFALL

*TREATMENTS                        -------------FACTOR LEVELS------------
@N R O C TNAME.................... CU FL SA IC MP MI MF MR MC MT ME MH SM
 1 1 0 0 AG9010 - Rainfed           1  1  0  1  1  0  1  0  0  0  0  0  1

*SOIL ANALYSIS
@A SADAT  SMHB  SMPX  SMKE  SANAME
 1 02072   -99   -99   -99  -99
@A  SABL  SADM  SAOC  SANI SAPHW SAPHB  SAPX  SAKE  SASC
 1    20   -99  1.14   -99   5.6   -99   -99   -99   -99
"""


def test_the_sections_of_a_file_come_out_named_and_numbered():
    found = list(ff.sections(EXCERPT))

    assert [section.name for section in found] == [
        "*EXP.DETAILS", "*TREATMENTS", "*SOIL ANALYSIS",
    ]
    assert found[1].number == 3


def test_what_dssat_writes_after_a_section_name_is_not_the_name():
    """`*TREATMENTS        -----FACTOR LEVELS-----` is *TREATMENTS. A
    name's own words are separated by one space, so two or more end it."""
    found = {section.name for section in ff.sections(EXCERPT)}

    assert "*TREATMENTS" in found
    assert not any("FACTOR" in name for name in found)


def test_a_section_with_two_rulers_keeps_them_apart():
    """*SOIL ANALYSIS numbers its levels on one ruler and lists its layers
    on the next; so does *FIELDS. A parser that assumed one ruler per
    section would read the layer line against the level's layout."""
    analysis = next(
        section for section in ff.sections(EXCERPT)
        if section.name == "*SOIL ANALYSIS"
    )

    blocks = analysis.blocks()

    assert len(blocks) == 2
    assert blocks[0][0].names[:2] == ("A", "SADAT")
    assert blocks[1][0].names[:3] == ("A", "SABL", "SADM")
    assert len(blocks[0][1]) == len(blocks[1][1]) == 1
    layer = blocks[1][0].read(blocks[1][1][0][1], FILE, blocks[1][1][0][0])
    assert layer.number_of("SABL").value == 20.0
    assert layer.number_of("SAOC").value == 1.14


# --- comments, which look exactly like data ------------------------------


COMMENTED = """*SOIL ANALYSIS
@A SADAT  SMHB  SMPX  SMKE  SANAME
 1 02072   -99   -99   -99  -99
@A  SABL  SADM  SAOC  SANI SAPHW SAPHB  SAPX  SAKE  SASC
 1    28   1.6     1   -99     6   -99   -99   -99   .66
! 1    28   1.6     1   -99     6   -99   -99   -99  0.65
"""


def test_a_commented_line_is_not_data():
    """`!` in the first column comments a line out, and the corpus is full
    of them: 514 lines over 82 of the 300 X files, usually a commented-out
    *alternative* to the data beside them.

    Reading one as data is worse than reading nothing, because the `!`
    shifts every field by one character, so the values come out plausible
    and wrong. That is how it was found: over the whole corpus, a span
    that should have held one number held `'1    2'` in 163 soil-analysis
    lines.
    """
    analysis = next(iter(ff.sections(COMMENTED)))
    ruler, rows = analysis.blocks()[1]

    assert len(rows) == 1
    record = ruler.read(rows[0][1], FILE, rows[0][0])
    assert record.number_of("SASC").value == 0.66   # not the commented 0.65
    assert ff.is_comment("! 1    28")
    assert not ff.is_comment(" 1    28")


def test_a_commented_section_header_does_not_open_a_section():
    excerpt = "*TREATMENTS\n@N R O C TNAME\n 1 1 0 0 x\n!*TREATMENTS\n"

    assert [s.name for s in ff.sections(excerpt)] == ["*TREATMENTS"]


def test_the_ruler_cannot_read_environment_modifications():
    """The one section whose header does not describe its own fields.

    Each factor of *ENVIRONMENT MODIFICATIONS is a one-letter method --
    A add, R replace, S subtract -- followed by its value, and the header
    names are not right-aligned over those pairs. So the generic rule
    mis-splits the line, and it reads `ERAD` as `'0 A   '`: the previous
    factor's value and the next one's letter.

    That is asserted here rather than fixed, because the section has no
    home in MasterInput at all and is parsed only so that applicability
    can refuse it by name. Anyone tempted to special-case the ruler for it
    should know it would buy nothing.
    """
    # Bahia/TXEL7901.BHX, lines 152-153.
    ruler = ff.Ruler.from_header(
        "@E ODATE EDAY  ERAD  EMAX  EMIN  ERAIN ECO2  EDEW  EWIND ENVNAME  "
    )
    record = ruler.read(
        " 1 78060 A   0 A   0 A   0 A   0 A   0 R 350 A   0 A   0 350 vpm CO2",
        "Bahia/TXEL7901.BHX", 153, "*ENVIRONMENT MODIFICATIONS",
    )

    assert record.integer_of("E").value == 1          # the level still reads
    assert record.text_of("ODATE").value == "78060"   # and so does the date
    assert record.raw("ERAD") == "0 A   "             # but not the factors
    assert record.text_of("ENVNAME").value == "350 vpm CO2"


# --- the contract with the intermediate representation --------------------


def test_every_section_name_matches_a_level_class(masterinput_copy):
    """Stream A and the IR must agree on what a section is called, or the
    coverage report keys on one spelling and the parsers on another."""
    declared = {
        klass.SECTION
        for klass in vars(ex).values()
        if isinstance(klass, type) and issubclass(klass, ex.Level)
        and klass.SECTION
    }
    read_from_the_excerpt = {
        section.name for section in ff.sections(EXCERPT)
    } - {"*EXP.DETAILS"}

    assert read_from_the_excerpt <= declared, (
        f"these sections have no Level class: "
        f"{sorted(read_from_the_excerpt - declared)}"
    )


# --- the ruler rule against the whole corpus ------------------------------


CORPUS = Path("/home/midingoyi/projects/dssat-csm-data")


@pytest.mark.skipif(
    not CORPUS.is_dir(), reason="dssat-csm-data is not on this machine"
)
def test_no_field_of_the_corpus_swallows_two_values():
    """The characterisation test of the ruler rule: 215 762 fields over the
    300 X files, and a span that held two whitespace-separated tokens
    would be a misalignment.

    Two shapes are legitimate and excluded by name: a free-text column
    (TNAME, SNAME, and the trailing name of every section) holds spaces on
    purpose, and an *ENVIRONMENT MODIFICATIONS factor is a method letter
    followed by its value inside one field.
    """
    free_text = {"TNAME", "SNAME", "SANAME", "FLNAME", "PLNAME", "IRNAME",
                 "FERNAME", "RENAME", "CHNAME", "TNAME", "ENVNAME", "HNAME",
                 "ICNAME", "CNAME", "FNAME", "SMODEL"}
    misaligned = []
    fields = 0
    for path in sorted(CORPUS.glob("*/*")):
        if not re.fullmatch(r"\.\w\wX", path.suffix, re.I):
            continue
        text = path.read_text(errors="replace")
        for section in ff.sections(text):
            if section.name == "*ENVIRONMENT MODIFICATIONS":
                continue
            for ruler, rows in section.blocks():
                last = ruler.columns[-1].name
                for number, line in rows:
                    for column in ruler.columns:
                        fields += 1
                        if column.name in free_text or column.name == last:
                            continue
                        if len(column.slice(line).split()) > 1:
                            misaligned.append(
                                f"{path.name}:{number} {section.name}"
                                f" {column.name}"
                                f" = {column.slice(line)!r}"
                            )
    assert fields > 150000, "the corpus was not actually read"
    assert misaligned == [], misaligned[:10]
