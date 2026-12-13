from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

import src.common.configuration as common_configuration
from src.replay_data_explorer.common.utilities import hex_to_rgba
from src.replay_data_explorer.configuration.configuration_models import (
    ActivationFlavor,
    TransactionGJN,
    TransactionPremiumAccount,
)
from src.replay_data_explorer.configuration.graph_configuration import (
    PLOTLY_CONCLUSION_COLORS,
)
from src.replay_data_explorer.graphs.transactions import (
    aggregate_transaction_comparisons_by_type,
    create_transaction_performance_figure,
    format_transaction_comparison_table,
    prepare_transaction_comparisons,
    style_transaction_comparison_table,
    style_transaction_type_average_table,
)


def _performance_rows(start: datetime) -> pd.DataFrame:
    rows = []
    for day in range(100):
        if day < 50:
            score, kills, status, br_delta = 100, 1, "fail", -0.5
        elif day < 80:
            score, kills, status, br_delta = 200, 3, "success", -0.2
        elif day < 90:
            score, kills, status, br_delta = 300, 4, "fail", -0.1
        else:
            score, kills, status, br_delta = 400, 5, "success", -0.3
        rows.append(
            {
                "start_time": start + timedelta(days=day),
                "battle_rating": 5.0,
                "player.battle_rating": 5.0,
                "player.battle_rating_delta": br_delta,
                "player.score": score,
                "player.kills": {"air": kills},
                "player.deaths": {"total": 1},
                "status": status,
            }
        )
    return pd.DataFrame(rows)


