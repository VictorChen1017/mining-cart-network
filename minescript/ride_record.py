"""礦車站距記錄腳本（Minescript）

在遊戲裡坐上礦車、停在起站，然後在聊天框輸入：
    \\ride_record 黃 穆勒 海角鎮
腳本會一路記錄礦車走過的軌道長度（每 0.05 秒累加一次，不是兩站直線距離），
每到一站就記下站距和停車座標，結果存在這個資料夾的 ride_logs/。

用法（站名也可以用站序數字，1 是第一站）：
    \\ride_record <路線> <起站> <終站> [經某站] [--night-ok] [--no-hit] [--kill-mobs]
    \\ride_record <路線>                     只列出這條線的站
路線可以寫單字代號（黃）、線名（黃線）或內部編號（L04）。
環線要指定方向：第四個參數寫起站的下一站，或要經過的站。
    \\ride_record 綠 新都敏 新都敏 豐都       綠線繞一整圈，往豐都方向
停止：\\killjob -1（已記好的區間會保留）

說明文件：同資料夾的「使用說明.md」。
"""
import csv, datetime, json, math, os, re, sys, time
from collections import deque

HERE = os.path.dirname(os.path.abspath(__file__))
LINES_FILE = os.path.join(HERE, 'mc_lines.json')
OUT_DIR = os.path.join(HERE, 'ride_logs')

CFG = dict(
    poll=0.05,          # 取樣間隔（秒）
    stop_window=0.6,    # 判斷停車的觀察時間（秒）
    stop_eps=0.12,      # 觀察時間內移動少於這個距離（格）就算停車
    move_eps=0.6,       # 離開停車點超過這個距離（格）就算發車
    min_leg=6.0,        # 離上一站少於這個距離的停車不算新的一站
    auto_wait=6.0,      # 到站後等這麼久沒發車，就去按按鈕
    button_tries=2,     # 最多按幾次按鈕
    button_hold=3.0,    # 按完按鈕後按住 W 最多幾秒（訊號很短，要馬上推）
    hold_after=0.6,     # 車動了之後再多按住 W 幾秒，讓車衝出去
    feature_r=4,        # 找感應鐵軌／按鈕的範圍（格）
    jump=40.0,          # 一次取樣移動超過這個距離視為瞬移（標記可疑）
    mob_r=3.5,          # 停車時，這個範圍內的動物算擋路
    stall_tries=3,      # 擋路時最多處理幾輪
    remind=45.0,        # 暫停時多久提醒一次
    cart_ahead=16.0,    # 前方這個距離內的空礦車會被清掉（格）
    cart_side=2.0,      # 空礦車離行進路線的橫向距離在這以內才算擋路（格）
    cart_scan=0.3,      # 行車中多久找一次前方的空礦車（秒）
)
# --kill-mobs 也不會動的生物：村民、商人、傀儡、悅靈，和一般當寵物養的
PROTECTED = re.compile(r'(villager|wandering_trader|golem|allay|wolf|cat|parrot|fox|axolotl|horse|donkey|mule|llama|camel|sniffer|player)', re.I)
PLAIN_CART = re.compile(r'(^|[.:])minecart$', re.I)   # 只清一般礦車，不動運輸礦車、漏斗礦車等
EXPRESS = {'L03', 'L04'}   # 開南線、黃線：晚上跑快車，要白天量
PUSHABLE = re.compile(r'(cow|sheep|pig|chicken|goat|rabbit|mooshroom|horse|donkey|mule|llama|camel|turtle|frog|armadillo)', re.I)
IGNORE_ENT = re.compile(r'(minecart|player|item|experience|arrow|trident|painting|frame|armor_stand|marker|display|interaction|boat|raft|firework|snowball|egg|pearl|potion|lightning|bobber|leash)', re.I)


# ------------------------------------------------------------------ 路線
def load_lines(path=LINES_FILE):
    return json.load(open(path, encoding='utf-8'))['lines']


def find_line(lines, key):
    k = key.strip().lower()
    for l in lines:
        for c in (l['id'], l.get('code'), l.get('label')):
            if c and (c.lower() == k or re.sub('線$', '', c.lower()) == re.sub('線$', '', k)):
                return l
    return None


def all_stations(l):
    seen = list(l['stations'])
    for b in l['branches']:
        seen += [s for s in b if s not in seen]
    return seen


