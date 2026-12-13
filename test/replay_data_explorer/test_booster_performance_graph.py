from datetime import datetime, timedelta, timezone
import random

import pandas as pd
import pytest

from src.replay_data_explorer.graphs.boosters import (
    analyze_booster_activation_cohorts,
    booster_performance_shared,
    create_booster_activation_cohort_figure,
    line_br_delta_with_boosters,
    line_kd_with_boosters,
    line_score_with_boosters,
    line_win_rate_with_boosters,
)
from src.replay_data_explorer.configuration.graph_configuration import (
    PLOTLY_CONCLUSION_COLORS,
    PLOTLY_SINGLE_COLOR,
)
from src.replay_data_explorer.configuration.configuration_models import (
    BoosterActivation,
)
from src.replay_data_explorer.services import BoosterService


@pytest.mark.parametrize(
    ("effective_percent", "expected_level"),
    [
        (0, "0%"),
        (10, "10%"),
        (10.5, "10.5%"),
        (50, "50%"),
        (100, "100%"),
        (101, "101%"),
    ],
)
def test_booster_strength_levels_preserve_exact_percentages(
    effective_percent, expected_level
):
    assert (
        booster_performance_shared._booster_strength_level(effective_percent)
        == expected_level
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1250, "1250"),
        (0.00123, "0.00123"),
        (-0.00000125, "-0.00000125"),
    ],
)
def test_analysis_number_format_avoids_scientific_notation(value, expected):
    assert booster_performance_shared._format_analysis_number(value) == expected


def _performance_row(
    start_time: datetime,
    *,
    session_id: str,
    score: int | float,
    kills: dict,
    deaths: int,
    status: str,
    battle_rating: float | None = None,
    battle_rating_delta: float | None = None,
) -> dict:
    row = {
        "start_time": start_time,
        "end_time": start_time + timedelta(minutes=15),
        "session_id": session_id,
        "player.score": score,
        "player.kills": kills,
        "player.deaths": {"total": deaths},
        "status": status,
    }
    if battle_rating is not None:
        row["player.battle_rating"] = battle_rating
    if battle_rating_delta is not None:
        row["player.battle_rating_delta"] = battle_rating_delta
    return row


def _dotted_reference_lines(figure):
    return [
        shape
        for shape in figure.layout.shapes
        if shape.type == "line" and shape.line.dash == "dot"
    ]


def _dose_zero_strength_means(figure):
    means = []
    for trace in figure.data:
        if trace.type == "box" and trace.x and str(trace.x[0]).startswith("0% ("):
            means.append(sum(trace.y) / len(trace.y))
        elif trace.type == "scatter" and trace.name in {"Research", "Silver Lions"}:
            means.extend(
                float(value)
                for label, value in zip(trace.x, trace.y)
                if str(label).startswith("0% (")
            )
    return sorted(means)


def _no_booster_mean(figure):
    for trace in figure.data:
        if trace.type == "box" and trace.name.startswith("No boosters ("):
            return sum(trace.y) / len(trace.y)
        if trace.type == "scatter" and trace.name == "Observed win rate":
            return next(
                float(value)
                for label, value in zip(trace.x, trace.y)
                if str(label).startswith("No boosters (")
            )
    raise AssertionError("No no-booster cohort trace found")


