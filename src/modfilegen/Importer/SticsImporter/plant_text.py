"""``*_plt.xml`` written out as the plant file the engine actually reads.

The one leg of the round trip that was missing. ``ListCultOption.FicPlt``
was imported as the workspace's ``sorghum_plt.xml`` and
``sticsficplt1converter`` copies that file **verbatim** to ``ficplt1.txt``,
so a run died on the first USM: the engine reads the STICS *text* plant
format, and nothing in the repository converted the one into the other.
``utils/stics_txt_to_xml.py`` goes the other way, and it does it by
substituting values into a template, so it cannot be reversed -- a
template says nothing about the order the text form expects.

Document order is the order, and that is not an assumption. A v11
``<fichierplt>`` walked depth-first gives exactly the 252 names of the
``ficplt1.txt`` JavaSTICS generates from it, in the same sequence, for
both plants of the workspace this was written against, and its
``<variete nom=..>`` are the ``codevar`` blocks in the same order. The
file is its own specification.

**It has to be the v11 XML.** A v10 plant file is six parameters short --
``stage_const_height``, ``elongation``, ``nw_height``, ``code_shape``,
``haut_dev_x0``, ``haut_dev_k``, the height formalism -- and they are in
no ModelsDictionary table, because a plant file is deliberately external
to the dictionary. There is nowhere to get them from, so a file that
lacks them is refused by name rather than written short:
``agriscale stics-migrate`` is what supplies them.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET

__all__ = [
    "HEIGHT_FORMALISM",
    "missing_v11_parameters",
    "plant_text",
    "refusal",
    "text_file_name",
    "write_plant_text",
]

#: The v11 height formalism, which a v10 plant file does not carry and no
#: dictionary table can supply. Its presence is how a file is told to be
#: v11 in substance rather than by the version it claims in its header.
HEIGHT_FORMALISM: Tuple[str, ...] = (
    "stage_const_height", "elongation", "nw_height", "code_shape",
    "haut_dev_x0", "haut_dev_k",
)


def text_file_name(xml_name: Optional[str]) -> Optional[str]:
    """``'sorghum_plt.xml'`` as ``'sorghum_plt.txt'``.

    What ``ListCultOption.FicPlt`` has to hold: the export copies that
    name out of ``--cultivars`` into ``ficplt1.txt`` with no conversion,
    so the database must name the text form even where only the XML
    exists -- a missing file is a plain error, a file in the wrong format
    is an engine crash nobody can read.
    """
    if not xml_name:
        return None
    return Path(xml_name).with_suffix(".txt").name


def _values(element: ET.Element):
    """``(name, value)`` for one element's own scalars, in document order.

    ``<param nom=..>text</param>`` and ``<option nomParam=.. choix=N>``
    are the two forms, the same two every other STICS reader here knows.

    **Every** ``<choix>`` is descended into, not only the chosen one. The
    text form carries the parameters of the branches not taken as well --
    ``code_shape`` is 1 here and ``haut_dev_x0`` and ``haut_dev_k``, which
    live under choice 2, are still in the file, at -999. The plant file is
    a fixed layout and the option selects which of its values the model
    reads, so writing only the live branch would shorten the file and
    shift everything after it.
    """
    for child in element:
        if child.tag == "param":
            name = (child.get("nom") or "").strip()
            if name:
                yield name, (child.text or "").strip()
        elif child.tag == "option":
            name = (child.get("nomParam") or "").strip()
            if name:
                yield name, (child.get("choix") or "").strip()
            for grandchild in child:
                yield from _values(grandchild)
        elif child.tag in ("tv", "variete"):
            continue
        else:
            yield from _values(child)


def _species(root: ET.Element) -> List[Tuple[str, str]]:
    return list(_values(root))


def _varieties(root: ET.Element) -> List[Tuple[str, List[Tuple[str, str]]]]:
    varieties = []
    for element in root.iter("variete"):
        name = (element.get("nom") or "").strip()
        varieties.append((name, list(_values(element))))
    return varieties


def missing_v11_parameters(path) -> Tuple[str, ...]:
    """The height-formalism parameters a plant file lacks, if any.

    Asked separately from :func:`plant_text` so the import can say up
    front that ``--cultivars`` will be refused, instead of letting it be
    found out on a second run -- which is what happened: importing
    ``Complex_formalisms_Antoine`` without the option printed a note
    saying the text files had not been written, and adding the option
    then refused the whole workspace, its plant files being v10.

    A file that cannot be read or is not a plant file returns nothing,
    because this is a question about the height formalism and not a
    validity check; :func:`plant_text` is where those are refused.
    """
    try:
        root = ET.parse(Path(path)).getroot()
    except (OSError, ET.ParseError):
        return ()
    if root.tag != "fichierplt":
        return ()
    names = {name for name, _ in _species(root)}
    return tuple(name for name in HEIGHT_FORMALISM if name not in names)


def refusal(path, missing) -> str:
    """Why a plant file short of the height formalism cannot be written."""
    return (
        f"{path}: a v11 plant file is needed and this one has no"
        f" {', '.join(missing)}. Convert the workspace first with"
        " agriscale stics-migrate, which adds the height formalism"
    )


def plant_text(path) -> str:
    """One ``*_plt.xml`` as the text of a STICS plant file.

    Refuses a file that is not v11 in substance, and one with no variety:
    ``fictec`` picks a variety by position, so a plant file with none
    would make every ``variete`` index point at nothing.
    """
    source = Path(path)
    root = ET.parse(source).getroot()
    if root.tag != "fichierplt":
        raise ValueError(f"{source}: not a plant file; its root is {root.tag!r}")
    missing = missing_v11_parameters(source)
    if missing:
        raise ValueError(refusal(source, missing))
    varieties = _varieties(root)
    if not varieties:
        raise ValueError(
            f"{source}: no <variete>, so no technical file could name one")
    lines: List[str] = []
    for name, value in _species(root):
        lines += [name, value]
    for name, values in varieties:
        lines += ["codevar", name]
        for parameter, value in values:
            lines += [parameter, value]
    return "\n".join(lines) + "\n"


def write_plant_text(path, directory) -> Path:
    """Write one plant file's text form into ``directory`` and return it.

    The name is the XML's with a ``.txt`` suffix, which is what
    :func:`text_file_name` puts in ``ListCultOption.FicPlt``, so the
    export finds it by the name the database gave.
    """
    from modfilegen import text_files

    destination = Path(directory) / text_file_name(Path(path).name)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with open(destination, "w", **text_files.WRITE) as handle:
        handle.write(plant_text(path))
    return destination
