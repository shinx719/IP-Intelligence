"""IP Intelligence — точка входа."""

import sys


def main() -> int:
    if len(sys.argv) >= 3 and sys.argv[1] == "--selftest":
        from app.services.selftest import run_selftest

        return run_selftest(sys.argv[2], network="--offline" not in sys.argv)
    from app.ui.app import run

    return run()


if __name__ == "__main__":
    sys.exit(main())
