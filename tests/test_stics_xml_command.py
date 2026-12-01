from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import pytest

from modfilegen import cli, stics_xml_command

FIXTURE = Path(__file__).parent / 'stics_txt_to_xml'


@pytest.fixture
def workspace(tmp_path):
    java, source, out = tmp_path / 'Java STICS', tmp_path / 'text USMs', tmp_path / 'xml workspace'
    sources = {
        'usms': 'usms.xml', 'initialization': 'initialization/template_mais_ini.xml',
        'soil': 'soil/template_sols.xml', 'technical': 'tec/template_Mais_tec.xml',
        'station': 'station/template_statio5j_sta.xml',
        'general': 'general_parameters/param_gen.xml',
        'newform': 'general_parameters/param_newform.xml',
    }
    for key, relative in stics_xml_command.TEMPLATES.items():
        target = java / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(FIXTURE / sources[key], target)
    (java / 'plant').mkdir()
    for code in ('mai', 'sor'):
        tree = ET.parse(FIXTURE / 'plant/plant_template.xml')
        tree.getroot().find(".//param[@nom='codeplante']").text = code
        tree.write(java / f'plant/{code}_plt.xml', encoding='utf-8')
    shutil.copytree(FIXTURE / 'usms', source)
    for usm in source.iterdir():
        if usm.is_dir():
            for name in ('tempopar.sti', 'tempoparv6.sti'):
                shutil.copyfile(FIXTURE / 'general_parameters' / name, usm / name)
    return java, source, out


def run(workspace, *extra):
    java, source, out = workspace
    return cli.main(['stics-txt-to-xml', str(source), '--javastics', str(java), '--out', str(out), *map(str, extra)])


def test_workspace_conversion_selects_plants_and_optional_outputs(workspace):
    java, source, out = workspace
    assert run(workspace, '--master-input', source / 'MasterInput_usms_test.db',
               '--summary-template', source / 'QN_STICS.xlsx') == 0
    assert len(ET.parse(out / 'usms.xml').getroot().findall('usm')) == 8
    for name in ('param_gen.xml', 'param_newform.xml', 'sols.xml', 'QN_STICS.xlsx'):
        assert (out / name).is_file()
    codes = {ET.parse(p).getroot().find(".//param[@nom='codeplante']").text for p in (out / 'plant').glob('*.xml')}
    assert codes == {'mai', 'sor'}
    assert list(out.glob('*.obs'))


def test_workbook_and_database_are_optional(workspace):
    assert run(workspace) == 0
    out = workspace[2]
    assert not list(out.glob('*.xlsx'))
    assert not list(out.glob('*.obs'))


@pytest.mark.parametrize('problem', ['missing-template', 'different-general', 'different-newform', 'missing-plant', 'version', 'overlap'])
def test_invalid_configuration_is_reported_before_output(workspace, problem, capsys):
    java, source, out = workspace
    if problem == 'missing-template':
        (java / 'default/sols.xml').unlink()
        personal = java / 'stics_xml_optimized'
        personal.mkdir()
        shutil.copyfile(FIXTURE / 'soil/template_sols.xml', personal / 'sols.xml')
    elif problem.startswith('different-'):
        name = 'tempopar.sti' if problem.endswith('general') else 'tempoparv6.sti'
        path = next(p for p in source.iterdir() if p.is_dir()) / name
        path.write_text(path.read_text() + '\nchanged\n')
    elif problem == 'missing-plant':
        (java / 'plant/sor_plt.xml').unlink()
    elif problem == 'version':
        path = java / 'default/usms.xml'
        path.write_text(path.read_text().replace('version="11.0"', 'version="9.0"'))
    else:
        workspace = java, source, source / 'xml'
    assert run(workspace) == 1
    assert 'STICS XML conversion failed:' in capsys.readouterr().out
    assert not workspace[2].exists()


def test_a_single_usm_directory_is_a_workspace_too(workspace):
    """A workspace comes two ways and both convert.

    `agriscale run --model stics` writes a directory of USM
    subdirectories, one per simulation unit; a JavaSTICS workspace is a
    single directory holding the text files themselves. The marker is
    new_travail.usm: in the root it names the root as the one USM, in the
    children it names the children.
    """
    java, source, out = workspace
    single = sorted(p for p in source.iterdir() if p.is_dir())[0]

    code = cli.main(['stics-txt-to-xml', str(single),
                     '--javastics', str(java), '--out', str(out)])

    assert code == 0
    assert (single / 'new_travail.usm').is_file()
    usms = ET.parse(out / 'usms.xml').getroot().findall('usm')
    assert [usm.get('nom') for usm in usms] == [single.name]
    assert (out / 'sols.xml').is_file()
    assert list((out / 'plant').glob('*.xml'))


def test_a_directory_that_is_neither_is_refused_by_name(tmp_path, workspace, capsys):
    java, _, out = workspace
    empty = tmp_path / 'not a workspace'
    empty.mkdir()
    (empty / 'climat.txt').write_text('', encoding='utf-8')

    code = cli.main(['stics-txt-to-xml', str(empty),
                     '--javastics', str(java), '--out', str(out)])

    assert code == 1
    message = capsys.readouterr().out
    assert 'neither a USM directory nor a directory of them' in message
    assert 'no new_travail.usm here or in any subdirectory' in message
