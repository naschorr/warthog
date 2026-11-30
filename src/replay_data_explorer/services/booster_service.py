from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Sequence

if TYPE_CHECKING:
    from src.replay_data_explorer.configuration.configuration_models import BoosterActivation


_STACK_MULTIPLIERS = (1.0, 0.6, 0.4, 0.2, 0.1)


@dataclass(frozen=True)
class EffectiveBooster:
    activation: BoosterActivation
    multiplier: float

    @property
    def effective_amount_percent(self) -> float:
        return self.activation.amount_percent * self.multiplier


class BoosterService:
    """Resolve recorded booster activations over replay time intervals."""

    def __init__(self, boosters: Sequence[BoosterActivation]):
        self._boosters = tuple(boosters)

    @property
    def first_activation_timestamp(self) -> datetime | None:
        if not self._boosters:
            return None
        return min(
            self._to_utc(booster.activation_timestamp)
            for booster in self._boosters
        )

    @staticmethod
    def _to_utc(timestamp: datetime) -> datetime:
        if timestamp.tzinfo is None:
            timestamp = timestamp.astimezone()
        return timestamp.astimezone(timezone.utc)

    def get_active_boosters(
        self,
        interval_start: datetime,
        interval_end: datetime,
        *,
        match_start_times: Sequence[datetime] = (),
    ) -> list[BoosterActivation]:
        interval_start = self._to_utc(interval_start)
        interval_end = self._to_utc(interval_end)
        if interval_end < interval_start:
            raise ValueError("Booster interval end must not precede its start")

        match_times = sorted(
            self._to_utc(match_start) for match_start in match_start_times
        )
        active_boosters = []

        for booster in self._boosters:
            activation = self._to_utc(booster.activation_timestamp)
            expiration = activation + timedelta(hours=booster.duration_hours)
            if activation > interval_end or expiration <= interval_start:
                continue

            match_count_before_activation = bisect_left(match_times, activation)
            match_count_before_interval = bisect_left(match_times, interval_start)
            matches_used = max(
                0, match_count_before_interval - match_count_before_activation
            )
            if matches_used < booster.duration_matches:
                active_boosters.append(booster)

        return active_boosters

    @staticmethod
    def calculate_effective_boosters(
        active_boosters: Sequence[BoosterActivation],
    ) -> list[EffectiveBooster]:
        grouped_boosters = defaultdict(list)
        for booster in active_boosters:
            grouped_boosters[(booster.type, booster.audience)].append(booster)

        effective_boosters = []
        for group_key in sorted(
            grouped_boosters, key=lambda key: (key[0].value, key[1].value)
        ):
            boosters_by_increasing_amount = sorted(
                grouped_boosters[group_key],
                key=lambda booster: (
                    booster.amount_percent,
                    BoosterService._to_utc(booster.activation_timestamp),
                ),
            )
            boosters_by_decreasing_amount = reversed(boosters_by_increasing_amount)
            for stack_rank, booster in enumerate(boosters_by_decreasing_amount):
                multiplier = _STACK_MULTIPLIERS[
                    min(stack_rank, len(_STACK_MULTIPLIERS) - 1)
                ]
                effective_boosters.append(
                    EffectiveBooster(booster, multiplier)
                )

        return effective_boosters

    @classmethod
    def get_booster_state_label(
        cls, active_boosters: Sequence[BoosterActivation]
    ) -> str:
        effective_boosters = cls.calculate_effective_boosters(active_boosters)
        if not effective_boosters:
            return "No booster"

        grouped_labels = defaultdict(list)
        for effective_booster in effective_boosters:
            activation = effective_booster.activation
            booster_type = (
                "Research"
                if activation.type.value == "research"
                else "Silver Lions"
            )
            label = f"{activation.amount_percent}%"
            if effective_booster.multiplier < 1:
                label += f" -> {effective_booster.effective_amount_percent:g}%"
            grouped_labels[(booster_type, activation.audience.value)].append(label)

        return " | ".join(
            f"{booster_type} ({audience}): {', '.join(labels)}"
            for (booster_type, audience), labels in sorted(grouped_labels.items())
        )
