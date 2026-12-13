#!/usr/bin/env python3
"""礦車實驗 路網網站 — 資料更新工具

網站是單一 HTML 檔，路網資料放在
<script id="network-data" type="application/json"> … </script> 區塊。
這支程式負責讀寫那個區塊，不會動到網頁的其他部分。

用法：
  python update_network.py check   index.html
  python update_network.py extract index.html data.json
  python update_network.py inject  data.json index.html
  python update_network.py merge   index.html --aarc export.txt [--svg map.svg] [--date YYYY-MM-DD] [--dry-run]
  python update_network.py history index.html 通車順序.txt [--dry-run]
  python update_network.py mclines index.html minescript/mc_lines.json
  python update_network.py dist    index.html ride_logs/*.json 高鐵運河.csv [--dry-run] [--include-flagged]

merge 會用 AARC 匯出的路線文字更新路線與站序，並保留既有的設定
（代號、英文名、顯示方向、站外轉乘、距離）。給了 --svg（AARC 匯出的 SVG）時，
也會更新路網圖線形、車站位置與英文站名。

mclines 匯出遊戲內量站距腳本（minescript/ride_record.py）要用的路線清單。
dist 把搭車記錄（ride_record 產生的 .json）或手填的 .csv（起站,迄站,路線,距離）
併進 dist，停車座標存到 coords（{站名: {路線id: [x, y, z]}}）。

merge / --svg 需要：pip install svgpathtools numpy scipy
check / extract / inject 只用標準函式庫。
"""
import argparse, json, math, os, re, sys
from collections import Counter, defaultdict

BLOCK = re.compile(r'(<script id="network-data" type="application/json">)(.*?)(</script>)', re.S)
HSR_COLORS = {'#000000'}          # 黑白虛線 = 高鐵（藍冰＋船）
CANAL_COLORS = {'#a2f5ec'}        # 淺青綠 = 運河（另一家公司）


# ---------------------------------------------------------------- HTML 區塊讀寫
def read_html(path):
    html = open(path, encoding='utf-8').read()
    m = BLOCK.search(html)
    if not m:
        sys.exit(f'{path}：找不到 network-data 區塊')
    return html, json.loads(m.group(2))


def write_html(path, html, data):
    js = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    out = BLOCK.sub(lambda m: m.group(1) + js + m.group(3), html, count=1)
    open(path, 'w', encoding='utf-8').write(out)


def norm_color(c):
    c = c.strip().lower()
    if re.fullmatch(r'#[0-9a-f]{3}', c):
        c = '#' + ''.join(ch * 2 for ch in c[1:])
    return c


# ---------------------------------------------------------------- AARC 匯出文字
def parse_aarc(path):
    """格式：每條線兩行。第一行「線名 #色碼」（線名可空白），第二行站名以空白分隔。
    緊接在同色線後面、沒有線名的同色項目視為支線（黑色高鐵例外，每段各自是一條線）。
    首站＝末站代表環線。"""
    raw = [ln for ln in open(path, encoding='utf-8').read().splitlines() if ln.strip()]
    if len(raw) % 2:
        sys.exit('匯出檔行數是奇數：每條線應該是「標題行＋站名行」兩行')
    entries = []
    for i in range(0, len(raw), 2):
        m = re.match(r'^\s*(.*?)\s*(#[0-9A-Fa-f]{3,6})\s*$', raw[i])
        if not m:
            sys.exit(f'第 {i + 1} 行不是「線名 #色碼」：{raw[i]!r}')
        entries.append(dict(name=m.group(1) or None, color=norm_color(m.group(2)), stations=raw[i + 1].split()))
    lines = []
    for e in entries:
        prev = lines[-1] if lines else None
        if prev and prev['color'] == e['color'] and e['color'] not in HSR_COLORS and not e['name']:
            prev['branches'].append(e['stations'])
            continue
        st = e['stations']
        loop = len(st) > 2 and st[0] == st[-1]
        lines.append(dict(name=e['name'], color=e['color'], loop=loop, stations=st[:-1] if loop else st, branches=[]))
    return lines


def all_stations(line):
    return set(line['stations']) | {s for b in line['branches'] for s in b}