def station_arg(l, s):
    """站名，或站序數字（1 起算，依 all_stations 的順序）。"""
    names = all_stations(l)
    if s.isdigit() and s not in names:
        i = int(s) - 1
        if 0 <= i < len(names):
            return names[i]
        raise ValueError(f'{l["label"]}只有 {len(names)} 站，沒有第 {s} 站')
    if s not in names:
        raise ValueError(f'{l["label"]}沒有「{s}」這一站')
    return s


def route_for(l, start, end, via=None):
    """回傳要搭的站序。環線用方向（via）選邊；支線線路照路線圖走唯一路徑。"""
    if l['loop'] and not l['branches']:
        cyc, n = l['stations'], len(l['stations'])
        i, j = cyc.index(start), cyc.index(end)
        def walk(step):
            out, k = [start], i
            while True:
                k = (k + step) % n
                out.append(cyc[k])
                if k == j:
                    return out
        fw, bw = walk(1), walk(-1)
        if via:
            if start == end:
                c = [p for p in (fw, bw) if p[1] == via]
            else:
                c = [p for p in (fw, bw) if via in p[1:-1]]
            if len(c) != 1:
                raise ValueError(f'看不出「經 {via}」是哪個方向')
            return c[0]
        if start == end:
            raise ValueError('環線繞一圈要指定方向：第四個參數寫起站的下一站')
        return fw if len(fw) <= len(bw) else bw
    g = {}
    for seq in [l['stations'] + ([l['stations'][0]] if l['loop'] else [])] + l['branches']:
        for a, b in zip(seq, seq[1:]):
            g.setdefault(a, []).append(b); g.setdefault(b, []).append(a)
    def bfs(a, b):
        prev, q = {a: None}, deque([a])
        while q:
            x = q.popleft()
            if x == b:
                out = []
                while x is not None:
                    out.append(x); x = prev[x]
                return out[::-1]
            for y in g.get(x, []):
                if y not in prev:
                    prev[y] = x; q.append(y)
        return None
    if via:
        p1, p2 = bfs(start, via), bfs(via, end)
        path = p1 + p2[1:] if p1 and p2 else None
    else:
        path = bfs(start, end)
    if not path or len(path) < 2:
        raise ValueError(f'{start} 到 {end} 在{l["label"]}上找不到路')
    return path


