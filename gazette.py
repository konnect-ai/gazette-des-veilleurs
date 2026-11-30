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
BLUE_COLOR = 0x148EFF
KAMI_COLOR = 0xF28C28
CLASS_ICON = {"Guerrier": "⚔️", "Paladin": "🛡️", "Chasseur": "🏹", "Voleur": "🗡️", "Prêtre": "✨",
              "Chaman": "🌩️", "Mage": "🔮", "Démoniste": "😈", "Druide": "🌿"}


def _post(url, payload, method):
    return get(url, as_json=True, data=json.dumps(payload).encode(), method=method,
               headers={"Content-Type": "application/json"})


def discord_send(msg):
    """msg = {"content": str, "embeds": [...], "roles": [...]}"""
    if DRY or not WEBHOOK:
        print("[ESSAI] message :\n" + json.dumps(msg, ensure_ascii=False, indent=1))
        return "dry-" + str(time.time_ns())
    payload = {"content": msg.get("content", ""), "embeds": msg.get("embeds", []),
               "allowed_mentions": {"parse": [], "roles": msg.get("roles", [])},
               "username": "Gazette des Veilleurs"}
    return _post(WEBHOOK + "?wait=true", payload, "POST")["id"]


def discord_edit(msg_id, msg):
    if DRY or not WEBHOOK or msg_id.startswith("dry-"):
        print(f"[ESSAI] modification {msg_id} :\n" + json.dumps(msg, ensure_ascii=False, indent=1))
        return
    payload = {"content": msg.get("content", ""), "embeds": msg.get("embeds", []),
               "allowed_mentions": {"parse": []}}
    _post(WEBHOOK + "/messages/" + msg_id, payload, "PATCH")


# titres que la traduction automatique abîme (spécialisations, rubriques)
GLOSSAIRE = {
    "cours": "Classes", "classes": "Classes", "solde": "Équilibre", "équilibre": "Équilibre",
    "saint": "Sacré", "sacré": "Sacré", "sainte": "Sacré", "rétribution": "Vindicte", "vindicte": "Vindicte",
    "protection": "Protection", "restauration": "Restauration", "féral": "Combat farouche",
    "sauvage": "Combat farouche", "farouche": "Combat farouche", "amélioration": "Amélioration",
    "élémentaire": "Élémentaire", "discipline": "Discipline", "ombre": "Ombre", "armes": "Armes",
    "fureur": "Fureur", "feu": "Feu", "givre": "Givre", "arcane": "Arcanes", "arcanes": "Arcanes",
    "affliction": "Affliction", "démonologie": "Démonologie", "destruction": "Destruction",
    "assassinat": "Assassinat", "combat": "Combat", "finesse": "Finesse", "subtilité": "Finesse",
    "maîtrise des bêtes": "Maîtrise des bêtes", "précision": "Précision", "survie": "Survie",
    "objets": "Objets", "articles": "Objets", "donjons et raids": "Donjons et raids",
    "jcj": "JcJ", "pvp": "JcJ", "quêtes": "Quêtes", "professions": "Métiers", "métiers": "Métiers",
    "créatures et pnj": "Créatures et PNJ", "pnj": "PNJ", "général": "Général", "divers": "Divers",
    "interface utilisateur": "Interface", "races": "Races",
}


def pretty_body(text):
    """Met en forme un texte de correctifs : rubriques en titres, classes en gras avec icône,
    spécialisations soulignées, détails en puces."""
    out = []
    names = {n.lower(): n for n in CLASS_ICON}
    names.update({"démoniste": "Démoniste", "prêtre": "Prêtre", "pretre": "Prêtre"})
    for raw in text.split("\n"):
        line = raw.strip().lstrip("•-– ").strip()
        mois = "|".join(MONTHS_FR + MONTHS_EN)
        if not line or (len(line) < 25 and (hotfix_date(line) or re.search(rf"(?i)\b({mois})\b\s*\d", line))):
            continue
        low = line.lower().rstrip(" :")
        base = re.sub(r"[/ ].*$", "", low)  # « druide/druidesse » -> « druide »
        short = len(line) < 40 and not line.endswith((".", "!", ")"))
        if base in names and len(line) < 30:
            out.append(f"\n**{CLASS_ICON[names[base]]} {names[base]}**")
        elif short and low in ("classes", "cours"):
            out.append("\n### ⚔️ Classes")
        elif short and low in GLOSSAIRE and GLOSSAIRE[low] in (
                "Objets", "Donjons et raids", "JcJ", "Quêtes", "Métiers", "Créatures et PNJ",
                "PNJ", "Général", "Divers", "Interface", "Races"):
            out.append(f"\n### 📌 {GLOSSAIRE[low]}")
        elif short:
            out.append(f"__{GLOSSAIRE.get(low, line)}__")
        else:
            out.append("▸ " + line)
    return "\n".join(out).strip()


def og_image(url):
    try:
        page = get(url)
        m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', page)
        return m.group(1) if m else None
    except Exception:  # noqa: BLE001
        return None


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


def ping_line(found):
    if not found:
        return ""
    return "📣 " + " ".join(f"<@&{rid}>" for _, rid in found)


