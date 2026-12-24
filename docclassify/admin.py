"""Manage organisations, API keys and document types from the command line."""
import argparse
import sys
from pathlib import Path

from . import doctypes
from .store import MODES, Store, default_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m docclassify.admin", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create-org").add_argument("name")
    create = commands.add_parser("create-key")
    create.add_argument("org_id", type=int)
    create.add_argument("--mode", choices=MODES, required=True)
    commands.add_parser("revoke-key").add_argument("key_id", type=int)
    publish = commands.add_parser("publish")
    publish.add_argument("org_id", type=int)
    publish.add_argument("file", type=Path, help="types in the doctypes.toml format")
    shadow = commands.add_parser("shadow")
    shadow.add_argument("org_id", type=int)
    shadow.add_argument("type_key")
    shadow.add_argument("state", choices=("on", "off"))
    commands.add_parser("usage").add_argument("org_id", type=int)
    return parser


def run(store: Store, args: argparse.Namespace) -> None:
    if args.command == "create-org":
        print(f"Organisation id: {store.create_org(args.name)}")
    elif args.command == "create-key":
        key_id, key = store.create_key(args.org_id, args.mode)
        print(f"Key id: {key_id}\nKey (shown only once): {key}")
    elif args.command == "revoke-key":
        store.revoke_key(args.key_id)
        print(f"Revoked key {args.key_id}")
    elif args.command == "publish":
        for key, version in store.publish(args.org_id, doctypes.load(args.file)).items():
            print(f"{key}: version {version}")
    elif args.command == "shadow":
        store.set_shadow(args.org_id, args.type_key, args.state == "on")
        print(f"Shadow mode for {args.type_key} is {args.state}")
    else:
        print(f"{'mode':<6}{'type':<24}{'version':<9}{'result':<22}{'shadow':<8}count")
        for row in store.usage(args.org_id):
            print(f"{row['mode']:<6}{row['type']:<24}{row['version']:<9}{row['result']:<22}"
                  f"{'yes' if row['shadow'] else 'no':<8}{row['count']}")


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    store = Store(default_path())
    try:
        run(store, args)
    except (ValueError, OSError) as error:  # bad input, including a broken TOML file
        sys.exit(str(error))
    finally:
        store.close()


if __name__ == "__main__":
    main()
