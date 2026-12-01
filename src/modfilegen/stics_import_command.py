"""``agriscale import --model stics``: a workspace into MasterInput.

The STICS half of one ``import`` command; ``import_command``
dispatches on ``--model``, so a reader has one command to learn and
one ``--help`` to read rather than two telling half the story each.

Reads ``usms.xml`` and, for each simulation unit, the files it names --
its soil out of ``sols.xml``, its initialisation, its station, its daily
climates and one technical and observation file per plant -- and writes
one simulation per USM.

Every USM is imported as **one simulation of one season**, because the
chaining a rotation would need is not recorded anywhere in a workspace
(see ``Importer/SticsImporter/workspace.py``). A rotation is declared
afterwards in MasterInput. An intercrop is different: it is in the file,
and becomes a second ``PlantOrder`` of the same season.

All selected USMs are validated before writing. A refused USM leaves the
previous database unchanged. Successful imports replace experiment data and
outputs together, retaining reference catalogues.
"""
from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import List, Optional, Tuple
import xml.etree.ElementTree as ET

from modfilegen.Importer import repository
from modfilegen.Importer.changeset import ChangeSet
from modfilegen.Importer.SticsImporter.catalogues import Catalogues
from modfilegen.Importer.SticsImporter.defaults import DefaultPlan
from modfilegen.Importer.SticsImporter import identity
from modfilegen.Importer.SticsImporter.climate import read_climate
from modfilegen.Importer.SticsImporter.initial import read_initial_conditions
from modfilegen.Importer.SticsImporter.mapping import (
    UsmSources, map_simulation)
from modfilegen.Importer.SticsImporter.observations import read_observations
from modfilegen.Importer.SticsImporter.plant import grown_cultivar
from modfilegen.Importer.SticsImporter.plant_text import (
    missing_v11_parameters, refusal, write_plant_text)
from modfilegen.Importer.SticsImporter.soil import find_soil
from modfilegen.Importer.SticsImporter.station import read_station
from modfilegen.Importer.SticsImporter.technical import read_technical
from modfilegen.Importer.SticsImporter.workspace import Usm, Workspace, read_workspace

__all__ = ["add_arguments", "perform", "plant_files", "read_usm_sources"]


def add_arguments(parser):
    parser.add_argument(
        "workspace", type=Path,
        help="a STICS XML workspace: the directory holding usms.xml")
    parser.add_argument(
        "--master-input", required=True, type=Path,
        help="the MasterInput database to write into")
    parser.add_argument("--models-dictionary", required=True, type=Path)
    parser.add_argument(
        "--plants", type=Path, default=None,
        help="the directory holding the *_plt.xml files (default: the"
             " workspace, then its sibling plant/ -- which is where a"
             " JavaSTICS installation keeps them)")
    parser.add_argument(
        "--cultivars", type=Path, default=None,
        help="write each plant file's STICS text form into this directory,"
             " which is the --cultivars folder `agriscale run` then reads."
             " ListCultOption.FicPlt names the text file either way, since"
             " that is what the engine reads; without this option the"
             " files have to be produced some other way")
    parser.add_argument(
        "--successive", action="append", default=None, metavar="A,B,C",
        help="import these USMs as one succession, in the order given:"
             " one management of several SeasonOrder rows and one"
             " simulation spanning them. Repeatable. The chaining is in no"
             " file of a workspace, so it has to be named here")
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


def _why_not_a_chain(members) -> Optional[str]:
    """Why these USMs cannot be one succession, or ``None`` if they can.

    A STICS succession runs its seasons one after another on one field,
    so it stands on one soil, draws its weather from one station and
    advances through the years. All three are in ``usms.xml``, so the
    request can be refused before a single file is opened.

    Checked rather than trusted, because the mistake is silent:
    ``Miscanthus_2006`` to ``Miscanthus_2015`` share a soil and a station
    over ten consecutive years and are ten independent simulations of a
    perennial, so a chain that merely looks plausible proves nothing --
    which is exactly why the chaining has to be named and cannot be
    inferred.
    """
    names = " -> ".join(one.name for one in members)
    soils = sorted({one.soil_name for one in members})
    if len(soils) > 1:
        return (f"{names} cannot be one succession: it stands on"
                f" {len(soils)} soils, {soils}, and a succession runs on"
                " one field")
    stations = sorted({one.station_file or "" for one in members})
    if len(stations) > 1:
        return (f"{names} cannot be one succession: its weather comes from"
                f" {stations}, and a succession runs in one place")
    years = [one.years[0] for one in members]
    if years != sorted(years):
        return (f"{names} cannot be one succession in that order: its"
                f" climate years are {years}, which go backwards -- name"
                " the seasons in the order they are grown")
    return None


