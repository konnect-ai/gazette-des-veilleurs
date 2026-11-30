#!/usr/bin/env python3
"""Gazette des Veilleurs : relaie dans Discord (#gazette) les messages WoW Forever
de Kaivax (forums Blizzard US + EU, traduits en français) et les articles WoW Forever
de Kami Labs. Quand Kami Labs publie sur un sujet déjà relayé (correctifs du même jour),
le message Blizzard est MODIFIÉ au lieu d'en publier un second.

Bibliothèque standard Python uniquement. Secret requis : DISCORD_WEBHOOK (URL du webhook).
État conservé dans state.json (commité par le workflow).
"""
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

UA = "GazetteDesVeilleurs/1.0 (+guilde Veilleurs des Ames, WoW Forever)"
STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json")
WEBHOOK = os.environ.get("DISCORD_WEBHOOK", "").strip()
DRY = os.environ.get("DRY_RUN") == "1"

FORUMS = [
    ("US", "https://us.forums.blizzard.com/en/wow"),
    ("EU", "https://eu.forums.blizzard.com/en/wow"),
]
BLUES = ["Kaivax"]
FOREVER_PARENT_NAMES = ("forever",)  # catégories dont le nom contient « Forever »
KAMI_FEED = "https://kami-labs.fr/category/wow-forever/feed/"
QG = "https://claude.ai/artifact/QZn8VF1shaJm5oKNDL1LKz"

ROLES = {
    "Guerrier": ("1571934417096806530", ["warrior", "guerrier"]),
    "Paladin": ("1571934597690957824", ["paladin"]),
    "Chasseur": ("1571934601461506060", ["hunter", "chasseur"]),
    "Voleur": ("1571934604263170088", ["rogue", "voleur"]),
    "Prêtre": ("1571934606662303836", ["priest", "prêtre", "pretre"]),
    "Chaman": ("1571934996858667049", ["shaman", "chaman"]),
    "Mage": ("1571935072356139019", [r"\bmages?\b"]),
    "Démoniste": ("1571935238823739462", ["warlock", "démoniste", "demoniste"]),
    "Druide": ("1571935304837894144", ["druid", "druide"]),
}
MONTHS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
             "septembre", "octobre", "novembre", "décembre"]
MONTHS_EN = ["january", "february", "march", "april", "may", "june", "july", "august",
             "september", "october", "november", "december"]
PARIS = timezone(timedelta(hours=1))  # heure d'hiver ; l'affichage reste indicatif


