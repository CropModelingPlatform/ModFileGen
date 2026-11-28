"""A ``.SOL`` file read into :class:`SoilProfile` values.

Stream C, the soil half. A ``.SOL`` holds many profiles, each introduced by
a ``*`` line that is itself data -- the id, the source institute, the
texture class, the total depth and the name -- followed by three rulers:
the site, the whole-profile properties, and one row per layer.

A profile is **shared** between experiments on purpose (architecture,
section 11): a DSSAT soil id is already namespaced by institute and site,
and two experiments at one site really do use the same profile. So this
reads a file by id rather than reading a file per experiment, and the
corpus is organised to match -- ``BRPI020001`` lives in ``Soil/BR.SOL``
with every other Brazilian profile.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Iterator, Mapping, Optional, Tuple

from modfilegen.Importer.DssatImporter import experiment as ex
from modfilegen.Importer.DssatImporter import fixed_format as ff
from modfilegen.Importer.provenance import Origin, sourced

__all__ = [
    "PROFILE_COLUMNS",
    "SITE_COLUMNS",
    "LAYER_COLUMNS",
    "read_profiles",
    "read_sol_file",
    "find_profile",
]

#: The fields of the ``*`` line that introduces a profile, with the span
#: each one occupies. DSSAT writes them at fixed positions and gives them
#: no ruler, so this is the one layout in the import that is written down
#: rather than read -- and it is checked against the whole corpus.
PROFILE_COLUMNS: Tuple[Tuple[str, int, Optional[int]], ...] = (
    ("ID_SOIL", 1, 11),
    ("SL_SOURCE", 11, 24),
    ("SLTX", 24, 30),
    ("SLDP", 30, 36),
    ("SL_NAME", 36, None),
)

#: The whole-profile rulers: ``@SITE`` and ``@ SCOM``. Their columns are
#: merged into one :class:`~modfilegen.Importer.DssatImporter.experiment.Level`,
#: because together they are the soil's site properties.
SITE_COLUMNS = ex.SoilSiteLevel.COLUMNS

LAYER_COLUMNS = ex.SoilLayerLevel.COLUMNS

_SECTION = "*SOILS"


def _profile_header(line: str, file: str, number: int) -> Dict[str, object]:
    """The fields of a ``*`` profile line.

    ``@SITE`` is a ruler and this is not, so the positions come from the
    format rather than from the file. ``SL_SOURCE`` is why they have to:
    it holds ``FAZ AREAO``, two words, so splitting on whitespace would
    put the texture class in the institute.
    """
    found: Dict[str, object] = {}
    for name, start, end in PROFILE_COLUMNS:
        raw = line[start:] if end is None else line[start:end]
        found[name] = sourced(
            ff.as_text(raw), raw, Origin(file, number, _SECTION, name)
        )
    return found


def read_profiles(text: str, file: str) -> Iterator[ex.SoilProfile]:
    """Every profile of a ``.SOL``, in the order the file writes them.

    The header comment of ``SOIL.SOL`` is fifty lines of ``!``, which
    :func:`~modfilegen.Importer.DssatImporter.fixed_format.is_comment`
    skips, and the ``*SOILS`` title line opens no profile.
    """
    for section in ff.sections(text):
        if section.name.upper().startswith("*SOILS"):
            continue
        header = section.lines[0]
        fields = _profile_header(header[1], file, header[0])
        code = fields["ID_SOIL"].value
        if not code:
            continue
        layers = []
        for ruler, rows in section.blocks():
            is_layers = "SLB" in ruler.names
            for number, line in rows:
                record = ruler.read(line, file, number, _SECTION)
                if is_layers:
                    layers.append(ex.SoilLayerLevel(
                        number=len(layers) + 1,
                        fields=record.fields(
                            [n for n in ruler.names if n in LAYER_COLUMNS]
                        ),
                    ))
                else:
                    fields.update(record.fields(
                        [n for n in ruler.names if n in SITE_COLUMNS]
                    ))
        yield ex.SoilProfile(
            code=code,
            site=ex.SoilSiteLevel(number=1, fields=fields),
            layers=tuple(layers),
            source_file=file,
        )


def read_sol_file(path) -> Mapping[str, ex.SoilProfile]:
    """``{id: profile}`` for one ``.SOL`` on disk."""
    path = Path(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    return {
        profile.code: profile for profile in read_profiles(text, str(path))
    }


def find_profile(code: str, directory) -> ex.SoilProfile:
    """The profile ``code``, from the ``.SOL`` files of ``directory``.

    A DSSAT soil id begins with the two letters of the file that holds it
    -- ``BRPI020001`` is in ``BR.SOL`` -- so that file is tried first and
    the rest only if it is not there, which keeps an import from parsing
    every profile of the corpus to find one.
    """
    directory = Path(directory)
    preferred = directory / f"{code[:2].upper()}.SOL"
    candidates = [preferred] if preferred.is_file() else []
    candidates += [
        path for path in sorted(directory.glob("*.SOL"))
        if path != preferred
    ]
    for path in candidates:
        profiles = read_sol_file(path)
        if code in profiles:
            return profiles[code]
    raise KeyError(
        f"no soil profile {code!r} in any .SOL of {directory};"
        f" {len(candidates)} files were read"
    )