def plant_directories(workspace: Workspace, given: Optional[Path] = None):
    """Where to look for a ``*_plt.xml``, in order.

    A workspace names its plant files and does not hold them: all 36 of
    JavaSTICS' ``example`` live in the installation's ``plant/``
    directory, none in the workspace itself.

    ``plant/`` is looked for on both sides of the workspace, because the
    two layouts in use put it in different places. Under a JavaSTICS
    installation the workspace is a sibling of ``plant/``, so it is the
    parent's. A migrated workspace carries its own: ``stics_data_v11``
    holds ``usms.xml`` and ``plant/cowpea_plt.xml`` together, and looking
    only beside it left ``Sorghum_intercropping_F120`` with an unnamed
    cultivar while the file it named was one directory down.
    """
    if given is not None:
        return (Path(given),)
    return (
        workspace.directory,
        workspace.directory / "plant",
        workspace.directory.parent / "plant",
    )


def plant_files(usms, directories):
    """Every ``*_plt.xml`` these USMs name, resolved, by the name they used.

    The same search ``_named_cultivar`` makes, kept in one place because
    the two have to agree: the file a cultivar was named out of is the
    file whose text form the engine will read.
    """
    found = {}
    for usm in usms:
        for plant in usm.grown_plants:
            name = plant.plant_file
            if not name or name in found:
                continue
            for directory in directories:
                candidate = Path(directory) / name
                if candidate.is_file():
                    found[name] = candidate
                    break
    return found


def _named_cultivar(directories, filename, index, usm_name, problems):
    """The variety a plant it grows is called, or ``None`` with a note.

    A missing plant file does not cost the USM: the name is what makes a
    row readable, not what makes the simulation run, and losing 48 USMs
    over a cosmetic field would be the wrong trade.
    """
    if not filename:
        return None
    for directory in directories:
        candidate = directory / filename
        if candidate.is_file():
            try:
                return grown_cultivar(candidate, index)
            except (OSError, ValueError, ET.ParseError) as error:
                problems.append(f"{usm_name}: {error}")
                return None
    problems.append(
        f"{usm_name}: no {filename} in"
        f" {', '.join(str(one) for one in directories)}, so its cultivar"
        " stays unnamed"
    )
    return None


def read_usm_sources(
    workspace: Workspace, usm: Usm, plants: Optional[Path] = None,
    problems: Optional[List[str]] = None,
) -> UsmSources:
    """Open every file one USM names, and refuse by name what is missing."""
    notes = problems if problems is not None else []
    directories = plant_directories(workspace, plants)
    soil = find_soil(usm.soil_name, workspace.path("sols.xml"))

    climates = []
    named = {usm.climate_first, usm.climate_second}
    for name in usm.climate_files:
        path = workspace.path(name)
        if not path.is_file():
            if name in named:
                raise ValueError(f"{usm.name}: no climate file {name}")
            # A year reached by the pattern rather than by name: reported
            # and not refused, since the weather-coverage check at run time
            # is what decides whether the gap matters.
            notes.append(
                f"{usm.name}: no {name} for a year the window covers,"
                " so that year has no weather")
            continue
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
    cultivars: List[Optional[str]] = []
    for plant in usm.grown_plants:
        if not plant.technical_file:
            raise ValueError(
                f"{usm.name}: plant {plant.dominance} names no technical file,"
                " so nothing says when it was sown"
            )
        one = read_technical(workspace.path(plant.technical_file))
        technical.append(one)
        # Neither file names the crop on its own: the technical file
        # gives an index and the plant file the varieties it counts in.
        cultivars.append(_named_cultivar(
            directories, plant.plant_file, one.variety_index, usm.name, notes))
        if plant.observation_file:
            path = workspace.path(plant.observation_file)
            observations.append(read_observations(path) if path.is_file() else None)
        else:
            observations.append(None)

    return UsmSources(
        usm=usm, soil=soil, climates=tuple(climates), initial=initial,
        station=station, technical=tuple(technical),
        observations=tuple(observations), cultivars=tuple(cultivars),
    )


