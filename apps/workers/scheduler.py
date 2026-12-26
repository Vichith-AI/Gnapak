import time

from backend.core.logging import configure_logging, get_logger

logger = get_logger(__name__)


def main() -> None:
    configure_logging()
    logger.info("Gnapak scheduler started")
    while True:
        time.sleep(60)


if __name__ == "__main__":
    main()
