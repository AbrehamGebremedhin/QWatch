"""Operator CLI: qwatch-cloud gen-key | init-db | add-tenant <name> [--github-token TOK]
| dev-login | serve"""

import argparse
import sys

from cryptography.fernet import Fernet

from . import db, security, tiers


def main():
    ap = argparse.ArgumentParser(prog="qwatch-cloud")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("gen-key", help="Print a fresh Fernet secret key for QWATCH_CLOUD_SECRET_KEY")
    sub.add_parser("init-db", help="Create the database tables")
    at = sub.add_parser("add-tenant", help="Provision a tenant; prints its API key ONCE")
    at.add_argument("name")
    at.add_argument("--tier", default=tiers.DEFAULT_TIER, choices=list(tiers.TIERS),
                    help="Plan tier (default: free)")
    at.add_argument("--github-token", help="Tenant GitHub token (stored encrypted at rest)")
    dl = sub.add_parser("dev-login", help="Local development: mint a dashboard session without "
                                          "registering a GitHub App")
    dl.add_argument("--login", default="dev", help="GitHub login to show in the dashboard")
    dl.add_argument("--tier", default="pro", choices=list(tiers.TIERS),
                    help="Plan tier for the account (default: pro, so gated features are visible)")

    srv = sub.add_parser("serve", help="Run the API server")
    srv.add_argument("--host", default="127.0.0.1")
    srv.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()

    if args.cmd == "gen-key":
        print(Fernet.generate_key().decode())
    elif args.cmd == "init-db":
        db.init_db()
        print("database initialized")
    elif args.cmd == "add-tenant":
        if args.github_token and not tiers.get(args.tier).get("secrets"):
            sys.exit(f"the '{args.tier}' tier does not include secret custody — "
                     f"omit --github-token or use a paid tier")
        key = security.new_api_key()
        enc = security.encrypt(args.github_token) if args.github_token else None
        tid = db.create_tenant(args.name, security.hash_key(key), enc, tier=args.tier)
        print(f"tenant {args.name} created: {tid} (tier: {args.tier})")
        print(f"API key (shown once, store it now): {key}")
    elif args.cmd == "dev-login":
        # Not a bypass: this signs a normal session with the server's own secret key, so running
        # it already requires the key. It exists because the real login is a GitHub App install,
        # which is a lot of setup before you can look at the dashboard on your own machine.
        db.init_db()
        tid = db.upsert_account_from_install("dev-local", args.login)  # fixed id = idempotent
        db.set_tier(tid, args.tier)
        print(f"account {tid} ({args.login}, tier: {args.tier})\n")
        print("Set this cookie on localhost, then open http://localhost:3000/app —")
        print("DevTools > Application > Cookies > http://localhost:3000, add:\n")
        print(f"  name   qw_session\n  value  {security.sign_session(tid)}\n  domain localhost\n"
              "  path   /\n")
        print("Cookies ignore the port, so one entry covers the dashboard (3000) and the API "
              "(8000).\nUse 'localhost' for both, never 127.0.0.1 — they are different hosts to "
              "the cookie jar.")
    elif args.cmd == "serve":
        import uvicorn
        uvicorn.run("qwatch_cloud.api:app", host=args.host, port=args.port)


if __name__ == "__main__":
    sys.exit(main())
