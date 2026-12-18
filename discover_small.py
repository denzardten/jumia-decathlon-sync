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

small_kw = [
    "goggle", "swim cap", "skipping rope", "jump rope", "towel", "waist", "pouch",
    "belt", "armband", "headlamp", "torch", "sunglass", "glasses", "cap", "hat", "visor",
    "socks", "wristband", "headband", "glove", "handgrip", "band", "strap",
    "flask", "bottle", "sleeve", "support", "lock", "bell", "whistle", "beanie",
    "snood", "neck warmer", "shin guard", "mouthguard", "earplug", "nose clip",
    "carabiner", "microfiber", "insole", "shaker", "swimsuit", "swim trunk", "rashguard",
    "briefs", "boxer", "leggings", "shorts", "t-shirt", "polo", "tank", "singlet",
    "jersey", "vest", "gaiter", "balaclava", "compass", "stopwatch", "laces",
    "overgrip", "poncho", "windbreaker"
]

exclude_kw = [
    "ball", "mat", "cone", "wheel", "dumbbell", "barbell", "kettlebell", "weight plate",
    "cast iron", "racket", "racquet", "helmet", "shoe", "boot", "pump", "bike",
    "bicycle", "tent", "trampoline", "bench", "table", "chair", "scooter", "kayak",
    "paddle", "surf", "bodyboard", "goal", "1.5 l", "1.5l", "2 l", "2l", "backpack",
    "duffel", "duffle", "suitcase", "trolley", "punching", "stand", "rack", "fins",
    "skateboard", "roller", "skate"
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

raw_candidates = []
seen_handles = set()

for page in range(1, 17):
    time.sleep(1.2)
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
        if any(bk in low for bk in exclude_kw):
            continue
        if not any(gk in low for gk in small_kw):
            continue
        avail_vars = [
            v for v in p.get("variants", [])
            if v.get("available")
            and str(v.get("id")) not in already_listed
            and 25.0 <= float(v.get("price", 0)) <= 300.0
            and (v.get("grams") or 150) <= 500
        ]
        if not avail_vars:
            continue
        seen_handles.add(h)
        raw_candidates.append({
            "title": title,
            "product_type": p.get("product_type", ""),
            "handle": h,
            "body_html": p.get("body_html", ""),
            "images": p.get("images", []),
            "variants": avail_vars[:4]
        })

print(f"Total small candidates: {len(raw_candidates)}")

in_stock = []
for prod in raw_candidates:
    if len(in_stock) >= 105:
        break
    for v in prod["variants"]:
        if len(in_stock) >= 105:
            break
        vid = str(v["id"])
        url = f"https://decathlon.com.gh/products/{prod['handle']}?variant={vid}"
        try:
            time.sleep(0.5)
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
                "weight_kg": max(0.05, round((v.get("grams") or 150) / 1000.0, 2)),
                "image": img,
                "body_html": prod["body_html"],
            })
            print(f"[{len(in_stock):3d}] {prod['title']} ({v.get('title')}) | Cost: {cost} -> {jumia_price} | {round((v.get('grams') or 150)/1000,2)}kg | JM: {jm_status}")
        except Exception as e:
            print(f"Skip {prod['handle']}: {e}")

with open("candidates_small.json", "w", encoding="utf-8") as f:
    json.dump(in_stock, f, indent=2)
print(f"Saved {len(in_stock)} small items to candidates_small.json")
