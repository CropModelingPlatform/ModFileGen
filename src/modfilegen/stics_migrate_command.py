"""Command-line adapter for the STICS v10 XML workspace migration."""
from pathlib import Path
import xml.etree.ElementTree as ET
from modfilegen.stics_migration.workspace import migrate_workspace


def add_arguments(parser):
    parser.add_argument('source', type=Path, help='STICS v10 workspace containing usms.xml')
    parser.add_argument('--javastics', type=Path, required=True, help='JavaSTICS v11 installation supplying XML templates')
    parser.add_argument('--out', type=Path, required=True, help='new output workspace; must not exist')
    parser.add_argument('--plant-template', type=Path, help='optional v11 structural plant template for all species')
    return parser


def perform(args, stream):
    try:
        report = migrate_workspace(args.source, args.javastics, args.out, args.plant_template)
    except (OSError, ValueError, ET.ParseError) as error:
        print(f'STICS workspace migration failed: {error}', file=stream)
        return 1
    for entry in report['files']:
        if entry.get('selection') == 'generic-structural-fallback':
            print(f"Structural plant fallback: {entry['file']} <- {entry['template']}", file=stream)
    print(f"Migrated {len(report['files'])} files to {args.out}; see migration-report.json", file=stream)
    return 0
