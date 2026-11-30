import plotly.graph_objects as go
import plotly.io as pio
import pytest
from plotly.subplots import make_subplots

from src.replay_data_explorer.graphs import initialization
from src.replay_data_explorer.configuration.graph_configuration import (
    PLOTLY_AXIS_TITLE_STANDOFF,
    PLOTLY_BASE_BOTTOM_MARGIN,
    PLOTLY_BASE_TOP_MARGIN,
    PLOTLY_BASE_TEMPLATE_NAME,
    PLOTLY_COLOR_SCALE,
    PLOTLY_SINGLE_COLOR,
)


def test_graph_initialization_applies_shared_plotly_template():
    assert pio.templates.default == PLOTLY_BASE_TEMPLATE_NAME

    template = pio.templates[PLOTLY_BASE_TEMPLATE_NAME]
    assert template.layout.paper_bgcolor == "white"
    assert template.layout.plot_bgcolor == "white"
    assert template.layout.title.font.size == 16
    assert template.layout.title.x == 0.5
    assert template.layout.title.y == 0.92
    assert template.layout.xaxis.automargin is True
    assert template.layout.xaxis.title.standoff == PLOTLY_AXIS_TITLE_STANDOFF
    assert template.layout.yaxis.gridcolor == "lightgray"
    assert template.layout.yaxis.title.standoff == PLOTLY_AXIS_TITLE_STANDOFF
    assert template.layout.margin.b == PLOTLY_BASE_BOTTOM_MARGIN
    assert template.layout.margin.t == PLOTLY_BASE_TOP_MARGIN
    assert list(template.layout.colorway) == [
        PLOTLY_SINGLE_COLOR,
        PLOTLY_COLOR_SCALE[-1][1],
    ]
    assert template.data.heatmap[0].colorscale == tuple(PLOTLY_COLOR_SCALE)

    figure = go.Figure()
    assert figure.layout.template.layout.plot_bgcolor == "white"


def test_graph_factory_renders_title_and_filter_subtitle_as_annotation():
    @initialization.ensure_visible_plot_title
    def create_figure():
        figure = go.Figure()
        figure.update_layout(
            title_text=(
                "Score vs Battle Rating"
                "<br><span style='font-size: 12px;'>(Player: Ranol)</span>"
            )
        )
        return figure

    figure = create_figure()

    assert figure.layout.title.text == ""
    assert len(figure.layout.annotations) == 1
    title = figure.layout.annotations[0]
    assert title.text == (
        "Score vs Battle Rating"
        "<br><span style='font-size: 12px;'>(Player: Ranol)</span>"
    )
    assert title.x == 0.5
    assert title.y == pytest.approx(
        1 + (PLOTLY_BASE_TOP_MARGIN - 36 - 40) / (450 - 120 - 80)
    )
    assert title.xref == "paper"
    assert title.yref == "paper"
    assert figure.layout.margin.t == PLOTLY_BASE_TOP_MARGIN
    assert figure.layout.margin.b == PLOTLY_BASE_BOTTOM_MARGIN


def test_graph_factory_applies_axis_spacing_and_balances_vertical_margins():
    @initialization.ensure_visible_plot_title
    def create_figure():
        figure = make_subplots(rows=1, cols=2)
        figure.add_trace(go.Scatter(x=[0], y=[0]), row=1, col=1)
        figure.add_trace(go.Scatter(x=[0], y=[0]), row=1, col=2)
        figure.update_xaxes(title_text="X axis")
        figure.update_yaxes(title_text="Y axis")
        figure.update_layout(
            title_text="Two-panel graph",
            margin={"t": 140, "b": 80},
        )
        return figure

    figure = create_figure()

    assert figure.layout.margin.t == 140
    assert figure.layout.margin.b == 80
    title = next(
        annotation for annotation in figure.layout.annotations if annotation.y > 1
    )
    assert title.y == pytest.approx(1 + (140 - 18 - 40) / (450 - 140 - 80))
    for axis in (
        figure.layout.xaxis,
        figure.layout.xaxis2,
        figure.layout.yaxis,
        figure.layout.yaxis2,
    ):
        assert axis.title.standoff == PLOTLY_AXIS_TITLE_STANDOFF
        assert axis.automargin is True
