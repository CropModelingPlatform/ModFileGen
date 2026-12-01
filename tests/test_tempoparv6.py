"""STICS v9 ``tempoparv6.sti``: the ModelsDictionary defaults, written verbatim."""

from modfilegen.Converter.SticsConverter.sticsconverter import common_tempoparv6
from modfilegen.Converter.SticsConverter.sticstempoparv6converter import (
    SticsTempoparv6Converter,
)


def test_export_writes_its_content_unchanged(tmp_path):
    """The converter holds no logic of its own: it only writes what it is given."""
    usmdir = tmp_path / "usm"

    SticsTempoparv6Converter().export("codetempfauche\n2\n", str(usmdir))

    assert (usmdir / "tempoparv6.sti").read_text() == "codetempfauche\n2\n"


def test_model_dictionary_defaults_cover_the_v6_parameters(
    modelsdictionary_db, tmp_path
):
    """``common_tempoparv6`` resolves the st_tempoparv6 rows of ``Variables``."""
    content = common_tempoparv6(str(modelsdictionary_db))
    usmdir = tmp_path / "usm"

    SticsTempoparv6Converter().export(content, str(usmdir))

    written = (usmdir / "tempoparv6.sti").read_text()
    assert written == content
    for parameter in (
        "codetempfauche",
        "codepluiepoquet",
        "nbjoursrrversirrig",
        "swfacmin",
        "codemineralOM",
        "GMIN1",
    ):
        assert parameter in written
    # Indexed parameters are written as name(i), not name_i.
    assert "coefracoupe(1)" in written
    assert "coefracoupe(2)" in written
