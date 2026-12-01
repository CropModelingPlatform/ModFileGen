"""Plan and publish a migrated workspace without writing into its inputs.

Only files referenced by usms.xml, the soil database and general parameters
are migrated. Model outputs and engine scratch files are deliberately absent.
Publication uses a staging directory: a failed migration leaves no partial
workspace. The destination must not exist.
"""
from collections import Counter, defaultdict
from pathlib import Path
import json
import shutil
import tempfile
import xml.etree.ElementTree as ET

from .xml_merge import merge_xml, write_xml, leaves, value
from modfilegen.utils.stics_txt_to_xml import _read_named_value_occurrences

TEMPLATES = {
    'usms': 'default/usms.xml', 'sols': 'default/sols.xml',
    'initialisations': 'default/mais_ini.xml',
    'fichiertec': 'default/Mais_tec.xml', 'fichiersta': 'default/climaisj_sta.xml',
}
# Species names used when installations name plant files instead of sharing codes.
PLANT_SPECIES_NAMES = {'nie': 'cowpea'}

EMPTY_REFERENCES = {'', 'null', 'numm', '-99'}


def resolve_file(root, name):
    """Resolve a relative reference, tolerating only an unambiguous case mismatch.

    Parent traversal, absolute paths and symlinks leaving the workspace are
    refused. The caller keeps the original reference spelling in the output.
    """
    relative = Path(name.replace('\\', '/'))
    if relative.is_absolute() or '..' in relative.parts or ':' in str(relative):
        raise ValueError(f'unsafe workspace reference: {name}')
    current = root
    for part in relative.parts:
        matches = [p for p in current.iterdir() if p.name.casefold() == part.casefold()]
        if len(matches) != 1:
            raise ValueError(f'missing or ambiguous workspace reference: {name}')
        current = matches[0]
    if not current.is_file() or not current.resolve().is_relative_to(root.resolve()):
        raise ValueError(f'reference is not a workspace file: {name}')
    return current


def _template_for_plant(source, java, explicit):
    """Choose a v11 structural template; report generic fallback explicitly."""
    if explicit:
        return Path(explicit), 'explicit'
    code = source.findtext(".//param[@nom='codeplante']")
    candidates = sorted((java / 'plant').glob('*_plt.xml'))
    for path in candidates:
        root = ET.parse(path).getroot()
        if root.findtext(".//param[@nom='codeplante']") == code:
            return path, 'same-codeplante'
    species = PLANT_SPECIES_NAMES.get((code or '').strip().casefold())
    if species:
        matches = [p for p in candidates if p.stem.casefold() in
                   (f'{species}_plt', f'proto_{species}_plt')]
        if len(matches) > 1:
            raise ValueError(f'ambiguous plant templates for {species}: {matches}')
        if matches:
            return matches[0], 'species-name-alias'
    # User-authorised template overlay: preserve species values from source;
    # new v11 parameters keep this structural template's stated defaults.
    return java / 'plant/corn_plt.xml', 'generic-structural-fallback'


def _general(source, template, destination):
    """Overlay legacy general TXT occurrences, retaining each v11 default."""
    root = ET.parse(template).getroot()
    if root.get('version') != '11.0':
        raise ValueError(f'{template}: expected v11 general parameters')
    values = defaultdict(list)
    if source.is_file():
        for name, val in _read_named_value_occurrences(source):
            values['code_humirac' if name == 'humirac' else name].append(val)
    indices, events = Counter(), []
    for node in leaves(root):
        name = node.get('nomParam') if node.tag == 'option' else node.get('nom')
        if not name:
            continue
        index = indices[name]; indices[name] += 1
        if index < len(values[name]):
            val = values[name][index]
            if node.tag == 'option':
                node.set('choix', val)
            else:
                node.text = val
            state = 'transferred'
        else:
            val = None; state = 'default'
        events.append(dict(state=state, path=f'{name}[{index}]', source=val, target=value(node)))
    for name, vals in values.items():
        for index in range(indices[name], len(vals)):
            events.append(dict(state='dropped', path=f'{name}[{index}]', source=vals[index], target=None))
    write_xml(root, destination)
    return events


