"""`agriscale import` on a machine that has only DSSAT.

The question this answers: can a student on Windows, with a DSSAT
installation and no model engine running, import an experiment? Three
things have to hold, and each is checked here on a tree built to look like
`C:\\DSSAT48`.

* **the layout.** DSSAT installs `Soil\\` and `Weather\\` beside the crop
  directories, so the defaults need no options.
* **the line endings and the DOS end-of-file byte.** Files written on
  Windows carry CRLF, and 257 of the 300 X files of the corpus end in
  `0x1A`.
* **the encoding.** Every read names UTF-8 with replacement explicitly,
  because the default on Windows is cp1252 and a publication list in
  `*NOTES` is not worth failing an import over.

No engine is involved: the import reads files and writes rows.
"""

import sqlite3
from pathlib import Path

import pytest

from modfilegen import cli

CORPUS = Path("/home/midingoyi/projects/dssat-csm-data")
needs_corpus = pytest.mark.skipif(
    not CORPUS.is_dir(), reason="dssat-csm-data is not on this machine"
)


@pytest.fixture
def dssat_installation(tmp_path):
    """A tree shaped like a DSSAT installation, written the DOS way."""
    tree = tmp_path / "DSSAT48"
    for name, source in (
        ("Maize/BRPI0202.MZX", CORPUS / "Maize/BRPI0202.MZX"),
        ("Soil/BR.SOL", CORPUS / "Soil/BR.SOL"),
        ("Weather/BRPI0201.WTH", CORPUS / "Weather/BRPI0201.WTH"),
    ):
        target = tree / name
        target.parent.mkdir(parents=True, exist_ok=True)
        raw = source.read_bytes().replace(b"\r\n", b"\n")
        raw = raw.replace(b"\n", b"\r\n")
        if not raw.endswith(b"\x1a"):
            raw += b"\x1a"            # the DOS end-of-file marker
        target.write_bytes(raw)
    return tree


@needs_corpus
def test_an_import_needs_no_engine_and_no_options(
    dssat_installation, masterinput_copy, modelsdictionary_db, capsys
):
    """The whole answer to "can I try this on Windows first?"."""
    status = cli.main([
        "import", str(dssat_installation / "Maize" / "BRPI0202.MZX"),
        "--model", "dssat",
        "--master-input", str(masterinput_copy),
        "--models-dictionary", str(modelsdictionary_db),
    ])
    printed = capsys.readouterr().out

    assert status == 0
    assert "8 treatments" in printed

    connection = sqlite3.connect(str(masterinput_copy))
    try:
        assert connection.execute(
            "SELECT count(*) FROM SimUnitList WHERE idExperiment = ?",
            ("BRPI0202MZ",),
        ).fetchone()[0] == 8
        assert connection.execute(
            "SELECT count(*) FROM RAclimateD WHERE idPoint = 'BRPI'"
        ).fetchone()[0] == 365
        # The values must be the same as from a file with Unix endings:
        # CRLF and 0x1A are plumbing, not data.
        assert connection.execute(
            "SELECT sowingdate FROM CropManagement"
            " WHERE idMangt = 'BRPI0202MZ_T1'"
        ).fetchone()[0] == 72
    finally:
        connection.close()


@needs_corpus
def test_a_byte_that_is_not_utf8_does_not_fail_the_import(
    dssat_installation, masterinput_copy, modelsdictionary_db
):
    """A publication list in *NOTES often carries a cp1252 byte -- an
    accented name, a dash. Reading it with the platform default would
    raise on Windows and not on Linux, which is the worst kind of
    difference."""
    x_file = dssat_installation / "Maize" / "BRPI0202.MZX"
    raw = x_file.read_bytes().replace(b"Soler", b"Sol\xe9r")
    x_file.write_bytes(raw)

    assert cli.main([
        "import", str(x_file),
        "--model", "dssat",
        "--master-input", str(masterinput_copy),
        "--models-dictionary", str(modelsdictionary_db),
    ]) == 0
