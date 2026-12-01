"""Transfer XML values while retaining the target version's metadata.

Identity uses tags and semantic attributes, never XML child positions alone.
Repeated records (USMs, soils, varieties and operations) are rebuilt from a
v11 exemplar. Matching is scoped to each record so varieties cannot leak
values into each other. This is a structural migration, not a conversion
of parameter units or scientific meaning.
"""
from copy import deepcopy
from collections import defaultdict
import xml.etree.ElementTree as ET

RECORDS = {'usms': 'usm', 'sols': 'sol', 'tv': 'variete', 'ta': 'intervention'}
SECTION_ALIASES = {'supply of organic residus': 'supply of organic residues'}
IDENTITY = ('nomParam', 'code', 'dominance', 'nh', 'numero', 'num', 'nom')


def identity(node):
    """Stable identity; option labels are descriptive, nomParam is its key."""
    if node.tag in ("param", "colonne", "optionv") and node.get("nom") is not None:
        return (node.tag, "nom", node.get("nom"), "code", node.get("code", ""))
    for name in IDENTITY:
        if name in node.attrib:
            label = node.get(name)
            if node.tag == "formalisme" and name == "nom":
                label = SECTION_ALIASES.get(label, label)
            return node.tag, name, label
    return (node.tag,)


def leaves(root):
    """Value-bearing nodes, excluding empty schema/header placeholders."""
    for node in root.iter():
        if node.tag == 'option' or (not len(node) and (node.text or '').strip()):
            yield node


def value(node):
    return node.get('choix') if node.tag == 'option' else (node.text or '').strip()



def _locations(root, prefix=""):
    """Index every source node with a contextual, occurrence-qualified path."""
    found = {}
    def visit(node, path):
        found[id(node)] = path
        counts = defaultdict(int)
        for child in node:
            key = identity(child)
            counts[key] += 1
            visit(child, path + '/' + ':'.join(str(part) for part in key)
                  + f'[{counts[key]}]')
    visit(root, prefix + '/' + root.tag)
    return found


def merge_xml(source, template):
    """Return an independent v11 tree plus auditable value-transfer events.

    Events contain state, contextual XML path, source and destination value.
    Target-only values stay unchanged. Source-only values are reported dropped.
    A unique named parameter may move between sections within a record;
    ambiguous candidates are never selected by document order.
    """
    if source.tag != template.tag:
        raise ValueError(f'XML root mismatch: {source.tag} versus {template.tag}')
    if source.get('version') != '10.0' or template.get('version') != '11.0':
        raise ValueError('expected source XML version 10.0 and template version 11.0')
    output = deepcopy(template)
    events, consumed = [], set()
    source_paths = _locations(source)

    def walk(src, dst, path, scope):
        key = identity(dst)
        here = path + '/' + ':'.join(str(p) for p in key)
        if src is not None:
            consumed.add(id(src))
            if dst.tag in ('usm', 'sol', 'variete'):
                if 'nom' in src.attrib:
                    dst.set('nom', src.get('nom'))
            if dst.tag == 'option':
                choice = src.get('choix')
                allowed = {n.get('code') for n in dst.findall('choix')}
                if allowed and choice not in allowed:
                    raise ValueError(f'{here}: source option {choice!r} absent from v11 choices')
                dst.set('choix', choice)
                events.append(dict(state='transferred', path=here, source_path=source_paths[id(src)], source=value(src), target=value(dst)))
            elif not len(dst) and ((dst.text or '').strip() or
                                  (src.text or '').strip()):
                dst.text = src.text
                events.append(dict(state='transferred', path=here, source_path=source_paths[id(src)], source=value(src), target=value(dst)))
        if src is None:
            # Example operations in a template are not defaults for a new
            # management family. Never invent interventions absent in v10.
            for table in dst.iter('ta'):
                for record in list(table.findall('intervention')):
                    table.remove(record)
                table.set('nb_interventions', '0')
            default_paths = _locations(dst, here)
            for leaf in leaves(dst):
                events.append(dict(state='default', path=default_paths[id(leaf)], source=None, target=value(leaf)))
            return
        family = RECORDS.get(dst.tag)
        if family:
            exemplars = dst.findall(family)
            records = src.findall(family)
            if records and not exemplars:
                raise ValueError(f'{here}: no v11 {family} exemplar')
            for old in exemplars:
                dst.remove(old)
            for record in records:
                exemplar = next((n for n in exemplars if identity(n) == identity(record)), exemplars[0])
                clone = deepcopy(exemplar)
                if 'nom' in record.attrib:
                    clone.set('nom', record.get('nom'))
                walk(record, clone, here, record)
                dst.append(clone)
            if dst.tag == 'tv':
                dst.set('nb_varietes', str(len(records)))
            if dst.tag == 'ta':
                dst.set('nb_interventions', str(len(records)))
        by_key = defaultdict(list)
        for child in src:
            by_key[identity(child)].append(child)
        for child in list(dst):
            if child.tag == family:
                continue
            matches = by_key.get(identity(child), [])
            if len(matches) > 1:
                raise ValueError(f'{here}: ambiguous repeated XML key {identity(child)}')
            match = matches[0] if matches else None
            if match is None and child.tag in ('param', 'option'):
                candidates = [n for n in scope.iter(child.tag) if identity(n) == identity(child)]
                if len(candidates) == 1:
                    match = candidates[0]
            walk(match, child, here, scope)
        if dst.tag == 'intervention':
            dst.set('nb_colonnes', str(len(dst.findall('colonne'))))

    walk(source, output, '', source)
    for leaf in leaves(source):
        if id(leaf) not in consumed:
            events.append(dict(state='dropped', path=source_paths[id(leaf)], source=value(leaf), target=None))
    return output, events


def write_xml(root, path):
    """Write UTF-8 XML with a declaration and deterministic indentation."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ET.indent(root, space='  ')
    ET.ElementTree(root).write(path, encoding='utf-8', xml_declaration=True)
