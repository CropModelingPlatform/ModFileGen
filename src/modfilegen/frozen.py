"""Becoming a parallel worker when the program is a frozen executable.

A standalone build has no Python interpreter to hand a worker, so anything
that spawns one re-executes the program itself. The stdlib has a
convention for that and ``multiprocessing.freeze_support()`` implements
it. **loky does not use it**, and loky is what joblib runs this project's
parallel paths on.

What a frozen ``agriscale`` is actually asked, caught from a real build::

    agriscale -m joblib.externals.loky.backend.popen_loky_posix \\
              --process-name LokyProcess-1 --pipe 7
    agriscale -c 'from joblib.externals.loky.backend.resource_tracker \\
                  import main; main(4, False)'

Those are an interpreter's arguments, and the program parsed them as its
own: ``agriscale: error: argument command: invalid choice:
'joblib.externals.loky.backend.popen_loky_posix'``. Every worker died at
once, and joblib reported it as ``TerminatedWorkerError`` -- a message
about memory and segmentation faults that says nothing about the cause.
``--threads 1`` worked, so the bundle looked sound until it was asked to
go faster, which is the one thing it was built to do.

It differs by platform, and both halves matter here:

* ``popen_loky_win32.get_command_line`` **does** check ``sys.frozen``,
  but what it falls back on is not the stdlib's convention, only its flag::

      return [sys.executable, "--multiprocessing-fork", pipe_handle]

  The stdlib writes ``name=value`` pairs there and parses them back with
  ``name, value = arg.split("=")``; a bare handle makes that raise
  ``ValueError: not enough values to unpack (expected 2, got 1)``, which
  is how ``--threads 4`` dies on Windows while it works on Linux. The
  branch also drops ``parent_pid``, which the child needs to duplicate
  the pipe handle out of the parent's handle table -- the stdlib's own
  frozen branch keeps it. So ``freeze_support`` does **not** cover the
  Windows worker; `install_worker_command_line` takes that branch out of
  use instead of reimplementing it.
* ``popen_loky_posix`` does not check it at all, so on Linux and macOS the
  worker is launched with ``-m`` and is not covered.
* ``resource_tracker`` does not check it on **either** platform, and
  launches with ``-c``. So even on Windows, where the workers start, the
  resource tracker dies and takes the pool with it.

Hence this module rather than ``freeze_support`` alone. It is deliberately
narrow: it acts only in a frozen build, and only on an argument that names
loky. A normal installation is left to report ``-m`` as the mistake it is.
"""
from __future__ import annotations

import sys
from typing import List, Optional, Tuple

__all__ = [
    "FORK_FLAG",
    "LOKY_PACKAGE",
    "install_worker_command_line",
    "is_frozen",
    "serve_if_worker",
    "windows_worker_command_line",
    "worker_request",
]

#: The only package whose interpreter arguments this module will honour.
#: Named rather than inferred: anything broader would let a crafted
#: argument run code through a program a student was told is safe to
#: double-click.
LOKY_PACKAGE = "joblib.externals.loky"

#: The flag the stdlib reserves for a frozen worker, and the one loky's
#: Windows branch borrows without borrowing the argument format with it.
FORK_FLAG = "--multiprocessing-fork"

#: The module whose frozen branch is replaced. Windows only: importing it
#: anywhere else fails on ``msvcrt``.
WIN32_POPEN = "joblib.externals.loky.backend.popen_loky_win32"


def is_frozen() -> bool:
    """Whether this is a PyInstaller-style bundle rather than an install."""
    return bool(getattr(sys, "frozen", False))


def worker_request(argv: List[str]) -> Optional[Tuple[str, str, List[str]]]:
    """The loky worker ``argv`` asks this program to become, or ``None``.

    Returns ``(flag, payload, rest)`` where ``flag`` is ``"-m"`` or
    ``"-c"``, ``payload`` the module or the code, and ``rest`` the
    arguments loky's own parser will read.

    The flag is searched for rather than assumed to be first, because
    loky inserts ``_args_from_interpreter_flags()`` ahead of it -- ``-E``,
    ``-s``, ``-O`` and the like, depending on how the parent was started.
    """
    for index, word in enumerate(argv):
        if word not in ("-m", "-c") or index + 1 >= len(argv):
            continue
        payload = argv[index + 1]
        if LOKY_PACKAGE in payload:
            return word, payload, list(argv[index + 2:])
    return None


