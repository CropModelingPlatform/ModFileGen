"""What an imported STICS workspace needs before `agriscale run` can run it.

Every case here was found by putting an imported database through STICS v11
and reading what broke, not by reading the code. They are kept together
because they are one family: a value the writer reads from somewhere the
import was not writing, or writes in a form the engine cannot use.

The writers are exercised directly, with the smallest row that reproduces
each one, so these stay fast and do not need an engine.
"""
import sqlite3

import pytest

from modfilegen.Converter.SticsV11Converter.sticsficiniconverter import (
    _density,
    _with_overrides,
)
from modfilegen.Converter.SticsV11Converter.sticsfictec1converter import (
    NO_SOWING,
    _dating_origin,
    _residue_amount,
    _sows,
)
from modfilegen.Converter.SticsV11Converter.sticsparamsolconverter import (
    _carbon_nitrogen,
)


# --- the soil's carbon-to-nitrogen ratio -----------------------------------

def test_a_measured_ratio_is_the_quotient_the_import_stored():
    """Carbon is not stored as such: it is the ratio times the nitrogen."""
    assert _carbon_nitrogen(
        {"OrganicC": 1.3, "OrganicNStock": 0.1}, {"csurnsol": 8.67}
    ) == pytest.approx(13.0)


def test_an_unmeasured_ratio_falls_back_on_the_dictionary():
    """36 of the 38 soils of JavaSTICS' ``example`` carry ``CsurNsol``
    ``0.0000``, which is a ratio nobody entered, so the import writes no
    carbon rather than a carbon of zero. Dividing by that raised a
    ``TypeError`` and took the whole run with it.
    """
    assert _carbon_nitrogen(
        {"OrganicC": None, "OrganicNStock": 0.1}, {"csurnsol": 8.67}
    ) == pytest.approx(8.67)


def test_a_nitrogen_stock_of_zero_does_not_divide_by_it():
    assert _carbon_nitrogen(
        {"OrganicC": 1.3, "OrganicNStock": 0}, {"csurnsol": 8.67}
    ) == pytest.approx(8.67)


# --- a residue application's four quantities out of three columns ----------

class _Definitions:
    """The dictionary rows ``FormatSticsRawData`` reads, as a stub."""

    def __init__(self, **values):
        self.values = values


class _Converter:
    def FormatSticsRawData(self, definitions, champ, precision=1):
        return str(definitions.values[champ])


def test_the_carbon_content_is_a_percentage_and_the_nitrogen_a_fraction():
    """The convention the DSSAT import documents, and the fixture carries.

    The hundred between them was missing, so 1.1% nitrogen at a C:N of 30
    wrote a carbon content of 0.33 where STICS wants 33.
    """
    fields = _residue_amount(
        {"Qmanure": 1500.0, "CNferti": 30.0, "NFerti": 0.011},
        _Definitions(qres=2.33, Crespc=42.0, CsurNres=80.0, Nminres=0.0,
                     eaures=0.0),
        _Converter(),
    ).split()

    assert fields[0] == "1.5", "qres is t/ha where Qmanure is kg/ha"
    assert float(fields[1]) == pytest.approx(33.0)
    assert float(fields[2]) == pytest.approx(30.0)


def test_the_mineral_share_is_not_the_nitrogen_content():
    """``Nminres`` was written out of ``NFerti`` as well, which reported a
    residue as already mineralised. It has no column and stays a dictionary
    parameter."""
    fields = _residue_amount(
        {"Qmanure": 1500.0, "CNferti": 53.0, "NFerti": 0.007547169811320755},
        _Definitions(qres=2.33, Crespc=42.0, CsurNres=80.0, Nminres=0.0,
                     eaures=0.0),
        _Converter(),
    ).split()

    assert float(fields[1]) == pytest.approx(40.0, abs=1e-9)
    assert fields[3] == "0.0", "Nminres comes from the dictionary"


