"""``agriscale stics-xml-import``: a STICS XML workspace into MasterInput.

Reads ``usms.xml`` and, for each simulation unit, the files it names --
its soil out of ``sols.xml``, its initialisation, its station, its daily
climates and one technical and observation file per plant -- and writes
one simulation per USM.

Every USM is imported as **one simulation of one season**, because the
chaining a rotation would need is not recorded anywhere in a workspace
(see ``Importer/SticsImporter/workspace.py``). A rotation is declared
afterwards in MasterInput. An intercrop is different: it is in the file,
and becomes a second ``PlantOrder`` of the same season.

One USM failing does not stop the others: it is reported with its reason
and the rest are imported, which is what makes a 48-USM workspace usable
while one of its files is wrong.
"""
from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import List, Optional, Tuple
import xml.etree.ElementTree as ET

from modfilegen.Importer import repository
from modfilegen.Importer.SticsImporter import identity
from modfilegen.Importer.SticsImporter.climate import read_climate
from modfilegen.Importer.SticsImporter.initial import read_initial_conditions
from modfilegen.Importer.SticsImporter.mapping import UsmSources, map_usm
from modfilegen.Importer.SticsImporter.observations import read_observations
from modfilegen.Importer.SticsImporter.soil import find_soil
from modfilegen.Importer.SticsImporter.station import read_station
from modfilegen.Importer.SticsImporter.technical import read_technical
from modfilegen.Importer.SticsImporter.workspace import Usm, Workspace, read_workspace

__all__ = ["add_arguments", "perform", "read_usm_sources"]


def add_arguments(parser):
    parser.add_argument(
        "workspace", type=Path,
        help="a STICS XML workspace: the directory holding usms.xml")
    parser.add_argument(
        "--master-input", required=True, type=Path,
        help="the MasterInput database to write into")
    parser.add_argument(
        "--usm", action="append", default=None,
        help="import only this USM; repeatable (default: every USM)")
    parser.add_argument(
        "--replace", action="store_true",
        help="overwrite a USM already imported, and any shared soil or"
             " station that disagrees")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="read and map, report, and write nothing")
    return parser


def read_usm_sources(workspace: Workspace, usm: Usm) -> UsmSources:
    """Open every file one USM names, and refuse by name what is missing."""
    soil = find_soil(usm.soil_name, workspace.path("sols.xml"))

    climates = []
    for name in dict.fromkeys((usm.climate_first, usm.climate_second)):
        path = workspace.path(name)
        if not path.is_file():
            raise ValueError(f"{usm.name}: no climate file {name}")
        climates.append(read_climate(path))

    initial = None
    if usm.initialization_file:
        initial = read_initial_conditions(
            workspace.path(usm.initialization_file), soil.layers)

    station = None
    if usm.station_file:
        station = read_station(workspace.path(usm.station_file))

    technical: List = []
    observations: List[Optional[object]] = []
    for plant in usm.grown_plants:
        if not plant.technical_file:
            raise ValueError(
                f"{usm.name}: plant {plant.dominance} names no technical file,"
                " so nothing says when it was sown"
            )
        technical.append(read_technical(workspace.path(plant.technical_file)))
        if plant.observation_file:
            path = workspace.path(plant.observation_file)
            observations.append(read_observations(path) if path.is_file() else None)
        else:
            observations.append(None)

    return UsmSources(
        usm=usm, soil=soil, climates=tuple(climates), initial=initial,
        station=station, technical=tuple(technical),
        observations=tuple(observations),
    )


def perform(arguments, stream) -> int:
    try:
        workspace = read_workspace(arguments.workspace)
    except (OSError, ValueError, ET.ParseError) as error:
        print(f"the workspace could not be read: {error}", file=stream)
        return 2
    database = Path(arguments.master_input)
    if not database.is_file():
        print(f"no such MasterInput database: {database}", file=stream)
        return 2

    for problem in workspace.problems:
        print(f"  usms.xml: {problem}", file=stream)

    wanted = set(arguments.usm or ())
    usms = [usm for usm in workspace.usms if not wanted or usm.name in wanted]
    missing = wanted - {usm.name for usm in workspace.usms}
    if missing:
        print(f"no such USM in this workspace: {', '.join(sorted(missing))}",
              file=stream)
        return 2
    if not usms:
            print("no USM to import", file=stream)
            return 2

    name = identity.experiment(Path(arguments.workspace).resolve().name)
    connection = sqlite3.connect(str(database))
    imported = refused = 0
    totals = {}
    try:
        for usm in usms:
            try:
                sources = read_usm_sources(workspace, usm)
                change = map_usm(sources, name)
                written = repository.write(
                    change, connection, arguments.replace,
                ) if not arguments.dry_run else {}
            except (OSError, ValueError, KeyError, sqlite3.Error,
                    ET.ParseError, repository.Conflict) as error:
                refused += 1
                print(f"  {usm.name}: not imported -- {error}", file=stream)
                continue
            imported += 1
            for table, count in written.items():
                totals[table] = totals.get(table, 0) + count
            print(f"  {usm.name}: {len(change)} row(s)"
                  f"{' (dry run)' if arguments.dry_run else ''}", file=stream)
    finally:
        connection.close()

    print(f"{imported} USM(s) imported, {refused} refused", file=stream)
    for table, count in sorted(totals.items(), key=lambda item: -item[1]):
        print(f"  {count:8}  {table}", file=stream)
    return 1 if refused and not imported else 0
