from src.replay_data_explorer.graphs.initialization import *


@ensure_visible_plot_title
def create_swedish_enemy_heavy_tank_count_figure(
    player_performance_df: pd.DataFrame,
    global_performance_df: pd.DataFrame,
) -> go.Figure:
    if player_performance_df.empty:
        print("No player performance data available for plotting")
        return go.Figure()
    if global_performance_df.empty:
        print("No global player performance data available for plotting")
        return go.Figure()

    target_players, _ = get_player_br_limited_graph_data(
        player_performance_df,
        ["session_id", "start_time", "level", "player.country", "player.team"],
        battle_rating_column="player.battle_rating",
    )
    target_battle_ratings = (4.0, 4.3)
    target_players = target_players.loc[
        (target_players["player.country"] == Country.SWEDEN.value)
        & (target_players["player.battle_rating"].round(1).isin(target_battle_ratings))
    ]
    if target_players.empty:
        print("No Swedish 4.0 / 4.3 matches available for plotting")
        return go.Figure()

    rows = []
    for _, target_player in target_players.iterrows():
        target_team = target_player["player.team"]
        if pd.notna(target_team):
            enemy_players = global_performance_df.loc[
                (global_performance_df["session_id"] == target_player["session_id"])
                & global_performance_df["player.team"].notna()
                & (global_performance_df["player.team"] != target_team)
            ]
        else:
            enemy_players = global_performance_df.iloc[0:0]

        heavy_count = 0
        total_vehicles = 0
        search_datetime = pd.to_datetime(target_player["start_time"], errors="coerce")
        for _, enemy in enemy_players.iterrows():
            lineup = enemy["player.lineup"]
            if not isinstance(lineup, list):
                continue
            for vehicle_internal_name in lineup:
                total_vehicles += 1
                vehicle = vehicle_service.get_vehicles_by_internal_name(
                    vehicle_internal_name,
                    search_datetime=search_datetime,
                )
                if (
                    vehicle is not None
                    and vehicle.vehicle_type == VehicleType.HEAVY_TANK
                ):
                    heavy_count += 1

        rows.append(
            {
                "session_id": target_player["session_id"],
                "start_time": search_datetime,
                "level": target_player["level"],
                "battle_rating": round(target_player["player.battle_rating"], 1),
                "enemy_player_count": len(enemy_players),
                "enemy_lineup_vehicle_count": total_vehicles,
                "enemy_heavy_tank_count": heavy_count,
                "enemy_heavy_tank_fraction": (
                    heavy_count / total_vehicles if total_vehicles else 0
                ),
            }
        )

    df = pd.DataFrame(rows)
    if df.empty:
        print("No matching Swedish 4.0 / 4.3 matches available for plotting")
        return go.Figure()

    df = df.sort_values("start_time")
    df["start_time"] = pd.to_datetime(df["start_time"])
    df["enemy_heavy_tank_count"] = df["enemy_heavy_tank_count"].astype(int)
    df["enemy_heavy_tank_fraction"] = (
        df["enemy_heavy_tank_fraction"].astype(float) * 100
    )
    df["enemy_heavy_tank_percent"] = df["enemy_heavy_tank_fraction"].map(
        lambda x: f"{x:.1f}%"
    )
    df["start_time_str"] = df["start_time"].dt.strftime("%Y-%m-%d %H:%M:%S")
    battle_rating_colors = {
        4.0: PLOTLY_BATTLE_RATING_TIER_STATUS_COLORS[BattleRatingTier.BALANCED],
        4.3: PLOTLY_BATTLE_RATING_TIER_STATUS_COLORS[BattleRatingTier.PARTIAL_UPTIER],
    }
    zero_marker_symbols = {4.0: "circle-open", 4.3: "diamond-open"}
    figure = go.Figure()
    for battle_rating, color in battle_rating_colors.items():
        battle_rating_df = df[df["battle_rating"] == battle_rating]
        figure.add_trace(
            go.Bar(
                x=battle_rating_df["start_time"],
                y=battle_rating_df["enemy_heavy_tank_fraction"].tolist(),
                width=24 * 60 * 60 * 1000 * 0.6,
                marker_color=color,
                marker_line_width=0,
                text=battle_rating_df["enemy_heavy_tank_percent"].tolist(),
                textposition="auto",
                hovertemplate=(
                    "Match: %{customdata[0]}<br>Map: %{customdata[1]}<br>BR: %{customdata[2]}<br>"
                    "Enemy heavy tanks: %{customdata[3]}<br>Enemy lineup vehicles: %{customdata[4]}<br>"
                    "Fraction: %{y:.1f}%<extra></extra>"
                ),
                customdata=battle_rating_df[
                    [
                        "session_id",
                        "level",
                        "battle_rating",
                        "enemy_heavy_tank_count",
                        "enemy_lineup_vehicle_count",
                    ]
                ].values,
                name=f"BR {battle_rating:.1f}",
                legendgroup=f"br-{battle_rating:.1f}",
                showlegend=True,
            )
        )

        zero_df = battle_rating_df[battle_rating_df["enemy_heavy_tank_fraction"] == 0]
        figure.add_trace(
            go.Scatter(
                x=zero_df["start_time"].tolist() or [None],
                y=zero_df["enemy_heavy_tank_fraction"].tolist() or [None],
                mode="markers",
                marker=dict(
                    symbol=zero_marker_symbols[battle_rating],
                    color=color,
                    size=12,
                    line=dict(width=2, color=color),
                ),
                hovertemplate=(
                    "Match: %{customdata[0]}<br>Map: %{customdata[1]}<br>BR: %{customdata[2]}<br>"
                    "Enemy heavy tanks: %{customdata[3]}<br>Enemy lineup vehicles: %{customdata[4]}<br>"
                    "Fraction: 0.0%<extra></extra>"
                ),
                customdata=(
                    zero_df[
                        [
                            "session_id",
                            "level",
                            "battle_rating",
                            "enemy_heavy_tank_count",
                            "enemy_lineup_vehicle_count",
                        ]
                    ].values
                    if not zero_df.empty
                    else None
                ),
                name=f"No enemy heavy tanks (BR {battle_rating:.1f})",
                legendgroup=f"br-{battle_rating:.1f}",
                showlegend=True,
            )
        )

    title_filters = OrderedDict()
    title_filters["Battles"] = str(len(df))
    title_filters["Country"] = Country.SWEDEN.value
    title = title_builder.build_title(
        "Enemy Heavy Tank Percentage When Queueing at 4.0/4.3 in Sweden",
        filters=title_filters,
    )

    figure.update_layout(
        title={"text": title, "x": 0.5, "xanchor": "center", "font": {"size": 16}},
        xaxis=dict(title="Match Start Time", type="date", tickformat="%b %Y"),
        yaxis=dict(title="Enemy Heavy Tank Fraction (%)"),
        template=PLOTLY_BASE_TEMPLATE_NAME,
        showlegend=True,
        legend=dict(groupclick="togglegroup"),
        bargap=0.2,
        margin=dict(l=60, r=180, t=90, b=60),
    )
    figure.update_xaxes(tickangle=-45, tickmode="auto", nticks=20)
    return figure
