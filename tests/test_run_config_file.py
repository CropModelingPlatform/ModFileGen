"""The configuration file, and the four rules that keep it honest.

`agriscale run` has seventeen options and a real invocation is no longer
readable, so the options can live in a file that travels with its data
and says how a run was produced. The file is not a second way to
configure a run: it becomes the parser's defaults, so a flag still wins
and `settings()` stays the single place a configuration becomes a run --
two configuration paths being exactly how albedoStrategy came to work at
one thread and not above it.
"""
import argparse
from pathlib import Path

import pytest

from modfilegen import cli, run_command, run_config


def parser():
    built = argparse.ArgumentParser(prog="agriscale run")
    run_command.add_arguments(built)
    return built


def written(tmp_path, text):
    path = tmp_path / "modelconfig.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_packaged_file_is_what_the_parser_produces():
    """Generated and committed, so it can be read in the repository and
    shipped in the wheel -- and asserted equal here, so that an option
    added to the parser cannot leave the shipped file behind."""
    assert run_config.PACKAGED.is_file(), run_config.PACKAGED
    assert run_config.PACKAGED.read_text(encoding="utf-8") == \
        run_config.template(parser())


def test_write_config_hands_over_the_packaged_file(tmp_path, capsys):
    destination = tmp_path / "out" / "modelconfig.yaml"

    assert cli.main(["run", "--write-config", str(destination)]) == 0

    assert destination.read_text(encoding="utf-8") == \
        run_config.PACKAGED.read_text(encoding="utf-8")
    assert "Wrote" in capsys.readouterr().out


def test_the_template_holds_every_option_in_the_right_section():
    """All of them, with their defaults, split by whether a run starts
    without them."""
    text = run_config.template(parser())
    required, optional = text.split("# Optional.", 1)

    for name in run_command.NEEDED:
        assert f"\n{name.replace('_', '-')}: " in required, name
    for option in ("threads", "albedo-strategy", "q0-strategy",
                   "output-selection", "temp", "manifest"):
        assert f"\n{option}: " in optional, option
    # Defaults, so that changing a line is the whole of changing a run.
    assert "\nmode: standard" in text
    assert "\nthreads: 1" in text
    assert "\nalbedo-strategy: measured" in text
    assert "\nthird-year: false" in text
    # And nothing about the file itself.
    assert "\nconfig:" not in text and "\nwrite-config:" not in text


def test_a_flag_beats_the_file(tmp_path):
    """The whole of the precedence rule: the file sets defaults, and
    argparse prefers a flag to a default."""
    path = written(tmp_path, "model: dssat\nthreads: 4\nparts: 3\n")
    built = parser()
    run_command.apply_configuration(built, ["--config", str(path)])

    arguments = built.parse_args(["--config", str(path), "--threads", "1"])

    assert arguments.threads == 1        # the flag
    assert arguments.parts == 3          # the file
    assert arguments.model == "dssat"    # the file


def test_a_relative_path_resolves_against_the_file(tmp_path):
    """So a folder shared with its data works from wherever it is run."""
    (tmp_path / "data").mkdir()
    path = written(tmp_path, "master-input: data/masterinput.db\nout: runs/one\n")

    values = run_config.load(path, parser())

    assert values["master_input"] == str(tmp_path / "data" / "masterinput.db")
    assert values["out"] == str(tmp_path / "runs" / "one")


def test_an_absolute_path_is_left_alone(tmp_path):
    path = written(tmp_path, f"out: {tmp_path / 'elsewhere'}\n")

    assert run_config.load(path, parser())["out"] == str(tmp_path / "elsewhere")


def test_an_unknown_key_stops_the_run_and_is_named(tmp_path, capsys):
    """A typo quietly ignored is an afternoon lost to a run that did not
    do what its file said."""
    path = written(tmp_path, "model: dssat\nalbedo_stategy: texture\n")

    assert cli.main(["run", "--config", str(path)]) == 2

    message = capsys.readouterr().err
    assert "'albedo_stategy' is not a run option" in message
    # And it says what the options are, rather than leaving a hunt.
    assert "albedo-strategy" in message


def test_a_key_set_twice_is_refused(tmp_path):
    """One of the two is being ignored and the file does not say which."""
    path = written(tmp_path, "threads: 4\nthreads: 1\n")

    with pytest.raises(run_config.ConfigProblem, match="set twice"):
        run_config.load(path, parser())


def test_a_value_outside_the_choices_is_refused(tmp_path):
    path = written(tmp_path, "albedo-strategy: guessed\n")

    with pytest.raises(run_config.ConfigProblem, match="the choices are"):
        run_config.load(path, parser())


def test_a_switch_takes_a_boolean_and_not_a_word(tmp_path):
    path = written(tmp_path, "third-year: yes please\n")

    with pytest.raises(run_config.ConfigProblem, match="takes true or false"):
        run_config.load(path, parser())
    assert run_config.load(
        written(tmp_path, "third-year: true\n"), parser())["third_year"] is True


def test_a_blank_option_is_an_option_not_set(tmp_path):
    """Which is what a template full of nulls needs in order to stay a
    template: the shipped file must parse and set nothing."""
    values = run_config.load(run_config.PACKAGED, parser())

    assert "model" not in values
    assert values["mode"] == "standard"
    assert values["threads"] == 1


def test_json_is_read_too(tmp_path):
    """JSON is a subset of YAML for safe_load, so it costs nothing."""
    path = tmp_path / "modelconfig.json"
    path.write_text('{"model": "dssat", "threads": 2}', encoding="utf-8")

    values = run_config.load(path, parser())

    assert values == {"model": "dssat", "threads": 2}


def test_a_missing_required_option_is_named_with_where_to_set_it(tmp_path):
    """The four are not argparse-required, so that a file can supply them;
    the message has to make up for argparse's silence."""
    built = parser()
    arguments = built.parse_args(["--model", "dssat"])

    with pytest.raises(run_command.Problem) as problem:
        run_command.settings(arguments)

    message = str(problem.value)
    assert "--master-input" in message and "--out" in message
    assert "--config" in message


def test_a_file_that_does_not_exist_is_refused(tmp_path):
    with pytest.raises(run_config.ConfigProblem, match="no such configuration"):
        run_config.load(tmp_path / "nothing.yaml", parser())


def test_a_file_that_is_not_a_mapping_is_refused(tmp_path):
    path = written(tmp_path, "- dssat\n- stics\n")

    with pytest.raises(run_config.ConfigProblem, match="expected a mapping"):
        run_config.load(path, parser())