def test_booster_graph_shows_metric_lines_and_hoverable_colored_regions(monkeypatch):
    replay_far_before_activation = datetime(2025, 12, 1, 10, tzinfo=timezone.utc)
    replay_before_activation = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    activation_timestamp = datetime(2026, 1, 2, 10, tzinfo=timezone.utc)
    replay_after_activation = activation_timestamp + timedelta(hours=1)
    replay_later = activation_timestamp + timedelta(hours=2)
    boosters = [
        BoosterActivation(
            activation_timestamp=activation_timestamp,
            type="research",
            amount_percent=500,
            duration_matches=5,
            duration_hours=24,
        ),
        BoosterActivation(
            activation_timestamp=activation_timestamp,
            type="silver_lions",
            amount_percent=100,
            duration_matches=5,
            duration_hours=24,
        ),
    ]
    booster_service = BoosterService(boosters)
    monkeypatch.setattr(
        booster_performance_shared,
        "_METRICS",
        tuple(
            (column, name, "#1f77b4", axis_title, base_title)
            for column, name, axis_title, base_title in booster_performance_shared._METRICS
        ),
    )
    performance_df = pd.DataFrame(
        [
            _performance_row(
                replay_far_before_activation,
                session_id="far-before",
                score=50,
                kills={"air": 0},
                deaths=1,
                status="fail",
            ),
            _performance_row(
                replay_before_activation,
                session_id="before",
                score=100,
                kills={"air": 1, "ground": 1},
                deaths=1,
                status="success",
            ),
            _performance_row(
                replay_after_activation,
                session_id="active-1",
                score=300,
                kills={"air": 2, "ground": 2},
                deaths=1,
                status="fail",
            ),
            _performance_row(
                replay_later,
                session_id="active-2",
                score=200,
                kills={"air": 0, "ground": 0},
                deaths=2,
                status="success",
            ),
        ]
    )

    booster_figures = (
        line_score_with_boosters.create_line_score_with_boosters(
            performance_df,
            player_name="Ranol",
            country_filters=[],
            booster_service=booster_service,
        ),
        line_kd_with_boosters.create_line_kd_with_boosters(
            performance_df,
            player_name="Ranol",
            country_filters=[],
            booster_service=booster_service,
        ),
        line_win_rate_with_boosters.create_line_win_rate_with_boosters(
            performance_df,
            player_name="Ranol",
            country_filters=[],
            booster_service=booster_service,
        ),
    )
    figures = dict(zip(("score", "kd_ratio", "rolling_win_rate"), booster_figures))

    score_figure = figures["score"]
    kd_figure = figures["kd_ratio"]
    win_rate_figure = figures["rolling_win_rate"]
    score_line = next(trace for trace in score_figure.data if trace.name == "Score")
    kd_line = next(trace for trace in kd_figure.data if trace.name == "K/D")
    win_rate_line = next(
        trace
        for trace in win_rate_figure.data
        if trace.name == "Win Rate (5-match rolling)"
    )
    assert list(score_line.y) == [100, 300, 200]
    assert list(kd_line.y) == [2.0, 4.0, 0.0]
    assert list(win_rate_line.y) == pytest.approx([100.0, 50.0, 200 / 3])
    assert score_line.customdata[1][3].startswith("<b>Research booster</b>")
    assert "<b>Silver Lions booster</b>" in score_line.customdata[1][3]
    assert "500% nominal" in score_line.customdata[1][3]
    assert "500% effective" in score_line.customdata[1][3]

    booster_regions = [trace for trace in score_figure.data if trace.fill == "toself"]
    assert len(booster_regions) == 2
    research_region = next(
        trace for trace in booster_regions if trace.name == "Research booster"
    )
    silver_lions_region = next(
        trace for trace in booster_regions if trace.name == "Silver Lions booster"
    )
    booster_shapes = [
        shape for shape in score_figure.layout.shapes if shape.type == "rect"
    ]
    assert len(booster_shapes) == 2
    research_shape = next(
        shape for shape in booster_shapes if "35,105,210" in shape.fillcolor
    )
    silver_lions_shape = next(
        shape for shape in booster_shapes if "115,115,115" in shape.fillcolor
    )
    assert "0.750" in research_shape.fillcolor
    assert "0.350" in silver_lions_shape.fillcolor
    assert research_shape.x1 > research_shape.x0
    assert research_shape.yref in {None, "y"}
    assert research_shape.y0 < research_shape.y1
    assert "<b>Research booster</b>" in research_region.text[0]
    assert "<b>Silver Lions booster</b>" in research_region.text[0]
    assert "500% nominal" in research_region.text[0]
    assert "500% effective" in research_region.text[0]
    assert research_region.hoverinfo == "text"
    score_title = next(
        annotation.text
        for annotation in score_figure.layout.annotations
        if annotation.y > 1
    )
    assert score_title.startswith("Score with Active Boosters<br>")
    assert "Player: Ranol" in score_title
    assert "Battles: 3" in score_title
    for figure in figures.values():
        assert any(
            "Boosted Battles: 66.7%" in annotation.text
            for annotation in figure.layout.annotations
            if annotation.y > 1
        )
    kd_title = next(
        annotation.text
        for annotation in kd_figure.layout.annotations
        if annotation.y > 1
    )
    win_rate_title = next(
        annotation.text
        for annotation in win_rate_figure.layout.annotations
        if annotation.y > 1
    )
    assert kd_title.startswith("K/D Ratio with Active Boosters<br>")
    assert win_rate_title.startswith("Win Rate with Active Boosters<br>")
    assert "Win Rate Window: 5 matches" in win_rate_title
    for figure in figures.values():
        metric_line = next(
            trace
            for trace in figure.data
            if trace.name not in {"Silver Lions booster", "Research booster"}
            and trace.fill != "toself"
        )
        assert metric_line.mode == "lines"
        assert metric_line.line.color == PLOTLY_SINGLE_COLOR
        assert figure.layout.yaxis.range[0] < 0
        assert figure.layout.yaxis.range[0] == pytest.approx(
            -figure.layout.yaxis.range[1] * 0.05
        )
        assert figure.layout.legend.orientation == "v"
        assert figure.layout.legend.x == 1.02
        assert figure.layout.legend.xanchor == "left"
        assert figure.layout.margin.l == 100
        assert figure.layout.margin.r == 150
        assert figure.layout.margin.t == 120
        assert figure.layout.margin.b == 140
        assert figure.layout.margin.pad == 10
        assert figure.layout.xaxis.automargin is True
        assert figure.layout.yaxis.automargin is True
        assert figure.layout.title.text == ""
        assert any(annotation.y > 1 for annotation in figure.layout.annotations)
        assert figure.layout.xaxis.title.text == "Replay time"
        note = figure.layout.annotations[0]
        assert note.y == pytest.approx(-0.35)
        assert note.yanchor == "top"
        assert note.align == "center"


