"""Client for the bonevn.net developer API (https://api.bonevn.net).

Mirrors BoneVNAPI.cs: implements the `getcookie` service — submit user:pass lines,
poll the order, then download the returned .ROBLOSECURITY cookies. Plus a balance call.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Callable, Iterable

import requests

import config

BASE_URL = "https://api.bonevn.net"
_TIMEOUT = 60  # seconds, per-request


def api_key() -> str:
    return config.get_api_key()


def has_key() -> bool:
    return bool(api_key().strip())


Progress = Callable[[str], None]


@dataclass
class BalanceResult:
    ok: bool = False
    error: str = ""
    message: str = ""
    balance: int = 0
    currency: str = "VND"


@dataclass
class OrderResult:
    ok: bool = False
    error: str = ""
    message: str = ""
    order_id: str = ""
    cookies: dict[str, str] = field(default_factory=dict)   # account -> .ROBLOSECURITY
    failed: dict[str, str] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)
    charged: dict[str, int] = field(default_factory=dict)   # account -> VND
    charged_amount: int = 0
    billable_count: int = 0
    currency: str = "VND"


def _headers() -> dict[str, str]:
    return {"X-API-Key": api_key()}


def _try_json(resp: requests.Response | None) -> dict | None:
    if resp is None or not resp.content:
        return None
    try:
        data = resp.json()
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def get_balance() -> BalanceResult:
    """Fetch the wallet balance for the current API key."""
    r = BalanceResult()
    if not has_key():
        r.error, r.message = "no_api_key", "No BoneVN API key set."
        return r

    try:
        resp = requests.get(f"{BASE_URL}/v1/balance", headers=_headers(), timeout=_TIMEOUT)
    except requests.RequestException as ex:
        r.error, r.message = "request_failed", f"Balance request failed: {ex}"
        return r

    data = _try_json(resp)
    if data is None:
        r.error, r.message = "request_failed", f"Balance request failed ({resp.status_code})."
        return r

    if data.get("ok") is not True:
        r.error = data.get("error") or "unknown_error"
        r.message = data.get("message") or resp.text
        return r

    r.balance = int(data.get("balance") or 0)
    r.currency = data.get("currency") or "VND"
    r.ok = True
    return r


def _extract_cookie(results) -> str:
    """Pull the .ROBLOSECURITY cookie out of a result 'results' field (string or dict),
    trimming anything before the _|WARNING marker. Mirrors ExtractCookie."""
    if results is None:
        return ""

    raw = ""
    if isinstance(results, str):
        raw = results
    elif isinstance(results, dict):
        for key in ("cookie", "new_cookie", "cookies", ".ROBLOSECURITY", "roblosecurity",
                    "security_token", "securitytoken", "token", "value"):
            val = results.get(key)
            if isinstance(val, str):
                raw = val
                break

    raw = (raw or "").strip()
    if not raw:
        return ""

    marker = raw.find("_|WARNING")
    if marker > 0:
        raw = raw[marker:]
    return raw


def run_order(
    service: str,
    accounts: Iterable[str],
    options: dict | None = None,
    progress: Progress | None = None,
    timeout: float = 600.0,
    should_cancel: Callable[[], bool] | None = None,
) -> OrderResult:
    """Submit a BoneVN service order, poll it, and return per-account results."""
    r = OrderResult()

    def report(s: str) -> None:
        if progress:
            try:
                progress(s)
            except Exception:
                pass

    if not has_key():
        r.error, r.message = "no_api_key", "No BoneVN API key set."
        return r

    acc_list = [a.strip() for a in accounts if a and a.strip()]
    if not acc_list:
        r.error, r.message = "no_accounts", "No accounts provided."
        return r

    session = requests.Session()
    session.headers.update(_headers())

    # --- Submit -----------------------------------------------------------
    report(f"Submitting {service}: {len(acc_list)} account(s)...")
    try:
        payload = {"service": service, "accounts": acc_list}
        if options:
            payload["options"] = options
        resp = session.post(
            f"{BASE_URL}/v1/orders",
            json=payload,
            headers={"Idempotency-Key": str(uuid.uuid4())},  # avoid double-charging on resend
            timeout=_TIMEOUT,
        )
    except requests.RequestException as ex:
        r.error, r.message = "request_failed", f"Submit failed: {ex}"
        return r

    data = _try_json(resp)
    if data is None:
        r.error, r.message = "request_failed", f"Submit failed ({resp.status_code})."
        return r

    if data.get("ok") is not True:
        r.error = data.get("error") or "unknown_error"
        r.message = data.get("message") or resp.text
        r.order_id = data.get("order_id") or ""
        return r

    r.order_id = data.get("order_id") or ""

    skipped = data.get("skipped")
    if isinstance(skipped, dict):
        for bucket, names in skipped.items():
            if isinstance(names, list):
                for name in names:
                    if name:
                        r.skipped[str(name)] = bucket

    if not r.order_id:
        r.error, r.message = "no_order_id", "Submit succeeded but no order_id was returned."
        return r

    # --- Poll -------------------------------------------------------------
    deadline = time.monotonic() + timeout
    status = "pending"

    while time.monotonic() < deadline:
        if should_cancel and should_cancel():
            r.error, r.message = "cancelled", "Cancelled."
            return r

        time.sleep(5)  # BoneVN requires at least 5 seconds between status polls.

        try:
            resp = session.get(f"{BASE_URL}/v1/orders/{r.order_id}", timeout=_TIMEOUT)
        except requests.RequestException as ex:
            report(f"Order status check failed: {ex}")
            continue

        data = _try_json(resp)
        if data is None:
            report(f"Order status check returned invalid response (HTTP {resp.status_code}).")
            continue
        if data.get("ok") is not True:
            report(f"Order status check failed (HTTP {resp.status_code}): "
                   f"{data.get('error') or data.get('message') or 'unknown error'}")
            continue
        order = data.get("order") if data else None
        if not isinstance(order, dict):
            report("Order status check returned no order data.")
            continue

        status = order.get("status") or status
        processed = int(order.get("processed") or 0)
        total = int(order.get("total") or len(acc_list))
        report(f"Order {status}: {processed}/{total}")

        if status in ("completed", "failed"):
            r.charged_amount = int(order.get("charged_amount") or order.get("cost") or 0)
            r.billable_count = int(order.get("billable_count") or 0)
            break

    if status not in ("completed", "failed"):
        r.error = "timeout"
        r.message = f"Order {r.order_id} did not finish in time (last status: {status})."
        return r

    # --- Results ----------------------------------------------------------
    report("Downloading results...")
    try:
        resp = session.get(f"{BASE_URL}/v1/orders/{r.order_id}/results", timeout=_TIMEOUT)
    except requests.RequestException as ex:
        r.error, r.message = "results_failed", f"Could not download results: {ex}"
        return r

    data = _try_json(resp)
    items = data.get("items") if data else None
    if not isinstance(items, list):
        r.error, r.message = "results_failed", f"Could not download results for {r.order_id}."
        return r

    billed_accounts: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        account = item.get("account")
        if not account:
            continue

        cookie = _extract_cookie(item.get("results"))
        if cookie:
            r.cookies[account] = cookie
        else:
            r.failed[account] = item.get("result_type") or item.get("category") or "failed"

        if item.get("billable") is True:
            billed_accounts.append(account)

    # Split the order total evenly across billed accounts (both services have a per-account price).
    billed = r.billable_count if r.billable_count > 0 else len(billed_accounts)
    if billed > 0 and r.charged_amount > 0:
        unit = r.charged_amount // billed
        billed_so_far = 0
        for account in billed_accounts:
            r.charged[account] = unit
            billed_so_far += unit
        remainder = r.charged_amount - billed_so_far
        if remainder and billed_accounts:
            r.charged[billed_accounts[0]] += remainder

    r.ok = True
    report(f"Done: {len(r.cookies)} cookie(s), {len(r.failed)} failed.")
    return r


def get_cookies(
    accounts: Iterable[str],
    progress: Progress | None = None,
    timeout: float = 600.0,
    should_cancel: Callable[[], bool] | None = None,
) -> OrderResult:
    """Run the getcookie service for username:password lines."""
    return run_order("getcookie", accounts, progress=progress, timeout=timeout,
                     should_cancel=should_cancel)
