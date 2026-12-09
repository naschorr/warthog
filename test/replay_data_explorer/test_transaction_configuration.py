import src.common.configuration as common_configuration
from src.replay_data_explorer.configuration.configuration_models import (
    ActivationFlavor,
    TransactionFlavor,
    TransactionGJN,
    WarthogReplayDataExplorerConfig,
)


def test_gjn_purchase_transaction_is_accepted_by_config():
    assert "replay_data_explorer_config" in common_configuration.WarthogConfig.model_fields

    config = WarthogReplayDataExplorerConfig.model_validate(
        {
            "transactions": [
                {
                    "flavor": "gjn",
                    "activation": "purchase",
                    "amount": 15,
                    "timestamp": "2026-12-06T22:51:00.000-07:00",
                    "value": 21.44,
                    "currency": "usd",
                }
            ]
        }
    )

    transaction = config.transactions[0]
    assert isinstance(transaction, TransactionGJN)
    assert transaction.flavor == TransactionFlavor.GJN
    assert transaction.activation == ActivationFlavor.PURCHASE
    assert transaction.amount == 15
