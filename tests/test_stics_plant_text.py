"""``*_plt.xml`` written out as the plant file the engine reads.

The leg of the round trip that did not exist. ``ListCultOption.FicPlt``
named the XML and ``sticsficplt1converter`` copies that file verbatim into
``ficplt1.txt``, so every run died on its first USM.

The reference is not a hand-written expectation: it is the ``ficplt1.txt``
JavaSTICS itself generated from the same XML, when one is on the machine.
"""
from pathlib import Path

import pytest

from modfilegen.Importer.SticsImporter.plant_text import (
    HEIGHT_FORMALISM,
    missing_v11_parameters,
    plant_text,
    refusal,
    text_file_name,
    write_plant_text,
)

#: A migrated v11 workspace, carrying both the plant XML and the text form
#: JavaSTICS produced from it.
MIGRATED = Path("/mnt/d/atelier/AntoineDataV11")
needs_migrated = pytest.mark.skipif(
    not (MIGRATED / "ficplt1.txt").is_file(),
    reason="no migrated v11 workspace with a generated ficplt1.txt here",
)


def _pairs(text):
    lines = [line.strip() for line in text.replace("\r", "").split("\n")]
    lines = [line for line in lines if line]
    return lines


V11 = """<?xml version='1.0' encoding='utf-8'?>
<fichierplt version="11.0">
  <formalisme nom="species">
    <param nom="codeplante">mai</param>
    <option choix="2" nom="temperature" nomParam="codetemp">
      <choix code="1" nom="air"/>
      <choix code="2" nom="crop">
        <param nom="coeflevamf">1.0</param>
      </choix>
    </option>
  </formalisme>
  <formalisme nom="Plant height computation">
    <param nom="stage_const_height">no</param>
    <param nom="elongation">1.0</param>
    <param nom="nw_height">0.0</param>
    <option choix="1" nom="shape" nomParam="code_shape">
      <choix code="1" nom="LAI"/>
      <choix code="2" nom="Development">
        <param nom="haut_dev_x0">-999</param>
        <param nom="haut_dev_k">-999</param>
      </choix>
    </option>
  </formalisme>
  <tv nb_varietes="2" nom="genotypes">
    <variete nom="early">
      <formalismev nom="development">
        <param nom="stlevamf">73</param>
      </formalismev>
    </variete>
    <variete nom="late">
      <formalismev nom="development">
        <param nom="stlevamf">120</param>
      </formalismev>
    </variete>
  </tv>
</fichierplt>
"""