# ---------------------------------------------------------------- AARC SVG
def parse_svg(path):
    """回傳 (stations, line_paths, rivers)。
    stations: {中文站名: dict(en, x0, y0, w, h, lx, ly, anc, cx, cy)}
    依 AARC 預設樣式：中文站名 font-size 26、英文 18；站點是白底、stroke-width 4 的路徑；
    路線是 fill none、stroke-width 14 的路徑；河流 stroke #c3e5eb。"""
    import numpy as np
    from svgpathtools import parse_path
    from scipy.optimize import linear_sum_assignment

    s = open(path, encoding='utf-8').read()
    attr = lambda a, k: (re.search(r'\b' + k + r'="([^"]*)"', a) or [None, None])[1]
    els = re.findall(r'<(path|text)([^>]*?)(?:/>|>(.*?)</text>)', s, re.S)
    markers, labels, line_paths, rivers = [], [], [], []
    for tag, a, body in els:
        if tag == 'path':
            st, fl, w, d = attr(a, 'stroke'), attr(a, 'fill'), attr(a, 'stroke-width'), attr(a, 'd')
            if fl == 'none' and w == '14' and st:
                line_paths.append(dict(color=norm_color(st), d=d))
            elif st and norm_color(st) == '#c3e5eb':
                rivers.append(d)
            elif fl == '#fff' and w == '4' and st:
                for sp in parse_path(d).continuous_subpaths():
                    x0, x1, y0, y1 = sp.bbox()
                    markers.append(dict(cx=(x0 + x1) / 2, cy=(y0 + y1) / 2, x0=x0, x1=x1, y0=y0, y1=y1))
        else:
            if attr(a, 'stroke'):          # 白色描邊的重複文字
                continue
            labels.append(dict(t=re.sub(r'<[^>]+>', '', body).strip(), x=float(attr(a, 'x')), y=float(attr(a, 'y')),
                               fs=attr(a, 'font-size'), anc=attr(a, 'text-anchor') or 'start'))
    zh = [l for l in labels if l['fs'] == '26']
    en = [l for l in labels if l['fs'] == '18']
    st = []
    for z in zh:
        e = next((e for e in en if abs(e['x'] - z['x']) < 1 and abs(e['y'] - z['y'] - 25) < 1), None)
        st.append(dict(zh=z['t'], en=e['t'].strip() if e else '', x=z['x'], y=z['y'], anc=z['anc']))
    # 站名框中心對站點（匈牙利法），剩下的站點（轉乘站的多個圓）併入最近的站
    C = np.zeros((len(st), len(markers)))
    for i, x in enumerate(st):
        tw = len(x['zh']) * 26
        cx = {'middle': x['x'], 'end': x['x'] - tw / 2}.get(x['anc'], x['x'] + tw / 2)
        cy = x['y'] + 12
        for j, m in enumerate(markers):
            C[i, j] = math.hypot(max(0, abs(m['cx'] - cx) - tw / 2), max(0, abs(m['cy'] - cy) - 25))
    r, c = linear_sum_assignment(C)
    owner = {int(j): int(i) for i, j in zip(r, c)}
    groups = defaultdict(list)
    for j, i in owner.items():
        groups[i].append(j)
    for j, m in enumerate(markers):
        if j in owner:
            continue
        i = min(owner.values(), key=lambda i: math.hypot(m['cx'] - markers[groups[i][0]]['cx'], m['cy'] - markers[groups[i][0]]['cy']))
        groups[i].append(j)
    out = {}
    for i, x in enumerate(st):
        ms = [markers[j] for j in groups.get(i, [])]
        if not ms:
            continue
        x0, x1 = min(m['x0'] for m in ms), max(m['x1'] for m in ms)
        y0, y1 = min(m['y0'] for m in ms), max(m['y1'] for m in ms)
        out[x['zh']] = dict(en=x['en'], x0=x0, y0=y0, w=x1 - x0, h=y1 - y0, lx=x['x'], ly=x['y'],
                            anc={'middle': 'm', 'end': 'e'}.get(x['anc'], 's'), cx=(x0 + x1) / 2, cy=(y0 + y1) / 2)
    return out, line_paths, rivers


NUM = re.compile(r'-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?')


def compact(d):
    """座標保留一位小數。注意 SVG 可以把數字連寫（12.34.56＝12.34 與 .56），要逐一切開再補空白。"""
    f = lambda m: ' ' + (('%.1f' % round(float(m.group()), 1)).rstrip('0').rstrip('.'))
    return re.sub(r'\s+', ' ', NUM.sub(f, d)).replace(' -', '-').strip()


def assign_paths(line_paths, lines, svg_st):
    """把每段 SVG 線形對到路線 id：先比顏色，同色多條時看沿線經過哪些站。"""
    from svgpathtools import parse_path
    res, warn = [], []
    for p in line_paths:
        cands = [l for l in lines if l['color'] == p['color']]
        if not cands:
            warn.append(f'SVG 有 {p["color"]} 的線形，但匯出文字裡沒有這個顏色的線')
            continue
        if len(cands) > 1:
            path = parse_path(p['d'])
            pts = [path.point(i / 400) for i in range(401)]
            near = {s for s, v in svg_st.items() if min(abs(complex(v['cx'], v['cy']) - q) for q in pts) < max(v['w'], v['h']) / 2 + 12}
            cands.sort(key=lambda l: -len(near & all_stations(l)))
        res.append([cands[0]['id'], compact(p['d'])])
    return res, warn


# ---------------------------------------------------------------- merge
def match_lines(new, old):
    used, pairs = set(), {}
    for i, n in enumerate(new):                       # 1. 同色＋同線名
        for o in old:
            if o['id'] not in used and n['name'] and o['color'] == n['color'] and o.get('name') == n['name']:
                pairs[i] = o; used.add(o['id']); break
    for i, n in enumerate(new):                       # 2. 同色，且新舊都只有一條
        if i in pairs:
            continue
        oc = [o for o in old if o['color'] == n['color'] and o['id'] not in used]
        nc = [j for j, x in enumerate(new) if x['color'] == n['color'] and j not in pairs]
        if len(oc) == 1 and len(nc) == 1:
            pairs[i] = oc[0]; used.add(oc[0]['id'])
    for i, n in enumerate(new):                       # 3. 同色，站重疊最多（Jaccard ≥ 0.3）
        if i in pairs:
            continue
        best, bj = None, 0.3
        for o in old:
            if o['id'] in used or o['color'] != n['color']:
                continue
            a, b = all_stations(n), all_stations(o)
            j = len(a & b) / max(1, len(a | b))
            if j >= bj:
                best, bj = o, j
        if best:
            pairs[i] = best; used.add(best['id'])
    return pairs


