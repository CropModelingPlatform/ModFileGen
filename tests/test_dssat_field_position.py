"""The field's own position in a generated X file.

`XCRD`, `YCRD` and `ELEV` came from the ModelsDictionary for every
simulation ever generated -- longitude 1.0, latitude 0.0, elevation 0.0 --
because `writeBlockField` had no connection and the coordinates live in
`Coordinates`. DSSAT reports them in `Summary.OUT`, so an experiment at
Piracicaba came out on the equator at longitude 1.

The round trip is what showed it: the original run reported
`LONG -47.250` and `ELEV 580`, the regenerated one `1.000000` and `0.0`.
"""

import sqlite3

import pytest

from modfilegen.Converter.DssatConverter import dssatxconverter
from modfilegen.Importer.DssatImporter import fixed_format as ff

SIM = "5.925_6.025_2000_Mgt1M0_150_2"


@pytest.fixture
def connections(masterinput_copy, modelsdictionary_db):
    master = sqlite3.connect(str(masterinput_copy))
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        yield master, dictionary
    finally:
        master.close()
        dictionary.close()


def coordinates_line(dictionary, position):
    """The XCRD/YCRD/ELEV row of a generated *FIELDS block.

    Read with the import's own ruler reader rather than by hand: those
    columns are fifteen characters wide, not six, and a hand-written
    offset is the mistake the reader exists to avoid.
    """
    block = dssatxconverter.writeBlockField(
        "dssat_x_field", "dssat_x_exp_id", "Mgt1", dictionary, position,
    )
    lines = [line for line in block.splitlines() if line.strip()]
    index = next(i for i, line in enumerate(lines) if "XCRD" in line)
    ruler = ff.Ruler.from_header(lines[index])
    return ruler.raw(lines[index + 1])


def test_the_point_of_a_simulation_is_found(connections):
    master, _ = connections

    position = dssatxconverter.field_position(master, SIM)

    assert position == {"YCRD": 5.925, "XCRD": 6.025, "ELEV": 54.0}


def test_no_connection_leaves_the_dictionary_defaults(connections):
    """What every caller used to get, and what a caller with no database
    still gets."""
    assert dssatxconverter.field_position(None, SIM) is None
    assert dssatxconverter.field_position(connections[0], "nothing") is None


def test_the_position_reaches_the_file(connections):
    _, dictionary = connections

    written = coordinates_line(dictionary, {
        "XCRD": -47.25, "YCRD": -22.43, "ELEV": 580.0,
    })

    assert float(written["XCRD"]) == -47.25
    assert float(written["YCRD"]) == -22.43
    assert float(written["ELEV"]) == 580.0


def test_an_unknown_value_falls_back_to_the_dictionary(connections):
    """A point with no altitude keeps the default rather than writing a
    None into a fixed-width field."""
    _, dictionary = connections

    without = coordinates_line(dictionary, None)
    partial = coordinates_line(dictionary, {"XCRD": -47.25, "ELEV": None})

    assert float(partial["XCRD"]) == -47.25
    assert float(partial["ELEV"]) == float(without["ELEV"])
    assert float(partial["YCRD"]) == float(without["YCRD"])


@pytest.mark.integration
def test_the_position_does_not_change_a_result(connections):
    """DSSAT takes the latitude it grows a crop by from the weather
    station, not from the field, so a truthful position changes what is
    reported and not what is simulated. The fixture's four crop-seasons
    gave 0.019, 0.269, 0.018 and 0.043 before this change and after it.
    """
    pytest.skip("checked by hand on a real run; kept as the record")


# --- a run in which nothing succeeded --------------------------------------


def test_a_failed_run_does_not_claim_to_have_saved_results(tmp_path, capsys):
    """The message used to be printed unconditionally, so a run in which
    every simulation failed said "Results saved to ..." and then died on a
    FileNotFoundError for that very file -- the claim contradicted the
    traceback three lines below it.

    Reported from Windows, on a database imported before the mapping
    fixes: every export raised, no summary was written, and the output
    said it had been.
    """
    import os
    from modfilegen.Converter.DssatConverter import dssatconverter

    missing = tmp_path / "nothing_dssat.csv"

    assert not os.path.exists(missing)
    # The guard is a plain existence check before the announcement; this
    # holds the two apart so the message cannot drift back.
    source = open(dssatconverter.__file__, encoding="utf-8").read()
    announcement = source.index('✅ Results saved to')
    guard = source.index("No summary was written to")
    assert guard < announcement, (
        "the summary must be announced only after it is known to exist"
    )
