"""用模擬的礦車軌跡測試 ride_record.py 的邏輯（不需要 Minecraft）。

    python3 minescript/test_ride_sim.py

模擬一條有轉彎、上下坡的軌道，車站分成自動發車、按鈕發車、只能手動發車，
中途有加速鐵軌、會擋路的牛，以及一隻不在可推清單的村民。
檢查：每個區間的距離和真實軌道長度的誤差、停車座標、標記。
"""
import math, os, random, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ride_record as rr

V = 8.0


class Sim:
    def __init__(self, pts, stations, mobs=(), noise=0.0, user=(), carts=(), commands=True):
        self.pts = pts
        self.seg = [rr.dist3(a, b) for a, b in zip(pts, pts[1:])]
        self.cum = [0.0]
        for d in self.seg:
            self.cum.append(self.cum[-1] + d)
        self.L = self.cum[-1]
        self.st = stations            # [{s, kind, wait, button}]
        self.mobs = [dict(m) for m in mobs]
        self.carts = [dict(c) for c in carts]   # 遺留的空礦車：s＝在軌道上的位置，side＝橫向偏移（旁邊的軌道）
        self.commands = commands
        self.killed = []
        self.t = 0.0
        self.s = stations[0]['s']
        self.mode, self.dwell, self.cur = 'dwell', 0.0, 0
        self.look = None
        self.noise = noise
        self.user = list(user)        # (時間, 動作)：模擬玩家手動處理
        self.riding = True
        self.hand_empty = True
        self.clicks = []
        self.fwd = False              # 玩家有沒有按住 W
        self.pulse_until = -1.0       # 按鈕訊號（石頭按鈕約 1 秒）
        self.rails = {}
        s, step = 0.0, 0.5
        while s <= self.L:
            a, b = self.pos(s), self.pos(min(self.L, s + 0.5))
            shape = 'east_west' if abs(b[0] - a[0]) >= abs(b[2] - a[2]) else 'north_south'
            self.rails[tuple(rr.blk(a))] = f'minecraft:rail[shape={shape}]'
            s += step

    # --- 幾何
    def pos(self, s):
        s = max(0.0, min(self.L, s))
        for i, d in enumerate(self.seg):
            if s <= self.cum[i + 1] or i == len(self.seg) - 1:
                f = (s - self.cum[i]) / d if d else 0
                a, b = self.pts[i], self.pts[i + 1]
                return tuple(a[k] + (b[k] - a[k]) * f for k in range(3))

    # --- 物理
    def step(self, dt):
        self.t += dt
        for u in list(self.user):
            if self.t >= u[0]:
                self.user.remove(u)
                if u[1] == 'depart' and self.mode == 'dwell':
                    self.mode = 'run'
                if u[1] == 'shoo':
                    for m in self.mobs: m['gone'] = True
                    self.mode = 'run' if self.mode == 'blocked' else self.mode
        if self.mode == 'dwell':
            self.dwell += dt
            st = self.st[self.cur]
            if st['kind'] == 'auto' and self.dwell >= st.get('wait', 2.0):
                self.mode = 'run'
            if st['kind'] == 'button' and self.fwd and self.t <= self.pulse_until:
                self.mode = 'run'             # 動力鐵軌只在按鈕訊號那一下有電，這時要有人往前推
            if st['kind'] == 'push' and self.fwd:
                self.mode = 'run'             # 沒有按鈕、要往前推出去的站
            return
        if self.mode == 'blocked' and self.fwd and all(m.get('gone') for m in self.mobs + self.carts if abs(m['s'] - 1 - self.s) < 0.5):
            self.mode = 'run'
        if self.mode != 'run':
            return
        ns = self.s + V * dt
        for m in self.mobs:
            if not m.get('gone') and self.s < m['s'] - 1 <= ns:
                self.s = m['s'] - 1; self.mode = 'blocked'; return
        for c in self.carts:
            if not c.get('gone') and not c.get('side') and self.s < c['s'] - 1 <= ns:
                self.s = c['s'] - 1; self.mode = 'blocked'; return
        for i, st in enumerate(self.st):
            if i > self.cur and self.s < st['s'] <= ns and st['kind'] != 'pass':
                self.s, self.cur, self.mode, self.dwell = st['s'], i, 'dwell', 0.0
                return
            if i > self.cur and self.s < st['s'] <= ns:
                self.cur = i
        self.s = min(ns, self.L)

    # --- 遊戲介面
    def now(self): return self.t
    def sleep(self, s):
        n = max(1, int(round(s / 0.05)))
        for _ in range(n):
            self.step(s / n)
    def echo(self, m): print(f'  [{self.t:7.2f}] {m}')
    def log(self, m): pass
    def find_cart(self): return 'cart-1'
    def cart_state(self):
        p = self.pos(self.s)
        if self.noise:
            p = tuple(x + random.uniform(-self.noise, self.noise) for x in p)
        return p, self.riding
    def blocks(self, pts):
        m = dict(self.rails)
        for st in self.st:
            if st['kind'] == 'pass':
                continue
            b = tuple(rr.blk(self.pos(st['s'])))
            m[b] = 'minecraft:powered_rail[powered=false,shape=east_west]'
            if st['kind'] == 'auto':
                m[(b[0] - 3, b[1], b[2])] = 'minecraft:detector_rail[powered=false]'
            if st.get('button'):
                m[tuple(st['button'])] = f'minecraft:stone_button[face={st.get("face", "wall")},facing=north,powered=false]'
        boost = tuple(rr.blk(self.pos(40)))
        m[boost] = 'minecraft:powered_rail[powered=true,shape=east_west]'
        return [m.get(tuple(p), 'minecraft:air') for p in pts]
    def mobs_near(self, r):
        p = self.pos(self.s)
        return [dict(type='entity.minecraft.' + m['type'], pos=self.pos(m['s']), uuid=m['type'], kept=m.get('kept', False))
                for m in self.mobs if not m.get('gone') and rr.dist3(p, self.pos(m['s'])) <= r]
    def cart_pos(self, c):
        q = self.pos(c['s'])
        return (q[0] + c.get('side', 0), q[1], q[2])   # 測試用的位置在沿 z 走的那段，往 x 偏就是旁邊的軌道
    def empty_carts(self, r):
        p = self.pos(self.s)
        return [dict(uuid=c['uuid'], pos=self.cart_pos(c)) for c in self.carts
                if not c.get('gone') and rr.dist3(p, self.cart_pos(c)) <= r]
    def kill(self, uuid):
        if self.commands:
            for m in self.mobs:
                if m['type'] == uuid: m['gone'] = True; self.killed.append(uuid)
            for c in self.carts:
                if c['uuid'] == uuid: c['gone'] = True; self.killed.append(uuid)
    def look_at(self, x, y, z): self.look = (x, y, z)
    def targeted_block(self):
        # 按鈕很薄：只有瞄到按鈕實際所在的位置才算指到（地上的按鈕在方塊底部，牆上 facing=north 的在南側）
        for st in self.st:
            q = st.get('button')
            if not q or not self.look:
                continue
            hit = (q[0] + .5, q[1] + .06, q[2] + .5) if st.get('face') == 'floor' else (q[0] + .5, q[1] + .5, q[2] + .94)
            if rr.dist3(self.look, hit) < 0.2:
                return list(q), 'minecraft:stone_button'
        return None
    def targeted_entity(self):
        for c in self.carts:
            if not c.get('gone') and self.look and rr.dist3(self.look, self.cart_pos(c)) < 1.0:
                return c['uuid']
        for m in self.mobs:
            if not m.get('gone') and self.look and rr.dist3(self.look, self.pos(m['s'])) < 1.0:
                return m['type']
        return None
    def click(self, use=True):
        self.clicks.append((self.t, use))
        if use:
            st = self.st[self.cur]
            tb = self.targeted_block()
            if self.mode == 'dwell' and st['kind'] == 'button' and tb and list(tb[0]) == list(st['button']):
                self.pulse_until = self.t + 1.0      # 只有訊號，車不會自己走
        else:
            for c in self.carts:
                if self.look and c['uuid'] == self.targeted_entity():
                    c['hits'] = c.get('hits', 0) + 1
                    if c['hits'] >= 5: c['gone'] = True      # 生存模式空手打 5 下才壞
            for m in self.mobs:
                if self.look and m['type'] == self.targeted_entity() and m['type'] in ('cow', 'sheep'):
                    m['gone'] = True      # 被打一下就跑開
    def hold_forward(self, on):
        self.fwd = bool(on)
    def main_hand_empty(self): return self.hand_empty
    def day_ticks(self): return 1000
    def world_name(self): return '礦車實驗'




