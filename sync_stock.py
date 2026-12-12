import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

CLIENT_ID = os.environ["JUMIA_CLIENT_ID"]
REFRESH_TOKEN = os.environ["JUMIA_REFRESH_TOKEN"]
SHOP_ID = os.environ["JUMIA_SHOP_ID"]
TG_BOT_TOKEN = os.environ.get("TG_BOT_TOKEN", "")
TG_CHAT_ID = os.environ.get("TG_CHAT_ID", "")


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
                    }
        if data.get("isLastPage", True) or not data.get("nextToken"):
            break
        next_token = data["nextToken"]
    return variations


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
            return f"HTTP {e.code}", None
        except Exception as e:
            return f"Error: {e}", None

    if not html:
        return "Empty response", None

    m = re.search(r"<custom-store-pickup.*?</custom-store-pickup>", html, re.S)
    if not m:
        return "No pickup block", None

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
                return status, 0
            m_left = re.search(r"(\d+)\s*left", low)
            if m_left:
                return status, int(m_left.group(1))
            return status, int(default_qty)

    return "Not at Junction Mall", 0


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

    updates = []
    errors = 0
    in_stock_cnt = 0
    alert_lines = []
    for idx, item in enumerate(items):
        if idx > 0:
            time.sleep(0.5)
        sku = item["sellerSku"]
        label = item.get("name", sku)
        status_text, target_qty = check_junction_mall_stock(
            item["handle"], item["variant_id"], item.get("in_stock_qty", 15)
        )
        print(f"{sku}: Junction Mall = '{status_text}' -> target = {target_qty}")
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
