"""Opt-in STICS v9 end-to-end run.

Needs ``--run-integration``, a STICS v9 installation and the developer
databases under ``tests/data`` (gitignored, so this skips on a fresh clone).
It starts the engine, which is why it is not part of the default suite.

The v9 run shells out to ``sticsrun.sh``, which hard-codes
``/opt/stics/bin/stics_modulo``; that path is what this test checks for.
"""

import os
from pathlib import Path

import pytest

from modfilegen.Converter.SticsConverter import sticsconverter

pytestmark = pytest.mark.integration

STICS_V9_EXECUTABLE = Path("/opt/stics/bin/stics_modulo")


@pytest.fixture
def stics_v9_executable():
    if not STICS_V9_EXECUTABLE.exists():
        pytest.skip(f"STICS v9 is not installed at {STICS_V9_EXECUTABLE}")
    return STICS_V9_EXECUTABLE


def test_main_generates_the_usms_and_runs_them(
    stics_v9_executable,
    legacy_masterinput_copy,
    legacy_modelsdictionary_copy,
    legacy_cultivars,
    global_variables,
    tmp_path,
):
    output_dir = tmp_path / "output"
    global_variables.update(
        {
            "dbMasterInput": str(legacy_masterinput_copy),
            "dbModelsDictionary": str(legacy_modelsdictionary_copy),
            "directorypath": str(output_dir),
            "pltfolder": str(legacy_cultivars("stics")),
            "tempDir": str(tmp_path / "temp"),
            # The package root, where main() looks for data/stics_params.
            "package": str(Path(sticsconverter.__file__).resolve().parents[2]),
            "nthreads": 1,
            "parts": 1,
            "dt": 0,
            "dailyoutput": 0,
            "resume_stics": 0,
        }
    )

    sticsconverter.main()

    summaries = list(output_dir.glob("*_stics.csv"))
    assert summaries, f"no summary CSV in {output_dir}: {os.listdir(output_dir)}"
    assert summaries[0].stat().st_size > 0
