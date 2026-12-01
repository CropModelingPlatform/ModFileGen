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
#: The general files spell one parameter two ways across v11 revisions:
#: `param_newform.xml` carries `code_humirac` here and `humirac` elsewhere,
#: and the dictionary declares `humirac`. Tried only when the literal name
#: is not declared, so either spelling maps and neither is imposed.
GENERAL_ALIASES = {'code_humirac': 'humirac', 'humirac': 'code_humirac'}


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
            self.override(context, table, champ, raw, source)
            state = 'override'
        self.events.append(dict(state=state, table=table, parameter=champ, source=source,
                                value=raw, owner=dict(context.owner[1]) if context.owner else {}))

    def override(self, context, table, champ, raw, source):
        """One scoped difference, as the override row its owner takes.

        Split out of :meth:`add` because a shared Champ needs it too.
        `profmes` is declared as `SoilTotalDepth`, so it never reaches the
        dictionary plan, and yet in STICS it is a property of the
        measurement and can differ from the soil's depth -- 160 against
        155 in the workspace this was found on. The writer already reads a
        management override for it, so the difference has somewhere to go.
        """
        target, identifiers = context.owner
        values = dict(identifiers, Model=MODEL, TargetTable=table,
                      Parameter=champ, Value=str(raw))
        if target == 'SoilParameterOverrides':
            values['NumLayer'] = context.layer
        columns = tuple(k for k in values if k != 'Value')
        row = Row(target, values, columns)
        row_key = (target, row.identity())
        previous = self.rows.get(row_key)
        if previous is not None and previous.values != values:
            raise ValueError(
                f'{source}: inconsistent values for shared scope {row_key}')
        self.rows[row_key] = row
        return row

    def block(self, context, root, source):
        """Read scalar params/options; never mistake intervention rows for defaults."""
        block = read_block(root)
        for name, raw in {**block.params, **block.options}.items():
            self.add(context, name, raw, source)

    @staticmethod
    def _general_values(root):
        """Every scalar of a general file, a sectioned one carrying its index.

        `param_gen.xml` states a parameter once per `<choix>` of an
        `<option>`: `masvolcx` ten times, one per type of pebble, `akres`
        twenty-one times, one per type of residue. Flattened into one dict
        the last value wins and the name matches nothing, which is why all
        23 of them came back unmapped. The dictionary names them by the
        position of the section -- `masvolcx1` to `masvolcx10`, `akres1` to
        `akres7` in `st_tempopar_2` and `akres8` to `akres21` in `_3` -- and
        the `code` attribute equals that position in every `<option>` of
        both files, with no nesting anywhere: checked, not assumed.

        Yields `(name, index, value)`, `index` being ``None`` outside a
        section. It is only a candidate: a single-choice section is declared
        bare (`tnitmax`, `Kamm`, `fnx`), so the caller tries the indexed
        name and falls back to the plain one.
        """
        parents = {child: parent for parent in root.iter() for child in parent}
        for node in root.iter():
            if node.tag == 'option':
                name, raw = node.get('nomParam'), node.get('choix')
            elif node.tag == 'param':
                # Stripped, as read_params does: a baseline is stored as the
                # text it was read as, so the two readers must agree on it.
                name, raw = node.get('nom'), (node.text or '').strip()
            else:
                continue
            if not name:
                continue
            index = None
            walk = node
            while walk in parents:
                walk = parents[walk]
                if walk.tag == 'choix':
                    index = walk.get('code')
                    break
            yield name.strip(), index, raw

    def _general_name(self, name, index, tables):
        """The Champ these tables declare for this name, and which table.

        The indexed name first, then the plain one, then the alias -- the
        dictionary deciding rather than the file's spelling.
        """
        spellings = []
        if index is not None:
            spellings.append(f'{name}{index}')
        spellings.append(name)
        alias = GENERAL_ALIASES.get(name.casefold())
        if alias:
            spellings.append(alias)
        for spelling in spellings:
            found = [t for t in tables
                     if (t, spelling.casefold()) in self.definitions]
            if len(found) > 1:
                raise ValueError(f'ambiguous general parameter {spelling}')
            if found:
                return spelling, found[0]
        return spellings[0], tables[0]

    @staticmethod
    def general_paths(workspace, filename):
        """Where a general file may be, in order, as ``plant/`` is searched.

        The two layouts differ the same way they do for plant files. A
        JavaSTICS installation keeps them in ``config/`` beside the
        workspace: ``JavaSTICS-v11.0.0/config/param_gen.xml`` serves
        ``JavaSTICS-v11.0.0/example``. A migrated workspace carries them at
        its root, as ``stics_data_v11`` does. Looking only at the root read
        no general parameters at all for an installation workspace, and
        silently -- the file simply was not there.
        """
        workspace = Path(workspace)
        return (
            workspace / filename,
            workspace / 'config' / filename,
            workspace.parent / 'config' / filename,
        )

    def general(self, workspace):
        for filename, tables in (('param_gen.xml', GENERAL_TABLES),
                                 ('param_newform.xml', ('st_tempoparv6',))):
            path = next((one for one in self.general_paths(workspace, filename)
                         if one.is_file()), None)
            if path is None:
                continue
            root = ET.parse(path).getroot()
            for name, index, raw in self._general_values(root):
                try:
                    champ, table = self._general_name(name, index, tables)
                except ValueError as error:
                    raise ValueError(f'{path}: {error}') from error
                self.add(Context(table), champ, raw, str(path))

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
                table = f'fictec{index + 1}'
                context = Context(table, owner)
                self.block(context, ET.parse(technical.source_file).getroot(),
                           technical.source_file)
                self.measurement_depth(context, technical, soil)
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

    def measurement_depth(self, context, technical, soil):
        """`profmes` as a management override when it is not the soil's depth.

        The one shared Champ of the five whose column belongs to another
        thing entirely. `ACMEinputField` sends `fictec.profmes` to
        `Soil.SoilTotalDepth`, so the import stored nothing and the writer
        emitted the soil's depth: 155 where `Sorg_tec.xml` says 160, 135
        where `Cowpea_tec.xml` says 140. In STICS it is the depth the water
        and nitrogen balances are reported over and so a property of the
        management; in MasterInput it is a property of the soil. Where the
        two agree nothing is written, which is the same rule the rest of
        the plan follows.
        """
        depth = technical.params_number('profmes')
        if depth is None:
            return
        total = soil.total_depth
        if total is not None and abs(float(depth) - float(total)) < 1e-9:
            self.events.append(dict(
                state='shared', table=context.table, parameter='profmes',
                source=technical.source_file, value=depth,
                column='SoilTotalDepth'))
            return
        raw = technical.params.get('profmes', str(depth))
        self.override(context, context.table, 'profmes', raw,
                      technical.source_file)
        self.events.append(dict(
            state='override', table=context.table, parameter='profmes',
            source=technical.source_file, value=raw,
            owner=dict(context.owner[1]) if context.owner else {}))

    def publish(self, connection):
        """Called after ATTACH and BEGIN, before the experiment write/commit."""
        for (table, name), raw in self.baselines.items():
            connection.execute(
                'UPDATE imported_dictionary.Variables SET defaultValueOtherSource=? '
                'WHERE lower(model)=? AND lower([Table])=? AND lower(Champ)=?',
                (raw, MODEL, table, name))
