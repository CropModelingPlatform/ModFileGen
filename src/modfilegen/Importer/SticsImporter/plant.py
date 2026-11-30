"""``*_plt.xml`` read for the one thing the rest of the import needs: a name.

A plant file carries the whole species -- 252 parameters -- and every
variety of it in a ``<tv>`` table of ``<variete nom=..>`` blocks. The
technical file picks one by **position**: ``<param nom="variete">4</param>``
is the fourth block, not a name. The index runs 1 to 4 across JavaSTICS'
``example`` and the parameter declares ``min="1" max="200"``.

So the plant file alone does not say which variety is grown, and the
technical file alone does not say what it is called. It takes both, and
it is the same positional selection ``stics_xml_command`` resolves on the
way out -- the export writes the name into ``variete`` for a text file
and the index for an XML one.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Tuple

from modfilegen.Importer.SticsImporter.parameters import parse_document

__all__ = ["read_cultivar_names", "grown_cultivar"]


def read_cultivar_names(path) -> Tuple[str, ...]:
    """Every variety of a plant file, in the order the index counts in."""
    root = parse_document(path, "fichierplt")
    names = []
    for table in root.iter("tv"):
        for variety in table.findall("variete"):
            names.append((variety.get("nom") or "").strip())
    return tuple(names)


def grown_cultivar(path, index: Optional[int]) -> Optional[str]:
    """The ``index``-th variety of a plant file, counted from 1.

    ``None`` when the technical file gave no index, which leaves the
    cultivar unnamed rather than guessing the first -- a plant file of
    four varieties would otherwise always come back as the first one.
    """
    if index is None:
        return None
    names = read_cultivar_names(path)
    if not 1 <= index <= len(names):
        raise ValueError(
            f"{path}: variete {index} is outside the {len(names)} variety"
            " block(s) of this plant file"
        )
    return names[index - 1]
