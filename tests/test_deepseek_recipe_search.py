import json
from app.crawl.adapters import search_deepseek
from app.meal import v1


def test_official_search_request_uses_configured_key(monkeypatch):
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'synthetic-key')
    class Fetcher:
        def json(self, url, **kwargs):
            assert url == search_deepseek.ENDPOINT
            assert kwargs['method'] == 'POST'
            assert kwargs['headers']['Authorization'] == 'Bearer synthetic-key'
            assert json.loads(kwargs['body']) == {'query': '晚餐 菜谱', 'count': 4, 'need_content': True}
            return {'results': [{'url': 'https://example.com/recipe', 'title': '菜谱', 'content': '做法', 'summary': '摘要'}]}
    result = search_deepseek.search(Fetcher(), {'query': '晚餐 菜谱'})
    assert result[0]['markdown'] == '做法' and result[0]['url'] == 'https://example.com/recipe'


def test_online_search_query_omits_private_meal_preferences(monkeypatch):
    monkeypatch.setenv('MEAL_RECIPE_SOURCE', 'deepseek')
    calls = []
    def route(adapter, **kwargs):
        calls.append((adapter, kwargs))
        if adapter == 'search.deepseek':
            return {'items': [{'markdown': '公开菜谱正文' * 20}]}
        return {'items': []}
    monkeypatch.setattr(v1.crawl_router, 'route', route)
    result = v1.get_source('synthetic-user', '晚餐', '我家里有私有食材', dislikes=['私有忌口'])
    assert result and calls[0][1]['query'] == '晚餐 家常菜 菜谱 做法'
    assert '私有' not in repr(calls)
