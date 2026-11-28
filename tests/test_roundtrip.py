"""The comparison the import exists for.

Stage 5 of `docs/dssat_import_architecture.md` section 2. An experiment is
run as DSSAT received it, imported, exported and run again, and **the two
runs' output variables are compared** -- never their input files, which
will not be byte-identical and do not need to be.

The tolerance is `abs(a - b) <= 1e-4 * max(1.0, abs(a), abs(b))`: relative
at 1e-4 with an absolute floor, so a value near zero is compared on its own
scale. Dates and counts are compared exactly, because a harvest on day 619
against 620 is a different simulation and not a rounding step.
"""

import pytest

from modfilegen.Importer import roundtrip as rt

# Two runs of Summary.OUT, abridged from a real pair: the left is
# BRPI0202 as DSSAT received it, the right the same experiment imported,
# exported and run again.
HEADER = (
    "@   RUNNO   TRNO R# O# P# CR MODEL...    PDAT   ADAT   MDAT   HWAM"
    "   CWAM"
)
ORIGINAL = (
    "        1      1  1  0  0 MZ MZCER048 2002072 2002125 2002190   4329"
    "  10788"
)


def summary(text):
    from modfilegen.Importer.DssatImporter import fixed_format as ff
    ruler = ff.Ruler.from_header(HEADER)
    record = ruler.read(text, "Summary.OUT", 1, "*SUMMARY")
    return {name: record.text_of(name).value for name in ruler.names}


# --- the tolerance ---------------------------------------------------------


def test_the_same_value_agrees_whatever_its_spelling():
    assert rt.agree("4329", "4329.0", "HWAM") is None
    assert rt.agree("0.269", "0.2690", "HWAM") is None


def test_a_relative_difference_above_1e_4_does_not():
    assert rt.agree("4329", "4349", "HWAM")
    assert rt.agree("1.0000", "1.00005", "HWAM") is None      # within 1e-4
    assert rt.agree("1.0000", "1.0002", "HWAM")               # beyond it


def test_a_value_near_zero_is_compared_on_its_own_scale():
    """Relative alone has no meaning at zero: a yield of 0.0 against 1e-12
    must pass, and 0.019 against 0.021 must fail."""
    assert rt.agree("0.0", "0.000000000001", "HWAM") is None
    assert rt.agree("0.019", "0.021", "HWAM")


def test_a_date_is_compared_exactly():
    """A harvest on day 619 against 620 is a different simulation. This is
    the difference the IHARI = M work turned on."""
    assert rt.agree("2002190", "2002190", "MDAT") is None
    assert rt.agree("2002190", "2002191", "MDAT") == \
        "differs, and is compared exactly"
    # The same numbers under a tolerated variable would pass.
    assert rt.agree("2002190", "2002191", "SOMETHING") is None


def test_text_is_compared_exactly():
    assert rt.agree("MZCER048", "MZCER048", "MODEL") is None
    assert rt.agree("MZCER048", "MZGRO048", "MODEL") == "text differs"


def test_a_variable_on_one_side_only_is_a_difference():
    """A missing season is the failure mode the round trip exists to
    catch; swallowing it as "no value to compare" would be the one bug
    that hides all the others."""
    assert rt.agree(None, "4329", "HWAM") == "present on one side only"
    assert rt.agree("4329", None, "HWAM") == "present on one side only"
    assert rt.agree(None, None, "HWAM") is None


# --- comparing two runs ----------------------------------------------------


def test_two_identical_runs_agree():
    run = summary(ORIGINAL)

    assert rt.compare([run], [dict(run)]) == []
    assert "faithful" in rt.verdict([])


def test_a_different_number_of_runs_stops_the_comparison():
    """Pairing runs that are not each other's counterpart would turn one
    missing season into a difference in every variable."""
    run = summary(ORIGINAL)

    differences = rt.compare([run, dict(run)], [run])

    assert len(differences) == 1
    assert differences[0].variable == "number of runs"
    assert "no tolerance covers" in differences[0].reason


def test_runs_are_paired_by_treatment_and_not_by_order():
    first = summary(ORIGINAL)
    second = dict(first, TRNO="2", HWAM="4358")

    # The regenerated side comes back in the other order.
    assert rt.compare([first, second], [second, first]) == []


def test_an_identifier_is_not_compared_as_a_result():
    """EXNAME, TNAM and the rest differ by construction -- the regenerated
    X file is one treatment per file -- and that is not a difference in
    what the simulation produced. The plant model is *not* in that list:
    growing the crop with another model is a real defect.
    """
    run = summary(ORIGINAL)

    assert rt.compare([run], [dict(run, CR="SB")]) == []
    difference, = rt.compare([run], [dict(run, MODEL="MZGRO048")])
    assert difference.variable == "MODEL"


def test_a_difference_says_which_run_and_which_variable():
    first = summary(ORIGINAL)
    moved = dict(first, HWAM="4349")

    difference, = rt.compare([first], [moved])

    assert difference.run == "run 1"
    assert difference.variable == "HWAM"
    assert difference.original == "4329"
    assert difference.regenerated == "4349"
    assert "run 1 HWAM" in str(difference)


