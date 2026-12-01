"""APSIM converter: the ``export()`` index contract and chunking.

``export(MasterInput, ModelDictionary)`` does not convert anything: it opens
both databases, switches MasterInput to WAL and creates the indexes the
conversion queries rely on. Because it writes to its input, it is given
private copies here.

The end-to-end workflow (``main()`` with ``apsim_path=None``) is covered by
``test_apsim_main.py``.
"""

import shutil
import sqlite3

from modfilegen.Converter.ApsimConverter import export
from modfilegen.Converter.ApsimConverter.apsimconverter import (
    chunk_data,
    fetch_data_from_sqlite,
)

APSIM_INDEXES = {
    "idx_idsim",
    "idx_idPoint_year",
    "idx_idPoint",
    "idx_idMangt",
    "idx_idsoil",
    "idx_cultivars",
}


# Indexes STICS and DSSAT create but APSIM does not.
NOT_APSIM_INDEXES = {
    "idx_idCoord",
    "idx_idsoill",
    "idx_idsoiltl",
    "idx_idoption",
    "idx_cultopt",
    "idx_cultoptspec",
    "idx_orga",
    "idx_orga_res",
    "idx_res",
}


def test_export_creates_the_query_indexes(
    masterinput_copy, modelsdictionary_db, tmp_path, drop_indexes, index_names
):
    """The indexes are dropped first: the fixture schema already declares them."""
    model_dictionary = shutil.copy2(
        modelsdictionary_db, tmp_path / "ModelsDictionary.db"
    )
    drop_indexes(masterinput_copy, APSIM_INDEXES | NOT_APSIM_INDEXES)

    export(str(masterinput_copy), str(model_dictionary))

    assert APSIM_INDEXES <= set(index_names(masterinput_copy))

    connection = sqlite3.connect(masterinput_copy)
    try:
        journal = connection.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        connection.close()
    assert journal.lower() == "wal"


def test_export_creates_fewer_indexes_than_stics_and_dssat(
    masterinput_copy, modelsdictionary_db, tmp_path, drop_indexes, index_names
):
    """APSIM queries less of MasterInput, so it restores a smaller index set."""
    model_dictionary = shutil.copy2(
        modelsdictionary_db, tmp_path / "ModelsDictionary.db"
    )
    drop_indexes(masterinput_copy, APSIM_INDEXES | NOT_APSIM_INDEXES)

    export(str(masterinput_copy), str(model_dictionary))

    assert not NOT_APSIM_INDEXES & set(index_names(masterinput_copy))


def test_fetch_data_from_sqlite_returns_every_simulation(masterinput_db):
    rows = fetch_data_from_sqlite(str(masterinput_db))

    connection = sqlite3.connect(f"file:{masterinput_db}?mode=ro", uri=True)
    try:
        expected = connection.execute("SELECT COUNT(*) FROM SimUnitList").fetchone()[0]
    finally:
        connection.close()

    assert rows
    assert len(rows) == expected
    assert {"idsim", "idMangt", "idsoil"} <= set(rows[0])


def test_chunk_data_keeps_every_simulation_exactly_once(masterinput_db):
    rows = fetch_data_from_sqlite(str(masterinput_db))

    chunks = chunk_data(rows, parts=1, chunk_size=2)

    assert len(chunks) == 2
    flattened = [row["idsim"] for chunk in chunks for row in chunk]
    assert sorted(flattened) == sorted(row["idsim"] for row in rows)
