"""The ids an import invents, as pure functions of what it read.

Deterministic, so that re-importing the same experiment lands on the same
rows instead of duplicating them; readable, so that a ``SimUnitList`` row
says where it came from; and namespaced by the experiment, except where an
entity is deliberately shared.

What is shared and what is not (architecture, section 11): a soil profile
and a weather station are **shared**, because a DSSAT soil id and a station
code are already namespaced by institute and site and two experiments at
one site really do use the same ones. Everything else -- managements,
initial conditions, policies, operations -- belongs to one experiment and
carries its code.
"""

from __future__ import annotations

__all__ = [
    "MAX_KEY",
    "management",
    "initial_conditions",
    "policy",
    "operation",
    "simulation",
    "point",
    "soil",
    "cultivar",
]

#: ``idMangt`` is ``VARCHAR(50)``, and the shorter keys around it are
#: narrower still. A name is checked rather than trusted, because a
#: silently truncated id collides with its neighbour.
MAX_KEY = 50


def _checked(name: str) -> str:
    if len(name) > MAX_KEY:
        raise ValueError(
            f"{name!r} is {len(name)} characters, over the {MAX_KEY} a"
            " MasterInput key column holds; a truncated id would collide"
            " with its neighbour"
        )
    return name


def management(experiment: str, treatment: int) -> str:
    """One management per treatment: ``BRPI0202MZ_T5``."""
    return _checked(f"{experiment}_T{treatment}")


def initial_conditions(experiment: str, level: int) -> str:
    """``BRPI0202MZ_IC2`` -- the file's own ``IC`` level."""
    return _checked(f"{experiment}_IC{level}")


def policy(experiment: str, kind: str, level: int, season: int = 1) -> str:
    """A strategy, named by the pointer and the season: ``..._MI1S1``.

    ``kind`` is the treatment pointer -- ``MI`` irrigation, ``MF``
    fertiliser, ``MR`` residues, ``MT`` tillage -- so the id says which
    section of the file it came from.

    **The season is part of it**, because two seasons of a rotation may
    point at the same level and their dates are stored relative to their
    own sowing: ``UFGA7804`` irrigates under level ``MI 1`` in two
    seasons sown months apart, so the same DSSAT application becomes two
    different offsets. Keyed on the level alone they collided, which
    ``ChangeSetBuilder`` refused by name.
    """
    return _checked(f"{experiment}_{kind}{level}S{season}")


def operation(experiment: str, kind: str, level: int, number: int,
              season: int = 1) -> str:
    """One application: ``BRPI0202MZ_MI1S1_3``, the third of its policy."""
    return _checked(f"{experiment}_{kind}{level}S{season}_{number}")


def simulation(point_id: str, start_year: int, management_id: str,
               option: int = 1) -> str:
    """``idsim``, in the convention the rest of the package already uses.

    ``{idPoint}_{StartYear}_{idMangt}_{idOption}`` -- so it inherits the
    experiment's namespace through the management and needs none of its
    own.
    """
    return _checked(f"{point_id}_{start_year}_{management_id}_{option}")


def point(station: str) -> str:
    """A weather station, shared: ``BRPI``. Not namespaced."""
    return station[:4].upper()


def soil(code: str) -> str:
    """A soil profile, shared: ``BRPI020001``. Not namespaced."""
    return code.strip()


def cultivar(experiment: str, level: int) -> str:
    """``BRPI0202MZ_CU1``.

    Namespaced, unlike the soil and the station: ``INGENO`` identifies a
    genotype in a DSSAT ``.CUL`` file, but ``ListCultivars`` also carries
    the species and the cycle, which an experiment may describe
    differently from its neighbour.
    """
    return _checked(f"{experiment}_CU{level}")