def test_one_time_seven_day_and_premium_three_phase_windows():
    assert "replay_data_explorer_config" in common_configuration.WarthogConfig.model_fields
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    transactions = [
        TransactionGJN(
            activation=ActivationFlavor.PURCHASE,
            timestamp=start + timedelta(days=50),
            value=10,
            amount=100,
        ),
        TransactionPremiumAccount(
            activation=ActivationFlavor.PURCHASE,
            timestamp=start + timedelta(days=80),
            value=10,
            duration_days=10,
        ),
        TransactionPremiumAccount(
            activation=ActivationFlavor.ACTIVATION,
            timestamp=start + timedelta(days=85),
            value=0,
            duration_days=5,
        ),
        TransactionGJN(
            activation=ActivationFlavor.PURCHASE,
            timestamp=start + timedelta(days=200),
            value=10,
            amount=100,
        ),
    ]

    comparisons = prepare_transaction_comparisons(
        _performance_rows(start),
        transactions,
        bootstrap_resamples=100,
    )

    score_comparisons = comparisons["score"]
    gjn = score_comparisons.iloc[0]
    premium_before_during = score_comparisons.iloc[1]
    premium_during_after = score_comparisons.iloc[2]
    out_of_range = score_comparisons.iloc[3]
    assert gjn["Baseline matches"] == 7
    assert gjn["Comparison matches"] == 7
    assert gjn["Baseline window"] == "7 days before transaction"
    assert gjn["Comparison window"] == "7 days after transaction"
    assert gjn["Baseline outcome"] == 100
    assert gjn["Comparison outcome"] == 200
    assert gjn["Difference"] == 100
    assert gjn["Status"] == "Strong increase"
    assert gjn["Direction support"] == pytest.approx(1.0)
    assert premium_before_during["Comparison"] == "Before vs During"
    assert "2 transactions" in premium_before_during["Transaction"]
    assert "15d total" in premium_before_during["Transaction"]
    assert premium_before_during["Baseline matches"] == 7
    assert premium_before_during["Comparison matches"] == 15
    assert (
        premium_before_during["Baseline window"]
        == "7 days before Premium Account"
    )
    assert (
        premium_before_during["Comparison window"]
        == "Premium Account active (15 days)"
    )
    assert premium_before_during["Difference"] == 100
    assert premium_during_after["Comparison"] == "During vs After"
    assert premium_during_after["Baseline matches"] == 15
    assert premium_during_after["Comparison matches"] == 5
    assert (
        premium_during_after["Baseline window"]
        == "Premium Account active (15 days)"
    )
    assert (
        premium_during_after["Comparison window"]
        == "7 days after Premium Account"
    )
    assert premium_during_after["Difference"] == 100
    assert out_of_range["Status"] == "Insufficient matches"
    assert pd.isna(out_of_range["Direction support"])
    assert len(score_comparisons) == 4

    assert comparisons["kd_ratio"].iloc[0]["Difference"] == 2
    assert comparisons["win_rate"].iloc[0]["Difference"] == 100
    assert comparisons["br_delta"].iloc[0]["Difference"] == pytest.approx(0.3)
    assert comparisons["br_delta"].iloc[0]["Baseline outcome"] == 0
    assert comparisons["br_delta"].iloc[0]["Comparison outcome"] == pytest.approx(0.3)
    assert comparisons["win_rate"].iloc[1]["Difference"] == pytest.approx(
        -66.667, abs=0.001
    )
    assert comparisons["win_rate"].iloc[2]["Difference"] == pytest.approx(
        66.667, abs=0.001
    )

    table = format_transaction_comparison_table(comparisons["win_rate"], "win_rate")
    assert "Win-rate difference (pp)" in table.columns
    assert "95% CI (pp)" in table.columns
    assert "Direction support" in table.columns
    assert not table.iloc[0]["95% CI (pp)"].endswith(" pp")
    assert "Not estimated" in table.iloc[3]["95% CI (pp)"]

    styled_table = style_transaction_comparison_table(
        comparisons["win_rate"],
        "win_rate",
    )
    styled_html = styled_table.to_html()
    assert hex_to_rgba(PLOTLY_CONCLUSION_COLORS["good"], 0.65) in styled_html
    assert hex_to_rgba(PLOTLY_CONCLUSION_COLORS["neutral"], 0.08) in styled_html
    assert "Strong >=97.5%" in styled_html
    assert "Higher values indicate better observed performance." in styled_html
    assert "Direction support" in styled_html
    assert "-66.7" in styled_html

    negative_comparison = comparisons["win_rate"].iloc[[0]].copy()
    negative_comparison.loc[:, "Difference"] = -1
    negative_comparison.loc[:, "CI lower"] = -2
    negative_comparison.loc[:, "CI upper"] = -0.1
    negative_comparison.loc[:, "95% CI"] = "-2 to -0.1"
    negative_comparison.loc[:, "Direction support"] = 1.0
    negative_comparison.loc[:, "Status"] = "Strong decrease"
    negative_html = style_transaction_comparison_table(
        negative_comparison,
        "win_rate",
    ).to_html()
    assert hex_to_rgba(PLOTLY_CONCLUSION_COLORS["bad"], 0.65) in negative_html

    uncertain_comparison = negative_comparison.copy()
    uncertain_comparison.loc[:, "Direction support"] = 0.55
    uncertain_comparison.loc[:, "Status"] = "Uncertain"
    uncertain_html = style_transaction_comparison_table(
        uncertain_comparison,
        "win_rate",
    ).to_html()
    assert hex_to_rgba(PLOTLY_CONCLUSION_COLORS["neutral"], 0.12) in uncertain_html

    mostly_comparison = negative_comparison.copy()
    mostly_comparison.loc[:, "Direction support"] = 0.85
    mostly_comparison.loc[:, "Status"] = "Mostly increase"
    mostly_html = style_transaction_comparison_table(
        mostly_comparison,
        "win_rate",
    ).to_html()
    assert hex_to_rgba(PLOTLY_CONCLUSION_COLORS["good"], 0.35) in mostly_html

    leaning_comparison = negative_comparison.copy()
    leaning_comparison.loc[:, "Direction support"] = 0.7
    leaning_comparison.loc[:, "Status"] = "Leaning increase"
    leaning_html = style_transaction_comparison_table(
        leaning_comparison,
        "win_rate",
    ).to_html()
    assert hex_to_rgba(PLOTLY_CONCLUSION_COLORS["good"], 0.18) in leaning_html

    br_delta_html = style_transaction_comparison_table(
        comparisons["br_delta"],
        "br_delta",
    ).to_html()
    assert "more positive means more downtier" in br_delta_html
    assert "not player performance" in br_delta_html

    average_inputs = pd.concat(
        [score_comparisons.iloc[[0]], score_comparisons.iloc[[0]]],
        ignore_index=True,
    )
    average_inputs.loc[1, "Transaction"] = "Second event of same flavor"
    average_inputs.loc[1, "Activation"] = "activation"
    average_inputs.loc[1, "Baseline outcome"] = 200
    average_inputs.loc[1, "Comparison outcome"] = 300
    average_inputs.loc[1, "Difference"] = 100
    average_inputs.loc[1, "Positive support"] = 0.85
    average_inputs.loc[1, "Negative support"] = 0.15
    average_inputs.loc[1, "Direction support"] = 0.85
    average_inputs.loc[1, "Status"] = "Mostly increase"

    averages = aggregate_transaction_comparisons_by_type(average_inputs, "score")
    assert len(averages) == 1
    assert averages.iloc[0]["Event comparisons"] == 2
    assert averages.iloc[0]["Included comparisons"] == 2
    assert averages.iloc[0]["Activation types"] == "purchase + activation"
    assert averages.iloc[0]["Mean baseline outcome"] == 150
    assert averages.iloc[0]["Mean comparison outcome"] == 250
    assert averages.iloc[0]["Mean difference"] == 100
    assert averages.iloc[0]["Direction support"] == pytest.approx(0.925)
    assert averages.iloc[0]["Status"] == "Mostly increase"
    average_html = style_transaction_type_average_table(averages, "score").to_html()
    assert "92.5%" in average_html
    assert hex_to_rgba(PLOTLY_CONCLUSION_COLORS["good"], 0.35) in average_html
    assert "not a pooled confidence interval" in average_html

    for metric, axis_title in (
        ("score", "Score"),
        ("kd_ratio", "Kills / deaths"),
        ("win_rate", "Win rate (%)"),
        ("br_delta", "Battle Rating Delta (Normalized)"),
    ):
        figure = create_transaction_performance_figure(
            _performance_rows(start),
            transactions,
            metric,
            player_name="Ranol",
            country_filters=[],
        )
        title = next(
            annotation.text
            for annotation in figure.layout.annotations
            if annotation.y > 1
        )
        metric_line = next(
            trace
            for trace in figure.data
            if trace.mode == "lines" and trace.name == axis_title
        )

        assert "Player: Ranol" in title
        assert "Transactions: 4" in title
        if metric == "win_rate":
            title_text, subtitle = title.split("<br>", maxsplit=1)
            assert title_text == "Win Rate with Transactions"
            assert "Win Rate Rolling Average: 5 matches" in subtitle
        elif metric == "br_delta":
            title_text, subtitle = title.split("<br>", maxsplit=1)
            assert title_text == "BR Delta with Transactions"
            assert "BR Delta Rolling Average: 5 matches" in subtitle
        assert all(annotation.y >= 0 for annotation in figure.layout.annotations)
        assert metric_line.mode == "lines"
        assert len(metric_line.x) == 100
        assert figure.layout.xaxis.title.text == "Replay time"
        assert figure.layout.yaxis.title.text == axis_title
        assert len([shape for shape in figure.layout.shapes if shape.type == "rect"]) == 1
        assert len([shape for shape in figure.layout.shapes if shape.type == "line"]) == (
            1 if metric == "br_delta" else 0
        )
        transaction_markers = [
            trace
            for trace in figure.data
            if (trace.name or "").startswith("Transaction:")
        ]
        assert len(transaction_markers) == 4
        assert all(
            trace.mode == "lines" and len(set(trace.x)) == 1
            for trace in transaction_markers
        )
        active_periods = [trace for trace in figure.data if trace.fill == "toself"]
        assert len(active_periods) == 1
        assert "Premium Account active" in active_periods[0].text[0]
        if metric == "score":
            active_shape = next(
                shape for shape in figure.layout.shapes if shape.type == "rect"
            )
            assert pd.Timestamp(active_shape.x0) == pd.Timestamp(
                start + timedelta(days=80)
            )
            assert pd.Timestamp(active_shape.x1) == pd.Timestamp(
                start + timedelta(days=95)
            )
            assert list(figure.layout.xaxis.range) == [
                pd.Timestamp(start),
                pd.Timestamp(start + timedelta(days=99)),
            ]
        if metric == "br_delta":
            assert metric_line.y[49] == pytest.approx(0)
            assert metric_line.y[50] == pytest.approx(0.06)
            assert metric_line.y[54] == pytest.approx(0.3)
        assert figure.layout.height == 500
        assert figure.layout.margin.b == 100
        assert figure.layout.margin.r == 150


def test_transaction_analysis_rejects_invalid_window_configuration():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="event_window_days"):
        prepare_transaction_comparisons(
            _performance_rows(start),
            [],
            event_window_days=0,
        )
