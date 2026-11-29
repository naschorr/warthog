from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pandas as pd

from src.replay_data_explorer import notebook_context


def test_load_notebook_context_builds_shared_notebook_data(
    monkeypatch, tmp_path: Path
) -> None:
    country_filters = ["USA"]
    config = SimpleNamespace(
        player_name="Ranol",
        country_filters=country_filters,
        graph_export_config=object(),
    )
    warthog_config = SimpleNamespace(replay_data_explorer_config=config)
    replay_manager_service = object()
    graph_exporter = object()
    player_performance_df = pd.DataFrame({"scope": ["filtered-player"]})
    player_booster_history_df = pd.DataFrame({"scope": ["all-player-history"]})
    global_performance_df = pd.DataFrame({"scope": ["filtered-global"]})

    confiddle_instance = Mock()
    confiddle_instance.load_config.return_value = warthog_config
    confiddle = Mock(return_value=confiddle_instance)
    service_factory_instance = Mock()
    service_factory_instance.get_replay_manager_service.return_value = replay_manager_service
    service_factory = Mock(return_value=service_factory_instance)
    data_loaders = Mock()
    data_loaders.get_player_performance_data.side_effect = [
        player_performance_df,
        player_booster_history_df,
    ]
    data_loaders.get_global_performance_data.return_value = global_performance_df

    monkeypatch.setattr(notebook_context, "Confiddle", confiddle)
    monkeypatch.setattr(notebook_context, "ServiceFactory", service_factory)
    monkeypatch.setattr(notebook_context, "DataLoaders", Mock(return_value=data_loaders))
    monkeypatch.setattr(notebook_context, "GraphExporter", Mock(return_value=graph_exporter))

    context = notebook_context.load_notebook_context(tmp_path)

    assert context.config is config
    assert context.player_performance_df is player_performance_df
    assert context.player_booster_history_df is player_booster_history_df
    assert context.global_performance_df is global_performance_df
    assert context.graph_exporter is graph_exporter
    service_factory.assert_called_once_with(warthog_config)
    data_loaders.get_player_performance_data.assert_has_calls(
        [call("Ranol", country_filters), call("Ranol")]
    )
    data_loaders.get_global_performance_data.assert_called_once_with(
        country_filters, release_loaded_replays=True
    )