def perform(arguments, stream) -> int:
    try:
        workspace = read_workspace(arguments.workspace)
    except (OSError, ValueError, ET.ParseError) as error:
        print(f"the workspace could not be read: {error}", file=stream)
        return 2
    dictionary_path = getattr(arguments, 'models_dictionary', None)
    if not dictionary_path or not Path(dictionary_path).is_file():
        print('STICS needs --models-dictionary pointing to an existing database', file=stream)
        return 2
    database = Path(arguments.master_input)
    if not database.is_file():
        print(f"no such MasterInput database: {database}", file=stream)
        return 2

    for problem in workspace.problems:
        print(f"  usms.xml: {problem}", file=stream)

    known = {usm.name: usm for usm in workspace.usms}
    chains: List[Tuple[str, List[Usm]]] = []
    chained: set = set()
    for group in arguments.successive or ():
        names = [name.strip() for name in group.split(",") if name.strip()]
        absent = [name for name in names if name not in known]
        if absent:
            print(f"no such USM in this workspace: {', '.join(absent)}",
                  file=stream)
            return 2
        if len(names) < 2:
            print(f"--successive {group!r} names one USM; a succession needs"
                  " at least two", file=stream)
            return 2
        repeated = sorted(name for name in names if name in chained)
        if repeated:
            print(f"{', '.join(repeated)} is in more than one succession,"
                  " and a season belongs to one management", file=stream)
            return 2
        members = [known[name] for name in names]
        # Checked here, from usms.xml alone, and before anything is
        # imported: a chain that cannot hold is a mistake in the request
        # and not a defect in the data, so it stops the run rather than
        # being reported alongside 46 successful USMs.
        broken = _why_not_a_chain(members)
        if broken:
            print(broken, file=stream)
            return 2
        chained.update(names)
        # The management takes the first season's name, which is how the
        # chain is recognised again in MasterInput.
        chains.append((names[0], [known[name] for name in names]))

    wanted = set(arguments.usm or ())
    missing = wanted - set(known)
    if missing:
        print(f"no such USM in this workspace: {', '.join(sorted(missing))}",
              file=stream)
        return 2
    usms = [
        usm for usm in workspace.usms
        if usm.name not in chained and (not wanted or usm.name in wanted)
    ]
    if not usms and not chains:
        print("no USM to import", file=stream)
        return 2

    name = identity.experiment(Path(arguments.workspace).resolve().name)
    connection = sqlite3.connect(str(database))
    if database.resolve() == Path(dictionary_path).resolve():
        connection.close()
        print('MasterInput and ModelsDictionary must be separate files', file=stream)
        return 2
    dictionary = sqlite3.connect(str(dictionary_path))
    plan = None
    imported = refused = 0
    totals = {}
    pending = {}
    try:
        # Two of a workspace's values are classified in MasterInput rather
        # than stored, so only the target database can name them.
        catalogues = Catalogues.read(connection)
        plan = DefaultPlan(dictionary, connection)
        plan.general(workspace.directory if hasattr(workspace, 'directory') else Path(arguments.workspace))
        work = [(usm.name, [usm], None) for usm in usms]
        work += [(name, members, name) for name, members in chains]
        for label, members, management in work:
            try:
                notes: List[str] = []
                seasons = [
                    read_usm_sources(workspace, one, arguments.plants, notes)
                    for one in members
                ]
                for note in notes:
                    print(f"  {note}", file=stream)
                printed_notes = list(notes)
                change = map_simulation(
                    seasons, name, management, catalogues, notes)
                for note in notes[len(printed_notes):]:
                    print(f"  {note}", file=stream)
                printed_notes = list(notes)
                plan.simulation(seasons, change)
                # Plan the complete workspace before replacing any existing data.
                batch = {}
                for row in change.all_rows():
                    key = (row.table, row.identity())
                    previous = pending.get(key)
                    if previous is not None and previous.values != row.values:
                        raise ValueError(f'conflicting workspace row: {key}')
                    batch[key] = row
                pending.update(batch)
                written = {}
            except (OSError, ValueError, KeyError, sqlite3.Error,
                    ET.ParseError, repository.Conflict) as error:
                refused += 1
                print(f"  {label}: not imported -- {error}", file=stream)
                continue
            imported += 1
            for table, count in written.items():
                totals[table] = totals.get(table, 0) + count
            seasons_note = (
                f", {len(members)} seasons" if len(members) > 1 else "")
            print(f"  {label}: {len(change)} row(s){seasons_note}"
                  f"{' (dry run)' if arguments.dry_run else ''}", file=stream)
        # The plant files before the database, and outside the
        # transaction: a workspace whose plant files cannot be written is
        # not importable into something runnable, and finding that out
        # after the commit would leave a database naming files that do not
        # exist.
        if not refused:
            resolved = plant_files(
                [usm for _, members, _ in work for usm in members],
                plant_directories(workspace, arguments.plants),
            )
            # Every file checked before any is written, so a workspace
            # that cannot be converted whole leaves no half-filled
            # cultivars folder behind.
            short = {
                name: missing_v11_parameters(source)
                for name, source in sorted(resolved.items())
            }
            short = {name: names for name, names in short.items() if names}
            if arguments.cultivars is None:
                print("  no --cultivars: ListCultOption.FicPlt names the"
                      " text plant files and this import has not written"
                      " them. Run again with --cultivars DIR, the folder"
                      " `agriscale run --cultivars` then reads", file=stream)
                if short:
                    # Said now rather than on the next run: --cultivars
                    # would refuse this workspace, and knowing why before
                    # trying is the whole point of saying anything.
                    description = ('is a v10 plant file' if len(short) == 1
                                   else 'are v10 plant files')
                    print(f"  {', '.join(sorted(short))}"
                          f" {description} without the height formalism,"
                          " so --cultivars would refuse this workspace;"
                          " run agriscale stics-migrate first", file=stream)
            elif short:
                for name, names in sorted(short.items()):
                    print(f"workspace not imported -- "
                          f"{refusal(resolved[name], names)}", file=stream)
                return 1
            elif arguments.dry_run:
                print(f"  {len(resolved)} plant file(s) to write into"
                      f" {arguments.cultivars} (dry run)", file=stream)
            else:
                try:
                    for name, source in sorted(resolved.items()):
                        written = write_plant_text(source, arguments.cultivars)
                        print(f"  {name} -> {written}", file=stream)
                except (OSError, ValueError, ET.ParseError) as error:
                    print(f"workspace not imported -- {error}", file=stream)
                    return 1
        if not arguments.dry_run and not refused:
            try:
                connection.execute('ATTACH DATABASE ? AS imported_dictionary', (str(dictionary_path),))
                connection.execute('BEGIN')
                plan.publish(connection)
                totals = repository.write(
                    ChangeSet(name, rows=tuple(pending.values()) + tuple(plan.rows.values())), connection,
                    arguments.replace, clear_existing=True,
                )
                print("  replaced previous experiment data and outputs; reference catalogues retained", file=stream)
            except (ValueError, sqlite3.Error, repository.Conflict) as error:
                connection.rollback()
                print(f"workspace not imported -- {error}", file=stream)
                return 1
        elif refused and not arguments.dry_run:
            print("workspace not written: an USM was refused; previous data retained", file=stream)
        from collections import Counter
        summary = Counter(e['state'] for e in plan.events)
        print('  dictionary parameters: ' + ', '.join(f'{n} {state}' for state, n in sorted(summary.items())), file=stream)
        # Explicitly expose unsupported source values; no silent coverage claim.
        for event in plan.events:
            if event['state'] == 'unmapped':
                print(f"  unmapped: {event['table']}.{event['parameter']} ({event['source']})", file=stream)
            elif event['state'] == 'partial':
                # Read whole, storable in part: the first value is kept and the
                # rest is named here, so the loss is on the record.
                print(f"  kept in part: {event['table']}.{event['parameter']}"
                      f" = {event['value']} ({event['source']})", file=stream)
    except (ValueError, sqlite3.Error, ET.ParseError, OSError) as error:
        connection.rollback()
        print(f"workspace not imported -- {error}", file=stream)
        return 1
    finally:
        if plan is not None:
            plan.close()
        dictionary.close()
        connection.close()

    print(f"{imported} USM(s) imported, {refused} refused", file=stream)
    for table, count in sorted(totals.items(), key=lambda item: -item[1]):
        print(f"  {count:8}  {table}", file=stream)
    return 1 if refused else 0
