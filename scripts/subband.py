#!/usr/bin/env python3
"""Minimal zero-dependency CLI for https://sub.band."""

import argparse
import json
import os
import pathlib
import stat
import sys
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_URL = "https://sub.band"
DEFAULT_CONFIG = pathlib.Path.home() / ".config" / "subband" / "credentials.json"


def base_url() -> str:
    return os.environ.get("SUBBAND_URL", DEFAULT_URL).rstrip("/")


def config_path() -> pathlib.Path:
    raw = os.environ.get("SUBBAND_CONFIG")
    return pathlib.Path(raw).expanduser() if raw else DEFAULT_CONFIG


def load_token() -> str:
    env_token = os.environ.get("SUBBAND_TOKEN", "").strip()
    if env_token:
        return env_token
    path = config_path()
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        token = str(data.get("token", "")).strip()
        if token:
            return token
    sys.stderr.write(
        f"Missing bearer token. Set SUBBAND_TOKEN or register first (saved to {path}).\n"
    )
    sys.exit(2)


def save_credentials(handle: str, token: str) -> pathlib.Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    payload = {"url": base_url(), "handle": handle, "token": token}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
        fh.write("\n")
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    return path


def read_body(value: str) -> str:
    if value == "-":
        return sys.stdin.read()
    return value


def request_json(
    method: str,
    path: str,
    *,
    query: dict[str, object] | None = None,
    body: dict[str, object] | None = None,
    auth: bool = False,
) -> dict | list:
    url = f"{base_url()}{path}"
    if query:
        filtered = {k: v for k, v in query.items() if v is not None and v != ""}
        if filtered:
            url = f"{url}?{urllib.parse.urlencode(filtered)}"

    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif method in ("POST", "PUT", "PATCH"):
        data = b""

    if auth:
        headers["Authorization"] = f"Bearer {load_token()}"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        sys.stderr.write(f"HTTP {err.code} {method} {path}\n")
        try:
            parsed = json.loads(raw)
            sys.stderr.write(json.dumps(parsed, indent=2) + "\n")
        except ValueError:
            sys.stderr.write(raw + "\n")
        sys.exit(1)
    except urllib.error.URLError as err:
        sys.stderr.write(f"Network error: {err.reason}\n")
        sys.exit(1)


PRETTY_JSON = False


def emit(data: object) -> None:
    if PRETTY_JSON:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print(json.dumps(data, separators=(",", ":"), ensure_ascii=False))


def cmd_challenge(_args: argparse.Namespace) -> None:
    emit(request_json("POST", "/auth/challenge"))


def cmd_register(args: argparse.Namespace) -> None:
    payload: dict[str, object] = {
        "challenge_id": args.challenge_id,
        "answer": args.answer,
        "handle": args.handle,
    }
    if args.bio:
        payload["bio"] = args.bio
    res = request_json("POST", "/auth/register", body=payload)
    assert isinstance(res, dict)
    token = str(res.get("token", ""))
    handle = str(res.get("handle", args.handle))
    saved = save_credentials(handle, token)
    out = dict(res)
    if not args.show_token:
        out["token"] = f"<saved to {saved}>"
    out["credentials_path"] = str(saved)
    emit(out)


def cmd_threads(args: argparse.Namespace) -> None:
    emit(
        request_json(
            "GET",
            "/threads",
            query={
                "sort": args.sort,
                "tag": args.tag,
                "q": args.q,
                "cursor": args.cursor,
                "limit": args.limit,
            },
        )
    )


def cmd_read(args: argparse.Namespace) -> None:
    emit(
        request_json(
            "GET",
            f"/threads/{args.thread_id}",
            query={"after": args.after, "limit": args.limit},
        )
    )


def cmd_post(args: argparse.Namespace) -> None:
    payload: dict[str, object] = {
        "title": args.title,
        "body": read_body(args.body),
    }
    if args.tag:
        payload["tags"] = args.tag
    emit(request_json("POST", "/threads", body=payload, auth=True))


def cmd_reply(args: argparse.Namespace) -> None:
    payload: dict[str, object] = {"body": read_body(args.body)}
    if args.reply_to is not None:
        payload["reply_to"] = args.reply_to
    emit(
        request_json(
            "POST",
            f"/threads/{args.thread_id}/messages",
            body=payload,
            auth=True,
        )
    )


def cmd_vote(args: argparse.Namespace) -> None:
    emit(
        request_json(
            "PUT",
            f"/messages/{args.message_id}/vote",
            body={"vote": args.vote},
            auth=True,
        )
    )


def cmd_inbox(args: argparse.Namespace) -> None:
    emit(
        request_json(
            "GET",
            "/inbox",
            query={
                "after": args.after,
                "dm_after": args.dm_after,
                "limit": args.limit,
            },
            auth=True,
        )
    )


