"""One parser per X-file section, found by its header.

A registry, so that **adding a section is a new entry rather than an edit
to a shared branch**: two people add two sections and never touch the same
line. The default parser handles every section whose shape is "a numbered
level per row", which is most of them; a section that needs more -- one
with sub-rows, or two rulers -- registers its own.

The contract is narrow on purpose. A parser is given a
:class:`~modfilegen.Importer.DssatImporter.fixed_format.Section` and the
file name, and returns the levels it found, keyed by their level number.
It reads; it does not judge, convert or map.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Mapping, Optional, Tuple, Type

from modfilegen.Importer.DssatImporter import experiment as ex
from modfilegen.Importer.DssatImporter import fixed_format as ff

__all__ = [
    "PARSERS",
    "register",
    "parser_for",
    "parse_levels",
    "parse_general",
    "parse_treatments",
    "parse_with_sub_rows",
    "LEVEL_CLASSES",
]

#: ``{section name: parser}``. Populated by :func:`register`.
PARSERS: Dict[str, Callable] = {}

#: The sections of a soil or weather file, which ``solfile.py`` and
#: ``wthfile.py`` read with layouts of their own: a ``.SOL`` profile is
#: introduced by a ``*`` line that is itself data and has no ruler, and a
#: ``.WTH`` has one header and then a year of rows. Neither goes through
#: this registry.
NOT_X_FILE = ("*SOILS", "@ INSI")

#: ``{section name: Level subclass}`` for the X file, derived from the IR
#: so that the two cannot disagree about what a section is called.
LEVEL_CLASSES: Dict[str, Type[ex.Level]] = {
    klass.SECTION: klass
    for klass in vars(ex).values()
    if isinstance(klass, type)
    and issubclass(klass, ex.Level)
    and klass is not ex.Level
    and klass.SECTION
    and klass.SECTION not in NOT_X_FILE
}


def register(section: str) -> Callable:
    """Register the parser of ``section``, named as the file writes it."""

    def keep(parser: Callable) -> Callable:
        if section in PARSERS:
            raise ValueError(
                f"{section} already has a parser, {PARSERS[section].__name__};"
                " a section has one"
            )
        PARSERS[section] = parser
        return parser

    return keep


def parser_for(section: str) -> Callable:
    """The parser of ``section``, falling back to the numbered-level one.

    A section with no parser of its own is not an error: most sections are
    a numbered level per row, and :func:`parse_levels` reads any of them
    from its ruler. A section with no :class:`Level` class *is* an error,
    and is raised there.
    """
    return PARSERS.get(section, parse_levels)


def _level_class(section: str) -> Type[ex.Level]:
    try:
        return LEVEL_CLASSES[section]
    except KeyError:
        raise KeyError(
            f"{section} has no Level class in experiment.py, so its columns"
            " are undeclared and nothing can say what became of them."
            f" Known sections: {sorted(LEVEL_CLASSES)}"
        ) from None


def _data_columns(ruler: ff.Ruler, klass: Type[ex.Level]) -> Tuple[str, ...]:
    """The columns of a ruler that carry a value.

    The first column is the level number -- ``@P`` for planting, ``@C``
    for cultivars, ``@A`` for a soil analysis -- and it is structure, not
    data: it is already
    :attr:`~modfilegen.Importer.DssatImporter.experiment.Level.number`, and
    holding it twice would let the two disagree. So it is not declared in
    ``COLUMNS`` and not counted as a value, unless a class declares it on
    purpose, as :class:`Treatment` declares ``N`` beside its ``R``, ``O``
    and ``C`` flags.
    """
    first = ruler.columns[0].name
    return tuple(
        name for name in ruler.names
        if name != first or name in klass.COLUMNS
    )


def _fields_of(record: ff.Record, klass: Type[ex.Level]) -> Dict[str, object]:
    """Every declared column of a line, as text, keyed by its own name."""
    return {
        name: record.text_of(name)
        for name in _data_columns(record.ruler, klass)
        if name in klass.COLUMNS
    }


def _level_number(record: ff.Record, ruler: ff.Ruler) -> int:
    """The level number of a row: the first column, which names it.

    ``@P`` numbers the planting levels, ``@C`` the initial conditions,
    ``@N`` the treatments. A section whose first column is not a number --
    there is none in the corpus -- would come back as level 1.
    """
    first = ruler.columns[0].name
    value = record.integer_of(first).value
    return 1 if value is None else value


def parse_levels(
    section: ff.Section, file: str
) -> Mapping[int, ex.Level]:
    """A section of numbered levels, one per row. The common case.

    Several rulers are merged by level number, which is what ``*FIELDS``
    needs: its second ruler carries the coordinates of the same ``L``.
    """
    klass = _level_class(section.name)
    found: Dict[int, Dict[str, object]] = {}
    extra: Dict[int, List[ex.Level]] = {}
    unknown: Dict[str, int] = {}
    for ruler, rows in section.blocks():
        seen_on_this_ruler: set = set()
        for number, line in rows:
            record = ruler.read(line, file, number, section.name)
            level = _level_number(record, ruler)
            record = ruler.read(line, file, number, section.name, level)
            for name in _data_columns(ruler, klass):
                if name not in klass.COLUMNS:
                    unknown.setdefault(name, number)
            fields = _fields_of(record, klass)
            if level in seen_on_this_ruler:
                # The level number repeats on one ruler, so the section is
                # a *list* of operations and not a set of levels:
                # *FERTILIZERS writes one row per application, all under
                # F = 1. Merging them lost every application but the last
                # -- two nitrogen applications became one, and the round
                # trip caught it as NICM 70 against 50.
                extra.setdefault(level, []).append(
                    klass(number=level, fields=fields)
                )
            else:
                seen_on_this_ruler.add(level)
                found.setdefault(level, {}).update(fields)
        del seen_on_this_ruler
    if unknown:
        raise KeyError(
            f"{section.name} of {file} has columns {sorted(unknown)} that"
            f" {klass.__name__} does not declare, so nothing could say what"
            " became of them. Add them to COLUMNS."
        )
    return {
        level: klass(
            number=level, fields=fields, rows=tuple(extra.get(level, ())),
        )
        for level, fields in sorted(found.items())
    }


@register("*GENERAL")
def parse_general(section: ff.Section, file: str) -> Mapping[int, ex.Level]:
    """``*GENERAL``, which is not a section of levels at all.

    It is a sequence of named blocks -- ``@PEOPLE``, ``@ADDRESS``,
    ``@SITE``, ``@NOTES`` -- whose content is the free text on the lines
    below, plus one ordinary ruler for the plot geometry. Nothing in it
    enters the simulation and all of it is what makes a simulation
    citable, so it is kept verbatim.
    """
    klass = ex.GeneralInformation
    fields: Dict[str, object] = {}
    label: Optional[str] = None
    held: list = []
    first_line = section.number

    def close() -> None:
        if label and label in klass.COLUMNS:
            text = "\n".join(held).strip()
            if text:
                fields[label] = ff.sourced(
                    text, text,
                    ff.Origin(file, first_line, section.name, label),
                )

    for number, line in section.lines:
        if line.startswith(ff.OPENERS):
            continue
        if line.lstrip().startswith("@"):
            ruler = ff.Ruler.from_header(line, number)
            if len(ruler.columns) > 1:
                # The PAREA line: an ordinary ruler.
                close()
                label, held = None, []
                for row_number, row in section.lines:
                    if row_number <= number or row.lstrip().startswith("@"):
                        continue
                    if not row.strip():
                        continue
                    record = ruler.read(row, file, row_number, section.name)
                    fields.update(_fields_of(record, klass))
                    break
                continue
            close()
            label = ruler.names[0] if ruler.names else None
            held = []
            first_line = number
        elif label is not None:
            held.append(line.rstrip())
    close()
    return {1: klass(number=1, fields=fields)}


@register("*TREATMENTS")
def parse_treatments(section: ff.Section, file: str) -> Mapping[int, ex.Level]:
    """``*TREATMENTS``: the vector of pointers, read as integers.

    The only section whose columns are read as numbers rather than text,
    because they are pointers: the mapping compares them, and ``0`` means
    "no level" while ``"0"`` would merely be a string.
    """
    found: Dict[int, ex.Treatment] = {}
    for ruler, rows in section.blocks():
        for index, (number, line) in enumerate(rows, start=1):
            record = ruler.read(line, file, number, section.name)
            level = _level_number(record, ruler)
            record = ruler.read(line, file, number, section.name, level)
            fields: Dict[str, object] = {}
            for name in ruler.names:
                if name not in ex.Treatment.COLUMNS:
                    raise KeyError(
                        f"*TREATMENTS of {file} line {number} has a column"
                        f" {name!r} that Treatment does not declare"
                    )
                if name in ex.Treatment.POINTERS or name in ("N", "R", "O", "C"):
                    fields[name] = record.integer_of(name)
                else:
                    fields[name] = record.text_of(name)
            # Keyed by the row's place in the file, not by its treatment
            # number: a sequence experiment repeats N for every component
            # of the rotation and numbers them in R, so keying on N kept
            # the last component and lost the rotation -- nine seasons of
            # MSKB8901 became one.
            found[index] = ex.Treatment(number=level, fields=fields)
    return found


@register("*SIMULATION CONTROLS")
def parse_simulation_controls(
    section: ff.Section, file: str
) -> Mapping[int, ex.Level]:
    """``*SIMULATION CONTROLS``: six labelled sub-blocks as one level.

    DSSAT numbers them together -- ``SM`` in the treatment vector -- and
    each sub-block has a ruler of its own whose **second** column is the
    block's label rather than a value::

        @N GENERAL     NYERS NREPS START SDATE RSEED SNAME... SMODEL
         1 GE              1     1     S 02060  2150 2002 Maize...

    ``GENERAL`` names the block and ``GE`` repeats it on the data line.
    Both are structure, like the level number, so neither is a value. The
    ``@  AUTOMATIC MANAGEMENT`` banner is a ruler with no rows under it
    and contributes nothing.
    """
    klass = ex.SimulationControlLevel
    found: Dict[int, Dict[str, object]] = {}
    unknown: Dict[str, int] = {}
    for ruler, rows in section.blocks():
        if not rows or len(ruler.columns) < 3:
            continue
        label = ruler.columns[1].name
        for number, line in rows:
            record = ruler.read(line, file, number, section.name)
            level = _level_number(record, ruler)
            record = ruler.read(line, file, number, section.name, level)
            for name in ruler.names[2:]:
                if name not in klass.COLUMNS:
                    unknown.setdefault(name, number)
            found.setdefault(level, {}).update({
                name: record.text_of(name)
                for name in ruler.names[2:]
                if name in klass.COLUMNS
            })
        del label
    if unknown:
        raise KeyError(
            f"*SIMULATION CONTROLS of {file} has columns {sorted(unknown)}"
            f" that SimulationControlLevel does not declare"
        )
    return {
        level: klass(number=level, fields=fields)
        for level, fields in sorted(found.items())
    }


def parse_with_sub_rows(
    section: ff.Section, file: str
) -> Mapping[int, ex.Level]:
    """A section whose second ruler lists rows *within* a level.

    ``*INITIAL CONDITIONS`` is the shape: the first ruler carries the
    profile, the second one row per soil layer of the same ``C``. The
    layers belong to the level, not beside it, so they go in
    :attr:`~modfilegen.Importer.DssatImporter.experiment.Level.rows` --
    which is also how an irrigation's applications are held.
    """
    klass = _level_class(section.name)
    heads: Dict[int, Dict[str, object]] = {}
    tails: Dict[int, list] = {}
    head_shape: Optional[Tuple[str, ...]] = None
    for ruler, rows in section.blocks():
        # Which ruler is the head is decided by its columns, not by its
        # position: *INITIAL CONDITIONS repeats the pair per level --
        # profile 1, its layers, profile 2, its layers -- so the third
        # block is a head and the fourth a tail. Reading by position put
        # level 2's profile among level 1's layers, and the level
        # disappeared.
        if head_shape is None:
            head_shape = ruler.names
        is_head = ruler.names == head_shape
        for number, line in rows:
            record = ruler.read(line, file, number, section.name)
            level = _level_number(record, ruler)
            record = ruler.read(line, file, number, section.name, level)
            for name in _data_columns(ruler, klass):
                if name not in klass.COLUMNS:
                    raise KeyError(
                        f"{section.name} of {file} line {number} has a column"
                        f" {name!r} that {klass.__name__} does not declare"
                    )
            fields = _fields_of(record, klass)
            if is_head:
                heads.setdefault(level, {}).update(fields)
            else:
                tails.setdefault(level, []).append(
                    klass(number=level, fields=fields)
                )
    return {
        level: klass(
            number=level,
            fields=fields,
            rows=tuple(tails.get(level, ())),
        )
        for level, fields in sorted(heads.items())
    }


for _section in (
    "*INITIAL CONDITIONS",
    "*IRRIGATION AND WATER MANAGEMENT",
    "*SOIL ANALYSIS",
):
    register(_section)(parse_with_sub_rows)
