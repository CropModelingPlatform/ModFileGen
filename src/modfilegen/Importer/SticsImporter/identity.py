"""The ids a STICS workspace import gives what it writes.

A USM's name is the natural key and it is already unique in a workspace:
``usms.xml`` keys its ``<usm>`` elements by ``nom`` and JavaSTICS will
not open two with the same one. So nothing needs inventing, and an id
says plainly where it came from -- which is what makes an imported row
traceable back to the file that produced it.

Shared entities are **not** namespaced by the USM, and that is the point:
a soil named ``solmais`` is the same soil whichever USM stands on it, and
a station's weather is the same weather. Namespacing them would store
one soil forty-eight times and lose the fact that they are one.
"""
from __future__ import annotations

from hashlib import sha256

__all__ = [
    "MAX_KEY",
    "management",
    "initial_conditions",
    "policy",
    "operation",
    "point",
    "simulation",
    "soil",
    "cultivar",
    "experiment",
]

#: The narrowest key column in MasterInput: ``SimUnitList.idPoint`` is
#: ``VARCHAR(20)``. Checked rather than trusted, because a silently
#: truncated key joins to the wrong row.
MAX_KEY = 20


def _checked(value: str, limit: int = 50) -> str:
    if len(value) > limit:
        raise ValueError(
            f"{value!r} is {len(value)} characters and the column holds"
            f" {limit}; a truncated key would join to the wrong row"
        )
    return value


def _generated(value: str, limit: int = 30) -> str:
    """Keep short generated keys; shorten long keys with their full-value hash.

    The digest includes every suffix (plant, family and operation number),
    so names sharing a prefix do not collapse through plain truncation.
    Existing repository collision checks remain the final safeguard.
    """
    if len(value) <= limit:
        return value
    digest = sha256(value.encode('utf-8')).hexdigest()[:16]
    return value[:limit - len(digest) - 1] + '_' + digest


def experiment(workspace_name: str) -> str:
    """The workspace, which is what one import covers."""
    return _checked(workspace_name)


def management(usm: str) -> str:
    """One USM's management: the USM's own name.

    Every USM becomes one management of one season, because the chaining
    a rotation would need is not in the XML -- see
    :mod:`~modfilegen.Importer.SticsImporter.workspace`. A rotation is
    declared afterwards by giving one management several ``SeasonOrder``
    rows.
    """
    return _generated(usm)


def initial_conditions(usm: str) -> str:
    """``<usm>_IC``. Keyed by the USM and not by the file it names.

    Two USMs may share a ``*_ini.xml`` and still not share its reading:
    the water contents are percentages of *their own* soil's available
    water, so the same file against two soils is two sets of initial
    conditions. The DSSAT import learned the same thing from
    ``GLOB1632.LTX``.
    """
    return _generated(f"{usm}_IC", 30)


def policy(usm: str, kind: str, dominance: int = 1) -> str:
    """A strategy of one plant of one USM: ``<usm>_MI1`` for its irrigation.

    ``kind`` is two letters, as in the DSSAT import -- ``MI`` irrigation,
    ``MF`` fertiliser, ``MR`` residues, ``MT`` tillage -- so the id says
    which part of the technical file it came from.

    **The plant is part of it.** An intercrop's two crops have a
    technical file each, so each has its own irrigation and its own
    fertilisation: ``intercrop_pea_barley`` of JavaSTICS' ``example``
    produced two residue policies under one key and was refused, which
    is the only one of the 48 USMs that was. The dominance is in every
    key and not only an intercrop's, because a key that changes shape
    with the data is a key nobody can look up.
    """
    return _generated(f"{usm}_{kind}{dominance}", 30)


def operation(usm: str, kind: str, dominance: int, number: int) -> str:
    """The ``number``-th application of one plant's policy."""
    return _generated(f"{usm}_{kind}{dominance}_{number}", 30)


def point(station: str) -> str:
    """A weather station, which is shared between the USMs that use it.

    Not namespaced: 31 stations serve the 48 USMs of JavaSTICS'
    ``example``, and 17 250 daily rows are stored once rather than once
    per USM.
    """
    return _checked(station, MAX_KEY)


def soil(name: str) -> str:
    """A soil's own ``nomsol``, shared for the same reason as a station."""
    return _checked(name, 30)


def cultivar(usm: str, dominance: int) -> str:
    """The crop of one USM, by dominance: 1 the sole or dominant crop.

    Keyed by the USM because a plant file carries every variety of its
    species and the technical file picks one by position, so what a USM
    grows is a property of the USM and not of the file.
    """
    return _generated(f"{usm}_CU{dominance}", 30)


def simulation(usm: str, start_year: int) -> str:
    """``<point>_<year>_<management>`` is the DSSAT shape; here the USM
    name already identifies the simulation, so the year is enough to say
    which run of it this is.
    """
    return _generated(f"{usm}_{start_year}", 30)