def test_br_delta_booster_graph_normalizes_and_defaults_to_replay_author(monkeypatch):
    activation_time = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    booster_service = BoosterService(
        [
            BoosterActivation(
                activation_timestamp=activation_time,
                type="research",
                amount_percent=100,
                duration_matches=5,
                duration_hours=24,
            )
        ]
    )
    performance_df = pd.DataFrame(
        [
            _performance_row(
                activation_time + timedelta(minutes=10 + index * 30),
                session_id=f"br-delta-{index}",
                score=100,
                kills={"air": 1},
                deaths=1,
                status="success",
                battle_rating_delta=delta,
            )
            for index, delta in enumerate((-1.0, -0.5, 0.0))
        ]
    )
    performance_df["player.username"] = "Ranol"
    monkeypatch.setattr(booster_performance_shared.config, "player_name", None)

    figure = line_br_delta_with_boosters.create_line_br_delta_with_boosters(
        performance_df,
        match_history_df=performance_df,
        country_filters=[],
        booster_service=booster_service,
    )

    br_delta_line = next(trace for trace in figure.data if trace.name == "BR Delta")
    title = next(
        annotation.text for annotation in figure.layout.annotations if annotation.y > 1
    )
    note = next(
        annotation.text for annotation in figure.layout.annotations if annotation.y < 0
    )
    assert list(br_delta_line.y) == pytest.approx([-0.5, 0.0, 0.5])
    assert list(br_delta_line.customdata[0])[-1] == -1.0
    assert "Raw BR delta" in br_delta_line.hovertemplate
    assert title.startswith("Battle Rating Delta with Active Boosters<br>")
    assert "Player: Ranol" in title
    assert figure.layout.yaxis.title.text == "Battle Rating Delta (Normalized)"
    assert list(figure.layout.yaxis.range) == [-0.55, 0.55]
    assert any(shape.type == "rect" for shape in figure.layout.shapes)
    assert "0 is balanced" in note
    assert "Boosted Battles: 100.0%" in title


def test_br_delta_booster_cohorts_and_analysis(monkeypatch):
    start = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    starts = [start + timedelta(days=index) for index in range(24)]
    research = BoosterActivation(
        activation_timestamp=start,
        type="research",
        amount_percent=100,
        duration_matches=24,
        duration_hours=24 * 30,
    )
    silver_lions = BoosterActivation(
        activation_timestamp=start,
        type="silver_lions",
        amount_percent=100,
        duration_matches=24,
        duration_hours=24 * 30,
    )
    active_boosters = {
        match_start: (
            []
            if index % 4 == 0
            else [research]
            if index % 4 == 1
            else [silver_lions]
            if index % 4 == 2
            else [research, silver_lions]
        )
        for index, match_start in enumerate(starts)
    }

    class BoosterServiceStub:
        first_activation_timestamp = None
        calculate_effective_boosters = staticmethod(
            BoosterService.calculate_effective_boosters
        )

        def get_active_boosters(
            self,
            interval_start,
            interval_end,
            *,
            match_start_times=(),
        ):
            return active_boosters[interval_start]

    performance_df = pd.DataFrame(
        [
            _performance_row(
                starts[index],
                session_id=f"br-cohort-{index}",
                score=100,
                kills={"air": 1},
                deaths=1,
                status="success",
                battle_rating_delta=(-0.5, -0.4, -0.3, -0.2)[index % 4],
            )
            for index in range(len(starts))
        ]
    )
    performance_df["player.username"] = "Ranol"
    monkeypatch.setattr(booster_performance_shared.config, "player_name", None)
    booster_service = BoosterServiceStub()

    analysis = analyze_booster_activation_cohorts(
        performance_df,
        "battle_rating_delta",
        booster_service=booster_service,
    )
    assert analysis is not None
    assert list(analysis.columns) == [
        "Cohort",
        "Matches",
        "Median BR delta (normalized)",
        "Median BR-delta difference vs no boosters",
        "95% CI for BR-delta difference",
    ]
    cohorts = analysis.set_index("Cohort")
    assert list(cohorts.index) == [
        "No boosters",
        "Research only",
        "Silver Lions only",
        "Both boosters",
    ]
    assert list(cohorts["Matches"]) == [6, 6, 6, 6]
    assert list(cohorts["Median BR delta (normalized)"]) == pytest.approx(
        [0.0, 0.1, 0.2, 0.3]
    )
    assert list(cohorts["Median BR-delta difference vs no boosters"]) == pytest.approx(
        [0.0, 0.1, 0.2, 0.3]
    )
    assert cohorts.loc["Research only", "95% CI for BR-delta difference"] == "0.1 to 0.1"

    figure = create_booster_activation_cohort_figure(
        performance_df,
        "battle_rating_delta",
        booster_service=booster_service,
        country_filters=[],
    )
    assert figure is not None
    cohort_title = next(
        annotation.text
        for annotation in figure.layout.annotations
        if annotation.y > 1
    )
    cohort_note = next(
        annotation.text
        for annotation in figure.layout.annotations
        if annotation.y < 0
    )
    box_traces = [trace for trace in figure.data if trace.type == "box"]
    assert len(box_traces) == 4
    assert figure.layout.yaxis.title.text == "BR delta (normalized)"
    assert "Player: Ranol" in cohort_title
    assert "Min Appearances: 5" in cohort_title
    assert "more positive = more downtier" in cohort_note
    assert any(
        shape.type == "line" and shape.y0 == 0 and shape.line.color == "lightgray"
        for shape in figure.layout.shapes
    )
    assert len(_dotted_reference_lines(figure)) == 1
    assert figure.layout.height == 520
    assert figure.layout.margin.t == 120
    assert figure.layout.margin.b == 120

    dose_response_figure = (
        line_br_delta_with_boosters.create_br_delta_booster_dose_response(
            performance_df,
            booster_service=booster_service,
            country_filters=[],
        )
    )
    assert dose_response_figure is not None
    dose_response_title = next(
        annotation.text
        for annotation in dose_response_figure.layout.annotations
        if annotation.y > 1
    )
    assert "Player: Ranol" in dose_response_title
    assert "Min Appearances: 5" in dose_response_title
    assert dose_response_figure.layout.yaxis.title.text == "BR delta (normalized)"
    assert len([trace for trace in dose_response_figure.data if trace.type == "box"]) == 4
    assert len(_dotted_reference_lines(dose_response_figure)) == 2

    adjusted_analysis = line_br_delta_with_boosters.analyze_br_delta_with_boosters(
        performance_df,
        booster_service=booster_service,
    )
    assert adjusted_analysis is not None
    assert list(adjusted_analysis.columns) == [
        "Booster",
        "Booster %",
        "Matches",
        "Booster instances",
        "Median BR delta (normalized)",
        "Adjusted BR-delta difference vs 0%",
        "Adjusted 95% CI for BR-delta difference",
        "Model matches",
    ]
    assert set(adjusted_analysis["Booster %"]) == {"0%", "100%"}
    assert adjusted_analysis.loc[
        adjusted_analysis["Booster %"].eq("0%"),
        "Adjusted BR-delta difference vs 0%",
    ].eq(0).all()
    assert adjusted_analysis.loc[
        adjusted_analysis["Booster %"].eq("100%"),
        "Adjusted BR-delta difference vs 0%",
    ].notna().all()


