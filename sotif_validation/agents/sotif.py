"""SOTIF environmental-degradation toggles (Step G).

Self-contained, config-driven degradations layered on top of the existing
scenarios WITHOUT touching scenario logic. Enabled per-run via the optional
`sotif:` block in a scenario config (all OFF by default -> identical to before):

    sotif:
      glare:    {enabled: true,  ticks: [90, 130]}   # tunnel-exit white-out (image, transient)
      droplets: {enabled: false}                     # rain on the lens   (image, constant)
      friction: {enabled: false, value: 2.2}         # wet road grip      (real CARLA tire_friction)
      fog:      {enabled: false, density: 60}         # reduced visibility (CARLA weather, visual)

Perception (glare, droplets) and dynamics (friction) are INDEPENDENT toggles so
the safety impact of camera-degradation vs grip-degradation can be measured
separately. fog is visual-only. Images are CARLA BGRA uint8 (H, W, 4); the
functions touch channels 0:3 and return a new array (buckets untouched).
"""

import numpy as np
import cv2


# ----------------------------------------------------------------------------
# image degradations (perception)
# ----------------------------------------------------------------------------
def apply_glare(img, tick, cfg):
    """Tunnel-exit white-out: a camera adapted to the dark tunnel is flooded by
    daylight on exit -> highlights blow out to near-white, then auto-exposure
    recovers over the window. Peak at ticks[0], linearly back to normal by ticks[1].
    Modelled as overexposure: out = clip(img * gain + white_bias)."""
    if not cfg.get("enabled"):
        return img
    s, e = cfg.get("ticks", [0, 0])
    if tick < s or tick > e:
        return img
    t = (tick - s) / max(1, e - s)                 # 0 at peak -> 1 at recovery
    gain = cfg.get("peak_gain", 6.0) * (1.0 - t) + 1.0 * t
    bias = cfg.get("white_bias", 120.0) * (1.0 - t)
    out = img.astype(np.float32)
    out[..., :3] = np.clip(out[..., :3] * gain + bias, 0, 255)
    return out.astype(np.uint8)


class Droplets:
    """Heavy rain on the lens: dense static beads + vertical streaks that RUN DOWN
    the lens over time (주륵주륵). In droplet/streak regions the image is replaced
    by a strongly blurred+brightened refraction, plus a light global haze so the
    whole view is degraded. Streak y-positions advance with tick (running water)."""

    def __init__(self, n_beads=95, n_streaks=18, blur_sigma=10.0, haze=0.18, seed=1234):
        self.n_beads = int(n_beads)
        self.n_streaks = int(n_streaks)
        self.blur_sigma = float(blur_sigma)
        self.haze = float(haze)
        self.seed = int(seed)
        self.inited = False

    def _build(self, h, w):
        rng = np.random.RandomState(self.seed)
        self.h, self.w = h, w
        # static beads: (cx, cy, r)
        self.beads = [(rng.randint(0, w), rng.randint(0, h), rng.randint(5, 18))
                      for _ in range(self.n_beads)]
        # running streaks: (x, y0, speed px/tick, length, width)
        self.streaks = [(rng.randint(0, w), rng.randint(-h, h), rng.uniform(2.5, 7.5),
                         rng.randint(50, 200), rng.randint(5, 13))
                        for _ in range(self.n_streaks)]
        self.inited = True

    def _alpha(self, tick):
        h, w = self.h, self.w
        a = np.zeros((h, w), np.float32)
        for (cx, cy, r) in self.beads:
            cv2.circle(a, (cx, cy), r, 1.0, -1)
        for (x, y0, sp, L, wd) in self.streaks:
            y = int((y0 + sp * tick) % (h + L)) - L // 2   # run down, wrap around
            cv2.ellipse(a, (x, y), (wd, L), 0, 0, 360, 1.0, -1)
            cv2.line(a, (x, y - L), (x, y), 1.0, max(1, wd // 2))   # trailing rivulet
        return np.clip(cv2.GaussianBlur(a, (0, 0), 3.0), 0.0, 1.0)

    def apply(self, img, tick):
        if not self.inited:
            self._build(*img.shape[:2])
        a = self._alpha(tick)[..., None]
        rgb = img[..., :3].astype(np.float32)
        # streak smear: refraction is blurred MORE vertically (running water look)
        refr = cv2.GaussianBlur(rgb, (0, 0), self.blur_sigma)
        refr = cv2.GaussianBlur(refr, (3, 21), 0)
        refr = np.clip(refr * 1.2 + 32.0, 0, 255)
        out = rgb * (1.0 - a) + refr * a
        if self.haze > 0:                                  # light overall wet-glass haze
            hz = cv2.GaussianBlur(rgb, (0, 0), 4.0)
            out = out * (1.0 - self.haze) + hz * self.haze
        res = img.copy()
        res[..., :3] = np.clip(out, 0, 255).astype(np.uint8)
        return res


def degrade_image(img, tick, sotif, droplets):
    """Apply enabled image degradations (glare then droplets) in order."""
    g = sotif.get("glare", {})
    d = sotif.get("droplets", {})
    if g.get("enabled"):
        img = apply_glare(img, tick, g)
    if d.get("enabled") and droplets is not None:
        img = droplets.apply(img, tick)
    return img


# ----------------------------------------------------------------------------
# dynamics / weather (CARLA side)
# ----------------------------------------------------------------------------
def set_tire_friction(ego, value):
    """Reduce real tire grip (wet road). Affects accel AND braking AND lateral
    grip via CARLA physics -- and RSS does NOT know about it (RSS keeps its fixed
    dry-road brakeMax), which is the SOTIF gap under test."""
    pc = ego.get_physics_control()
    wheels = pc.wheels
    for wh in wheels:
        wh.tire_friction = float(value)
    pc.wheels = wheels
    ego.apply_physics_control(pc)
    return [round(wh.tire_friction, 3) for wh in ego.get_physics_control().wheels]


def cli_sotif(glare=None, droplets=False, friction=None, fog=None):
    """Build a sotif dict from CLI-style flags (used by main_runner/record_sotif to
    set a condition WITHOUT editing the config). Returns (dict, any_set)."""
    sot = {"glare": {"enabled": False}, "droplets": {"enabled": False},
           "friction": {"enabled": False}, "fog": {"enabled": False}}
    any_set = False
    if glare:
        s, e = (int(x) for x in str(glare).split(":"))
        sot["glare"] = {"enabled": True, "ticks": [s, e]}; any_set = True
    if droplets:
        sot["droplets"] = {"enabled": True}; any_set = True
    if friction is not None:
        sot["friction"] = {"enabled": True, "value": float(friction)}; any_set = True
    if fog is not None:
        sot["fog"] = {"enabled": True, "density": float(fog)}; any_set = True
    return sot, any_set


def set_fog(world, density=60.0, distance=15.0, falloff=1.0):
    """Reduced visibility (visual only; no friction change)."""
    w = world.get_weather()
    w.fog_density = float(density)
    w.fog_distance = float(distance)
    w.fog_falloff = float(falloff)
    world.set_weather(w)
    return {"fog_density": w.fog_density, "fog_distance": w.fog_distance}
