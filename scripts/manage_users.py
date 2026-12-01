#!/usr/bin/env python3
"""Zarządzanie kontami z linii poleceń (odzyskiwanie dostępu, pierwsze konto).

W kontenerze:  docker compose exec app python scripts/manage_users.py list
               docker compose exec app python scripts/manage_users.py add ania "Ania Goral" --admin
               docker compose exec app python scripts/manage_users.py passwd ania
               docker compose exec app python scripts/manage_users.py disable ania   (enable - przywraca)
Hasło podaje się w zapytaniu (nie jako argument), żeby nie zostało w historii poleceń."""
import argparse
import getpass
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ltl.accounts import Accounts, AuthError  # noqa: E402
from ltl.storage import Store  # noqa: E402


def ask_password() -> str:
    a = getpass.getpass("Hasło (min. 8 znaków): ")
    if a != getpass.getpass("Powtórz hasło: "):
        raise AuthError("Hasła się różnią.")
    return a


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="lista kont")
    a = sub.add_parser("add", help="nowe konto")
    a.add_argument("username"); a.add_argument("display_name"); a.add_argument("--admin", action="store_true")
    for name in ("passwd", "disable", "enable", "admin", "user"):
        x = sub.add_parser(name); x.add_argument("username")
    args = p.parse_args()
    acc = Accounts(Store())
    try:
        if args.cmd == "list":
            for u in acc.list_users():
                print(f"{u['id']:>3}  {u['username']:<20} {u['display_name']:<28} {u['role']:<6} {'aktywne' if u['active'] else 'WYŁĄCZONE'}  format: {u['format_name']}")
            return 0
        if args.cmd == "add":
            u = acc.create_user(args.username, args.display_name, ask_password(), "admin" if args.admin else "user")
            print(f"Utworzono konto {u['username']} ({u['role']}), format ustawień: {u['format_name']}")
            return 0
        users = {u["username"].casefold(): u for u in acc.list_users()}
        u = users.get(args.username.casefold())
        if not u:
            print("Nie ma takiego konta.", file=sys.stderr)
            return 1
        if args.cmd == "passwd":
            acc.set_password(u["id"], ask_password())
        elif args.cmd in ("disable", "enable"):
            acc.update_user(u["id"], active=args.cmd == "enable")
        else:
            acc.update_user(u["id"], role=args.cmd)
        print("Gotowe.")
        return 0
    except AuthError as e:
        print(f"Błąd: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
