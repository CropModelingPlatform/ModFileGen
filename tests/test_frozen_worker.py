"""A frozen build becoming a parallel worker.

Found by building one and running it: `--threads 1` worked and
`--threads 2` died with joblib's `TerminatedWorkerError`, a message about
memory and segmentation faults. The real cause was in the output just
above it, four times over::

    agriscale: error: argument command: invalid choice:
    'joblib.externals.loky.backend.popen_loky_posix'

A standalone build has no interpreter to hand a worker, so loky
re-executes the program with an interpreter's arguments, and the program
parsed them as its own.

These tests are the decision alone, so they run everywhere without
building anything -- and a frozen build is the one thing the test suite
cannot exercise on its own.
"""
import sys

import pytest

from modfilegen import frozen

POSIX_WORKER = [
    "agriscale",
    "-m", "joblib.externals.loky.backend.popen_loky_posix",
    "--process-name", "LokyProcess-1", "--pipe", "7",
]
TRACKER = [
    "agriscale", "-c",
    "from joblib.externals.loky.backend.resource_tracker import main;"
    " main(4, False)",
]


def test_a_posix_worker_is_recognised_with_its_own_arguments():
    assert frozen.worker_request(POSIX_WORKER) == (
        "-m", "joblib.externals.loky.backend.popen_loky_posix",
        ["--process-name", "LokyProcess-1", "--pipe", "7"],
    )


def test_the_resource_tracker_is_recognised():
    """It is launched with ``-c`` and no platform exempts it: even on
    Windows, where ``freeze_support`` covers the workers themselves, the
    tracker dies and takes the pool with it."""
    flag, payload, rest = frozen.worker_request(TRACKER)

    assert flag == "-c"
    assert "resource_tracker" in payload and rest == []


def test_the_interpreter_flags_loky_puts_first_do_not_hide_it():
    """loky inserts ``_args_from_interpreter_flags()`` ahead of the flag --
    ``-E``, ``-s``, ``-O``, depending on how the parent was started -- so
    the flag cannot be assumed to be the first argument."""
    argv = ["agriscale", "-E", "-s", *POSIX_WORKER[1:]]

    assert frozen.worker_request(argv)[0] == "-m"


@pytest.mark.parametrize("argv", [
    ["agriscale"],
    ["agriscale", "run", "--model", "stics", "--threads", "4"],
    ["agriscale", "selftest"],
    # A -m that is not loky's is not this module's business.
    ["agriscale", "-m", "pytest"],
    ["agriscale", "-c", "print('hello')"],
    # A flag with nothing after it.
    ["agriscale", "-m"],
])
def test_an_ordinary_command_is_not_mistaken_for_a_worker(argv):
    assert frozen.worker_request(argv) is None


def test_only_loky_is_honoured():
    """Narrow on purpose: anything broader would let a crafted argument run
    code through a program a student was told is safe to double-click."""
    assert frozen.LOKY_PACKAGE == "joblib.externals.loky"
    assert frozen.worker_request(
        ["agriscale", "-c", "import os; os.system('rm -rf /')"]) is None


def test_nothing_happens_when_the_program_is_not_frozen(monkeypatch):
    """A normal installation must report ``-m`` as the mistake it is, so
    the whole mechanism is inert outside a bundle."""
    monkeypatch.delattr(sys, "frozen", raising=False)

    assert frozen.is_frozen() is False
    assert frozen.serve_if_worker(POSIX_WORKER) is None


def test_a_frozen_build_hands_the_worker_its_own_arguments(monkeypatch):
    """The worker and the tracker both parse ``sys.argv`` themselves, so
    they are given the arguments meant for them and nothing else."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", list(POSIX_WORKER), raising=False)
    seen = {}

    def record(module, run_name=None, alter_sys=False):
        seen["module"] = module
        seen["argv"] = list(sys.argv)
        raise SystemExit(0)

    import runpy

    monkeypatch.setattr(runpy, "run_module", record)

    with pytest.raises(SystemExit):
        frozen.serve_if_worker()

    assert seen["module"] == "joblib.externals.loky.backend.popen_loky_posix"
    assert seen["argv"][1:] == ["--process-name", "LokyProcess-1", "--pipe", "7"]


def test_a_frozen_build_runs_the_code_it_is_handed(monkeypatch):
    """The ``-c`` form, which is how the resource tracker is started.

    A payload that names loky and exits, rather than the real tracker:
    running that for real closes the file descriptors pytest is capturing
    through, which is a fair picture of how little it expects to be
    anything but a worker process.
    """
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", [
        "agriscale", "-c",
        "import joblib.externals.loky; raise SystemExit(7)",
    ], raising=False)

    with pytest.raises(SystemExit) as stopped:
        frozen.serve_if_worker()

    assert stopped.value.code == 7


def test_a_frozen_build_still_leaves_other_code_alone(monkeypatch):
    """Being frozen is not a reason to execute an arbitrary ``-c``."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(
        sys, "argv", ["agriscale", "-c", "raise SystemExit(7)"], raising=False)

    assert frozen.serve_if_worker() is None