def merge(data, aarc_lines, svg=None, date=None):
    rep = []
    old = data['lines']
    pairs = match_lines(aarc_lines, old)
    nid = max([int(l['id'][1:]) for l in old] + [0]) + 1
    lines = []
    for i, n in enumerate(aarc_lines):
        o = pairs.get(i)
        if o:
            l = dict(o)
            if n['name'] and n['name'] != o.get('name'):
                rep.append(f'線名變更：{o["label"]} → {n["name"]}（英文名、代號請確認）')
                l['label'] = n['name']
            l.update(name=n['name'] or o.get('name'), loop=n['loop'], stations=n['stations'], branches=n['branches'])
            a, b = all_stations(o), all_stations(n)
            if a != b:
                rep.append(f'{l["label"]}：新增站 {sorted(b - a) or "無"}；移除站 {sorted(a - b) or "無"}')
        else:
            sysk = 'hsr' if n['color'] in HSR_COLORS else 'canal' if n['color'] in CANAL_COLORS else 'metro'
            l = dict(id=f'L{nid:02d}', name=n['name'], label=n['name'] or f'{n["color"]} 線', label_en=None,
                     label_en_auto=False, code=None, color=n['color'], system=sysk, loop=n['loop'],
                     stations=n['stations'], branches=n['branches'], view=None)
            nid += 1
            rep.append(f'新路線 {l["id"]}（{l["label"]}，{n["color"]}）：需要代號 code、英文名 label_en；系統預設為 {sysk}')
        v = l.get('view') or ''
        if v.startswith('start:') and v[6:] not in l['stations']:
            rep.append(f'{l["label"]}：顯示起點 {v[6:]} 已不在線上，已取消 view')
            l['view'] = None
        lines.append(l)
    for o in old:
        if o not in pairs.values():
            rep.append(f'路線已不在匯出檔中，已移除：{o["id"]} {o["label"]}')
    data['lines'] = lines
    names = set().union(*[all_stations(l) for l in lines])
    # 站名英文
    st = {}
    for s in sorted(names):
        e = data['stations'].get(s)
        if svg and svg[0].get(s, {}).get('en'):
            st[s] = dict(en=svg[0][s]['en'], auto=False)
        elif e:
            st[s] = e
        else:
            rep.append(f'新站 {s}：沒有英文名，請音譯並標 auto=true（網頁會加 *）')
    gone = set(data['stations']) - names
    if gone:
        rep.append(f'移除的站：{sorted(gone)}')
    data['stations'] = st
    # 站外轉乘、距離
    keep = [w for w in data.get('walks', []) if w[0] in names and w[1] in names]
    for w in data.get('walks', []):
        if w not in keep:
            rep.append(f'站外轉乘 {w[0]}↔{w[1]} 有站已不存在，已移除')
    data['walks'] = keep
    ids = {l['id'] for l in lines}
    data['dist'] = {k: v for k, v in data.get('dist', {}).items() if k.split('|')[0] in names and k.split('|')[1] in names and k.split('|')[2] in ids}
    if 'coords' in data:
        data['coords'] = {st_: {i: xyz for i, xyz in v.items() if i in ids} for st_, v in data['coords'].items() if st_ in names}
    # 路網圖
    if svg:
        svg_st, paths, rivers = svg
        mlines, warn = assign_paths(paths, lines, svg_st)
        rep += warn
        data['map'] = dict(lines=mlines, rivers=[compact(d) for d in rivers],
                           st={s: [round(v['x0']), round(v['y0']), round(v['w']), round(v['h']), round(v['lx']), round(v['ly']), v['anc']]
                               for s, v in svg_st.items() if s in names})
        extra = set(svg_st) - names
        if extra:
            rep.append(f'SVG 有、匯出文字沒有的站（未放進資料）：{sorted(extra)}')
    if data.get('history', {}).get('stages'):
        raw = [dict(n=s['n'], title=s.get('title'), title_en=s.get('title_en'), desc=s.get('desc'), desc_en=s.get('desc_en'),
                    time=s.get('time'), segs=[{k: v for k, v in g.items() if k not in ('chains', 'chains2', 'geo', 'approx')} for g in s['segs']]) for s in data['history']['stages']]
        data['history'], hr = resolve_history(data, raw)
        rep += [f'通車順序：{x}' for x in hr]
    if date:
        data['updated'] = date
    return data, rep


# ---------------------------------------------------------------- 通車順序（路網發展動畫）
def line_graph(line):
    """路線自己的相鄰表（含環線閉合、支線）。"""
    g = defaultdict(list)
    seqs = [line['stations'] + ([line['stations'][0]] if line['loop'] else [])] + line['branches']
    for seq in seqs:
        for a, b in zip(seq, seq[1:]):
            g[a].append(b); g[b].append(a)
    return g


def line_path(g, a, b):
    """路線內最短路徑（環線自動走短邊）。"""
    prev, q = {a: None}, [a]
    while q:
        x = q.pop(0)
        if x == b:
            out = []
            while x is not None:
                out.append(x); x = prev[x]
            return out[::-1]
        for y in g[x]:
            if y not in prev:
                prev[y] = x; q.append(y)
    return None


def _nk(x):
    x = (x or '').strip().lower().replace('（', '(').replace('）', ')')
    return re.sub(r'線$', '', x)


def find_line(lines, key):
    k = _nk(key)
    for l in lines:
        cands = [l['id'], l.get('code'), l.get('label'), l.get('name'), l.get('label_en')]
        if any(c and (c.lower() == key.strip().lower() or _nk(c) == k) for c in cands):
            return l
    return None


def _ekey(a, b):
    return tuple(sorted((a, b)))


