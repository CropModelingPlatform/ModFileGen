"""STICS v11 param.sol q0: dictionary default, texture formula, explicit override.

The fixture soil carries Sand 51.725 and Clay 34.725, so the texture formula
takes its third branch, 8.0 + 0.08 * clay = 10.778, while the ModelsDictionary
default is 12.0. The two differ, which is what lets these tests tell the
strategies apart.
"""

import sqlite3

import pytest

from modfilegen.Converter.SticsV11Converter.sticsparamsolconverter import (
    SticsParamSolConverter,
)
from modfilegen.parameter_resolver import ParameterResolver
from modfilegen.soil_repository import SoilDataRepository

SOIL = "5.925_6.025"
DICTIONARY_DEFAULT = 12.0
FROM_TEXTURE = 10.778  # 8.0 + 0.08 * 34.725


def _q0(masterinput, modelsdictionary, tmp_path, q0_strategy, override=None):
    if override is not None:
        with sqlite3.connect(masterinput) as connection:
            connection.execute(
                "INSERT INTO SoilParameterOverrides "
                "(IdSoil, Model, TargetTable, Parameter, Value, NumLayer) "
                "VALUES (?, 'sticsv11', 'paramsol', 'q0', ?, 0)",
                (SOIL, override),
            )
    with sqlite3.connect(masterinput) as mi, sqlite3.connect(modelsdictionary) as md:
        resolver = ParameterResolver(md, mi)
        resolver.prefetch("sticsv11", {"paramsol"}, {SOIL})
        soils = SoilDataRepository(mi)
        soils.prefetch({SOIL})
        content = SticsParamSolConverter().export(
            resolver, soils, str(tmp_path), SOIL, q0_strategy=q0_strategy,
        )
    # First line: 1, Sol, argi, norg, profhum, calc, pH, concseuil, albedo, q0.
    return float(content.splitlines()[0].split()[9])


def test_default_strategy_takes_the_dictionary_value(
    masterinput_copy, modelsdictionary_db, tmp_path
):
    assert _q0(
        masterinput_copy, modelsdictionary_db, tmp_path, "default"
    ) == pytest.approx(DICTIONARY_DEFAULT)


def test_computed_strategy_takes_the_texture_formula(
    masterinput_copy, modelsdictionary_db, tmp_path
):
    assert _q0(
        masterinput_copy, modelsdictionary_db, tmp_path, "computed"
    ) == pytest.approx(FROM_TEXTURE)


@pytest.mark.parametrize("q0_strategy", ["default", "computed"])
def test_explicit_override_wins_over_either_strategy(
    masterinput_copy, modelsdictionary_db, tmp_path, q0_strategy
):
    """An override is a measurement; computing over it would discard it."""
    assert _q0(
        masterinput_copy, modelsdictionary_db, tmp_path, q0_strategy, override="9"
    ) == pytest.approx(9.0)


@pytest.mark.parametrize("q0_strategy", ["Computed", " computed ", "COMPUTED"])
def test_strategy_is_read_case_and_space_insensitively(
    masterinput_copy, modelsdictionary_db, tmp_path, q0_strategy
):
    assert _q0(
        masterinput_copy, modelsdictionary_db, tmp_path, q0_strategy
    ) == pytest.approx(FROM_TEXTURE)


def test_unknown_strategy_falls_back_to_the_dictionary_value(
    masterinput_copy, modelsdictionary_db, tmp_path
):
    assert _q0(
        masterinput_copy, modelsdictionary_db, tmp_path, "measured"
    ) == pytest.approx(DICTIONARY_DEFAULT)
