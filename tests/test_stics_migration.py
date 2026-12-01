"""Migration contracts: preserve v10 data, keep v11 defaults, publish atomically."""
from copy import deepcopy
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from modfilegen import cli
from modfilegen.stics_migration.xml_merge import merge_xml
from modfilegen.stics_migration.workspace import migrate_workspace, resolve_file


def tree(body, root='fichierplt', version='10.0'):
    return ET.fromstring(f'<{root} version="{version}">{body}</{root}>')


def test_values_defaults_dropped_and_target_metadata():
    source = tree('<formalisme nom="same"><param nom="x">8</param><param nom="old">2</param></formalisme>')
    template = tree('<formalisme nom="same"><param nom="x" min="0" max="99">1</param><param nom="new">3</param></formalisme>', version='11.0')
    before = ET.tostring(source)
    result, events = merge_xml(source, template)
    assert result.get('version') == '11.0'
    assert result.find('.//param[@nom="x"]').text == '8'
    assert result.find('.//param[@nom="x"]').get('max') == '99'
    assert result.find('.//param[@nom="new"]').text == '3'
    assert result.find('.//param[@nom="old"]') is None
    assert {e['state'] for e in events} == {'transferred', 'default', 'dropped'}
    assert ET.tostring(source) == before


def test_varieties_are_scoped_and_code_does_not_replace_parameter_name():
    source = tree('<tv nom="genotypes"><variete nom="A"><optionv nom="phot"><param nom="x" code="1">11</param><param nom="y" code="1">12</param></optionv></variete><variete nom="B"><optionv nom="phot"><param nom="x" code="1">21</param><param nom="y" code="1">22</param></optionv></variete></tv>')
    template = tree('<tv nom="genotypes"><variete nom="default"><optionv nom="phot"><param nom="x" code="1">1</param><param nom="y" code="1">2</param><param nom="z">3</param></optionv></variete></tv>', version='11.0')
    result, _ = merge_xml(source, template)
    assert result.find('tv').get('nb_varietes') == '2'
    assert [[n.text for n in v.iter('param')] for v in result.iter('variete')] == [['11','12','3'], ['21','22','3']]
    assert [v.get('nom') for v in result.iter('variete')] == ['A', 'B']


def test_option_values_transfer_but_v11_choices_and_metadata_remain():
    source = tree('<option nomParam="mode" choix="2"><choix code="1"/><choix code="2"><param nom="x">9</param></choix></option>')
    template = tree('<option nomParam="mode" choix="1"><choix code="1"/><choix code="2"><param nom="x">1</param></choix><choix code="3"/></option>', version='11.0')
    result, _ = merge_xml(source, template)
    assert result.find('option').get('choix') == '2'
    assert len(result.find('option').findall('choix')) == 3
    assert result.find('.//param').text == '9'
    source.find('option').set('choix', '7')
    with pytest.raises(ValueError, match='absent from v11'):
        merge_xml(source, template)


@pytest.mark.parametrize('count', [0, 1, 3])
def test_intervention_counts_and_renamed_section(count):
    rows = ''.join(f'<intervention><colonne nom="julres">{100+i}</colonne><colonne nom="qres">{i}</colonne></intervention>' for i in range(count))
    source = tree('<formalisme nom="supply of organic residus"><ta nom="interventions">'+rows+'</ta></formalisme>', root='fichiertec')
    template = tree('<formalisme nom="supply of organic residues"><ta nom="interventions"><ta_entete><colonne nom="julres"/><colonne nom="qres"/></ta_entete><intervention><colonne nom="julres">1</colonne><colonne nom="qres">2</colonne></intervention></ta></formalisme>', root='fichiertec', version='11.0')
    result, events = merge_xml(source, template)
    assert result.find('.//ta').get('nb_interventions') == str(count)
    assert [n.text for n in result.findall('.//intervention/colonne[@nom="julres"]')] == [str(100+i) for i in range(count)]
    assert not [e for e in events if e['state']=='dropped']
    empty, _ = merge_xml(tree('', root='fichiertec'), template)
    assert not empty.findall('.//intervention')