def resolve_seg(lines, row, aug=None):
    """row = dict(line, from, to, via)。回傳 (chains, 錯誤訊息, 附註)。chains 是站序清單的清單。
    aug = {路線id: {邊: 來源路線id 或 None}}：改線／刪線留下的、現有路網已不存在的區間，讓當時的增線能對得上。
    附註 = dict(geo=借用線形的路線 id；approx=True 表示有區間只能用站到站直線近似)。"""
    l = find_line(lines, row['line'])
    if not l:
        return None, f'找不到路線「{row["line"]}」', {}
    if row['from'] == '全線':
        seq = l['stations'] + ([l['stations'][0]] if l['loop'] else [])
        return [seq] + [list(b) for b in l['branches']], None, {}
    g = line_graph(l)
    native = {_ekey(a, b) for a in g for b in g[a]}
    extra = (aug or {}).get(l['id'], {})
    for (a, b) in extra:
        g[a].append(b); g[b].append(a)
    pts = [row['from']] + ([row['via']] if row.get('via') else []) + [row['to']]
    for s in pts:
        if s not in g:
            return None, f'{l["label"]} 沒有「{s}」這站', {}
    chain = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        p = line_path(g, a, b)
        if not p:
            return None, f'{l["label"]} 上 {a} 到 {b} 不相連', {}
        chain += p[1:]
    note = {}
    for a, b in zip(chain, chain[1:]):
        k = _ekey(a, b)
        if k not in native:
            src = extra.get(k)
            if src:
                note.setdefault('geo', src)
            else:
                note['approx'] = True
    return [chain], None, note


REMOVE_WORDS = ('刪線', '停駛', '廢線')


def _take_via(parts):
    if '經' in parts:
        i = parts.index('經')
        return parts[:i], (parts[i + 1] if i + 1 < len(parts) else None)
    return parts, None


def _span(parts):
    """['起','訖'] 或 ['全線'] → (from, to)；其他回 None。"""
    if len(parts) == 1 and parts[0] == '全線':
        return '全線', None
    if len(parts) == 2:
        return parts[0], parts[1]
    return None


def parse_history(path):
    """格式（# 開頭是註解；行尾 @時間 是選填的時間文字）：
    == 1 標題 | English title @時間    （期；標題、時間可省）
    (背景說明 | English)               （整行括號：這一期的背景說明）
    紅線 獨居山 南薩伊                 （增線：線名或代號、起站、迄站；也可寫 獨居山-南薩伊）
    橘線 全線
    環狀線 怡屋 中途島 經 獨居山       （環線或支線指定經過的站）
    刪線 紅線 起站 迄站                （停駛，之後留灰色痕跡；也可寫「停駛」「廢線」）
    改線 中灰線→紅線 起站 迄站         （改歸類；箭頭也可寫 ->）
    改線 紅線 舊起 舊迄 => 新起 新迄   （走向改變：舊區間停駛，新區間通車）"""
    stages, errs = [], []
    for n, raw in enumerate(open(path, encoding='utf-8').read().splitlines(), 1):
        ln = raw.strip()
        if not ln or ln.startswith('#'):
            continue
        m = re.match(r'^==\s*(\S+)\s*(.*)$', ln)
        if m:
            rest, _, tm = m.group(2).partition('@')
            title, _, en = rest.partition('|')
            stages.append(dict(n=m.group(1), title=title.strip() or None, title_en=en.strip() or None, time=tm.strip() or None, desc=None, desc_en=None, segs=[]))
            continue
        if not stages:
            errs.append(f'第 {n} 行：第一個路段之前要先有「== 階段」行'); continue
        m = re.match(r'^[（(](.*)[）)]$', ln)
        if m:                                     # 整行括號 = 這一期的背景說明，「|」後面是英文
            zh, _, en = m.group(1).partition('|')
            stages[-1]['desc'] = re.sub(r'^\s*說明背景\s*[:：]\s*', '', zh).strip() or None
            stages[-1]['desc_en'] = en.strip() or None
            continue
        ln = ln.split('#')[0]                     # 行尾 # 是註解
        ln, _, tm = ln.partition('@')             # 行尾 @ 是時間文字（選填）
        ln = re.sub(r'[（(][^（()）]*[）)]\s*$', '', ln.strip()).strip()   # 行尾括號也是註解
        ln = re.sub(r'\s*(→|=>)\s*', r' \1 ', ln.replace('->', '→'))
        parts = ln.replace('—', ' ').replace('–', ' ').replace('－', ' ').replace('-', ' ').split()
        seg = None
        if parts and parts[0] in REMOVE_WORDS:
            body, via = _take_via(parts[1:])
            sp = _span(body[1:]) if body else None
            if sp:
                seg = dict(type='remove', line=body[0], **{'from': sp[0], 'to': sp[1], 'via': via})
        elif parts and parts[0] == '改線':
            body = parts[1:]
            if '=>' in body:                      # 走向改變：舊區間 => 新區間
                i = body.index('=>')
                left, via = _take_via(body[:i]); right, via2 = _take_via(body[i + 1:])
                s1, s2 = (_span(left[1:]) if left else None), _span(right)
                if s1 and s2 and s1[0] != '全線' and s2[0] != '全線':
                    seg = dict(type='reroute', line=left[0], **{'from': s1[0], 'to': s1[1], 'via': via, 'from2': s2[0], 'to2': s2[1], 'via2': via2})
            elif len(body) >= 4 and body[1] == '→':   # 改歸類：舊線→新線 起 訖
                rest, via = _take_via(body[3:]); sp = _span(rest)
                if sp and sp[0] != '全線':
                    seg = dict(type='reclass', line=body[0], line2=body[2], **{'from': sp[0], 'to': sp[1], 'via': via})
        else:
            body, via = _take_via(parts)
            sp = _span(body[1:]) if body else None
            if sp:
                seg = dict(line=body[0], **{'from': sp[0], 'to': sp[1], 'via': via})
        if not seg:
            errs.append(f'第 {n} 行看不懂：{raw!r}（格式：線名 起站 迄站；刪線、改線的寫法見 CLAUDE.md）'); continue
        if tm.strip():
            seg['time'] = tm.strip()
        stages[-1]['segs'].append(seg)
    return stages, errs


