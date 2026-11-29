"""Load bounded, trusted project facts for the text-only AI context."""
from pathlib import Path


DEFAULT_PATH = Path(__file__).resolve().parent.parent / 'ontology' / 'underbot.ttl'


def knowledge_snapshot(path='', max_bytes=12_000):
    source = Path(path).expanduser() if path else DEFAULT_PATH
    try:
        size = source.stat().st_size
        if size > max_bytes:
            return {'available': False, 'error_code': 'too_large'}
        graph = source.read_text(encoding='utf-8')
        if not graph.strip():
            return {'available': False, 'error_code': 'empty'}
        return {
            'available': True,
            'format': 'text/turtle',
            'source': source.name,
            'graph': graph,
        }
    except FileNotFoundError:
        return {'available': False, 'error_code': 'not_found'}
    except (OSError, UnicodeError):
        return {'available': False, 'error_code': 'unreadable'}