def unservable_fork(argv: List[str]) -> bool:
    """Whether ``argv`` is loky's frozen fork form, which nothing can read.

    ``[prog, "--multiprocessing-fork", "7"]`` -- the stdlib's flag with a
    bare handle where it expects ``pipe_handle=7 parent_pid=1234``. It is
    unreachable once `install_worker_command_line` has run, and this exists
    so that if it is ever reached again the message names the cause instead
    of ``not enough values to unpack``.

    The stdlib's own frozen form is left alone: it carries ``name=value``
    pairs, which ``freeze_support`` reads correctly.
    """
    if len(argv) != 3 or argv[1] != FORK_FLAG:
        return False
    return "=" not in argv[2]


def serve_if_worker(argv: Optional[List[str]] = None) -> None:
    """Run the loky worker this process was started as, and never return.

    Does nothing at all unless the program is frozen and the arguments
    name loky, so a normal installation and an ordinary command are
    untouched. Call it before the command line is parsed: by the time
    argparse has refused the arguments it is too late to honour them.
    """
    if not is_frozen():
        return
    argv = list(sys.argv if argv is None else argv)
    request = worker_request(argv)
    if request is None:
        if unservable_fork(argv):
            raise SystemExit(
                f"{argv[0]}: started as a parallel worker with loky's frozen "
                f"command line, which carries no parent process id and so "
                f"cannot be served. install_worker_command_line() was not in "
                f"effect in the parent. Run with --threads 1 meanwhile."
            )
        return
    flag, payload, rest = request
    # loky's worker and its resource tracker both parse sys.argv
    # themselves, so they are handed the arguments meant for them and
    # nothing else.
    sys.argv = [payload, *rest]
    if flag == "-m":
        import runpy

        runpy.run_module(payload, run_name="__main__", alter_sys=True)
    else:
        exec(compile(payload, "<loky>", "exec"), {"__name__": "__main__"})
    # Both paths call sys.exit of their own; this is the backstop for a
    # future one that returns instead, because falling through to the
    # command line here would run a model inside a worker process.
    raise SystemExit(0)


def windows_worker_command_line(
    pipe_handle: int, parent_pid: int, executable: Optional[str] = None
) -> List[str]:
    """loky's own ``-c`` command line for a worker, spelled out.

    This is what ``popen_loky_win32.get_command_line`` returns when
    ``sys.frozen`` is unset, minus ``_args_from_interpreter_flags()``:
    those describe how a Python interpreter was started and mean nothing
    to a bundle. ``--multiprocessing-fork`` stays last because loky's own
    ``main`` asserts ``is_forking(sys.argv)``, which reads ``argv[1]``
    after `serve_if_worker` has handed the payload its arguments.

    ``parent_pid`` is carried through, which is the half the frozen branch
    loses: without it the child duplicates the pipe handle from its own
    handle table rather than the parent's.
    """
    return [
        sys.executable if executable is None else executable,
        "-c",
        f"from {WIN32_POPEN} import main; "
        f"main(pipe_handle={int(pipe_handle)}, parent_pid={int(parent_pid)})",
        FORK_FLAG,
    ]


def install_worker_command_line() -> None:
    """Take loky's frozen Windows branch out of use, in the parent.

    Call it once in ``main()``, before any pool is created. It is inert
    unless the program is a frozen build on Windows, so a normal install
    and every other platform keep loky exactly as it ships.

    Only ``get_command_line`` is replaced. ``spawn.WINEXE`` is deliberately
    left alone: it still reads ``sys.frozen`` and that is what keeps
    ``init_main_from_path`` out of the preparation data, which a bundle has
    no use for. Faking ``sys.frozen`` instead of patching here would undo
    that and send the worker looking for a source file.
    """
    if not is_frozen() or sys.platform != "win32":
        return
    import importlib

    popen = importlib.import_module(WIN32_POPEN)

    def get_command_line(pipe_handle, parent_pid, **kwds):
        return windows_worker_command_line(pipe_handle, parent_pid)

    popen.get_command_line = get_command_line
