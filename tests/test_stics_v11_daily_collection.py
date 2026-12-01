"""Which plant and which season a daily output file belongs to.

Two defects met here, and both only showed in successive mode, which is
why an intercrop had its daily output and a rotation did not:

* ``sticssuccessiveconverter.main`` kept only the summary of the
  ``(summary, daily, profile)`` each simulation returns, so a successive
  run wrote nothing at all to ``SticsDailyOutput`` or ``SticsProfile``.
* the file name was split on its first ``__``, and a successive season's
  directory is named ``<idsim>__season_001``, so the key carries a ``__``
  of its own and the plant was read out of ``season_001__mod_spmaize``.
"""
from pathlib import Path

import pytest

from modfilegen.Converter.SticsV11Converter.sticsconverter import (
    collect_daily_outputs,
)

#: The two columns ``create_df_daily`` needs of a mod_s file.
DAILY = "ian;mo;jo;jul;masec(n)\n2000;5;1;122;0.5\n2000;5;2;123;0.6\n"


def _copied(directory, key, source):
    """A daily file as ``sticsrunner`` copies it out of a USM directory."""
    path = Path(directory) / f"mod_s_{key}__{source}.sti"
    path.write_text(DAILY, encoding="utf-8")
    return path


def test_a_single_crop_leaves_the_plant_unlabelled(tmp_path):
    _copied(tmp_path, "5.925_6.025_2000_FERT_2", "mod_smaize")

    frames = collect_daily_outputs(
        tmp_path, "5.925_6.025_2000_FERT_2", "5.925_6.025_2000_FERT_2", 1,
        is_mixed_crop=False)

    assert len(frames) == 1
    assert set(frames[0]["Texte"]) == {""}


def test_an_intercrop_labels_its_principal_and_associated_plants(tmp_path):
    key = "5.925_6.025_2000_Mgt1_2"
    _copied(tmp_path, key, "mod_spmaize")
    _copied(tmp_path, key, "mod_sapeanut")

    frames = collect_daily_outputs(tmp_path, key, key, 1, is_mixed_crop=True)

    assert sorted({frame["Texte"].iloc[0] for frame in frames}) == ["A", "P"]


def test_a_successive_seasons_key_carries_its_own_separator(tmp_path):
    """The whole of the second defect: ``__season_001`` is part of the key.

    Split on the first ``__``, the plant was read out of
    ``season_001__mod_spmaize``, whose suffix begins with ``n`` -- neither
    ``a`` nor ``p`` -- so both plants of an intercrop season came out
    unlabelled and landed in one table that could not be told apart.
    """
    key = "5.925_6.025_2000_Mgt1M0_150_2__season_001"
    _copied(tmp_path, key, "mod_spmaize")
    _copied(tmp_path, key, "mod_sapeanut")

    frames = collect_daily_outputs(tmp_path, key, "5.925_6.025_2000_Mgt1M0_150_2",
                                   1, is_mixed_crop=True)

    assert len(frames) == 2
    assert sorted({frame["Texte"].iloc[0] for frame in frames}) == ["A", "P"]


def test_the_season_it_belongs_to_is_recorded(tmp_path):
    """A rotation's seasons share an idsim, so the order is what separates
    them: 386, 375 and 201 daily rows for the three of
    ``ROT_MAIZE_PEANUT_3Y``."""
    key = "5.925_6.025_2000_ROT_2__season_003"
    _copied(tmp_path, key, "mod_smaize")

    frames = collect_daily_outputs(
        tmp_path, key, "5.925_6.025_2000_ROT_2", 3, is_mixed_crop=False)

    assert set(frames[0]["SeasonOrder"]) == {3}
    assert set(frames[0]["Idsim"]) == {"5.925_6.025_2000_ROT_2"}


def test_a_file_that_was_read_is_removed(tmp_path):
    """So a reused seasonal directory cannot contribute twice."""
    key = "5.925_6.025_2000_FERT_2"
    path = _copied(tmp_path, key, "mod_smaize")

    collect_daily_outputs(tmp_path, key, key, 1, is_mixed_crop=False)

    assert not path.exists()


def test_the_successive_entry_point_saves_what_it_collects():
    """``main`` kept only ``result[0]``, so the daily and profile frames it
    had already read, labelled and concatenated were dropped."""
    import inspect

    from modfilegen.Converter.SticsV11Converter import sticssuccessiveconverter

    source = inspect.getsource(sticssuccessiveconverter.main)
    assert "save_daily_output" in source
    assert "save_profile_output" in source
