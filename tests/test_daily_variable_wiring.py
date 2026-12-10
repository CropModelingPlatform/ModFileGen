"""Both STICS converters take var.mod from the catalogue, and say when not.

The fallback matters more than it looks: a STICS run with no var.mod
produces no daily file at all, so a catalogue that cannot be parsed must
cost a warning, not the whole batch.
"""
import os

import pytest

from modfilegen import GlobalVariables
from modfilegen.Converter.SticsConverter import sticsconverter as v9
from modfilegen.Converter.SticsV11Converter import sticsconverter as v11


@pytest.fixture(autouse=True)
def restore_globals():
    before = {
        key: GlobalVariables.get(key)
        for key in ("dailyVariablesConfig", "dailySelection")
    }
    yield
    for key, value in before.items():
        GlobalVariables[key] = value


def select(selection=None, catalogue=None):
    GlobalVariables["dailySelection"] = selection or "legacy"
    GlobalVariables["dailyVariablesConfig"] = catalogue


@pytest.mark.parametrize("module", [v9, v11])
def test_the_default_is_byte_identical_to_the_old_hardcoded_list(module):
    select()
    produced = module.daily_variables()
    assert produced == module.common_var()


@pytest.mark.parametrize("module", [v9, v11])
def test_a_selection_narrows_var_mod(module):
    select("water")
    produced = module.daily_variables()
    assert produced.split() == [
        "et", "esol", "cep", "ces", "drain", "drat", "resmes",
        "HR(1)", "HR(2)", "HR(3)", "HR(4)", "HR(5)",
    ]


@pytest.mark.parametrize("module", [v9, v11])
def test_an_unusable_catalogue_warns_and_falls_back(module, tmp_path, capsys):
    broken = tmp_path / "broken.yml"
    broken.write_text("version: 9\n", encoding="utf-8")
    select(catalogue=str(broken))
    produced = module.daily_variables()
    assert produced == module.common_var()
    assert "falling back" in capsys.readouterr().out


@pytest.mark.parametrize("module", [v9, v11])
def test_an_unknown_selection_warns_and_falls_back(module, capsys):
    select("no_such_selection")
    produced = module.daily_variables()
    assert produced == module.common_var()
    assert "falling back" in capsys.readouterr().out


def test_v11_model_files_returns_the_catalogue_var_mod():
    select()
    rap, var, prof = v11.model_files(os.path.join("/", "nonexistent"))
    assert var == v11.common_var()
    assert rap and prof


def test_a_hand_placed_var_mod_wins_and_says_so(tmp_path, capsys):
    select("water")
    params = tmp_path / "data" / "stics_params"
    params.mkdir(parents=True)
    (params / "rap.mod").write_text("ian\n", encoding="utf-8")
    (params / "prof.mod").write_text("HR\n", encoding="utf-8")
    (params / "var.mod").write_text("lai(n)\n", encoding="utf-8")
    _, var, _ = v11.model_files(str(tmp_path))
    assert var == "lai(n)\n"
    assert "--daily-selection is ignored" in capsys.readouterr().out


def test_without_a_hand_placed_var_mod_the_selection_still_applies(tmp_path):
    select("minimal")
    params = tmp_path / "data" / "stics_params"
    params.mkdir(parents=True)
    (params / "rap.mod").write_text("ian\n", encoding="utf-8")
    (params / "prof.mod").write_text("HR\n", encoding="utf-8")
    _, var, _ = v11.model_files(str(tmp_path))
    assert var.split() == [
        "lai(n)", "masec(n)", "mafruit", "et", "drain", "resmes", "zrac",
        "QNplante", "inn",
    ]
