"""Reading simulation identifiers out of a USM directory path.

The converters find a simulation by position: ``<temp>/<idsim>/<idPoint>/
<year>``, with the identifier at ``parts[-3]``. They used to split on
``os.sep``, which on Windows is a backslash, so a path written with forward
slashes came back as one element and the lookup raised IndexError.
"""

import os
import re
from pathlib import Path

import pytest

from modfilegen import paths
from modfilegen.paths import path_parts

USM = ("sim-1", "5.925_6.025", "2000")


def test_forward_slashes_are_always_understood():
    """Python, pathlib, notebooks and tests all accept this spelling."""
    assert path_parts("tmp/sim-1/5.925_6.025/2000")[-3:] == USM


def test_an_absolute_posix_path_keeps_the_component_count():
    """The converters index from the end, so the count has to match."""
    parts = path_parts("/tmp/sim-1/5.925_6.025/2000")

    assert parts[-3:] == USM
    assert len(parts) == len("/tmp/sim-1/5.925_6.025/2000".split("/"))


def test_the_native_separator_works():
    native = os.path.join("tmp", *USM)

    assert path_parts(native)[-3:] == USM


def test_a_path_object_is_accepted():
    assert path_parts(Path("tmp") / "sim-1" / "5.925_6.025" / "2000")[-3:] == USM


@pytest.mark.skipif(os.name != "nt", reason="backslashes are literal on POSIX")
def test_windows_reads_backslashes_too():
    assert path_parts(r"C:\tmp\sim-1\5.925_6.025\2000")[-3:] == USM


def test_too_short_a_path_does_not_pretend():
    """The converters guard with len(parts) >= 3; give them a real length."""
    assert len(path_parts("output")) == 1


def test_no_converter_splits_a_path_on_the_separator():
    """`os.sep` and `os.path.sep` are the same trap under two spellings.

    The first sweep replaced `split(os.sep)` and missed `split(os.path.sep)`,
    which kept three STICS v11 tests failing on Windows. This guard covers
    both, and the forward-slash split as well.
    """
    source_root = Path(paths.__file__).parent
    pattern = re.compile(
        r"""\.split\(\s*(?:os\.sep|os\.path\.sep|['"]/['"]|os\.altsep)\s*\)"""
    )

    offenders = []
    for path in sorted(source_root.rglob("*.py")):
        for number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), 1
        ):
            if line.strip().startswith("#") or not pattern.search(line):
                continue
            offenders.append(f"{path.relative_to(source_root)}:{number} {line.strip()}")

    assert not offenders, (
        "split on a path separator; use modfilegen.paths.path_parts:\n"
        + "\n".join(offenders)
    )


# --- a path the shell damaged before Python saw it ------------------------


def test_a_windows_path_typed_in_git_bash_is_recognised():
    """What the first Git Bash install hit: ``--out C:\\Users\\mid\\out``
    reaches Python as ``C:Usersmidout``, which Windows accepts as a
    drive-relative path, so the output lands somewhere else in silence."""
    reason = paths.shell_ate_the_separators("C:Usersmidout")

    assert reason is not None
    assert "C:Usersmidout" in reason
    assert "C:/Users/..." in reason      # how to write it instead
    assert "/c/Users/..." in reason


@pytest.mark.parametrize("value", [
    "C:/Users/mid/out", "C:\\Users\\mid\\out", "C:", "C:\\", "C:/",
    "/home/mid/out", "data", "out/runs", "stics", "v48", "4", "",
])
def test_a_usable_value_is_left_alone(value):
    """The check sees every parsed value, so a false positive would
    refuse a model name or a version."""
    assert paths.shell_ate_the_separators(value) is None


def test_every_option_is_checked_not_a_list_of_them():
    """A list of the options that hold paths is a list to forget the next
    time one is added."""
    import argparse

    parsed = argparse.Namespace(
        out="C:Usersmidout", model="stics", threads=4, sources=["D:Dataone"],
        master_input=None, flag=True,
    )

    problems = dict(paths.check_arguments(parsed))

    assert set(problems) == {"out", "sources"}


def test_the_command_refuses_before_writing_anything(capsys, tmp_path):
    from modfilegen import cli

    status = cli.main(["selftest", "--out", "C:Usersmidout"])

    assert status == 2
    captured = capsys.readouterr()
    assert "--out" in captured.err
    assert "the shell removed" in captured.err
    assert not list(tmp_path.iterdir())
