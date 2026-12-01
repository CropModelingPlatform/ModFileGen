"""The residues block, when organic matter is applied more than once.

`if dataTable["idresidueDssat"].values:` asks numpy for the truth of a whole
column. With one residue row it happens to work; with two it raises, so no
management applying organic matter twice could be converted at all. The
fixture's FERT_MIN_ORG applies manure twice, which is how this surfaced.
"""

import sqlite3

import pytest

from modfilegen.Converter.DssatConverter.dssatxconverter import writeBlockResidues


@pytest.fixture
def connections(masterinput_copy, modelsdictionary_db):
    master = sqlite3.connect(str(masterinput_copy))
    dictionary = sqlite3.connect(str(modelsdictionary_db))
    try:
        yield master, dictionary
    finally:
        master.close()
        dictionary.close()


def residue_rows(master, idsim):
    """How many residue applications the simulation carries."""
    return master.execute(
        """SELECT COUNT(*)
           FROM SimUnitList
           JOIN CropManagement ON CropManagement.idMangt = SimUnitList.idMangt
           JOIN OrganicFOperations
                ON OrganicFOperations.OFertiPolicyCode
                   = CropManagement.OFertiPolicyCode
           WHERE SimUnitList.idsim = ?""",
        (idsim,),
    ).fetchone()[0]


def test_two_residue_applications_are_written(connections):
    master, dictionary = connections
    idsim = "5.925_6.025_2001_FERT_MIN_ORG_2"
    assert residue_rows(master, idsim) >= 2, "the fixture must apply manure twice"

    block = writeBlockResidues("dssat_x_residues", idsim, "dssat_x_exp_id", dictionary, master)

    assert "*RESIDUES AND ORGANIC FERTILIZER" in block
    # One header line plus one line per application.
    lines = [line for line in block.splitlines() if line.strip()]
    assert len(lines) >= 4


def test_each_line_carries_its_own_residue_code(connections):
    """The bug tested the whole column's truth, not the row being written."""
    master, dictionary = connections

    block = writeBlockResidues(
        "dssat_x_residues", "5.925_6.025_2001_FERT_MIN_ORG_2", "dssat_x_exp_id",
        dictionary, master
    )

    data = [
        line for line in block.splitlines()
        if line.strip() and not line.startswith(("*", "@"))
    ]
    assert len(data) == 2, data
    # Column RCOD, third field: a code on every line, not blanks.
    codes = [line.split()[2] for line in data]
    assert all(code.strip() for code in codes), codes
    assert len(set(codes)) == 1, "both applications use the same residue type"


def test_a_surface_application_is_written_at_depth_zero(connections):
    """The dictionary's rule for DEPRES is "if In_OnManure is 'on' then 0,
    else the tillage pass's DepthResLow". In_OnManure holds the strings
    'in' and 'on', so the test used to be `== 0` and was never true: a
    surface application was given a tillage depth."""
    master, dictionary = connections
    idsim = "5.925_6.025_2001_FERT_MIN_ORG_2"
    master.execute("UPDATE OrganicFOperations SET In_OnManure = 'on'")
    master.execute("UPDATE SoilTillageOperations SET DepthResLow = 25")
    master.commit()

    block = writeBlockResidues(
        "dssat_x_residues", idsim, "dssat_x_exp_id", dictionary, master)

    data = [line for line in block.splitlines()
            if line.strip() and not line.startswith(("*", "@"))]
    # Column RDEP, eighth field after the level number.
    assert [line.split()[8] for line in data] == ["0", "0"], data


def test_a_concentration_never_measured_is_written_as_the_marker(connections):
    """RESP is -99 in most of the corpus, so an imported application has a
    NULL PFerti. `100 * None` raised a TypeError out of the export."""
    master, dictionary = connections
    idsim = "5.925_6.025_2001_FERT_MIN_ORG_2"
    master.execute("UPDATE OrganicFOperations SET PFerti = NULL")
    master.commit()

    block = writeBlockResidues(
        "dssat_x_residues", idsim, "dssat_x_exp_id", dictionary, master)

    data = [line for line in block.splitlines()
            if line.strip() and not line.startswith(("*", "@"))]
    assert "nan" not in block
    # Column RESP, fifth field after the level number.
    assert [line.split()[5] for line in data] == ["-99", "-99"], data


