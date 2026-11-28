"""Reading a DSSAT text file by its own ruler, not by hard-coded offsets.

Every DSSAT input file has the same shape: sections introduced by
``*NAME``, each holding one or more header lines starting with ``@`` and the
data lines that follow them. **The ``@`` line is the column layout.** It
names each column and, by where the name ends, says where the column's
field ends -- because the header is right-aligned over its own fields.

So the layout is read rather than written down. A hard-coded offset is how
a file with a shifted column becomes a silently wrong number, which is the
one failure this whole import exists to make impossible; and it is not
hypothetical, because the corpus is not uniform. Of its 1049 weather
files, some carry four daily columns and some carry ten.

Three pieces:

* :class:`Ruler` -- a parsed ``@`` line: the columns and their spans.
* :class:`Record` -- one data line read against a ruler, handing out
  :class:`~modfilegen.Importer.provenance.Sourced` values that already know
  which file, line and column they came from.
* :func:`sections` -- the ``*NAME`` blocks of a file, with their line
  numbers, so a section parser never counts lines itself.

The ``-99`` convention lives here too: DSSAT writes it for "not measured",
and so this layer reports it as absent, exactly like a blank field. A
caller that needs to tell the two apart still has the raw text on the
``Sourced``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

from modfilegen.Importer.provenance import Origin, Sourced, sourced

__all__ = [
    "MISSING",
    "is_comment",
    "Column",
    "Ruler",
    "Record",
    "Section",
    "sections",
    "is_absent",
    "as_number",
    "as_integer",
    "as_text",
]

#: What DSSAT writes where nothing was measured.
MISSING = "-99"

_TOKEN = re.compile(r"\S+")


def is_absent(raw: Optional[str]) -> bool:
    """Whether a field says nothing: blank, or the ``-99`` marker.

    ``-99``, ``-99.0`` and ``-99.`` all occur in the corpus, so the marker
    is recognised numerically rather than by its spelling.
    """
    if raw is None:
        return True
    text = raw.strip()
    if not text:
        return True
    try:
        return float(text) == -99.0
    except ValueError:
        return text == MISSING


def as_number(raw: Optional[str]) -> Optional[float]:
    """A field as a number, or ``None`` when it says nothing."""
    if is_absent(raw):
        return None
    return float(raw.strip())


def as_integer(raw: Optional[str]) -> Optional[int]:
    if is_absent(raw):
        return None
    return int(float(raw.strip()))


def as_text(raw: Optional[str]) -> Optional[str]:
    """A field as text, or ``None`` when it says nothing.

    ``-99`` is absent here too: DSSAT writes it in text columns as well,
    and an experiment named ``-99`` is an unnamed experiment.
    """
    if is_absent(raw):
        return None
    return raw.strip()


@dataclass(frozen=True)
class Column:
    """One column of a ruler: its name and the span of its field.

    ``end`` is ``None`` for the last column, whose field runs to the end of
    the line -- a name column is left-aligned and routinely longer than the
    header that introduces it.
    """

    name: str
    start: int
    end: Optional[int]

    def slice(self, line: str) -> str:
        return line[self.start:] if self.end is None else line[self.start:self.end]


@dataclass(frozen=True)
class Ruler:
    """A parsed ``@`` header line.

    Built by :meth:`from_header`. The rule it applies: a column's field
    ends where its name ends, and begins where the previous name ended.
    DSSAT right-aligns both the numbers and the header over the same
    fields, which is what makes that work -- and ``TNAME....................``
    shows the intent explicitly, the dots being padding to the field's
    width.
    """

    columns: Tuple[Column, ...]
    line: int = 0
    text: str = ""

    @classmethod
    def from_header(cls, header: str, line: int = 0) -> "Ruler":
        if not header.lstrip().startswith("@"):
            raise ValueError(
                f"not a ruler, a ruler starts with '@': {header!r}"
            )
        tokens = list(_TOKEN.finditer(header))
        columns: List[Column] = []
        for index, token in enumerate(tokens):
            word = token.group()
            start = 0 if index == 0 else tokens[index - 1].end()
            end = None if index == len(tokens) - 1 else token.end()
            if index == 0:
                # '@P' names a column, a bare '@' does not: the first line
                # of *FIELDS numbers its levels, the PAREA line does not.
                word = word.lstrip("@")
                if not word:
                    continue
            # 'TNAME....................' is TNAME, padded to its width.
            name = word.rstrip(".")
            columns.append(Column(name=name or word, start=start, end=end))
        return cls(columns=tuple(columns), line=line, text=header)

    @property
    def names(self) -> Tuple[str, ...]:
        return tuple(column.name for column in self.columns)

    def __contains__(self, name: str) -> bool:
        return name in self.names

    def column(self, name: str) -> Column:
        for column in self.columns:
            if column.name == name:
                return column
        raise KeyError(
            f"{name!r} is not a column of this ruler; it has {list(self.names)}"
        )

    def raw(self, line: str) -> Dict[str, str]:
        """Every column of ``line``, as raw text."""
        return {column.name: column.slice(line) for column in self.columns}

    def read(
        self,
        line: str,
        file: str,
        number: int,
        section: Optional[str] = None,
        level: Optional[int] = None,
    ) -> "Record":
        return Record(
            ruler=self, line=line, file=file, number=number,
            section=section, level=level,
        )


@dataclass(frozen=True)
class Record:
    """One data line, read against its ruler.

    Hands out :class:`~modfilegen.Importer.provenance.Sourced` values, so a
    section parser never builds an :class:`~modfilegen.Importer.provenance.Origin`
    itself and no value can reach the database without one.
    """

    ruler: Ruler
    line: str
    file: str
    number: int
    section: Optional[str] = None
    level: Optional[int] = None

    def origin(self, column: str) -> Origin:
        return Origin(
            file=self.file, line=self.number, section=self.section,
            column=column, level=self.level,
        )

    def raw(self, column: str) -> str:
        return self.ruler.column(column).slice(self.line)

    def _read(self, column: str, convert) -> Sourced:
        raw = self.raw(column)
        return sourced(convert(raw), raw, self.origin(column))

    def number_of(self, column: str) -> Sourced:
        """The column as a number, ``None`` when it says nothing."""
        return self._read(column, as_number)

    def integer_of(self, column: str) -> Sourced:
        return self._read(column, as_integer)

    def text_of(self, column: str) -> Sourced:
        """The column as text.

        Dates and codes come through here: ``02072`` is a ``yyddd`` whose
        leading zero carries meaning, and ``IB0171`` is a cultivar.
        Reading either as a number would lose the file's own spelling.
        """
        return self._read(column, as_text)

    def present(self) -> Tuple[str, ...]:
        """The columns of this line that say something."""
        return tuple(
            column.name for column in self.ruler.columns
            if not is_absent(column.slice(self.line))
        )

    def fields(self, columns: Optional[Sequence[str]] = None) -> Dict[str, Sourced]:
        """Every column as text, which is what a generic section needs.

        A parser that knows a column is a number re-reads that one with
        :meth:`number_of`; most columns of most sections are codes, names
        or dates where the file's own text is the value.
        """
        wanted = self.ruler.names if columns is None else columns
        return {name: self.text_of(name) for name in wanted}


def is_comment(line: str) -> bool:
    """Whether a line is a DSSAT comment, and so not data.

    ``!`` in the first column comments a line out. The corpus is full of
    them -- 514 lines over 82 of the 300 X files -- and they are usually a
    commented-out *alternative* to the data beside them: the same soil
    analysis with different organic carbon, the same treatment list before
    an edit. Reading one as data is worse than reading nothing, because
    the ``!`` shifts every field by one character, so the values come out
    plausible and wrong. That is exactly how it was found: a span that
    should have held one number held ``'1    2'``.

    Only the first column counts; the corpus has no indented ``!``.
    """
    return line.startswith("!")


@dataclass(frozen=True)
class Section:
    """One ``*NAME`` block of a file, with the lines it holds.

    ``lines`` are ``(number, text)`` pairs, numbered from 1 as an editor
    counts them, so a message can point at the file.
    """

    name: str
    number: int
    lines: Tuple[Tuple[int, str], ...]

    def rulers(self) -> Tuple[Ruler, ...]:
        """The ``@`` lines of this section, in order.

        A section may have several: ``*SOIL ANALYSIS`` numbers its levels
        on one and lists its layers on the next, and ``*FIELDS`` has one
        ruler for the soil and station and another for the coordinates.
        """
        return tuple(
            Ruler.from_header(text, line=number)
            for number, text in self.lines
            if text.lstrip().startswith("@") and not is_comment(text)
        )

    def blocks(self) -> Tuple[Tuple[Ruler, Tuple[Tuple[int, str], ...]], ...]:
        """Each ruler of this section with the data lines that follow it."""
        found: List[Tuple[Ruler, List[Tuple[int, str]]]] = []
        for number, text in self.lines:
            if is_comment(text):
                continue
            if text.lstrip().startswith("@"):
                found.append((Ruler.from_header(text, line=number), []))
            elif text.strip() and found:
                found[-1][1].append((number, text))
        return tuple((ruler, tuple(rows)) for ruler, rows in found)


def _section_name(line: str) -> str:
    """The name of a ``*`` line, without what DSSAT writes after it.

    Two things follow a section name in the corpus and are not part of it:
    a colon and a title, as in ``*EXP.DETAILS: BRPI0202MZ MAIZE ...``, and
    a run of spaces followed by a comment, as in ``*TREATMENTS
    -------------FACTOR LEVELS------------``. A name's own words are
    separated by one space -- ``*RESIDUES AND ORGANIC FERTILIZER`` -- so
    two or more spaces end it.
    """
    name = line[1:].split(":")[0]
    bare = re.split(r"\s{2,}", name.strip())[0].strip()
    # The ``*`` is kept, because it is how the file writes the name and how
    # ``Level.SECTION`` declares it -- so a parser can match the two
    # directly, and the coverage report names a section the way a reader
    # will search for it.
    return "*" + bare


def sections(text: str) -> Iterator[Section]:
    """The ``*NAME`` blocks of a DSSAT file, in order.

    The first line of an X file is ``*EXP.DETAILS: ...``, which is a title
    and not a section; it is yielded all the same, under that name, because
    the code it carries is data the import needs.
    """
    name: Optional[str] = None
    number = 0
    held: List[Tuple[int, str]] = []
    for index, line in enumerate(text.splitlines(), start=1):
        if is_comment(line):
            continue
        if line.startswith("*"):
            if name is not None:
                yield Section(name=name, number=number, lines=tuple(held))
            name = _section_name(line)
            number = index
            held = [(index, line)]
        elif name is not None:
            held.append((index, line))
    if name is not None:
        yield Section(name=name, number=number, lines=tuple(held))
