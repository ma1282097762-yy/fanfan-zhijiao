import time
import threading
from pathlib import Path

from app.data_access import meal, user_scope
from app.meal import images


PNG = b'\x89PNG\r\n\x1a\n' + b'test-only-image'
RID = 'a' * 32
RID2 = 'b' * 32


def seed(uid):
    recipe = {'name':'番茄鸡蛋面','ingredients':['面条 1把','番茄 1个','鸡蛋 2个']}
    with user_scope(uid):
        meal.update(uid, lambda s: s.update({'v1':{'rounds':[{'id':'r','created_at':'2999','recommendations':[{'id':RID,'recipe':recipe},{'id':RID2,'recipe':recipe}]}]}}))
    return recipe


def wait_for(client, headers, state, rid=RID):
    for _ in range(150):
        result=client.get('/api/meals/v1/images/'+rid,headers=headers).json()['data']
        if result['state']==state:
            return result
        time.sleep(.01)
    raise AssertionError(result)


def test_unconfigured_never_starts_or_leaks_other_users(client, auth, monkeypatch):
    seed('image-owner')
    monkeypatch.delenv('MEAL_IMAGE_API_KEY',raising=False)
    monkeypatch.delenv('MEAL_IMAGE_WORKSPACE_ID',raising=False)
    monkeypatch.setattr(images,'_generate',lambda *args: (_ for _ in ()).throw(AssertionError('must not call')))
    a,b=auth('image-owner'),auth('image-other')
    assert client.post('/api/meals/v1/images/'+RID,headers=a,json={}).json()['data']['state']=='not_configured'
    assert client.get('/api/meals/v1/images/'+RID,headers=b).status_code==404
    assert client.post('/api/meals/v1/images/'+RID,headers=a).status_code==415
    assert client.post('/api/meals/v1/images/'+RID,headers={**a,'Origin':'https://untrusted.example'},json={}).status_code==403


def test_image_generation_cached_isolated_and_cleared(client, auth, monkeypatch):
    expected=seed('image-cache-owner')
    monkeypatch.setenv('MEAL_IMAGE_API_KEY','fake-key')
    monkeypatch.setenv('MEAL_IMAGE_WORKSPACE_ID','workspace-test')
    calls=[]
    monkeypatch.setattr(images,'_generate',lambda config,recipe: calls.append(recipe) or PNG)
    a,b=auth('image-cache-owner'),auth('image-cache-other')
    assert client.post('/api/meals/v1/images/'+RID,headers=a,json={}).json()['data']['state']=='pending'
    ready=wait_for(client,a,'ready')
    content=client.get(ready['url'],headers=a)
    assert content.content==PNG and content.headers['content-type']=='image/png'
    assert client.get(ready['url'],headers=b).status_code==404
    assert client.get('/api/meals/v1/images/'+RID2,headers=a).json()['data']['state']=='ready'
    assert calls==[expected]
    assert client.post('/api/meals/v1/clear',headers=a,json={'confirmed':True}).status_code==200
    assert client.get(ready['url'],headers=a).status_code==404
    assert not any((Path(images.os.environ['DATA_DIR'])/'meal_images').rglob('*.image'))


def test_clear_during_generation_does_not_recreate_private_image(client, auth, monkeypatch):
    seed('image-clear-owner')
    monkeypatch.setenv('MEAL_IMAGE_API_KEY','fake-key')
    monkeypatch.setenv('MEAL_IMAGE_WORKSPACE_ID','workspace-test')
    begun=threading.Event(); release=threading.Event(); done=threading.Event()
    def generate(*_):
        begun.set(); release.wait(3); done.set(); return PNG
    monkeypatch.setattr(images,'_generate',generate)
    a=auth('image-clear-owner')
    client.post('/api/meals/v1/images/'+RID,headers=a,json={})
    assert begun.wait(2)
    assert client.post('/api/meals/v1/clear',headers=a,json={'confirmed':True}).status_code==200
    release.set(); assert done.wait(2)
    for _ in range(100):
        with images._lock:
            active=any(k[0]=='image-clear-owner' and v=='pending' for k,v in images._jobs.items())
        if not active: break
        time.sleep(.01)
    assert client.get('/api/meals/v1/images/'+RID+'/content',headers=a).status_code==404


def test_provider_request_is_recipe_specific_and_download_is_restricted(monkeypatch):
    import httpx
    import json
    seen=[]
    def handler(request):
        seen.append(request)
        if request.method=='POST':
            payload=json.loads(request.content)
            assert payload['model']=='qwen-image-2.1-turbo'
            assert '番茄鸡蛋面' in payload['prompt']
            assert '番茄 1个' in payload['prompt']
            return httpx.Response(200,json={'data':[{'url':'https://result.oss-cn-beijing.aliyuncs.com/food.png'}]})
        return httpx.Response(200,content=PNG,headers={'Content-Type':'image/png'})
    original=httpx.Client
    monkeypatch.setattr(images.httpx,'Client',lambda **kwargs: original(transport=httpx.MockTransport(handler),**kwargs))
    body=images._generate(('fake','https://workspace.cn-beijing.maas.aliyuncs.com/compatible-mode/v1','qwen-image-2.1-turbo'), {'name':'番茄鸡蛋面','ingredients':['番茄 1个']})
    assert body==PNG and len(seen)==2
    assert seen[0].url.host=='workspace.cn-beijing.maas.aliyuncs.com'
    assert 'authorization' not in seen[1].headers