def test_the_incorporation_depth_can_be_overridden_per_application(connections):
    """What makes the import round-trip: the depth belongs to the single
    application, and only an override can carry back what the file said."""
    master, dictionary = connections
    idsim = "5.925_6.025_2001_FERT_MIN_ORG_2"
    operation = master.execute(
        """SELECT OrganicFOperations.idFertOrga
           FROM SimUnitList
           JOIN CropManagement ON CropManagement.idMangt = SimUnitList.idMangt
           JOIN OrganicFOperations
                ON OrganicFOperations.OFertiPolicyCode
                   = CropManagement.OFertiPolicyCode
           WHERE SimUnitList.idsim = ? ORDER BY OFNumber""",
        (idsim,),
    ).fetchone()[0]
    master.execute(
        "INSERT INTO OperationParameterOverrides"
        " (idOperation, Model, TargetTable, Parameter, Value)"
        " VALUES (?, 'dssat', 'dssat_x_residues', 'DEPRES', '15')",
        (operation,),
    )
    master.commit()

    from modfilegen.parameter_resolver import ParameterResolver
    resolver = ParameterResolver(dictionary, master)
    resolver.prefetch_operation("dssat", ("dssat_x_residues",), {operation})
    block = writeBlockResidues(
        "dssat_x_residues", idsim, "dssat_x_exp_id", dictionary, master,
        resolver)

    data = [line for line in block.splitlines()
            if line.strip() and not line.startswith(("*", "@"))]
    assert data[0].split()[8] == "15", data[0]


def _till_policy(master, idsim="5.925_6.025_2001_FERT_MIN_ORG_2"):
    return master.execute(
        """SELECT CropManagement.SoilTillPolicyCode
           FROM SimUnitList
           JOIN CropManagement ON CropManagement.idMangt = SimUnitList.idMangt
           WHERE SimUnitList.idsim = ?""",
        (idsim,),
    ).fetchone()[0]


def _lines(block):
    return [line for line in block.splitlines()
            if line.strip() and not line.startswith(("*", "@"))]


def test_a_second_tillage_pass_does_not_duplicate_an_application(connections):
    """SoilTillageOperations holds one row per pass, so joining it into the
    spine multiplied the applications: two passes turned two applications
    into four lines, each written twice with a different depth, and DSSAT
    would have incorporated the organic matter twice. The fixture hid it
    by having exactly one placeholder pass."""
    master, dictionary = connections
    idsim = "5.925_6.025_2001_FERT_MIN_ORG_2"
    master.execute(
        "INSERT INTO SoilTillageOperations"
        " (IdTillOp, SoilTillPolicyCode, STNumber, DSTill, DepthResUp,"
        "  DepthResLow) VALUES ('extra', ?, 2, -10, 0, 25)",
        (_till_policy(master),),
    )
    master.commit()

    block = writeBlockResidues(
        "dssat_x_residues", idsim, "dssat_x_exp_id", dictionary, master)

    assert residue_rows(master, idsim) == 2
    assert len(_lines(block)) == 2


def test_residues_export_without_any_tillage_policy(connections):
    """A tillage policy used to be required, so the 304 treatments of
    dssat-csm-data that apply residues without tilling would have
    exported no residues at all."""
    master, dictionary = connections
    idsim = "5.925_6.025_2001_FERT_MIN_ORG_2"
    master.execute("DELETE FROM SoilTillageOperations")
    master.commit()

    block = writeBlockResidues(
        "dssat_x_residues", idsim, "dssat_x_exp_id", dictionary, master)

    lines = _lines(block)
    assert len(lines) == 2
    # No pass to take a depth from, so the surface rather than a nan.
    assert "nan" not in block
    assert [line.split()[8] for line in lines] == ["0", "0"]


def test_an_application_with_no_reference_row_is_still_written(connections):
    """ListResidues was an inner join, so an application whose
    TypeResidues has no reference row vanished from the file."""
    master, dictionary = connections
    idsim = "5.925_6.025_2001_FERT_MIN_ORG_2"
    master.execute("UPDATE OrganicFOperations SET TypeResidues = 'unknown'")
    master.commit()

    block = writeBlockResidues(
        "dssat_x_residues", idsim, "dssat_x_exp_id", dictionary, master)

    assert len(_lines(block)) == 2
