"""Lightweight scenario base (NOT srunner.BasicScenario).

Deliberately does not use ScenarioManager / py_trees / CarlaDataProvider / GameTime.
The runner owns the synchronous tick loop and the ego agent; a scenario only owns its
NPC actors, their per-tick behaviour, the (distance-based) trigger, and cleanup. This
keeps the deterministic manual-tick design from Step A and leaves room for the RSS
supervisor to inject ego control later.
"""

import math
from abc import ABC, abstractmethod

import carla


def forward_velocity(actor, speed_ms):
    f = actor.get_transform().get_forward_vector()
    return carla.Vector3D(f.x * speed_ms, f.y * speed_ms, 0.0)


class BaseScenario(ABC):
    def __init__(self, world, cfg):
        self.world = world
        self.cfg = cfg
        self.common = cfg.common      # shared fields (town, spawn_index, ego_blueprint, ...)
        self.params = cfg.params      # scenario-specific free-form dict
        self.ego = None
        self.npcs = []
        self._ref = None          # reference location for distance trigger
        self.trigger_tick = None

    @abstractmethod
    def _initialize_actors(self):
        """Spawn ego + NPC actors at fixed transforms. Set self.ego and self.npcs.
        Returns the ego actor (the runner attaches sensors / drives it)."""

    @abstractmethod
    def update(self, tick, world):
        """Per-tick NPC control. Called once per tick BEFORE world.tick()."""

    def start(self):
        """Optional: set initial NPC velocities, called once after warm-up."""

    # --- D.5b metrics hooks (read-only, no side effects) ----------------------
    def extra_scalar_metrics(self):
        """Per-tick scenario-specific scalar metrics, logged as extra columns.
        Reads self.ego / self.npcs. Default: none."""
        return {}

    def extra_events(self, tick):
        """Per-tick scenario events. Each: {"name": str, "tick": int, "data": dict}.
        Default: none. (Step E: the RSS supervisor can register ACCEPT/REJECT
        transitions here without touching scenarios.)"""
        return []

    def is_triggered(self, ego_location):
        """Distance-based trigger: True once ego has travelled trigger_distance_m
        from its first observed (post-warm-up) location."""
        if self._ref is None:
            self._ref = ego_location
        return math.hypot(ego_location.x - self._ref.x,
                          ego_location.y - self._ref.y) >= self.common.trigger_distance_m

    def cleanup(self):
        for a in self.npcs:
            try:
                a.destroy()
            except Exception:
                pass
        if self.ego is not None:
            try:
                self.ego.destroy()
            except Exception:
                pass
        self.npcs = []
        self.ego = None
