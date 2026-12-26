"""Selected-time contracts across calendars, seasons, plants and SQL output."""
from copy import deepcopy
import argparse
import sqlite3

import pandas as pd
import pytest
import yaml

from modfilegen.output_configuration import OutputConfiguration, OutputConfigurationError
from modfilegen.selected_time_outputs import SelectedTimeOutputs, enrich_summary, stics_inputs


@pytest.fixture
def catalogue():
    return OutputConfiguration.from_files()


def request(**updates):
    result = {'variables': ['biomass_at_maturity'], 'stages': ['anthesis'],
              'days-after-sowing': [0, 60]}
    result.update(updates)
    return result


def dssat_raw():
    return pd.DataFrame([{'Idsim': 'test', 'PDAT': 2019365, 'EDAT': 2020001,
                          'ADAT': 2020060, 'MDAT': 2020100, 'HDAT': 2020101}])


def canonical():
    return pd.DataFrame([{'Model': 'Dssat', 'IdSim': 'test', 'SeasonOrder': 1,
                          'PlantOrder': 1, 'Texte': '', 'Biom_ma': 9000.}])


def daily():
    return pd.DataFrame([{'Idsim': 'test', 'YEAR': y, 'DOY': d, 'PlantGro_CWAD': v}
                         for y, d, v in [(2019, 365, 1), (2020, 1, 2),
                                         (2020, 60, 3500), (2020, 100, 8000)]])


def test_dssat_dates_and_dap_cross_year_and_leap_day_without_changing_harvest(catalogue):
    result = enrich_summary(dssat_raw(), canonical(), daily(), catalogue, request(), 'dssat')
    row = result.iloc[0]
    assert row['Biom_ma'] == 9000
    assert row['Biom_ma_anthesis'] == 3500
    assert row['Biom_ma_dap_60'] == 3500
    assert row['Biom_ma_dap_0'] == 1
    assert row['SimulationDate_anthesis'] == '2020-02-29'
    assert row['SimulationDate_dap_60'] == '2020-02-29'
    assert 'Yield_anthesis' not in result


def test_stage_mapping_comes_from_the_supplied_catalogue(catalogue):
    document = deepcopy(catalogue.variables_document)
    document['variables']['anthesis']['models']['dssat']['field'] = 'CUSTOM'
    custom = OutputConfiguration(document, catalogue.selections_document, catalogue.profiles_document)
    raw = dssat_raw();raw['CUSTOM'] = 2020001
    row = enrich_summary(raw, canonical(), daily(), custom, request(), 'dssat').iloc[0]
    assert row['Biom_ma_anthesis'] == 2
    assert row['SimulationDate_anthesis'] == '2020-01-01'


def test_stics_intercropping_and_seasons_remain_separate(catalogue):
    raw = pd.DataFrame([{'ansemis': 2019, 'iplts': 365, 'iflos': 425, 'irecs': 470}] * 3)
    summary = pd.DataFrame([
        {'IdSim': 'mix', 'SeasonOrder': season, 'PlantOrder': plant, 'Texte': role, 'Biom_ma': 9000}
        for season, plant, role in [(1, 1, 'P'), (1, 2, 'A'), (2, 1, 'P')]])
    data = pd.DataFrame([
        {'Idsim': 'mix', 'SeasonOrder': season, 'Texte': role, 'ian': 2020,
         'jul': 60, 'masec(n)': value}
        for season, role, value in [(1, 'P', 2), (1, 'A', 3), (2, 'P', 4)]])
    result = enrich_summary(raw, summary, data, catalogue,
                            request(**{'days-after-sowing': []}), 'sticsv11')
    assert result['Biom_ma_anthesis'].tolist() == [2000, 3000, 4000]
    assert result['Biom_ma'].tolist() == [9000] * 3


def test_missing_stages_and_dates_do_not_use_nearby_or_other_simulations(catalogue, capsys):
    raw = dssat_raw();raw['ADAT'] = -99
    data = daily();data.loc[data.DOY == 60, 'Idsim'] = 'another'
    result = enrich_summary(raw, canonical(), data, catalogue, request(), 'dssat')
    assert pd.isna(result.iloc[0]['Biom_ma_anthesis'])
    assert pd.isna(result.iloc[0]['Biom_ma_dap_60'])
    assert 'stored as NULL' in capsys.readouterr().out
    # The next available date must not replace the exact requested day.
    result = enrich_summary(dssat_raw(), canonical(), daily(), catalogue,
                            request(**{'days-after-sowing': [59, 200]}), 'dssat')
    assert pd.isna(result.iloc[0]['Biom_ma_dap_59'])
    assert pd.isna(result.iloc[0]['Biom_ma_dap_200'])


