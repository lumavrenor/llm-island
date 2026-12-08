"""
悪の魔物の見た目（sim/raid.py の Raider を毎フレーム直接読んで描く）

住人（poly_character.py のクレイ風キャラ）とは別の形にする。黒い立方体が寄り集まってできた電子のノイズの魔物:
- 頭はモニターのような箱。暗い画面に赤く光る四角い目がひとつ
- 胴は黒い箱で、胸に赤く光る通気口のような横線。脚はなく、下へ行くほど小さな箱がまばらになって浮いている
- 腕は箱の連なりで、先に鋭い破片の爪が 3 本
- まわりを小さな箱（ノイズのかけら。赤く光るもの・水色に光るものも混ぜる）が小刻みに震えながら漂う
- 大きさは住人（[look] scale）の [raider] size_ratio 倍

演出（Raider のフィールドとステートを見るだけ。こちらから世界は書き換えない）:
    appear   … 地面からせり上がる
    hunt     … 浮いて揺れる。獲物に爪が届いている間は両腕を前に構え、一撃ごとに振り抜く
    defeated … 傾いて沈み、暗くなる。ノイズのかけらが散っていく
    ときどき頭が横へずれ、目が横に伸びる（画面の乱れ。animate()）
    戦士の攻撃が当たったら一瞬白く光る（flash()。app.py の AttackFx から呼ぶ）
    反撃の弾を撃つときは目と胸の横線が一瞬ふくらむ（flash_core()）
"""

from __future__ import annotations

import math
import random
import time

from ursina import Circle, Entity, Text, Vec3, color
from ursina.shaders import lit_with_shadows_shader

from viewer.camera import smooth
from viewer.poly_character import _tube_mesh

BODY = color.rgb(0.04, 0.04, 0.05)
EDGE = color.rgb(0.16, 0.15, 0.17)     # 腕の節・肩など、胴より少し明るい箱
CLAW = color.rgb(0.38, 0.04, 0.07)
SCREEN = color.rgb(0.1, 0.0, 0.02)
GLOW = color.rgb(1.0, 0.13, 0.08)
CYAN = color.rgb(0.3, 0.95, 1.0)
HEIGHT = 2.2     # scale 1 のときの身長（住人と同じ）
BAR_W = 1.6      # HP バーの幅
AURA = Vec3(1.9, 2.6, 1.9)

# まわりを漂うノイズのかけら（x, y, z, 大きさ, 色）
BITS = [(-0.82, 1.75, 0.05, 0.12, BODY), (0.86, 1.2, -0.1, 0.1, GLOW), (-0.7, 0.9, -0.25, 0.09, BODY),
        (0.55, 2.35, 0.1, 0.08, CYAN), (-0.45, 2.4, -0.15, 0.1, GLOW), (0.75, 0.6, 0.2, 0.13, BODY),
        (-0.3, 0.45, -0.3, 0.07, CYAN), (0.2, 0.25, 0.25, 0.09, BODY), (0.95, 1.85, 0.3, 0.07, BODY)]