# --- reading a Summary.OUT -------------------------------------------------


def test_a_summary_is_read_with_the_same_ruler_as_the_inputs(tmp_path):
    """Both sides must be read by the same reader, or the comparison
    compares two parsers. Summary.OUT is the same fixed-width format with
    an @ header, so the import's own reader does it."""
    path = tmp_path / "Summary.OUT"
    path.write_text(
        "*SUMMARY : BRPI0202MZ\n\n" + HEADER + "\n" + ORIGINAL + "\n",
        encoding="utf-8",
    )

    runs = rt.read_summary(path)

    assert len(runs) == 1
    assert runs[0]["TRNO"] == "1"
    assert runs[0]["HWAM"] == "4329"
    assert runs[0]["MDAT"] == "2002190"


def test_a_summary_with_no_runs_reads_as_none(tmp_path):
    path = tmp_path / "Summary.OUT"
    path.write_text("*SUMMARY : nothing ran\n", encoding="utf-8")

    assert rt.read_summary(path) == ()


# --- preparing the original run -------------------------------------------


def test_the_batch_file_has_the_layout_dssat_reads(tmp_path):
    """Getting it wrong is not a parse error: DSSAT reads the treatment
    number as 0, looks for a treatment 0 and stops with "Unknown ERROR
    5010", which says nothing about the batch file. That cost an hour."""
    path = rt.write_batch(tmp_path, "BRPI0202.MZX", [1, 5])

    lines = path.read_text().splitlines()
    assert lines[1] == "$BATCH(EXPERIMENT)"
    assert lines[2].startswith("@FILEX")
    assert lines[2].rstrip().endswith("TRTNO     RP     SQ     OP     CO")
    # The file name is left-aligned in 92 characters and the treatment
    # right-aligned in the 7 that follow, as the X-file writer does it.
    assert lines[3][:92].strip() == "BRPI0202.MZX"
    assert lines[3][92:99].strip() == "1"
    assert lines[4][92:99].strip() == "5"


def test_everything_the_run_needs_is_copied_in(tmp_path):
    """DSSAT resolves the soil and the weather from its working directory,
    so a run that referenced the corpus in place would depend on a path
    and on DSSAT's own configuration file."""
    corpus = tmp_path / "corpus"
    (corpus / "Maize").mkdir(parents=True)
    (corpus / "Soil").mkdir()
    (corpus / "Weather").mkdir()
    (corpus / "cultivars").mkdir()
    (corpus / "Maize" / "BRPI0202.MZX").write_text("*EXP.DETAILS: x\n")
    (corpus / "Soil" / "BR.SOL").write_text("*SOILS\n")
    (corpus / "Weather" / "BRPI0201.WTH").write_text("*WEATHER\n")
    (corpus / "Weather" / "OTHR0201.WTH").write_text("*WEATHER\n")
    (corpus / "cultivars" / "MZCER048.CUL").write_text("*CULTIVARS\n")
    (corpus / "cultivars" / "notes.txt").write_text("not a genotype file\n")

    into = rt.prepare_original(
        corpus / "Maize" / "BRPI0202.MZX", corpus / "Soil",
        corpus / "Weather", corpus / "cultivars", tmp_path / "run",
        soil_codes=["BRPI020001"], stations=["BRPI0201"],
    )

    copied = {path.name for path in into.iterdir()}
    assert copied == {
        "BRPI0202.MZX", "BR.SOL", "BRPI0201.WTH", "MZCER048.CUL",
    }


def test_only_the_experiment_s_own_crops_are_copied(tmp_path):
    """Copying the whole genotype folder worked and was misleading: a
    maize experiment came with cassava, millet, peanut and sorghum beside
    it, and a reader naturally asked which of them it grew."""
    corpus = tmp_path / "corpus"
    (corpus / "Maize").mkdir(parents=True)
    (corpus / "Soil").mkdir()
    (corpus / "Weather").mkdir()
    (corpus / "cultivars").mkdir()
    (corpus / "Maize" / "BRPI0202.MZX").write_text("*EXP.DETAILS: x\n")
    for name in ("MZCER048.CUL", "MZCER048.SPE", "PNGRO048.CUL",
                 "CSCAS048.CUL", "SGCER048.SPE"):
        (corpus / "cultivars" / name).write_text("*CULTIVARS\n")

    into = rt.prepare_original(
        corpus / "Maize" / "BRPI0202.MZX", corpus / "Soil",
        corpus / "Weather", corpus / "cultivars", tmp_path / "maize",
        crops=["MZ"],
    )
    everything = rt.prepare_original(
        corpus / "Maize" / "BRPI0202.MZX", corpus / "Soil",
        corpus / "Weather", corpus / "cultivars", tmp_path / "all",
    )

    assert {path.name for path in into.iterdir()} == {
        "BRPI0202.MZX", "MZCER048.CUL", "MZCER048.SPE",
    }
    # No crop named: keep them all, which is the safe answer when the
    # naming is not DSSAT's.
    assert len(list(everything.iterdir())) == 6
