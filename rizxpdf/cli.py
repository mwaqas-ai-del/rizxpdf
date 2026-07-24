import argparse
import json

from .config import get_settings
from .keys import ApiKeyStore


def main() -> None:
    parser = argparse.ArgumentParser(prog="rizxpdf", description="Manage RizXPDF API keys")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create-key", help="Create a new API key")
    create.add_argument("name")

    subparsers.add_parser("list-keys", help="List API keys")

    enable = subparsers.add_parser("enable-key", help="Enable an API key")
    enable.add_argument("id", type=int)

    disable = subparsers.add_parser("disable-key", help="Disable an API key")
    disable.add_argument("id", type=int)

    args = parser.parse_args()
    store = ApiKeyStore(get_settings().database_path)

    if args.command == "create-key":
        api_key, record = store.create_key(args.name)
        print(json.dumps({"api_key": api_key, "record": record.__dict__}, indent=2))
    elif args.command == "list-keys":
        print(json.dumps([record.__dict__ for record in store.list_keys()], indent=2))
    elif args.command == "enable-key":
        print(json.dumps(store.set_enabled(args.id, True).__dict__, indent=2))
    elif args.command == "disable-key":
        print(json.dumps(store.set_enabled(args.id, False).__dict__, indent=2))


if __name__ == "__main__":
    main()