def resolve_history(data, stages):
    """把每個路段解析成站序，回傳 (history, 報告)。
    兩輪：先解析改歸類／走向改變的「新區間」（它們一定在現有路網的線形上），並把舊線上現在已不存在的區間記成補充邊；
    再解析其餘（增線、刪線、舊區間），這樣「後來被改線或刪掉的區間」當時的增線才對得上。
    刪線／舊區間不在現有路網時，用站到站直線近似並列為提示（不擋）。事件的 type 缺省 = add。"""
    rep, lines = [], data['lines']
    names = set(data.get('stations', {}))
    aug = defaultdict(dict)
    done = {}                                         # (期index, 路段index) → 解析後的路段

    def lab(st, row):
        return f'第 {st["n"]} 期 {row["line"]} {row["from"]} {row.get("to") or ""}'.rstrip()

    def add_aug(lid, chains, src):
        for ch in chains:
            for a, b in zip(ch, ch[1:]):
                aug[lid].setdefault(_ekey(a, b), src)

    for si, st in enumerate(stages):                  # 第一輪：新區間
        for gi, row in enumerate(st['segs']):
            ty = row.get('type', 'add')
            if ty not in ('reclass', 'reroute'):
                continue
            old = find_line(lines, row['line'])
            if not old:
                rep.append(f'錯誤：{lab(st, row)}：找不到路線「{row["line"]}」'); continue
            if ty == 'reclass':
                new = find_line(lines, row['line2'])
                if not new:
                    rep.append(f'錯誤：{lab(st, row)}：找不到路線「{row["line2"]}」'); continue
                chains, e, _ = resolve_seg(lines, dict(line=new['id'], **{'from': row['from'], 'to': row['to'], 'via': row.get('via')}))
                if e:
                    rep.append(f'錯誤：{lab(st, row)}（改歸 {new["label"]}）：{e}'); continue
                add_aug(old['id'], chains, new['id'])
                done[(si, gi)] = {**row, 'line': old['id'], 'line2': new['id'], 'chains': chains}
            else:
                chains2, e, _ = resolve_seg(lines, dict(line=old['id'], **{'from': row['from2'], 'to': row['to2'], 'via': row.get('via2')}))
                if e:
                    rep.append(f'錯誤：{lab(st, row)} => {row["from2"]} {row["to2"]}：{e}'); continue
                done[(si, gi)] = {**row, 'line': old['id'], 'chains2': chains2}
    # 第二輪：刪線、走向改變的舊區間（先做，它們留下的補充邊增線要用）；第三輪：增線
    for adds, si, st, gi, row in [(a, si, st, gi, row) for a in (False, True) for si, st in enumerate(stages) for gi, row in enumerate(st['segs'])]:
        if True:
            ty = row.get('type', 'add')
            if (ty == 'add') != adds or ty == 'reclass' or (ty == 'reroute' and (si, gi) not in done):
                continue
            l = find_line(lines, row['line'])
            chains, e, note = resolve_seg(lines, row, aug)
            if e and ty in ('remove', 'reroute') and l and row['from'] != '全線':
                pts = [row['from']] + ([row['via']] if row.get('via') else []) + [row['to']]
                if all(s in names for s in pts):      # 不在現有路網：站到站直線近似
                    chains, note, e = [pts], dict(approx=True), None
                    rep.append(f'提示：{lab(st, row)} 不在現有路網線形裡，動畫用站到站直線近似')
            if e:
                rep.append(f'錯誤：{lab(st, row)}：{e}'); continue
            if ty == 'add' and note.get('approx'):
                rep.append(f'提示：{lab(st, row)} 有區間只能用直線近似（線形對不上）')
            if ty in ('remove', 'reroute'):
                add_aug(l['id'], chains, note.get('geo'))
            done[(si, gi)] = {**done.get((si, gi), {}), **row, 'line': l['id'], 'chains': chains, **note}
    out = []
    for si, st in enumerate(stages):
        segs = [done[(si, gi)] for gi in range(len(st['segs'])) if (si, gi) in done]
        out.append(dict(n=st['n'], title=st.get('title'), title_en=st.get('title_en'), time=st.get('time'), desc=st.get('desc'), desc_en=st.get('desc_en'), segs=segs))
    return dict(stages=out), rep


def augment_of(data):
    """從已解析的 history 重建補充邊（check 用）。"""
    aug = defaultdict(dict)
    for st in data.get('history', {}).get('stages', []):
        for sg in st['segs']:
            ty = sg.get('type', 'add')
            src = sg['line2'] if ty == 'reclass' else sg.get('geo') if ty in ('remove', 'reroute') else None
            if src or ty in ('remove', 'reroute'):
                for ch in sg['chains']:
                    for a, b in zip(ch, ch[1:]):
                        aug[sg['line']].setdefault(_ekey(a, b), src)
    return aug


