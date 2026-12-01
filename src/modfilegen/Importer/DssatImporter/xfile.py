"""An X file read into an :class:`Experiment`.

Stage 1 of the pipeline, and nothing more: it drives the section registry
and assembles the result. It judges nothing -- what cannot be represented
is refused by ``applicability.py``, afterwards and separately, so that a
refusal is never a half-written database.

The identity decision of ``docs/dssat_import_architecture.md`` section 11
is applied here, and it is the one surprise in this module: **the
experiment's code comes from the file name, not from the code inside the
file.** Over the 300 X files of ``dssat-csm-data``, four ``*EXP.DETAILS``
codes are declared by two files each and five files disagree with their
own name, because a file copied to start a new experiment keeps the
original's header. The declared code is kept as data and the mismatch is
reported; keying on it would merge two experiments in silence.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Mapping, Optional, Tuple

from modfilegen.Importer.DssatImporter import experiment as ex
from modfilegen.Importer.DssatImporter import fixed_format as ff
from modfilegen.Importer.DssatImporter import sections as section_parsers

__all__ = ["code_of", "crop_of", "title_and_code", "read_x_file", "read_text"]

#: ``*EXP.DETAILS: BRPI0202MZ MAIZE IRRIGATED AND RAINFALL``
_TITLE = re.compile(r"\*EXP\.?\s*DETAILS\s*:\s*(\S+)\s*(.*)", re.IGNORECASE)

#: Which pointer selects which attribute of :class:`Experiment`.
_ATTRIBUTE_OF_SECTION = {
    "*CULTIVARS": "cultivars",
    "*FIELDS": "fields_",
    "*SOIL ANALYSIS": "soil_analyses",
    "*INITIAL CONDITIONS": "initial_conditions",
    "*PLANTING DETAILS": "planting",
    "*IRRIGATION AND WATER MANAGEMENT": "irrigation",
    "*FERTILIZERS (INORGANIC)": "fertilisers",
    "*RESIDUES AND ORGANIC FERTILIZER": "residues",
    "*CHEMICAL APPLICATIONS": "chemicals",
    "*TILLAGE AND ROTATIONS": "tillage",
    "*ENVIRONMENT MODIFICATIONS": "environment",
    "*HARVEST DETAILS": "harvest",
    "*SIMULATION CONTROLS": "simulation_controls",
}


def crop_of(path) -> str:
    """The two-letter crop code, from the extension: ``.MZX`` is ``MZ``."""
    suffix = Path(path).suffix
    if not re.fullmatch(r"\.\w\wX", suffix, re.IGNORECASE):
        raise ValueError(
            f"{path} is not a DSSAT X file; its name should end in .??X,"
            " the two letters being the crop"
        )
    return suffix[1:3].upper()


def code_of(path) -> str:
    """The experiment's identity: ``<stem><crop>``, upper case.

    From the file name, because the header lies in five files of the
    corpus and collides in four. Over all 300, this gives 300 distinct
    keys.
    """
    return Path(path).stem.upper() + crop_of(path)


def title_and_code(text: str) -> Tuple[Optional[str], Optional[str]]:
    """The declared code and title of ``*EXP.DETAILS``, if it has one."""
    for line in text.splitlines():
        if not line.startswith(ff.OPENERS):
            continue
        found = _TITLE.match(line)
        if found:
            declared = found.group(1).strip().upper() or None
            title = found.group(2).strip() or None
            return declared, title
        break
    return None, None


def read_text(
    text: str, source_file: str, code: Optional[str] = None,
    crop: Optional[str] = None,
) -> ex.Experiment:
    """An :class:`Experiment` from the contents of an X file.

    Separated from :func:`read_x_file` so that a test can quote an excerpt
    instead of needing the corpus on the machine.
    """
    experiment_code = code or code_of(source_file)
    experiment_crop = crop or crop_of(source_file)
    declared, title = title_and_code(text)

    general: Optional[ex.GeneralInformation] = None
    treatments: Tuple[ex.Treatment, ...] = ()
    held: Dict[str, Mapping[int, ex.Level]] = {}

    for section in ff.sections(text):
        if section.name == "*EXP.DETAILS":
            continue
        parse = section_parsers.parser_for(section.name)
        levels = parse(section, source_file)
        if section.name == "*GENERAL":
            general = levels.get(1)
        elif section.name == "*TREATMENTS":
            treatments = tuple(
                levels[number] for number in sorted(levels)
            )
        else:
            attribute = _ATTRIBUTE_OF_SECTION.get(section.name)
            if attribute is None:
                raise KeyError(
                    f"{section.name} in {source_file} has no place in"
                    " Experiment; add it to _ATTRIBUTE_OF_SECTION with its"
                    " Level class"
                )
            held[attribute] = levels

    return ex.Experiment(
        code=experiment_code,
        crop=experiment_crop,
        source_file=source_file,
        declared_code=declared,
        title=title,
        general=general,
        treatments=treatments,
        **held,
    )


def read_x_file(path) -> ex.Experiment:
    """An :class:`Experiment` from a file on disk.

    Decoded leniently: the corpus carries CRLF line endings and the odd
    byte that is not UTF-8, and a publication list in ``*NOTES`` is not
    worth failing an import over.
    """
    path = Path(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    return read_text(text, str(path), code_of(path), crop_of(path))