def test_ambiguous_daily_rows_are_not_arbitrarily_selected(catalogue):
    data = pd.concat([daily(), daily()], ignore_index=True)
    result = enrich_summary(dssat_raw(), canonical(), data, catalogue, request(), 'dssat')
    assert pd.isna(result.iloc[0]['Biom_ma_anthesis'])


def test_unavailable_mapping_and_fortran_overflow_are_missing(catalogue, capsys):
    data = daily().astype({'PlantGro_CWAD': object})
    data.loc[data.DOY == 60, 'PlantGro_CWAD'] = '********'
    result = enrich_summary(dssat_raw(), canonical(), data, catalogue,
                            request(variables=['biomass_at_maturity', 'fresh_yield']), 'dssat')
    assert pd.isna(result.iloc[0]['Biom_ma_anthesis'])
    assert pd.isna(result.iloc[0]['FreshYield_anthesis'])
    said = capsys.readouterr().out
    assert 'overflow' in said
    assert 'no selected-time mapping' in said


def test_perennial_maximum_is_maximum_up_to_the_requested_day(catalogue):
    raw = dssat_raw();raw['ADAT'] = 2020001
    data = daily();data['PlantGro_LAID'] = [1., 3., 20., 4.]
    result = enrich_summary(raw, canonical(), data, catalogue,
                            request(variables=['maximum_lai']), 'dssat')
    assert result.iloc[0]['MaxLAI_anthesis'] == 3
    assert result.iloc[0]['MaxLAI_dap_60'] == 20


def test_additional_summary_columns_are_created_and_other_models_kept(catalogue):
    result = enrich_summary(dssat_raw(), canonical(), daily(), catalogue, request(), 'dssat')
    with sqlite3.connect(':memory:') as connection:
        catalogue.ensure_summary_output_schema(connection)
        connection.execute("INSERT INTO SummaryOutput (Model, IdSim) VALUES ('Stics', 'other')")
        catalogue.replace_model_summary_rows(connection, result, 'Dssat')
        catalogue.replace_model_summary_rows(connection, result, 'Dssat')
        assert connection.execute('SELECT count(*) FROM SummaryOutput').fetchone()[0] == 2
        assert connection.execute("SELECT Biom_ma_anthesis, SimulationDate_anthesis FROM SummaryOutput WHERE Model='Dssat'").fetchone() == (3500, '2020-02-29')


def test_stics_input_union_preserves_existing_choices(catalogue):
    rap = '1\n1\n2\n1\nrec\nmafruit\n'
    rap, var = stics_inputs(rap, 'lai(n)\n', catalogue, request())
    assert rap.splitlines()[:5] == ['1', '1', '2', '1', 'rec']
    assert {'mafruit', 'iplts', 'iflos', 'irecs'} <= set(rap.splitlines())
    assert var.splitlines() == ['lai(n)', 'masec(n)']


@pytest.mark.parametrize('bad', [
    {'variables': ['unknown'], 'stages': ['anthesis']},
    {'variables': ['yield'], 'stages': ['yield']},
    {'variables': ['anthesis'], 'stages': ['anthesis']},
    {'variables': ['yield'], 'days-after-sowing': [-1]},
    {'variables': ['yield'], 'days-after-sowing': [True]},
    {'variables': ['yield'], 'days-after-sowing': [1.5]},
    {'variables': ['yield'], 'days-after-sowing': [30, 30]},
    {'variables': ['yield']}, {'stages': ['anthesis']},
    {'variables': ['yield'], 'stages': ['anthesis'], 'typo': 1},
])
def test_invalid_requests_are_refused_before_running(bad, catalogue):
    with pytest.raises(OutputConfigurationError):
        SelectedTimeOutputs.parse(bad, catalogue)


def test_inline_run_config_and_cli_enable_daily_output(tmp_path):
    from modfilegen.run_command import add_arguments, settings
    from modfilegen.run_config import load
    parser = argparse.ArgumentParser();add_arguments(parser)
    (tmp_path/'master.db').touch();(tmp_path/'dictionary.db').touch()
    document = {'model': 'dssat', 'version': 'v48', 'master-input': 'master.db',
                'models-dictionary': 'dictionary.db', 'out': 'out',
                'cultivars': '.', 'selected_time_outputs': request()}
    path = tmp_path/'run.yml';path.write_text(yaml.safe_dump(document))
    parser.set_defaults(**load(path, parser));options = parser.parse_args([])
    values = settings(options)
    assert values['dailyoutput'] == 1
    assert values['selectedTimeOutputs'] == request()
    # CLI can supply the same mapping from its own file.
    selection = tmp_path/'times.yml';selection.write_text(yaml.safe_dump(request()))
    options.selected_time_outputs = str(selection)
    assert settings(options)['selectedTimeOutputs'] == request()
