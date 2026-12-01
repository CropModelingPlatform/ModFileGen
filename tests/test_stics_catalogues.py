"""Naming a STICS value against MasterInput's own reference catalogues.

Two values a workspace carries have no column: they are classified rather
than stored, and only the target database can say what the classes are.
Both were being left null, and both are read back by an inner join -- so
the export did not fall back on a default, it lost the row.
"""
import sqlite3

import pytest

from modfilegen.Importer.SticsImporter.catalogues import Catalogues

RUNOFF = (
    ("1", "no runoff", 0.0),
    ("2", "moderate runoff", 0.2),
    ("3", "substancial runoff", 0.35),
    ("4", "very high runoff", 0.6),
)
RESIDUES = (
    ("1", 1), ("2", 2), ("3", 3), ("4", 11), ("5", 12), ("6", 13), ("0", None),
)


@pytest.fixture
def catalogues():
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE RunoffTypes (RunoffType TEXT, RunoffText TEXT,"
        " RunoffCoefBSoil REAL)")
    connection.executemany(
        "INSERT INTO RunoffTypes VALUES (?, ?, ?)", RUNOFF)
    connection.execute(
        "CREATE TABLE ListResidues (TypeResidues TEXT, idresidueStics INTEGER)")
    connection.executemany(
        "INSERT INTO ListResidues VALUES (?, ?)", RESIDUES)
    try:
        yield Catalogues.read(connection)
    finally:
        connection.close()


def test_an_exact_coefficient_names_its_class_with_nothing_to_report(
    catalogues
):
    """38 of the example's soils carry 0.0, which is "no runoff" exactly."""
    assert catalogues.runoff_type(0.0) == ("1", None)
    assert catalogues.runoff_type(0.2) == ("2", None)


def test_an_unlisted_coefficient_takes_the_nearest_class_and_says_which(
    catalogues
):
    """``RunoffTypes`` classifies a continuous coefficient, so the nearest
    class is what the table is for -- and a refusal would be worse than it
    looks, one refused USM writing no workspace at all.
    """
    code, note = catalogues.runoff_type(0.34)

    assert code == "3"
    assert "0.34" in note and "0.35" in note


def test_no_coefficient_names_no_class(catalogues):
    """A soil whose file never set ``ruisolnu`` is not classified by guess."""
    assert catalogues.runoff_type(None) == (None, None)


def test_a_residue_code_is_translated_and_not_classified(catalogues):
    """``ListResidues`` is a translation table: 4 is STICS' 11, not its 4."""
    assert catalogues.residue(1) == "1"
    assert catalogues.residue(11) == "4"
    assert catalogues.residue(13) == "6"


def test_an_unlisted_residue_code_is_not_guessed_at(catalogues):
    """The nearest residue means nothing, so there is no nearest."""
    assert catalogues.residue(7) is None
    assert catalogues.residue(None) is None


def test_a_code_matches_however_the_database_spelled_it(catalogues):
    """These columns are declared as text and older databases stored numbers,
    so a code written ``2.0`` has to match one read as ``2``."""
    assert catalogues.residue("2") == "2"
    assert catalogues.residue(2.0) == "2"
    assert catalogues.residue(" 2 ") == "2"


def test_an_empty_catalogue_names_nothing_rather_than_inventing_a_class():
    assert Catalogues().runoff_type(0.0) == (None, None)
    assert Catalogues().residue(1) is None