def test_match_history_expires_highlights_after_filtered_out_matches():
    replay_before_activation = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    activation_timestamp = datetime(2026, 1, 2, 10, tzinfo=timezone.utc)
    hidden_match_start = activation_timestamp + timedelta(minutes=30)
    replay_after_hidden_match = activation_timestamp + timedelta(hours=1)
    booster = BoosterActivation(
        activation_timestamp=activation_timestamp,
        type="research",
        amount_percent=500,
        duration_matches=1,
        duration_hours=24,
    )
    booster_service = BoosterService([booster])
    performance_df = pd.DataFrame(
        [
            _performance_row(
                replay_before_activation,
                session_id="before",
                score=100,
                kills={"air": 1},
                deaths=1,
                status="success",
            ),
            _performance_row(
                replay_after_hidden_match,
                session_id="after",
                score=200,
                kills={"air": 2},
                deaths=1,
                status="success",
            ),
        ]
    )
    match_history_df = pd.DataFrame(
        {
            "start_time": [
                replay_before_activation,
                hidden_match_start,
                replay_after_hidden_match,
            ]
        }
    )

    figure = line_score_with_boosters.create_line_score_with_boosters(
        performance_df,
        match_history_df=match_history_df,
        booster_service=booster_service,
    )

    assert figure is not None
    assert all(trace.fill != "toself" for trace in figure.data)


def test_win_rate_uses_trailing_five_matches():
    booster_service = BoosterService([])
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    performance_df = pd.DataFrame(
        [
            _performance_row(
                start + timedelta(days=index),
                session_id=f"match-{index}",
                score=100,
                kills={"air": 1},
                deaths=1,
                status="fail" if index == 0 else "success",
            )
            for index in range(6)
        ]
    )

    figure = line_win_rate_with_boosters.create_line_win_rate_with_boosters(
        performance_df,
        booster_service=booster_service,
    )

    win_rate_line = next(
        trace for trace in figure.data if trace.name == "Win Rate (5-match rolling)"
    )
    assert list(win_rate_line.y) == pytest.approx([0, 50, 200 / 3, 75, 80, 100])


