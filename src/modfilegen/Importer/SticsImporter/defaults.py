"""Dictionary baselines and scoped differences for STICS v11 imports.

The first encountered XML value establishes the imported baseline, even when
an older import populated OtherSource. Later values are compared by the
Variables type through ParameterResolver. Plant files remain external.
All SQL publication is owned by the command's cross-database transaction.
"""
from dataclasses import dataclass
from pathlib import Path
import sqlite3
import xml.etree.ElementTree as ET

from modfilegen.parameter_resolver import ParameterResolver
from modfilegen.Importer.changeset import Row
from . import identity
from .parameters import read_block

MODEL = 'sticsv11'
GENERAL_TABLES = ('st_tempopar', 'st_tempopar_2', 'st_tempopar_3')


@dataclass(frozen=True)
class Context:
    table: str
    owner: tuple = ()  # (override table, identifier columns/values)
    layer: int = 0


class DefaultPlan:
    """Build a reversible dictionary snapshot and explicit provenance events."""

    def __init__(self, dictionary, master):
        self.dictionary = sqlite3.connect(':memory:')
        dictionary.backup(self.dictionary)
        self.resolver = ParameterResolver(self.dictionary, master)
        self.definitions = {}
        # A Champ whose ACMEinputField names a MasterInput column is not a
        # dictionary parameter at all: its value lives in that column, which
        # the shared-row mapper writes and the exporters read. STICS
        # `densitesem` is `CropManagement.sdens`, `iplt0` is `SowingDate`,
        # `variete` is `IdcultivarStics`, `paramsol.albedo` is `Soil.albedo`.
        # Treating one as a parameter writes the value twice and, worse,
        # moves the dictionary default: the first sorghum sown at 6 plants
        # per m2 turned fictec1.densitesem's 110 into 6 for every simulation
        # that falls back on it. The station block used to exclude latitude
        # and altisimul by hand; those are exactly this rule's two station
        # rows, so the hand-written list is gone.
        self.shared = {}
        for table, name, column in self.dictionary.execute(
                "SELECT [Table], Champ, ACMEinputField FROM Variables"
                " WHERE lower(model)=?", (MODEL,)):
            key = (table.casefold(), name.casefold())
            if key in self.definitions:
                raise ValueError(f'ambiguous Variables definition: {key}')
            self.definitions[key] = (table, name)
            column = (column or '').strip()
            if column and column.casefold() != 'null':
                self.shared[key] = column
        self.baselines = {}
        self.rows = {}
        self.scopes = {}
        self.events = []

    def close(self):
        self.dictionary.close()

    def add(self, context, name, raw, source):
        if raw is None or not str(raw).strip():
            return
        key = (context.table.casefold(), name.casefold())
        if key in self.shared:
            self.events.append(dict(state='shared', table=context.table,
                                    parameter=name, source=source, value=raw,
                                    column=self.shared[key]))
            return
        definition = self.definitions.get(key)
        if definition is None:
            self.events.append(dict(state='unmapped', table=context.table, parameter=name,
                                    source=source, value=raw))
            return
        table, champ = definition
        # Use precisely the resolver's dictionary typing, including numeric equality.
        value = self.resolver.convert_parameter_value(MODEL, table, champ, raw)
        scope_key = (key, context.owner, context.layer)
        if scope_key in self.scopes and self.scopes[scope_key] != value:
            raise ValueError(f'{source}: inconsistent values for shared scope {scope_key}')
        self.scopes[scope_key] = value
        if key not in self.baselines:
            self.baselines[key] = str(raw)
            self.dictionary.execute(
                'UPDATE Variables SET defaultValueOtherSource=? WHERE lower(model)=? '
                'AND lower([Table])=? AND lower(Champ)=?', (str(raw), MODEL, *key))
            state = 'baseline'
        elif value == self.resolver.definition_default(MODEL, table, champ):
            state = 'equal'
        else:
            if not context.owner:
                raise ValueError(f'{source}: conflicting global value for {table}.{champ}')
            target, identifiers = context.owner
            values = dict(identifiers, Model=MODEL, TargetTable=table, Parameter=champ, Value=str(raw))
            if target == 'SoilParameterOverrides':
                values['NumLayer'] = context.layer
            columns = tuple(k for k in values if k != 'Value')
            row = Row(target, values, columns)
            row_key = (target, row.identity())
            previous = self.rows.get(row_key)
            if previous is not None and previous.values != values:
                raise ValueError(f'{source}: inconsistent values for shared scope {row_key}')
            self.rows[row_key] = row
            state = 'override'
        self.events.append(dict(state=state, table=table, parameter=champ, source=source,
                                value=raw, owner=dict(context.owner[1]) if context.owner else {}))

    def block(self, context, root, source):
        """Read scalar params/options; never mistake intervention rows for defaults."""
        block = read_block(root)
        for name, raw in {**block.params, **block.options}.items():
            self.add(context, name, raw, source)

    def general(self, workspace):
        for filename, tables in (('param_gen.xml', GENERAL_TABLES),
                                 ('param_newform.xml', ('st_tempoparv6',))):
            path = workspace / filename
            if not path.is_file():
                continue
            root = ET.parse(path).getroot()
            block = read_block(root)
            for name, raw in {**block.params, **block.options}.items():
                name = 'code_humirac' if name == 'humirac' else name
                candidates = [t for t in tables if (t, name.casefold()) in self.definitions]
                if len(candidates) > 1:
                    raise ValueError(f'{path}: ambiguous general parameter {name}')
                self.add(Context(candidates[0] if candidates else tables[0]), name, raw, str(path))

    def simulation(self, seasons, change):
        """Use the very same generated identifiers as the shared-row mapper."""
        management = change.rows_of('CropManagement')
        for season_order, sources in enumerate(seasons, 1):
            usm = sources.usm
            soil_id = identity.soil(sources.soil.name)
            soil = sources.soil
            context = Context('paramsol', ('SoilParameterOverrides', (('IdSoil', soil_id),)))
            for name, raw in {**soil.model_parameters, **soil.options}.items():
                self.add(context, name, raw, soil.source_file)
            for layer in soil.layers:
                for name, raw in (layer.model_parameters or {}).items():
                    self.add(Context(context.table, context.owner, layer.number), name, raw, soil.source_file)
            if sources.station:
                point_id = change.rows_of('Coordinates')[0].values['idPoint']
                context = Context('station', ('PointParameterOverrides', (('idPoint', point_id),)))
                self.block(context, ET.parse(sources.station.source_file).getroot(),
                           sources.station.source_file)
            for index, technical in enumerate(sources.technical):
                crop = next(r for r in management if r.values['SeasonOrder'] == season_order
                            and r.values['PlantOrder'] == index + 1)
                owner = ('CropManagementParameterOverrides', tuple(
                    (k, crop.values[k]) for k in ('idMangt', 'SeasonOrder', 'PlantOrder')))
                self.block(Context(f'fictec{index + 1}', owner),
                           ET.parse(technical.source_file).getroot(), technical.source_file)
            if sources.initial:
                ini = sources.initial
                context = Context('ficini', ('InitialConditionsParameterOverrides',
                                  (('idIni', identity.initial_conditions(usm.name)),)))
                root = ET.parse(ini.source_file).getroot()
                for plant in root.findall('plante'):
                    dominance = int(plant.get('dominance', '1'))
                    if dominance > len(usm.grown_plants):
                        continue
                    suffix = '' if dominance == 1 else '_2'
                    for node in plant.iter():
                        if node.tag == 'option':
                            name, raw = node.get('nomParam'), node.get('choix')
                        elif not len(node) and node.tag != 'horizon':
                            name, raw = node.tag, node.text
                        else:
                            continue
                        if name:
                            self.add(context, name + suffix, raw, ini.source_file)
                    horizons = plant.findall('densinitial/horizon')
                    if horizons:
                        self.add(context, 'densinitial' + suffix, horizons[0].text, ini.source_file)
                        # The v11 writer emits one density and four zeroes, so a
                        # profile of root densities cannot be carried whole. That
                        # is a limit of the export, not a defect in the source:
                        # reported like an unmapped parameter rather than raised,
                        # because refusing would take the whole workspace with it
                        # -- colza, fetuque, prairie, timothy and vigne of the
                        # JavaSTICS example all declare one, and a refusal there
                        # writes nothing at all.
                        deeper = [n.text for n in horizons[1:] if float(n.text or 0) != 0]
                        if deeper:
                            profile = ' '.join((n.text or '').strip() for n in horizons)
                            self.events.append(dict(
                                state='partial', table=context.table,
                                parameter='densinitial' + suffix,
                                source=ini.source_file, value=profile))
                for node in root.findall('snow/*'):
                    self.add(context, node.tag, node.text, ini.source_file)

    def publish(self, connection):
        """Called after ATTACH and BEGIN, before the experiment write/commit."""
        for (table, name), raw in self.baselines.items():
            connection.execute(
                'UPDATE imported_dictionary.Variables SET defaultValueOtherSource=? '
                'WHERE lower(model)=? AND lower([Table])=? AND lower(Champ)=?',
                (raw, MODEL, table, name))