def test_same_parameter_in_distinct_sections_is_not_conflated():
    source = tree('<formalisme nom="one"><param nom="x">10</param></formalisme><formalisme nom="two"><param nom="x">20</param></formalisme>')
    template = deepcopy(source);template.set('version','11.0')
    result, _ = merge_xml(source, template)
    assert [p.text for p in result.iter('param')] == ['10','20']


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8')


@pytest.fixture
def workspace(tmp_path):
    source, java, out = tmp_path/'v10', tmp_path/'java', tmp_path/'v11'
    body = '<usm nom="test"><datedebut>135</datedebut><datefin>365</datefin><finit>ini.xml</finit><fstation>station.xml</fstation><fclim1>weather.2018</fclim1><fclim2>weather.2018</fclim2><nbplantes>1</nbplantes><plante dominance="1"><fplt>cowpea.xml</fplt><ftec>Sorg_tec.xml</ftec><flai>null</flai><fobs>crop.obs</fobs></plante></usm>'
    write(source/'usms.xml', ET.tostring(tree(body, root='usms'), encoding='unicode'))
    write(java/'default/usms.xml', ET.tostring(tree(body, root='usms', version='11.0'), encoding='unicode'))
    for name, root, template in [('ini.xml','initialisations','mais_ini.xml'), ('station.xml','fichiersta','climaisj_sta.xml'), ('Sorg_tec.xml','fichiertec','Mais_tec.xml'), ('sols.xml','sols','sols.xml')]:
        write(source/name, ET.tostring(tree('<param nom="x">8</param>',root=root),encoding='unicode'))
        write(java/'default'/template, ET.tostring(tree('<param nom="x">1</param>',root=root,version='11.0'),encoding='unicode'))
    write(source/'plant/cowpea.xml', ET.tostring(tree('<param nom="codeplante">nie</param><tv nom="v"><variete nom="cowpea"><param nom="y">5</param></variete></tv>'),encoding='unicode'))
    write(java/'plant/corn_plt.xml', ET.tostring(tree('<param nom="codeplante">mai</param><tv nom="v"><variete nom="maize"><param nom="y">1</param><param nom="new">9</param></variete></tv>',version='11.0'),encoding='unicode'))
    for name in ('param_gen.xml','param_newform.xml'):
        write(java/'config'/name, ET.tostring(tree('<param nom="general">7</param>',root='fichierpar',version='11.0'),encoding='unicode'))
    write(source/'weather.2018','unchanged weather\n');write(source/'crop.obs','unchanged observations\n')
    write(source/'tempopar.sti','general\n42\n')
    return source, java, out


def test_complete_workspace_cli_and_inputs_unchanged(workspace):
    source, java, out = workspace
    before = {p:p.read_bytes() for folder in (source,java) for p in folder.rglob('*') if p.is_file()}
    assert cli.main(['stics-migrate',str(source),'--javastics',str(java),'--out',str(out)]) == 0
    assert all(p.read_bytes()==content for p,content in before.items())
    usms = ET.parse(out/'usms.xml').getroot()
    assert usms.findtext('.//ftec') == 'Sorg_tec.xml'
    assert (out/'plant'/usms.findtext('.//fplt')).is_file()
    assert ET.parse(out/'plant/cowpea.xml').findtext('.//param[@nom="codeplante"]') == 'nie'
    assert ET.parse(out/'param_gen.xml').findtext('.//param') == '42'
    assert (out/'crop.obs').read_bytes() == (source/'crop.obs').read_bytes()
    assert (out/'migration-report.json').is_file()
    with pytest.raises(ValueError, match='already exists'):
        migrate_workspace(source,java,out)


def test_missing_reference_rolls_back_and_outside_paths_are_refused(workspace):
    source, java, out = workspace
    (source/'weather.2018').unlink()
    with pytest.raises(ValueError, match='reference'):
        migrate_workspace(source,java,out)
    assert not out.exists()
    with pytest.raises(ValueError, match='unsafe'):
        resolve_file(source,'../escape')
    with pytest.raises(ValueError, match='separate'):
        migrate_workspace(source,java,source/'out')


