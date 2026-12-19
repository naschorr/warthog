import logging
import traceback

from src.common.factories import ServiceFactory

logger = logging.getLogger(__name__)


class WarthogDataGrabber:
    """Runs the shared vehicle and map data collection pipeline."""

    def __init__(self):
        service_factory = ServiceFactory()
        service_factory.create_logging_service()
        self._data_grabber_orchestrator = (
            service_factory.get_data_grabber_orchestrator()
        )

    def start_collection(self) -> None:
        self._data_grabber_orchestrator.run_orchestrator()


def main() -> int:
    try:
        logger.info("Starting Warthog Data Grabber...")
        data_grabber = WarthogDataGrabber()
        data_grabber.start_collection()
        logger.info("Processing complete.")
        return 0
    except Exception as error:
        logger.error("Error processing Datamine data: %s", error)
        logger.error(traceback.format_exc())
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
