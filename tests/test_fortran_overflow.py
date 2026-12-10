"""A field a model could not fit in its own output format.

STICS fills a field with asterisks when the value does not fit the format
it writes into: `Qmin` comes out as `**********`. One such simulation used
to end the whole batch with `could not convert string to float:
'**********'` -- after every model had already run, so 149 seconds of
work and every other simulation's results were lost with it.

It is stored as missing so the batch survives, and reported, because it
is not an ordinary missing value: the model computed a number too large
for its field, which almost always means that simulation diverged.
"""
import sqlite3

import pandas as pd
import pytest

from modfilegen.output_configuration import (
    OutputConfiguration, coerce_overflow, is_overflow)
from modfilegen.Converter.SticsConverter.summary_output import (
    transform_summary_dataframe)


@pytest.mark.parametrize("value, expected", [
    ("**********", True),
    ("************", True),
    ("***", True),
    ("  ** ", True),
    ("*", True),
    ("", False),
    ("1.5", False),
    ("-12", False),
    ("*a*", False),
    ("can", False),
    (None, False),
    (1.5, False),
    (float("nan"), False),
])
def test_what_counts_as_an_overflow_marker(value, expected):
    assert is_overflow(value) is expected


def test_an_overflow_is_missing_not_an_error():
    configuration = OutputConfiguration.from_files()
    assert configuration.is_missing_value("cumulative_n_mineralized",
                                          "sticsv11", "**********")


# The real header of a STICS v11 `mod_rapport.sti`, so the transform meets
# the frame it actually meets rather than a short one that fails for an
# unrelated reason.
REPORT_HEADER = (
    "P_usm;wlieu;ansemis;P_iwater;ancours;ifin;nbdays;P_ichsl;group;"
    "P_codeplante;stade;nomversion;iplts;ilevs;iflos;imats;masec(n);"
    "mafruit;chargefruit;QNgrain;laimax;leaching_from_plt;SMNmes;QNplante;"
    "ces;cep;irecs;mafeuil;msrac(n);msracmort;zrac;Qles;Qmin;QNdenit;"
    "Qfixtot;Qem_N2O;totir;em_N2O"
).split(";")


def report_frame(**overrides):
    row = {name: 0.0 for name in REPORT_HEADER}
    row.update({
        "P_usm": "sugarcane", "wlieu": "cliTERONj", "stade": "recbut",
        "P_codeplante": "can", "nomversion": "v11.0.0", "group": 1,
        "ansemis": 2023, "iplts": 320.0, "ilevs": 325.0, "iflos": 387.0,
        "imats": 452.0, "irecs": 452.0, "masec(n)": 29.24, "mafruit": 0.0,
        "laimax": 4.204, "QNplante": 0.347, "Qles": 0.001,
    })
    row.update(overrides)
    frame = pd.DataFrame([row])
    frame.insert(0, "Model", "Stics")
    frame.insert(1, "Idsim", overrides.pop("Idsim", "TERON.0Xp"))
    frame.insert(2, "Texte", "")
    frame.insert(3, "SeasonOrder", 10)
    frame.insert(4, "PlantOrder", 1)
    frame["time"] = 2023
    frame["lon"] = 0.0
    frame["lat"] = 0.0
    return frame


def test_the_summary_transform_survives_an_overflow(capsys):
    """The exact failure, reduced: one row, one asterisk field."""
    result = transform_summary_dataframe(
        report_frame(Qmin="**********"),
        OutputConfiguration.from_files(), "legacy", "sticsv11",
    )
    assert len(result) == 1
    said = capsys.readouterr().out
    assert "Qmin overflowed" in said
    assert "TERON.0Xp" in said


def test_the_other_values_of_an_overflowing_row_survive():
    result = transform_summary_dataframe(
        report_frame(Qmin="**********", mafruit=7.5),
        OutputConfiguration.from_files(), "legacy", "sticsv11",
    )
    yields = [c for c in result.columns if c.lower().startswith("yield")]
    assert yields and result[yields[0]].iloc[0] == 7.5


def test_a_clean_report_says_nothing(capsys):
    transform_summary_dataframe(
        report_frame(), OutputConfiguration.from_files(), "legacy", "sticsv11"
    )
    assert "overflowed" not in capsys.readouterr().out


# --- the daily side, where the damage was silent rather than loud


def test_an_overflowing_daily_column_becomes_a_number_not_text():
    frame = pd.DataFrame({
        "pla": ["can", "can"],
        "Cb": ["************", "************"],
        "et": [1.0, 2.0],
    })
    assert coerce_overflow(frame) == {"Cb": 2}
    assert frame["Cb"].isna().all()
    assert str(frame["Cb"].dtype).startswith("float")


def test_a_genuinely_textual_column_is_left_alone():
    """`pla` holds a plant code; a column that is text must stay text."""
    frame = pd.DataFrame({"pla": ["can", "can"], "mix": ["****", "texte"]})
    assert coerce_overflow(frame) == {}
    assert frame["pla"].tolist() == ["can", "can"]
    assert frame["mix"].tolist() == ["****", "texte"]


def test_a_clean_frame_is_untouched():
    frame = pd.DataFrame({"et": [1.0, 2.0], "pla": ["can", "mai"]})
    assert coerce_overflow(frame) == {}
    assert frame["et"].tolist() == [1.0, 2.0]


def test_the_column_reaches_sqlite_as_real(tmp_path):
    """Why it matters: left as text, `to_sql` makes the column TEXT -- and
    if an earlier simulation already made it REAL, SQLite's type affinity
    stores the asterisks there without a word."""
    frame = pd.DataFrame({
        "Model": ["Stics"], "Idsim": ["x"], "jul": [1],
        "pla": ["can"], "Cb": ["************"],
    })
    coerce_overflow(frame)
    connection = sqlite3.connect(tmp_path / "m.db")
    frame.to_sql("SticsDailyOutput", connection, index=False)
    types = {
        row[1]: row[2]
        for row in connection.execute('PRAGMA table_info("SticsDailyOutput")')
    }
    assert types["Cb"] == "REAL"
    assert types["pla"] == "TEXT"


@pytest.mark.parametrize("module_path", [
    "modfilegen.Converter.SticsV11Converter.sticsconverter",
    "modfilegen.Converter.SticsConverter.sticsconverter",
])
def test_both_daily_readers_coerce_and_report(module_path, tmp_path, capsys):
    import importlib

    module = importlib.import_module(module_path)
    path = tmp_path / "mod_scane.sti"
    path.write_text(
        "ian;mo;jo;jul;pla;et;Cb\n"
        "2023; 5;15;135;can;5.0;************\n"
        "2023; 5;16;136;can;5.1;************\n",
        encoding="utf-8",
    )
    frame = module.create_df_daily(str(path), "TERON")
    assert str(frame["Cb"].dtype).startswith("float")
    assert frame["Cb"].isna().all()
    assert frame["pla"].tolist() == ["can", "can"]
    said = capsys.readouterr().out
    assert "Cb (2 day(s))" in said
    assert "TERON" in said
