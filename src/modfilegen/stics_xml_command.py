"""Convert text USM directories with templates from a JavaSTICS installation."""
from pathlib import Path
import sqlite3
import tempfile
import xml.etree.ElementTree as ET

from modfilegen.utils import stics_txt_to_xml as xml
from modfilegen.utils.stics_cultivar_file import SticsCultivarFile

TEMPLATES = {
    'usms': 'default/usms.xml',
    'initialization': 'default/mais_ini.xml',
    'soil': 'default/sols.xml',
    'technical': 'default/Mais_tec.xml',
    'station': 'default/climaisj_sta.xml',
    'general': 'config/param_gen.xml',
    'newform': 'config/param_newform.xml',
}


def add_arguments(parser):
    parser.add_argument('source', type=Path, help='directory containing text USM subdirectories')
    parser.add_argument('--javastics', required=True, type=Path, help='JavaSTICS v11 installation directory')
    parser.add_argument('--out', required=True, type=Path, help='destination XML workspace')
    parser.add_argument('--master-input', type=Path, help='optional MasterInput database for observations')
    parser.add_argument('--summary-template', type=Path, help='optional summary workbook template (.xlsx)')
    return parser


def _common(usms, name):
    """Require every USM to supply the same general parameters, ignoring CRLF."""
    first = usms[0] / name
    reference = first.read_text(encoding='utf-8-sig').splitlines()
    for usm in usms[1:]:
        path = usm / name
        if path.read_text(encoding='utf-8-sig').splitlines() != reference:
            raise ValueError(f'{path} differs from {first}; one XML workspace requires common {name}')
    return first


def _plant_templates(usms, directory):
    candidates = {}
    for path in sorted(directory.glob('*_plt.xml')):
        root = xml._parse_template(path).getroot()
        if root.tag != 'fichierplt':
            continue
        code = root.find(".//param[@nom='codeplante']")
        if code is not None:
            candidates.setdefault((code.text or '').strip(), []).append(path)
    selected, cultivars = {}, {}
    with tempfile.TemporaryDirectory(prefix='agriscale-xml-check-') as temp:
        for usm in usms:
            values = xml._read_usm_txt(usm / 'new_travail.usm')
            for index in range(1, int(values['nbplantes']) + 1):
                source = (usm / values[f'fplt{index}']).resolve()
                if source in selected:
                    continue
                plant = SticsCultivarFile.read(source)
                cultivar = xml.grown_cultivar(
                    plant, usm / values[f'ftec{index}'])
                # Only the variety actually grown is compared across USMs:
                # the rest of the species file is carried along unread, and
                # two USMs may legitimately ship different selections of it.
                signature = (dict(plant.species_parameters), dict(plant.cultivars[cultivar]))
                if cultivar in cultivars and cultivars[cultivar] != signature:
                    raise ValueError(f'cultivar {cultivar!r} has conflicting parameters in {source}')
                cultivars[cultivar] = signature
                code = plant.get_species_parameter('codeplante').strip()
                errors = []
                for template in candidates.get(code, []):
                    try:
                        xml.convert_plant_txt_to_xml(source, template, Path(temp) / 'plant.xml')
                    except ValueError as error:
                        errors.append(str(error))
                    else:
                        selected[source] = template
                        break
                if source not in selected:
                    detail = '; '.join(errors[:2]) or f'no template for codeplante={code!r}'
                    raise ValueError(f'{source}: no compatible v11 plant template: {detail}')
    return selected


def perform(args, stream):
    try:
        source, out, java = args.source.resolve(), args.out.resolve(), args.javastics.resolve()
        if not source.is_dir():
            raise ValueError(f'no such USM directory: {source}')
        # Keep generated files outside the input tree and the JavaSTICS install.
        if source == out or source in out.parents or out in source.parents:
            raise ValueError('source and destination directories must not overlap')
        if java == out or java in out.parents or out in java.parents:
            raise ValueError('destination must be outside the JavaSTICS installation')
        templates = {key: java / value for key, value in TEMPLATES.items()}
        for path in [*templates.values(), *[p for p in (args.master_input, args.summary_template) if p]]:
            if not path.is_file():
                raise ValueError(f'no such required file: {path}')
        root = xml._parse_template(templates['usms']).getroot()
        if root.get('version') not in ('11', '11.0', '11.0.0'):
            raise ValueError(f'unsupported JavaSTICS XML version: {root.get("version")!r}; expected v11')
        # A workspace is either a directory of USM subdirectories -- what
        # `agriscale run --model stics` writes -- or a single USM holding
        # the text files themselves, which is a JavaSTICS workspace.
        usms = xml.usm_workspace_directories(source)
        general_source = _common(usms, 'tempopar.sti')
        newform_source = _common(usms, 'tempoparv6.sti')
        plants = _plant_templates(usms, java / 'plant')
        for path, template in plants.items():
            print(f'Plant template: {path.name} -> {template.name}', file=stream)
        general, newform = out / 'param_gen.xml', out / 'param_newform.xml'
        xml.convert_general_parameters_txt_to_xml(general_source, templates['general'], general)
        xml.convert_general_parameters_txt_to_xml(newform_source, templates['newform'], newform)
        result = xml.convert_usm_directory_to_xml(
            source, templates['usms'], out,
            plant_template_xml=plants,
            initialization_template_xml=templates['initialization'],
            soil_template_xml=templates['soil'],
            technical_template_xml=templates['technical'],
            station_template_xml=templates['station'],
            master_input_db=args.master_input, summary_template_xlsx=args.summary_template,
            general_parameters_xml=general, new_form_parameters_xml=newform,
        )
        print(f'{result.usms} USM(s), {result.soils} soil(s), {result.climate_files} climate file(s), '
              f'{result.observation_files} observation file(s) -> {result.destination}', file=stream)
        if result.summary_workbook:
            print(f'Workbook: {result.summary_workbook}', file=stream)
    except (OSError, ValueError, KeyError, sqlite3.Error, ET.ParseError) as error:
        print(f'STICS XML conversion failed: {error}', file=stream)
        return 1
    return 0