def format_blue(it, fr, translated):
    found = classes_in(fr + " " + it["title"])
    d = hotfix_date(it["title"])
    title = it["title"] or "Annonce Blizzard"
    if d and "hotfix" in title.lower():
        title = f"Correctifs WoW Forever du {d[0]} {MONTHS_FR[d[1]-1]}"
    who = "Kaivax" if it["author"].lower() == "kaivax" else it["author"]
    lead = "🔵 **Blizzard vient de parler !** " + (
        "Nouveaux correctifs sur WoW Forever, voici ce qui change 👇" if "correctif" in title.lower()
        else "Message officiel sur WoW Forever 👇")
    embed = {
        "color": BLUE_COLOR,
        "author": {"name": f"🎙️ {who} · forum Blizzard {it['region']}"},
        "title": "🛠️ " + title,
        "url": it["url"],
        "description": cut(pretty_body(fr), 3900),
        "footer": {"text": ("Traduction automatique · " if translated else "Texte original · ")
                   + "le décryptage Kami Labs remplacera ce message"},
        "timestamp": it["created"],
    }
    if found:
        embed["fields"] = [{"name": "🎯 Classes concernées",
                            "value": " · ".join(f"{CLASS_ICON[n]} {n}" for n, _ in found), "inline": False}]
    content = (lead + "\n" + ping_line(found)).strip()
    return {"content": content, "embeds": [embed], "roles": [rid for _, rid in found]}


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
            "desc": re.sub(r"(L.article .{0,200} est apparu en premier sur .*|\[…\]|\[\.\.\.\])\s*$", "…",
                           strip_html(i.findtext("description") or "")).strip(),
        })
    return out


def kami_dt(pub):
    try:
        return datetime.strptime(pub, "%a, %d %b %Y %H:%M:%S %z")
    except Exception:  # noqa: BLE001
        return datetime.now(timezone.utc)


def kami_embed(k, extra_links=None, blue_url=None):
    e = {
        "color": KAMI_COLOR,
        "author": {"name": "✍️ Kami Labs · décryptage en français"},
        "title": "🟠 " + k["title"],
        "url": k["link"],
        "description": cut(k["desc"], 700) + f"\n\n➡️ **[Lire l'article complet]({k['link']})**",
        "footer": {"text": "Kami Labs · WoW Forever"},
        "timestamp": kami_dt(k["pub"]).isoformat() if k.get("pub") else None,
    }
    img = k.get("img") or og_image(k["link"])
    if img:
        e["image"] = {"url": img}
    fields = []
    if extra_links:
        fields.append({"name": "📚 Aussi chez Kami Labs",
                       "value": "\n".join(f"▸ [{x['title']}]({x['link']})" for x in extra_links)[:1000],
                       "inline": False})
    if blue_url:
        fields.append({"name": "🔵 Annonce officielle", "value": f"[Message Blizzard d'origine]({blue_url})",
                       "inline": False})
    if fields:
        e["fields"] = fields
    if not e["timestamp"]:
        del e["timestamp"]
    return e


def format_kami_replacement(blue, kamis):
    first = kamis[0]
    found = [(n, rid) for n, (rid, _) in ROLES.items() if rid in blue.get("roles", [])]
    lead = "🟠 **Le décryptage Kami Labs est tombé !** Les correctifs expliqués en clair 👇"
    content = (lead + "\n" + ping_line(found)).strip()
    return {"content": content,
            "embeds": [kami_embed(first, extra_links=kamis[1:], blue_url=blue["url"])]}


def format_kami_new(k):
    found = classes_in(k["title"] + " " + k["desc"])
    lead = "🟠 **Nouveau chez Kami Labs** sur WoW Forever 👇"
    content = (lead + "\n" + ping_line(found)).strip()
    return {"content": content, "embeds": [kami_embed(k)], "roles": [rid for _, rid in found]}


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
        msg = format_blue(it, fr or en, ok)
        mid = discord_send(msg)
        d = hotfix_date(it["title"] + " " + en[:200])
        state["messages"][mid] = {"kind": "blue", "url": it["url"], "title": it["title"],
                                  "created": it["created"], "roles": msg["roles"],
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
            m["kami"].append({"title": k["title"], "link": k["link"], "desc": k["desc"], "pub": k["pub"]})
            discord_edit(target, format_kami_replacement(m, m["kami"]))
            print("Message Blizzard remplacé par Kami Labs :", k["title"])
        else:
            msg = format_kami_new(k)
            mid = discord_send(msg)
            state["messages"][mid] = {"kind": "kami", "url": k["link"], "title": k["title"],
                                      "created": kami_dt(k["pub"]).isoformat(), "roles": msg["roles"],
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


def demo():
    """Test grandeur nature : dernier correctif Kaivax -> traduit et publié, puis remplacé par
    l'article Kami Labs du même jour, puis dernier article Kami Labs hors correctifs. Ne touche pas à la mémoire."""
    blues = [b for b in sorted(blue_posts(), key=lambda x: x["created"], reverse=True)
             if "hotfix" in b["title"].lower() and b["region"] == "US"]
    kamis = sorted(kami_items(), key=lambda k: kami_dt(k["pub"]), reverse=True)
    if blues:
        it = blues[0]
        en = blue_full_text(it)
        fr, ok = translate(en) if en else ("", False)
        msg = format_blue(it, fr or en, ok)
        mid = discord_send(msg)
        print("DÉMO publié (Blizzard) :", it["title"])
        d = hotfix_date(it["title"])
        same = [k for k in kamis if d and hotfix_date(k["title"]) == d]
        same.sort(key=lambda k: kami_dt(k["pub"]))
        if same:
            time.sleep(20)
            blue = {"url": it["url"], "roles": msg["roles"]}
            discord_edit(mid, format_kami_replacement(blue, same))
            print("DÉMO remplacé par Kami Labs :", same[0]["title"])
    other = [k for k in kamis if not is_hotfix_like(k["title"])]
    if other:
        discord_send(format_kami_new(other[0]))
        print("DÉMO publié (Kami Labs) :", other[0]["title"])


if __name__ == "__main__":
    try:
        demo() if os.environ.get("DEMO") == "1" else main()
    except Exception as e:  # noqa: BLE001
        print("ERREUR :", e)
        sys.exit(1)