def make_track():
    """有轉彎、斜坡、對角彎的軌道（點之間是直線）。"""
    pts = [(0, 64, 0), (120, 64, 0), (124, 64, 4), (124, 64, 100), (124, 72, 116), (124, 72, 200),
           (128, 72, 204), (260, 72, 204), (260, 70, 208), (260, 70, 330)]
    return [tuple(float(c) for c in p) for p in pts]


def run_case(name, stations_kind, mobs=(), noise=0.0, user=(), hand_empty=True, allow_hit=True, carts=(), commands=True, kill_mobs=False):
    pts = make_track()
    sim0 = Sim(pts, [dict(s=0, kind='auto')])
    L = sim0.L
    ss = [0, 95, 230, 330, 470, L - 0.5]
    stations = []
    for i, (s, k) in enumerate(zip(ss, stations_kind)):
        st = dict(s=s, kind=k, wait=2.0)
        if k in ('button', 'button_floor'):
            b = rr.blk(sim0.pos(s))
            st['button'] = [b[0], b[1] + 1, b[2] + 2]      # 鐵軌旁 1×2 方塊上的按鈕
            if k == 'button_floor':
                st['kind'], st['face'] = 'button', 'floor'
        stations.append(st)
    sim = Sim(pts, stations, mobs, noise, user, carts, commands)
    run_case.sim = sim
    sim.hand_empty = hand_empty
    game = type('G', (), {})()
    for k in ('now', 'sleep', 'echo', 'log', 'find_cart', 'cart_state', 'blocks', 'look_at', 'targeted_block',
              'targeted_entity', 'click', 'hold_forward', 'empty_carts', 'kill', 'main_hand_empty', 'day_ticks', 'world_name'):
        setattr(game, k, getattr(sim, k))
    game.mobs = sim.mobs_near
    names = [f'S{i}' for i in range(len(ss))]
    real = [st['s'] for st in stations if st['kind'] != 'pass']
    route = [n for n, st in zip(names, stations) if st['kind'] != 'pass']
    line = dict(id='L99', label='測試線')
    out = tempfile.mkdtemp()
    print(f'\n== {name} ==')
    rec = rr.Recorder(game, line, route, out_dir=out, allow_hit=allow_hit, tag='t', kill_mobs=kill_mobs)
    ok = rec.run()
    errs = []
    for (a, b), leg in zip(zip(real, real[1:]), rec.legs):
        e = abs(leg['dist'] - (b - a))
        if e > max(1.0, 0.005 * (b - a)):
            errs.append(f'{leg["from"]}→{leg["to"]} 量到 {leg["dist"]}，實際 {b - a:.1f}')
    if len(rec.legs) != len(route) - 1:
        errs.append(f'區間數 {len(rec.legs)}，應為 {len(route) - 1}')
    if not rec.done:
        errs.append('沒有跑完')
    for n, s in zip(route, real):
        got, want = rec.stops.get(n), rr.blk(sim.pos(s))
        if not got or max(abs(x - y) for x, y in zip(got, want)) > 1:      # 精確到格，抖動容許差 1 格
            errs.append(f'{n} 停車座標 {rec.stops.get(n)} ≠ {rr.blk(sim.pos(s))}')
    assert os.path.exists(rec.base + '.json') and os.path.exists(rec.base + '.csv')
    shutil.rmtree(out)
    for leg in rec.legs:
        print(f'  {leg["from"]}→{leg["to"]} {leg["dist"]} 格 {leg["secs"]} 秒 {leg["flags"]}')
    return rec, errs


