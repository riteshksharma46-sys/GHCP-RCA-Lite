"""CLI for managing secrets in the OS keyring (Windows Credential Manager / macOS Keychain)."""

import argparse
import sys

import keyring

SERVICE_NAME = "rca_agent_ghcp"

KNOWN_KEYS = [
    "BITBUCKET_TOKEN",
    "JIRA_PAT",
    "CONFLUENCE_PAT",
    "SPLUNK_TOKEN",
    "SPLUNK_PASSWORD",
    "SPLUNK_SSO_EMAIL",
    "SERVICENOW_PASSWORD",
    "SERVICENOW_TOKEN",
    "JENKINS_API_TOKEN",
]


def cmd_set(key: str) -> None:
    import getpass

    value = getpass.getpass(f"Enter value for {key}: ")
    if not value.strip():
        print("Empty value — skipping.")
        return
    keyring.set_password(SERVICE_NAME, key, value.strip())
    print(f"Stored {key} in keyring service '{SERVICE_NAME}'.")


def cmd_get(key: str) -> None:
    value = keyring.get_password(SERVICE_NAME, key)
    if value:
        masked = value[:4] + "*" * (len(value) - 4) if len(value) > 4 else "****"
        print(f"{key} = {masked}")
    else:
        print(f"{key} — not set")


def cmd_list() -> None:
    print(f"Keyring service: {SERVICE_NAME}")
    print("-" * 40)
    for key in KNOWN_KEYS:
        value = keyring.get_password(SERVICE_NAME, key)
        status = "SET" if value else "NOT SET"
        print(f"  {key:30s} {status}")


def cmd_delete(key: str) -> None:
    try:
        keyring.delete_password(SERVICE_NAME, key)
        print(f"Deleted {key} from keyring.")
    except keyring.errors.PasswordDeleteError:
        print(f"{key} not found in keyring.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage GHCP-RCA-Lite secrets in OS keyring")
    sub = parser.add_subparsers(dest="command", required=True)

    p_set = sub.add_parser("set", help="Set a secret value")
    p_set.add_argument("key", choices=KNOWN_KEYS)

    p_get = sub.add_parser("get", help="Get a secret value (masked)")
    p_get.add_argument("key", choices=KNOWN_KEYS)

    sub.add_parser("list", help="List all known secret keys and their status")

    p_del = sub.add_parser("delete", help="Delete a secret")
    p_del.add_argument("key", choices=KNOWN_KEYS)

    args = parser.parse_args()

    if args.command == "set":
        cmd_set(args.key)
    elif args.command == "get":
        cmd_get(args.key)
    elif args.command == "list":
        cmd_list()
    elif args.command == "delete":
        cmd_delete(args.key)


if __name__ == "__main__":
    main()
