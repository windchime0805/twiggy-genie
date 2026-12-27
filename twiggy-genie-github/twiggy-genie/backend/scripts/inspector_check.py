"""Call tools/list and all eight tools with the official MCP Inspector (needs Node.js).
Places and cancels one test order for a fresh evaluation user.
Run from backend/:  python -m scripts.inspector_check http://localhost:8000"""
import json
import shutil
import subprocess
import sys

import httpx

INSPECTOR = "@modelcontextprotocol/inspector@2.21.0"


def main(base: str) -> None:
    profile = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
    token = httpx.post(f"{base}/api/eval/token", json=profile, timeout=90).json()["token"]

    def inspect(*extra: str) -> dict:
        command = [shutil.which("npx"), "-y", INSPECTOR, "--cli", f"{base}/mcp", "--transport", "http",
                   "--header", f"Authorization: Bearer {token}", *extra]
        run = subprocess.run(command, capture_output=True, text=True, timeout=180)
        try:
            return json.loads(run.stdout)
        except json.JSONDecodeError:
            sys.exit(f"Inspector failed: {run.stderr or run.stdout}")

    def call(tool: str, **args) -> dict:
        extra = ["--method", "tools/call", "--tool-name", tool]
        for key, value in args.items():
            extra += ["--tool-arg", f"{key}={value}"]
        result = inspect(*extra)
        if result.get("isError"):
            sys.exit(f"FAIL {tool}: {result['content'][0]['text']}")
        print(f"PASS {tool}")
        return result["structuredContent"]

    names = sorted(t["name"] for t in inspect("--method", "tools/list")["tools"])
    if len(names) != 8:
        sys.exit(f"FAIL tools/list: {names}")
    print("PASS tools/list:", ", ".join(names))
    call("search_restaurants", max_price=300)
    call("get_menu", restaurant_id="R001")
    call("add_to_cart", dish_id="D0001")
    call("view_cart")
    preview = call("preview_order")
    order = call("place_order", confirmation_id=preview["confirmation_id"])
    call("track_order", order_id=order["order_id"])
    call("cancel_order", order_id=order["order_id"])


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://localhost:8000")
