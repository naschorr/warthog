from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Optional, Sequence

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from pandas.io.formats.style import Styler

from src.replay_data_explorer.configuration.configuration_models import (
    TransactionModel,
    TransactionPremiumAccount,
)
from src.replay_data_explorer.configuration.graph_configuration import (
    PLOTLY_CONCLUSION_COLORS,
    PLOTLY_SINGLE_COLOR,
    PLOTLY_TRANSACTION_COLORS,
    PLOTLY_TRANSACTION_DISPLAY,
)
from src.replay_data_explorer.common.utilities import hex_to_rgba
from src.replay_data_explorer.graphs.boosters.booster_performance_shared import (
    _count_deaths,
    _count_kills,
)
from src.replay_data_explorer.graphs.initialization import (
    ensure_visible_plot_title,
    get_br_limited_graph_data,
    get_graph_width,
    title_builder,
)

TransactionMetric = Literal["score", "kd_ratio", "win_rate", "br_delta"]

_METRICS = {
    "score": {
        "name": "Score",
        "column": "_score",
        "summary": "Median score",
        "change": "Median score difference",
        "axis": "Score",
        "win_rate": False,
    },
    "kd_ratio": {
        "name": "K/D",
        "column": "_kd_ratio",
        "summary": "Median K/D",
        "change": "Median K/D difference",
        "axis": "Kills / deaths",
        "win_rate": False,
    },
    "win_rate": {
        "name": "Win Rate",
        "column": "_rolling_win_rate",
        "summary": "Win rate (%)",
        "change": "Win-rate difference (pp)",
        "axis": "Win rate (%)",
        "win_rate": True,
    },
    "br_delta": {
        "name": "BR Delta",
        "column": "_rolling_br_delta",
        "summary": "Median BR delta (normalized)",
        "change": "Median BR-delta difference",
        "axis": "Battle Rating Delta (Normalized)",
        "win_rate": False,
    },
}

_ROLLING_WINDOW = 5

_COMPARISON_COLUMNS = [
    "Transaction",
    "Flavor",
    "Activation",
    "Timestamp",
    "Comparison",
    "Baseline window",
    "Comparison window",
    "Baseline matches",
    "Comparison matches",
    "Baseline outcome",
    "Comparison outcome",
    "Difference",
    "CI lower",
    "CI upper",
    "95% CI",
    "Positive support",
    "Negative support",
    "Direction support",
    "Status",
]


@dataclass
class _PremiumAccountPeriod:
    start: pd.Timestamp
    duration_days: int
    transactions: list[tuple[int, TransactionPremiumAccount]]

    @property
    def end(self) -> pd.Timestamp:
        return self.start + pd.Timedelta(days=self.duration_days)


@dataclass(frozen=True)
class _TransactionComparisonEvent:
    timestamp: pd.Timestamp
    order: int
    transaction: TransactionModel
    label: str
    premium_period: Optional[_PremiumAccountPeriod] = None


def _format_analysis_number(value: float) -> str:
    formatted = f"{value:.3g}"
    if "e" not in formatted.lower():
        return formatted
    return format(Decimal(formatted), "f")


def _utc_timestamp(value: object) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        return timestamp.tz_localize("UTC")
    return timestamp.tz_convert("UTC")