# ---------------------------------------------------------------- outils
def get(url, as_json=False, data=None, method=None, headers=None):
    h = {"User-Agent": UA, "Accept": "application/json" if as_json else "*/*"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read().decode("utf-8", "replace")
    return json.loads(body) if as_json and body else body


def strip_html(s):
    s = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", s or "", flags=re.I)
    s = re.sub(r"<li[^>]*>", "\n• ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    return s.strip()


def translate(text):
    """Traduction gratuite EN -> FR (Google Translate, point d'accès public). Repli : texte anglais."""
    out = []
    chunk = ""
    for line in text.split("\n"):
        if len(chunk) + len(line) > 1500:
            out.append(chunk)
            chunk = ""
        chunk += line + "\n"
    if chunk:
        out.append(chunk)
    res = []
    for c in out:
        try:
            q = urllib.parse.urlencode({"client": "gtx", "sl": "en", "tl": "fr", "dt": "t", "q": c})
            j = get("https://translate.googleapis.com/translate_a/single?" + q, as_json=True)
            res.append("".join(seg[0] for seg in j[0] if seg and seg[0]))
        except Exception as e:  # noqa: BLE001
            print("traduction impossible :", e)
            return text, False
        time.sleep(0.5)
    return "".join(res).strip(), True


def classes_in(text):
    t = text.lower()
    found = []
    for name, (rid, keys) in ROLES.items():
        if any(re.search(k, t) for k in keys):
            found.append((name, rid))
    return found


def cut(s, n):
    return s if len(s) <= n else s[: n - 1].rsplit("\n", 1)[0] + "\n…"


def paris(iso):
    try:
        d = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except Exception:  # noqa: BLE001
        return ""
    return d.astimezone(PARIS).strftime("%d/%m à %Hh%M")


def hotfix_date(text):
    """Renvoie (jour, mois) d'une date « November 25 » / « 25 novembre » trouvée dans le texte."""
    t = text.lower()
    m = re.search(r"(" + "|".join(MONTHS_EN) + r")\s+(\d{1,2})", t)
    if m:
        return int(m.group(2)), MONTHS_EN.index(m.group(1)) + 1
    m = re.search(r"(\d{1,2})(?:er)?\s+(" + "|".join(MONTHS_FR) + r")", t)
    if m:
        return int(m.group(1)), MONTHS_FR.index(m.group(2)) + 1
    return None


# ---------------------------------------------------------------- Discord
def discord_send(content, roles):
    if DRY or not WEBHOOK:
        print("[ESSAI] message :\n" + content)
        return "dry-" + str(time.time_ns())
    payload = {"content": content, "allowed_mentions": {"parse": [], "roles": roles},
               "username": "Gazette des Veilleurs"}
    r = get(WEBHOOK + "?wait=true", as_json=True, data=json.dumps(payload).encode(),
            method="POST", headers={"Content-Type": "application/json"})
    return r["id"]


def discord_edit(msg_id, content):
    if DRY or not WEBHOOK or msg_id.startswith("dry-"):
        print(f"[ESSAI] modification {msg_id} :\n" + content)
        return
    payload = {"content": content, "allowed_mentions": {"parse": []}}
    get(WEBHOOK + "/messages/" + msg_id, as_json=True, data=json.dumps(payload).encode(),
        method="PATCH", headers={"Content-Type": "application/json"})


# ---------------------------------------------------------------- Blizzard (Kaivax)
def forever_categories(base):
    site = get(base + "/site.json", as_json=True)
    cats = site.get("categories", [])
    parents = {c["id"] for c in cats if any(k in c["name"].lower() for k in FOREVER_PARENT_NAMES)}
    return parents | {c["id"] for c in cats if c.get("parent_category_id") in parents}


def blue_posts():
    items = []
    for region, base in FORUMS:
        try:
            cats = forever_categories(base)
        except Exception as e:  # noqa: BLE001
            print(f"{region} : catégories illisibles ({e})")
            continue
        for blue in BLUES:
            try:
                q = urllib.parse.quote(f"@{blue} order:latest")
                s = get(f"{base}/search.json?q={q}", as_json=True)
            except Exception as e:  # noqa: BLE001
                print(f"{region} : recherche {blue} impossible ({e})")
                continue
            tcat = {t["id"]: (t.get("category_id"), t.get("title", "")) for t in s.get("topics", [])}
            for p in s.get("posts", [])[:15]:
                cat, title = tcat.get(p["topic_id"], (None, ""))
                if cat not in cats or p.get("username", "").lower() != blue.lower():
                    continue
                key = f"{region}:{p['topic_id']}:{p['post_number']}"
                items.append({"key": key, "region": region, "author": p["username"], "title": title,
                              "created": p["created_at"], "topic": p["topic_id"], "n": p["post_number"],
                              "url": f"{base}/t/{p['topic_id']}/{p['post_number']}", "base": base})
    return items


def blue_full_text(it):
    try:
        j = get(f"{it['base']}/posts/by_number/{it['topic']}/{it['n']}.json", as_json=True)
        return strip_html(j.get("cooked", ""))
    except Exception:  # noqa: BLE001
        try:
            t = get(f"{it['base']}/t/{it['topic']}/{it['n']}.json", as_json=True)
            for p in t["post_stream"]["posts"]:
                if p["post_number"] == it["n"]:
                    return strip_html(p["cooked"])
        except Exception as e:  # noqa: BLE001
            print("texte du message illisible :", e)
    return ""


def format_blue(it, fr, translated):
    head = f"🔵 **{it['title']}**" if it["title"] else "🔵 **Blizzard**"
    who = f"🎙️ {it['author']} (forum {it['region']}), le {paris(it['created'])}"
    note = "" if translated else "\n_(traduction indisponible : texte original)_"
    found = classes_in(fr + " " + it["title"])
    pings = " ".join(f"<@&{rid}>" for _, rid in found)
    foot = f"\n🔗 Source : <{it['url']}>\n🟠 Le décryptage Kami Labs remplacera ce message dès sa sortie."
    body_room = 1950 - len(head) - len(who) - len(foot) - len(pings) - len(note) - 10
    body = cut(fr, max(body_room, 200))
    content = f"{head}\n{who}{note}\n{pings}\n\n{body}{foot}".replace("\n\n\n", "\n\n")
    return content[:2000], [rid for _, rid in found]


# ---------------------------------------------------------------- Kami Labs
def kami_items():
    xml_text = get(KAMI_FEED)
    root = ET.fromstring(xml_text)
    out = []
    for i in root.iter("item"):
        link = (i.findtext("link") or "").strip()
        out.append({
            "key": "KAMI:" + link,
            "title": html.unescape((i.findtext("title") or "").strip()),
            "link": link,
            "pub": (i.findtext("pubDate") or "").strip(),
            "desc": strip_html(i.findtext("description") or ""),
        })
    return out


def kami_dt(pub):
    try:
        return datetime.strptime(pub, "%a, %d %b %Y %H:%M:%S %z")
    except Exception:  # noqa: BLE001
        return datetime.now(timezone.utc)


def format_kami_replacement(blue, kamis):
    first = kamis[0]
    head = f"🟠 **{first['title']}**\n✍️ Décryptage Kami Labs (en français)"
    pings = " ".join(f"<@&{rid}>" for rid in blue.get("roles", []))
    lines = []
    for k in kamis:
        resume = cut(k["desc"], 350).replace("\n", " ")
        lines.append(f"▸ **{k['title']}**\n{resume}\n<{k['link']}>")
    foot = f"\n🔵 Annonce Blizzard d'origine : <{blue['url']}>"
    content = f"{head}\n{pings}\n\n" + "\n\n".join(lines) + foot
    return cut(content, 2000)


def format_kami_new(k):
    found = classes_in(k["title"] + " " + k["desc"])
    pings = " ".join(f"<@&{rid}>" for _, rid in found)
    resume = cut(k["desc"], 900)
    content = f"🟠 **{k['title']}**\n✍️ Kami Labs\n{pings}\n\n{resume}\n🔗 <{k['link']}>".replace("\n\n\n", "\n\n")
    return cut(content, 2000), [rid for _, rid in found]


def is_hotfix_like(title):
    return bool(re.search(r"correctif|hotfix|patch|maintenance|notes de|changement", title.lower()))


# ---------------------------------------------------------------- principal
def main():
    state = {"seen": [], "messages": {}, "kami_times": [], "blue_times": [], "initialized": False}
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            state.update(json.load(f))
    seen = set(state["seen"])
    first_run = not state.get("initialized")
    changed = False
    now = datetime.now(timezone.utc)

    # 1) Kaivax
    try:
        blues = sorted(blue_posts(), key=lambda x: x["created"])
    except Exception as e:  # noqa: BLE001
        print("Blizzard illisible :", e)
        blues = []
    for it in blues:
        if it["key"] in seen:
            continue
        seen.add(it["key"])
        changed = True
        state["blue_times"].append(it["created"])
        if first_run:
            continue
        en = blue_full_text(it)
        fr, ok = translate(en) if en else ("", False)
        content, roles = format_blue(it, fr or en, ok)
        mid = discord_send(content, roles)
        d = hotfix_date(it["title"] + " " + en[:200])
        state["messages"][mid] = {"kind": "blue", "url": it["url"], "title": it["title"],
                                  "created": it["created"], "roles": roles,
                                  "date": list(d) if d else None, "kami": []}
        print("Publié (Blizzard) :", it["title"])

    # 2) Kami Labs
    try:
        kamis = sorted(kami_items(), key=lambda k: kami_dt(k["pub"]))
    except Exception as e:  # noqa: BLE001
        print("Kami Labs illisible :", e)
        kamis = []
    for k in kamis:
        if k["key"] in seen:
            continue
        seen.add(k["key"])
        changed = True
        state["kami_times"].append(kami_dt(k["pub"]).isoformat())
        if first_run:
            continue
        kd = hotfix_date(k["title"])
        target = None
        for mid, m in sorted(state["messages"].items(), key=lambda x: x[1]["created"], reverse=True):
            if m["kind"] != "blue":
                continue
            age = now - datetime.fromisoformat(m["created"].replace("Z", "+00:00"))
            if age > timedelta(days=3):
                continue
            same_day = kd and m.get("date") and tuple(m["date"]) == kd
            if same_day or (not kd and is_hotfix_like(k["title"]) and is_hotfix_like(m["title"])):
                target = mid
                break
        if target:
            m = state["messages"][target]
            m["kami"].append({"title": k["title"], "link": k["link"], "desc": k["desc"]})
            discord_edit(target, format_kami_replacement(m, m["kami"]))
            print("Message Blizzard remplacé par Kami Labs :", k["title"])
        else:
            content, roles = format_kami_new(k)
            mid = discord_send(content, roles)
            state["messages"][mid] = {"kind": "kami", "url": k["link"], "title": k["title"],
                                      "created": kami_dt(k["pub"]).isoformat(), "roles": roles,
                                      "date": list(kd) if kd else None, "kami": []}
            print("Publié (Kami Labs) :", k["title"])

    # ménage : 60 jours de messages, 500 clés vues, 200 horaires
    cutoff = now - timedelta(days=60)
    state["messages"] = {k: v for k, v in state["messages"].items()
                         if datetime.fromisoformat(v["created"].replace("Z", "+00:00")) > cutoff}
    state["seen"] = sorted(seen)[-500:]
    state["kami_times"] = state["kami_times"][-200:]
    state["blue_times"] = state["blue_times"][-200:]
    if first_run:
        state["initialized"] = True
        changed = True
        print("Premier passage : sources mémorisées, rien publié (pas de rafale d'anciens messages).")
    if changed:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1)
    print("OK", now.isoformat())


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print("ERREUR :", e)
        sys.exit(1)
