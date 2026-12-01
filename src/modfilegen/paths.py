"""Reading simulation identifiers out of a USM directory path.

The converters locate a simulation by position in the path they are handed:
``<temp>/<idsim>/<idPoint>/<year>``, with the identifier at ``parts[-3]``.

They used to split on ``os.sep``. On Windows that is a backslash, so a path
written with forward slashes -- which Python, pathlib, every notebook and
every test accept -- split into a single element and the lookup raised
``IndexError: list index out of range``.

``PurePath.parts`` reads both separators on Windows and the POSIX one
elsewhere, and keeps the same component count as the old split for the
absolute and relative paths the converters are given, so the negative
indices they use are unchanged.

One difference is deliberate: a trailing separator no longer yields a final
empty component. ``"a/b/"`` gives ``("a", "b")`` where the split gave
``["a", "b", ""]``.
"""

import re

from pathlib import PurePath

__all__ = ["path_parts", "shell_ate_the_separators", "check_arguments"]


def path_parts(directory_path):
    """The components of ``directory_path``, whatever separator it uses."""
    return PurePath(directory_path).parts


# --- a path the shell damaged before Python saw it ------------------------

#: A drive letter followed by anything that is not a separator:
#: ``C:Usersmidout``. On Windows that is a legal *drive-relative* path, so
#: nothing refuses it and the files land on drive C: beside whatever the
#: current directory happens to be -- which is the whole damage.
_DRIVE_WITHOUT_SEPARATOR = re.compile(r"^[A-Za-z]:[^\\/]")


def shell_ate_the_separators(value):
    r"""Why ``value`` cannot be the path that was typed, or ``None``.

    Git Bash, MSYS and every Unix shell treat ``\`` as an escape
    character, so ``C:\Users\mid\out`` reaches Python as
    ``C:Usersmidout``: the separators are gone before ``sys.argv`` exists
    and no amount of care here can put them back. What can be done is to
    say so, instead of writing the output somewhere the student will not
    find it -- which is what happened to the first person to install this
    from Git Bash.
    """
    text = str(value)
    if not _DRIVE_WITHOUT_SEPARATOR.match(text):
        return None
    drive = text[:2]
    return (
        f"{text!r} looks like a Windows path whose separators the shell"
        f" removed: a backslash escapes the next character in Git Bash and"
        f" in every Unix shell, so {drive}\\Users\\... arrives as"
        f" {drive}Users... and the output lands somewhere else.\n"
        f"  Quote the path:     '{drive}\\Users\\...'\n"
        f"  or use slashes:     {drive}/Users/...\n"
        f"  or the shell's own: /{drive[0].lower()}/Users/..."
    )


def check_arguments(parsed):
    """``(option, reason)`` for every parsed value the shell damaged.

    Every value is checked rather than a list of the options that hold
    paths: no option of any command legitimately takes a drive letter
    followed by no separator, and a list is a thing to forget the next
    time an option is added.
    """
    problems = []
    for name, value in sorted(vars(parsed).items()):
        candidates = value if isinstance(value, (list, tuple)) else [value]
        for candidate in candidates:
            if not isinstance(candidate, (str, PurePath)):
                continue
            reason = shell_ate_the_separators(candidate)
            if reason is not None:
                problems.append((name.replace("_", "-"), reason))
    return problems
