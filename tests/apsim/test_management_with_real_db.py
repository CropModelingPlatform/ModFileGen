"""ApsimManagementConverter against a real MasterInput database.

It used to point at an absolute path on another machine
(``/mnt/d/Mes Donnees/TCMP/github/...``), which made it unrunnable anywhere
else. It now uses the shared ``masterinput_db`` fixture, built from the
versioned text sources under ``tests/fixtures/sources``.
"""

import json
import os
import sqlite3

import pytest

from modfilegen.Converter.ApsimConverter.apsimmanagementconverter import (
    ApsimManagementConverter,
)

# A simulation of the fixture: management Mgt1M0_135, sown at day 150, as an
# association of two crops. Its fertilization policy codes are 0, so no
# fertilization operation is generated, but sowing, tillage and harvest are.
IDSIM = "5.925_6.025_2000_Mgt1M0_150_2"


@pytest.fixture
def master_input(masterinput_db):
    """Read-only connection: the converter only queries."""
    connection = sqlite3.connect(f"file:{masterinput_db}?mode=ro", uri=True)
    try:
        yield connection
    finally:
        connection.close()


def simulation_directory(idsim=IDSIM):
    """``/<anything>/<idsim>/work/output``: the converter reads ``ST[-3]``."""
    return os.path.join(os.sep, "test", idsim, "work", "output")


def test_query_returns_the_operations_of_the_association(master_input):
    converter = ApsimManagementConverter()

    operations = converter._query_management_data(master_input, simulation_directory())

    assert not operations.empty
    # No fertilization: both policy codes are 0 for this management.
    assert set(operations["operation_type"]) == {"sowing", "tillage", "harvest"}

    sowings = operations[operations["operation_type"] == "sowing"]
    # The fixture associates maize and peanut under this management.
    assert sorted(sowings["crop"]) == ["maize", "peanut"]
    assert set(sowings["population"]) == {7.0}
    # Sowing is at day 150 of the year, formatted the APSIM way.
    assert set(sowings["date"]) == {"29-may"}


def test_an_unknown_simulation_gives_an_empty_frame(master_input):
    converter = ApsimManagementConverter()

    operations = converter._query_management_data(
        master_input, simulation_directory(idsim="does_not_exist")
    )

    assert operations.empty


def test_export_writes_the_operations_as_an_apsimx_folder(master_input, tmp_path):
    converter = ApsimManagementConverter()

    result = converter.export(
        directory_path=simulation_directory(),
        ModelDictionary_Connection=None,
        master_input_connection=master_input,
        output_apsimx="management.apsimx",
    )

    assert result, "export() returned no file"
    data = json.loads((tmp_path / "management.apsimx").read_text())
    folders = [
        child
        for child in data.get("Children", [])
        if child.get("$type") == "Models.Core.Folder, Models"
    ]
    assert folders, "no management folder in the generated .apsimx"
    assert folders[0].get("Children")
