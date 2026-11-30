"""Evidence-based answers from a user's own meal history."""
from datetime import date, datetime, timedelta
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.meal import v1

# Only treat questions about past meals as recall, not current meal requests.
RECALL = re.compile(r'(?:昨天|昨晚|昨日|前天|上周|上星期|以前|之前|过去|最近|前几天|上次|\d{1,2}月\d{1,2}日?).{0,30}(?:吃了?|吃过|吃的|选了?).{0,12}(?:什么|啥|哪些|哪(?:道|些|个)|什么菜)|(?:记得|记不记得|回忆|查查|看看).{0,35}(?:昨天|昨晚|前天|上周|之前|以前|最近|上次|\d{1,2}月\d{1,2}日?).{0,20}(?:吃了?|吃过|吃的|选了?)')
EATEN = re.compile(r'(?<!没)(?<!不)(?<!别)(?:吃了|吃过|吃的是|吃的有|吃过的有)\s*([^，,。！？!?；;\n]{1,60})')
NOT_ASSERTION = re.compile(r'什么|啥|哪(?:些|个|道)|吗|么|没有|没吃|没做|想吃|打算|准备|如果|要是|还没|不记得|记不清|是否|有没有|也许|可能|[?？]')


def _parse_at(value, tz):
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return dt.astimezone(tz) if dt.tzinfo else None
    except (ValueError, TypeError, OverflowError):
        return None


def _range(text, now):
    day = now.date()
    exact = re.search(r'(\d{1,2})月(\d{1,2})日?', text)
    if exact:
        try:
            day = date(day.year, int(exact.group(1)), int(exact.group(2)))
            if day > now.date():
                day = day.replace(year=day.year - 1)
        except ValueError:
            return date.min, now.date(), '之前'
    elif '前天' in text:
        day -= timedelta(days=2)
    elif any(word in text for word in ('昨天', '昨晚', '昨日')):
        day -= timedelta(days=1)
    elif any(word in text for word in ('上周', '上星期')):
        monday = day - timedelta(days=day.weekday()+7)
        return monday, monday+timedelta(days=6), '上周'
    elif '前几天' in text:
        return day-timedelta(days=7), day, '前几天'
    else:
        return date.min, day, '之前'
    return day, day, day.strftime('%m月%d日')


def _mentioned_day(text, at):
    day = at.date()
    if '前天' in text:
        return day-timedelta(days=2)
    if any(word in text for word in ('昨天','昨晚','昨日')):
        return day-timedelta(days=1)
    if any(word in text for word in ('上周','上星期','前几天','以前','之前')):
        return None  # No reliable exact date.
    return day


def _zone(name):
    try:
        return ZoneInfo(name) if name else datetime.now().astimezone().tzinfo
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return datetime.now().astimezone().tzinfo


def _meal_slot(text):
    if re.search(r'昨晚|晚餐|晚饭|晚上', text):
        return '晚餐'
    if re.search(r'午餐|午饭|中午', text):
        return '午餐'
    if re.search(r'早餐|早饭|早上|早晨', text):
        return '早餐'
    return ''


def archive_records(data):
    """Before expiry retain only explicit meal reports and accepted recipes."""
    archive = data.setdefault('meal_archive', [])
    seen = {item.get('id') for item in archive}
    for entry in data.get('chat', []):
        if entry.get('type') != 'user':
            continue
        content = (entry.get('data') or {}).get('text', '')
        if not isinstance(content, str):
            continue
        at = _parse_at(entry.get('at'), _zone(entry.get('timezone')))
        if not at:
            continue
        source = str(entry.get('id') or '')
        if not source:
            continue
        for match in EATEN.finditer(content):
            boundary = max((content.rfind(char, 0, match.start()) for char in '，,。！？!?；;\n'), default=-1)
            clause = content[boundary+1:match.end()]
            if NOT_ASSERTION.search(clause):
                continue
            day = _mentioned_day(clause, at)
            ident = 'chat:' + source + ':' + str(match.start())
            if not day or ident in seen or ('chat:' + source in seen and match.start() == content.find('吃')):
                continue
            name = match.group(1).strip(' ：:，,。 ')[:60]
            if name:
                archive.append({'id':ident, 'date':day.isoformat(), 'kind':'reported', 'name':name,
                                'meal':_meal_slot(clause)})
                seen.add(ident)
    for round_ in data.get('rounds', []):
        ident = round_.get('accepted')
        key = 'selected:' + str(ident or '')
        if not ident or key in seen:
            continue
        at = _parse_at(round_.get('accepted_at') or round_.get('created_at'), _zone(round_.get('timezone')))
        item = next((r for r in round_.get('recommendations', []) if r.get('id') == ident), None)
        name = ((item or {}).get('recipe') or {}).get('name')
        if at and isinstance(name, str) and name.strip():
            archive.append({'id':key, 'date':at.date().isoformat(), 'kind':'selected', 'name':name.strip()[:80],
                            'meal':str(round_.get('meal') or '')[:20]})
            seen.add(key)


def recall(uid, text, client_timezone=None):
    now = v1.local_now(client_timezone)
    start, end, label = _range(text, now)
    requested_meal = _meal_slot(text)
    data = v1.get_v1(uid)
    eaten, selected = [], []
    for item in data.get('meal_archive', []):
        try:
            day = date.fromisoformat(item.get('date', ''))
        except (ValueError, TypeError):
            continue
        meal = str(item.get('meal') or '')
        if (start <= day <= end and item.get('kind') in ('reported','selected') and
                isinstance(item.get('name'), str) and (not requested_meal or not meal or meal == requested_meal)):
            suffix = '（未记餐次）' if requested_meal and not meal else ''
            (eaten if item['kind'] == 'reported' else selected).append((day, item['name'] + suffix))
    eaten = sorted(set(eaten), reverse=True)[:8]
    selected = sorted(set(selected), reverse=True)[:8]
    if not eaten and not selected:
        return f'米粒翻了翻{label}的记录，没有找到你明确说吃过的菜，也没有找到选中的菜谱。之前没记录的话，我暂时不能确定哦。'
    parts = []
    if eaten:
        parts.append('你在聊天里说吃过：\n'+'\n'.join(f'· {day:%Y年%m月%d日}：{content}' for day, content in eaten))
    if selected:
        parts.append('当时选中的菜谱：\n'+'\n'.join(f'· {day:%Y年%m月%d日}：{name}' for day, name in selected)+'\n选过不一定代表已经吃过哦。')
    return '米粒帮你翻到啦：\n'+'\n\n'.join(parts)