def _prepare_performance_data(
    player_performance_df: pd.DataFrame,
) -> pd.DataFrame:
    required_columns = (
        "start_time",
        "status",
        "player.score",
        "player.kills",
        "player.deaths",
        "battle_rating",
        "player.battle_rating",
        "player.battle_rating_delta",
    )
    missing_columns = [
        column for column in required_columns if column not in player_performance_df
    ]
    if missing_columns:
        raise ValueError(
            f"Player performance data is missing required columns: {missing_columns}"
        )

    graph_df = player_performance_df.copy()
    graph_df["_start_time"] = pd.to_datetime(
        graph_df["start_time"], errors="coerce", utc=True
    )
    graph_df = (
        graph_df.loc[graph_df["_start_time"].notna()]
        .sort_values("_start_time", kind="stable")
        .reset_index(drop=True)
    )
    graph_df["_score"] = pd.to_numeric(graph_df["player.score"], errors="coerce")
    graph_df["_kills"] = graph_df["player.kills"].map(_count_kills)
    graph_df["_deaths"] = graph_df["player.deaths"].map(_count_deaths)
    graph_df["_kd_ratio"] = graph_df["_kills"].astype(float)
    has_deaths = graph_df["_deaths"] > 0
    graph_df.loc[has_deaths, "_kd_ratio"] = (
        graph_df.loc[has_deaths, "_kills"] / graph_df.loc[has_deaths, "_deaths"]
    )
    graph_df["_rolling_win_rate"] = (
        graph_df["status"]
        .eq("success")
        .astype(float)
        .rolling(_ROLLING_WINDOW, min_periods=1)
        .mean()
        .mul(100)
    )

    br_df, _ = get_br_limited_graph_data(
        graph_df,
        ["start_time"],
        battle_rating_column="player.battle_rating",
        require_valid_br_delta=True,
    )
    graph_df["_br_delta"] = np.nan
    graph_df.loc[br_df.index, "_br_delta"] = (
        pd.to_numeric(br_df["player.battle_rating_delta"], errors="coerce") + 0.5
    ).clip(-0.5, 0.5)
    graph_df["_rolling_br_delta"] = np.nan
    valid_br_indices = graph_df.index[graph_df["_br_delta"].notna()]
    graph_df.loc[valid_br_indices, "_rolling_br_delta"] = (
        graph_df.loc[valid_br_indices, "_br_delta"]
        .rolling(_ROLLING_WINDOW, min_periods=1)
        .mean()
    )
    return graph_df


def _event_label(
    transaction: TransactionModel,
    timestamp: pd.Timestamp,
    duplicate_count: int,
) -> str:
    display_name = PLOTLY_TRANSACTION_DISPLAY[transaction.flavor.value]
    label = (
        f"{display_name} ({transaction.activation.value}) "
        f"- {timestamp.strftime('%Y-%m-%d')}"
    )
    if isinstance(transaction, TransactionPremiumAccount):
        label += f" ({transaction.duration_days}d)"
    if duplicate_count > 1:
        label += f" #{duplicate_count}"
    return label


def _transaction_window_days(
    transaction: TransactionModel,
    event_window_days: int,
) -> int:
    if not isinstance(transaction, TransactionPremiumAccount):
        return event_window_days
    if transaction.duration_days <= 0:
        raise ValueError("Premium account duration_days must be greater than zero")
    return transaction.duration_days


def _transaction_comparison_windows(
    transaction: TransactionModel,
    timestamp: pd.Timestamp,
    event_window_days: int,
    *,
    active_duration_days: Optional[int] = None,
) -> tuple[dict[str, tuple[pd.Timestamp, pd.Timestamp]], dict[str, str]]:
    event_window = pd.Timedelta(days=event_window_days)
    if not isinstance(transaction, TransactionPremiumAccount):
        return (
            {
                "Before": (timestamp - event_window, timestamp),
                "After": (timestamp, timestamp + event_window),
            },
            {
                "Before": f"{event_window_days} days before transaction",
                "After": f"{event_window_days} days after transaction",
            },
        )

    active_days = (
        _transaction_window_days(transaction, event_window_days)
        if active_duration_days is None
        else active_duration_days
    )
    active_end = timestamp + pd.Timedelta(days=active_days)
    return (
        {
            "Before": (timestamp - event_window, timestamp),
            "During": (timestamp, active_end),
            "After": (active_end, active_end + event_window),
        },
        {
            "Before": f"{event_window_days} days before Premium Account",
            "During": f"Premium Account active ({active_days} days)",
            "After": f"{event_window_days} days after Premium Account",
        },
    )


