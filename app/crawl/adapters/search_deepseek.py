"""Read-only DeepSeek Search API adapter, using the shared crawl safeguards."""
import json
import os
from ..errors import NotConfigured

ENDPOINT = 'https://api.deepseek.com/v1/tools/search'


def search(ctx, params):
    from app.data_access import personal_api
    if personal_api.required():
        saved = personal_api.settings()
        key = saved.get('key') if saved.get('provider') == 'deepseek' else ''
    else:
        key = os.getenv('DEEPSEEK_API_KEY', '').strip()
    if not key:
        raise NotConfigured('未配置 DeepSeek 搜索密钥')
    query = str(params.get('query') or '').strip()[:128]
    payload = json.dumps({'query': query, 'count': 4, 'need_content': True}, ensure_ascii=False).encode('utf-8')
    result = ctx.json(ENDPOINT, method='POST', body=payload,
                      headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    rows = result.get('results', [])
    if not isinstance(rows, list):
        return []
    return [{'url': x.get('url'), 'title': x.get('title'),
             'snippet': x.get('summary') or x.get('snippet') or '',
             'markdown': x.get('content') or '', 'published_at': x.get('date')}
            for x in rows[:4] if isinstance(x, dict)]
