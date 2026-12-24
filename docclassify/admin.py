"""Manage organisations, people, API keys and document types from the command line."""
import argparse
import sys
from pathlib import Path

from . import auth, doctypes
from .accounts import ROLES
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
    invite = commands.add_parser("invite", help="print a link that creates a console account")
    invite.add_argument("org_id", type=int)
    invite.add_argument("email")
    invite.add_argument("--role", choices=ROLES, default="member")
    commands.add_parser("reset-password", help="print a one-time link").add_argument("email")
    limit = commands.add_parser("set-plan-limit", help="checks a month")
    limit.add_argument("org_id", type=int)
    limit.add_argument("limit", type=int)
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
    elif args.command == "invite":
        token = store.create_invite(args.org_id, args.email, args.role)
        print(f"Invite link, works once, for 7 days:\n{auth.base_url()}/invite/{token}")
    elif args.command == "reset-password":
        token = store.create_reset(args.email)
        name, org = store.account(args.email)
        print(f"This is the account of {name} in {org}. Check that this is who asked: addresses are not verified.")
        print(f"Reset link, works once, for 24 hours:\n{auth.base_url()}/reset/{token}")
    elif args.command == "set-plan-limit":
        store.set_plan_limit(args.org_id, args.limit)
        print(f"Plan limit for organisation {args.org_id}: {args.limit} checks a month")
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
