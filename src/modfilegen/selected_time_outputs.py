"""Additional SummaryOutput values at catalogued stages and days after sowing.

Harvest selections remain independent. Model-specific daily fields and units
live alongside harvest mappings in output_variables.yml. Extraction never
substitutes a nearby day, another plant or another season for a missing value.
"""
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Mapping
import math

import pandas as pd

from modfilegen.output_configuration import OutputConfigurationError, is_overflow


@dataclass(frozen=True)
class SelectedTimeOutputs:
    variables: tuple = ()
    stages: tuple = ()
    days_after_sowing: tuple = ()

    @classmethod
    def parse(cls, document, catalogue):
        if document is None:
            return cls()
        if not isinstance(document, Mapping):
            raise OutputConfigurationError('selected_time_outputs must be a mapping')
        unknown = set(document) - {'variables', 'stages', 'days-after-sowing'}
        if unknown:
            raise OutputConfigurationError(f'unknown selected_time_outputs keys: {sorted(unknown)}')
        values = {}
        for name in ('variables', 'stages', 'days-after-sowing'):
            value = document.get(name, [])
            if not isinstance(value, list):
                raise OutputConfigurationError(f'selected_time_outputs.{name} must be a list')
            if name == 'days-after-sowing':
                if any(type(n) is not int or n < 0 for n in value):
                    raise OutputConfigurationError('days-after-sowing requires nonnegative integers')
            elif any(not isinstance(n, str) or n not in catalogue.variables for n in value):
                raise OutputConfigurationError(f'{name} must reference output_variables catalogue identifiers')
            if len(set(value)) != len(value):
                raise OutputConfigurationError(f'selected_time_outputs.{name} contains duplicates')
            values[name] = tuple(value)
        for key in values['stages']:
            if not catalogue.variables[key].get('stage_date'):
                raise OutputConfigurationError(f'{key} is not a stage date in output_variables')
        for key in values['variables']:
            if catalogue.variables[key].get('stage_date'):
                raise OutputConfigurationError(f'{key} is a date; select it in stages instead of variables')
        if bool(values['variables']) != bool(values['stages'] or values['days-after-sowing']):
            raise OutputConfigurationError('selected_time_outputs needs variables and at least one stage or DAP')
        return cls(values['variables'], values['stages'], values['days-after-sowing'])

    @property
    def enabled(self):
        return bool(self.variables)

    def daily_fields(self, catalogue, model):
        """Only explicitly mapped daily variables; no guess from harvest fields."""
        fields = []
        for key in self.variables:
            mapping = (catalogue.model_mapping(key, model) or {}).get('selected_time', {})
            if str(mapping.get('status', '')).lower() == 'invalid':
                continue
            for field in mapping.get('fields', [mapping.get('field')]):
                if field and field not in fields:
                    fields.append(field)
        return tuple(fields)


def configured(catalogue, document=None):
    return SelectedTimeOutputs.parse(document, catalogue)


def stics_inputs(rap, var, catalogue, document):
    """Union the required report dates and daily fields with existing choices.

    Called in the parent and also in successive worker contexts using explicit
    options, so multiprocessing cannot silently drop a custom catalogue.
    """
    plan = configured(catalogue, document)
    if not plan.enabled:
        return rap, var
    report = rap.splitlines()
    stages = set(plan.stages) | {'planting', 'harvest_date'}
    for key in stages:
        mapping = catalogue.model_mapping(key, 'sticsv11') or {}
        field = mapping.get('field')
        if field and field not in report[5:]:
            report.append(field)
    daily = var.splitlines()
    for field in plan.daily_fields(catalogue, 'sticsv11'):
        if field not in daily:
            daily.append(field)
    return '\n'.join(report) + '\n', '\n'.join(daily) + '\n'


def _get(row, name, default=None):
    return next((v for k, v in row.items() if str(k).casefold() == name.casefold()), default)


def _number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (ValueError, TypeError):
        return None


def _stage_date(raw, key, catalogue, model):
    mapping = catalogue.model_mapping(key, model) or {}
    if mapping.get('status') == 'invalid':
        return None
    field = mapping.get('field')
    if not field:
        return None
    value = _number(_get(raw, field, _get(raw, catalogue.variables[key]['column'])))
    if value is None or value <= 0:
        return None
    integer = int(value)
    if integer != value:
        return None
    if model == 'dssat':
        year, day = divmod(integer, 1000)
        if year < 1000 or not 1 <= day <= (date(year, 12, 31).timetuple().tm_yday):
            return None
        return date(year, 1, 1) + timedelta(days=day - 1)
    year = _number(_get(raw, 'ansemis', _get(raw, 'time')))
    if year is None:
        return None
    return date(int(year), 1, 1) + timedelta(days=integer - 1)


def _daily_dates(daily, model):
    if daily.empty:
        return pd.Series(dtype='datetime64[ns]')
    names = {str(c).casefold(): c for c in daily.columns}
    year = names.get('year') if model == 'dssat' else names.get('ian', names.get('year'))
    day = names.get('doy') if model == 'dssat' else names.get('jul')
    if year is None or day is None:
        return pd.Series(pd.NaT, index=daily.index, dtype='datetime64[ns]')
    years = pd.to_numeric(daily[year], errors='coerce')
    days = pd.to_numeric(daily[day], errors='coerce')
    start = pd.to_datetime(years.astype('Int64').astype(str) + '-01-01', errors='coerce')
    result = start + pd.to_timedelta(days - 1, unit='D')
    valid = days.ge(1) & result.dt.year.eq(years)
    return result.where(valid)


