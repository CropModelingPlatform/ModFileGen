"""STICS v9 converter: simulation selection, chunking and index creation.

These run on the text MasterInput fixture and never start the engine. The
end-to-end run is the opt-in integration test in ``test_sticsconverter2.py``.
"""

import shutil
import sqlite3

from modfilegen.Converter.SticsConverter import sticsconverter


def test_fetch_data_from_sqlite_returns_every_simulation(masterinput_db):
    rows = sticsconverter.fetch_data_from_sqlite(str(masterinput_db))

    connection = sqlite3.connect(f"file:{masterinput_db}?mode=ro", uri=True)
    try:
        expected = connection.execute("SELECT COUNT(*) FROM SimUnitList").fetchone()[0]
    finally:
        connection.close()

    assert rows
    assert len(rows) == expected
    assert {"idsim", "idMangt", "idPoint", "idsoil", "idOption"} <= set(rows[0])


def test_chunk_data_keeps_every_row_exactly_once():
    data = list(range(10))

    chunks = sticsconverter.chunk_data(data, parts=2, chunk_size=2)

    assert len(chunks) == 4
    assert [item for chunk in chunks for item in chunk] == data
    assert sorted(len(chunk) for chunk in chunks) == [2, 2, 3, 3]


def test_chunk_data_pads_with_empty_chunks_when_asked_for_more():
    """More chunks than rows: the extra chunks come back empty, nothing is lost."""
    chunks = sticsconverter.chunk_data([1, 2], parts=1, chunk_size=4)

    assert len(chunks) == 4
    assert [item for chunk in chunks for item in chunk] == [1, 2]
    assert chunks.count([]) == 2


STICS_MASTERINPUT_INDEXES = {
    "idx_idsim",
    "idx_idPoint_year",
    "idx_idPoint",
    "idx_idCoord",
    "idx_idMangt",
    "idx_idsoil",
    "idx_idsoill",
    "idx_idsoiltl",
    "idx_idoption",
    "idx_cultivars",
    "idx_cultopt",
    "idx_cultoptspec",
    "idx_orga",
    "idx_orga_res",
    "idx_res",
}


def test_export_creates_the_query_indexes(
    masterinput_copy, modelsdictionary_db, tmp_path, drop_indexes, index_names
):
    """``export()`` writes to both databases, so it is given private copies.

    The fixture schemas already declare these indexes, so they are dropped
    first: otherwise the assertion would hold even if ``export()`` did nothing.
    """
    model_dictionary = shutil.copy2(
        modelsdictionary_db, tmp_path / "ModelsDictionary.db"
    )
    drop_indexes(masterinput_copy, STICS_MASTERINPUT_INDEXES)
    drop_indexes(model_dictionary, {"idx_model_table"})

    sticsconverter.export(str(masterinput_copy), str(model_dictionary))

    assert STICS_MASTERINPUT_INDEXES <= set(index_names(masterinput_copy))
    assert "idx_model_table" in index_names(model_dictionary)


def test_export_is_idempotent(
    masterinput_copy, modelsdictionary_db, tmp_path, drop_indexes, index_names
):
    """The indexes use IF NOT EXISTS, so a second conversion run is harmless."""
    model_dictionary = shutil.copy2(
        modelsdictionary_db, tmp_path / "ModelsDictionary.db"
    )
    drop_indexes(masterinput_copy, STICS_MASTERINPUT_INDEXES)

    sticsconverter.export(str(masterinput_copy), str(model_dictionary))
    after_first = index_names(masterinput_copy)
    sticsconverter.export(str(masterinput_copy), str(model_dictionary))

    assert index_names(masterinput_copy) == after_first
    assert len(after_first) == len(set(after_first))
