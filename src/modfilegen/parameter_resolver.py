from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Iterable, Optional
import sqlite3

@dataclass(frozen=True)
class SingleIdLevel:
    """An override level qualified by one identifier.

    Three levels have this shape -- a point, a cultural operation, a set of
    initial conditions -- and differ only in the table they live in and the
    column that names the thing. The soil level has NumLayer and the
    crop-season level has (SeasonOrder, PlantOrder), so they keep their own
    loaders.
    """

    name: str
    table: str
    id_column: str

    @property
    def missing_table_message(self):
        return f"no such table: {self.table.casefold()}"


#: The levels :class:`ParameterResolver` serves through the shared loader.
SINGLE_ID_LEVELS = {
    level.name: level
    for level in (
        SingleIdLevel("point", "PointParameterOverrides", "idPoint"),
        SingleIdLevel(
            "operation", "OperationParameterOverrides", "idOperation"
        ),
        SingleIdLevel(
            "initial_conditions",
            "InitialConditionsParameterOverrides",
            "idIni",
        ),
    )
}


@dataclass(frozen=True)
class ParameterDefinition:
    name: str
    value_type: Optional[str]
    minimum: Optional[float]
    maximum: Optional[float]
    default_value: Any

class ParameterResolver:
    def __init__(
        self,
        model_dictionary_connection: sqlite3.Connection,
        master_input_connection: sqlite3.Connection,
    ):
        self._model_dictionary = model_dictionary_connection
        self._master_input = master_input_connection

        self._definitions = {}
        self._overrides = {}
        self._layer_overrides = {}
        self._resolved = {}
        self._prefetched = set()
        self._management_overrides = {}
        self._management_resolved = {}
        self._prefetched_managements = set()
        self._single_id_overrides = {
            name: {} for name in SINGLE_ID_LEVELS
        }
        self._single_id_resolved = {
            name: {} for name in SINGLE_ID_LEVELS
        }
        self._prefetched_single_ids = {
            name: set() for name in SINGLE_ID_LEVELS
        }
        self._point_overrides = self._single_id_overrides["point"]
        self._point_resolved = self._single_id_resolved["point"]
        self._prefetched_points = self._prefetched_single_ids["point"]
        
    @staticmethod
    def _normalize(value):
        if value is None:
            return None
        return str(value).strip().casefold()
    
    def _convert_value(self, raw_value, definition):
        if raw_value is None:
            return None

        value_type = self._normalize(definition.value_type)

        if value_type in {"integer", "int"}:
            return int(raw_value)

        if value_type in {
            "double",
            "float",
            "real",
            "numeric",
            "decimal",
        }:
            return float(raw_value)

        if value_type in {"boolean", "bool", "bit"}:
            return self._convert_boolean(raw_value)

        return str(raw_value)
    
    def _convert_boolean(self, raw_value):
        if isinstance(raw_value, bool):
            return raw_value

        normalized = self._normalize(raw_value)
        if normalized in {"1", "true", "yes"}:
            return True
        if normalized in {"0", "false", "no"}:
            return False

        raise ValueError(f"Cannot convert value '{raw_value}' to boolean.")

    @staticmethod
    def _placeholders(values):
        return ", ".join("?" for _ in values)

    def _has_column(self, table, column):
        rows = self._master_input.execute(f"PRAGMA table_info({table})").fetchall()
        return any(self._normalize(row[1]) == self._normalize(column) for row in rows)

    def _load_definitions(self, model, target_tables):
        tables = tuple(sorted(target_tables))
        query = f"""
            SELECT [Table], Champ, Type, Minnval, Maxval,
                   COALESCE(defaultValueOtherSource, Default_Value_Datamill)
            FROM Variables
            WHERE lower(model) = ?
              AND lower([Table]) IN ({self._placeholders(tables)})
        """
        rows = self._model_dictionary.execute(
            query, (model, *tables)
        ).fetchall()

        for target_table, name, value_type, minimum, maximum, default in rows:
            table_key = self._normalize(target_table)
            name_key = self._normalize(name)
            definition = ParameterDefinition(
                name=name,
                value_type=value_type,
                minimum=minimum,
                maximum=maximum,
                default_value=None,
            )
            definition = ParameterDefinition(
                name=name,
                value_type=value_type,
                minimum=minimum,
                maximum=maximum,
                default_value=self._convert_value(default, definition),
            )
            self._definitions.setdefault((model, table_key), {})[name_key] = definition

    def _load_overrides(self, model, target_tables, soil_ids):
        tables = tuple(sorted(target_tables))
        soils = tuple(sorted(soil_ids))
        if not soils:
            return

        # Databases created before NumLayer only hold whole-profile values.
        layer = (
            "NumLayer" if self._has_column("SoilParameterOverrides", "NumLayer") else "0"
        )
        # Keep batches below SQLite's commonly configured parameter limit.
        for offset in range(0, len(soils), 500):
            batch = soils[offset:offset + 500]
            query = f"""
                SELECT IdSoil, TargetTable, Parameter, Value, {layer}
                FROM SoilParameterOverrides
                WHERE lower(Model) = ?
                  AND lower(TargetTable) IN ({self._placeholders(tables)})
                  AND lower(IdSoil) IN ({self._placeholders(batch)})
            """
            try:
                rows = self._master_input.execute(
                    query, (model, *tables, *batch)
                ).fetchall()
            except sqlite3.OperationalError as exc:
                if "no such table: soilparameteroverrides" not in str(exc).casefold():
                    raise
                return

            for id_soil, target_table, parameter, raw_value, num_layer in rows:
                table_key = self._normalize(target_table)
                soil_key = self._normalize(id_soil)
                parameter_key = self._normalize(parameter)
                definition = self._definition_of(
                    model, table_key, parameter_key, target_table, parameter
                )
                value = self._convert_value(raw_value, definition)
                key = (model, table_key, soil_key)
                num_layer = int(num_layer or 0)
                if num_layer == 0:
                    self._overrides.setdefault(key, {})[parameter_key] = value
                else:
                    self._layer_overrides.setdefault(key, {}).setdefault(
                        num_layer, {}
                    )[parameter_key] = value

    def definition_default(self, model: str, target_table: str, parameter: str):
        """The resolved dictionary default of one Champ, or ``None``.

        The pair of default columns resolved in the documented order --
        ``defaultValueOtherSource`` first, ``Default_Value_Datamill`` only
        when it is empty -- and converted to the Champ's own type. The
        import asks this rather than reimplementing the rule, so the two
        directions cannot drift apart; ``None`` means the dictionary does
        not declare the parameter at all.
        """
        model_key = self._normalize(model)
        table_key = self._normalize(target_table)
        self._load_definitions(model_key, {table_key})
        definition = self._definitions.get((model_key, table_key), {}).get(
            self._normalize(parameter)
        )
        return None if definition is None else definition.default_value

    def convert_parameter_value(self, model, target_table, parameter, raw_value):
        """Convert a source value using the same definition as export defaults.

        Missing definitions are errors rather than untyped override values.
        """
        model_key = self._normalize(model)
        table_key = self._normalize(target_table)
        self._load_definitions(model_key, {table_key})
        definition = self._definition_of(
            model_key, table_key, self._normalize(parameter), target_table, parameter)
        return self._convert_value(raw_value, definition)

    def declares(self, model: str, target_table: str, parameter: str) -> bool:
        """Whether the ModelsDictionary declares this Champ of this table.

        An override of a Champ it does not declare is refused at prefetch,
        so an import that is about to write one should fail where the
        mistake is instead.
        """
        model_key = self._normalize(model)
        table_key = self._normalize(target_table)
        self._load_definitions(model_key, {table_key})
        return self._normalize(parameter) in self._definitions.get(
            (model_key, table_key), {}
        )

    def _definition_of(
        self, model, table_key, parameter_key, target_table, parameter
    ):
        """The dictionary definition an override row refers to.

        An override names a ``ModelsDictionary`` ``Champ``, not the name the
        model's own file gives the value: the row spacing is ``ROWSPC`` and
        the file writes it as ``PLRS``, and the converter does that
        translation. So a row naming the file's spelling has no definition,
        and refusing it is right -- a bare ``KeyError: 'plrs'`` simply does
        not say which row, which table, or what to write instead.
        """
        try:
            return self._definitions[(model, table_key)][parameter_key]
        except KeyError:
            known = sorted(self._definitions.get((model, table_key), {}))
            if not known:
                raise KeyError(
                    f"no {model!r} parameter is defined for table "
                    f"{target_table!r} in the ModelsDictionary, so an "
                    f"override of {parameter!r} cannot be resolved"
                ) from None
            raise KeyError(
                f"{parameter!r} is not a {model!r} parameter of "
                f"{target_table!r} in the ModelsDictionary. An override "
                f"names the dictionary Champ, not the name the model file "
                f"uses. Known: {', '.join(known)}"
            ) from None

    def prefetch(self, model: str, target_tables: Iterable[str], soil_ids: Iterable[str]):
        model_key = self._normalize(model)
        table_keys = {
            self._normalize(target_table)
            for target_table in target_tables
        }
        soil_keys = {
            self._normalize(id_soil)
            for id_soil in soil_ids
            if id_soil is not None
        }

        if not table_keys:
            return

        self._load_definitions(model_key, table_keys)
        self._load_overrides(model_key, table_keys, soil_keys)

        for table_key in table_keys:
            definitions = self._definitions.get((model_key, table_key), {})
            defaults = {
                name: definition.default_value
                for name, definition in definitions.items()
            }
            for soil_key in soil_keys:
                resolved = defaults.copy()
                resolved.update(
                    self._overrides.get((model_key, table_key, soil_key), {})
                )
                self._resolved[(model_key, table_key, soil_key)] = MappingProxyType(
                    resolved
                )
                self._prefetched.add((model_key, table_key, soil_key))

    def resolve(self, model: str, target_table: str, id_soil: str):
        key = (
            self._normalize(model),
            self._normalize(target_table),
            self._normalize(id_soil),
        )
        try:
            return self._resolved[key]
        except KeyError as exc:
            raise RuntimeError(
                "Parameters were not prefetched for "
                f"model={model!r}, table={target_table!r}, idSoil={id_soil!r}"
            ) from exc

    def resolve_layers(
        self,
        model: str,
        target_table: str,
        id_soil: str,
        layer_count: int,
        parameters: Optional[Iterable[str]] = None,
    ):
        """Return one read-only mapping per layer (1 to ``layer_count``).

        For each of ``parameters`` at layer k: the override with
        ``NumLayer = k``, else the whole-profile override (``NumLayer = 0``),
        else the ModelsDictionary default (``None`` when there is none). Raises
        ``ValueError`` for an
        override on a layer the soil does not have, or a layer override on a
        parameter that is not in ``parameters`` (a whole-soil parameter).
        Without ``parameters``, every known parameter is returned and that
        whole-soil check is skipped.
        """
        profile = self.resolve(model, target_table, id_soil)
        key = (
            self._normalize(model),
            self._normalize(target_table),
            self._normalize(id_soil),
        )
        by_layer = self._layer_overrides.get(key, {})
        if parameters is None:
            names = list(profile)
            names += sorted({name for values in by_layer.values() for name in values}
                            - set(names))
        else:
            names = [self._normalize(parameter) for parameter in parameters]
        for num_layer, values in sorted(by_layer.items()):
            if num_layer > layer_count:
                raise ValueError(
                    f"SoilParameterOverrides sets {sorted(values)} on layer "
                    f"{num_layer} of soil {id_soil!r}, which has {layer_count} "
                    f"layer(s) for {model}/{target_table}"
                )
            whole_soil = sorted(set(values) - set(names))
            if parameters is not None and whole_soil:
                raise ValueError(
                    f"SoilParameterOverrides sets whole-soil parameter(s) "
                    f"{whole_soil} on layer {num_layer} of soil {id_soil!r}; "
                    "use NumLayer = 0"
                )
        return tuple(
            MappingProxyType({
                name: by_layer.get(num_layer, {}).get(name, profile.get(name))
                for name in names
            })
            for num_layer in range(1, layer_count + 1)
        )

    def has_override(
        self,
        model: str,
        target_table: str,
        parameter: str,
        id_soil: str,
        layer: Optional[int] = None,
    ) -> bool:
        """Tell whether an explicit soil override applies to ``parameter``.

        Without ``layer``, only whole-profile overrides (``NumLayer = 0``)
        count. With ``layer``, an override of that layer counts too.
        """
        key = (
            self._normalize(model),
            self._normalize(target_table),
            self._normalize(id_soil),
        )
        name = self._normalize(parameter)
        if name in self._overrides.get(key, {}):
            return True
        return layer is not None and name in (
            self._layer_overrides.get(key, {}).get(int(layer), {})
        )

    def _load_management_overrides(self, model, target_tables, management_ids):
        tables = tuple(sorted(target_tables))
        managements = tuple(sorted(management_ids))
        for offset in range(0, len(managements), 500):
            batch = managements[offset:offset + 500]
            query = f"""
                SELECT idMangt, SeasonOrder, PlantOrder, TargetTable,
                       Parameter, Value
                FROM CropManagementParameterOverrides
                WHERE lower(Model) = ?
                  AND lower(TargetTable) IN ({self._placeholders(tables)})
                  AND lower(idMangt) IN ({self._placeholders(batch)})
            """
            try:
                rows = self._master_input.execute(
                    query, (model, *tables, *batch)
                ).fetchall()
            except sqlite3.OperationalError as exc:
                if "no such table: cropmanagementparameteroverrides" not in (
                    str(exc).casefold()
                ):
                    raise
                return
            for (
                management_id, season_order, plant_order, target_table,
                parameter, raw_value,
            ) in rows:
                table_key = self._normalize(target_table)
                parameter_key = self._normalize(parameter)
                definition = self._definition_of(
                    model, table_key, parameter_key, target_table, parameter
                )
                key = (
                    model, table_key, self._normalize(management_id),
                    int(season_order), int(plant_order),
                )
                self._management_overrides.setdefault(key, {})[
                    parameter_key
                ] = self._convert_value(raw_value, definition)

    def prefetch_management(
        self, model: str, target_tables: Iterable[str],
        management_ids: Iterable[str],
    ):
        """Preload model defaults and crop-management-specific overrides."""
        model_key = self._normalize(model)
        table_keys = {
            self._normalize(target_table) for target_table in target_tables
        }
        management_keys = {
            self._normalize(management_id)
            for management_id in management_ids
            if management_id is not None
        }
        if not table_keys:
            return

        self._load_definitions(model_key, table_keys)
        self._load_management_overrides(
            model_key, table_keys, management_keys
        )
        for table_key in table_keys:
            for management_key in management_keys:
                self._prefetched_managements.add(
                    (model_key, table_key, management_key)
                )

    def resolve_management(
        self, model: str, target_table: str, management_id: str,
        season_order: int = 1, plant_order: int = 1,
    ):
        model_key = self._normalize(model)
        table_key = self._normalize(target_table)
        management_key = self._normalize(management_id)
        prefetch_key = (model_key, table_key, management_key)
        if prefetch_key not in self._prefetched_managements:
            raise RuntimeError(
                "Parameters were not prefetched for "
                f"model={model!r}, table={target_table!r}, "
                f"idMangt={management_id!r}"
            )

        key = (
            model_key, table_key, management_key,
            int(season_order), int(plant_order),
        )
        if key not in self._management_resolved:
            definitions = self._definitions.get((model_key, table_key), {})
            resolved = {
                name: definition.default_value
                for name, definition in definitions.items()
            }
            resolved.update(self._management_overrides.get(key, {}))
            self._management_resolved[key] = MappingProxyType(resolved)
        return self._management_resolved[key]

    def has_management_override(
        self, model: str, target_table: str, parameter: str,
        management_id: str, season_order: int = 1, plant_order: int = 1,
    ) -> bool:
        key = (
            self._normalize(model), self._normalize(target_table),
            self._normalize(management_id), int(season_order), int(plant_order),
        )
        return self._normalize(parameter) in self._management_overrides.get(
            key, {}
        )

    def _load_single_id_overrides(self, level, model, target_tables, ids):
        tables = tuple(sorted(target_tables))
        identifiers = tuple(sorted(ids))
        overrides = self._single_id_overrides[level.name]
        for offset in range(0, len(identifiers), 500):
            batch = identifiers[offset:offset + 500]
            query = f"""
                SELECT {level.id_column}, TargetTable, Parameter, Value
                FROM {level.table}
                WHERE lower(Model) = ?
                  AND lower(TargetTable) IN ({self._placeholders(tables)})
                  AND lower({level.id_column}) IN ({self._placeholders(batch)})
            """
            try:
                rows = self._master_input.execute(
                    query, (model, *tables, *batch)
                ).fetchall()
            except sqlite3.OperationalError as exc:
                # A database older than the migration that adds the table
                # simply has no overrides at this level.
                if level.missing_table_message not in str(exc).casefold():
                    raise
                return
            for identifier, target_table, parameter, raw_value in rows:
                table_key = self._normalize(target_table)
                parameter_key = self._normalize(parameter)
                definition = self._definition_of(
                    model, table_key, parameter_key, target_table, parameter
                )
                key = (model, table_key, self._normalize(identifier))
                overrides.setdefault(key, {})[
                    parameter_key
                ] = self._convert_value(raw_value, definition)

    def _prefetch_single_id(self, level, model, target_tables, ids):
        model_key = self._normalize(model)
        table_keys = {
            self._normalize(target_table) for target_table in target_tables
        }
        id_keys = {
            self._normalize(identifier)
            for identifier in ids
            if identifier is not None
        }
        if not table_keys:
            return

        self._load_definitions(model_key, table_keys)
        self._load_single_id_overrides(level, model_key, table_keys, id_keys)
        overrides = self._single_id_overrides[level.name]
        resolved_cache = self._single_id_resolved[level.name]
        prefetched = self._prefetched_single_ids[level.name]
        for table_key in table_keys:
            definitions = self._definitions.get((model_key, table_key), {})
            defaults = {
                name: definition.default_value
                for name, definition in definitions.items()
            }
            for id_key in id_keys:
                key = (model_key, table_key, id_key)
                resolved = defaults.copy()
                resolved.update(overrides.get(key, {}))
                resolved_cache[key] = MappingProxyType(resolved)
                prefetched.add(key)

    def _resolve_single_id(self, level, model, target_table, identifier):
        key = (
            self._normalize(model), self._normalize(target_table),
            self._normalize(identifier),
        )
        try:
            return self._single_id_resolved[level.name][key]
        except KeyError as exc:
            raise RuntimeError(
                "Parameters were not prefetched for "
                f"model={model!r}, table={target_table!r}, "
                f"{level.id_column}={identifier!r}"
            ) from exc

    def _has_single_id_override(
        self, level, model, target_table, parameter, identifier
    ):
        key = (
            self._normalize(model), self._normalize(target_table),
            self._normalize(identifier),
        )
        return self._normalize(parameter) in (
            self._single_id_overrides[level.name].get(key, {})
        )

    # --- the point level: a weather station ---------------------------------

    def prefetch_point(
        self, model: str, target_tables: Iterable[str],
        point_ids: Iterable[str],
    ):
        """Preload model defaults and point-specific overrides."""
        self._prefetch_single_id(
            SINGLE_ID_LEVELS["point"], model, target_tables, point_ids
        )

    def resolve_point(self, model: str, target_table: str, point_id: str):
        return self._resolve_single_id(
            SINGLE_ID_LEVELS["point"], model, target_table, point_id
        )

    def has_point_override(
        self, model: str, target_table: str, parameter: str, point_id: str
    ) -> bool:
        return self._has_single_id_override(
            SINGLE_ID_LEVELS["point"], model, target_table, parameter,
            point_id,
        )

    # --- the operation level: one irrigation, fertiliser or tillage ---------

    def prefetch_operation(
        self, model: str, target_tables: Iterable[str],
        operation_ids: Iterable[str],
    ):
        """Preload model defaults and per-operation overrides.

        ``operation_ids`` are the ids the operation tables carry --
        ``idIrrigation``, ``idFertInorg``, ``idFertOrga``, ``IdTillOp`` --
        and ``target_tables`` says which family each row is about, since the
        reference is polymorphic.
        """
        self._prefetch_single_id(
            SINGLE_ID_LEVELS["operation"], model, target_tables, operation_ids
        )

    def resolve_operation(
        self, model: str, target_table: str, operation_id: str
    ):
        return self._resolve_single_id(
            SINGLE_ID_LEVELS["operation"], model, target_table, operation_id
        )

    def has_operation_override(
        self, model: str, target_table: str, parameter: str,
        operation_id: str,
    ) -> bool:
        return self._has_single_id_override(
            SINGLE_ID_LEVELS["operation"], model, target_table, parameter,
            operation_id,
        )

    # --- the initial-conditions level --------------------------------------

    def prefetch_initial_conditions(
        self, model: str, target_tables: Iterable[str],
        ini_ids: Iterable[str],
    ):
        """Preload model defaults and overrides for a set of initial
        conditions, keyed by ``InitialConditions.idIni``."""
        self._prefetch_single_id(
            SINGLE_ID_LEVELS["initial_conditions"], model, target_tables,
            ini_ids,
        )

    def resolve_initial_conditions(
        self, model: str, target_table: str, ini_id: str
    ):
        return self._resolve_single_id(
            SINGLE_ID_LEVELS["initial_conditions"], model, target_table,
            ini_id,
        )

    def has_initial_conditions_override(
        self, model: str, target_table: str, parameter: str, ini_id: str
    ) -> bool:
        return self._has_single_id_override(
            SINGLE_ID_LEVELS["initial_conditions"], model, target_table,
            parameter, ini_id,
        )