def enrich_summary(raw, canonical, daily, catalogue, document, model):
    """Return harvest rows plus wide selected-time columns and ISO dates.

    raw and canonical represent the same ordered rows. Dates are read from
    the engine summary using the stage mappings, independently of the harvest
    variable selection. Daily rows are isolated by simulation/season/plant
    and then by sowing/harvest boundaries. Missing values remain SQL NULL.
    """
    plan = configured(catalogue, document)
    if not plan.enabled:
        return canonical
    if len(raw) != len(canonical):
        raise OutputConfigurationError('selected_time_outputs: raw and canonical summaries differ in size')
    result = canonical.copy()
    labels = list(plan.stages) + [f'dap_{n}' for n in plan.days_after_sowing]
    for label in labels:
        result[f'SimulationDate_{label}'] = pd.Series(None, index=result.index, dtype='object')
        for key in plan.variables:
            result[f"{catalogue.variables[key]['column']}_{label}"] = float('nan')
    days = daily.copy().reset_index(drop=True) if daily is not None else pd.DataFrame()
    days['_simulation_date'] = _daily_dates(days, model)
    diagnostics = Counter()
    # Partition once, rather than scan every daily row for every crop-season.
    groups = {}
    if not days.empty:
        id_column = next((c for c in days if str(c).casefold() == 'idsim'), None)
        if id_column:
            groups = {str(k): group for k, group in days.groupby(id_column, sort=False)}
    for pos, (index, row) in enumerate(result.iterrows()):
        source = raw.iloc[pos]
        sim = str(_get(row, 'IdSim', ''))
        available = groups.get(sim, days.iloc[:0]).copy()
        # STICS distinguishes mixed crops by Texte even where PlantOrder was
        # not historically carried in its daily table.
        for name in ('SeasonOrder', 'PlantOrder', 'Texte'):
            col = next((c for c in available if str(c).casefold() == name.casefold()), None)
            if col is not None:
                value = _get(row, name, 1 if name != 'Texte' else '')
                if name == 'Texte':
                    available = available[available[col].fillna('').astype(str) == str(value or '')]
                else:
                    available = available[pd.to_numeric(available[col], errors='coerce') == int(value or 1)]
        planting = _stage_date(source, 'planting', catalogue, model)
        end = _stage_date(source, 'harvest_date', catalogue, model)
        if planting:
            available = available[available['_simulation_date'] >= pd.Timestamp(planting)]
        if end:
            available = available[available['_simulation_date'] <= pd.Timestamp(end)]
        moments = [(key, _stage_date(source, key, catalogue, model)) for key in plan.stages]
        moments += [(f'dap_{n}', planting + timedelta(days=n) if planting else None)
                    for n in plan.days_after_sowing]
        for label, moment in moments:
            if moment is None or (planting and moment < planting) or (end and moment > end):
                diagnostics[f'{label}: date unavailable or outside crop season'] += 1
                continue
            chosen = available[available['_simulation_date'] == pd.Timestamp(moment)]
            if len(chosen) != 1:
                diagnostics[f'{label}: daily date absent or ambiguous'] += 1
                continue
            result.at[index, f'SimulationDate_{label}'] = moment.isoformat()
            for key in plan.variables:
                mapping = (catalogue.model_mapping(key, model) or {}).get('selected_time')
                target = f"{catalogue.variables[key]['column']}_{label}"
                if not mapping or mapping.get('status') == 'invalid':
                    diagnostics[f'{key}: no selected-time mapping for {model}'] += 1
                    continue
                fields = mapping.get('fields', [mapping.get('field')])
                prefix = mapping.get('source', '').removesuffix('.OUT') + '_' if model == 'dssat' else ''
                columns = [prefix + f for f in fields]
                if any(c not in available for c in columns):
                    diagnostics[f'{key}: required daily fields missing'] += 1
                    continue
                window = (available[available['_simulation_date'] <= pd.Timestamp(moment)]
                          if mapping.get('aggregation') == 'max' else chosen)
                components = []
                for col in columns:
                    values = window[col]
                    if values.map(is_overflow).any():
                        diagnostics[f'{key}: daily field overflow'] += 1
                        components = []
                        break
                    numeric = pd.to_numeric(values, errors='coerce').replace(-99, float('nan'))
                    if numeric.isna().any():
                        components = []
                        break
                    components.append(numeric.max() if mapping.get('aggregation') == 'max' else numeric.iloc[0])
                if not components:
                    diagnostics[f'{key}: missing or invalid daily value'] += 1
                    continue
                value = sum(components) if mapping.get('operation') == 'sum' else components[0]
                result.at[index, target] = value * float(mapping.get('scale', 1)) + float(mapping.get('offset', 0))
    for reason, count in sorted(diagnostics.items()):
        print(f'selected_time_outputs: {reason} ({count} crop-season/time combination(s)); stored as NULL', flush=True)
    return result