def _merge_premium_account_periods(
    transactions: Sequence[TransactionModel],
    event_window_days: int,
) -> list[_PremiumAccountPeriod]:
    premium_transactions = sorted(
        (
            (index, transaction)
            for index, transaction in enumerate(transactions)
            if isinstance(transaction, TransactionPremiumAccount)
        ),
        key=lambda item: (_utc_timestamp(item[1].timestamp), item[0]),
    )
    periods: list[_PremiumAccountPeriod] = []
    for index, transaction in premium_transactions:
        timestamp = _utc_timestamp(transaction.timestamp)
        duration_days = _transaction_window_days(
            transaction,
            event_window_days,
        )
        if periods and timestamp <= periods[-1].end:
            period = periods[-1]
            period.duration_days += duration_days
            period.transactions.append((index, transaction))
        else:
            periods.append(
                _PremiumAccountPeriod(
                    start=timestamp,
                    duration_days=duration_days,
                    transactions=[(index, transaction)],
                )
            )
    return periods


def _premium_account_period_label(period: _PremiumAccountPeriod) -> str:
    first_transaction = period.transactions[0][1]
    if len(period.transactions) == 1:
        return _event_label(first_transaction, period.start, 1)
    return (
        "Premium Account combined "
        f"({len(period.transactions)} transactions, "
        f"{period.duration_days}d total) - "
        f"{period.start.strftime('%Y-%m-%d')}"
    )


def _transaction_comparison_events(
    transactions: Sequence[TransactionModel],
    event_window_days: int,
) -> list[_TransactionComparisonEvent]:
    duplicate_counts: defaultdict[tuple[str, str, str], int] = defaultdict(int)
    events = []
    for index, transaction in enumerate(transactions):
        if isinstance(transaction, TransactionPremiumAccount):
            continue
        timestamp = _utc_timestamp(transaction.timestamp)
        duplicate_key = (
            transaction.flavor.value,
            transaction.activation.value,
            timestamp.strftime("%Y-%m-%d"),
        )
        duplicate_counts[duplicate_key] += 1
        label = _event_label(
            transaction,
            timestamp,
            duplicate_counts[duplicate_key],
        )
        events.append(
            _TransactionComparisonEvent(
                timestamp=timestamp,
                order=index,
                transaction=transaction,
                label=label,
            )
        )

    for period in _merge_premium_account_periods(
        transactions,
        event_window_days,
    ):
        first_index, first_transaction = period.transactions[0]
        events.append(
            _TransactionComparisonEvent(
                timestamp=period.start,
                order=first_index,
                transaction=first_transaction,
                label=_premium_account_period_label(period),
                premium_period=period,
            )
        )
    return sorted(events, key=lambda event: (event.timestamp, event.order))


def _transaction_color(flavor: str, opacity: float) -> str:
    color = PLOTLY_TRANSACTION_COLORS.get(flavor, "#FF8C00")
    red, green, blue = (int(color[index : index + 2], 16) for index in (1, 3, 5))
    return f"rgba({red},{green},{blue},{opacity:.3f})"