def history_simulate(data):
    """依期數逐一套用事件，回傳 dict(miss=最終沒通車的區間, dup=重複通車, extra=最終狀態有、現有路網沒有的區間, warn=改線／刪線問題)。
    狀態 = 目前通車的 (路線, 區間) 集合；停駛的區間不算通車。"""
    allE = set()
    for l in data['lines']:
        g = line_graph(l)
        for a in g:
            for b in g[a]:
                allE.add((l['id'], *sorted((a, b))))
    L = {l['id']: l for l in data['lines']}
    act, dup, warn = set(), [], []
    edges = lambda lid, chains: [(lid, *sorted((a, b))) for ch in chains for a, b in zip(ch, ch[1:])]
    for st in data.get('history', {}).get('stages', []):
        for sg in st['segs']:
            ty, lid = sg.get('type', 'add'), sg['line']
            tag = f'第 {st["n"]} 期 {L[lid]["label"] if lid in L else lid}'

            def retire(es, what):
                miss = [e for e in es if e not in act]
                if miss:
                    warn.append(f'{tag} {what}：{"、".join(f"{e[1]}–{e[2]}" for e in miss[:3])}{" 等" if len(miss) > 3 else ""} 當時沒有通車')
                for e in es:
                    act.discard(e)

            def start(es):
                for e in es:
                    (dup.append((st['n'], e)) if e in act else act.add(e))
            if ty == 'add':
                start(edges(lid, sg['chains']))
            elif ty == 'remove':
                retire(edges(lid, sg['chains']), '刪線')
            elif ty == 'reclass':
                new = sg['line2']
                if new == lid:
                    warn.append(f'{tag} 改線：新舊線相同')
                elif L.get(new, {}).get('system') != L.get(lid, {}).get('system'):
                    warn.append(f'{tag} 改歸 {L[new]["label"]}：兩線屬於不同系統（{L[lid].get("system")}→{L[new].get("system")}），請確認')
                retire(edges(lid, sg['chains']), f'改歸 {L[new]["label"] if new in L else new}')
                start(edges(new, sg['chains']))
            elif ty == 'reroute':
                retire(edges(lid, sg['chains']), '改線（舊區間）')
                start(edges(lid, sg['chains2']))
    return dict(miss=sorted(allE - act), dup=dup, extra=sorted(act - allE), warn=warn)


def history_coverage(data):
    """回傳 (未涵蓋的區間, 重複通車的區間)。"""
    r = history_simulate(data)
    return r['miss'], r['dup']


# ---------------------------------------------------------------- 站距（遊戲內實測）
FLAG_ZH = dict(killed_mob='用指令移除擋路生物', cleared_cart='清掉前方空礦車', animal='有動物擋路', stuck='中途卡住', manual_depart='手動發車', jump='有瞬移', reverse='曾往回走')
SKIP_FLAGS = {'jump': '有瞬移', 'reverse': '車曾往回走'}     # 距離會多算，預設不併入


def mclines(data):
    keep = ('id', 'label', 'code', 'system', 'loop', 'stations', 'branches')
    return dict(updated=data.get('updated'), note='由 update_network.py mclines 產生，給 minescript/ride_record.py 用',
                lines=[{k: l.get(k) for k in keep} for l in data['lines']])


def line_edges(l):
    return {_ekey(a, b) for a, nb in line_graph(l).items() for b in nb}


def dist_coverage(data):
    """回傳 {路線id: (已量區間數, 區間總數)}。"""
    out = {}
    for l in data['lines']:
        es = line_edges(l)
        have = sum(1 for a, b in es if f'{a}|{b}|{l["id"]}' in data['dist'] or f'{b}|{a}|{l["id"]}' in data['dist'])
        out[l['id']] = (have, len(es))
    return out


def read_dist_file(path):
    """回傳 (區間清單, 停車座標清單, 附註)。區間 = dict(from, to, line, dist, flags)。"""
    if path.lower().endswith('.csv'):
        import csv
        rows = list(csv.reader(open(path, encoding='utf-8-sig')))
        legs = []
        for r in rows:
            r = [c.strip() for c in r]
            if len(r) < 4 or not r[0] or r[0].startswith('#'):
                continue
            try:
                d = float(r[3])
            except ValueError:
                continue                       # 標題列
            legs.append(dict(**{'from': r[0], 'to': r[1]}, line=r[2], dist=d, flags=r[5].split() if len(r) > 5 and r[5] else []))
        return legs, [], []
    log = json.load(open(path, encoding='utf-8'))
    note = [] if log.get('complete') else [f'{path}：這趟沒有跑完（量到 {len(log.get("legs", []))} 個區間），只併入量好的部分']
    stops = [(st, log['line'], xyz) for st, xyz in log.get('stops', {}).items()]
    return log.get('legs', []), stops, note