def test_dose_response_analyzes_sparse_levels_but_does_not_plot_them():
    start = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    research_100 = BoosterActivation(
        activation_timestamp=start,
        type="research",
        amount_percent=100,
        duration_matches=5,
        duration_hours=24,
    )
    research_200 = BoosterActivation(
        activation_timestamp=start + timedelta(days=4),
        type="research",
        amount_percent=200,
        duration_matches=5,
        duration_hours=24,
    )
    starts = [start + timedelta(days=index) for index in range(6)]
    active_boosters = {
        starts[0]: [],
        starts[1]: [],
        starts[2]: [research_100],
        starts[3]: [research_100],
        starts[4]: [research_200],
        starts[5]: [research_200],
    }

    class BoosterServiceStub:
        first_activation_timestamp = None
        calculate_effective_boosters = staticmethod(
            BoosterService.calculate_effective_boosters
        )

        def get_active_boosters(
            self,
            interval_start,
            interval_end,
            *,
            match_start_times=(),
        ):
            return active_boosters[interval_start]

    booster_service = BoosterServiceStub()
    scores = [100, 120, 150, 170, 200, 220]
    kills = [6, 5, 4, 3, 2, 1]
    statuses = ["fail", "fail", "success", "success", "success", "success"]
    performance_df = pd.DataFrame(
        [
            _performance_row(
                starts[index],
                session_id=f"match-{index}",
                score=scores[index],
                kills={"air": kills[index]},
                deaths=1,
                status=statuses[index],
            )
            for index in range(len(starts))
        ]
    )

    score_analysis = line_score_with_boosters.analyze_score_with_boosters(
        performance_df,
        booster_service=booster_service,
    )
    kd_analysis = line_kd_with_boosters.analyze_kd_with_boosters(
        performance_df,
        booster_service=booster_service,
    )
    win_analysis = line_win_rate_with_boosters.analyze_win_rate_with_boosters(
        performance_df,
        booster_service=booster_service,
    )

    assert score_analysis is not None
    assert kd_analysis is not None
    assert win_analysis is not None
    assert "Metric" not in score_analysis.columns
    research = score_analysis.query("Booster == 'Research'").set_index("Booster %")
    silver_lions = score_analysis.query("Booster == 'Silver Lions'").iloc[0]
    win_research = win_analysis.query("Booster == 'Research'").set_index("Booster %")
    assert list(score_analysis.columns) == [
        "Booster",
        "Booster %",
        "Matches",
        "Booster instances",
        "Median outcome",
        "Adjusted difference vs 0%",
        "Adjusted 95% CI",
        "Model matches",
    ]
    assert list(research.index) == ["0%", "100%", "200%"]
    assert research.loc["100%", "Matches"] == 2
    assert research.loc["200%", "Matches"] == 2
    assert research.loc[["100%", "200%"], "Booster instances"].eq(2).all()
    assert research.loc["0%", "Booster instances"] == 0
    for analysis in (score_analysis, kd_analysis, win_analysis):
        research_rows = analysis.query("Booster == 'Research'").set_index(
            "Booster %"
        )
        assert list(research_rows.index) == ["0%", "100%", "200%"]
        assert research_rows.loc["100%", "Matches"] == 2
        assert research_rows.loc["200%", "Matches"] == 2
        assert research_rows["Model matches"].eq(6).all()
    assert silver_lions["Booster %"] == "0%"
    assert list(win_research.index) == ["0%", "100%", "200%"]
    assert win_research.loc["100%", "Matches"] == 2
    assert win_research.loc["200%", "Matches"] == 2
    assert "Adjusted win-rate difference (pp)" in win_analysis.columns
    assert "Adjusted 95% CI (pp)" in win_analysis.columns
    assert "Spearman rho" not in score_analysis.columns

    figure = line_score_with_boosters.create_score_booster_dose_response(
        performance_df,
        booster_service=booster_service,
    )
    assert figure is not None
    box_traces = [trace for trace in figure.data if trace.type == "box"]
    assert len(box_traces) == 1
    assert set(box_traces[0].x) == {"0% (n=6)"}
    cohort_analysis = analyze_booster_activation_cohorts(
        performance_df,
        "score",
        booster_service=booster_service,
    )
    assert cohort_analysis is not None
    assert cohort_analysis.empty
    assert (
        create_booster_activation_cohort_figure(
            performance_df,
            "score",
            booster_service=booster_service,
        )
        is None
    )