def _get_window_outcomes(
    graph_df: pd.DataFrame,
    metric: TransactionMetric,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> np.ndarray:
    window_df = graph_df.loc[
        graph_df["_start_time"].ge(start) & graph_df["_start_time"].lt(end)
    ]
    if metric == "score":
        values = window_df["_score"]
    elif metric == "kd_ratio":
        values = window_df["_kd_ratio"]
    elif metric == "win_rate":
        values = window_df.loc[
            window_df["status"].isin(["success", "fail"]), "status"
        ].eq("success")
    else:
        values = window_df["_br_delta"]
    return pd.to_numeric(values, errors="coerce").dropna().to_numpy(dtype=float)


def _summarize_window(outcomes: np.ndarray, metric: TransactionMetric) -> float:
    if not len(outcomes):
        return float("nan")
    statistic = np.mean if _METRICS[metric]["win_rate"] else np.median
    scale = 100.0 if _METRICS[metric]["win_rate"] else 1.0
    return float(statistic(outcomes) * scale)


def _bootstrap_difference(
    before: np.ndarray,
    comparison: np.ndarray,
    metric: TransactionMetric,
    rng: np.random.Generator,
    resamples: int,
) -> tuple[float, float, float, float]:
    statistic = np.mean if _METRICS[metric]["win_rate"] else np.median
    scale = 100.0 if _METRICS[metric]["win_rate"] else 1.0
    differences = np.fromiter(
        (
            (
                statistic(rng.choice(comparison, size=len(comparison), replace=True))
                - statistic(rng.choice(before, size=len(before), replace=True))
            )
            * scale
            for _ in range(resamples)
        ),
        dtype=float,
        count=resamples,
    )
    lower, upper = np.percentile(differences, [2.5, 97.5])
    positive_support = float(np.mean(differences > 0))
    negative_support = float(np.mean(differences < 0))
    return float(lower), float(upper), positive_support, negative_support


def _bootstrap_direction_status(
    positive_support: float,
    negative_support: float,
) -> str:
    if positive_support >= 0.975:
        return "Strong increase"
    if negative_support >= 0.975:
        return "Strong decrease"
    if positive_support >= 0.80:
        return "Mostly increase"
    if negative_support >= 0.80:
        return "Mostly decrease"
    if positive_support >= 0.65:
        return "Leaning increase"
    if negative_support >= 0.65:
        return "Leaning decrease"
    return "Uncertain"


def prepare_transaction_comparisons(
    player_performance_df: pd.DataFrame,
    transactions: Sequence[TransactionModel],
    *,
    event_window_days: int = 7,
    minimum_matches_per_window: int = 5,
    bootstrap_resamples: int = 1000,
) -> dict[str, pd.DataFrame]:
    """Compare one-time events before/after and Premium Account before/during/after."""
    if event_window_days <= 0:
        raise ValueError("event_window_days must be greater than zero")
    if minimum_matches_per_window <= 0:
        raise ValueError("minimum_matches_per_window must be greater than zero")
    if bootstrap_resamples <= 0:
        raise ValueError("bootstrap_resamples must be greater than zero")

    graph_df = _prepare_performance_data(player_performance_df)
    events = _transaction_comparison_events(transactions, event_window_days)
    comparisons: dict[str, list[dict]] = {metric: [] for metric in _METRICS}

    for event_index, event in enumerate(events):
        transaction = event.transaction
        timestamp = event.timestamp
        label = event.label
        flavor = transaction.flavor.value
        activation = transaction.activation.value
        active_duration_days = None
        if event.premium_period is not None:
            period_transactions = [
                item for _, item in event.premium_period.transactions
            ]
            activation = " + ".join(
                dict.fromkeys(item.activation.value for item in period_transactions)
            )
            active_duration_days = event.premium_period.duration_days

        periods, window_labels = _transaction_comparison_windows(
            transaction,
            timestamp,
            event_window_days,
            active_duration_days=active_duration_days,
        )
        period_outcomes = {
            phase: {
                metric: _get_window_outcomes(graph_df, metric, start, end)
                for metric in _METRICS
            }
            for phase, (start, end) in periods.items()
        }
        comparison_pairs = (
            [("Before", "During"), ("During", "After")]
            if event.premium_period is not None
            else [("Before", "After")]
        )

        for metric_index, metric in enumerate(_METRICS):
            for pair_index, (baseline_phase, comparison_phase) in enumerate(
                comparison_pairs
            ):
                baseline = period_outcomes[baseline_phase][metric]
                comparison = period_outcomes[comparison_phase][metric]
                baseline_value = _summarize_window(baseline, metric)
                comparison_value = _summarize_window(comparison, metric)
                enough_matches = (
                    len(baseline) >= minimum_matches_per_window
                    and len(comparison) >= minimum_matches_per_window
                )
                difference = (
                    comparison_value - baseline_value
                    if np.isfinite(baseline_value) and np.isfinite(comparison_value)
                    else float("nan")
                )
                if enough_matches:
                    rng = np.random.default_rng(
                        20261212
                        + event_index * len(_METRICS) * 2
                        + metric_index * 2
                        + pair_index
                    )
                    (
                        ci_lower,
                        ci_upper,
                        positive_support,
                        negative_support,
                    ) = _bootstrap_difference(
                        baseline,
                        comparison,
                        metric,
                        rng,
                        bootstrap_resamples,
                    )
                    confidence_interval = (
                        f"{_format_analysis_number(ci_lower)} to "
                        f"{_format_analysis_number(ci_upper)}"
                    )
                    direction_support = max(positive_support, negative_support)
                    status = _bootstrap_direction_status(
                        positive_support,
                        negative_support,
                    )
                else:
                    ci_lower = float("nan")
                    ci_upper = float("nan")
                    positive_support = float("nan")
                    negative_support = float("nan")
                    direction_support = float("nan")
                    confidence_interval = (
                        "Not estimated: fewer than "
                        f"{minimum_matches_per_window} matches in one or both windows"
                    )
                    status = "Insufficient matches"

                comparisons[metric].append(
                    {
                        "Transaction": label,
                        "Flavor": flavor,
                        "Activation": activation,
                        "Timestamp": timestamp,
                        "Comparison": f"{baseline_phase} vs {comparison_phase}",
                        "Baseline window": window_labels[baseline_phase],
                        "Comparison window": window_labels[comparison_phase],
                        "Baseline matches": len(baseline),
                        "Comparison matches": len(comparison),
                        "Baseline outcome": baseline_value,
                        "Comparison outcome": comparison_value,
                        "Difference": difference,
                        "CI lower": ci_lower,
                        "CI upper": ci_upper,
                        "95% CI": confidence_interval,
                        "Positive support": positive_support,
                        "Negative support": negative_support,
                        "Direction support": direction_support,
                        "Status": status,
                    }
                )

    return {
        metric: pd.DataFrame(rows, columns=_COMPARISON_COLUMNS)
        for metric, rows in comparisons.items()
    }


def aggregate_transaction_comparisons_by_type(
    comparisons: pd.DataFrame,
    metric: TransactionMetric,
) -> pd.DataFrame:
    """Average eligible event-level outcomes by type, activation, and phase."""
    if metric not in _METRICS:
        raise ValueError(f"Unsupported transaction analysis metric: {metric}")

    summary_rows = []
    group_columns = ["Flavor", "Comparison"]
    for (flavor, comparison_type), events in comparisons.groupby(
        group_columns,
        sort=False,
        dropna=False,
    ):
        activation_types = []
        for activation in events["Activation"].dropna().astype(str):
            for activation_type in activation.split(" + "):
                if activation_type not in activation_types:
                    activation_types.append(activation_type)

        included = events.loc[events["Status"] != "Insufficient matches"]
        event_count = len(events)
        included_count = len(included)
        mean_positive_support = included["Positive support"].mean()
        mean_negative_support = included["Negative support"].mean()

        if included_count == 0:
            direction_support = float("nan")
            status = "Insufficient matches"
        else:
            direction_support = max(
                mean_positive_support,
                mean_negative_support,
            )
            status = (
                "Single comparison"
                if included_count == 1
                else _bootstrap_direction_status(
                    mean_positive_support,
                    mean_negative_support,
                )
            )

        summary_rows.append(
            {
                "Transaction type": PLOTLY_TRANSACTION_DISPLAY.get(
                    flavor,
                    flavor.replace("_", " ").title(),
                ),
                "Activation types": " + ".join(activation_types),
                "Comparison": comparison_type,
                "Event comparisons": event_count,
                "Included comparisons": included_count,
                "Mean baseline outcome": included["Baseline outcome"].mean(),
                "Mean comparison outcome": included["Comparison outcome"].mean(),
                "Mean difference": included["Difference"].mean(),
                "Direction support": direction_support,
                "Status": status,
            }
        )

    return pd.DataFrame(
        summary_rows,
        columns=[
            "Transaction type",
            "Activation types",
            "Comparison",
            "Event comparisons",
            "Included comparisons",
            "Mean baseline outcome",
            "Mean comparison outcome",
            "Mean difference",
            "Direction support",
            "Status",
        ],
    )


def format_transaction_comparison_table(
    comparisons: pd.DataFrame,
    metric: TransactionMetric,
) -> pd.DataFrame:
    """Return readable pairwise phase comparisons for each transaction."""
    if metric not in _METRICS:
        raise ValueError(f"Unsupported transaction analysis metric: {metric}")

    metric_name = _METRICS[metric]["summary"]
    change_name = _METRICS[metric]["change"]
    ci_name = (
        "95% CI (pp)"
        if _METRICS[metric]["win_rate"]
        else f"95% CI for {change_name.lower()}"
    )
    table = comparisons[
        [
            "Transaction",
            "Activation",
            "Comparison",
            "Baseline window",
            "Comparison window",
            "Baseline matches",
            "Comparison matches",
            "Baseline outcome",
            "Comparison outcome",
            "Difference",
            "95% CI",
            "Direction support",
            "Status",
        ]
    ].rename(
        columns={
            "Baseline outcome": f"Baseline {metric_name.lower()}",
            "Comparison outcome": f"Comparison {metric_name.lower()}",
            "Difference": change_name,
            "95% CI": ci_name,
        }
    )
    return table


def _transaction_status_colors() -> dict[str, str]:
    good = PLOTLY_CONCLUSION_COLORS["good"]
    neutral = PLOTLY_CONCLUSION_COLORS["neutral"]
    bad = PLOTLY_CONCLUSION_COLORS["bad"]
    return {
        "Strong increase": hex_to_rgba(good, 0.65),
        "Mostly increase": hex_to_rgba(good, 0.35),
        "Leaning increase": hex_to_rgba(good, 0.18),
        "Strong decrease": hex_to_rgba(bad, 0.65),
        "Mostly decrease": hex_to_rgba(bad, 0.35),
        "Leaning decrease": hex_to_rgba(bad, 0.18),
        "Uncertain": hex_to_rgba(neutral, 0.12),
        "Single comparison": hex_to_rgba(neutral, 0.08),
        "Insufficient matches": hex_to_rgba(neutral, 0.08),
    }


def style_transaction_comparison_table(
    comparisons: pd.DataFrame,
    metric: TransactionMetric,
) -> Styler:
    """Shade differences by the bootstrap support for their direction."""
    table = format_transaction_comparison_table(comparisons, metric)
    difference_column = _METRICS[metric]["change"]
    styles = pd.DataFrame("", index=table.index, columns=table.columns)
    difference_column_index = table.columns.get_loc(difference_column)
    status_colors = _transaction_status_colors()
    for position, (_, comparison) in enumerate(comparisons.iterrows()):
        color = status_colors.get(
            comparison["Status"],
            status_colors["Uncertain"],
        )
        styles.iat[position, difference_column_index] = (
            f"background-color: {color}"
        )

    caption = (
        "Status and color use bootstrap direction support: Strong >=97.5%, "
        "Mostly >=80%, Leaning >=65%, otherwise Uncertain. Darker shades indicate "
        "more support. Direction support is the share of resampled differences "
        "in the more-supported direction, not causal certainty."
    )
    if metric == "br_delta":
        caption += (
            " BR delta describes matchmaker position (more positive means more "
            "downtier), not player performance."
        )
    else:
        caption += " Higher values indicate better observed performance."

    metric_name = _METRICS[metric]["summary"].lower()
    formatters = {
        f"Baseline {metric_name}": _format_analysis_number,
        f"Comparison {metric_name}": _format_analysis_number,
        difference_column: _format_analysis_number,
        "Direction support": lambda value: (
            f"{_format_analysis_number(value * 100)}%"
        ),
    }
    return (
        table.style.apply(lambda _: styles, axis=None)
        .format(formatters, na_rep="n/a")
        .set_caption(caption)
    )


def style_transaction_type_average_table(
    averages: pd.DataFrame,
    metric: TransactionMetric,
) -> Styler:
    """Style average results grouped by transaction type."""
    if metric not in _METRICS:
        raise ValueError(f"Unsupported transaction analysis metric: {metric}")

    difference_column = "Mean difference"
    styles = pd.DataFrame("", index=averages.index, columns=averages.columns)
    difference_column_index = averages.columns.get_loc(difference_column)
    status_colors = _transaction_status_colors()
    for position, (_, comparison) in enumerate(averages.iterrows()):
        color = status_colors.get(
            comparison["Status"],
            status_colors["Uncertain"],
        )
        styles.iat[position, difference_column_index] = (
            f"background-color: {color}"
        )

    caption = (
        "Grouped by transaction flavor and comparison phase; activation types "
        "are combined and listed for context. Means are averages of event-level "
        "estimates with sufficient matches. Direction support is averaged "
        "across those events, not a pooled confidence interval."
    )
    if metric == "br_delta":
        caption += (
            " BR delta describes matchmaker position (more positive means more "
            "downtier), not player performance."
        )
    else:
        caption += " Higher outcomes indicate better observed performance."

    formatters = {
        "Mean baseline outcome": _format_analysis_number,
        "Mean comparison outcome": _format_analysis_number,
        difference_column: _format_analysis_number,
        "Direction support": lambda value: (
            f"{_format_analysis_number(value * 100)}%"
        ),
    }
    return (
        averages.style.apply(lambda _: styles, axis=None)
        .format(formatters, na_rep="n/a")
        .set_caption(caption)
    )


@ensure_visible_plot_title
def create_transaction_performance_figure(
    player_performance_df: pd.DataFrame,
    transactions: Sequence[TransactionModel],
    metric: TransactionMetric,
    *,
    player_name: Optional[str] = None,
    country_filters: Optional[list] = None,
    event_window_days: int = 7,
) -> go.Figure:
    """Plot a player metric over time with transaction comparison windows."""
    if metric not in _METRICS:
        raise ValueError(f"Unsupported transaction graph metric: {metric}")
    if event_window_days <= 0:
        raise ValueError("event_window_days must be greater than zero")

    metric_info = _METRICS[metric]
    graph_df = _prepare_performance_data(player_performance_df)
    graph_df = graph_df.loc[
        graph_df[metric_info["column"]].notna()
    ].sort_values("_start_time", kind="stable")
    metric_values = pd.to_numeric(graph_df[metric_info["column"]], errors="coerce")

    title_filters: OrderedDict[str, Optional[str]] = OrderedDict()
    if player_name:
        title_filters["Player"] = player_name
    if country_filters:
        label = "Country" if len(country_filters) == 1 else "Countries"
        title_filters[label] = ", ".join(
            getattr(country, "value", str(country)) for country in country_filters
        )
    title_filters["Battles"] = str(len(graph_df))
    title_filters["Transactions"] = str(len(transactions))
    if metric == "win_rate":
        title_filters["Win Rate Rolling Average"] = f"{_ROLLING_WINDOW} matches"
    elif metric == "br_delta":
        title_filters["BR Delta Rolling Average"] = f"{_ROLLING_WINDOW} matches"
    title = title_builder.build_title(
        f"{metric_info['name']} with Transactions",
        filters=title_filters,
    )

    if metric == "win_rate":
        axis_range = [0, 100]
    elif metric == "br_delta":
        axis_range = [-0.55, 0.55]
    elif metric_values.empty:
        axis_range = [0, 1]
    else:
        low = float(metric_values.min())
        high = float(metric_values.max())
        padding = max((high - low) * 0.08, abs(high) * 0.05, 1.0)
        axis_range = [min(0.0, low - padding), max(1.0, high + padding)]

    figure = go.Figure()
    if metric == "br_delta":
        figure.add_hline(y=0, line_color="lightgray", line_width=1)

    ordered_transactions = sorted(
        enumerate(transactions),
        key=lambda item: (_utc_timestamp(item[1].timestamp), item[0]),
    )
    duplicate_counts: defaultdict[tuple[str, str, str], int] = defaultdict(int)
    transaction_markers = []
    for _, transaction in ordered_transactions:
        timestamp = _utc_timestamp(transaction.timestamp)
        duplicate_key = (
            transaction.flavor.value,
            transaction.activation.value,
            timestamp.strftime("%Y-%m-%d"),
        )
        duplicate_counts[duplicate_key] += 1
        transaction_markers.append(
            (
                transaction,
                timestamp,
                _event_label(transaction, timestamp, duplicate_counts[duplicate_key]),
            )
        )

    premium_periods = _merge_premium_account_periods(
        transactions,
        event_window_days,
    )
    for period in premium_periods:
        transaction = period.transactions[0][1]
        fill_color = _transaction_color(transaction.flavor.value, 0.12)
        label = _premium_account_period_label(period)
        figure.add_shape(
            type="rect",
            xref="x",
            yref="paper",
            x0=period.start,
            x1=period.end,
            y0=0,
            y1=1,
            fillcolor=fill_color,
            line=dict(width=0),
            layer="below",
        )
        figure.add_trace(
            go.Scatter(
                x=[
                    period.start,
                    period.end,
                    period.end,
                    period.start,
                    period.start,
                ],
                y=[
                    axis_range[0],
                    axis_range[0],
                    axis_range[1],
                    axis_range[1],
                    axis_range[0],
                ],
                mode="lines",
                line=dict(width=0),
                fill="toself",
                fillcolor=fill_color,
                hoveron="fills",
                text=[
                    (
                        f"<b>Premium Account active</b><br>{label}<br>"
                        f"Window: {period.start.strftime('%Y-%m-%d')} to "
                        f"{period.end.strftime('%Y-%m-%d')}"
                    )
                ]
                * 5,
                hoverinfo="text",
                hoverlabel=dict(align="left"),
                showlegend=False,
                name=f"{label} active period",
            )
        )

    for flavor in dict.fromkeys(
        transaction.flavor.value for _, transaction in ordered_transactions
    ):
        figure.add_trace(
            go.Scatter(
                x=[None],
                y=[None],
                mode="markers",
                marker=dict(
                    symbol="diamond",
                    size=10,
                    color=PLOTLY_TRANSACTION_COLORS.get(flavor, "#FF8C00"),
                ),
                name=PLOTLY_TRANSACTION_DISPLAY.get(
                    flavor, flavor.replace("_", " ").title()
                ),
                hoverinfo="skip",
            )
        )

    if not graph_df.empty:
        figure.add_trace(
            go.Scatter(
                x=graph_df["_start_time"],
                y=metric_values,
                mode="lines",
                line=dict(color=PLOTLY_SINGLE_COLOR, width=2),
                name=metric_info["axis"],
                customdata=graph_df[["status", "_kills", "_deaths"]],
                hovertemplate=(
                    "%{x|%Y-%m-%d %H:%M}<br>"
                    f"{metric_info['axis']}: %{{y:.3g}}"
                    f"{'%' if metric == 'win_rate' else ''}<br>"
                    "Result: %{customdata[0]}<br>"
                    "Kills / deaths: %{customdata[1]} / "
                    "%{customdata[2]}<extra></extra>"
                ),
            )
        )
    else:
        figure.add_annotation(
            x=0.5,
            y=0.5,
            xref="paper",
            yref="paper",
            text="No valid player performance data is available for this metric.",
            showarrow=False,
            font=dict(size=12),
        )

    for transaction, timestamp, label in transaction_markers:
        color = PLOTLY_TRANSACTION_COLORS.get(
            transaction.flavor.value, "#FF8C00"
        )
        figure.add_trace(
            go.Scatter(
                x=[timestamp, timestamp],
                y=axis_range,
                mode="lines",
                line=dict(color=color, width=2),
                name=f"Transaction: {label}",
                showlegend=False,
                hovertemplate=(
                    f"{label}<br>"
                    f"Time: {timestamp.strftime('%Y-%m-%d %H:%M UTC')}<br>"
                    f"Value: {transaction.value:g} {transaction.currency}"
                    "<extra></extra>"
                ),
            )
        )

    if not transaction_markers:
        figure.add_annotation(
            x=0.5,
            y=0.9,
            xref="paper",
            yref="paper",
            text="No transactions are configured.",
            showarrow=False,
            font=dict(size=12),
        )

    xaxis_options = {
        "title_text": "Replay time",
        "automargin": True,
        "gridcolor": "lightgray",
    }
    if not graph_df.empty:
        xaxis_options["range"] = [
            graph_df["_start_time"].iloc[0],
            graph_df["_start_time"].iloc[-1],
        ]
    figure.update_xaxes(**xaxis_options)
    figure.update_yaxes(
        title_text=metric_info["axis"],
        range=axis_range,
        automargin=True,
        gridcolor="lightgray",
        zeroline=False,
    )
    figure.update_layout(
        title=dict(text=title, x=0.5, xanchor="center", font=dict(size=16)),
        width=get_graph_width(),
        height=500,
        plot_bgcolor="white",
        hovermode="x",
        legend=dict(orientation="v", yanchor="top", y=1, xanchor="left", x=1.02),
        margin=dict(l=100, r=150, t=80, b=100, pad=10),
    )
    return figure
