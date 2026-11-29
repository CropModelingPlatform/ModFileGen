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
from string import ascii_letters
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

from modfilegen.Importer.provenance import Origin, Sourced, sourced

__all__ = [
    "MISSING",
    "SLACK_FOR_EXTENSION",
    "JOINED_NAMES",
    "OPENERS",
    "PLUMBING",
    "has_number",
    "is_blank",
    "is_comment",
    "without_inline_comment",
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

#: Characters that are file plumbing rather than content. 0x1A is the DOS
#: end-of-file marker, and 257 of the 300 X files of ``dssat-csm-data``
#: carry it -- read as data it became a line of its own, and the level
#: number of that line could not be parsed.
PLUMBING = "\x1a\x00"

_TOKEN = re.compile(r"\S+")

#: Two or more dots inside a header token join two names: ``CHT..CHNAME``
#: is CHT and CHNAME, which 60 of the corpus's X files write that way.
_JOINED = re.compile(r"\.{2,}")

#: A whitespace-delimited ``!`` starts a trailing comment, on a ruler and
#: on a data line alike. Two files of the corpus annotate a soil analysis
#: that way, with eight extra columns of alternative organic carbon.
_INLINE_COMMENT = re.compile(r"\s!(\s|$)")

#: What opens a section. ``*`` everywhere, and ``$`` in a weather title --
#: 99 of the 1049 weather files write ``$WEATHER DATA :`` instead of
#: ``*WEATHER DATA :``, and a reader that accepted only ``*`` found no
#: section in them at all, so 26 stations came back with no header and
#: 157 000 daily rows were lost.
OPENERS = ("*", "$")

#: The one column name in DSSAT that holds a space, so a tokeniser splits
#: it in two: ``@SITE COUNTRY LAT LONG SCS FAMILY`` of a ``.SOL``. The pair
#: is merged back, keeping the span of both, which is what its value --
#: ``Typic Eutrudox`` -- occupies.
JOINED_NAMES = (("SCS", "FAMILY"),)


def is_blank(line: str) -> bool:
    """Whether a line holds nothing a reader should see.

    Blank, or only file plumbing: a lone ``0x1A`` is how DOS marked the
    end of a text file, and most of the corpus still carries one.
    """
    return not line.strip().strip(PLUMBING).strip()


def _number_token(token: str) -> Optional[float]:
    """One token as a number, tolerating a trailing flag letter.

    The corpus writes ``-99m`` for a missing rainfall, ``50.0N`` for a
    latitude and ``0.4r`` for a dew point: a value with a unit or a
    hemisphere stuck to it. Over the weather files that one habit accounts
    for about eleven thousand cells, so it is read rather than refused.
    Only *trailing* letters are stripped -- ``WSW`` is not a number.
    """
    text = token.strip().rstrip(ascii_letters)
    try:
        return float(text)
    except ValueError:
        return None


def is_absent(raw: Optional[str]) -> bool:
    """Whether a field says nothing: blank, or the ``-99`` marker.

    ``-99``, ``-99.0``, ``-99.`` and ``-99m`` all occur in the corpus, so
    the marker is recognised numerically rather than by its spelling.
    """
    if raw is None:
        return True
    text = raw.strip().strip(PLUMBING).strip()
    if not text:
        return True
    tokens = text.split()
    if len(tokens) == 1:
        number = _number_token(tokens[0])
        return number == -99.0 if number is not None else tokens[0] == MISSING
    return False


def has_number(raw: Optional[str]) -> bool:
    """Whether a field holds anything a reader can take as a number.

    Tells "it said nothing usable" from "it said something I cannot read".
    ``'m  -99'`` is the first: ``-99m`` overflows its six characters and
    the stray ``m`` lands at the head of the next field, so the number is
    there and means *not measured*. ``'FROM HIGH PLAINS'`` is the second,
    and worth reporting.
    """
    if raw is None:
        return False
    return any(
        _number_token(token) is not None
        for token in raw.strip().strip(PLUMBING).split()
    )


def as_number(raw: Optional[str], first: bool = False) -> Optional[float]:
    """A field as a number, or ``None`` when it says nothing.

    A right-aligned numeric field holds exactly one token and this is
    then unremarkable. It matters when a neighbour has spilled into the
    span, which happens in both directions and is why ``first`` exists:

    * **Text before the number.** A ``TNAME`` written without padding dots
      is narrower in the header than in the data, so the span of the
      column after it begins inside the name and held
      ``'Russet Burbank       1'``. The number is the **last** token.
    * **Text after the number.** The last column of a ruler runs to the
      end of the line, so a trailing note lands in it:
      ``' -99   Wind data from Ames 8 WSW'``. The number is the **first**
      token, and ``8`` is part of a sentence.

    ``-99`` in any of its spellings reads as absent here as well, so a
    caller never has to test for it.
    """
    if raw is None:
        return None
    tokens = raw.strip().strip(PLUMBING).split()
    numbers = [
        number for number in (_number_token(token) for token in tokens)
        if number is not None
    ]
    if not numbers:
        return None
    value = numbers[0] if first else numbers[-1]
    return None if value == -99.0 else value


def as_integer(raw: Optional[str], first: bool = False) -> Optional[int]:
    value = as_number(raw, first=first)
    return None if value is None else int(value)


def as_text(raw: Optional[str]) -> Optional[str]:
    """A field as text, or ``None`` when it says nothing.

    ``-99`` is absent here too: DSSAT writes it in text columns as well,
    and an experiment named ``-99`` is an unnamed experiment.
    """
    if is_absent(raw):
        return None
    return raw.strip()


#: How much blank header there must be after a name before its field may
#: be extended past it. ``ID_SOIL    FLNAME`` has four and needs the
#: extension; ``@N R`` has one and must not have it, because ``R`` is a
#: rotation component that reaches 10 in a sequence and borrows ``N``'s
#: trailing space. Two is the other case to exclude: ``  PPOP  PPOE`` are
#: right-aligned neighbours whose values can fill their fields.
SLACK_FOR_EXTENSION = 3


@dataclass(frozen=True)
class Column:
    """One column of a ruler: its name and the span of its field.

    ``end`` is ``None`` for the last column, whose field runs to the end of
    the line -- a name column is left-aligned and routinely longer than the
    header that introduces it.

    ``slack`` is the blank header between this name and the next, which is
    what says whether the field may be extended past where the header
    stops. See :data:`SLACK_FOR_EXTENSION`.
    """

    name: str
    start: int
    end: Optional[int]
    slack: int = 0

    @property
    def extendable(self) -> bool:
        return self.end is None or self.slack >= SLACK_FOR_EXTENSION

    def slice(self, line: str) -> str:
        """The field of ``line``, extended if it would end mid-value.

        The ruler rule -- a field ends where its name ends -- holds for a
        right-aligned column, which is most of them. It fails for a wide
        **left-aligned** text column whose name is shorter than its field,
        and ``*FIELDS`` has one in every file of the corpus::

            @L ID_FIELD WSTA....  ...  SLDP  ID_SOIL    FLNAME
             1 BRPI0001 BRPI0201  ...   120  BRPI020001 RAINFED EXPERIMENT

        ``ID_SOIL`` is seven characters of header over ten of value, so
        the span stopped inside ``BRPI020002`` and read ``BRPI020``. The
        repair is the one a person makes reading the file: when the field
        ends in the middle of a run of non-space characters, take the
        whole run. ``WSTA....`` shows DSSAT doing this deliberately with
        padding dots where it remembered to.
        """
        if self.end is None:
            return line[self.start:]
        end = self.end
        while self.extendable and end < len(line) and \
                not line[end].isspace() and (
                    end > self.start and not line[end - 1].isspace()
                ):
            end += 1
        return line[self.start:end]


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
        header = without_inline_comment(header)
        tokens = list(_TOKEN.finditer(header))
        # (name, where its own text ends) for every name the header holds.
        named: List[Tuple[str, int]] = []
        for index, token in enumerate(tokens):
            word = token.group()
            if index == 0:
                # '@P' names a column, a bare '@' does not: the first line
                # of *FIELDS numbers its levels, the PAREA line does not.
                word = word.lstrip("@")
                if not word:
                    continue
            offset = token.start() + (len(token.group()) - len(word))
            # 'TNAME....................' is TNAME, padded to its width;
            # the second ruler of *FIELDS pads on the left instead,
            # '...........XCRD', because its values are right-aligned; and
            # 'CHT..CHNAME' is two names joined by the padding between
            # them.
            parts = [
                part.strip(".") for part in _JOINED.split(word)
                if part.strip(".")
            ]
            if not parts:
                named.append((word, token.end()))
                continue
            cursor = 0
            for index_in_word, part in enumerate(parts):
                start_in_word = word.index(part, cursor)
                cursor = start_in_word + len(part)
                # The padding belongs to the name it pads, so the last
                # name of a token keeps the token's whole extent -- which
                # is the point of 'TNAME....................'. Only an
                # earlier name of a joined token ends at its own text.
                last = index_in_word == len(parts) - 1
                named.append((part, token.end() if last else offset + cursor))
        for first, second in JOINED_NAMES:
            for index in range(len(named) - 1):
                if named[index][0] == first and named[index + 1][0] == second:
                    named[index:index + 2] = [
                        (f"{first} {second}", named[index + 1][1])
                    ]
                    break
        columns: List[Column] = []
        for index, (name, ends) in enumerate(named):
            start = 0 if index == 0 else named[index - 1][1]
            last = index == len(named) - 1
            end = None if last else ends
            # The blank header before the next name, which decides whether
            # this field may reach past where its own name stops.
            slack = 0
            if not last:
                following = header[ends:]
                slack = len(following) - len(following.lstrip())
            columns.append(
                Column(name=name, start=start, end=end, slack=slack)
            )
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
        """Every column of ``line``, as raw text.

        Walked in order with a cursor, because a field that had to be
        extended past the end of its header -- see :meth:`Column.slice` --
        moves where the next one begins. Reading each column independently
        gave ``ID_SOIL`` its ten characters and then started ``FLNAME``
        three characters too early, so the field name came out as
        ``002 IRRIGATED EXPERIMENT``.
        """
        found: Dict[str, str] = {}
        cursor = 0
        for index, column in enumerate(self.columns):
            start = max(column.start, cursor)
            if column.end is None:
                found[column.name] = line[start:]
                cursor = len(line)
                continue
            end = max(column.end, start)
            while column.extendable and end < len(line) and \
                    not line[end].isspace() and (
                        end > start and not line[end - 1].isspace()
                    ):
                end += 1
            found[column.name] = line[start:end]
            cursor = end
        return found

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
        self.ruler.column(column)      # refuses an unknown name
        return self.ruler.raw(self.line)[column]

    def _read(self, column: str, convert) -> Sourced:
        raw = self.raw(column)
        return sourced(convert(raw), raw, self.origin(column))

    def _is_last(self, column: str) -> bool:
        """Whether ``column`` is the one whose field runs to the line end.

        Which decides where a number is, when something else shares the
        span: before it everywhere else, after it here. See
        :func:`as_number`.
        """
        return bool(self.ruler.columns) and \
            self.ruler.columns[-1].name == column

    def number_of(self, column: str) -> Sourced:
        """The column as a number, ``None`` when it says nothing."""
        last = self._is_last(column)
        return self._read(column, lambda raw: as_number(raw, first=last))

    def integer_of(self, column: str) -> Sourced:
        last = self._is_last(column)
        return self._read(column, lambda raw: as_integer(raw, first=last))

    def text_of(self, column: str) -> Sourced:
        """The column as text.

        Dates and codes come through here: ``02072`` is a ``yyddd`` whose
        leading zero carries meaning, and ``IB0171`` is a cultivar.
        Reading either as a number would lose the file's own spelling.
        """
        return self._read(column, as_text)

    def present(self) -> Tuple[str, ...]:
        """The columns of this line that say something."""
        raw = self.ruler.raw(self.line)
        return tuple(
            column.name for column in self.ruler.columns
            if not is_absent(raw[column.name])
        )

    def fields(self, columns: Optional[Sequence[str]] = None) -> Dict[str, Sourced]:
        """Every column as text, which is what a generic section needs.

        A parser that knows a column is a number re-reads that one with
        :meth:`number_of`; most columns of most sections are codes, names
        or dates where the file's own text is the value.
        """
        wanted = self.ruler.names if columns is None else columns
        return {name: self.text_of(name) for name in wanted}


def without_inline_comment(line: str) -> str:
    """``line`` up to a trailing ``!`` comment, if it has one.

    ``@A  SABL ... SASC  !  92%  90% 88% ...`` annotates a soil analysis
    with alternatives, on the ruler and on the data line both. Read as
    columns, the annotation became eight more of them. A ``!`` only starts
    a comment when whitespace precedes it, so a value or a name that
    contains one is untouched.
    """
    found = _INLINE_COMMENT.search(line)
    return line if found is None else line[:found.start()]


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
            elif not is_blank(text) and found:
                found[-1][1].append((number, without_inline_comment(text)))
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
        if line.startswith(OPENERS):
            if name is not None:
                yield Section(name=name, number=number, lines=tuple(held))
            name = _section_name(line)
            number = index
            held = [(index, line)]
        elif name is not None:
            held.append((index, line))
    if name is not None:
        yield Section(name=name, number=number, lines=tuple(held))