def test_dose_response_analysis_groups_stacked_boosters_by_nominal_components():
    start = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    starts = [start + timedelta(days=index) for index in range(12)]
    component_boosters = [
        BoosterActivation(
            activation_timestamp=start,
            type="research",
            amount_percent=amount,
            duration_matches=12,
            duration_hours=24 * 7,
        )
        for amount in (500, 75, 20)
    ]
    active_boosters = {
        match_start: (
            []
            if index < 6
            else component_boosters
            if index < 9
            else component_boosters
            + [
                BoosterActivation(
                    activation_timestamp=match_start,
                    type="research",
                    amount_percent=50,
                    duration_matches=1,
                    duration_hours=24,
                )
                for _ in range(2)
            ]
        )
        for index, match_start in enumerate(starts)
    }

    class BoosterServiceStub:
        first_activation_timestamp = None
        calculate_effective_boosters = staticmethod(
            BoosterService.calculate_effective_boosters
        )

        def get_active_boosters(
            self,
            interval_start,
            interval_end,
            *,
            match_start_times=(),
        ):
            return active_boosters[interval_start]

    performance_df = pd.DataFrame(
        [
            _performance_row(
                match_start,
                session_id=f"match-{index}",
                score=100 + index,
                kills={"air": index % 4},
                deaths=1,
                status="success" if index % 2 else "fail",
            )
            for index, match_start in enumerate(starts)
        ]
    )
    booster_service = BoosterServiceStub()

    analyses = (
        line_score_with_boosters.analyze_score_with_boosters(
            performance_df,
            booster_service=booster_service,
        ),
        line_kd_with_boosters.analyze_kd_with_boosters(
            performance_df,
            booster_service=booster_service,
        ),
        line_win_rate_with_boosters.analyze_win_rate_with_boosters(
            performance_df,
            booster_service=booster_service,
        ),
    )

    for analysis in analyses:
        assert analysis is not None
        research = analysis.query("Booster == 'Research'").set_index("Booster %")
        assert list(research.index) == ["0%", "20%", "50%", "75%", "500%"]
        assert research.loc["0%", "Matches"] == 6
        assert research.loc[["20%", "75%", "500%"], "Matches"].eq(6).all()
        assert research.loc["50%", "Matches"] == 3
        assert research.loc["50%", "Booster instances"] == 6
        assert research.loc[["20%", "75%", "500%"], "Booster instances"].eq(6).all()
        assert research["Model matches"].eq(12).all()
        assert not research.index.isin(["553%", "577%"]).any()