def merge_dist(data, paths, include_flagged=False):
    rep = []
    L = data['lines']
    data.setdefault('dist', {})
    coords = data.setdefault('coords', {})
    added = changed = same = 0
    for path in paths:
        if not os.path.exists(path):
            rep.append(f'錯誤：找不到檔案 {path}'); continue
        legs, stops, note = read_dist_file(path)
        rep += note
        for g in legs:
            l = find_line(L, str(g['line']))
            tag = f'{path}：{g["from"]}→{g["to"]}（{g["line"]}）'
            if not l:
                rep.append(f'錯誤：{tag} 找不到路線'); continue
            if _ekey(g['from'], g['to']) not in line_edges(l):
                rep.append(f'錯誤：{tag} 不是{l["label"]}上相鄰的兩站，略過'); continue
            fl = g.get('flags') or []
            bad = [SKIP_FLAGS[x] for x in fl if x in SKIP_FLAGS]
            if bad and not include_flagged:
                rep.append(f'略過：{tag} 量的時候{"、".join(bad)}，距離不可靠，建議重量（確定要用請加 --include-flagged）'); continue
            if fl:
                rep.append(f'提示：{tag} {g["dist"]} 格，{"、".join(FLAG_ZH.get(x, x) for x in fl)}（距離照軌道算，仍併入）')
            a, b, d = g['from'], g['to'], round(float(g['dist']), 1)
            k1, k2 = f'{a}|{b}|{l["id"]}', f'{b}|{a}|{l["id"]}'
            key = k2 if k2 in data['dist'] and k1 not in data['dist'] else k1
            old = data['dist'].get(key)
            if old is None:
                added += 1
            elif abs(old - d) < 0.05:
                same += 1
            else:
                changed += 1
                if abs(old - d) > max(3, 0.03 * old):
                    rep.append(f'提示：{l["label"]} {a}–{b} 原本 {old} 格，新量到 {d} 格（差 {abs(old - d) / old:.0%}），已改用新值')
            data['dist'][key] = d
        for st_, lid, xyz in stops:
            if lid in {l['id'] for l in L} and st_ in all_stations(next(l for l in L if l['id'] == lid)):
                coords.setdefault(st_, {})[lid] = [int(v) for v in xyz]
    rep.insert(0, f'新增 {added}、更新 {changed}、相同 {same} 個區間距離；停車座標 {sum(len(v) for v in coords.values())} 筆')
    cov = dist_coverage(data)
    done = [l['label'] for l in L if cov[l['id']][0] == cov[l['id']][1]]
    part = [f'{l["label"]} {cov[l["id"]][0]}/{cov[l["id"]][1]}' for l in L if 0 < cov[l['id']][0] < cov[l['id']][1]]
    have, tot = sum(v[0] for v in cov.values()), sum(v[1] for v in cov.values())
    rep.append(f'目前 {have}/{tot} 個區間有距離。全部量完的路線：{"、".join(done) or "無"}')
    if part:
        rep.append(f'量了一部分：{"、".join(part)}')
    if have < tot:
        rep.append('全部區間（含高鐵、運河）都有距離後，網站的轉乘查詢才會改用時間計算')
    return data, rep