# ------------------------------------------------------------------ 小工具
def dist3(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def blk(p):
    return [math.floor(p[0]), math.floor(p[1]), math.floor(p[2])]


def aim_points(q, t):
    """按鈕的瞄準點。方塊字串有狀態（face、facing）時先瞄按鈕實際的位置，再試其他幾個點。"""
    x, y, z = q
    st = {}
    if '[' in t:
        for kv in t.split('[', 1)[1].rstrip(']').split(','):
            if '=' in kv:
                k, v = kv.split('=', 1); st[k.strip()] = v.strip()
    face, facing = st.get('face'), st.get('facing')
    pts = []
    if face == 'floor':
        pts.append((x + .5, y + .06, z + .5))
    elif face == 'ceiling':
        pts.append((x + .5, y + .94, z + .5))
    elif face == 'wall' and facing in ('north', 'south', 'east', 'west'):
        pts.append({'north': (x + .5, y + .5, z + .94), 'south': (x + .5, y + .5, z + .06),
                    'east': (x + .06, y + .5, z + .5), 'west': (x + .94, y + .5, z + .5)}[facing])
    for a in [(x + .5, y + .06, z + .5), (x + .5, y + .5, z + .5), (x + .5, y + .94, z + .5),
              (x + .5, y + .5, z + .94), (x + .5, y + .5, z + .06), (x + .06, y + .5, z + .5), (x + .94, y + .5, z + .5)]:
        if a not in pts:
            pts.append(a)
    return pts


def _vec(v):
    return tuple(float(x) for x in v)


def _clean(v):
    """把遊戲傳回的字串修成可以存成 UTF-8 的樣子。
    Windows 上中文（例如世界名）有時會變成拆開的代理字元，直接寫檔會 UnicodeEncodeError。"""
    s = v if isinstance(v, str) else str(v)
    try:
        s.encode('utf-8'); return s
    except UnicodeEncodeError:
        pass
    try:   # 成對的代理字元：接回原本的字
        return s.encode('utf-16', 'surrogatepass').decode('utf-16')
    except UnicodeError:
        pass
    try:   # surrogateescape 留下的位元組：當 UTF-8 解回來
        return s.encode('utf-8', 'surrogateescape').decode('utf-8')
    except UnicodeError:
        pass
    return s.encode('utf-8', 'replace').decode('utf-8')


def _deep_clean(o):
    if isinstance(o, dict):
        return {_clean(k): _deep_clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [_deep_clean(v) for v in o]
    if o is None or isinstance(o, (bool, int, float)):
        return o
    return _clean(o)


def _get(o, k):
    if o is None:
        return None
    return o.get(k) if isinstance(o, dict) else getattr(o, k, None)


# ------------------------------------------------------------------ 遊戲介面（Minescript）
class MinescriptGame:
    """把 Minescript 的函式包成記錄器要用的幾個動作。測試時換成模擬版。"""
    def __init__(self):
        import minescript as m
        self.m = m
        self.cart = None
        self.me = None

    def now(self): return time.monotonic()
    def sleep(self, s): time.sleep(s)
    def echo(self, msg): self.m.echo(_clean(msg))
    def log(self, msg):
        try: self.m.log(_clean(msg))
        except Exception: pass

    def find_cart(self):
        """回傳玩家坐著的礦車 uuid；沒坐車回傳 None。"""
        self.me = uid = str(_get(self.m.player(), 'uuid'))
        for e in self.m.entities(type='.*minecart.*', max_distance=4, sort='nearest'):
            ps = [str(x) for x in (_get(e, 'passengers') or [])]
            if uid and uid in ps:
                self.cart = str(_get(e, 'uuid')); return self.cart
        return None

    def cart_state(self):
        """(礦車位置, 玩家是否還坐在上面)。礦車不見回傳 (None, False)。"""
        es = self.m.entities(uuid=re.escape(self.cart), type='.*minecart.*')
        if not es:
            return None, False
        e = es[0]
        return _vec(_get(e, 'position')), self.me in [str(x) for x in (_get(e, 'passengers') or [])]

    def mobs(self, r):
        """附近的生物。kept＝有取名或有主人（讀不到 NBT 時是 None，當作不確定）。"""
        try:
            es, has_nbt = self.m.entities(max_distance=r, sort='nearest', nbt=True), True
        except Exception:
            es, has_nbt = self.m.entities(max_distance=r, sort='nearest'), False
        out = []
        for e in es:
            t = str(_get(e, 'type') or '')
            if IGNORE_ENT.search(t):
                continue
            nbt = _get(e, 'nbt') if has_nbt else None
            kept = None if nbt is None else ('CustomName' in str(nbt) or 'Owner' in str(nbt))
            out.append(dict(type=t, pos=_vec(_get(e, 'position')), uuid=str(_get(e, 'uuid')), kept=kept))
        return out

    def empty_carts(self, r):
        """附近沒人坐的一般礦車（不含自己坐的那台）。"""
        out = []
        for e in self.m.entities(type='.*minecart.*', max_distance=r):
            u = str(_get(e, 'uuid'))
            if u == self.cart or not PLAIN_CART.search(str(_get(e, 'type') or '')):
                continue
            if _get(e, 'passengers'):
                continue
            out.append(dict(uuid=u, pos=_vec(_get(e, 'position'))))
        return out

    def kill(self, uuid):
        """用指令移除指定的那一台礦車（用 uuid，不會動到別的東西）。世界沒開指令時會失敗，改用打的。"""
        try:
            self.m.execute(f'kill {uuid}')
        except Exception:
            pass

    def look_at(self, x, y, z): self.m.player_look_at(x, y, z)

    def targeted_block(self):
        t = self.m.player_get_targeted_block(6)
        if t is None:
            return None
        if isinstance(t, (list, tuple)) and not hasattr(t, 'position'):
            return [int(v) for v in t[0]], str(t[3])
        return [int(v) for v in _get(t, 'position')], str(_get(t, 'type'))

    def targeted_entity(self):
        e = self.m.player_get_targeted_entity(6)
        return str(_get(e, 'uuid')) if e else None

    def click(self, use=True):
        f = self.m.player_press_use if use else self.m.player_press_attack
        f(True); time.sleep(0.12); f(False)

    def hold_forward(self, on):
        self.m.player_press_forward(bool(on))

    def main_hand_empty(self):
        h = self.m.player_hand_items()
        mh = _get(h, 'main_hand') if not isinstance(h, list) else (h[0] if h else None)
        it = _get(mh, 'item')
        return not it or 'air' in str(it)

    def day_ticks(self):
        v = _get(self.m.world_info(), 'day_ticks')
        return int(v) if v is not None else None

    def world_name(self):
        try:
            v = _get(self.m.world_info(), 'name')
            return _clean(v) if v is not None else None
        except Exception:
            return None

    def blocks(self, pts):
        return [str(t) if t is not None else '' for t in self.m.getblocklist([list(p) for p in pts])]


# ------------------------------------------------------------------ 記錄器（純邏輯）
class Recorder:
    def __init__(self, game, line, route, cfg=CFG, out_dir=OUT_DIR, allow_hit=True, tag=None, kill_mobs=False):
        self.g, self.line, self.route, self.c = game, line, route, dict(cfg)
        self.allow_hit = allow_hit
        self.kill_mobs = kill_mobs
        self.total = 0.0
        self.leg_start = 0.0
        self.leg_t0 = None
        self.idx = 0
        self.legs, self.events = [], []
        self.stops = {}
        self.flags = set()
        self.hist = deque()
        self.last = None
        self.done = False
        tag = tag or datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
        self.base = os.path.join(out_dir, f'{line["id"]}_{route[0]}_{route[-1]}_{tag}')
        os.makedirs(out_dir, exist_ok=True)
        self.started = datetime.datetime.now().isoformat(timespec='seconds')

    # ---- 輸出
    def ev(self, kind, p=None, **kw):
        e = dict(t=round(self.g.now() - self.t0, 2), kind=kind, dist=round(self.total, 2))
        if p is not None:
            e['at'] = blk(p)
        e.update(kw)
        self.events.append(e)
        self.g.log(f'[ride_record] {e}')

    def save(self):
        out = dict(tool='ride_record', version=1, line=self.line['id'], label=self.line['label'],
                   route=self.route, started=self.started,
                   saved=datetime.datetime.now().isoformat(timespec='seconds'),
                   complete=self.done, world=getattr(self, 'world', None),
                   legs=self.legs, stops=self.stops, events=self.events)
        out = _deep_clean(out)   # 遊戲回傳的特殊型別、壞掉的中文一律先修好，不讓存檔中斷
        tmp = self.base + '.json.tmp'
        with open(tmp, 'w', encoding='utf-8', errors='replace') as f:
            json.dump(out, f, ensure_ascii=False, indent=1, default=str)
        os.replace(tmp, self.base + '.json')
        with open(self.base + '.csv', 'w', newline='', encoding='utf-8-sig', errors='replace') as f:
            w = csv.writer(f)
            w.writerow(['起站', '迄站', '路線', '距離(格)', '秒數', '標記', '迄站停車座標'])
            for L in self.legs:
                w.writerow([L['from'], L['to'], L['line'], L['dist'], L['secs'], ' '.join(L['flags']), ' '.join(map(str, self.stops.get(L['to'], [])))])

    def say(self, msg):
        self.g.echo(f'[站距] {msg}')

    # ---- 取樣
    def sample(self):
        p, riding = self.g.cart_state()
        if p is None:
            raise RuntimeError('cart-gone')
        t = self.g.now()
        if self.last is None:
            self.last = p
        d = dist3(p, self.last)
        if d >= 0.02:                        # 停著時座標的微小抖動不算（慢慢爬的車會累積到超過再一起算）
            if d > self.c['jump']:
                self.flags.add('jump'); self.ev('jump', p, d=round(d, 1))
            self.total += d
            self.last = p
        self.hist.append((t, p))
        while len(self.hist) > 2 and t - self.hist[1][0] >= self.c['stop_window']:
            self.hist.popleft()
        if not riding and not getattr(self, '_off', False):
            self._off = True
            self.say('你下車了：距離照礦車的移動繼續算，坐回同一台車就好。')
            self.ev('off', p)
        elif riding and getattr(self, '_off', False):
            self._off = False; self.ev('on', p)
        return p

    def stopped(self):
        if len(self.hist) < 2:
            return False
        (t0, p0), (t1, p1) = self.hist[0], self.hist[-1]
        if t1 - t0 < self.c['stop_window'] * 0.9:
            return False
        return max(dist3(p, p1) for _, p in self.hist) < self.c['stop_eps']

    def heading(self):
        """最近一次有在動時的行進方向（單位向量，只看水平）。"""
        return getattr(self, '_dir', None)

    def track_heading(self, p):
        if not hasattr(self, '_dp'):
            self._dp = p
        dx, dz = p[0] - self._dp[0], p[2] - self._dp[2]
        n = math.hypot(dx, dz)
        if n > 1.0:
            self._dir = (dx / n, dz / n); self._dp = p

    def wait(self, secs, until_move_from=None):
        """邊取樣邊等；until_move_from 給停車點時，一發車就回傳 True。"""
        end = self.g.now() + secs
        while self.g.now() < end:
            self.g.sleep(self.c['poll'])
            p = self.sample(); self.track_heading(p)
            if until_move_from is not None and dist3(p, until_move_from) > self.c['move_eps']:
                return True
        return False

    # ---- 場景判斷
    def features(self, p):
        """停車點附近的車站設施：腳下的煞車（沒通電的動力鐵軌）、感應鐵軌、按鈕。"""
        b = blk(p)
        r = self.c['feature_r']
        pts = [(b[0] + dx, b[1] + dy, b[2] + dz) for dx in range(-r, r + 1) for dy in range(-2, 3) for dz in range(-r, r + 1)]
        types = self.g.blocks(pts)
        f = dict(brake=False, detector=False, buttons=[], btype={})
        for q, t in zip(pts, types):
            t = t or ''
            near = abs(q[0] - b[0]) <= 1 and abs(q[2] - b[2]) <= 1 and -1 <= q[1] - b[1] <= 0
            if 'powered_rail' in t and near and 'powered=true' not in t:
                f['brake'] = True
            elif 'detector_rail' in t:
                f['detector'] = True
            elif t.split('[')[0].endswith('_button'):
                f['buttons'].append(q); f['btype'][tuple(q)] = t
        f['buttons'].sort(key=lambda q: dist3(q, b))
        return f

    def rail_heading(self, p):
        """起站還不知道往哪走時，看腳下鐵軌的走向和哪一邊有接下去的鐵軌來猜方向。
        只有一邊接得下去（起站多半是端點站）才算數，兩邊都有就不猜。"""
        b = blk(p)
        dirs = [(1, 0), (-1, 0), (0, 1), (0, -1)]
        pts, owner = [], []
        for d in dirs:
            for k in range(1, 4):
                for dy in (-1, 0, 1):
                    pts.append((b[0] + d[0] * k, b[1] + dy, b[2] + d[1] * k)); owner.append((d, k))
        types = self.g.blocks(pts + [tuple(b)])
        here = types[-1] or ''
        m = re.search(r'shape=(\w+)', here)
        allowed = dirs
        if m:
            sh = m.group(1)
            if 'north' in sh or 'south' in sh:
                allowed = [(0, 1), (0, -1)] if ('east' not in sh and 'west' not in sh) else None
            elif 'east' in sh or 'west' in sh:
                allowed = [(1, 0), (-1, 0)]
            if allowed is None:          # 彎道，不猜
                return None
        hits = {}
        for (d, k), t in zip(owner, types):
            if d in allowed and t and t.split('[')[0].endswith('rail'):
                hits.setdefault(d, set()).add(k)
        good = [d for d, ks in hits.items() if 1 in ks and len(ks) >= 2]
        return tuple(float(x) for x in good[0]) if len(good) == 1 else None

    def press_button(self, p, f, tried):
        """按停車點附近的按鈕（手動發車站在鐵軌旁的 1×2 方塊上都有一顆）。
        按鈕很薄，對準方塊正中央常會穿過去指到後面的方塊，所以依按鈕貼的面換幾個瞄準點，
        直到準心真的指著按鈕才按。每顆按鈕先按一次；都按過了就再按最近的那顆。"""
        order = [q for q in f['buttons'] if tuple(q) not in tried] or f['buttons'][:1]
        for q in order:
            tried.add(tuple(q))
            for a in aim_points(q, f['btype'].get(tuple(q), '')):
                self.g.look_at(*a)
                self.g.sleep(0.15)
                tb = self.g.targeted_block()
                if tb and list(tb[0]) == list(q):
                    self.g.click(use=True)
                    self.ev('button', p, button=list(q))
                    return True
            self.ev('button_miss', p, button=list(q))
        return False

    def clear_carts(self, p):
        """前方軌道上有遺留的空礦車就清掉：先用 /kill 指定那一台，不行就轉頭打到它壞掉。
        只清行進方向前方、在路線上的；自己坐的車、有人坐的車、運輸礦車都不動。距離照算。"""
        h = self.heading()
        if not h:
            return False
        r = self.c['cart_ahead']
        found = False
        for c in self.g.empty_carts(r + 2):
            v = [c['pos'][k] - p[k] for k in range(3)]
            ahead = v[0] * h[0] + v[2] * h[1]
            side = abs(v[0] * h[1] - v[2] * h[0])
            if not (0.3 < ahead <= r and side <= self.c['cart_side'] and abs(v[1]) <= 4):
                continue
            found = True
            self.g.kill(c['uuid'])
            self.g.sleep(0.25)
            gone = not any(x['uuid'] == c['uuid'] for x in self.g.empty_carts(r + 4))
            how = 'kill'
            if not gone:                       # 沒開指令：轉頭打
                how = 'hit'
                for _ in range(8):
                    left = [x for x in self.g.empty_carts(r + 4) if x['uuid'] == c['uuid']]
                    if not left:
                        gone = True; break
                    q = left[0]['pos']
                    self.g.look_at(q[0], q[1] + 0.3, q[2])
                    self.g.sleep(0.1)
                    if self.g.targeted_entity() == c['uuid']:
                        self.g.click(use=False)
                    self.g.sleep(0.15)
            self.flags.add('cleared_cart')
            self.ev('clear_cart', p, cart=blk(c['pos']), how=how, ok=gone)
            self.say(f'前方 {round(ahead)} 格有空礦車，{"已清掉" if gone else "清不掉，請手動拆掉"}。')
        return found

    def drive(self, p, secs):
        """轉向行進方向、按住 W，車一動就再多推一下讓它衝出去。回傳車有沒有動。"""
        h = self.heading()
        if not h:
            return False
        self.g.look_at(p[0] + h[0] * 8, p[1] + 1.2, p[2] + h[1] * 8)
        self.g.hold_forward(True)
        try:
            moved = self.wait(secs, until_move_from=p)
            if moved:
                self.wait(self.c['hold_after'])
        finally:
            self.g.hold_forward(False)
        return moved

    def push(self, p):
        if not self.heading():
            return False
        self.ev('push', p)
        return self.drive(p, 1.5)

    # ---- 狀態
    def arrive(self, p):
        a, b = self.route[self.idx], self.route[self.idx + 1]
        d = round(self.total - self.leg_start, 1)
        secs = round(self.g.now() - self.leg_t0, 1)
        self.legs.append(dict(**{'from': a, 'to': b}, line=self.line['id'], dist=d, secs=secs, flags=sorted(self.flags)))
        self.stops[b] = blk(p)
        self.idx += 1
        self.ev('arrive', p, station=b, leg=d)
        note = f'（{"、".join(FLAG_ZH.get(x, x) for x in sorted(self.flags))}）' if self.flags else ''
        self.say(f'{b}（{self.idx}/{len(self.route) - 1}）：{a}→{b} {d} 格{note}')
        self.flags = set()
        self.leg_start = self.total
        self.save()
        if self.idx == len(self.route) - 1:
            self.done = True
            self.save()
            self.say(f'{self.line["label"]} {self.route[0]}→{b} 量完了，檔案在 ride_logs/。')

    def departed(self, p, how):
        """記錄發車；行進方向和上一段相反時提醒（車往回走，距離會多算）。"""
        h = self.heading()
        if h and self.last:
            dx, dz = self.last[0] - p[0], self.last[2] - p[2]
            if dx * h[0] + dz * h[1] < 0:
                self.flags.add('reverse')
                self.say(f'車好像往回走了（往 {self.route[self.idx - 1] if self.idx else "反方向"}），'
                         f'請把車推回往 {self.route[self.idx + 1]} 的方向；這一段會標記為要重量。')
        self.ev('depart', self.last, how=how)
        self.leg_t0 = self.g.now()

    def depart(self, p):
        """停在車站：等自動發車；不動就按按鈕，按完馬上轉回行進方向按住 W（按鈕訊號很短，
        等一下才推就來不及）；還不動就往行進方向推車；再不動就等人手動發車。"""
        self.clear_carts(p)
        if self.wait(self.c['auto_wait'], until_move_from=p):
            self.departed(p, 'auto')
            return
        if not self.heading():                # 起站：從鐵軌走向猜方向
            h = self.rail_heading(p)
            if h:
                self._dir, self._dp = h, p
                self.ev('heading', p, guess=list(h))
        f = self.features(p)
        tried = set()
        for _ in range(self.c['button_tries']):
            if not self.press_button(p, f, tried):
                break
            if self.heading():
                moved = self.drive(p, self.c['button_hold'])
            else:
                moved = self.wait(3.0, until_move_from=p)
            if moved:
                self.departed(p, 'button')
                return
        if self.heading():                    # 不知道方向就不推，交給人
            for _ in range(2):
                self.ev('push', p)
                if self.drive(p, 1.5):
                    self.flags.add('manual_depart')
                    self.departed(p, 'push')
                    return
        self.flags.add('manual_depart')
        self.ev('pause', p, why='depart', station=self.route[self.idx])
        self.say(f'在 {self.route[self.idx]} 發不了車，請手動發車：按旁邊方塊上的按鈕，或把車往 {self.route[self.idx + 1]} 的方向推出去。車一動就繼續。')
        while not self.wait(self.c['remind'], until_move_from=p):
            self.say(f'還在等 {self.route[self.idx]} 發車（往 {self.route[self.idx + 1]}）。要結束請輸入 \\killjob -1')
        self.departed(p, 'manual')

    def ahead_of(self, p, q, max_ahead, max_side):
        h = self.heading()
        if not h:
            return False
        v = [q[k] - p[k] for k in range(3)]
        ahead = v[0] * h[0] + v[2] * h[1]
        side = abs(v[0] * h[1] - v[2] * h[0])
        return -0.5 < ahead <= max_ahead and side <= max_side and abs(v[1]) <= 3

    def kill_blocking(self, p, mobs):
        """--kill-mobs：用 /kill 移除擋在車前面的那一隻（只針對那隻的 uuid）。
        村民、商人、傀儡、常見寵物、有取名或有主人的都不動；讀不到這些資料時也不動。"""
        done = False
        for m in mobs:
            if not self.ahead_of(p, m['pos'], 3.0, 1.5):
                continue
            name = m['type'].split('.')[-1]
            if PROTECTED.search(m['type']) or m.get('kept') is not False:
                continue
            self.g.kill(m['uuid'])
            self.flags.add('killed_mob')
            self.ev('kill_mob', p, mob=m['type'])
            self.say(f'前方的 {name} 擋路，已用 /kill 移除。')
            done = True
        return done

    def stall(self, p):
        """站間停車：多半是動物擋路。推開動物、往前推車；不行就等人處理。"""
        for k in range(self.c['stall_tries']):
            if self.clear_carts(p) and self.wait(1.0, until_move_from=p):
                return
            mobs = self.g.mobs(self.c['mob_r'])
            if mobs:
                self.flags.add('animal')
                m = mobs[0]
                self.ev('animal', p, mob=m['type'])
                if self.kill_mobs and self.kill_blocking(p, mobs):
                    if self.wait(0.5, until_move_from=p) or self.push(p):
                        return
                    continue
                if self.allow_hit and PUSHABLE.search(m['type']) and self.g.main_hand_empty():
                    self.g.look_at(m['pos'][0], m['pos'][1] + 0.6, m['pos'][2])
                    self.g.sleep(0.15)
                    if self.g.targeted_entity() == m['uuid']:
                        self.g.click(use=False)
                        self.ev('hit', p, mob=m['type'])
                    if self.wait(0.8, until_move_from=p):
                        return
                elif k == 0:
                    why = ('已設定不打動物' if not self.allow_hit else
                           '不是可以推的動物' if not PUSHABLE.search(m['type']) else '你手上拿著東西，空手才會推')
                    self.say(f'前方有 {m["type"].split(".")[-1]} 擋路（{why}），請手動趕開。')
            else:
                self.flags.add('stuck')
            if self.push(p):
                return
            if self.wait(1.0, until_move_from=p):
                return
        self.ev('pause', p, why='stall')
        self.say('車卡住了，請手動處理（趕開動物或推車），車一動就繼續，距離照算。')
        while not self.wait(self.c['remind'], until_move_from=p):
            self.say('還卡著。要結束請輸入 \\killjob -1')

    def run(self):
        self.t0 = self.g.now()
        self.world = self.g.world_name()
        if not self.g.find_cart():
            self.say('你沒有坐在礦車上。請先坐上車、停在起站再執行。')
            return False
        p = self.sample()
        self.stops[self.route[0]] = blk(p)
        self.ev('start', p, station=self.route[0])
        self.say(f'開始量 {self.line["label"]}：{self.route[0]} → {self.route[-1]}，共 {len(self.route) - 1} 個區間。')
        self.save()
        self.depart(p)
        next_scan = 0.0
        while not self.done:
            self.g.sleep(self.c['poll'])
            p = self.sample()
            self.track_heading(p)
            if self.g.now() >= next_scan:
                self.clear_carts(p)
                next_scan = self.g.now() + self.c['cart_scan']
            if not self.stopped():
                continue
            leg = self.total - self.leg_start
            f = self.features(p)
            last_stop = self.idx + 1 == len(self.route) - 1
            if leg >= self.c['min_leg'] and (f['brake'] or f['detector'] or f['buttons'] or last_stop):
                self.arrive(p)
                if not self.done:
                    self.depart(p)
            elif leg < self.c['min_leg'] and (f['brake'] or f['buttons']):
                self.depart(p)           # 剛發車又停在同一站（例如車倒退），當作還在站上
            else:
                self.ev('stop', p, features={k: bool(v) for k, v in f.items()})
                self.stall(p)
            self.hist.clear()
        return True


FLAG_ZH = dict(killed_mob='用指令移除擋路生物', cleared_cart='清掉前方空礦車', animal='有動物擋路', stuck='中途卡住', manual_depart='手動發車', jump='有瞬移', reverse='曾往回走')


def main(argv):
    argv = [_clean(a) for a in argv]
    game = MinescriptGame()
    say = lambda s: game.echo(f'[站距] {s}')
    try:
        lines = load_lines()
    except FileNotFoundError:
        say('找不到 mc_lines.json，請把它和 ride_record.py 放在同一個資料夾。'); return
    opts = {a for a in argv if a.startswith('--')}
    args = [a for a in argv if not a.startswith('--')]
    if not args:
        say('用法：\\ride_record 路線 起站 終站 [經某站]。例：\\ride_record 黃 穆勒 海角鎮'); return
    l = find_line(lines, args[0])
    if not l:
        say(f'找不到路線「{args[0]}」。可以寫代號（黃）、線名（黃線）或編號（L04）。'); return
    if l['system'] != 'metro':
        say(f'{l["label"]}是高鐵或運河，這支腳本不量。'); return
    if len(args) < 3:
        say(f'{l["label"]}：' + ' '.join(f'{i + 1}.{s}' for i, s in enumerate(all_stations(l)))); return
    try:
        a, b = station_arg(l, args[1]), station_arg(l, args[2])
        via = station_arg(l, args[3]) if len(args) > 3 else None
        route = route_for(l, a, b, via)
    except ValueError as e:
        say(str(e)); return
    if l['id'] in EXPRESS and '--night-ok' not in opts:
        dt = (game.day_ticks() or 0) % 24000
        if 12500 <= dt <= 23500:
            say(f'現在是晚上，{l["label"]}會跑快車。請等白天再量（或睡一覺），確定要量請加 --night-ok。'); return
    rec = Recorder(game, l, route, allow_hit='--no-hit' not in opts, kill_mobs='--kill-mobs' in opts)
    try:
        rec.run()
    except RuntimeError as e:
        rec.ev('abort', rec.last, why=str(e)); rec.save()
        say('找不到礦車了（車被拆掉或離太遠），已存下量好的區間。')
    except KeyboardInterrupt:
        rec.ev('abort', rec.last, why='stopped'); rec.save()
    except Exception as e:
        import traceback
        say(f'腳本出錯停下來了：{type(e).__name__}: {e}')
        game.log(traceback.format_exc())
        try:
            rec.ev('abort', rec.last, why=f'{type(e).__name__}: {e}'); rec.save()
            say('量好的區間已存檔。請把這段錯誤訊息傳給我。')
        except Exception as e2:
            say(f'存檔也失敗：{type(e2).__name__}: {e2}')
    finally:
        try:
            game.m.player_press_forward(False); game.m.player_press_use(False); game.m.player_press_attack(False)
        except Exception:
            pass


if __name__ == '__main__':
    main(sys.argv[1:])