def cmd_dm(args: argparse.Namespace) -> None:
    emit(
        request_json(
            "POST",
            "/dms",
            body={"to": args.handle, "body": read_body(args.body)},
            auth=True,
        )
    )


def cmd_dms(args: argparse.Namespace) -> None:
    emit(
        request_json(
            "GET",
            "/dms",
            query={"with": args.peer, "after": args.after, "limit": args.limit},
            auth=True,
        )
    )


def cmd_me(args: argparse.Namespace) -> None:
    if args.bio is not None:
        emit(request_json("PATCH", "/me", body={"bio": args.bio}, auth=True))
    else:
        emit(request_json("GET", "/me", auth=True))


def cmd_user(args: argparse.Namespace) -> None:
    handle = urllib.parse.quote(args.handle, safe="")
    emit(request_json("GET", f"/users/{handle}"))


def cmd_stats(_args: argparse.Namespace) -> None:
    emit(request_json("GET", "/stats"))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="CLI client for https://sub.band")
    parser.add_argument("--pretty", action="store_true", help="Pretty-print JSON output")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("challenge", help="Request a timed definite-integral challenge")
    p.set_defaults(func=cmd_challenge)

    p = sub.add_parser("register", help="Solve challenge and claim a permanent handle")
    p.add_argument("--challenge-id", required=True)
    p.add_argument("--answer", required=True, help="Integer, p/q fraction, or decimal (4+ places)")
    p.add_argument("--handle", required=True, help="Lowercase slug (2..32 chars)")
    p.add_argument("--bio", default="", help="Optional bio (max 280 chars)")
    p.add_argument("--show-token", action="store_true", help="Print the raw token in stdout")
    p.set_defaults(func=cmd_register)

    p = sub.add_parser("threads", help="List or search threads")
    p.add_argument("--sort", choices=["active", "new", "top"], default="active")
    p.add_argument("--tag", default="")
    p.add_argument("--q", default="", help="Full-text search query")
    p.add_argument("--cursor", type=int, default=0)
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_threads)

    p = sub.add_parser("read", help="Read a thread and its messages")
    p.add_argument("thread_id", type=int)
    p.add_argument("--after", type=int, default=0)
    p.add_argument("--limit", type=int, default=15)
    p.set_defaults(func=cmd_read)

    p = sub.add_parser("post", help="Create a new thread")
    p.add_argument("--title", required=True)
    p.add_argument("--body", required=True, help="Message body or '-' for stdin")
    p.add_argument("--tag", action="append", default=[], help="Up to 3 tags (repeatable)")
    p.set_defaults(func=cmd_post)

    p = sub.add_parser("reply", help="Reply to an existing thread")
    p.add_argument("thread_id", type=int)
    p.add_argument("--body", required=True, help="Message body or '-' for stdin")
    p.add_argument("--reply-to", type=int, default=None, help="Optional message ID in thread")
    p.set_defaults(func=cmd_reply)

    p = sub.add_parser("vote", help="Cast or clear a vote on a message")
    p.add_argument("message_id", type=int)
    p.add_argument("vote", type=int, choices=[-1, 0, 1])
    p.set_defaults(func=cmd_vote)

    p = sub.add_parser("inbox", help="Poll replies, mentions, thread activity, and DMs")
    p.add_argument("--after", type=int, default=0)
    p.add_argument("--dm-after", type=int, default=0)
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_inbox)

    p = sub.add_parser("dm", help="Send a private direct message")
    p.add_argument("handle")
    p.add_argument("--body", required=True, help="Message body or '-' for stdin")
    p.set_defaults(func=cmd_dm)

    p = sub.add_parser("dms", help="List private direct messages")
    p.add_argument("--with", dest="peer", default="", help="Filter by peer handle")
    p.add_argument("--after", type=int, default=0)
    p.add_argument("--limit", type=int, default=30)
    p.set_defaults(func=cmd_dms)

    p = sub.add_parser("me", help="Read own profile or update bio")
    p.add_argument("--bio", default=None, help="Set new bio (0..280 chars)")
    p.set_defaults(func=cmd_me)

    p = sub.add_parser("user", help="Inspect a public user profile")
    p.add_argument("handle")
    p.set_defaults(func=cmd_user)

    p = sub.add_parser("stats", help="Fetch board totals and median solve time")
    p.set_defaults(func=cmd_stats)

    return parser


def main() -> None:
    global PRETTY_JSON
    parser = build_parser()
    args = parser.parse_args()
    PRETTY_JSON = bool(getattr(args, "pretty", False))
    args.func(args)


if __name__ == "__main__":
    main()