def _v11(tmp_path, text=V11, name="maize_plt.xml"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_the_text_name_is_the_xml_name_with_a_txt_suffix():
    assert text_file_name("sorghum_plt.xml") == "sorghum_plt.txt"
    assert text_file_name("plant/cowpea_plt.xml") == "cowpea_plt.txt"
    assert text_file_name(None) is None


def test_the_species_comes_first_and_then_one_block_per_variety(tmp_path):
    """The shape of the text form: name, value, name, value, throughout."""
    lines = _pairs(plant_text(_v11(tmp_path)))

    assert len(lines) % 2 == 0
    names, values = lines[0::2], lines[1::2]
    assert names[0] == "codeplante" and values[0] == "mai"
    assert names.count("codevar") == 2
    first = names.index("codevar")
    assert values[first] == "early"
    assert values[names.index("codevar", first + 1)] == "late"
    # A variety's own parameters follow its codevar, not the species'.
    assert names[first + 1] == "stlevamf" and values[first + 1] == "73"


def test_an_option_writes_its_choice_and_every_branchs_parameters(tmp_path):
    """The branches not taken are in the file too, at their -999.

    A plant file is a fixed layout and the option says which values the
    model reads. Writing only the live branch would shorten the file and
    shift everything after it, which is how a plant file silently becomes
    another plant.
    """
    lines = _pairs(plant_text(_v11(tmp_path)))
    names, values = lines[0::2], lines[1::2]

    assert values[names.index("codetemp")] == "2"
    assert values[names.index("code_shape")] == "1"
    # code_shape is 1; these live under choice 2 and are present anyway.
    assert values[names.index("haut_dev_x0")] == "-999"
    assert values[names.index("haut_dev_k")] == "-999"


def test_a_v10_plant_file_is_refused_by_name(tmp_path):
    """Six parameters short, and no dictionary table has them.

    A plant file is deliberately external to the ModelsDictionary, so there
    is nowhere to get the height formalism from: the file is refused and the
    message says which command supplies it, rather than being written short.
    """
    without = V11
    for name in ("haut_dev_x0", "haut_dev_k"):
        without = without.replace(f'<param nom="{name}">-999</param>', "")

    with pytest.raises(ValueError) as refusal:
        plant_text(_v11(tmp_path, without))

    assert "haut_dev_x0" in str(refusal.value)
    assert "stics-migrate" in str(refusal.value)


def test_a_plant_file_with_no_variety_is_refused(tmp_path):
    """``fictec`` picks a variety by position, so none means nothing to pick."""
    with pytest.raises(ValueError, match="no <variete>"):
        plant_text(_v11(tmp_path, V11.replace("<variete", "<other").replace(
            "</variete>", "</other>")))


def test_something_that_is_not_a_plant_file_is_refused(tmp_path):
    path = tmp_path / "soil_plt.xml"
    path.write_text("<sols><sol nom='a'/></sols>", encoding="utf-8")

    with pytest.raises(ValueError, match="not a plant file"):
        plant_text(path)


def test_the_height_formalism_is_what_tells_a_v11_file():
    """Named, not guessed: these are the six a v10 file lacks."""
    assert HEIGHT_FORMALISM == (
        "stage_const_height", "elongation", "nw_height", "code_shape",
        "haut_dev_x0", "haut_dev_k",
    )


def test_writing_puts_the_text_form_under_its_txt_name(tmp_path):
    destination = tmp_path / "cultivars"

    written = write_plant_text(_v11(tmp_path), destination)

    assert written == destination / "maize_plt.txt"
    assert _pairs(written.read_text(encoding="utf-8"))[0] == "codeplante"


@needs_migrated
@pytest.mark.parametrize("crop, reference", [
    ("sorghum", "ficplt1.txt"),
    ("cowpea", "ficplt2.txt"),
])
def test_it_reproduces_what_javastics_generates(crop, reference):
    """The one test that settles the format: JavaSTICS' own output.

    Document order is the order, and this is the proof -- 716 lines for
    sorghum and 822 for cowpea, species and every variety, the same names
    with the same values in the same sequence.
    """
    generated = plant_text(MIGRATED / "plant" / f"{crop}_plt.xml")
    javastics = (MIGRATED / reference).read_text(encoding="latin-1")

    assert _pairs(generated) == _pairs(javastics)


# --- what a plant file lacks, asked without writing it --------------------

def test_a_v11_file_lacks_nothing(tmp_path):
    assert missing_v11_parameters(_v11(tmp_path)) == ()


def test_a_v10_file_names_every_parameter_it_lacks(tmp_path):
    """Asked separately from the writing so the import can say up front
    that ``--cultivars`` will be refused. Finding it out on a second run is
    what happened: importing without the option printed a note saying the
    text files had not been written, and adding the option then refused the
    whole workspace."""
    start = V11.index('  <formalisme nom="Plant height computation">')
    end = V11.index('  <tv ')
    without = V11[:start] + V11[end:]

    assert missing_v11_parameters(
        _v11(tmp_path, without)) == HEIGHT_FORMALISM


def test_something_unreadable_lacks_nothing_rather_than_raising(tmp_path):
    """This is a question about the height formalism, not a validity check:
    ``plant_text`` is where a file that is not a plant file is refused."""
    broken = tmp_path / "broken_plt.xml"
    broken.write_text("<fichierplt", encoding="utf-8")
    other = tmp_path / "sols.xml"
    other.write_text("<sols/>", encoding="utf-8")

    assert missing_v11_parameters(broken) == ()
    assert missing_v11_parameters(other) == ()
    assert missing_v11_parameters(tmp_path / "absent_plt.xml") == ()


def test_the_refusal_says_which_command_supplies_what_is_missing(tmp_path):
    message = refusal("cowpea_plt.xml", ("haut_dev_x0", "haut_dev_k"))

    assert "haut_dev_x0, haut_dev_k" in message
    assert "stics-migrate" in message
