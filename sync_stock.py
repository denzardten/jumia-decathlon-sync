import json
import os
import re
import smtplib
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from email.mime.text import MIMEText

CLIENT_ID = os.environ["JUMIA_CLIENT_ID"]
REFRESH_TOKEN = os.environ["JUMIA_REFRESH_TOKEN"]
SHOP_ID = os.environ["JUMIA_SHOP_ID"]
TG_BOT_TOKEN = os.environ.get("TG_BOT_TOKEN", "")
TG_CHAT_ID = os.environ.get("TG_CHAT_ID", "")
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASS = os.environ.get("SMTP_PASS", "")
ALERT_EMAIL = os.environ.get("ALERT_EMAIL", "")


def send_telegram(text):
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        return
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    data = urllib.parse.urlencode({
        "chat_id": TG_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    try:
        req = urllib.request.Request(url, data=data, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp.read()
    except Exception as e:
        print(f"Telegram send error: {e}")


def send_email(subject, html_body):
    if not SMTP_USER or not SMTP_PASS or not ALERT_EMAIL:
        return
    msg = MIMEText(html_body, "html", "utf-8")
    msg["Subject"] = subject
    msg["From"] = SMTP_USER
    msg["To"] = ALERT_EMAIL
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as srv:
            srv.login(SMTP_USER, SMTP_PASS)
            srv.sendmail(SMTP_USER, [e.strip() for e in ALERT_EMAIL.split(",")], msg.as_string())
        print(f"Sent order alert email to {ALERT_EMAIL}")
    except Exception as e:
        print(f"Email send error: {e}")


def check_pending_orders(headers, cost_map):
    url = "https://vendor-api.jumia.com/orders?status=PENDING&size=50"
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            orders = json.loads(resp.read().decode("utf-8")).get("orders", [])
    except Exception as e:
        print(f"Order check error: {e}")
        return

    if not orders:
        print("No PENDING Jumia orders.")
        return

    tg_lines = [f"🚨 <b>{len(orders)} PENDING JUMIA ORDER(S)</b>\n"]
    html_rows = []
    tot_payout = 0.0
    tot_cost = 0.0

    for o in orders:
        oid = o["id"]
        num = o["number"]
        since = o.get("pendingSince") or "?"
        try:
            i_req = urllib.request.Request(f"https://vendor-api.jumia.com/orders/items?orderId={oid}", headers=headers)
            with urllib.request.urlopen(i_req, timeout=20) as i_resp:
                blocks = json.loads(i_resp.read().decode("utf-8"))
        except Exception:
            blocks = []

        for b in blocks:
            for it in b.get("items", []):
                prod = it.get("product", {})
                sku = prod.get("sellerSku", "")
                name = prod.get("name", sku)
                price = float(it.get("itemPriceLocal") or 0)
                est_payout = max(0.0, price * 0.80 - 8.01)
                cost = cost_map.get(sku)
                if cost is not None:
                    est_profit = est_payout - cost - 0.80
                    tot_cost += cost
                    cost_str = f"GHS {cost:.2f}"
                    prof_str = f"~GHS {est_profit:.2f}"
                else:
                    cost_str = "N/A"
                    prof_str = "N/A"
                tot_payout += est_payout
                tg_lines.append(
                    f"• <b>#{num}</b> ({since}) — {name}\n"
                    f"  Sell: GHS {price:.2f} | Cost: {cost_str} | Est. Payout: ~GHS {est_payout:.2f} | Profit (pre-T&T): {prof_str}"
                )
                html_rows.append(
                    f"<tr><td><b>#{num}</b> ({since})</td><td>{name}<br/><small>{sku}</small></td>"
                    f"<td>GHS {price:.2f}</td><td>{cost_str}</td><td>~GHS {est_payout:.2f}</td><td><b>{prof_str}</b></td></tr>"
                )

    send_telegram("\n".join(tg_lines)[:3900])
    if html_rows:
        html = (
            f"<h3>New Pending Jumia Orders ({len(orders)})</h3>"
            f"<table border='1' cellpadding='6' cellspacing='0' style='border-collapse:collapse;font-family:Arial,sans-serif;font-size:13px;'>"
            f"<tr style='background:#f3f4f6;'><th>Order</th><th>Item</th><th>Jumia Price</th><th>Decathlon Cost</th><th>Est. Payout</th><th>Est. Profit (pre-T&T)</th></tr>"
            + "".join(html_rows) +
            f"</table><p><small>Estimated payout uses ~20% Jumia fee + GHS 8.01 shipping fee and GHS 0.80 polymailer (before T&amp;T/printing).</small></p>"
        )
        send_email(f"New Jumia Order Alert ({len(orders)} Pending)", html)


def get_token():
    url = "https://vendor-api.jumia.com/token"
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    }
    data = urllib.parse.urlencode({
        "grant_type": "refresh_token",
        "client_id": CLIENT_ID,
        "refresh_token": REFRESH_TOKEN,
    }).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))["access_token"]