def test_dose_response_uses_exact_levels_and_adjusts_for_other_booster_strength():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    active_boosters = {}
    rows = []
    contexts = [
        (2.0, -0.5, -6),
        (3.0, 0.5, 2),
        (4.0, -0.5, 6),
        (5.0, 0.5, -2),
        (2.0, 0.5, -4),
        (5.0, -0.5, 4),
    ]
    treatments = [
        (research_percent, silver_lions_percent, context_index, context)
        for research_percent in (0, 100, 200)
        for silver_lions_percent in (0, 100)
        for context_index, context in enumerate(contexts)
    ]
    random.Random(17).shuffle(treatments)
    aliased_match_start = None
    for index, (
        research_percent,
        silver_lions_percent,
        context_index,
        context,
    ) in enumerate(treatments):
        battle_rating, battle_rating_delta, noise = context
        match_start = start + timedelta(hours=index)
        match_boosters = [
            BoosterActivation(
                activation_timestamp=match_start,
                type=booster_type,
                amount_percent=amount,
                duration_matches=1,
                duration_hours=24,
            )
            for booster_type, amount in (
                ("research", research_percent),
                ("silver_lions", silver_lions_percent),
            )
            if amount > 0
        ]
        aliased_pair = (
            research_percent == 0
            and silver_lions_percent == 0
            and context_index == 0
        )
        if aliased_pair:
            aliased_match_start = match_start
            match_boosters.extend(
                [
                    BoosterActivation(
                        activation_timestamp=match_start,
                        type="research",
                        amount_percent=120,
                        duration_matches=1,
                        duration_hours=24,
                    ),
                    BoosterActivation(
                        activation_timestamp=match_start,
                        type="silver_lions",
                        amount_percent=120,
                        duration_matches=1,
                        duration_hours=24,
                    ),
                ]
            )
        active_boosters[match_start] = match_boosters
        score = (
            100
            + 0.2 * research_percent
            + 0.1 * silver_lions_percent
            + (7 if research_percent and silver_lions_percent else 0)
            + (13 if aliased_pair else 0)
            + 4 * (battle_rating - 3.5)
            + 2 * battle_rating_delta
            + noise
        )
        rows.append(
            _performance_row(
                match_start,
                session_id=f"match-{index}",
                score=score,
                kills={"air": 1},
                deaths=1,
                status="success" if context_index % 2 == 0 else "fail",
                battle_rating=battle_rating,
                battle_rating_delta=battle_rating_delta,
            )
        )

    class BoosterServiceStub:
        first_activation_timestamp = None
        calculate_effective_boosters = staticmethod(
            BoosterService.calculate_effective_boosters
        )

        def get_active_boosters(
            self,
            interval_start,
            interval_end,
            *,
            match_start_times=(),
        ):
            return active_boosters[interval_start]

    performance_df = pd.DataFrame(rows)
    booster_service = BoosterServiceStub()

    analysis = line_score_with_boosters.analyze_score_with_boosters(
        performance_df,
        booster_service=booster_service,
    )
    research = analysis.query("Booster == 'Research'").set_index("Booster %")
    silver_lions = analysis.query("Booster == 'Silver Lions'").set_index("Booster %")
    assert research.loc[
        "200%", "Adjusted difference vs 0%"
    ] == pytest.approx(40, abs=1), research["Adjusted 95% CI"].to_dict()
    assert research.loc["100%", "Adjusted difference vs 0%"] == pytest.approx(20, abs=1)
    assert silver_lions.loc["100%", "Adjusted difference vs 0%"] == pytest.approx(
        10, abs=1
    )
    assert pd.isna(research.loc["120%", "Adjusted difference vs 0%"])
    assert "aliased" in research.loc["120%", "Adjusted 95% CI"]
    assert pd.isna(silver_lions.loc["120%", "Adjusted difference vs 0%"])
    assert "aliased" in silver_lions.loc["120%", "Adjusted 95% CI"]
    assert research.loc["200%", "Matches"] == 12
    assert research.loc["100%", "Model matches"] == 36
    assert "Not estimable" not in research.loc["200%", "Adjusted 95% CI"]

    assert aliased_match_start is not None
    active_boosters[aliased_match_start] = []
    win_analysis = line_win_rate_with_boosters.analyze_win_rate_with_boosters(
        performance_df,
        booster_service=booster_service,
    )
    win_research = win_analysis.query(
        "Booster == 'Research' and `Booster %` == '200%'"
    ).iloc[0]
    assert win_research["Adjusted win-rate difference (pp)"] == pytest.approx(
        0, abs=0.2
    )
    assert " to " in win_research["Adjusted 95% CI (pp)"]
    assert not win_research["Adjusted 95% CI (pp)"].endswith(" pp")

    figure = line_score_with_boosters.create_score_booster_dose_response(
        performance_df,
        booster_service=booster_service,
        player_name="Test Player",
        country_filters=[],
    )
    box_traces = [trace for trace in figure.data if trace.type == "box"]
    assert len(box_traces) == 5
    assert "0% (n=12)" in box_traces[0].x
    assert figure.layout.xaxis.title.text in (None, "")
    assert "Effective booster strength" in figure.layout.xaxis2.title.text
    dose_title = next(
        annotation.text for annotation in figure.layout.annotations if annotation.y > 1
    )
    assert "Test Player" in dose_title
    assert "Battles" in dose_title
    assert "Min Appearances: 5" in dose_title
    assert figure.layout.title.text == ""
    assert any(annotation.y > 1 for annotation in figure.layout.annotations)
    assert figure.layout.xaxis.gridcolor == "lightgray"
    assert figure.layout.yaxis.gridcolor == "lightgray"
    assert figure.layout.xaxis.automargin is True
    assert figure.layout.xaxis2.automargin is True
    assert figure.layout.yaxis.automargin is True
    assert figure.layout.yaxis2.automargin is True
    assert "95% bootstrap" in figure.layout.annotations[2].text
    assert "descriptive, unadjusted" in figure.layout.annotations[2].text
    assert "Dotted lines show the 0%" in figure.layout.annotations[2].text
    assert figure.layout.margin.l == 100
    assert figure.layout.margin.r == 40
    assert figure.layout.margin.t == 120
    assert figure.layout.margin.b == 100
    assert figure.layout.margin.pad == 10
    assert figure.layout.height == 680
    assert figure.layout.yaxis.domain[0] - figure.layout.yaxis2.domain[
        1
    ] == pytest.approx(0.14)
    assert figure.layout.annotations[2].y == -0.12
    reference_lines = _dotted_reference_lines(figure)
    assert len(reference_lines) == 2, figure.layout.shapes
    assert sorted(line.y0 for line in reference_lines) == pytest.approx(
        _dose_zero_strength_means(figure)
    )
    assert all(line.y1 == line.y0 for line in reference_lines)
    assert all(
        line.line.color == PLOTLY_CONCLUSION_COLORS["neutral"]
        for line in reference_lines
    )

    win_figure = line_win_rate_with_boosters.create_win_rate_booster_dose_response(
        performance_df,
        booster_service=booster_service,
        country_filters=[],
    )
    kd_figure = line_kd_with_boosters.create_kd_booster_dose_response(
        performance_df,
        booster_service=booster_service,
        country_filters=[],
    )
    for dose_response_figure in (figure, win_figure, kd_figure):
        assert dose_response_figure.layout.height == 680
        assert dose_response_figure.layout.title.text == ""
        assert any(
            "Min Appearances: 5" in annotation.text
            for annotation in dose_response_figure.layout.annotations
            if annotation.y > 1
        )
        assert any(
            annotation.y > 1 for annotation in dose_response_figure.layout.annotations
        )
        assert dose_response_figure.layout.margin.t == 120
        assert dose_response_figure.layout.margin.b == 100
        reference_lines = _dotted_reference_lines(dose_response_figure)
        assert len(reference_lines) == 2
        assert sorted(line.y0 for line in reference_lines) == pytest.approx(
            _dose_zero_strength_means(dose_response_figure)
        )
        assert dose_response_figure.layout.yaxis.domain[0] - (
            dose_response_figure.layout.yaxis2.domain[1]
        ) == pytest.approx(0.14)
        assert (
            next(
                annotation.y
                for annotation in dose_response_figure.layout.annotations
                if annotation.y < 0
            )
            == -0.12
        )

    assert win_figure.layout.yaxis.range == (-5, 105)
    assert win_figure.layout.yaxis2.range == (-5, 105)
    assert win_figure.layout.yaxis.tickvals == (0, 20, 40, 60, 80, 100)
    assert win_figure.layout.yaxis2.tickvals == (0, 20, 40, 60, 80, 100)

    cohort_analysis = analyze_booster_activation_cohorts(
        performance_df,
        "score",
        booster_service=booster_service,
    )
    assert cohort_analysis is not None
    cohorts = cohort_analysis.set_index("Cohort")
    assert cohorts.loc["No boosters", "Matches"] == 6
    assert cohorts.loc["Research only", "Matches"] == 12
    assert cohorts.loc["Silver Lions only", "Matches"] == 6
    assert cohorts.loc["Both boosters", "Matches"] == 12
    assert cohorts["Matches"].sum() == 36
    assert cohorts.loc["No boosters", "Median difference vs no boosters"] == 0
    for cohort in (
        "Research only",
        "Silver Lions only",
        "Both boosters",
    ):
        assert cohorts.loc[cohort, "Median difference vs no boosters"] > 0
        assert " to " in cohorts.loc[cohort, "95% CI for difference"]

    cohort_figure = create_booster_activation_cohort_figure(
        performance_df,
        "score",
        player_name="Test Player",
        country_filters=[],
        booster_service=booster_service,
    )
    assert cohort_figure is not None
    cohort_title = next(
        annotation.text
        for annotation in cohort_figure.layout.annotations
        if annotation.y > 1
    )
    assert "Min Appearances: 5" in cohort_title
    assert len([trace for trace in cohort_figure.data if trace.type == "box"]) == 4
    assert "Research only (n=12)" in cohort_figure.layout.xaxis.categoryarray
    assert "Silver Lions only (n=6)" in cohort_figure.layout.xaxis.categoryarray
    assert "Both boosters (n=12)" in cohort_figure.layout.xaxis.categoryarray
    assert (
        "higher values are better" in cohort_figure.layout.annotations[0].text.lower()
    )
    assert "mutually exclusive" in cohort_figure.layout.annotations[0].text
    assert (
        "Dotted line shows the no-booster mean"
        in cohort_figure.layout.annotations[0].text
    )
    cohort_figures = [
        cohort_figure,
        create_booster_activation_cohort_figure(
            performance_df,
            "kd_ratio",
            booster_service=booster_service,
        ),
        create_booster_activation_cohort_figure(
            performance_df,
            "rolling_win_rate",
            booster_service=booster_service,
        ),
    ]
    for cohort_figure in cohort_figures:
        assert cohort_figure is not None
        assert cohort_figure.layout.height == 520
        assert cohort_figure.layout.title.text == ""
        assert any(
            "Min Appearances: 5" in annotation.text
            for annotation in cohort_figure.layout.annotations
            if annotation.y > 1
        )
        assert any(annotation.y > 1 for annotation in cohort_figure.layout.annotations)
        assert cohort_figure.layout.margin.t == 120
        assert cohort_figure.layout.margin.b == 120
        assert cohort_figure.layout.xaxis.automargin is True
        assert cohort_figure.layout.yaxis.automargin is True
        assert cohort_figure.layout.xaxis.title.text == "Booster activation cohort"
        assert cohort_figure.layout.annotations[0].y == -0.24
        title_annotation = next(
            annotation
            for annotation in cohort_figure.layout.annotations
            if annotation.y > 1
        )
        title_height = 36 if "<br>" in title_annotation.text else 18
        default_title_y = 1 + (
            cohort_figure.layout.margin.t - title_height - 40
        ) / (
            cohort_figure.layout.height
            - cohort_figure.layout.margin.t
            - cohort_figure.layout.margin.b
        )
        assert title_annotation.y < default_title_y
        reference_lines = _dotted_reference_lines(cohort_figure)
        assert len(reference_lines) == 1
        assert reference_lines[0].y0 == pytest.approx(_no_booster_mean(cohort_figure))
        assert reference_lines[0].y1 == reference_lines[0].y0
        assert reference_lines[0].line.color == PLOTLY_CONCLUSION_COLORS["neutral"]

    win_cohorts = analyze_booster_activation_cohorts(
        performance_df,
        "rolling_win_rate",
        booster_service=booster_service,
    )
    assert win_cohorts is not None
    win_cohorts = win_cohorts.set_index("Cohort")
    assert "Win-rate difference vs no boosters (pp)" in win_cohorts.columns
    assert "95% CI for difference (pp)" in win_cohorts.columns
    assert win_cohorts.loc["Research only", "Matches"] == 12
    assert win_cohorts.loc["Silver Lions only", "Matches"] == 6
    assert win_cohorts.loc["Both boosters", "Matches"] == 12
    assert (
        win_cohorts.loc[
            "Research only",
            "Win rate (%)",
        ]
        == 50
    )
    assert win_cohorts.loc[
        "Research only",
        "95% CI for difference (pp)",
    ].endswith(" pp") is False
