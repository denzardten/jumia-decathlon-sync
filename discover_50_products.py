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

already_listed = {
    "67705369723124", "68351858311412", "47838908252404", "47838908285172", "48343291527412",
    "47837714972916", "48556768428276", "47823367241972", "47839033327860", "48035140763892", "48556794577140"
}

good_kw = [
    "backpack", "bag", "duffel", "pouch", "waist", "bottle", "flask", "shaker",
    "towel", "goggle", "swim cap", "rope", "skipping", "band", "mat", "glove",
    "handgrip", "ball", "pump", "shin", "socks", "cap", "hat", "headlamp",
    "torch", "lamp", "compass", "whistle", "armband", "belt", "sunglass",
    "glasses", "pad", "strap", "wheel", "cone", "bottle cage", "saddle bag",
    "lock", "bell", "beanie", "neck warmer", "ankle", "wrist", "knee", "elbow"
]

bad_kw = [
    "bike", "bicycle", "trampoline", "tent", "barbell", "kettlebell", "bench",
    "treadmill", "elliptical", "rower", "table", "chair", "bed", "sleeping bag",
    "dumbbell", "cast iron plate", "weight plate", "kayak", "paddle", "surfboard",
    "bodyboard", "goal", "scooter", "skateboard", "roller"
]

def fetch_with_retry(url, timeout=20):
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as e:
            if e.code == 429:
                wait = 10 * (attempt + 1)
                print(f"429 on {url[:60]}, waiting {wait}s...")
                time.sleep(wait)
                continue
            raise
    raise RuntimeError(f"Failed after retries: {url}")

raw_candidates = []
seen_handles = set()

for page in [1, 2, 3]:
    if page > 1:
        time.sleep(2)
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
        low = title.lower()
        if any(bk in low for bk in bad_kw):
            continue
        if not any(gk in low for gk in good_kw):
            continue
        avail_vars = [v for v in p.get("variants", []) if v.get("available") and str(v.get("id")) not in already_listed]
        good_vars = [v for v in avail_vars if 25.0 <= float(v.get("price", 0)) <= 190.0]
        if not good_vars:
            continue
        seen_handles.add(h)
        raw_candidates.append({
            "title": title,
            "product_type": p.get("product_type", ""),
            "handle": h,
            "body_html": p.get("body_html", ""),
            "images": p.get("images", []),
            "variants": good_vars[:3]
        })

print(f"Total filtered candidates: {len(raw_candidates)}")

in_stock = []
for prod in raw_candidates:
    if len(in_stock) >= 55:
        break
    for v in prod["variants"]:
        if len(in_stock) >= 55:
            break
        vid = str(v["id"])
        url = f"https://decathlon.com.gh/products/{prod['handle']}?variant={vid}"
        try:
            time.sleep(1.2)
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
            img = None
            if v.get("featured_image") and v["featured_image"].get("src"):
                img = v["featured_image"]["src"]
            elif prod["images"]:
                img = prod["images"][0].get("src")
            if not img:
                continue
            if img.startswith("//"):
                img = "https:" + img
            cost = float(v["price"])
            min_p = (cost + 63.81) / 0.80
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
                "cost_ghs": cost,
                "jumia_price": jumia_price,
                "jm_status": jm_status,
                "stock_qty": qty,
                "weight_kg": max(0.05, round((v.get("grams") or 200) / 1000.0, 2)),
                "image": img,
                "body_html": prod["body_html"],
            })
            print(f"[{len(in_stock):2d}] {prod['title']} ({v.get('title')}) | Cost: {cost} -> Jumia: {jumia_price} | JM: {jm_status}")
        except Exception as e:
            print(f"Skip {prod['handle']}: {e}")

with open("candidates_50.json", "w", encoding="utf-8") as f:
    json.dump(in_stock, f, indent=2)
print(f"\nSaved {len(in_stock)} Junction Mall in-stock items to candidates_50.json!")