def test_the_cli_asks_before_it_parses():
    """By the time argparse has refused the arguments it is too late."""
    import inspect

    from modfilegen import cli

    body = inspect.getsource(cli.main)
    assert body.index("freeze_support") < body.index("build_parser()")
    assert body.index("serve_if_worker") < body.index("build_parser()")


# ---------------------------------------------------------------------------
# The Windows half, found the same way: a bundle that ran with `--threads 1`
# and died with `--threads 4`, this time inside PyInstaller's own
# `freeze_support`::
#
#     File "pyi_rth_multiprocessing.py", line 76, in _freeze_support
#     ValueError: not enough values to unpack (expected 2, got 1)
#
# loky's frozen branch emits `[exe, "--multiprocessing-fork", pipe_handle]`,
# where the stdlib writes `pipe_handle=7 parent_pid=1234` and parses it back
# with `arg.split("=")`. Linux never took that branch, so the Linux build
# proved nothing about the Windows one.
# ---------------------------------------------------------------------------

UNSERVABLE_FORK = ["agriscale", "--multiprocessing-fork", "7"]
STDLIB_FORK = [
    "agriscale", "--multiprocessing-fork", "pipe_handle=7", "parent_pid=1234",
]


def test_the_replacement_command_line_keeps_the_parent_process_id():
    """The half loky's frozen branch drops: without it the child duplicates
    the pipe handle from its own handle table, not the parent's."""
    argv = frozen.windows_worker_command_line(7, 1234, executable="agriscale")

    assert argv[0] == "agriscale"
    assert "parent_pid=1234" in argv[2] and "pipe_handle=7" in argv[2]


def test_the_replacement_command_line_is_one_this_module_already_serves():
    """The point of the replacement: one worker path on every platform."""
    argv = frozen.windows_worker_command_line(7, 1234, executable="agriscale")
    flag, payload, rest = frozen.worker_request(argv)

    assert flag == "-c"
    assert frozen.WIN32_POPEN in payload
    # loky's own `main` asserts is_forking(sys.argv), which reads argv[1]
    # once serve_if_worker has handed the payload its arguments.
    assert rest == [frozen.FORK_FLAG]


def test_the_frozen_branch_is_recognised_as_unservable():
    assert frozen.unservable_fork(UNSERVABLE_FORK) is True


@pytest.mark.parametrize("argv", [
    STDLIB_FORK,                      # name=value pairs: freeze_support reads these
    ["agriscale"],
    ["agriscale", "run", "--threads", "4"],
    POSIX_WORKER,
    frozen.windows_worker_command_line(7, 1234, executable="agriscale"),
])
def test_what_is_not_the_frozen_branch_is_left_to_freeze_support(argv):
    assert frozen.unservable_fork(argv) is False


def test_the_unservable_form_is_named_rather_than_crashing(monkeypatch):
    """If it is ever reached again, the message says why."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)

    with pytest.raises(SystemExit) as stopped:
        frozen.serve_if_worker(UNSERVABLE_FORK)

    assert "parent process id" in str(stopped.value)
    assert "--threads 1" in str(stopped.value)


def test_nothing_is_patched_outside_a_frozen_windows_build(monkeypatch):
    """Every other platform, and every normal install, keeps loky as it
    ships -- including this test suite, which runs on Linux."""
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    assert frozen.install_worker_command_line() is None

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    assert frozen.install_worker_command_line() is None


def test_a_frozen_windows_build_replaces_lokys_branch(monkeypatch):
    """Exercised against a stand-in: the real module imports ``msvcrt``.

    What is asserted is the contract Popen relies on -- the module global
    is replaced, and the replacement accepts loky's keyword call.
    """
    import types

    stub = types.ModuleType(frozen.WIN32_POPEN)
    stub.get_command_line = lambda pipe_handle, parent_pid, **kwds: ["original"]
    monkeypatch.setitem(sys.modules, frozen.WIN32_POPEN, stub)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", "agriscale")

    frozen.install_worker_command_line()
    argv = stub.get_command_line(pipe_handle=7, parent_pid=1234)

    assert argv != ["original"]
    assert frozen.worker_request(argv)[0] == "-c"


def test_the_worker_is_served_before_freeze_support_is_offered_the_arguments():
    """Handing loky's arguments to `freeze_support` is the failure, so the
    order of those two calls is the fix, not an incidental detail."""
    import inspect

    from modfilegen import cli

    body = inspect.getsource(cli.main)
    assert body.index("frozen.serve_if_worker()") < body.index(
        "multiprocessing.freeze_support()")
