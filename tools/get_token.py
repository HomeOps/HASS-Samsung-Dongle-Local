#!/usr/bin/env python3
"""Obtain a device token from a Samsung DONGLE_ appliance, without Home Assistant.

The integration does this for you in its config flow. This tool exists for the
cases where that is not what you want:

  * you would rather hold the token yourself and paste it in
  * Home Assistant cannot reach the appliance but another machine can
  * pairing failed and you want to see exactly where

It imports the integration's own client, so there is one implementation of the
protocol rather than two that can drift apart.

Usage:
    python tools/get_token.py --host 192.168.1.50 --cert ca.crt --key ca.key

The certificate and key are Samsung's public AC14K_M CA. This repo does not
ship them -- see the README.

What has to happen, and why it needs you in the room:

  1. This tool opens a TLS listener on port 8889.
  2. It POSTs /devicetoken/request to the appliance with a Host header naming
     *this machine*, which is how the appliance learns where to send the token.
  3. You press the confirmation button on the appliance.
  4. The appliance connects back to port 8889 and delivers the token.

The certificate is public and identifies nobody, so that button press is the
real access control. There is no way around it, by design.

Before pairing a washer, TURN CHILD LOCK OFF. Samsung disables Smart Control
entirely while it is engaged, and the panel still beeps on every press -- a
locked machine looks exactly like a working one that is ignoring you.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

# Import the integration's client rather than reimplementing the protocol.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "custom_components"))

from samsung_dongle_local.api import (  # noqa: E402
    CALLBACK_PORT,
    DEFAULT_PORT,
    PAIR_TIMEOUT,
    DongleClient,
    DongleError,
    DonglePairingError,
    async_pair,
    build_client_ssl_context,
    build_server_ssl_context,
    local_ip_towards,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Pair with a Samsung DONGLE_ appliance and print its device token.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "example:\n"
            "  python tools/get_token.py --host 192.168.1.50 "
            "--cert ca.crt --key ca.key\n"
        ),
    )
    parser.add_argument("--host", required=True, help="appliance IP address")
    parser.add_argument("--cert", required=True, help="AC14K_M certificate (PEM)")
    parser.add_argument(
        "--key",
        help="AC14K_M private key (PEM). Omit if the key is inside --cert.",
    )
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help=f"appliance port (default {DEFAULT_PORT})"
    )
    parser.add_argument(
        "--callback-ip",
        help=(
            "address the appliance should call back to. Auto-detected by default, "
            "which matters on a multi-VLAN host: it must be the interface that can "
            "actually reach the appliance."
        ),
    )
    parser.add_argument(
        "--callback-port",
        type=int,
        default=CALLBACK_PORT,
        help=f"local listener port (default {CALLBACK_PORT})",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=PAIR_TIMEOUT,
        help=f"seconds to wait for the button press (default {PAIR_TIMEOUT:.0f})",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="after pairing, query the appliance with the new token and print its state",
    )
    return parser.parse_args()


async def main() -> int:
    args = parse_args()

    for label, path in (("certificate", args.cert), ("key", args.key)):
        if path and not Path(path).is_file():
            print(f"error: {label} not found: {path}", file=sys.stderr)
            return 2

    try:
        client_ctx = build_client_ssl_context(args.cert, args.key)
        server_ctx = build_server_ssl_context(args.cert, args.key)
    except Exception as err:  # noqa: BLE001 - surface the real reason
        print(f"error: could not load the certificate/key: {err}", file=sys.stderr)
        print(
            "hint: they must be a matching pair. Verify with:\n"
            "  openssl rsa  -in KEY  -noout -modulus\n"
            "  openssl x509 -in CERT -noout -modulus",
            file=sys.stderr,
        )
        return 2

    # Confirm it is this generation before asking anyone to press anything.
    probe = DongleClient(args.host, client_ctx, port=args.port)
    print(f"probing {args.host}:{args.port} ...")
    if not await probe.async_probe():
        print(
            f"error: no dongle API on {args.host}:{args.port}.\n"
            "If this appliance has no port 8888 open it is probably the newer\n"
            "CoAP-DTLS generation, which needs LocalThings instead. Check with:\n"
            f"  nmap -Pn -sU -p 49152-49160 {args.host}",
            file=sys.stderr,
        )
        return 1
    print("  ok: appliance is the DONGLE_ generation")

    callback_ip = args.callback_ip or local_ip_towards(args.host, args.port)
    print(f"  callback address: {callback_ip}:{args.callback_port}")
    print()
    print("=" * 68)
    print("  PRESS THE CONFIRMATION BUTTON ON THE APPLIANCE NOW")
    print()
    print("  Usually 'Smart Control'. On some washers it must first be HELD")
    print("  ~3s to light its indicator -- but do not keep holding: if 'AP'")
    print("  appears on the display it has left your Wi-Fi.")
    print()
    print("  Child Lock must be OFF or the press is silently ignored.")
    print(f"  Waiting up to {args.timeout:.0f}s. Press again if nothing happens;")
    print("  a pairing window is only open ~63s at a time.")
    print("=" * 68)
    print()

    try:
        token = await async_pair(
            args.host,
            client_ctx,
            server_ctx,
            callback_ip,
            args.callback_port,
            timeout=args.timeout,
            port=args.port,
        )
    except DonglePairingError as err:
        print(f"\npairing failed: {err}", file=sys.stderr)
        print(
            "\nmost likely causes, in order:\n"
            "  1. Child Lock is engaged (silently disables Smart Control)\n"
            "  2. the button was pressed outside an open window - try again\n"
            f"  3. the appliance cannot reach {callback_ip}:{args.callback_port}\n"
            "     (firewall, or the wrong interface was auto-detected --\n"
            "      override it with --callback-ip)",
            file=sys.stderr,
        )
        return 1
    except DongleError as err:
        print(f"\nerror talking to the appliance: {err}", file=sys.stderr)
        return 1

    print()
    print("=" * 68)
    print(f"  DEVICE TOKEN: {token}")
    print("=" * 68)
    print()
    print("Keep this like a password -- it is the entire access control.")
    print("It is not tied to a source IP and survives reboots and IP changes,")
    print("so any host can use it. Re-pairing returns the same token.")

    if args.verify:
        print("\nverifying ...")
        client = DongleClient(args.host, client_ctx, token=token, port=args.port)
        try:
            device = await client.async_get_device()
        except DongleError as err:
            print(f"verification failed: {err}", file=sys.stderr)
            return 1
        operation = device.get("Operation", {})
        print(f"  type        : {device.get('type')}")
        print(f"  description : {device.get('description')}")
        print(f"  state       : {operation.get('state')}")
        print(f"  progress    : {operation.get('progress')}")
        print(f"  remaining   : {operation.get('remainingTime')}")

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:
        print("\naborted", file=sys.stderr)
        raise SystemExit(130) from None
