"""DSSAT standard converter: chunking, index creation and an opt-in engine run.

The first tests run on the MasterInput fixture built from the packaged CSV
sources and never start DSSAT. The end-to-end run needs ``--run-integration``,
the ``dssat`` executable, and the larger databases under ``tests/data`` --
which are tracked, so what usually skips it is the missing executable.

``main()`` is given a complete ``GlobalVariables`` through the
``global_variables`` fixture, ``tempDir`` included. Its default is ``""`` and
``main()`` calls ``os.makedirs(tempDir)``, so a test that omits it only works
when another module happens to have left one behind.
"""

import os
import shutil
import sqlite3
from pathlib import Path

import pytest

from modfilegen import engines
from modfilegen.Converter.DssatConverter import (
    dssatconverter,
    dssatcultivarconverter,
)


def test_fetch_data_from_sqlite_returns_every_simulation(masterinput_db):
    rows = dssatconverter.fetch_data_from_sqlite(str(masterinput_db))

    connection = sqlite3.connect(f"file:{masterinput_db}?mode=ro", uri=True)
    try:
        expected = connection.execute("SELECT COUNT(*) FROM SimUnitList").fetchone()[0]
    finally:
        connection.close()

    assert rows
    assert len(rows) == expected
    assert {"idsim", "idMangt", "idPoint", "idsoil"} <= set(rows[0])


#: Where each version's cultivar files live under ``tests/data/cultivars``.
#: The names are version-suffixed, so one directory cannot serve both.
CULTIVAR_DIRECTORIES = {"v47": "dssat", "v48": "dssatv48"}


DSSAT_MASTERINPUT_INDEXES = {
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

    The indexes are dropped first because the fixture schemas already declare
    them; without that the assertion would hold even if ``export()`` did
    nothing.
    """
    model_dictionary = shutil.copy2(
        modelsdictionary_db, tmp_path / "ModelsDictionary.db"
    )
    drop_indexes(masterinput_copy, DSSAT_MASTERINPUT_INDEXES)
    drop_indexes(model_dictionary, {"idx_model_table"})

    dssatconverter.export(str(masterinput_copy), str(model_dictionary))

    assert DSSAT_MASTERINPUT_INDEXES <= set(index_names(masterinput_copy))
    assert "idx_model_table" in index_names(model_dictionary)


def test_main_rejects_an_unsupported_dssat_version(
    masterinput_db, modelsdictionary_db, global_variables, tmp_path
):
    """Only v47 and v48 exist; the version decides the binary and the batch file.

    The whole configuration is set so that ``main()`` reaches the version check
    whatever another test module left in ``GlobalVariables``.
    """
    global_variables.update(
        {
            "dbMasterInput": str(masterinput_db),
            "dbModelsDictionary": str(modelsdictionary_db),
            "directorypath": str(tmp_path / "output"),
            "pltfolder": str(tmp_path / "cultivars"),
            "tempDir": str(tmp_path / "temp"),
            "nthreads": 1,
            "parts": 1,
            "dt": 0,
            "thirdyear": 0,
            "dssat_version": "v49",
        }
    )

    with pytest.raises(ValueError, match="Unsupported DSSAT version"):
        dssatconverter.main()


@pytest.mark.integration
@pytest.mark.parametrize("dssat_version", ["v47", "v48"])
def test_main_generates_the_usms_and_runs_dssat(
    dssat_version,
    masterinput_copy,
    modelsdictionary_db,
    legacy_cultivars,
    global_variables,
    tmp_path,
):
    """Generate the USMs and have DSSAT itself accept them.

    The databases come from the built fixtures rather than
    ``tests/data/MasterInput.db``, whose ``CropManagement`` has nine columns
    and predates ``SeasonOrder`` and ``PlantOrder``, which
    ``reject_an_association`` queries: a run against it stops at
    ``no such column: SeasonOrder``.

    The cultivars come from ``tests/data/cultivars/`` and not from the
    install's own ``Genotype``: ``dssatcultivarconverter`` *copies* the
    ``.CUL``, ``.ECO`` and ``.SPE`` files rather than writing their rows, so
    the file must already hold the fixture's cultivar codes. Those are the
    thirty ``CU####`` ones, which a stock DSSAT does not carry -- a run
    against ``Genotype`` stops at ``STOP 99``, measured. Each version has
    its own directory, ``dssat`` for v4.7 and ``dssatv48`` for v4.8, because
    the file names carry the version: ``MZCER047`` against ``MZCER048``.

    ``engines.inspect`` is what decides whether the engine is there: it tells
    a missing install from one whose ``DSSATPRO`` was left behind, and says
    which in the skip, so a quiet CI job still reports the reason.
    """
    found = engines.inspect(f"dssat_{dssat_version}")
    if found["status"] != "ok":
        pytest.skip(
            f"{found['label']} is {found['status']} at {found['executable']}"
        )

    cultivars = legacy_cultivars(CULTIVAR_DIRECTORIES[dssat_version])
    suffix = dssatcultivarconverter.DSSAT_CULTIVAR_SUFFIXES[dssat_version]
    if not list(Path(cultivars).glob(f"*{suffix}.CUL")):
        pytest.skip(
            f"{cultivars} holds no *{suffix}.CUL, so there is no cultivar"
            f" file for {found['label']} to read"
        )

    model_dictionary = shutil.copy2(
        modelsdictionary_db, tmp_path / "ModelsDictionary.db"
    )
    output_dir = tmp_path / "output"
    global_variables.update(
        {
            "dbMasterInput": str(masterinput_copy),
            "dbModelsDictionary": str(model_dictionary),
            "directorypath": str(output_dir),
            "pltfolder": str(cultivars),
            "tempDir": str(tmp_path / "temp"),
            "nthreads": 1,
            "parts": 1,
            "dt": 0,
            "thirdyear": 0,
            "dailyoutput": 0,
            "dssat_version": dssat_version,
        }
    )

    dssatconverter.main()

    summaries = list(output_dir.glob("*_dssat.csv"))
    assert summaries, f"no summary CSV in {output_dir}: {os.listdir(output_dir)}"
    assert summaries[0].stat().st_size > 0