class RaiderModel(Entity):
    """悪の魔物の形。正面は -Z（住人の Character と同じ向き）"""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        shd = lit_with_shadows_shader

        def solid(parent, model, col, **kw):
            return Entity(parent=parent, model=model, color=col, shader=shd, **kw)

        def glow(parent, col=GLOW, **kw):
            return Entity(parent=parent, model="quad", color=col, unlit=True, double_sided=True, **kw)

        # 下半身の代わりに、下へ行くほど小さくまばらになる箱
        for x, y, s in ((0.06, 0.32, 0.14), (-0.08, 0.58, 0.22), (0.05, 0.84, 0.32)):
            solid(self, "cube", BODY, x=x, y=y, scale=s, rotation_y=x * 300)
        # 胴（大きな箱に、少しずれた箱を重ねて角ばった輪郭にする）と胸の赤い横線
        solid(self, "cube", BODY, y=1.35, scale=(0.8, 0.72, 0.56))
        solid(self, "cube", BODY, x=-0.18, y=1.02, scale=(0.5, 0.3, 0.5), rotation_y=12)
        self.vents = [glow(self, x=dx, y=y, z=-0.285, scale=(w, 0.035))
                      for dx, y, w in ((0.0, 1.46, 0.44), (0.04, 1.36, 0.36), (-0.03, 1.26, 0.28))]

        # 首と頭（モニターのような箱。暗い画面に四角い目がひとつ、うすい走査線）
        solid(self, "cube", EDGE, y=1.78, scale=(0.22, 0.14, 0.22))
        self.head = Entity(parent=self, y=2.06)
        solid(self.head, "cube", BODY, scale=(0.66, 0.48, 0.48))
        Entity(parent=self.head, model="quad", color=SCREEN, unlit=True, scale=(0.54, 0.36), z=-0.245)
        for y in (-0.1, 0.0, 0.1):
            glow(self.head, color.rgba(1.0, 0.13, 0.08, 0.18), y=y, z=-0.25, scale=(0.5, 0.012))
        self.eye = glow(self.head, z=-0.255, scale=0.13)

        # 腕は箱の連なり（ピボットは肩。rotation_x が正で前 -Z へ振り上げる。
        # rotation_x = -P で、P が正だと下向きの腕は +Z＝背中側へ回る）。手の先に破片の爪 3 本
        self.arms = []
        for sx in (-1, 1):
            pivot = Entity(parent=self, x=sx * 0.62, y=1.56)
            solid(pivot, "cube", EDGE, scale=0.3)
            for i, (y, s) in enumerate(((-0.28, 0.2), (-0.52, 0.18), (-0.75, 0.16), (-0.96, 0.21))):
                solid(pivot, "cube", BODY, x=sx * 0.03 * (i % 2), y=y, scale=s, rotation_y=(i % 2) * 20)
            for k in (-1, 0, 1):
                spread = Entity(parent=pivot, y=-1.04, rotation_z=k * 24)
                solid(spread, _tube_mesh(0.06, 0.004, 0.4, segments=4), CLAW, rotation_x=180)
            self.arms.append(pivot)

        # まわりを漂うノイズのかけら
        self.bits = []
        for x, y, z, s, col in BITS:
            if col is BODY:
                e = solid(self, "cube", BODY, scale=s)
            else:
                e = Entity(parent=self, model="cube", color=col, unlit=True, scale=s)
            self.bits.append((e, Vec3(x, y, z)))

        # まわりの暗い赤のもや
        self.aura = Entity(parent=self, model="sphere", color=color.rgba(0.35, 0.0, 0.05, 0.16), unlit=True,
                           scale=AURA, y=1.25)

        self._parts = [(e, e.color) for e in self._descendants() if e.model is not None and e is not self.aura]
        # パーツは update を持たないので、ursina の毎フレームの処理から外す（住人の Character と同じ）
        self.ignore = True
        for e in self._descendants():
            e.ignore = True
        self._tint = (1.0, 0.0)
        self._raise = None

    def _descendants(self):
        stack = list(self.children)
        while stack:
            e = stack.pop()
            stack.extend(e.children)
            yield e

    def set_tint(self, brightness: float, whiten: float = 0.0):
        """全パーツの色を作り直す。whiten は 0〜1 で白へ寄せる（攻撃が当たった光）"""
        if (brightness, whiten) == self._tint:
            return
        self._tint = (brightness, whiten)
        for e, c in self._parts:
            rgb = [min(1.0, (c[i] + (1.0 - c[i]) * whiten) * brightness) for i in range(3)]
            e.color = color.rgba(*rgb, c[3])

    def set_arms(self, deg: float):
        """0 で下ろす。正で前へ振り上げる"""
        if deg != self._raise:
            self._raise = deg
            for a in self.arms:
                a.rotation_x = deg

    def animate(self, t: float, core: bool = False, scatter: float = 0.0):
        """ノイズの震え。かけらは 1/12 秒ごとに位置がぴくっと変わり、ときどき頭が横へずれる（画面の乱れ）。
        core: 反撃の瞬間（目と胸の横線をふくらませる）。scatter: 0〜1 で、かけらを外へ散らす（倒れたとき）"""
        rng = random.Random(int(t * 12))
        spread = 1.0 + 1.5 * scatter
        for e, base in self.bits:
            e.position = Vec3(base.x * spread + rng.uniform(-0.05, 0.05), base.y + rng.uniform(-0.05, 0.05),
                              base.z * spread + rng.uniform(-0.05, 0.05))
        glitch = rng.random() < 0.07
        self.head.x = rng.choice((-0.07, 0.07)) if glitch else 0.0
        boost = 1.8 if core else 1.0
        self.eye.scale = Vec3(0.13 * boost * (2.2 if glitch else 1.0), 0.13 * boost, 1)
        for v in self.vents:
            v.scale_y = 0.035 * boost
        self.aura.scale = AURA * (1.0 + 0.06 * math.sin(t * 3.0))


