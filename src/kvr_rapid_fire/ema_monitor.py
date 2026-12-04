from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Any


@dataclass
class _PreviousPrice:
    mid: float
    ema_values: dict[str, float]


@dataclass
class _ReactionState:
    phase: str = "IDLE"
    origin_side: str | None = None
    confirmation_count: int = 0
    touch_count: int = 0
    was_in_touch_band: bool = False
    far_count: int = 0
    reaction: str = "NONE"
    reaction_direction: str = "NONE"


class EMATouchMonitor:
    """Observe quote/EMA interactions and conservatively classify reactions.

    The monitor samples the latest broker quote on each scanner cycle. It is
    diagnostic telemetry, not tick-by-tick market depth and not an entry signal.
    EMA levels are calculated from completed M1 candles.
    """

    PERIODS = ("ema9", "ema21", "ema50")

    def __init__(
        self,
        *,
        proximity_atr_fraction: float = 0.15,
        touch_atr_fraction: float = 0.03,
        reaction_atr_fraction: float = 0.10,
        reset_atr_fraction: float = 0.30,
        confirmations_required: int = 2,
    ) -> None:
        if not 0 < touch_atr_fraction <= proximity_atr_fraction:
            raise ValueError("EMA touch tolerance must be positive and <= proximity")
        if not touch_atr_fraction < reaction_atr_fraction < reset_atr_fraction:
            raise ValueError("EMA reaction/reset distances must be ordered")
        if confirmations_required < 1:
            raise ValueError("EMA reaction confirmation count must be positive")
        self.proximity_atr_fraction = proximity_atr_fraction
        self.touch_atr_fraction = touch_atr_fraction
        self.reaction_atr_fraction = reaction_atr_fraction
        self.reset_atr_fraction = reset_atr_fraction
        self.confirmations_required = confirmations_required
        self._previous: dict[str, _PreviousPrice] = {}
        self._reactions: dict[str, _ReactionState] = {}

    def _update_reaction(
        self, key: str, event: str, distance: float, atr_value: float,
        tolerance: float, previous_side: str | None,
    ) -> dict[str, Any]:
        state = self._reactions.setdefault(key, _ReactionState())
        reaction_distance = max(tolerance * 2.0, atr_value * self.reaction_atr_fraction)
        reset_distance = atr_value * self.reset_atr_fraction
        in_touch_band = event == "TOUCH"

        if state.phase == "IDLE" and (in_touch_band or event in {"CROSS_UP", "CROSS_DOWN"}):
            side = previous_side or ("ABOVE" if distance >= 0 else "BELOW")
            state.phase = "WATCHING"
            state.origin_side = side
            state.confirmation_count = 0
            state.touch_count = 1
            state.far_count = 0
            state.reaction = "PENDING"
            state.reaction_direction = "NONE"
        elif state.phase == "WATCHING":
            if in_touch_band and not state.was_in_touch_band:
                state.touch_count += 1
            signed_distance = distance if state.origin_side == "ABOVE" else -distance
            if signed_distance >= reaction_distance:
                state.confirmation_count += 1
                if state.confirmation_count >= self.confirmations_required:
                    state.phase = "RESOLVED"
                    state.reaction = "REJECTION_CONFIRMED"
                    state.reaction_direction = "UP" if state.origin_side == "ABOVE" else "DOWN"
                    state.confirmation_count = 0
            elif signed_distance <= -reaction_distance:
                state.confirmation_count += 1
                if state.confirmation_count >= self.confirmations_required:
                    state.phase = "PENETRATED"
                    state.reaction = "PENETRATION_CONFIRMED"
                    state.reaction_direction = "DOWN" if state.origin_side == "ABOVE" else "UP"
                    state.confirmation_count = 0
            else:
                state.confirmation_count = 0
        elif state.phase == "PENETRATED":
            reclaimed_distance = distance if state.origin_side == "ABOVE" else -distance
            if reclaimed_distance >= reaction_distance:
                state.confirmation_count += 1
                if state.confirmation_count >= self.confirmations_required:
                    state.phase = "RESOLVED"
                    state.reaction = "RECLAIM_CONFIRMED"
                    state.reaction_direction = "UP" if state.origin_side == "ABOVE" else "DOWN"
                    state.confirmation_count = 0
            else:
                state.confirmation_count = 0
        elif state.phase == "RESOLVED":
            if abs(distance) >= reset_distance:
                state.far_count += 1
                if state.far_count >= self.confirmations_required:
                    state.phase = "IDLE"
                    state.origin_side = None
                    state.confirmation_count = 0
                    state.touch_count = 0
                    state.far_count = 0
                    state.reaction = "NONE"
                    state.reaction_direction = "NONE"
            else:
                state.far_count = 0

        state.was_in_touch_band = in_touch_band
        return {
            "reaction_state": state.reaction,
            "reaction_phase": state.phase,
            "reaction_direction": state.reaction_direction,
            "touch_count": state.touch_count,
            "origin_side": state.origin_side or "UNKNOWN",
            "confirmation_count": state.confirmation_count,
            "absorption_assessment": "UNAVAILABLE_QUOTE_ONLY",
        }

    def update(
        self, symbol: str, tick: dict[str, Any], ema_values: dict[str, float],
        atr_value: float, tick_size: float,
    ) -> list[dict[str, Any]]:
        bid, ask = float(tick.get("bid") or 0), float(tick.get("ask") or 0)
        if (
            not symbol or not isfinite(bid) or not isfinite(ask) or bid <= 0
            or ask <= bid or not isfinite(atr_value) or atr_value <= 0
            or not isfinite(tick_size) or tick_size <= 0
        ):
            return []
        mid = (bid + ask) / 2.0
        tolerance = max(2.0 * tick_size, atr_value * self.touch_atr_fraction)
        proximity = max(tolerance, atr_value * self.proximity_atr_fraction)
        previous = self._previous.get(symbol)
        observations: list[dict[str, Any]] = []
        for period in self.PERIODS:
            level = float(ema_values.get(period, 0.0))
            if not isfinite(level) or level <= 0:
                continue
            distance = mid - level
            absolute_distance = abs(distance)
            previous_level = previous.ema_values.get(period) if previous else None
            key = f"{symbol}:{period}"
            level_changed = (
                previous_level is not None
                and abs(level - previous_level) > max(tick_size * 0.5, 1e-12)
            )
            crossed_up = (
                not level_changed
                and previous is not None and previous_level is not None
                and previous.mid <= previous_level and mid > level
            )
            crossed_down = (
                not level_changed
                and previous is not None and previous_level is not None
                and previous.mid >= previous_level and mid < level
            )
            spread_touches = bid <= level + tolerance and ask >= level - tolerance
            if level_changed:
                event = "EMA_LEVEL_UPDATE"
                # A moving reference level is not a price touch or crossing.
                # Clear the old episode so a new, stable level starts afresh.
                self._reactions[key] = _ReactionState()
                reaction = {
                    "reaction_state": "NONE",
                    "reaction_phase": "IDLE",
                    "reaction_direction": "NONE",
                    "touch_count": 0,
                    "origin_side": "UNKNOWN",
                    "confirmation_count": 0,
                    "absorption_assessment": "UNAVAILABLE_QUOTE_ONLY",
                }
            else:
                if crossed_up:
                    event = "CROSS_UP"
                elif crossed_down:
                    event = "CROSS_DOWN"
                elif absolute_distance <= tolerance or spread_touches:
                    event = "TOUCH"
                elif absolute_distance <= proximity:
                    event = "APPROACH"
                else:
                    event = "CLEAR"
                previous_side = None
                if previous is not None and previous_level is not None:
                    previous_distance = previous.mid - previous_level
                    previous_side = "ABOVE" if previous_distance >= 0 else "BELOW"
                reaction = self._update_reaction(
                    key, event, distance, atr_value, tolerance, previous_side,
                )
            observations.append({
                "ema": period.upper(),
                "level": level,
                "price_mid": mid,
                "distance": distance,
                "distance_atr": distance / atr_value,
                "event": event,
                "side": "ABOVE" if distance > 0 else "BELOW" if distance < 0 else "AT",
                "touch_tolerance": tolerance,
                **reaction,
            })
        self._previous[symbol] = _PreviousPrice(mid, {
            key: float(ema_values[key]) for key in self.PERIODS
            if key in ema_values and isfinite(float(ema_values[key]))
        })
        return observations
