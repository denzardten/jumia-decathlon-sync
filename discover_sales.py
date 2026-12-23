import urllib.request
import urllib.error
import json
import re
import time

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json,text/html,*/*",
    "Accept-Language": "en-US,en;q=0.9",
}

with open("products.json", encoding="utf-8") as f:
    already_listed = {str(x["variant_id"]) for x in json.load(f)}

exclude_kw = [
    "ball", "mat", "cone", "wheel", "dumbbell", "barbell", "kettlebell", "weight plate",
    "cast iron", "racket", "racquet", "helmet", "shoe", "boot", "pump", "bike",
    "bicycle", "tent", "trampoline", "bench", "table", "chair", "scooter", "kayak",
    "paddle", "surf", "bodyboard", "goal", "1.5 l", "1.5l", "2 l", "2l", "backpack",
    "duffel", "duffle", "suitcase", "trolley", "punching", "stand", "rack", "fins",
    "skateboard", "roller", "skate", "ski", "snowboard", "sleeping bag", "pole",
    "umbrella", "stick", "bat", "rod", "net", "hoop", "target", "dartboard",
    "sandal", "flip-flop", "flip flop", "clog", "trainer", "sneaker", "cleat",
    "pull-up bar", "bar", "yoga block", "foam roller", "kettle", "coolbox", "cooler",
    "life jacket", "buoyancy", "pilates ring", "protective gear",
    "lunchbox", "lunch box", "container", "camping lamp", "pull buoy"
]

def fetch_with_retry(url, timeout=20):
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(10 * (attempt + 1))
                continue
            raise
    raise RuntimeError(f"Failed: {url}")

sale_candidates = []
seen_handles = set()

for page in range(1, 17):
    time.sleep(0.8)
    url = f"https://decathlon.com.gh/products.json?limit=250&page={page}"
    prods = json.loads(fetch_with_retry(url)).get("products", [])
    print(f"Page {page}: {len(prods)} products")
    if not prods:
        break
    for p in prods:
        h = p.get("handle", "")
        if h in seen_handles:
            continue
        title = p.get("title", "")
        pt = p.get("product_type", "")
        low = f"{title} {pt}".lower()
        if any(bk in low for bk in exclude_kw):
            continue
        disc_vars = []
        for v in p.get("variants", []):
            if not v.get("available"):
                continue
            price = float(v.get("price") or 0)
            cap = float(v.get("compare_at_price") or 0)
            grams = v.get("grams") or 150
            if cap > price and (cap - price) / cap >= 0.10 and 25.0 <= price <= 450.0 and 0 < grams <= 500:
                v["_disc_pct"] = round((cap - price) / cap * 100)
                v["_cap"] = cap
                disc_vars.append(v)
        if not disc_vars:
            continue
        seen_handles.add(h)
        sale_candidates.append({
            "title": title,
            "product_type": pt,
            "handle": h,
            "body_html": p.get("body_html", ""),
            "images": p.get("images", []),
            "variants": disc_vars[:3],
        })

print(f"Total discounted compact product handles: {len(sale_candidates)}")

in_stock = []
for prod in sale_candidates:
    if len(in_stock) >= 120:
        break
    for v in prod["variants"]:
        if len(in_stock) >= 120:
            break
        vid = str(v["id"])
        url = f"https://decathlon.com.gh/products/{prod['handle']}?variant={vid}"
        try:
            time.sleep(0.45)
            html = fetch_with_retry(url)
            m = re.search(r"<custom-store-pickup.*?</custom-store-pickup>", html, re.S)
            if not m:
                continue
            jm_status = None
            for loc, badge in re.findall(
                r'<p class="store-availability-list__location">\s*(.*?)\s*</p>.*?<span class="custom-store-availability__badge[^"]*">\s*(.*?)\s*</span>',
                m.group(0), re.S
            ):
                if "junction mall" in loc.lower():
                    jm_status = badge.strip()
                    break
            if not jm_status or "out of stock" in jm_status.lower():
                continue
            qty = 15
            ml = re.search(r"(\d+)\s*left", jm_status.lower())
            if ml:
                qty = int(ml.group(1))
                if qty < 2:
                    continue
            img = (v.get("featured_image") or {}).get("src") or (prod["images"][0].get("src") if prod["images"] else None)
            if not img:
                continue
            if img.startswith("//"):
                img = "https:" + img
            cost = float(v["price"])
            min_p = (cost + 88.81) / 0.80
            jumia_price = float(int((min_p + 4) // 5 * 5))
            if jumia_price - min_p < 2:
                jumia_price += 5.0
            in_stock.append({
                "title": prod["title"],
                "product_type": prod["product_type"],
                "variant_title": v.get("title", ""),
                "color": v.get("option3") or v.get("option2") or v.get("option1") or "",
                "handle": prod["handle"],
                "variant_id": vid,
                "already_listed": vid in already_listed,
                "compare_at_price": v["_cap"],
                "cost_ghs": cost,
                "discount_pct": v["_disc_pct"],
                "jumia_price": jumia_price,
                "jm_status": jm_status,
                "stock_qty": qty,
                "weight_kg": max(0.05, round((v.get("grams") or 150) / 1000.0, 2)),
                "image": img,
                "body_html": prod["body_html"],
            })
        except Exception:
            pass

in_stock.sort(key=lambda x: x["discount_pct"], reverse=True)
with open("candidates_sale.json", "w", encoding="utf-8") as f:
    json.dump(in_stock, f, indent=2)
print(f"Saved {len(in_stock)} discounted Junction Mall items to candidates_sale.json")
