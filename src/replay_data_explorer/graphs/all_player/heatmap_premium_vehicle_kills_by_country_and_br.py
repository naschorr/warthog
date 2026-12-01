from src.replay_data_explorer.graphs.all_player.vehicle_performance import (
    get_vehicle_performance_observations,
)
from src.replay_data_explorer.graphs.initialization import *


@ensure_visible_plot_title
def create_heatmap_premium_vehicle_kills_by_country_and_br(
    global_performance_df: pd.DataFrame, *, country_filters=[]
):
    """Compare mean kills recorded for premium and non-premium vehicles by country and BR."""
    if global_performance_df.empty:
        print("No performance data available for plotting")
        return None

    observations = get_vehicle_performance_observations(global_performance_df)
    if observations.empty:
        print("No vehicle performance data available for plotting")
        return None

    player_class_data = (
        observations.groupby(
            ["player_row_id", "country", "battle_rating", "is_premium"],
            as_index=False,
        )["kills"]
        .sum()
    )
    class_summary = (
        player_class_data.groupby(
            ["country", "battle_rating", "is_premium"], as_index=False
        )
        .agg(
            mean_kills=("kills", "mean"),
            player_replays=("player_row_id", "nunique"),
        )
    )
    premium_data = class_summary[class_summary["is_premium"]].drop(
        columns="is_premium"
    )
    premium_data = premium_data.rename(
        columns={
            "mean_kills": "premium_mean",
            "player_replays": "premium_count",
        }
    )
    non_premium_data = class_summary[~class_summary["is_premium"]].drop(
        columns="is_premium"
    )
    non_premium_data = non_premium_data.rename(
        columns={
            "mean_kills": "non_premium_mean",
            "player_replays": "non_premium_count",
        }
    )
    heatmap_data = premium_data.merge(
        non_premium_data,
        on=["country", "battle_rating"],
        how="outer",
    )
    for column in (
        "premium_count",
        "non_premium_count",
        "premium_mean",
        "non_premium_mean",
    ):
        heatmap_data[column] = heatmap_data[column].fillna(0)

    valid_mask = (heatmap_data["premium_count"] >= MINIMUM_ITEMS_FOR_PLOTTING) & (
        heatmap_data["non_premium_count"] >= MINIMUM_ITEMS_FOR_PLOTTING
    )
    heatmap_data["kill_difference"] = np.nan
    heatmap_data.loc[valid_mask, "kill_difference"] = (
        heatmap_data.loc[valid_mask, "premium_mean"]
        - heatmap_data.loc[valid_mask, "non_premium_mean"]
    )
    heatmap_data = heatmap_data[
        heatmap_data["premium_count"] + heatmap_data["non_premium_count"]
        >= MINIMUM_ITEMS_FOR_PLOTTING * 2
    ]
    if heatmap_data.empty:
        print("Insufficient vehicle data for premium kill heatmap")
        return None

    available_countries = sorted(observations["country"].dropna().unique(), reverse=True)
    available_brs = sorted(observations["battle_rating"].dropna().unique())
    difference_pivot = heatmap_data.pivot(
        index="country", columns="battle_rating", values="kill_difference"
    ).reindex(index=available_countries, columns=available_brs)
    premium_count_pivot = heatmap_data.pivot(
        index="country", columns="battle_rating", values="premium_count"
    ).reindex(index=available_countries, columns=available_brs).fillna(0)
    non_premium_count_pivot = heatmap_data.pivot(
        index="country", columns="battle_rating", values="non_premium_count"
    ).reindex(index=available_countries, columns=available_brs).fillna(0)
    premium_mean_pivot = heatmap_data.pivot(
        index="country", columns="battle_rating", values="premium_mean"
    ).reindex(index=available_countries, columns=available_brs)
    non_premium_mean_pivot = heatmap_data.pivot(
        index="country", columns="battle_rating", values="non_premium_mean"
    ).reindex(index=available_countries, columns=available_brs)

    hover_text = []
    for i, country in enumerate(available_countries):
        row_text = []
        for j, br in enumerate(available_brs):
            difference = difference_pivot.iloc[i, j]
            premium_count = premium_count_pivot.iloc[i, j]
            non_premium_count = non_premium_count_pivot.iloc[i, j]
            premium_mean = premium_mean_pivot.iloc[i, j]
            non_premium_mean = non_premium_mean_pivot.iloc[i, j]
            if (
                pd.isna(difference)
                or premium_count < MINIMUM_ITEMS_FOR_PLOTTING
                or non_premium_count < MINIMUM_ITEMS_FOR_PLOTTING
            ):
                row_text.append(
                    f"Country: {country}<br>"
                    + f"Player Battle Rating: {br:.1f}<br>"
                    + "Insufficient data<br>"
                    + f"Premium vehicle player-replays: {int(premium_count)}<br>"
                    + f"Non-premium vehicle player-replays: {int(non_premium_count)}<br>"
                    + f"(Need ≥{MINIMUM_ITEMS_FOR_PLOTTING} each)"
                )
            else:
                row_text.append(
                    f"Country: {country}<br>"
                    + f"Player Battle Rating: {br:.1f}<br>"
                    + f"Premium Mean Kills: {premium_mean:.2f}<br>"
                    + f"Non-Premium Mean Kills: {non_premium_mean:.2f}<br>"
                    + f"Premium − Non-Premium: {difference:.2f}<br>"
                    + f"Player-Replays: {int(premium_count)} premium, "
                    + f"{int(non_premium_count)} non-premium"
                )
        hover_text.append(row_text)

    fig = go.Figure(
        data=go.Heatmap(
            z=difference_pivot.values,
            x=[f"{br:.1f}" for br in available_brs],
            y=available_countries,
            colorscale=PLOTLY_COLOR_SCALE,
            hovertemplate="%{customdata}<extra></extra>",
            customdata=hover_text,
            showscale=True,
            colorbar=dict(
                title=dict(text="Kill Delta", font=dict(size=12)),
                tickfont=dict(size=10),
            ),
        )
    )

    title_filters = OrderedDict()
    title_filters["Player-Replays"] = str(observations["player_row_id"].nunique())
    title_filters["Unique Players"] = str(observations["player_identity"].nunique())
    if country_filters:
        title_filters[f"Countr{'y' if len(country_filters) == 1 else 'ies'}"] = ", ".join(
            country.value for country in country_filters
        )
    title = title_builder.build_title(
        "Premium vs Non-Premium Vehicle Mean Kills by Country and Player Battle Rating",
        filters=title_filters,
    )

    fig.update_layout(
        title={"text": title, "x": 0.5, "xanchor": "center", "font": {"size": 16}},
        xaxis=dict(
            title="Player Battle Rating",
            side="bottom",
            tickangle=45 if len(available_brs) > 10 else 0,
            **get_battle_rating_category_axis_options(available_brs),
        ),
        yaxis=dict(title="Country", side="left"),
        width=max(get_graph_width("heatmap"), len(available_brs) * 40),
        height=max(400, len(available_countries) * 60),
        plot_bgcolor="white",
        margin=dict(l=100, r=100, t=80, b=100),
    )

    annotations = []
    for i, _ in enumerate(available_countries):
        for j, _ in enumerate(available_brs):
            difference = difference_pivot.iloc[i, j]
            premium_count = premium_count_pivot.iloc[i, j]
            non_premium_count = non_premium_count_pivot.iloc[i, j]
            if (
                not pd.isna(difference)
                and premium_count >= MINIMUM_ITEMS_FOR_PLOTTING
                and non_premium_count >= MINIMUM_ITEMS_FOR_PLOTTING
            ):
                annotations.append(
                    dict(
                        x=j,
                        y=i,
                        text=f"{difference:+.2f}",
                        showarrow=False,
                        font=dict(color="white", size=10),
                        xanchor="center",
                        yanchor="middle",
                    )
                )
    fig.update_layout(annotations=annotations)

    return fig
