"""STICS v9 ``tempopar.sti``: stress switches plus the ModelsDictionary defaults."""

import os
import sqlite3

import pytest

from modfilegen.Converter.SticsConverter.sticsconverter import common_tempopar
from modfilegen.Converter.SticsConverter.sticstempoparconverter import (
    SticsTempoparConverter,
)

# A simulation of the text MasterInput fixture; its IdOption 2 carries
# StressW_YN = 1 and StressN_YN = 0.
FIXTURE_IDSIM = "5.925_6.025_2000_Mgt1M0_150_2"
FIXTURE_IDPOINT = "5.925_6.025"


def simulation_directory(root, idsim=FIXTURE_IDSIM):
    """``<root>/<idsim>/<idPoint>/<year>``.

    ``export()`` splits this path and reads the simulation id at ``ST[-3]``.
    """
    return os.path.join(str(root), idsim, FIXTURE_IDPOINT, "2000")


def options_connection(stress_w, stress_n):
    """Minimal MasterInput holding one simulation and its stress options."""
    connection = sqlite3.connect(":memory:")
    connection.executescript(
        """
        CREATE TABLE SimUnitList (idsim TEXT, IdOption INTEGER);
        CREATE TABLE SimulationOptions (
            IdOptions INTEGER,
            StressW_YN INTEGER,
            StressN_YN INTEGER,
            StressP_YN INTEGER,
            StressK_YN INTEGER
        );
        """
    )
    connection.execute("INSERT INTO SimUnitList VALUES (?, 1)", (FIXTURE_IDSIM,))
    connection.execute(
        "INSERT INTO SimulationOptions VALUES (1, ?, ?, 0, 0)",
        (stress_w, stress_n),
    )
    return connection


@pytest.mark.parametrize(
    ("stress_n", "stress_w", "codeinnact", "codeh2oact"),
    [
        (1, 1, "1", "1"),
        (1, 0, "1", "2"),
        (0, 1, "2", "1"),
        (0, 0, "2", "2"),
    ],
)
def test_stress_options_select_the_activation_codes(
    tmp_path, stress_n, stress_w, codeinnact, codeh2oact
):
    """An active stress writes 1, an inactive one writes 2."""
    usmdir = tmp_path / "usm"
    with options_connection(stress_w, stress_n) as connection:
        content = SticsTempoparConverter().export(
            simulation_directory(tmp_path), connection, "FIXED PART", str(usmdir)
        )

    assert content.splitlines()[:4] == [
        "codeinnact",
        codeinnact,
        "codeh2oact",
        codeh2oact,
    ]
    assert content.endswith("FIXED PART\n")
    assert (usmdir / "tempopar.sti").read_text() == content


def test_fixed_part_comes_from_the_model_dictionary(
    masterinput_db, modelsdictionary_db, tmp_path
):
    """The whole file: the switches of the simulation, then the shared defaults."""
    tempoparfix = common_tempopar(str(modelsdictionary_db))
    # Forced to 2 at generation, so the reports are written with the ';'
    # separator the readers expect. sticsrun.sh used to patch this at run
    # time with a GNU-only `sed -i -z`.
    assert "codeseprapport\n2\n" in tempoparfix

    usmdir = tmp_path / "usm"
    connection = sqlite3.connect(f"file:{masterinput_db}?mode=ro", uri=True)
    try:
        content = SticsTempoparConverter().export(
            simulation_directory(tmp_path), connection, tempoparfix, str(usmdir)
        )
    finally:
        connection.close()

    assert content.startswith("codeinnact\n2\ncodeh2oact\n1\n")
    assert tempoparfix in content
    assert (usmdir / "tempopar.sti").read_text() == content


def test_an_unknown_simulation_is_reported(masterinput_db, tmp_path):
    """No row for the simulation: the converter fails instead of writing a file."""
    usmdir = tmp_path / "usm"
    connection = sqlite3.connect(f"file:{masterinput_db}?mode=ro", uri=True)
    try:
        with pytest.raises(IndexError):
            SticsTempoparConverter().export(
                simulation_directory(tmp_path, idsim="does_not_exist"),
                connection,
                "FIXED PART",
                str(usmdir),
            )
    finally:
        connection.close()

    assert not (usmdir / "tempopar.sti").exists()
