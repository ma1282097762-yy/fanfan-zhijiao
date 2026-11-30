"""Public recipe catalogue and pages, fetched through the guarded HTTP client."""
import base64
from urllib.parse import quote, unquote, urlsplit
from ..errors import CrawlError

ROOT = 'https://api.github.com/repos/Anduin2017/HowToCook/git/trees/master?recursive=1'
CONTENT = 'https://api.github.com/repos/Anduin2017/HowToCook/contents/'
PAGE = 'https://github.com/Anduin2017/HowToCook/blob/master/'


def catalogue(ctx):
    tree = ctx.json(ROOT).get('tree', [])
    paths = [row.get('path', '') for row in tree if isinstance(row, dict)
             and row.get('type') == 'blob' and row.get('path', '').startswith('dishes/')
             and row.get('path', '').endswith('.md')
             and not row.get('path', '').endswith('/README.md')]
    if not paths:
        raise CrawlError('Public recipe source has no recipes')
    return [{'url': 'https://github.com/Anduin2017/HowToCook', 'title': '公开菜谱目录',
             'markdown': '\n'.join(paths), 'snippet': '公开菜谱目录'}]


def recipe_page(ctx, params):
    url = params.get('url', '')
    parsed = urlsplit(url)
    prefix = '/Anduin2017/HowToCook/blob/master/'
    if parsed.scheme != 'https' or parsed.netloc != 'github.com' or not parsed.path.startswith(prefix) or parsed.query or parsed.fragment:
        raise CrawlError('Invalid recipe source')
    path = unquote(parsed.path[len(prefix):])
    if not path.startswith('dishes/') or not path.endswith('.md') or any(part in {'.', '..'} for part in path.split('/')) or '\\' in path:
        raise CrawlError('Invalid recipe path')
    try:
        payload = ctx.json(CONTENT + quote(path, safe='/'))
        if payload.get('encoding') != 'base64':
            raise CrawlError('Recipe source returned unexpected content')
        content = base64.b64decode(payload.get('content', ''), validate=False).decode('utf-8')
    except (ValueError, UnicodeError):
        raise CrawlError('Recipe source returned invalid content') from None
    if not content.strip():
        raise CrawlError('Recipe source is empty')
    return [{'url': PAGE + quote(path, safe='/'), 'title': path.rsplit('/', 1)[-1][:-3],
             'markdown': content[:8000], 'snippet': content[:1000]}]
