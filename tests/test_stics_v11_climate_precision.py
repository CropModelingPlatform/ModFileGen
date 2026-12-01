"""A daily weather value keeps the precision its source carries.

Every column of ``climat.txt`` is a **forcing** and not a result. STICS
reports its own outputs to one decimal, and writing its inputs that way
instead rounds the measurement away.

Measured against the ``climat.txt`` JavaSTICS generates from the same
workspace: three values were the whole of the difference between the two
files -- a CO2 of 408.72 every day, one wind of 1.88 and one minimum
temperature of 23.02 -- and they moved the sorghum's grain number from
8224.571 to 8224.660. With the precision kept, the two files agree on
every value of all 365 days and the two models agree on all 110 reported
values of the four USMs.
"""
import pytest

from modfilegen.Converter.SticsV11Converter.sticsclimatconverter import _forcing


@pytest.mark.parametrize("value, written", [
    # The three the one-decimal format was losing.
    (408.72, "408.72"),
    (1.88, "1.88"),
    (23.02, "23.02"),
    # What it was already writing correctly, and still does.
    (5.5, "5.5"),
    (-999.9, "-999.9"),
    (0.0, "0"),
    (46.0, "46"),
])
def test_a_forcing_is_written_as_its_source_gives_it(value, written):
    assert _forcing(value) == written


def test_a_missing_value_marker_survives_unchanged():
    """``-999.9`` is how a STICS climate file says "not measured", so it has
    to come out as itself and not as -1000 or -999.900."""
    assert _forcing("-999.9") == "-999.9"


def test_no_digit_is_invented():
    """Six significant figures covers this corpus without padding a value
    out: a one-decimal source stays one-decimal."""
    assert _forcing(3.0) == "3"
    assert _forcing(2.8) == "2.8"
    assert _forcing(16.2) == "16.2"


def test_a_text_value_is_read_as_a_number_first():
    """The column may arrive as text from SQLite."""
    assert _forcing("408.72") == "408.72"
    assert _forcing("0") == "0"
