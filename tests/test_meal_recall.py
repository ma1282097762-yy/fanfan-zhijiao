from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

from app.data_access import meal, user_scope
from app.meal import v1


def test_recall_distinguishes_said_eaten_from_selected_and_other_user(client, auth, monkeypatch):
    monkeypatch.setenv('FANFAN_MODE','1')
    # Fix the device-local date while keeping seed entries inside real retention.
    now = datetime.now(timezone.utc).astimezone(ZoneInfo('Asia/Shanghai'))
    monkeypatch.setattr(v1, 'local_now', lambda tz=None: now)
    uid='recall-owner'
    with user_scope(uid):
        def seed(state):
            data=state.setdefault('v1',{})
            yesterday=now-timedelta(days=1)
            data['chat']=[{'id':'actual','type':'user','at':now.isoformat(),'data':{'text':'我昨天吃了番茄炒蛋'}},
                          {'id':'question','type':'user','at':yesterday.isoformat(),'data':{'text':'昨天吃了什么？'}},
                          {'id':'negation','type':'user','at':yesterday.isoformat(),'data':{'text':'我没吃了米饭'}}]
            data['rounds']=[{'created_at':yesterday.isoformat(),'accepted_at':yesterday.isoformat(),'accepted':'r1','recommendations':[{'id':'r1','recipe':{'name':'清炒白菜'}},{'id':'r2','recipe':{'name':'未选的菜'}}]}]
        meal.update(uid,seed)
    result=client.post('/api/chat',headers=auth(uid),json={'message':'昨天我吃了什么？','client_timezone':'Asia/Shanghai'}).json()
    text=result['data']['messages'][0]['content']
    assert '番茄炒蛋' in text and '清炒白菜' in text
    assert '选过不一定代表已经吃过' in text
    assert '未选的菜' not in text and '米饭' not in text
    other=client.post('/api/chat',headers=auth('recall-other'),json={'message':'昨天我吃了什么？'}).json()
    assert '番茄炒蛋' not in str(other) and '没有找到' in str(other)


def test_unrecorded_meal_is_not_invented(client, auth, monkeypatch):
    monkeypatch.setenv('FANFAN_MODE','1')
    result=client.post('/api/chat',headers=auth('recall-empty'),json={'message':'你记得我昨晚吃了什么吗？'}).json()
    assert '不能确定' in result['data']['messages'][0]['content']


def test_old_chat_expires_but_meal_summary_survives_and_clear_removes_it(client, auth, monkeypatch):
    monkeypatch.setenv('FANFAN_MODE','1')
    owner='recall-archive-owner'
    now=datetime.now(timezone.utc)
    old=now-timedelta(days=100)
    with user_scope(owner):
        def seed(state):
            state['v1']={'chat':[{'id':'old-report','type':'user','at':old.isoformat(),
                'data':{'text':'我吃了蘑菇面'}},
                {'id':'old-noise','type':'user','at':old.isoformat(),
                 'data':{'text':'今天工作很忙'}}],
                'rounds':[{'id':'round-old','created_at':old.isoformat(),'accepted_at':old.isoformat(),
                    'accepted':'chosen-old','recommendations':[{'id':'chosen-old','recipe':{'name':'蒸南瓜'}}]}]}
        meal.update(owner,seed)
    history=client.get('/api/meals/v1/chat-history',headers=auth(owner)).json()['data']
    assert history['entries']==[]
    assert {(x['name'],x['kind']) for x in history['meal_archive']}=={('蘑菇面','reported'),('蒸南瓜','selected')}
    assert '今天工作很忙' not in str(history['meal_archive'])
    recall=client.post('/api/chat',headers=auth(owner),json={'message':'以前我吃了什么？'}).json()
    assert '蘑菇面' in str(recall) and '蒸南瓜' in str(recall)
    assert client.get('/api/meals/v1/chat-history',headers=auth('recall-archive-other')).json()['data']['meal_archive']==[]
    assert client.post('/api/meals/v1/clear',headers=auth(owner),json={'confirmed':True}).status_code==200
    assert client.get('/api/meals/v1/chat-history',headers=auth(owner)).json()['data']['meal_archive']==[]


def test_recall_meal_time_does_not_confuse_lunch_and_dinner(client, auth, monkeypatch):
    monkeypatch.setenv('FANFAN_MODE','1')
    local=datetime.now(timezone.utc).astimezone(ZoneInfo('Asia/Shanghai'))
    monkeypatch.setattr(v1,'local_now',lambda tz=None:local)
    yesterday=(local-timedelta(days=1)).isoformat()
    with user_scope('recall-mealtimes'):
        def seed(state):
            state['v1']={'chat':[
                {'id':'lunch','type':'user','at':yesterday,'timezone':'Asia/Shanghai','data':{'text':'我中午吃了蛋炒饭'}},
                {'id':'dinner','type':'user','at':yesterday,'timezone':'Asia/Shanghai','data':{'text':'我晚饭吃了南瓜粥'}},
                {'id':'unknown','type':'user','at':yesterday,'timezone':'Asia/Shanghai','data':{'text':'我吃了苹果'}},
            ]}
        meal.update('recall-mealtimes',seed)
    result=client.post('/api/chat',headers=auth('recall-mealtimes'),json={'message':'昨天晚饭我吃了什么？','client_timezone':'Asia/Shanghai'}).json()
    text=result['data']['messages'][0]['content']
    assert '南瓜粥' in text and '蛋炒饭' not in text
    assert '苹果（未记餐次）' in text


def test_multiple_reported_meals_keep_their_own_dates(client, auth, monkeypatch):
    monkeypatch.setenv('FANFAN_MODE','1')
    local=datetime.now(timezone.utc).astimezone(ZoneInfo('Asia/Shanghai'))
    monkeypatch.setattr(v1,'local_now',lambda tz=None:local)
    with user_scope('recall-multi'):
        meal.update('recall-multi',lambda state:state.update({'v1':{'chat':[{
            'id':'multi','type':'user','at':local.isoformat(),'timezone':'Asia/Shanghai',
            'data':{'text':'昨天吃了面条，今天吃了米饭'}}]}}))
    archive=client.get('/api/meals/v1/chat-history',headers=auth('recall-multi')).json()['data']['meal_archive']
    dates={x['name']:x['date'] for x in archive}
    assert dates['面条']==(local.date()-timedelta(days=1)).isoformat()
    assert dates['米饭']==local.date().isoformat()
