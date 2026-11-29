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
