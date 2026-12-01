"""The shape three of the four STICS XML files share.

``sols.xml``, ``*_sta.xml`` and ``*_tec.xml`` are built from the same
three constructions, and so is ``*_plt.xml``:

* ``<param nom="argi">30.2</param>`` -- a named scalar;
* ``<option nom="pebbles" choix="2">`` with ``<choix code=.. nom=..>``
  children -- a named choice, whose *value* is the ``choix`` attribute
  and whose children are the menu it was picked from;
* a table: ``<tableau_entete>`` or ``<ta_entete>`` declaring columns,
  then ``<tableau>`` / ``<ta>`` rows of ``<colonne nom="epc">20.00</colonne>``.

``*_ini.xml`` is the exception and has a vocabulary of its own --
``<horizon>``, ``<densinitial>``, ``<snow>`` -- so it gets its own
reader.

These are the readers that mirror ``_parameter_map`` and
``_species_parameter_map`` of ``utils/stics_txt_to_xml.py``, which walk
the same two constructions to *write* them. Nothing here converts a
value: a parameter is returned as the text the file holds, and the
conversion belongs to whoever knows what the parameter means.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET

__all__ = [
    "Block",
    "read_params",
    "read_bounds",
    "read_options",
    "read_tables",
    "read_block",
    "parse_document",
]

#: The tags a table's rows and header carry, which differ between files:
#: ``sols.xml`` writes ``tableau``, a technical file writes ``ta``.
TABLE_TAGS = ("tableau", "ta")
HEADER_TAGS = ("tableau_entete", "ta_entete")


def read_params(element: ET.Element) -> Dict[str, str]:
    """Every ``<param nom=..>`` under ``element``, as text.

    Returned as text and not as numbers: a parameter's type is the file
    format's business, and ``format="real"`` on the element says what it
    is where anyone needs to know.
    """
    found: Dict[str, str] = {}
    for param in element.iter("param"):
        name = param.get("nom")
        if name:
            found[name] = (param.text or "").strip()
    return found


def read_bounds(element: ET.Element) -> Dict[str, Tuple[Optional[float], Optional[float]]]:
    """The ``min`` and ``max`` each ``<param>`` declares for itself.

    Worth reading, because a STICS file uses a value outside a
    parameter's own bounds to mean "not set". ``CsurNsol`` declares
    ``min="8.0" max="20.0"`` and 36 of the 38 soils of JavaSTICS'
    ``example`` carry ``0.0000``: a soil whose C:N ratio was never
    entered, not a soil with no carbon. Taking it at face value would
    have written an organic carbon of zero for 36 soils.
    """
    found: Dict[str, Tuple[Optional[float], Optional[float]]] = {}

    def number(raw: Optional[str]) -> Optional[float]:
        if raw is None or not raw.strip():
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    for param in element.iter("param"):
        name = param.get("nom")
        if name:
            found[name] = (number(param.get("min")), number(param.get("max")))
    return found


def read_options(element: ET.Element) -> Dict[str, str]:
    """Every ``<option>`` under ``element``, keyed by its parameter name.

    An option carries both: ``nomParam`` is the parameter the model
    reads -- ``codecailloux``, ``codedateappH2O`` -- and ``nom`` is the
    label a person sees, "pebbles" or "date of irrigation". The key is
    ``nomParam``, because that is the name the writer uses and the only
    one stable enough to look up; ``nom`` stands in where a file omits
    it.

    The value is the chosen ``choix`` code and not the label: ``"2"`` of
    an option whose children are ``yes`` and ``no`` is what the model
    reads, and the children are the menu it was picked from.
    """
    found: Dict[str, str] = {}
    for option in element.iter("option"):
        name = option.get("nomParam") or option.get("nom")
        if name:
            found[name] = (option.get("choix") or "").strip()
    return found


def read_tables(element: ET.Element) -> Tuple[Tuple[str, Dict[str, str]], ...]:
    """The table rows under ``element``, as ``(row name, {column: text})``.

    The header is skipped: it declares the columns and holds no values,
    and every row names its own columns anyway. A row's name is its
    ``nom`` -- ``"layer 1"`` in a soil -- which is how a soil's five
    layers stay in order and apart.
    """
    rows: List[Tuple[str, Dict[str, str]]] = []
    for tag in TABLE_TAGS:
        for table in element.iter(tag):
            values = {
                column.get("nom"): (column.text or "").strip()
                for column in table.iter("colonne")
                if column.get("nom")
            }
            if values:
                rows.append(((table.get("nom") or "").strip(), values))
    return tuple(rows)


@dataclass(frozen=True)
class Block:
    """One named element and everything the three constructions hold in it.

    A ``<sol nom="solcanne">`` is a block; so is a whole
    ``<fichiersta>``, which has no name of its own.
    """

    name: str
    params: Dict[str, str] = field(default_factory=dict)
    options: Dict[str, str] = field(default_factory=dict)
    tables: Tuple[Tuple[str, Dict[str, str]], ...] = ()
    #: The ``min``/``max`` each parameter declares for itself, which is
    #: how a file says "not set": see :func:`read_bounds`.
    bounds: Dict[str, Tuple[Optional[float], Optional[float]]] = field(
        default_factory=dict)

    def within_bounds(self, name: str) -> Optional[float]:
        """The parameter, or ``None`` when it falls outside its own bounds.

        A value a file declares impossible for a parameter is the file
        saying the parameter was never entered. Returning it as a number
        would turn "unknown" into a measurement.
        """
        value = self.number(name)
        if value is None:
            return None
        low, high = self.bounds.get(name, (None, None))
        if low is not None and value < low:
            return None
        if high is not None and value > high:
            return None
        return value

    def number(self, name: str) -> Optional[float]:
        """A parameter as a number, or ``None`` when it says nothing."""
        raw = self.params.get(name)
        if raw is None or not raw.strip():
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    def choice(self, name: str) -> Optional[int]:
        raw = self.options.get(name)
        try:
            return int(raw) if raw else None
        except ValueError:
            return None


def read_block(element: ET.Element, name: Optional[str] = None) -> Block:
    """Read one element into a :class:`Block`.

    ``element.iter`` reaches through ``<formalisme>`` groupings, which
    organise a file for a reader and carry no value of their own.
    """
    return Block(
        name=name if name is not None else (element.get("nom") or "").strip(),
        params=read_params(element),
        options=read_options(element),
        tables=read_tables(element),
        bounds=read_bounds(element),
    )


def parse_document(path, expected_root: Optional[str] = None) -> ET.Element:
    """Parse one STICS XML file, refusing a root it is not.

    Named by its root, because every one of these files is identified by
    it: ``sols``, ``fichiersta``, ``fichiertec``, ``fichierplt``. Opening
    a station file where a soil file belongs would otherwise read as an
    empty soil.
    """
    source = Path(path)
    if not source.is_file():
        raise ValueError(f"{source}: no such STICS XML file")
    root = ET.parse(source).getroot()
    if expected_root is not None and root.tag != expected_root:
        raise ValueError(
            f"{source}: expected a {expected_root} root, found {root.tag!r}"
        )
    return root