def migrate_workspace(source, javastics, destination, plant_template=None):
    """Migrate XML v10 to v11 and return the JSON-serialisable report.

    Cultivar values, treatment names and workspace paths come from inputs.
    Species aliases are maintained separately from parameter transfer. Source and JavaSTICS trees remain unchanged. An optional
    plant template overrides automatic same-species selection for all plants.
    This function does not run STICS and does not claim output equivalence.
    """
    source, java, destination = map(lambda p: Path(p).resolve(), (source, javastics, destination))
    for protected in (source, java):
        if destination == protected or protected in destination.parents or destination in protected.parents:
            raise ValueError('destination must be separate from source and JavaSTICS')
    if destination.exists():
        raise ValueError(f'destination already exists: {destination}')
    usms = ET.parse(source / 'usms.xml').getroot()
    if usms.tag != 'usms' or usms.get('version') != '10.0':
        raise ValueError('source must be a STICS 10.0 XML workspace')
    references = {}
    def add(name, plant=False):
        if name.strip().lower() in EMPTY_REFERENCES:
            return
        key = name.replace('\\', '/')
        target = ('plant/' + key) if plant and not key.startswith('plant/') else key
        if plant:
            try:
                resolved = resolve_file(source, key)
            except ValueError:
                try:
                    resolved = resolve_file(source, target)
                except ValueError:
                    resolved = resolve_file(java, target)
        else:
            resolved = resolve_file(source, key)
        references[target] = resolved
    for usm in usms.findall('usm'):
        for field in ('finit', 'fstation', 'fclim1', 'fclim2'):
            add(usm.findtext(field) or '')
        for plant in usm.findall('plante'):
            for field in ('fplt', 'ftec', 'flai', 'fobs'):
                add(plant.findtext(field) or '', plant=(field == 'fplt'))
    references.update({'usms.xml': source / 'usms.xml', 'sols.xml': source / 'sols.xml'})
    report = dict(source=str(source), javastics=str(java), version_from='10.0', version_to='11.0',
                  files=[], limitations=['Structural parameter transfer; no unit conversion or simulation equivalence implied.'])
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.stics-migrate-', dir=destination.parent) as temp:
        staging = Path(temp) / 'workspace'; staging.mkdir()
        for relative, path in sorted(references.items()):
            target = staging / relative
            if path.suffix.lower() != '.xml':
                target.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(path, target)
                report['files'].append(dict(file=relative, action='copied'))
                continue
            root = ET.parse(path).getroot()
            if root.tag == 'fichierplt':
                template, selection = _template_for_plant(root, java, plant_template)
            else:
                if root.tag not in TEMPLATES:
                    raise ValueError(f'{path}: unsupported XML root {root.tag}')
                template, selection = java / TEMPLATES[root.tag], 'standard'
            merged, events = merge_xml(root, ET.parse(template).getroot())
            # JavaSTICS resolves plant filenames in its plant folder or workspace.
            # USM references contain filenames; plant files stay in plant/.
            if root.tag == 'usms':
                for node in merged.iter('fplt'):
                    if (node.text or '').strip().lower() not in EMPTY_REFERENCES:
                        reference = node.text.replace('\\', '/')
                        node.text = Path(reference).name
            write_xml(merged, target)
            report['files'].append(dict(file=relative, action='migrated', template=str(template),
                                        selection=selection, counts=dict(Counter(e['state'] for e in events)), events=events))
        for name, text in [('param_gen.xml', 'tempopar.sti'), ('param_newform.xml', 'tempoparv6.sti')]:
            if (source / name).is_file():
                merged, events = merge_xml(ET.parse(source / name).getroot(),
                                           ET.parse(java / 'config' / name).getroot())
                write_xml(merged, staging / name)
            else:
                events = _general(source / text, java / 'config' / name, staging / name)
            report['files'].append(dict(file=name, action='migrated-general',
                                        counts=dict(Counter(e['state'] for e in events)), events=events))
        (staging / 'migration-report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
        staging.rename(destination)
    return report
