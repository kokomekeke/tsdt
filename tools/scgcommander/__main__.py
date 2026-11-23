"""python tools/scgcommander <config.json>

Takes the config of scgserver, so it reaches the same broker and topics
"""

import argparse
import sys

from config import ConfigError, load_config


def main():
    parser = argparse.ArgumentParser(
        prog="scgcommander",
        description="terminal client that sends commands to scgserver through its broker",
    )
    parser.add_argument("config_path", help="path to the scgserver configuration .json")
    args = parser.parse_args()

    try:
        config = load_config(args.config_path)
    except ConfigError as e:
        print(f"config: {e}", file=sys.stderr)
        return 1

    # after the config, so a missing package does not hide a bad path
    try:
        from app import CommanderApp
    except ImportError as e:
        print(f"{e}\ninstall the packages with: pip install -r tools/scgcommander/requirements.txt", file=sys.stderr)
        return 1

    CommanderApp(config).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