def fetch_all_jumia_variations(headers):
    variations = {}
    next_token = None
    for _ in range(20):
        url = "https://vendor-api.jumia.com/catalog/products?size=100"
        if next_token:
            url += f"&token={urllib.parse.quote(next_token)}"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for p in data.get("products", []):
            for v in p.get("variations", []):
                sku = v.get("sellerSku")
                if sku:
                    variations[sku] = {
                        "id": v.get("id"),
                        "stock": v.get("stock"),
                        "price": float((v.get("globalPrice") or {}).get("value") or 0),
                    }
        if data.get("isLastPage", True) or not data.get("nextToken"):
            break
        next_token = data["nextToken"]
    return variations


def extract_variant_price(html, variant_id):
    m_json = re.search(rf'"id"\s*:\s*{re.escape(str(variant_id))}\b.{{0,400}}?"price"\s*:\s*(\d+)', html, re.S)
    if m_json:
        return round(int(m_json.group(1)) / 100.0, 2)
    m_meta = re.search(r'property="(?:og|product):price:amount"\s+content="([0-9.,]+)"', html)
    if m_meta:
        return float(m_meta.group(1).replace(",", ""))
    return None


def calc_target_jumia_price(cost_ghs):
    min_p = (cost_ghs + 88.81) / 0.80
    jp = float(int((min_p + 4) // 5 * 5))
    if jp - min_p < 2:
        jp += 5.0
    return jp


def check_junction_mall_stock(handle, variant_id, default_qty=15):
    url = f"https://decathlon.com.gh/products/{handle}?variant={variant_id}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    html = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=25) as resp:
                html = resp.read().decode("utf-8", "ignore")
            break
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:
                time.sleep(5 * (attempt + 1))
                continue
            return f"HTTP {e.code}", None, None
        except Exception as e:
            return f"Error: {e}", None, None

    if not html:
        return "Empty response", None, None

    live_price = extract_variant_price(html, variant_id)

    m = re.search(r"<custom-store-pickup.*?</custom-store-pickup>", html, re.S)
    if not m:
        return "No pickup block", None, live_price

    items = re.findall(
        r'<p class="store-availability-list__location">\s*(.*?)\s*</p>.*?'
        r'<span class="custom-store-availability__badge[^"]*">\s*(.*?)\s*</span>',
        m.group(0),
        re.S,
    )
    for loc, badge in items:
        if "junction mall" in loc.lower():
            status = badge.strip()
            low = status.lower()
            if "out of stock" in low:
                return status, 0, live_price
            m_left = re.search(r"(\d+)\s*left", low)
            if m_left:
                return status, int(m_left.group(1)), live_price
            return status, int(default_qty), live_price

    return "Not at Junction Mall", 0, live_price


def main():
    products_path = os.path.join(os.path.dirname(__file__), "products.json")
    with open(products_path, encoding="utf-8") as f:
        items = [x for x in json.load(f) if x.get("active", True)]

    token = get_token()
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }

    jumia_vars = fetch_all_jumia_variations(headers)
    print(f"Loaded {len(jumia_vars)} variations from Jumia catalog.")

    cost_map = {x["sellerSku"]: float(x["cost_ghs"]) for x in items if "cost_ghs" in x}
    check_pending_orders(headers, cost_map)

    updates = []
    price_updates = []
    errors = 0
    in_stock_cnt = 0
    alert_lines = []

    def _check_one(item):
        time.sleep(0.1)
        status_text, target_qty, live_cost = check_junction_mall_stock(
            item["handle"], item["variant_id"], item.get("in_stock_qty", 15)
        )
        return item, status_text, target_qty, live_cost

    results = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(_check_one, item) for item in items]
        for fut in as_completed(futs):
            results.append(fut.result())

    for item, status_text, target_qty, live_cost in results:
        sku = item["sellerSku"]
        label = item.get("name", sku)
        print(f"{sku}: Junction Mall = '{status_text}' -> target = {target_qty} | live_cost = {live_cost}")
        if target_qty is None:
            errors += 1
            alert_lines.append(f"⚠️ <b>{label}</b>: {status_text}")
            continue
        if target_qty == 0:
            alert_lines.append(f"❌ <b>{label}</b>: {status_text} (Jumia → 0)")
        elif target_qty < 15:
            alert_lines.append(f"🟡 <b>{label}</b>: {status_text} (Jumia → {target_qty})")
        else:
            in_stock_cnt += 1
        if sku in jumia_vars:
            cur_stock = jumia_vars[sku]["stock"]
            if cur_stock != target_qty:
                updates.append({
                    "id": jumia_vars[sku]["id"],
                    "sellerSku": sku,
                    "stock": target_qty,
                })
            known_cost = float(item.get("cost_ghs") or 0)
            if live_cost and known_cost > 0 and live_cost > known_cost:
                new_jp = calc_target_jumia_price(live_cost)
                cur_jp = jumia_vars[sku].get("price") or 0
                if cur_jp < new_jp:
                    price_updates.append({
                        "id": jumia_vars[sku]["id"],
                        "sellerSku": sku,
                        "price": {"value": new_jp, "currency": "GHS"},
                    })
                    alert_lines.append(f"💰 <b>{label}</b>: Cost GHS {known_cost:.0f} → {live_cost:.0f} (Jumia → GHS {new_jp:.0f})")

    feed_summary = "No Jumia updates needed"
    if updates:
        print(f"Submitting {len(updates)} stock update(s) to Jumia...")
        payload = {"shopId": SHOP_ID, "products": updates}
        req = urllib.request.Request(
            "https://vendor-api.jumia.com/feeds/products/stock",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            res = json.loads(resp.read().decode("utf-8"))
        print("Feed response:", res)
        feed_id = res.get("feedId") or res.get("id")
        feed_summary = f"Submitted {len(updates)} SKU(s)"
        if feed_id:
            for _ in range(10):
                time.sleep(2)
                s_req = urllib.request.Request(f"https://vendor-api.jumia.com/feeds/{feed_id}", headers=headers)
                with urllib.request.urlopen(s_req, timeout=20) as s_resp:
                    feed_data = json.loads(s_resp.read().decode("utf-8"))
                if feed_data.get("status") in ["COMPLETED", "PROCESSED", "SUCCESS", "FAILED", "REJECTED"]:
                    st = feed_data.get("status")
                    comp = feed_data.get("completed")
                    tot = feed_data.get("total")
                    print("Feed status:", st, f"({comp}/{tot})")
                    feed_summary = f"Jumia Feed: {st} ({comp}/{tot})"
                    break
    else:
        print("No stock changes needed on Jumia.")

    if price_updates:
        print(f"Submitting {len(price_updates)} price increase update(s) to Jumia...")
        p_payload = {"shopId": SHOP_ID, "products": price_updates}
        p_req = urllib.request.Request(
            "https://vendor-api.jumia.com/feeds/products/price",
            data=json.dumps(p_payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(p_req, timeout=20) as p_resp:
            p_res = json.loads(p_resp.read().decode("utf-8"))
        print("Price feed response:", p_res)
        feed_summary += f" | Price updates: {len(price_updates)}"
    else:
        print("No price increases detected.")

    header = (
        f"🛍️ <b>Decathlon Junction Mall Stock Sync</b>\n"
        f"Checked: {len(items)} | ✅ In stock: {in_stock_cnt} | Alerts: {len(alert_lines)}\n"
        f"{feed_summary}\n"
    )
    body = ("\n" + "\n".join(alert_lines[:35])) if alert_lines else "\nAll items healthy & in stock."
    send_telegram((header + body)[:3900])

    if errors == len(items):
        raise SystemExit("All Decathlon checks failed (possible rate limit).")


if __name__ == "__main__":
    main()
