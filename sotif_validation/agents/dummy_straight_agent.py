"""Dummy straight-driving agent for Step A intervention testing.

Drives the ego straight at a constant throttle so that a hazard (lead vehicle
hard brake) is NOT avoided by the agent itself. This forces the safety layer to
be the only thing that can prevent a collision, producing a clean REJECT signal
once the RSS supervisor is wired in (later step).

An external signal (supervisor REJECT / fallback) can override the output via
set_override(); this is the only hook the supervisor needs.
"""

import carla


class DummyStraightAgent:
    def __init__(self, throttle=0.5):
        self._throttle = float(throttle)
        self._override = None  # carla.VehicleControl or None

    def set_override(self, control):
        """Supervisor/fallback injects a control that replaces the straight drive."""
        self._override = control

    def clear_override(self):
        self._override = None

    def run_step(self, input_data=None, tick=None):
        # input_data/tick kept for interface parity with SimlingoAgent (ignored here).
        if self._override is not None:
            return self._override
        return carla.VehicleControl(throttle=self._throttle, steer=0.0, brake=0.0)
