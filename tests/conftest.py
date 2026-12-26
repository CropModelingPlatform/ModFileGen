"""Shared pytest fixtures."""

import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

from build_fixtures import (  # noqa: E402
    build_celsius_v32_template,
    build_masterinput,
    build_modelsdictionary,
)


@pytest.fixture(scope="session")
def masterinput_db(tmp_path_factory):
    """MasterInput database built once per session from tests/fixtures/sources.

    Treat it as read-only; use ``masterinput_copy`` in tests that write.
    """
    return build_masterinput(tmp_path_factory.mktemp("fixtures") / "MasterInput.db")


@pytest.fixture(scope="session")
def modelsdictionary_db(tmp_path_factory):
    """ModelsDictionary (``Variables`` table only) built once per session. Read-only."""
    return build_modelsdictionary(
        tmp_path_factory.mktemp("fixtures") / "ModelsDictionary.db"
    )


@pytest.fixture(scope="session")
def celsius_v32_template_db(tmp_path_factory):
    """CELSIUS V32 template database built once per session. Read-only."""
    return build_celsius_v32_template(
        tmp_path_factory.mktemp("fixtures") / "celsius_model_input.db"
    )


@pytest.fixture
def masterinput_copy(masterinput_db, tmp_path):
    """Private, writable copy of the MasterInput fixture for one test."""
    return Path(shutil.copy2(masterinput_db, tmp_path / "MasterInput.db"))


@pytest.fixture(autouse=True)
def _apsim_tests_write_in_tmp_path(request, tmp_path, monkeypatch):
    """APSIM tests write their .apsimx/.met outputs in the current directory.

    Run them from a temporary directory so they never litter the repository.
    """
    if "apsim" in Path(str(request.node.fspath)).parts:
        monkeypatch.chdir(tmp_path)


# --- Opt-in tests that run a model executable ------------------------------


def pytest_addoption(parser):
    parser.addoption(
        "--run-integration",
        action="store_true",
        default=False,
        help="also run the tests that execute a model engine (STICS, DSSAT, ...)",
    )


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "integration: runs a model executable; skipped unless --run-integration",
    )


def pytest_collection_modifyitems(config, items):
    if config.getoption("--run-integration"):
        return
    skip_integration = pytest.mark.skip(reason="needs --run-integration")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip_integration)


# --- Developer databases under tests/data ----------------------------------

LEGACY_DATA_DIR = Path(__file__).resolve().parent / "data"


def _legacy_copy(name, tmp_path):
    """Writable copy of a database from ``tests/data``, or skip the test.

    ``.gitignore`` lists ``/tests/data/*``, but a file already tracked is not
    ignored, so ``MasterInput.db``, ``ModelsDictionaryArise.db`` and
    ``cultivars/`` are in a fresh clone while the other databases there are
    not. The skip is therefore a safety net for a checkout that lacks one,
    not the normal case.

    The copy is what matters: the converters write to their input database --
    ``export()`` creates indexes and switches it to WAL -- which would
    otherwise show up as a change to a versioned file.
    """
    source = LEGACY_DATA_DIR / name
    if not source.exists():
        pytest.skip(f"{source} is not available")
    return Path(shutil.copy2(source, tmp_path / name))


@pytest.fixture
def legacy_masterinput_copy(tmp_path):
    """Writable copy of ``tests/data/MasterInput.db``."""
    return _legacy_copy("MasterInput.db", tmp_path)


@pytest.fixture
def legacy_modelsdictionary_copy(tmp_path):
    """Writable copy of ``tests/data/ModelsDictionaryArise.db``."""
    return _legacy_copy("ModelsDictionaryArise.db", tmp_path)


@pytest.fixture
def legacy_cultivars():
    """``tests/data/cultivars/<model>``, or skip the test when it is absent."""

    def folder(model):
        path = LEGACY_DATA_DIR / "cultivars" / model
        if not path.is_dir():
            pytest.skip(f"{path} is not available")
        return path

    return folder


@pytest.fixture
def drop_indexes():
    """Drop named indexes from a database, so a test can watch them come back.

    The fixture schemas already declare the indexes the converters create, so
    an assertion made without dropping them first would hold even if
    ``export()`` did nothing.
    """

    def drop(database, names):
        connection = sqlite3.connect(database)
        try:
            for name in names:
                connection.execute(f"DROP INDEX IF EXISTS {name}")
            connection.commit()
            remaining = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'index'"
                )
            }
        finally:
            connection.close()
        assert not remaining & set(names), "indexes were not dropped"

    return drop


@pytest.fixture
def index_names():
    """The index names present in a database."""

    def names(database):
        connection = sqlite3.connect(database)
        try:
            return [
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'index'"
                )
            ]
        finally:
            connection.close()

    return names


@pytest.fixture
def global_variables():
    """``GlobalVariables`` restored after the test.

    It is a module-level dict, so a test that configures a converter through it
    would otherwise leak that configuration into the rest of the session.
    """
    from modfilegen import GlobalVariables

    snapshot = dict(GlobalVariables)
    try:
        yield GlobalVariables
    finally:
        GlobalVariables.clear()
        GlobalVariables.update(snapshot)


@pytest.fixture
def run_options():
    """Factory for a :class:`RunOptions` with every field filled.

    ``RunOptions`` deliberately has no field default, so that a forgotten
    one is a ``TypeError`` in the parent process rather than a quiet
    substitution in a worker. A test that cares about one field should
    not therefore have to spell out the other eighteen: this factory
    gives a neutral run and takes the fields the test is about.
    """
    from modfilegen.run_options import RunOptions

    def make(**overrides):
        fields = dict(
            master_input="",
            models_dictionary="",
            directory_path="",
            temp_dir="",
            cultivars=None,
            package=None,
            delete_intermediate=0,
            daily_output=0,
            third_year=0,
            albedo_strategy="measured",
            q0_strategy="default",
            executable=None,
            output_selection="legacy",
            output_variables=None,
            output_selections=None,
            profile_variables=None,
            daily_selection="legacy",
            daily_variables=None,
            selected_time_outputs=None,
        )
        unknown = set(overrides) - set(fields)
        if unknown:
            raise TypeError(f"RunOptions has no {sorted(unknown)}")
        fields.update(overrides)
        return RunOptions(**fields)

    return make
