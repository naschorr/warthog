from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from confiddle import (
    Confiddle,
    ConfiddleConfigModel,
    JsonProviderConfig,
    ProviderConfigModel,
)

from src.common.configuration import WarthogConfig
from src.common.factories import ServiceFactory
from src.replay_data_explorer.configuration.configuration_models import (
    WarthogReplayDataExplorerConfig,
)
from src.replay_data_explorer.services import DataLoaders, GraphExporter


@dataclass(frozen=True)
class ReplayExplorerNotebookContext:
    config: WarthogReplayDataExplorerConfig
    player_performance_df: pd.DataFrame
    player_booster_history_df: pd.DataFrame
    global_performance_df: pd.DataFrame
    graph_exporter: GraphExporter


def load_notebook_context(
    config_directory: Path,
    *,
    include_booster_history: bool = False,
    include_all_global_countries: bool = False,
) -> ReplayExplorerNotebookContext:
    confiddle = Confiddle(
        ConfiddleConfigModel(
            app=ProviderConfigModel(
                json_file_provider=JsonProviderConfig(directory_path=config_directory)
            )
        )
    )
    warthog_config = confiddle.load_config(WarthogConfig)
    config = warthog_config.replay_data_explorer_config

    replay_manager_service = ServiceFactory(warthog_config).get_replay_manager_service()
    data_loaders = DataLoaders(replay_manager_service)
    graph_exporter = GraphExporter(graph_export_config=config.graph_export_config)

    player_performance_df = data_loaders.get_player_performance_data(
        config.player_name, config.country_filters
    )
    player_booster_history_df = (
        data_loaders.get_player_performance_data(config.player_name)
        if include_booster_history
        else pd.DataFrame()
    )
    global_country_filters = (
        [] if include_all_global_countries else config.country_filters
    )
    global_performance_df = data_loaders.get_global_performance_data(
        global_country_filters, release_loaded_replays=True
    )

    return ReplayExplorerNotebookContext(
        config=config,
        player_performance_df=player_performance_df,
        player_booster_history_df=player_booster_history_df,
        global_performance_df=global_performance_df,
        graph_exporter=graph_exporter,
    )