def test_failure_after_staging_does_not_publish_partial_workspace(workspace):
    source, java, out = workspace
    (java/'config/param_gen.xml').unlink()
    with pytest.raises(OSError):
        migrate_workspace(source,java,out)
    assert not out.exists()
    assert not list(out.parent.glob('.stics-migrate-*'))


@pytest.mark.parametrize('reference', ['plant/cowpea.xml', 'cowpea.xml'])
def test_relative_plant_paths_and_root_plant_files(workspace, reference):
    source, java, out = workspace
    path = source / 'usms.xml'
    text = path.read_text().replace('<fplt>cowpea.xml</fplt>', f'<fplt>{reference}</fplt>')
    path.write_text(text)
    if reference == 'cowpea.xml':
        (source/'plant/cowpea.xml').rename(source/'cowpea.xml')
    migrate_workspace(source,java,out)
    assert ET.parse(out/'usms.xml').findtext('.//fplt') == 'cowpea.xml'
    assert (out/'plant/cowpea.xml').is_file()


def test_reports_have_distinct_source_context_for_repeated_values():
    source=tree('<formalisme nom="a"><param nom="x">1</param></formalisme><formalisme nom="b"><param nom="x">2</param></formalisme>')
    template=deepcopy(source);template.set('version','11.0')
    _, events=merge_xml(source,template)
    assert len({e['source_path'] for e in events})==2


def test_general_xml_takes_priority_over_engine_text(workspace):
    source, java, out = workspace
    write(source/'param_gen.xml', ET.tostring(tree('<param nom="general">99</param>',root='fichierpar'),encoding='unicode'))
    migrate_workspace(source,java,out)
    assert ET.parse(out/'param_gen.xml').findtext('.//param')=='99'


def test_cowpea_species_name_alias(workspace):
    source, java, out = workspace
    template = java/'plant/cowpea_plt.xml'
    write(template, (java/'plant/corn_plt.xml').read_text().replace('>mai<', '>cowpea<'))
    report = migrate_workspace(source, java, out)
    plant = next(f for f in report['files'] if f['file'] == 'plant/cowpea.xml')
    assert plant['template'] == str(template)
    assert plant['selection'] == 'species-name-alias'
    assert ET.parse(out/'plant/cowpea.xml').findtext('.//param[@nom="codeplante"]') == 'nie'


def test_plant_reference_resolves_in_javastics(workspace):
    source, java, out = workspace
    (source/'plant/cowpea.xml').rename(java/'plant/cowpea.xml')
    migrate_workspace(source, java, out)
    assert ET.parse(out/'usms.xml').findtext('.//fplt') == 'cowpea.xml'
    assert (out/'plant/cowpea.xml').is_file()


def test_initial_values_transfer_into_empty_template_leaves_for_both_plants():
    def plant(dominance, values):
        horizons = ''.join(f'<horizon nh="{i}">{v}</horizon>'
                           for i, v in enumerate(values, 1))
        return (f'<plante dominance="{dominance}"><lai0>{dominance}</lai0>'
                f'<densinitial>{horizons}</densinitial></plante>')
    source = tree(plant(1, ['0.0', '1', '2', '3', '4']) +
                  plant(2, ['5', '0.0', '7', '8', '9']), root='initialisations')
    template = tree(plant(1, ['0'] * 5) + plant(2, [''] * 5),
                    root='initialisations', version='11.0')
    template.find("plante[@dominance='2']/lai0").text = None
    result, events = merge_xml(source, template)
    for old, new in zip(source.findall('plante'), result.findall('plante')):
        assert new.findtext('lai0') == old.findtext('lai0')
        assert [n.text for n in new.findall('densinitial/horizon')] == [
            n.text for n in old.findall('densinitial/horizon')]
    assert len([e for e in events if e['state'] == 'transferred']) == 12
    assert not any(e['state'] == 'dropped' for e in events)
