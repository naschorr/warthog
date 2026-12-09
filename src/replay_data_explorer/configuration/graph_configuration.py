from src.replay_data_explorer.enums import BattleRatingTier
from src.replay_data_explorer.common import get_graph_width, hex_to_rgba
from src.common.enums import Country

# Define common colors for battle rating tiers
BATTLE_RATING_TIER_COLORS = {
    BattleRatingTier.DOWNTIER: {"hex": "#0A9200"},
    BattleRatingTier.PARTIAL_DOWNTIER: {"hex": "#00C24E"},
    BattleRatingTier.BALANCED: {"hex": "#0000ff"},
    BattleRatingTier.PARTIAL_UPTIER: {"hex": "#FF5A00"},
    BattleRatingTier.UPTIER: {"hex": "#ff0000"},
}

# Define Plotly specific configurations
PLOTLY_BATTLE_RATING_TIER_STATUS_COLORS = {
    BattleRatingTier.DOWNTIER: BATTLE_RATING_TIER_COLORS[BattleRatingTier.DOWNTIER][
        "hex"
    ],
    BattleRatingTier.PARTIAL_DOWNTIER: BATTLE_RATING_TIER_COLORS[
        BattleRatingTier.PARTIAL_DOWNTIER
    ]["hex"],
    BattleRatingTier.BALANCED: BATTLE_RATING_TIER_COLORS[BattleRatingTier.BALANCED][
        "hex"
    ],
    BattleRatingTier.PARTIAL_UPTIER: BATTLE_RATING_TIER_COLORS[
        BattleRatingTier.PARTIAL_UPTIER
    ]["hex"],
    BattleRatingTier.UPTIER: BATTLE_RATING_TIER_COLORS[BattleRatingTier.UPTIER]["hex"],
}

PLOTLY_BATTLE_RATING_TIER_STATUS_ORDER = [
    BattleRatingTier.DOWNTIER,
    BattleRatingTier.PARTIAL_DOWNTIER,
    BattleRatingTier.BALANCED,
    BattleRatingTier.PARTIAL_UPTIER,
    BattleRatingTier.UPTIER,
]

PLOTLY_TRENDLINE_OPACITY = 0.5

PLOTLY_COLOR_SCALE = [
    (0, BATTLE_RATING_TIER_COLORS[BattleRatingTier.BALANCED]["hex"]),
    (1, BATTLE_RATING_TIER_COLORS[BattleRatingTier.PARTIAL_UPTIER]["hex"]),
]

PLOTLY_SINGLE_COLOR = hex_to_rgba(
    BATTLE_RATING_TIER_COLORS[BattleRatingTier.BALANCED]["hex"], 0.75
)
PLOTLY_BASE_TEMPLATE_NAME = "warthog"
PLOTLY_BASE_TITLE_Y = 0.92
PLOTLY_AXIS_TITLE_STANDOFF = 20
PLOTLY_BASE_TOP_MARGIN = 120
PLOTLY_BASE_BOTTOM_MARGIN = 80
PLOTLY_BASE_LAYOUT = {
    "paper_bgcolor": "white",
    "plot_bgcolor": "white",
    "font": {"family": "Arial, sans-serif", "size": 12, "color": "#2a3f5f"},
    "title": {
        "x": 0.5,
        "xanchor": "center",
        "y": PLOTLY_BASE_TITLE_Y,
        "yanchor": "top",
        "font": {"size": 16},
        "automargin": True,
    },
    "colorway": [PLOTLY_SINGLE_COLOR, PLOTLY_COLOR_SCALE[-1][1]],
    "xaxis": {
        "automargin": True,
        "gridcolor": "lightgray",
        "gridwidth": 1,
        "title": {"standoff": PLOTLY_AXIS_TITLE_STANDOFF},
        "zeroline": False,
    },
    "yaxis": {
        "automargin": True,
        "gridcolor": "lightgray",
        "gridwidth": 1,
        "title": {"standoff": PLOTLY_AXIS_TITLE_STANDOFF},
        "zeroline": False,
    },
    "margin": {
        "l": 80,
        "r": 40,
        "t": PLOTLY_BASE_TOP_MARGIN,
        "b": PLOTLY_BASE_BOTTOM_MARGIN,
        "pad": 10,
    },
}

PLOTLY_COUNTRY_COLORS = {
    Country.USA.value: "#1f77b4",
    Country.GERMANY.value: "#ff7f0e",
    Country.RUSSIA.value: "#d62728",
    Country.UK.value: "#2ca02c",
    Country.JAPAN.value: "#9467bd",
    Country.CHINA.value: "#8c564b",
    Country.ITALY.value: "#e377c2",
    Country.FRANCE.value: "#17becf",
    Country.SWEDEN.value: "#bcbd22",
    Country.ISRAEL.value: "#7f7f7f",
}

PLOTLY_CONCLUSION_COLORS = {
    "good": BATTLE_RATING_TIER_COLORS[BattleRatingTier.DOWNTIER]["hex"],
    "neutral": "#808080",
    "bad": BATTLE_RATING_TIER_COLORS[BattleRatingTier.UPTIER]["hex"],
}

MINIMUM_ITEMS_FOR_PLOTTING = 10
BATTLE_RATING_AXIS_PADDING = 0.15

# Marker symbol per battle outcome (Plotly symbol names)
PLOTLY_BATTLE_OUTCOME_SYMBOLS = {
    "success": "circle",
    "fail": "x",
    "left": "diamond",
}

# Display names per battle outcome
PLOTLY_BATTLE_OUTCOME_DISPLAY = {
    "success": "Victory",
    "fail": "Defeat",
    "left": "Left Early",
}

# Ordered list of outcomes for consistent legend ordering
PLOTLY_BATTLE_OUTCOME_ORDER = ["success", "fail", "left"]

# Transaction overlay colors (shades of orange) keyed by TransactionFlavor value
PLOTLY_TRANSACTION_COLORS = {
    "golden_eagles": "#FF8C00",  # dark orange
    "gjn": "#E85D04",  # vivid orange
    "premium_vehicle": "#FF6600",  # burnt orange
    "premium_account": "#FFA500",  # orange
    "pack": "#FFD700",  # gold
    "crew_slot": "#FFAA33",  # amber
    "battle_pass": "#E65C00",  # deep orange
}

# Display names for transactions used in legends
PLOTLY_TRANSACTION_DISPLAY = {
    "golden_eagles": "Golden Eagles",
    "gjn": "GJN",
    "premium_vehicle": "Premium Vehicle",
    "premium_account": "Premium Account",
    "pack": "Pack",
    "crew_slot": "Crew Slot",
    "battle_pass": "Battle Pass",
}

# Standard graph widths by flavor
PLOTLY_GRAPH_WIDTH = {
    "heatmap": 1200,  # Minimum width for heatmaps (they scale dynamically)
    "pie": 800,
    "compact": 800,  # Simple charts without complex legends
    "default": 1000,
}