def test_a_column_the_workspace_never_filled_takes_the_dictionary_value():
    """A residue stated without its carbon content is a thinner record, not
    a broken one, and refusing would cost the whole run."""
    fields = _residue_amount(
        {"Qmanure": None, "CNferti": 53.0, "NFerti": None},
        _Definitions(qres=2.33, Crespc=42.0, CsurNres=80.0, Nminres=0.0,
                     eaures=0.0),
        _Converter(),
    ).split()

    assert fields[0] == "2.33"
    assert fields[1] == "42.0"
    assert fields[2] == "53.0", "the column that is there is still used"


# --- what an operation is dated from --------------------------------------

def test_a_management_that_sows_keeps_its_sowing_as_the_origin():
    import pandas as pd

    frame = _dating_origin(pd.DataFrame(
        [{"sowingdate": 177, "StartDay": 135}]))

    assert frame.iloc[0]["sowingdate"] == 177


def test_a_management_that_sows_nothing_counts_from_the_windows_first_day():
    """11 of the 49 managements of the example sow nothing: the bare-soil
    USM and ten Miscanthus years. Their operations were dated from null and
    the first tillage raised a ``TypeError``.

    The origin is the import's own: ``reference = sowing if sowing is not
    None else usm.start_day``.
    """
    import pandas as pd

    frame = _dating_origin(pd.DataFrame(
        [{"sowingdate": None, "StartDay": 135}]))

    assert frame.iloc[0]["sowingdate"] == 135


def test_whether_a_management_sows_is_asked_before_the_origin_stands_in():
    assert _sows({"sowingdate": 177}) is True
    assert _sows({"sowingdate": None}) is False
    assert NO_SOWING == 999, "STICS' own word for a management that sows nothing"


# --- the initial conditions, which were reading the dictionary alone -------

class _Resolver:
    """``ParameterResolver``, narrowed to what the ficini writer asks it."""

    def __init__(self, overrides):
        self.overrides = {key.casefold(): value
                          for key, value in overrides.items()}

    def resolve_initial_conditions(self, model, table, ini_id):
        return self.overrides

    def has_initial_conditions_override(self, model, table, parameter, ini_id):
        return parameter.casefold() in self.overrides


def test_without_a_resolver_the_dictionary_stands():
    defaults = {"stade0": "lev", "lai0": "0.0"}

    assert _with_overrides(defaults, None, "whatever") == defaults


def test_an_override_replaces_the_dictionary_value():
    """The whole ``ficini`` override path was inert: the import wrote 270
    rows for the example and this writer read the dictionary alone.

    It showed as a refusal from the engine rather than a wrong number --
    ``banana`` declares ``stade0`` ``snu`` and got ``lev``, and STICS stops
    on a crop that is planted at a stage saying bare soil.
    """
    resolved = _with_overrides(
        {"stade0": "lev", "lai0": "0.0"}, _Resolver({"stade0": "snu"}),
        "banana_IC")

    assert resolved["stade0"] == "snu"
    assert resolved["lai0"] == "0.0", "what is not overridden is untouched"


def test_the_lookup_crosses_from_the_champs_spelling_to_the_resolvers():
    """The resolver normalises its keys and the writer indexes by the
    Champ's own spelling."""
    resolved = _with_overrides(
        {"QNplante0": "0.0"}, _Resolver({"QNplante0": "12.5"}), "x_IC")

    assert resolved["QNplante0"] == "12.5"


# --- the root density, which one decimal rounded away ---------------------

def test_a_root_density_keeps_its_precision():
    """The vine's first horizon is 0.0044 roots per cm3. ``.1f`` made that
    ``0.0`` and STICS stopped the run with "the perennial plant must have
    roots" -- the override the import wrote was applied and then rounded
    away."""
    assert _density("0.0044").split()[0] == "0.0044"


def test_a_density_line_is_one_horizon_and_four_zeroes():
    """The v11 writer carries one horizon and not a profile; the import
    reports the rest as kept in part."""
    assert _density(30.0) == "30 0.0 0.0 0.0 0.0"
    assert _density(0) == "0 0.0 0.0 0.0 0.0"
