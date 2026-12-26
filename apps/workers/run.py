import argparse
import sys

from dramatiq.cli import main as dramatiq_main

from backend.core.logging import configure_logging


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(description="Run Gnapak Dramatiq workers")
    parser.add_argument(
        "--queues",
        nargs="+",
        default=["ingestion", "extraction", "consolidation"],
        help="Queues to consume",
    )
    parser.add_argument("--processes", type=int, default=1)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()

    sys.argv = [
        "dramatiq",
        "apps.workers.tasks",
        "--queues",
        *args.queues,
        "--processes",
        str(args.processes),
        "--threads",
        str(args.threads),
    ]
    dramatiq_main()


if __name__ == "__main__":
    main()
