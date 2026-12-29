"""NovaLabs Merchant Examples. Fixed public fixtures only. Python 3.10+.

python -I -S -B merchant_examples.py
python -I -S -B merchant_examples.py --live csv-reconcile
python -I -S -B merchant_examples.py --list
"""
import argparse
import csv
import http.client
import io
import json
import ssl
import sys
from decimal import Decimal
from urllib.parse import quote


HOST = "novalabs.ijin.top"
NAME = "top.ijin.novalabs/merchant-examples"
ENDPOINT = "https://" + HOST + "/mcp/merchant"
REGISTRY = "registry.modelcontextprotocol.io"
PROTOCOL = "2025-11-25"
V1 = ("csv-reconcile", "receipt-verify", "address-check", "abi-risk-check")
TOOLS = V1 + ("csv-clean", "csv-redact", "settlement-audit", "invoice-aging",
              "payout-match", "partner-channels", "bounty-competition", "x402-diff",
              "webhook-retries", "transfer-preflight", "approval-review")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def fetch(host, path, msg=None, protocol=None, notification=False):
    # HTTPS to two fixed public services. No redirect, cookie, wallet or auth handling.
    require((host == HOST and path == "/mcp/merchant" and msg is not None)
            or (host == REGISTRY and path == registry_path() and msg is None),
            "Unexpected destination")
    conn = http.client.HTTPSConnection(host, context=ssl.create_default_context(), timeout=15)
    headers = {"User-Agent": "NovaLabs-Merchant-Example/1.6", "Accept": "application/json"}
    if msg is not None:
        headers["Content-Type"] = "application/json"
        headers["Accept"] += ", text/event-stream"
    if protocol:
        headers["MCP-Protocol-Version"] = protocol
    raw = None if msg is None else json.dumps(msg).encode()
    try:
        conn.request("GET" if msg is None else "POST", path, raw, headers)
        r = conn.getresponse()
        require(r.status == (202 if notification else 200), f"HTTP {r.status}. Stopped.")
        content = r.read(512001)
        require(len(content) <= 512000, "Response too large")
        if notification:
            return None
        require(r.headers.get_content_type() == "application/json", "Expected JSON")
        return json.loads(content)
    finally:
        conn.close()


def registry_path():
    return "/v0.1/servers/" + quote(NAME, safe="") + "/versions/latest"


def rpc(number, method, params, protocol=PROTOCOL):
    request = {"jsonrpc": "2.0", "method": method, "params": params}
    if number is not None:
        request["id"] = number
    reply = fetch(HOST, "/mcp/merchant", request, protocol, number is None)
    if number is None:
        return
    require(reply["jsonrpc"] == "2.0" and reply["id"] == number
            and "error" not in reply, "MCP call failed")
    return reply["result"]


def connect():
    entry = fetch(REGISTRY, registry_path())
    meta = entry["_meta"]["io.modelcontextprotocol.registry/official"]
    server = entry["server"]
    require(meta["status"] == "active" and meta["isLatest"] is True
            and server["name"] == NAME and server["remotes"] == [
                {"type": "streamable-http", "url": ENDPOINT}],
            "Server listing changed")
    init = rpc(1, "initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                "clientInfo": {"name": "novalabs-example", "version": "1.0.0"}}, None)
    require(init["protocolVersion"] == PROTOCOL, "Unsupported protocol version")
    rpc(None, "notifications/initialized", {})
    tools = rpc(2, "tools/list", {})["tools"]
    require(len(tools) == 1 and tools[0]["name"] == "merchant_example"
            and tools[0]["annotations"]["readOnlyHint"] is True
            and tools[0]["annotations"]["destructiveHint"] is False, "Unexpected tool")
    return tools[0]["inputSchema"]["properties"]["product"]["enum"]


def live(product):
    require(product in TOOLS and product in connect(), "Unknown product")
    reply = rpc(3, "tools/call", {"name": "merchant_example", "arguments": {"product": product}})
    data = reply["structuredContent"]
    require(reply.get("isError") is False and data["preview"] is True
            and data["ok"] is True and data["synthetic"] is True
            and data["settled"] is False and json.loads(reply["content"][0]["text"]) == data,
            "Unexpected result")
    path = ("/api/v1/" if product in V1 else "/api/x402/") + product
    require(data["paidRequest"]["url"] == "https://" + HOST + path, "Unknown API path")
    # No request to paidRequest.url. Display metadata only.
    print(json.dumps({"free_example": product, "input": data["example"],
                      "result": data["result"], "separate_paid_api": data["paidRequest"]},
                     indent=2, ensure_ascii=True))


def offline():
    ledger = """payment_id,order_id,currency,amount,type
P1,A1,USD,20,charge
P2,A1,USD,5,refund
P2,A1,USD,5,refund
P3,A2,USD,9.50,charge
P4,A3,JPY,500,charge"""
    # The first order has an expected five-dollar refund. Do not mix currencies.
    due = {("A1", "USD"): Decimal("15"), ("A2", "USD"): Decimal("10"),
           ("A3", "JPY"): Decimal("500")}
    paid = dict.fromkeys(due, Decimal(0))
    seen = {}
    for row in csv.DictReader(io.StringIO(ledger)):
        ref = row["payment_id"]
        if ref in seen:
            require(row == seen[ref], "Conflicting payment ID")
            print(f"Ignored duplicate event {ref}")
            continue
        seen[ref] = row
        sign = {"charge": 1, "refund": -1}[row["type"]]
        paid[row["order_id"], row["currency"]] += sign * Decimal(row["amount"])
    for key in due:
        if paid[key] != due[key]:
            print(f"{key[0]} {key[1]} due {due[key]:.2f}, recorded {paid[key]:.2f}, "
                  f"difference {paid[key] - due[key]:+.2f}")
    print("Synthetic replay only. No network requests or payments.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--list", action="store_true", help="Show built-in names offline")
    modes.add_argument("--live", choices=sorted(TOOLS), metavar="PRODUCT",
                       help="Fetch the matching fixed public example over HTTPS")
    args = parser.parse_args()
    if args.list:
        print(*sorted(TOOLS), sep="\n")
    elif args.live:
        live(args.live)
    else:
        offline()


if __name__ == "__main__":
    try:
        main()
    except (KeyError, AttributeError, IndexError, TypeError, ValueError, OSError,
            http.client.HTTPException, RecursionError):
        sys.exit("The example could not be verified. No payment was requested or signed.")