def sim_fwd_released(rec):
    return rec.g.hold_forward.__self__.fwd is False


def main():
    random.seed(1)
    bad = []
    # 1 全部自動發車
    rec, e = run_case('全部自動發車', ['auto'] * 6); bad += e
    # 2 混合：按鈕發車
    rec, e = run_case('按鈕發車（牆上、方塊頂）＋座標抖動', ['auto', 'button', 'auto', 'button_floor', 'auto', 'auto'], noise=0.004); bad += e
    assert sum(ev['kind'] == 'button' for ev in rec.events) == 2, '兩顆按鈕都要按到'
    assert not any('manual_depart' in L['flags'] for L in rec.legs)
    # 瞄準點：方塊字串沒有狀態時也要試到地上和牆上的位置
    pts = rr.aim_points((0, 0, 0), 'minecraft:stone_button')
    assert (0.5, 0.06, 0.5) in pts and (0.5, 0.5, 0.94) in pts
    assert rr.aim_points((0, 0, 0), 'minecraft:oak_button[face=floor,facing=east,powered=false]')[0] == (0.5, 0.06, 0.5)
    # 2b 起站就是按鈕站：從鐵軌走向猜方向，按完按鈕馬上推
    rec, e = run_case('起站按鈕發車', ['button', 'auto', 'button', 'auto', 'auto', 'auto']); bad += e
    assert any(ev['kind'] == 'heading' for ev in rec.events), '起站要猜出方向'
    assert [ev.get('how') for ev in rec.events if ev['kind'] == 'depart'][0] == 'button'
    assert not any(ev['kind'] == 'pause' for ev in rec.events)
    assert sim_fwd_released(rec)
    # 2c 前方有遺留的空礦車：用指令清掉；旁邊軌道上的、後面的都不動
    carts = [dict(uuid='c-ahead', s=160), dict(uuid='c-side', s=300, side=4), dict(uuid='c-station', s=332)]
    rec, e = run_case('前方空礦車（指令清除）', ['auto'] * 6, carts=carts); bad += e
    sim = run_case.sim
    assert set(sim.killed) == {'c-ahead', 'c-station'}, sim.killed
    assert 'cleared_cart' in rec.legs[1]['flags'] and 'cleared_cart' in rec.legs[2]['flags']
    assert not any(ev['kind'] == 'pause' for ev in rec.events)
    # 2d 世界沒開指令：轉頭打到壞
    rec, e = run_case('前方空礦車（沒開指令，用打的）', ['auto'] * 6, carts=[dict(uuid='c1', s=160)], commands=False); bad += e
    assert any(ev['kind'] == 'clear_cart' and ev['how'] == 'hit' and ev['ok'] for ev in rec.events)
    # 2e --kill-mobs：前方的牛用指令移除；有取名的牛、村民不動
    rec, e = run_case('--kill-mobs 移除牛', ['auto'] * 6, mobs=[dict(type='cow', s=160)], kill_mobs=True); bad += e
    assert run_case.sim.killed == ['cow'] and 'killed_mob' in rec.legs[1]['flags'], rec.legs[1]
    rec, e = run_case('--kill-mobs 有取名的牛不殺', ['auto'] * 6, mobs=[dict(type='cow', s=160, kept=True)], kill_mobs=True); bad += e
    assert run_case.sim.killed == [] and any(ev['kind'] == 'hit' for ev in rec.events)
    rec, e = run_case('--kill-mobs 村民不殺', ['auto'] * 6, mobs=[dict(type='villager', s=160)], kill_mobs=True, user=[(60, 'shoo')]); bad += e
    assert run_case.sim.killed == []
    # 3 牛擋路：打一下＋往前推，區間標記 animal
    rec, e = run_case('牛擋路', ['auto'] * 6, mobs=[dict(type='cow', s=160)]); bad += e
    assert rec.legs[1]['flags'] == ['animal'], rec.legs[1]['flags']
    # 4 村民擋路（不打），玩家 30 秒後手動趕開
    rec, e = run_case('村民擋路等人處理', ['auto'] * 6, mobs=[dict(type='villager', s=160)], user=[(60, 'shoo')]); bad += e
    assert any(ev['kind'] == 'pause' for ev in rec.events)
    # 5 只能手動發車的站：等人發車，標記 manual_depart
    rec, e = run_case('手動發車', ['auto', 'auto', 'manual', 'auto', 'auto', 'auto'], user=[(80, 'depart')]); bad += e
    assert 'manual_depart' in rec.legs[2]['flags'], rec.legs[2]
    # 6 手上拿東西時不打牛，改等人處理
    rec, e = run_case('手上有東西不打牛', ['auto'] * 6, mobs=[dict(type='cow', s=160)], hand_empty=False, user=[(70, 'shoo')]); bad += e
    assert not any(ev['kind'] == 'hit' for ev in rec.events)
    # 7 中途站按不到按鈕：往原行進方向推出去，標記手動發車、不算往回走
    rec, e = run_case('中途站往前推出', ['auto', 'auto', 'push', 'auto', 'auto', 'auto']); bad += e
    assert 'manual_depart' in rec.legs[2]['flags'] and 'reverse' not in rec.legs[2]['flags'], rec.legs[2]
    assert any(ev['kind'] == 'depart' and ev.get('how') == 'push' for ev in rec.events)
    # 路線解析
    lines = rr.load_lines()
    L = {l['id']: l for l in lines}
    g = L['L01']
    r = rr.route_for(g, '新都敏', '新都敏', '豐都'); assert r[0] == r[-1] == '新都敏' and r[1] == '豐都' and len(r) == len(g['stations']) + 1
    r2 = rr.route_for(g, '新都敏', '新都敏', g['stations'][-1]); assert r2[1] == g['stations'][-1]
    o = L['L05']
    r = rr.route_for(o, o['stations'][0], '漢陽'); assert r[-2:] == ['紫春苑', '漢陽'], r
    p = L['L18']
    r = rr.route_for(p, '子櫻', p['stations'][-1]); assert r[:2] == ['子櫻', '楚方'], r
    assert rr.station_arg(o, '1') == o['stations'][0]
    assert rr.find_line(lines, '黃')['id'] == 'L04' and rr.find_line(lines, '黃線')['id'] == 'L04' and rr.find_line(lines, 'l04')['id'] == 'L04'
    try:
        rr.route_for(g, '新都敏', '新都敏'); bad.append('環線沒指定方向應該報錯')
    except ValueError:
        pass
    print('\n路線解析 OK')
    if bad:
        print('\n失敗：', *bad, sep='\n  '); sys.exit(1)
    print('全部通過')


if __name__ == '__main__':
    main()