class RaiderFigure:
    def __init__(self, raider, lcfg, rcfg):
        self.raider = raider
        self.rcfg = rcfg
        self.s = lcfg.scale * rcfg.size_ratio
        self.root = Entity(enabled=False)
        Entity(parent=self.root, model=Circle(20), rotation_x=90, y=0.04, scale=2.2 * self.s,
               color=color.rgba(0, 0, 0, 0.55), unlit=True)
        self.tilt = Entity(parent=self.root)                      # 倒れるときに傾ける
        self.body = RaiderModel(parent=self.tilt, rotation_y=180, scale=self.s)   # 正面 -Z を +Z（heading 0）へ
        top = (HEIGHT + 0.55) * self.s
        self.label = Text(raider.name, parent=self.root, y=top + 0.4, scale=13, billboard=True, origin=(0, 0),
                          color=color.rgb(1, 0.4, 0.35))
        self.bar = Entity(parent=self.root, y=top, billboard=True)
        Entity(parent=self.bar, model="quad", color=color.rgba(0, 0, 0, 0.75), scale=(BAR_W + 0.06, 0.2))
        self.bar_fg = Entity(parent=self.bar, model="quad", color=color.rgb(0.95, 0.2, 0.15),
                             scale=(BAR_W, 0.13), origin=(-0.5, 0), x=-BAR_W / 2, z=-0.01)
        self.anchor_y = top + 0.7
        self.x = self.z = self.yaw = 0.0
        self.flash_until = 0.0
        self.core_until = 0.0
        self.shown_hp = None

    def flash(self):
        self.flash_until = time.time() + 0.15

    def flash_core(self):
        self.core_until = time.time() + 0.25

    @property
    def chest(self) -> Vec3:
        return Vec3(self.x, self.root.y + 1.4 * self.s, self.z)

    @property
    def anchor(self) -> Vec3:
        return Vec3(self.x, self.anchor_y, self.z)

    def update(self, dt: float, world):
        r = self.raider
        if not r.present:
            if self.root.enabled:
                self.root.enabled = False
            return
        if not self.root.enabled:   # 現れた
            self.root.enabled = True
            self.x, self.z, self.yaw = r.x, r.z, r.heading
            self.tilt.rotation_z = 0
            self.body.set_tint(1.0)
        k = smooth(dt, 0.1)
        self.x += (r.x - self.x) * k
        self.z += (r.z - self.z) * k
        diff = (r.heading - self.yaw + 180) % 360 - 180
        self.yaw += diff * smooth(dt, 0.2)
        self.root.rotation_y = self.yaw

        t = time.time()
        since = world.now - r.since
        y = 0.0
        match r.state.current:
            case "appear":
                y = -HEIGHT * 1.2 * self.s * (1.0 - min(1.0, since / self.rcfg.appear_sec))
            case "defeated":
                p = min(1.0, since / self.rcfg.defeated_sec)
                self.tilt.rotation_z = 80 * min(1.0, p * 2.0)
                y = -HEIGHT * self.s * max(0.0, p - 0.5) * 2.0
        self.root.position = Vec3(self.x, y, self.z)
        self.body.y = 0.25 + math.sin(t * 2.2) * 0.1          # 浮いて揺れる
        if world.now < r.strike_pose_until:
            arms = 100                       # 爪を振り抜いた
        elif r.contact is not None:
            arms = 55                        # 獲物の前で爪を構える
        else:
            arms = 12 + math.sin(t * 1.7) * 8
        self.body.set_arms(arms)
        scatter = min(1.0, since / self.rcfg.defeated_sec) if r.hp <= 0 else 0.0
        self.body.animate(t, core=t < self.core_until, scatter=scatter)

        if r.hp <= 0:
            self.body.set_tint(max(0.25, 1.0 - min(1.0, since / self.rcfg.defeated_sec)))
        elif t < self.flash_until:
            self.body.set_tint(1.6, 0.75)
        else:
            self.body.set_tint(1.0)

        if r.hp != self.shown_hp:
            self.shown_hp = r.hp
            self.bar_fg.scale_x = max(0.001, BAR_W * r.hp / r.max_hp)
