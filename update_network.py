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

merge 會用 AARC 匯出的路線文字更新路線與站序，並保留既有的設定
（代號、英文名、顯示方向、站外轉乘、距離）。給了 --svg（AARC 匯出的 SVG）時，
也會更新路網圖線形、車站位置與英文站名。

merge / --svg 需要：pip install svgpathtools numpy scipy
check / extract / inject 只用標準函式庫。
"""
import argparse, json, math, re, sys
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
                    segs=[{k: g.get(k) for k in ('line', 'from', 'to', 'via', 'more')} for g in s['segs']]) for s in data['history']['stages']]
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


def resolve_seg(lines, row):
    """row = dict(line, from, to, via)。回傳 (chains, 錯誤訊息)。chains 是站序清單的清單。"""
    l = find_line(lines, row['line'])
    if not l:
        return None, f'找不到路線「{row["line"]}」'
    if row['from'] == '全線':
        seq = l['stations'] + ([l['stations'][0]] if l['loop'] else [])
        return [seq] + [list(b) for b in l['branches']], None
    g = line_graph(l)
    pts = [row['from']] + ([row['via']] if row.get('via') else []) + [row['to']]
    for s in pts + (row.get('more') or []):
        if s not in g:
            return None, f'{l["label"]} 沒有「{s}」這站'
    chain = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        p = line_path(g, a, b)
        if not p:
            return None, f'{l["label"]} 上 {a} 到 {b} 不相連'
        chain += p[1:]
    chains = [chain]
    for s in (row.get('more') or []):                 # 第三站以後：從已涵蓋的站分岔過去（例如支線）
        if any(s in c for c in chains):
            continue
        best = min((line_path(g, a, s) for c in chains for a in c), key=lambda p: len(p) if p else 1e9)
        if not best:
            return None, f'{l["label"]} 上到 {s} 不相連'
        chains.append(best)
    return chains, None


def parse_history(path):
    """格式：
    == 1 標題 | English title      （階段；標題可省）
    紅線 獨居山 南薩伊             （路段：線名或代號、起站、迄站；也可寫 獨居山-南薩伊）
    橘線 全線
    環狀線 怡屋 中途島 經 獨居山   （環線或支線指定經過的站）
    # 開頭是註解"""
    stages, errs = [], []
    for n, raw in enumerate(open(path, encoding='utf-8').read().splitlines(), 1):
        ln = raw.strip()
        if not ln or ln.startswith('#'):
            continue
        m = re.match(r'^==\s*(\S+)\s*(.*)$', ln)
        if m:
            title, _, en = m.group(2).partition('|')
            stages.append(dict(n=m.group(1), title=title.strip() or None, title_en=en.strip() or None, desc=None, segs=[]))
            continue
        if not stages:
            errs.append(f'第 {n} 行：第一個路段之前要先有「== 階段」行'); continue
        m = re.match(r'^[（(](.*)[）)]$', ln)
        if m:                                     # 整行括號 = 這一期的背景說明
            t = re.sub(r'^\s*說明背景\s*[:：]\s*', '', m.group(1)).strip()
            stages[-1]['desc'] = ((stages[-1]['desc'] + '\n') if stages[-1]['desc'] else '') + t
            continue
        ln = re.sub(r'[（(][^（()）]*[）)]\s*$', '', ln).strip()   # 行尾括號是註解
        parts = ln.replace('—', ' ').replace('－', ' ').replace('-', ' ').split()
        via = None
        if '經' in parts:
            i = parts.index('經'); via = parts[i + 1] if i + 1 < len(parts) else None; parts = parts[:i]
        if len(parts) == 2 and parts[1] == '全線':
            stages[-1]['segs'].append(dict(line=parts[0], **{'from': '全線', 'to': None, 'via': None}))
        elif len(parts) >= 3:
            stages[-1]['segs'].append(dict(line=parts[0], **{'from': parts[1], 'to': parts[2], 'via': via}, more=parts[3:]))
        else:
            errs.append(f'第 {n} 行看不懂：{raw!r}（格式：線名 起站 迄站）')
    return stages, errs


def resolve_history(data, stages):
    """把每個路段解析成站序，回傳 (history, 報告)。"""
    rep, out = [], []
    for st in stages:
        segs = []
        for row in st['segs']:
            chains, e = resolve_seg(data['lines'], row)
            if e:
                rep.append(f'錯誤：第 {st["n"]} 期 {row["line"]} {row["from"]} {row.get("to") or ""}：{e}'); continue
            l = find_line(data['lines'], row['line'])
            segs.append({**row, 'line': l['id'], 'chains': chains})
        out.append(dict(n=st['n'], title=st.get('title'), title_en=st.get('title_en'), desc=st.get('desc'), desc_en=st.get('desc_en'), segs=segs))
    return dict(stages=out), rep


def history_coverage(data):
    """回傳 (未涵蓋的區間, 重複通車的區間)。"""
    allE = set()
    for l in data['lines']:
        g = line_graph(l)
        for a in g:
            for b in g[a]:
                allE.add((l['id'], *sorted((a, b))))
    seen, dup = set(), []
    for st in data.get('history', {}).get('stages', []):
        for sg in st['segs']:
            for ch in sg['chains']:
                for a, b in zip(ch, ch[1:]):
                    e = (sg['line'], *sorted((a, b)))
                    (dup.append((st['n'], e)) if e in seen else seen.add(e))
    return sorted(allE - seen), dup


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
        for st in data['history']['stages']:
            for sg in st['segs']:
                l = L.get(sg['line'])
                if not l:
                    err.append(f'通車順序第 {st["n"]} 期：路線 {sg["line"]} 已不存在'); continue
                g = line_graph(l)
                for ch in sg['chains']:
                    if any(b not in g.get(a, []) for a, b in zip(ch, ch[1:])):
                        err.append(f'通車順序第 {st["n"]} 期：{l["label"]} {ch[0]}→{ch[-1]} 的站序跟目前路線對不上，請重跑 history')
        miss, dup = history_coverage(data)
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
    auto = [s for s, v in data['stations'].items() if v.get('auto')]
    return err, todo, auto, names


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('check'); p.add_argument('html')
    p = sub.add_parser('extract'); p.add_argument('html'); p.add_argument('json')
    p = sub.add_parser('inject'); p.add_argument('json'); p.add_argument('html')
    p = sub.add_parser('history'); p.add_argument('html'); p.add_argument('order'); p.add_argument('--dry-run', action='store_true')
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