# ---------------------------------------------------------------- check
def check(data):
    err, todo = [], []
    codes = Counter(l.get('code') for l in data['lines'])
    names = set()
    for l in data['lines']:
        names |= all_stations(l)
        tag = f'{l["id"]} {l.get("label")}'
        if not l.get('code'):
            todo.append(f'{tag}：缺單字代號 code')
        elif codes[l['code']] > 1:
            err.append(f'{tag}：代號 {l["code"]} 重複')
        if not l.get('label_en'):
            todo.append(f'{tag}：缺英文線名 label_en')
        if l.get('system') not in ('metro', 'hsr', 'canal'):
            err.append(f'{tag}：system 必須是 metro / hsr / canal')
        if not re.fullmatch(r'#[0-9a-f]{6}', l.get('color', '')):
            err.append(f'{tag}：色碼格式錯誤')
        for b in l['branches']:
            if b[0] not in l['stations'] and b[-1] not in l['stations']:
                err.append(f'{tag}：支線 {b} 的頭尾都不在主線上')
        v = l.get('view') or ''
        if v not in ('', 'rev', 'rot') and not (v.startswith('start:') and v[6:] in l['stations']):
            err.append(f'{tag}：view 值 {v!r} 無效')
    for s in sorted(names):
        if s not in data['stations']:
            todo.append(f'站 {s}：缺英文名')
        if s not in data['map']['st']:
            todo.append(f'站 {s}：不在路網圖上（需要新的 AARC SVG）')
    for a, b in data.get('walks', []):
        if a not in names or b not in names:
            err.append(f'站外轉乘 {a}↔{b}：站名不存在')
    ids = {l['id'] for l in data['lines']}
    for i, _ in data['map']['lines']:
        if i not in ids:
            err.append(f'路網圖線形對到不存在的路線 {i}')
    missing_map = [l['id'] for l in data['lines'] if l['id'] not in {i for i, _ in data['map']['lines']}]
    if missing_map:
        todo.append(f'路網圖缺這些路線的線形：{missing_map}')
    if data.get('history', {}).get('stages'):
        L = {l['id']: l for l in data['lines']}
        aug = augment_of(data)
        for st in data['history']['stages']:
            for sg in st['segs']:
                ty = sg.get('type', 'add')
                l = L.get(sg['line'])
                if not l:
                    err.append(f'通車順序第 {st["n"]} 期：路線 {sg["line"]} 已不存在'); continue
                if ty == 'reclass' and sg['line2'] not in L:
                    err.append(f'通車順序第 {st["n"]} 期：改歸的路線 {sg["line2"]} 已不存在'); continue
                if ty == 'reclass':                        # 新區間在新線上；其餘可用補充邊（後來被改線／刪掉的區間）
                    jobs = [(L[sg['line2']], sg['chains'], False)]
                elif ty == 'reroute':
                    jobs = [(l, sg['chains'], True), (l, sg['chains2'], False)]
                else:
                    jobs = [(l, sg['chains'], True)]
                for jl, chains, use_aug in jobs:
                    g = line_graph(jl)
                    for (a, b) in (aug.get(jl['id'], {}) if use_aug else {}):
                        g[a].append(b); g[b].append(a)
                    for ch in chains:
                        if any(b not in g.get(a, []) for a, b in zip(ch, ch[1:])):
                            err.append(f'通車順序第 {st["n"]} 期：{jl["label"]} {ch[0]}→{ch[-1]} 的站序跟目前路線對不上，請重跑 history')
        sim = history_simulate(data)
        miss, dup = sim['miss'], sim['dup']
        for w in sim['warn']:
            todo.append(f'通車順序{w}')
        if sim['extra']:
            by = defaultdict(list)
            for lid, a, b in sim['extra']:
                by[lid].append(f'{a}–{b}')
            for lid, es in by.items():
                todo.append(f'通車順序最終狀態仍有現有路網沒有的區間（{L[lid]["label"]}）：{"、".join(es)}（缺刪線或改線？）')
        if miss:
            by = defaultdict(list)
            for lid, a, b in miss:
                by[lid].append(f'{a}–{b}')
            for lid, es in by.items():
                todo.append(f'通車順序沒有涵蓋 {L[lid]["label"]}：{"、".join(es)}')
        dg = defaultdict(list)
        for n, (lid, a, b) in dup:
            dg[(n, lid)].append(f'{a}–{b}')
        for (n, lid), es in dg.items():
            todo.append(f'通車順序第 {n} 期有 {len(es)} 段之前已經通車：{L[lid]["label"]} {"、".join(es[:3])}{" 等" if len(es) > 3 else ""}')
    else:
        todo.append('還沒有通車順序（路網發展動畫）：python update_network.py history index.html 通車順序.txt')
    Lid = {l['id']: l for l in data['lines']}
    for k, v in data.get('dist', {}).items():
        p = k.split('|')
        if len(p) != 3 or p[2] not in Lid or _ekey(p[0], p[1]) not in line_edges(Lid[p[2]]):
            err.append(f'距離 {k}：不是路線上相鄰的兩站')
        elif not isinstance(v, (int, float)) or v <= 0:
            err.append(f'距離 {k}：值 {v!r} 不是正數')
    for s_, v in data.get('coords', {}).items():
        if s_ not in names:
            err.append(f'停車座標：站 {s_} 不存在')
        for lid, xyz in v.items():
            if lid not in Lid or len(xyz) != 3:
                err.append(f'停車座標 {s_}／{lid}：路線不存在或座標格式錯誤')
    auto = [s for s, v in data['stations'].items() if v.get('auto')]
    return err, todo, auto, names


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('check'); p.add_argument('html')
    p = sub.add_parser('extract'); p.add_argument('html'); p.add_argument('json')
    p = sub.add_parser('inject'); p.add_argument('json'); p.add_argument('html')
    p = sub.add_parser('history'); p.add_argument('html'); p.add_argument('order'); p.add_argument('--dry-run', action='store_true')
    p = sub.add_parser('mclines'); p.add_argument('html'); p.add_argument('json')
    p = sub.add_parser('dist'); p.add_argument('html'); p.add_argument('files', nargs='+')
    p.add_argument('--dry-run', action='store_true'); p.add_argument('--include-flagged', action='store_true')
    p = sub.add_parser('merge'); p.add_argument('html'); p.add_argument('--aarc', required=True); p.add_argument('--svg')
    p.add_argument('--date'); p.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()

    if a.cmd == 'extract':
        _, data = read_html(a.html)
        json.dump(data, open(a.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print(f'已輸出 {a.json}')
        return
    if a.cmd == 'inject':
        data = json.load(open(a.json, encoding='utf-8'))
        err, *_ = check(data)
        if err:
            print('有錯誤，未寫入：', *err, sep='\n  ')
            sys.exit(1)
        html, _ = read_html(a.html)
        write_html(a.html, html, data)
        print(f'已寫入 {a.html}')
        return
    html, data = read_html(a.html)
    if a.cmd == 'mclines':
        json.dump(mclines(data), open(a.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print(f'已輸出 {a.json}（{len(data["lines"])} 條線）')
        return
    if a.cmd == 'dist':
        data, rep = merge_dist(data, a.files, a.include_flagged)
        print('== 站距 ==', *rep, sep='\n- ')
        if any(x.startswith('錯誤') for x in rep):
            print('\n有錯誤的區間已略過，其餘照常處理。')
        err, *_ = check(data)
        if err:
            print('檢查有錯誤，未寫入：', *err, sep='\n  '); sys.exit(1)
        if not a.dry_run:
            write_html(a.html, html, data)
            print(f'\n已寫入 {a.html}')
    if a.cmd == 'history':
        stages, perr = parse_history(a.order)
        hist, rep = resolve_history(data, stages)
        rep = perr + rep
        nseg = sum(len(s['segs']) for s in hist['stages'])
        print(f'== 通車順序 ==\n{len(hist["stages"])} 期、{nseg} 個路段', *rep, sep='\n- ')
        if any(x.startswith('錯誤') or '看不懂' in x or '要先有' in x for x in rep):
            print('\n有錯誤，未寫入。'); sys.exit(1)
        data['history'] = hist
        if not a.dry_run:
            write_html(a.html, html, data)
            print(f'\n已寫入 {a.html}')
    if a.cmd == 'merge':
        svg = parse_svg(a.svg) if a.svg else None
        data, rep = merge(data, parse_aarc(a.aarc), svg, a.date)
        print('== 合併報告 ==', *(rep or ['沒有變更']), sep='\n- ')
        if not a.dry_run:
            write_html(a.html, html, data)
            print(f'\n已寫入 {a.html}')
    err, todo, auto, names = check(data)
    print(f'\n== 檢查 ==\n路線 {len(data["lines"])}、站 {len(names)}、站外轉乘 {len(data.get("walks", []))}、音譯英文站名（*）{len(auto)}')
    for x in err:
        print('錯誤：', x)
    for x in todo:
        print('待補：', x)
    if not err and not todo:
        print('全部通過')
    sys.exit(1 if err else 0)


if __name__ == '__main__':
    main()
