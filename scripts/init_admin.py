"""Initialize or update the Placement Admin password."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import create_app
from app.security import hash_password


def main() -> None:
    parser = argparse.ArgumentParser(description="Set or update PlaceMind Admin password.")
    parser.add_argument("--password", required=True, help="Admin password")
    parser.add_argument("--name", default="Placement Administrator", help="Admin display name")
    parser.add_argument("--college-code", default="BMSIT", help="Institution code")
    args = parser.parse_args()

    app = create_app()
    repos = app.extensions["repos"]
    college = repos.colleges.get_by_code(args.college_code.upper())
    if not college:
        college = repos.colleges.create(
            {
                "code": args.college_code.upper(),
                "name": "BMS Institute of Technology & Management",
                "is_active": True,
            }
        )

    admins = repos.admins.list(college["id"], order_by="created_at")
    if admins:
        repos.admins.update_by_id(
            college["id"],
            admins[0]["id"],
            {
                "full_name": args.name.strip(),
                "password_hash": hash_password(args.password),
                "is_active": True,
            },
        )
        print(f"Updated admin password for {college['code']}.")
    else:
        repos.admins.create(
            college["id"],
            {
                "email": "placement-admin",
                "full_name": args.name.strip(),
                "password_hash": hash_password(args.password),
                "role": "super_admin",
                "is_active": True,
            },
        )
        print(f"Created admin account for {college['code']}.")


if __name__ == "__main__":
    main()
