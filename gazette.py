#!/usr/bin/env python3
"""Gazette des Veilleurs : relaie dans Discord (#gazette) les messages WoW Forever
de Kaivax (forums Blizzard US + EU, traduits en français) et les articles WoW Forever
de Kami Labs. Quand Kami Labs publie sur un sujet déjà relayé (correctifs du même jour),
le message Blizzard est MODIFIÉ au lieu d'en publier un second.

Bibliothèque standard Python uniquement. Secret requis : DISCORD_WEBHOOK (URL du webhook).
État conservé dans state.json (commité par le workflow).
"""
import email.utils
import html
import html.parser
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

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
PARIS = ZoneInfo("Europe/Paris")  # heure d'été / d'hiver automatique
PAUSE = {"fin": ""}  # traducteurs épuisés : on les laisse souffler 45 min


def nuit():
    """Entre 23 h et 9 h : on publie tout de suite, mais sans faire sonner les téléphones."""
    h = datetime.now(PARIS).hour
    return h >= 23 or h < 9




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


SORTS_RAW = "Heroic Strike=Frappe héroïque|Rend=Pourfendre|Thunder Clap=Coup de tonnerre|Hamstring=Brise-genou|Mortal Strike=Frappe mortelle|Bloodthirst=Sanguinaire|Whirlwind=Tourbillon|Execute=Exécution|Overpower=Fulgurance|Shield Slam=Heurt de bouclier|Shield Block=Maîtrise du blocage|Shield Wall=Mur protecteur|Revenge=Vengeance|Sunder Armor=Fracasser armure|Taunt=Provocation|Cleave=Enchaînement|Battle Shout=Cri de guerre|Demoralizing Shout=Cri démoralisant|Intercept=Interception|Pummel=Volée de coups|Recklessness=Témérité|Retaliation=Représailles|Berserker Rage=Rage berserker|Slam=Heurtoir|Sweeping Strikes=Attaques circulaires|Bloodrage=Rage sanguinaire|Intimidating Shout=Cri d'intimidation|Concussion Blow=Coup traumatisant|Last Stand=Dernier rempart|Piercing Howl=Hurlement perçant|Deep Wounds=Blessures profondes|Holy Light=Lumière sacrée|Flash of Light=Éclair lumineux|Judgement=Jugement|Seal of Righteousness=Sceau de piété|Seal of Command=Sceau d'autorité|Seal of the Crusader=Sceau du Croisé|Seal of Light=Sceau de lumière|Seal of Wisdom=Sceau de sagesse|Seal of Justice=Sceau de justice|Hammer of Justice=Marteau de la justice|Exorcism=Exorcisme|Consecration=Consécration|Holy Shock=Horion sacré|Holy Shield=Bouclier sacré|Divine Shield=Bouclier divin|Blessing of Protection=Bénédiction de protection|Blessing of Freedom=Bénédiction de liberté|Blessing of Might=Bénédiction de puissance|Blessing of Wisdom=Bénédiction de sagesse|Blessing of Kings=Bénédiction des rois|Blessing of Salvation=Bénédiction de salut|Blessing of Sanctuary=Bénédiction du sanctuaire|Lay on Hands=Imposition des mains|Hammer of Wrath=Marteau de courroux|Repentance=Repentir|Devotion Aura=Aura de dévotion|Retribution Aura=Aura de vindicte|Concentration Aura=Aura de concentration|Righteous Fury=Fureur vertueuse|Divine Favor=Faveur divine|Cleanse=Épuration|Holy Wrath=Colère divine|Turn Undead=Renvoi des morts-vivants|Seal of Command=Sceau d'autorité|Aimed Shot=Visée|Multi-Shot=Flèches multiples|Arcane Shot=Tir des arcanes|Serpent Sting=Morsure de serpent|Viper Sting=Morsure de vipère|Scorpid Sting=Piqûre de scorpide|Concussive Shot=Trait de choc|Hunter's Mark=Marque du chasseur|Rapid Fire=Tir rapide|Feign Death=Feindre la mort|Freezing Trap=Piège givrant|Immolation Trap=Piège d'immolation|Explosive Trap=Piège explosif|Frost Trap=Piège de givre|Aspect of the Hawk=Aspect du faucon|Aspect of the Monkey=Aspect du singe|Aspect of the Cheetah=Aspect du guépard|Aspect of the Pack=Aspect de la meute|Bestial Wrath=Courroux bestial|Mend Pet=Guérison du familier|Scatter Shot=Flèche de dispersion|Wyvern Sting=Piqûre de wyverne|Trueshot Aura=Aura de précision|Volley=Salve|Disengage=Désengagement|Wing Clip=Coupure d'ailes|Raptor Strike=Attaque du raptor|Mongoose Bite=Morsure de la mangouste|Counterattack=Contre-attaque|Tranquilizing Shot=Tir tranquillisant|Steady Shot=Tir assuré|Auto Shot=Tir automatique|Kill Command=Ordre de tuer|Dismiss Pet=Renvoyer le familier|Sinister Strike=Attaque pernicieuse|Backstab=Attaque sournoise|Ambush=Embuscade|Eviscerate=Éviscération|Slice and Dice=Débiter|Garrote=Garrot|Cheap Shot=Coup bas|Kidney Shot=Aiguillon perfide|Sap=Assommer|Gouge=Suriner|Blind=Cécité|Vanish=Disparition|Evasion=Évasion|Kick=Coup de pied|Stealth=Camouflage|Distract=Distraction|Expose Armor=Exposer l'armure|Hemorrhage=Hémorragie|Blade Flurry=Déluge de lames|Adrenaline Rush=Poussée d'adrénaline|Cold Blood=Sang froid|Premeditation=Préméditation|Ghostly Strike=Frappe fantomatique|Feint=Feinte|Instant Poison=Poison instantané|Deadly Poison=Poison mortel|Crippling Poison=Poison affaiblissant|Mind-numbing Poison=Poison de distraction mentale|Wound Poison=Poison douloureux|Blinding Powder=Poudre aveuglante|Relentless Strikes=Frappes implacables|Power Word: Shield=Mot de pouvoir : Bouclier|Power Word: Fortitude=Mot de pouvoir : Robustesse|Shadow Word: Pain=Mot de l'ombre : Douleur|Mind Blast=Attaque mentale|Mind Flay=Fouet mental|Shadowform=Forme d'Ombre|Vampiric Embrace=Étreinte vampirique|Psychic Scream=Cri psychique|Flash Heal=Soins rapides|Greater Heal=Soins supérieurs|Lesser Heal=Soins inférieurs|Renew=Rénovation|Prayer of Healing=Prière de soins|Holy Fire=Flammes sacrées|Smite=Châtiment|Inner Fire=Feu intérieur|Inner Focus=Focalisation améliorée|Power Infusion=Infusion de puissance|Dispel Magic=Dissipation de la magie|Mind Control=Contrôle mental|Holy Nova=Nova sacrée|Lightwell=Puits de lumière|Spirit of Redemption=Esprit de rédemption|Devouring Plague=Peste dévorante|Desperate Prayer=Prière du désespoir|Shadow Weaving=Tissage de l'ombre|Mana Burn=Brûlure de mana|Abolish Disease=Abolir maladie|Divine Spirit=Esprit divin|Shadow Protection=Protection contre l'Ombre|Lightning Bolt=Éclair|Chain Lightning=Chaîne d'éclairs|Earth Shock=Horion de terre|Flame Shock=Horion de flammes|Frost Shock=Horion de givre|Healing Wave=Vague de soins|Lesser Healing Wave=Vague de soins inférieurs|Chain Heal=Salve de guérison|Stormstrike=Frappe-tempête|Windfury Weapon=Arme Furie-des-vents|Rockbiter Weapon=Arme Croque-roc|Flametongue Weapon=Arme Langue de feu|Frostbrand Weapon=Arme de givre|Lightning Shield=Bouclier de foudre|Ghost Wolf=Loup fantôme|Grounding Totem=Totem de glèbe|Windfury Totem=Totem Furie-des-vents|Grace of Air Totem=Totem de grâce aérienne|Strength of Earth Totem=Totem de force de la terre|Mana Spring Totem=Totem Fontaine de mana|Mana Tide Totem=Totem de vague de mana|Healing Stream Totem=Totem guérisseur|Searing Totem=Totem incendiaire|Fire Nova Totem=Totem Nova de feu|Magma Totem=Totem de magma|Tremor Totem=Totem de séisme|Earthbind Totem=Totem de lien terrestre|Stoneskin Totem=Totem de peau de pierre|Elemental Mastery=Maîtrise élémentaire|Clearcasting=Idées claires|Nature's Swiftness=Rapidité de la nature|Reincarnation=Réincarnation|Ancestral Spirit=Esprit ancestral|Flurry=Rafale|Fireball=Boule de feu|Frostbolt=Éclair de givre|Arcane Missiles=Projectiles des arcanes|Arcane Explosion=Explosion des arcanes|Fire Blast=Trait de feu|Pyroblast=Explosion pyrotechnique|Scorch=Brûlure|Flamestrike=Choc de flammes|Cone of Cold=Cône de froid|Frost Nova=Nova de givre|Ice Block=Bloc de glace|Ice Barrier=Barrière de glace|Mana Shield=Bouclier de mana|Polymorph=Métamorphose|Counterspell=Contresort|Blink=Transfert|Evocation=Évocation|Arcane Power=Pouvoir arcanique|Presence of Mind=Présence spirituelle|Combustion=Combustion|Blast Wave=Vague explosive|Ignite=Enflammer|Cold Snap=Morsure du froid|Arcane Intellect=Intelligence des arcanes|Frost Armor=Armure de givre|Ice Armor=Armure de glace|Mage Armor=Armure du mage|Conjure Water=Invocation d'eau|Conjure Food=Invocation de nourriture|Slow Fall=Chute lente|Winter's Chill=Froid hivernal|Shadow Bolt=Trait de l'ombre|Immolate=Immolation|Curse of Agony=Malédiction d'agonie|Curse of Doom=Malédiction funeste|Curse of the Elements=Malédiction des éléments|Curse of Shadow=Malédiction de l'ombre|Curse of Recklessness=Malédiction de témérité|Curse of Weakness=Malédiction de faiblesse|Curse of Tongues=Malédiction des langages|Curse of Exhaustion=Malédiction d'épuisement|Drain Life=Drain de vie|Drain Mana=Drain de mana|Drain Soul=Siphon d'âme|Life Tap=Connexion|Howl of Terror=Hurlement de terreur|Death Coil=Voile mortel|Searing Pain=Douleur brûlante|Soul Fire=Feu de l'âme|Shadowburn=Brûlure de l'ombre|Conflagrate=Conflagration|Rain of Fire=Pluie de feu|Hellfire=Flammes infernales|Siphon Life=Siphon de vie|Dark Pact=Pacte noir|Fel Domination=Domination corrompue|Soul Link=Lien spirituel|Demonic Sacrifice=Sacrifice démoniaque|Health Funnel=Captation de vie|Enslave Demon=Asservir démon|Healthstone=Pierre de soins|Soulstone=Pierre d'âme|Spellstone=Pierre de sort|Firestone=Pierre de feu|Demon Armor=Armure démoniaque|Demon Skin=Peau de démon|Shadow Ward=Gardien de l'ombre|Nightfall=Crépuscule|Starfire=Feu stellaire|Moonfire=Éclat lunaire|Insect Swarm=Essaim d'insectes|Hurricane=Ouragan|Entangling Roots=Sarments|Hibernate=Hibernation|Rejuvenation=Récupération|Regrowth=Rétablissement|Healing Touch=Toucher guérisseur|Tranquility=Tranquillité|Swiftmend=Prompte guérison|Innervate=Innervation|Barkskin=Écorce|Moonkin Form=Forme de sélénien|Dire Bear Form=Forme d'ours redoutable|Bear Form=Forme d'ours|Cat Form=Forme de félin|Travel Form=Forme de voyage|Aquatic Form=Forme aquatique|Maul=Mutiler|Swipe=Balayage|Growl=Grondement|Bash=Sonner|Frenzied Regeneration=Régénération frénétique|Feral Charge=Charge farouche|Faerie Fire=Lucioles|Rake=Griffure|Shred=Lambeau|Ferocious Bite=Morsure féroce|Pounce=Traquenard|Prowl=Rôder|Tiger's Fury=Fureur du tigre|Mark of the Wild=Marque du fauve|Gift of the Wild=Don du fauve|Thorns=Épines|Abolish Poison=Abolir le poison|Rebirth=Renaissance|Nature's Grasp=Emprise de la nature|Omen of Clarity=Augure de clarté|Moonkin Aura=Aura de sélénien|Leader of the Pack=Chef de la meute"
SORTS = dict(x.split("=", 1) for x in SORTS_RAW.split("|"))
SORTS_ORDRE = sorted(SORTS, key=len, reverse=True)


WH_TYPES = {6: "spell", 3: "item", 1: "npc", 5: "quest"}
NOMS_FR = {}  # cache des noms officiels français trouvés sur Wowhead (fr)
try:
    with open(STATE_FILE, encoding="utf-8") as _f:
        NOMS_FR.update(json.load(_f).get("noms_fr", {}))
except Exception:  # noqa: BLE001
    pass


def wowhead_fr(term):
    """Nom officiel français d'un sort/objet/PNJ via Wowhead (version Forever puis Classic)."""
    if term in NOMS_FR:
        return NOMS_FR[term]
    fr = None
    for env in ("forever", "classic"):
        try:
            q = urllib.parse.quote(term)
            j = get(f"https://www.wowhead.com/{env}/search/suggestions-template?q={q}", as_json=True)
            hit = next((r for r in j.get("results", []) if r.get("name", "").lower() == term.lower()
                        and r.get("type") in WH_TYPES), None)
            if hit:
                t = get(f"https://nether.wowhead.com/{env}/fr/tooltip/{WH_TYPES[hit['type']]}/{hit['id']}",
                        as_json=True)
                fr = t.get("name") if not str(t.get("name", "")).startswith("[") else None
                if fr:
                    break
        except Exception as e:  # noqa: BLE001
            print("wowhead", env, term, ":", e)
    NOMS_FR[term] = fr
    print("nom FR :", term, "->", fr)
    return fr


def termes_candidats(text):
    """Noms propres anglais de 2 à 5 mots (ex. Starlight Wrath, Altar of the Deeps)."""
    pat = r"\b[A-Z][a-z'\-]+(?:\s+(?:of|the)?\s*[A-Z][a-z'\-]+){1,4}\b"
    vus = []
    for m in re.finditer(pat, text):
        t = re.sub(r"^(?:Fixed|The|This|We|In|When|Hotfixes)\s+", "", m.group(0).strip())
        if " " in t and t not in vus and t not in SORTS:
            vus.append(t)
    return vus[:30]


def proteger_sorts(text):
    """Remplace les noms anglais (sorts, objets, PNJ) par des jetons que la traduction ne touche pas,
    avec le nom officiel français : glossaire maison, puis Wowhead en français."""
    for t in termes_candidats(text):
        fr = wowhead_fr(t)
        if fr:
            SORTS[t] = fr
    used = []
    for en in sorted(SORTS, key=len, reverse=True):
        pat = re.compile(r"(?<![\w'])" + re.escape(en) + r"(?![\w])")
        if pat.search(text):
            used.append(en)
            text = pat.sub(f"ZQ{len(used) - 1}QZ", text)
    return text, used


def rendre_sorts(text, used):
    return re.sub(r"ZQ\s*(\d+)\s*QZ", lambda m: f"**{SORTS[used[int(m.group(1))]]}**"
                  if int(m.group(1)) < len(used) else m.group(0), text, flags=re.I)


def translate(text):
    if datetime.now(timezone.utc).isoformat() < PAUSE["fin"]:
        return text, False
    text, used = proteger_sorts(text)
    fr, ok = _translate(text)
    return rendre_sorts(fr, used), ok


def _chunks(text, n):
    out, chunk = [], ""
    for line in text.split("\n"):
        while len(line) > n:  # ligne trop longue : coupe au dernier espace
            cut_at = line.rfind(" ", 0, n) if " " in line[:n] else n
            if chunk:
                out.append(chunk)
                chunk = ""
            out.append(line[:cut_at] + "\n")
            line = line[cut_at:].lstrip()
        if len(chunk) + len(line) > n:
            out.append(chunk)
            chunk = ""
        chunk += line + "\n"
    if chunk:
        out.append(chunk)
    return out


def _google(c):
    q = urllib.parse.urlencode({"client": "gtx", "sl": "en", "tl": "fr", "dt": "t", "q": c})
    j = get("https://translate.googleapis.com/translate_a/single?" + q, as_json=True)
    return "".join(seg[0] for seg in j[0] if seg and seg[0])


def _mymemory(c):
    q = urllib.parse.urlencode({"q": c, "langpair": "en|fr", "de": "gazette-bot@users.noreply.github.com"})
    j = get("https://api.mymemory.translated.net/get?" + q, as_json=True)
    if str(j.get("responseStatus")) != "200":
        raise RuntimeError(j.get("responseDetails"))
    return html.unescape(j["responseData"]["translatedText"]) + "\n"


GOOGLE_HS = []  # Google a refusé une fois (429) : on ne l'attend plus pendant ce passage


def _translate(text):
    """Traduction gratuite EN -> FR : Google (3 essais) puis MyMemory en secours.
    Échec complet -> (texte anglais, False) : l'appelant NE publie PAS et réessaie plus tard."""
    if not text.strip():
        return text, True
    for name, fn, size in (("Google", _google, 1500), ("MyMemory", _mymemory, 450)):
        if name == "Google" and GOOGLE_HS:
            continue
        res = []
        try:
            for c in _chunks(text, size):
                for essai in range(3):
                    try:
                        res.append(fn(c) if c.strip() else c)
                        break
                    except Exception:  # noqa: BLE001
                        if essai == 2:
                            raise
                        time.sleep(2 * (essai + 1))
                time.sleep(0.5)
            return "".join(res).strip(), True
        except Exception as e:  # noqa: BLE001
            print(f"traduction {name} impossible :", e)
            if name == "Google":
                GOOGLE_HS.append(1)
    PAUSE["fin"] = (datetime.now(timezone.utc) + timedelta(minutes=45)).isoformat()
    return text, False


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
    for essai in range(5):
        try:
            return get(url, as_json=True, data=json.dumps(payload).encode(), method=method,
                       headers={"Content-Type": "application/json"})
        except urllib.error.HTTPError as e:
            if e.code != 429 or essai == 4:  # 429 = Discord demande de ralentir
                raise
            time.sleep(min(60, float(e.headers.get("Retry-After") or 3) + 1))


EDITION = {"active": False, "id": None}  # message d'ouverture de l'édition de 20 h


def court(t, n):
    t = " ".join(t.split())
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0].rstrip(" ,;:…") + "…"


def titre_edition():
    j = datetime.now(PARIS)
    jour = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"][j.weekday()]
    return f"# 📰 La gazette du {jour} {'1er' if j.day == 1 else j.day} {MONTHS_FR[j.month - 1]}\n"


def ouvrir_edition():
    """Envoyé juste avant la première nouveauté du jour (rien de neuf = aucun message)."""
    EDITION["active"] = False
    EDITION["id"] = discord_send({"content": titre_edition() + "Les nouvelles du jour sur WoW Forever 👇", "silent": True})
    time.sleep(1)


def fermer_edition(parties):
    """Sommaire rangé par source : [(titre de partie, [lignes])]"""
    parties = [(n, ls) for n, ls in parties if ls]
    if EDITION["id"] and parties:
        texte = titre_edition() + "\n".join(
            f"### {n}\n" + "\n".join("▸ " + court(x, 110) for x in ls[:8])
            + (f"\n▸ … et {len(ls) - 8} de plus" if len(ls) > 8 else "") for n, ls in parties)
        discord_edit(EDITION["id"], {"content": cut(texte, 1900)})


def discord_send(msg):
    """msg = {"content": str, "embeds": [...], "roles": [...]}"""
    if EDITION["active"]:
        ouvrir_edition()
    if DRY or not WEBHOOK:
        print("[ESSAI] message :\n" + json.dumps(msg, ensure_ascii=False, indent=1))
        return "dry-" + str(time.time_ns())
    payload = {"content": msg.get("content", ""), "embeds": msg.get("embeds", []),
               "allowed_mentions": {"parse": [], "roles": msg.get("roles", [])}, "flags": 4096 if msg.get("silent") or nuit() else 0,
               "username": "Gazette des Veilleurs"}
    return _post(WEBHOOK + "?wait=true", payload, "POST")["id"]


def discord_delete(msg_id):
    if DRY or not WEBHOOK or msg_id.startswith("dry-"):
        print(f"[ESSAI] suppression {msg_id}")
        return
    get(WEBHOOK + "/messages/" + msg_id, method="DELETE")


def discord_edit(msg_id, msg):
    if DRY or not WEBHOOK or msg_id.startswith("dry-"):
        print(f"[ESSAI] modification {msg_id} :\n" + json.dumps(msg, ensure_ascii=False, indent=1))
        return
    # champ absent = laissé tel quel par Discord (la carte Kami Labs survit à une correction du texte, et inversement)
    payload = {**{c: msg[c] for c in ("content", "embeds") if c in msg},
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
            out.append(f"\n## {CLASS_ICON[names[base]]} <@&{ROLES[names[base]][0]}>\n")
        elif short and low in ("classes", "cours"):
            out.append("\n## ⚔️ Classes\n")
        elif short and low in GLOSSAIRE and GLOSSAIRE[low] in (
                "Objets", "Donjons et raids", "JcJ", "Quêtes", "Métiers", "Créatures et PNJ",
                "PNJ", "Général", "Divers", "Interface", "Races"):
            out.append(f"\n## 📌 {GLOSSAIRE[low]}\n")
        elif short:
            out.append(f"\n### {GLOSSAIRE.get(low, line)}\n")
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
    site = get_patient(base + "/site.json")
    cats = site.get("categories", [])
    parents = {c["id"] for c in cats if any(k in c["name"].lower() for k in FOREVER_PARENT_NAMES)}
    return parents | {c["id"] for c in cats if c.get("parent_category_id") in parents}


LECTURE = {"echec": set()}  # forums Blizzard illisibles pendant ce passage (« US », « EU »)


def get_patient(url, essais=3):
    """Lecture JSON avec nouveaux essais : un hoquet de Blizzard ne fait pas rater un passage."""
    for essai in range(essais):
        try:
            return get(url, as_json=True)
        except Exception:  # noqa: BLE001
            if essai == essais - 1:
                raise
            time.sleep(5 * (essai + 1))


def blue_par_categories(region, base, cats, blue):
    """Secours si la recherche du forum ne répond pas : sujets ouverts par Kaivax, lus catégorie par catégorie."""
    items, lus, ok = [], set(), False
    for cat in sorted(cats):
        try:
            j = get(f"{base}/c/{cat}/l/latest.json", as_json=True)
        except Exception as e:  # noqa: BLE001
            print(f"{region} : catégorie {cat} illisible ({e})")
            continue
        ok = True
        noms = {u["id"]: u.get("username", "") for u in j.get("users", [])}
        sujets = [t for t in j.get("topic_list", {}).get("topics", []) if t.get("posters")
                  and noms.get(t["posters"][0].get("user_id"), "").lower() == blue.lower()]
        for t in sujets[:6]:
            if t["id"] in lus:
                continue
            lus.add(t["id"])
            try:
                fil = get(f"{base}/t/{t['id']}/{t.get('highest_post_number', 1)}.json", as_json=True)
            except Exception as e:  # noqa: BLE001
                print(f"{region} : sujet {t['id']} illisible ({e})")
                continue
            for p in fil.get("post_stream", {}).get("posts", []):
                if p.get("username", "").lower() == blue.lower():
                    items.append({"key": f"{region}:{t['id']}:{p['post_number']}", "region": region,
                                  "author": p["username"], "title": t.get("title", ""), "created": p["created_at"],
                                  "topic": t["id"], "n": p["post_number"],
                                  "url": f"{base}/t/{t['id']}/{p['post_number']}", "base": base})
    if not ok:
        raise RuntimeError("aucune catégorie lisible")
    limite = (datetime.now(timezone.utc) - timedelta(days=4)).isoformat()
    return [i for i in items if i["created"] > limite]  # le secours ne ressort jamais de vieux messages


def blue_posts():
    items = []
    for region, base in FORUMS:
        try:
            cats = forever_categories(base)
        except Exception as e:  # noqa: BLE001
            print(f"{region} : catégories illisibles ({e})")
            LECTURE["echec"].add(region)
            continue
        for blue in BLUES:
            try:
                q = urllib.parse.quote(f"@{blue} order:latest")
                s = get_patient(f"{base}/search.json?q={q}")
            except Exception as e:  # noqa: BLE001
                print(f"{region} : recherche {blue} impossible ({e}), lecture par catégories")
                try:
                    items += blue_par_categories(region, base, cats, blue)
                except Exception as e2:  # noqa: BLE001
                    print(f"{region} : secours impossible ({e2})")
                    LECTURE["echec"].add(region)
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


CLASS_WORDS = {
    "Guerrier": r"guerri(?:er|ère)s?", "Paladin": r"paladins?", "Chasseur": r"chasseu(?:r|se)s?",
    "Voleur": r"voleu(?:r|se)s?", "Prêtre": r"prêtres?(?:ses?)?", "Chaman": r"chamans?",
    "Mage": r"mages?", "Démoniste": r"démonistes?", "Druide": r"druides?(?:ses?)?",
}


def mention_classes(line):
    """Remplace les noms de classes du texte par la mention du rôle (@Classe)."""
    for name, pat in CLASS_WORDS.items():
        line = re.sub(rf"(?i)(?<![\w@&<])({pat})(?![\w>])", f"<@&{ROLES[name][0]}>", line)
    return line


def split_msgs(text, n=1900):
    parts, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > n:
            parts.append(cur.rstrip())
            cur = ""
        cur += line + "\n"
    if cur.strip():
        parts.append(cur.rstrip())
    return parts


def format_blue(it, fr, translated):
    """Renvoie une LISTE de messages texte (taille normale, pas d'embed)."""
    found = classes_in(fr + " " + it["title"])
    d = tuple(it["date"]) if it.get("date") else hotfix_date(it["title"])
    title = it["title"] or "Annonce Blizzard"
    if d and "hotfix" in title.lower():
        title = f"Correctifs WoW Forever du {d[0]} {MONTHS_FR[d[1]-1]}"
    elif it.get("title_fr"):
        title = it["title_fr"]
    who = "Kaivax" if it["author"].lower() == "kaivax" else it["author"]
    head = (f"# 🔵 {title}\n"
            f"🎙️ **{who}** · forum Blizzard {it['region']} · [message original](<{it['url']}>)\n"
            "───────────────")
    body = pretty_body(fr)
    vf = wowgg_fr(d) if d and "hotfix" in (it["title"] or "").lower() else None
    foot = ("\n───────────────\n-# 🌐 " + ("Traduction automatique" if translated else "Texte original")
            + (f" · 🇫🇷 [version française soignée sur wow.gg](<{vf}>)" if vf else "")
            + " · l'explication de Kami Labs s'ajoutera en tête dès sa sortie")
    parts = split_msgs(head + "\n" + body + foot)
    roles = [rid for _, rid in found]
    out = [{"content": p, "embeds": [], "roles": [], "silent": True} for p in parts]
    if roles:
        out.append({"content": "📣 Correctifs du jour pour : " + " ".join(f"<@&{r}>" for r in roles), "embeds": [], "roles": roles})
    return out



def post_date(it, body=None):
    """Date réelle d'un correctif : la 1re ligne du message (« December 1, 2026 »).
    Le titre du fil Blizzard change à chaque nouveau correctif : il ne sert qu'en dernier recours."""
    body = body if body is not None else blue_full_text(it)
    for line in (body or "").split("\n")[:3]:
        d = hotfix_date(line) if len(line) < 40 else None
        if d:
            return d
    return hotfix_date(it["title"])


def wowgg_fr(d):
    """Lien vers la traduction française de wow.gg si elle existe (sinon None)."""
    url = f"https://wow.gg/fr/guides/wow-forever-hotfixes-{d[0]:02d}-{d[1]:02d}-26"
    try:
        get(url, headers={"User-Agent": JH_UA})
        return url
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- Blizzard (version française officielle)
BLIZZ_FR_PAGES = ["https://news.blizzard.com/fr-fr/article/24315281"]
BLIZZ_FR_LISTES = ["https://worldofwarcraft.blizzard.com/fr-fr/content-update-notes",
                   "https://news.blizzard.com/fr-fr/world-of-warcraft"]


def blizz_fr_pages():
    pages = list(BLIZZ_FR_PAGES)
    for liste in BLIZZ_FR_LISTES:
        try:
            page = get(liste, headers={"User-Agent": JH_UA, "Accept-Language": "fr-FR,fr;q=0.9"})
        except Exception as e:  # noqa: BLE001
            print("Blizzard FR (liste) illisible :", e)
            continue
        for m in re.finditer(r'href="((?:https://[a-z.]+blizzard\.com)?/fr-fr/(?:news|article)/\d+[^"#]*)"[^>]*>(.{0,300}?)</a>',
                             page, flags=re.S | re.I):
            url, txt = m.group(1), strip_html(m.group(2)).lower()
            if "forever" in (url + txt).lower():
                url = url if url.startswith("http") else "https://worldofwarcraft.blizzard.com" + url
                if url not in pages:
                    pages.append(url)
    return pages


def blizz_fr_section(d):
    """Texte officiel français de Blizzard pour le correctif du jour d (jour, mois), ou None."""
    date_re = re.compile(r"^(\d{1,2})(?:er)?\s+(" + "|".join(MONTHS_FR) + r")\s+\d{4}$", re.I)
    for url in blizz_fr_pages():
        try:
            txt = strip_html(get(url, headers={"User-Agent": JH_UA, "Accept-Language": "fr-FR,fr;q=0.9"}))
        except Exception as e:  # noqa: BLE001
            print("Blizzard FR illisible :", url, e)
            continue
        lines, keep = [], False
        for line in txt.split("\n"):
            m = date_re.match(line.strip())
            if m:
                keep = (int(m.group(1)), MONTHS_FR.index(m.group(2).lower()) + 1) == tuple(d)
                continue
            if keep:
                lines.append(line)
        if len(lines) > 2:
            return url, "\n".join(lines)
    return None


def format_blizz_fr(d, url, texte, blue_url=None):
    titre = f"Correctifs WoW Forever du {d[0]} {MONTHS_FR[d[1] - 1]}"
    sources = f"📰 Version officielle française : [Blizzard](<{url}>)"
    if blue_url:
        sources += f" · 🎙️ [message original de Kaivax](<{blue_url}>)"
    found = classes_in(texte)
    parts = split_msgs(f"# 🔵 {titre}\n{sources}\n───────────────\n" + pretty_body(texte)
                       + "\n───────────────\n-# 🇫🇷 Texte officiel Blizzard en français · l'explication de Kami Labs s'ajoutera en tête dès sa sortie")
    out = [{"content": p, "embeds": [], "roles": [], "silent": True} for p in parts]
    if found:
        out.append({"content": "📣 Correctifs du jour pour : " + " ".join(f"<@&{r}>" for _, r in found),
                    "embeds": [], "roles": [r for _, r in found], "ping": True})
    return out


# ---------------------------------------------------------------- Blizzard : actualités WoW Forever en français
BLIZZ_FEED = "https://news.blizzard.com/fr-fr/feed/world-of-warcraft"
BLIZZ_COLOR = 0x148EFF


def blizz_news():
    """Articles officiels Blizzard en français qui parlent de WoW Forever (hors pages de correctifs)."""
    page = get(BLIZZ_FEED, headers={"User-Agent": JH_UA, "Accept-Language": "fr-FR,fr;q=0.9"})
    out = []
    for m in re.finditer(r"/fr-fr/article/(\d+)/([a-z0-9-]+)", page):
        aid, slug = m.groups()
        if "forever" in slug and not slug.startswith("correctifs") and aid not in [a for a, _ in out]:
            out.append((aid, slug))
    return out


def blizz_article(aid, slug):
    url = f"https://news.blizzard.com/fr-fr/article/{aid}/{slug}"
    h = get(url, headers={"User-Agent": JH_UA, "Accept-Language": "fr-FR,fr;q=0.9"})

    def meta(name):
        m = re.search(r'<meta[^>]+(?:property|name)="' + re.escape(name) + r'"[^>]+content="([^"]*)"', h)
        return html.unescape(m.group(1)) if m else ""
    title = re.sub(r"\s+—\s+World of Warcraft\s+—\s+Actualités Blizzard$", "", meta("og:title")).strip()
    pub = re.search(r'"datePublished"\s*:\s*"([^"]+)"', h)
    return {"key": "BLIZZFR:" + aid, "url": url, "title": title or slug.replace("-", " "),
            "desc": meta("og:description"), "img": meta("og:image"),
            "pub": pub.group(1) if pub else datetime.now(timezone.utc).isoformat()}


def format_blizz_news(a):
    found = classes_in(a["title"] + " " + a["desc"])
    e = {"color": BLIZZ_COLOR, "author": {"name": "📰 Blizzard · actualité officielle en français"},
         "title": "🔵 " + a["title"], "url": a["url"],
         "description": cut(a["desc"], 700) + f"\n\n➡️ **[Lire l'article complet]({a['url']})**",
         "footer": {"text": "Blizzard · WoW Forever"}, "timestamp": a["pub"]}
    if a.get("img"):
        e["image"] = {"url": a["img"]}
    lead = "🔵 **Nouveau chez Blizzard** sur WoW Forever 👇"
    return {"content": (lead + "\n" + ping_line(found)).strip(), "embeds": [e],
            "roles": [r for _, r in found], "silent": not found}


# ---------------------------------------------------------------- JudgeHype (version française)
JH_BASE = "https://wowforever.judgehype.com"
JH_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
RUBRIQUE_ICON = {"classes": "⚔️", "donjons": "🏰", "raids": "🐉", "ennemis et pnjs": "👹", "objets": "🎒",
                 "héritage": "🏛️", "joueur contre joueur": "🩸", "métiers": "🔨", "races et réputations": "🧬",
                 "monte": "🐎", "quêtes": "📜", "monde": "🌍", "interface": "🖥️", "campements": "⛺",
                 "sorts": "✨", "pêche": "🎣", "support": "🛠️"}


def jh_get(url):
    return get(url, headers={"User-Agent": JH_UA, "Accept-Language": "fr-FR,fr;q=0.9"})


def jh_articles():
    """Liste (date, url) des articles « Correctifs du … » de JudgeHype Forever, du plus récent au plus ancien."""
    page = jh_get(JH_BASE + "/filtrer/tags/Correctifs")
    out = []
    for m in re.finditer(r'href="((?:https://wowforever\.judgehype\.com)?/news/correctifs-du-[^"#]+)"', page):
        url = m.group(1) if m.group(1).startswith("http") else JH_BASE + m.group(1)
        d = re.search(r"correctifs-du-(\d{1,2})(?:er)?-([a-zéû]+)-(\d{4})", url)
        sans = [m_.translate(str.maketrans("éû", "eu")) for m_ in MONTHS_FR]  # « decembre » dans les adresses
        mois = d.group(2).translate(str.maketrans("éû", "eu")) if d else ""
        if d and mois in sans and url not in [u for _, u in out]:
            out.append(((int(d.group(1)), sans.index(mois) + 1), url))
    return out


def jh_pour_date(d):
    try:
        return next((u for dt, u in jh_articles() if dt == tuple(d)), None)
    except Exception as e:  # noqa: BLE001
        print("JudgeHype illisible :", e)
        return None


class _Arbre(html.parser.HTMLParser):
    """Mini-arbre HTML (balise, enfants, texte) pour lire l'article sans dépendance."""
    VIDES = {"br", "img", "hr", "meta", "link", "input", "source"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.racine = {"tag": "root", "attrs": {}, "kids": []}
        self.pile = [self.racine]

    def handle_starttag(self, tag, attrs):
        n = {"tag": tag, "attrs": dict(attrs), "kids": []}
        self.pile[-1]["kids"].append(n)
        if tag not in self.VIDES:
            self.pile.append(n)

    def handle_endtag(self, tag):
        for i in range(len(self.pile) - 1, 0, -1):
            if self.pile[i]["tag"] == tag:
                del self.pile[i:]
                break

    def handle_data(self, data):
        self.pile[-1]["kids"].append(data)


def _texte(n, sauf_ul=False):
    if isinstance(n, str):
        return n
    if sauf_ul and n["tag"] in ("ul", "ol"):
        return ""
    return "".join(_texte(k, sauf_ul) for k in n["kids"])


def _cherche(n, test):
    if isinstance(n, str):
        return None
    if test(n):
        return n
    for k in n["kids"]:
        r = _cherche(k, test)
        if r:
            return r
    return None


def jh_article(url):
    """Renvoie (titre, liste de lignes déjà mises en forme pour Discord, rôles des classes citées)."""
    a = _Arbre()
    a.feed(jh_get(url))
    vue = _cherche(a.racine, lambda n: "fr-view" in n["attrs"].get("class", ""))
    if not vue:
        raise ValueError("contenu JudgeHype introuvable")
    names = {n.lower(): n for n in CLASS_ICON}
    lignes, roles = [], []
    rubrique = ""

    def li_rec(li, prof):
        sous = [k for k in li["kids"] if not isinstance(k, str) and k["tag"] in ("ul", "ol")]
        txt = re.sub(r"\s+", " ", _texte(li, sauf_ul=True)).strip()
        if sous:
            base = re.sub(r"[/ ].*$", "", txt.lower())
            if rubrique == "classes" and prof == 0 and base in names:
                c = names[base]
                lignes.append(f"\n## {CLASS_ICON[c]} <@&{ROLES[c][0]}>\n")
                if ROLES[c][0] not in roles:
                    roles.append(ROLES[c][0])
            else:
                titre_h = prof == 0 or (rubrique == "classes" and prof == 1)
                lignes.append(f"\n### {txt}\n" if titre_h else f"\n**{txt}**")
            for ul in sous:
                for k in ul["kids"]:
                    if not isinstance(k, str) and k["tag"] == "li":
                        li_rec(k, prof + 1)
        elif txt:
            lignes.append("▸ " + txt)

    for n in vue["kids"]:
        if isinstance(n, str):
            continue
        if n["tag"] in ("h3", "h4"):
            rubrique = re.sub(r"\s+", " ", _texte(n)).strip().lower()
            lignes.append(f"\n## {RUBRIQUE_ICON.get(rubrique, '📌')} {_texte(n).strip()}\n")
        elif n["tag"] in ("ul", "ol"):
            for k in n["kids"]:
                if not isinstance(k, str) and k["tag"] == "li":
                    li_rec(k, 0)
    return lignes, roles


def format_jh(date, url, blue_url=None):
    sections = patch_tree(jh_get(url))
    if not sections:
        raise ValueError("contenu JudgeHype introuvable")
    titre = f"Correctifs WoW Forever du {date[0]} {MONTHS_FR[date[1] - 1]}"
    sources = f"-# 📰 Version française : [JudgeHype](<{url}>)"
    if blue_url:
        sources += f" · 🎙️ [message original Blizzard](<{blue_url}>)"
    pied = "-# 🇫🇷 Texte officiel en français · l'explication de Kami Labs s'ajoutera en tête dès sa sortie"
    return rendu_patch(titre, sources, sections, pied)


# ---------------------------------------------------------------- Mise en page des notes de correctifs (tout le jeu)
CLASSES_EN = {"warrior": "Guerrier", "paladin": "Paladin", "hunter": "Chasseur", "rogue": "Voleur",
              "priest": "Prêtre", "shaman": "Chaman", "mage": "Mage", "warlock": "Démoniste", "druid": "Druide",
              "guerrier": "Guerrier", "chasseur": "Chasseur", "voleur": "Voleur", "prêtre": "Prêtre",
              "pretre": "Prêtre", "chaman": "Chaman", "démoniste": "Démoniste", "demoniste": "Démoniste",
              "druide": "Druide"}
SPECS_EN = {"arms": "Armes", "fury": "Fureur", "protection": "Protection", "holy": "Sacré",
            "retribution": "Vindicte", "beast mastery": "Maîtrise des bêtes", "marksmanship": "Précision",
            "survival": "Survie", "assassination": "Assassinat", "combat": "Combat", "subtlety": "Finesse",
            "discipline": "Discipline", "shadow": "Ombre", "elemental": "Élémentaire",
            "enhancement": "Amélioration", "restoration": "Restauration", "arcane": "Arcanes", "fire": "Feu",
            "frost": "Givre", "affliction": "Affliction", "demonology": "Démonologie",
            "destruction": "Destruction", "balance": "Équilibre", "feral": "Combat farouche",
            "feral combat": "Combat farouche", "guardian": "Gardien", "tank": "Tank", "healer": "Soigneur"}
SPECS_EN.update({"tailoring": "Couture", "leatherworking": "Travail du cuir", "blacksmithing": "Forge",
                 "engineering": "Ingénierie", "alchemy": "Alchimie", "enchanting": "Enchantement",
                 "cooking": "Cuisine", "first aid": "Secourisme", "fishing": "Pêche", "mining": "Minage",
                 "herbalism": "Herboristerie", "skinning": "Dépeçage", "jewelcrafting": "Joaillerie"})
RUBRIQUES = {  # nom (EN ou FR, en minuscules) -> (nom français, icône)
    "classes": ("Classes", "⚔️"), "general": ("Général", "📌"), "général": ("Général", "📌"),
    "changements généraux": ("Général", "📌"),
    "dungeons": ("Donjons", "🏰"), "donjons": ("Donjons", "🏰"), "raids": ("Raids", "🐉"),
    "dungeons and raids": ("Donjons et raids", "🏰"), "donjons et raids": ("Donjons et raids", "🏰"),
    "enemies and npcs": ("Ennemis et PNJ", "👹"), "creatures and npcs": ("Ennemis et PNJ", "👹"),
    "ennemis et pnjs": ("Ennemis et PNJ", "👹"), "ennemis et pnj": ("Ennemis et PNJ", "👹"),
    "créatures et pnj": ("Ennemis et PNJ", "👹"),
    "items": ("Objets", "🎒"), "objets": ("Objets", "🎒"),
    "player versus player": ("JcJ", "🩸"), "pvp": ("JcJ", "🩸"), "joueur contre joueur": ("JcJ", "🩸"),
    "jcj": ("JcJ", "🩸"),
    "professions": ("Métiers", "🔨"), "métiers": ("Métiers", "🔨"),
    "races": ("Races", "🧬"), "races et réputations": ("Races et réputations", "🧬"),
    "racial abilities": ("Techniques raciales", "🧬"), "techniques raciales": ("Techniques raciales", "🧬"),
    "quests": ("Quêtes", "📜"), "quêtes": ("Quêtes", "📜"),
    "user interface": ("Interface", "🖥️"), "interface": ("Interface", "🖥️"),
    "world": ("Monde", "🌍"), "monde": ("Monde", "🌍"), "spells": ("Sorts", "✨"), "sorts": ("Sorts", "✨"),
    "achievements": ("Hauts faits", "🏆"), "reputation": ("Réputation", "🤝"), "mounts": ("Montures", "🐎"),
    "monte": ("Montures", "🐎"), "héritage": ("Héritage", "🏛️"), "legacy": ("Héritage", "🏛️"),
    "campements": ("Campements", "⛺"), "pêche": ("Pêche", "🎣"), "fishing": ("Pêche", "🎣"),
    "bug fixes": ("Corrections", "🐞"), "support": ("Support", "🛠️"),
}
NOTE_RE = re.compile(r"^(developers?[’'`]? ?notes?|notes? des d[ée]veloppeurs|commentaires? de l[’']équipe de développement)\s*:?\s*", re.I)


def _rub(name):
    k = re.sub(r"\s+", " ", name).strip().strip(":").lower()
    return RUBRIQUES.get(k)


def _classe(name):
    k = re.sub(r"[/ ].*$", "", name.strip().strip(":").lower())
    return CLASSES_EN.get(k)


def _txt(n):
    return re.sub(r"\s+", " ", _texte(n, sauf_ul=True)).strip()


def patch_tree(html_text):
    """HTML (Blizzard « cooked » ou JudgeHype) -> [{"titre", "items": [noeud]}] ;
    noeud = {"t": texte, "kids": [noeud], "note": bool}."""
    a = _Arbre()
    a.feed(html_text)
    racine = _cherche(a.racine, lambda n: "fr-view" in n["attrs"].get("class", "")) or a.racine
    sections = []

    def noeud(li):
        sous = [k for k in li["kids"] if not isinstance(k, str) and k["tag"] in ("ul", "ol")]
        kids = [noeud(x) for u in sous for x in u["kids"] if not isinstance(x, str) and x["tag"] == "li"]
        t = _txt(li)
        em = [k for k in li["kids"] if not isinstance(k, str)]
        note = bool(NOTE_RE.match(t)) or (len(em) == 1 and em[0]["tag"] == "em" and not kids)
        return {"t": NOTE_RE.sub("", t) if note else t, "kids": kids, "note": note}

    def parcours(n):
        for k in n["kids"]:
            if isinstance(k, str):
                continue
            tag = k["tag"]
            t = _txt(k)
            if tag in ("h1", "h2", "h3", "h4", "h5") or (
                    tag == "p" and t and len(t) < 60 and _texte(k).strip() == "".join(
                        _texte(x) for x in k["kids"] if not isinstance(x, str) and x["tag"] in ("strong", "b")).strip()):
                if hotfix_date(t) and len(t) < 30:
                    continue
                sections.append({"titre": t, "items": []})
            elif tag in ("ul", "ol"):
                if not sections:
                    sections.append({"titre": "Général", "items": []})
                sections[-1]["items"] += [noeud(x) for x in k["kids"] if not isinstance(x, str) and x["tag"] == "li"]
            elif tag == "p" and t:
                if not sections:
                    continue  # paragraphe d'introduction (JudgeHype) : on l'ignore
                note = bool(NOTE_RE.match(t))
                sections[-1]["items"].append({"t": NOTE_RE.sub("", t) if note else t, "kids": [], "note": note})
            elif tag in ("div", "section", "article", "blockquote"):
                parcours(k)
    parcours(racine)
    return [s for s in sections if s["items"]]


def traduire_arbre(sections):
    """Traduit tous les textes d'un arbre anglais (titres connus via glossaire). Renvoie ok."""
    textes = []

    def collecte(n, prof, rub):
        known = (rub == "Classes" and prof == 0 and _classe(n["t"])) or \
                (n["kids"] and SPECS_EN.get(n["t"].strip(":").lower()))
        if not known:
            textes.append(n)
        for k in n["kids"]:
            collecte(k, prof + 1, rub)
    for s in sections:
        r = _rub(s["titre"])
        if not r:
            textes.append(s)
        for n in s["items"]:
            collecte(n, 0, r[0] if r else "")
    src = [(x.get("t") if "t" in x else x["titre"]).replace("\n", " ") for x in textes]
    fr, ok = translate("\n".join(src))
    lignes = [l.strip() for l in fr.split("\n") if l.strip()]
    if not ok:
        return False
    if len(lignes) != len(src):  # alignement perdu : traduction ligne par ligne
        lignes = []
        for s_ in src:
            f, ok1 = translate(s_)
            if not ok1:
                return False
            lignes.append(f.strip())
    for x, f in zip(textes, lignes):
        x["t" if "t" in x else "titre"] = f
    return True


def court_tete(tete, n=1900):
    return tete if len(tete) <= n else tete[:n - 1] + "…"


def rendu_patch(titre, sources, sections, pied):
    """Mise en page Discord propre : sommaire de toutes les rubriques, puis chaque rubrique."""
    blocs, classes_vues, rubs = [], [], []
    for s in sections:
        nom, ico = _rub(s["titre"]) or (s["titre"].strip(":"), "🎣" if re.search(r"(?i)p[êe]che|fishing", s["titre"]) else "📌")
        n_items = sum(1 + len(n["kids"]) for n in s["items"] if not n["note"])
        rubs.append(f"{ico} {nom}")
        lignes = [f"## {ico} {nom}"]
        for n in s["items"]:
            c = _classe(n["t"]) if (nom == "Classes" and n["kids"]) else None
            if n["note"]:
                lignes.append(f"> 💬 *{n['t']}*")
            elif c:
                if ROLES[c][0] not in classes_vues:
                    classes_vues.append(ROLES[c][0])
                lignes.append(f"\n### {CLASS_ICON[c]} {c} <@&{ROLES[c][0]}>")
                for k in n["kids"]:
                    lignes += _rendu_noeud(k, 0, specs=True)
            else:
                lignes += _rendu_noeud(n, 0)
        blocs.append("\n".join(lignes))
        del n_items
    tete = (f"# 🔵 {titre}\n{sources}\n"
            f"> 📋 **Au programme :** {' · '.join(rubs)}\n───────────────")
    corps = "\n\n".join(blocs)
    # titre + sommaire seuls dans le 1er message : la carte Kami Labs s'y pose, donc AVANT le détail Blizzard
    parts = [court_tete(tete)] + split_msgs(corps + "\n───────────────\n" + pied)
    out = [{"content": p, "embeds": [], "roles": [], "silent": True} for p in parts]
    autres = [r for r in rubs if not r.endswith("Classes")]
    morceaux = []
    if classes_vues:
        morceaux.append("classes : " + " ".join(f"<@&{r}>" for r in classes_vues))
    if autres:
        morceaux.append(("et aussi : " if classes_vues else "au programme : ") + ", ".join(autres))
    out.append({"content": f"📣 **{titre}** — " + " · ".join(morceaux), "embeds": [],
                "roles": classes_vues, "silent": not classes_vues, "ping": True,
                "dispatch": construire_dispatch(titre, sources, sections)})
    return out


def _rendu_noeud(n, prof, specs=False):
    if n["note"]:
        return [f"> 💬 *{n['t']}*"]
    if n["kids"]:
        nom = n["t"].strip(":")
        if specs:
            nom = SPECS_EN.get(nom.lower(), nom)
        nom = SPECS_EN.get(nom.lower(), nom)
        out = [f"**{nom}**"]
        for k in n["kids"]:
            out += _rendu_noeud(k, prof + 1)
        return out
    return [("▸ " if prof == 0 else "  ◦ ") + n["t"]]


# ---------------------------------------------------------------- Répartition dans les salles de classe et les ateliers
# Chaque correctif publié dans #gazette (inchangé) est aussi découpé : la partie de chaque classe va dans sa salle,
# la partie de chaque métier dans son atelier. Messages silencieux (la notification vient déjà de #gazette).
# Depuis le 14/12 ce sont des posts de 2 forums Discord : un webhook par forum (secrets GitHub WH_CLASSES et
# WH_ATELIERS, jamais dans le code : dépôt public) + l'identifiant du post (FILS, pas secret).
SERVEUR, SALON_GAZETTE = "1571864662402801854", "1577015374275284992"
SALLES = {  # clé -> (titre, icône, secret)
    "Guerrier": ("Guerrier", "⚔️", "WH_CLASSES"), "Paladin": ("Paladin", "🔨", "WH_CLASSES"),
    "Chasseur": ("Chasseur", "🏹", "WH_CLASSES"), "Voleur": ("Voleur", "🗡️", "WH_CLASSES"),
    "Prêtre": ("Prêtre", "✨", "WH_CLASSES"), "Chaman": ("Chaman", "⚡", "WH_CLASSES"),
    "Mage": ("Mage", "❄️", "WH_CLASSES"), "Démoniste": ("Démoniste", "🔮", "WH_CLASSES"),
    "Druide": ("Druide", "🐻", "WH_CLASSES"),
    "alchimie": ("Alchimie", "⚗️", "WH_ATELIERS"), "forge": ("Forge", "⚒️", "WH_ATELIERS"),
    "enchantement": ("Enchantement", "✨", "WH_ATELIERS"), "ingenierie": ("Ingénierie", "⚙️", "WH_ATELIERS"),
    "herboristerie": ("Herboristerie", "🌿", "WH_ATELIERS"), "cuir": ("Travail du cuir", "🧶", "WH_ATELIERS"),
    "minage": ("Minage", "⛏️", "WH_ATELIERS"), "depecage": ("Dépeçage", "🔪", "WH_ATELIERS"),
    "couture": ("Couture", "🧵", "WH_ATELIERS"), "cuisine": ("Cuisine", "🍽️", "WH_ATELIERS"),
    "peche": ("Pêche", "🎣", "WH_ATELIERS"), "secourisme": ("Secourisme", "⛑️", "WH_ATELIERS"),
}
ROLES_METIERS = {  # rôles Discord gérés par Jeeves (cuisine, pêche et secourisme n'en ont pas)
    "alchimie": "1577738915316498432", "forge": "1577738916239376485", "enchantement": "1577738916700889162",
    "ingenierie": "1577738917589819502", "herboristerie": "1577738918084747506", "cuir": "1577738919229792326",
    "minage": "1577738919913455848", "depecage": "1577738920903450674", "couture": "1577738921692106802",
}
DEJA_PREVENUS = set()  # une seule notification par salon et par édition, même avec plusieurs correctifs
FILS = {  # clé -> identifiant du post dans le forum
    "Guerrier": "1582030466972655747", "Paladin": "1582031691873255424", "Chasseur": "1582032755049500854",
    "Voleur": "1582033610301505647", "Prêtre": "1582035575559430144", "Chaman": "1582036601536647299",
    "Mage": "1582038302788296855", "Démoniste": "1582040336228946123", "Druide": "1582041557626916966",
    "alchimie": "1582045829076623431", "forge": "1582046779518488777", "enchantement": "1582047855424831558",
    "ingenierie": "1582048090850857204", "herboristerie": "1582048313941688341", "cuir": "1582048489322315907",
    "minage": "1582048871876395112", "depecage": "1582051121151868948", "couture": "1582052779671687199",
    "cuisine": "1582056638624436316", "secourisme": "1582057191299489933", "peche": "1582059040450809896",
}
METIERS_RE = {
    "alchimie": r"alchimi|alchemy|transmut", "forge": r"\bforgerons?\b|\bforge\b|blacksmith",
    "enchantement": r"\benchant(?:ement|eur|euse|ing|er)s?\b", "ingenierie": r"ing[ée]nieu?r|engineer",
    "herboristerie": r"herboris|herbalis", "cuir": r"travail(?:leur|leuse)? du cuir|leatherwork",
    "minage": r"\bminage\b|\bmineurs?\b|\bmining\b", "depecage": r"d[ée]pe[çc]|skinning|skinner",
    "couture": r"\bcouture\b|couturi[eè]re?s?|tailor", "cuisine": r"cuisine|cooking", "peche": r"p[êe]che|fishing",
    "secourisme": r"secourisme|first aid",
}
ATELIERS = [k for k in SALLES if k not in ROLES]


HOOKS = {k: os.environ.get(v[2], "").strip() for k, v in SALLES.items()}


def verifier_webhooks():
    """Mode essai : lit chaque webhook (sans rien publier) et contrôle qu'il pointe vers le bon salon."""
    ok = True
    for nom, url, salon in (("DISCORD_WEBHOOK (#gazette)", WEBHOOK, SALON_GAZETTE),
                            ("WH_CLASSES (salles-de-classe)", HOOKS["Mage"], "1582029025218527353"),
                            ("WH_ATELIERS (ateliers)", HOOKS["forge"], "1582042956917903430")):
        try:
            w = get(url, as_json=True) if url else None
            bon = bool(w) and w.get("channel_id") == salon
            print(("✅" if bon else "❌"), nom, "→", (w.get("name") if bon else "mauvais salon" if w else "absent"))
        except Exception as e:  # noqa: BLE001
            bon = False
            print("❌", nom, "→ illisible :", type(e).__name__, getattr(e, "code", ""))
        ok = ok and bon
    print("✅ Les 21 posts sont renseignés" if all(k in FILS for k in SALLES) else "❌ Il manque des posts")
    return ok


def dispatch_pret():
    """Vrai seulement si TOUS les salons ont leur webhook (sinon on met de côté, rien n'est perdu)."""
    return all(HOOKS.values()) and all(k in FILS for k in SALLES)


def _plat(n):
    return " ".join([n["t"]] + [_plat(k) for k in n["kids"]])


def metiers_dans(texte):
    t = texte.lower()
    return [k for k, rx in METIERS_RE.items() if re.search(rx, t)]


def construire_dispatch(titre, sources, sections):
    """{clé de salon: {"main": [lignes], "aussi": [(rubrique, [lignes])]}}"""
    par = {}

    def p(k):
        return par.setdefault(k, {"main": [], "aussi": []})

    def aussi(k, rub, lignes):
        a = p(k)["aussi"]
        if a and a[-1][0] == rub:
            a[-1][1].extend(lignes)
        else:
            a.append((rub, list(lignes)))
    for s in sections:
        nom, ico = _rub(s["titre"]) or (s["titre"].strip(":"), "🎣" if re.search(r"(?i)p[êe]che|fishing", s["titre"]) else "📌")
        rub = f"{ico} {nom}"
        for n in s["items"]:
            if n["note"]:
                continue
            txt = _plat(n)
            lignes = _rendu_noeud(n, 0)
            c = _classe(n["t"]) if (nom == "Classes" and n["kids"]) else None
            if c:
                for k in n["kids"]:
                    p(c)["main"].extend(_rendu_noeud(k, 0, specs=True))
                continue
            if nom == "Classes":
                for c2, _ in classes_in(txt):
                    p(c2)["main"].extend(lignes)
                continue
            mets = metiers_dans(txt)
            if nom in ("Métiers", "Pêche"):
                if not mets:
                    mets = ["peche"] if nom == "Pêche" else ATELIERS
                    if nom != "Pêche":
                        lignes = [l.replace("▸ ", "▸ *(tous métiers)* ", 1) for l in lignes]
                for m in mets:
                    p(m)["main"].extend(lignes)
                continue
            for c2, _ in classes_in(txt):
                aussi(c2, rub, lignes)
            for m in mets:
                aussi(m, rub, lignes)
    return {"titre": titre, "sources": sources, "par": par}


def rendu_salle(cle, d, lien):
    nom, ico, _ = SALLES[cle]
    tete = f"# {ico} {nom} — {d['titre'].replace('Correctifs WoW Forever', 'Correctifs')}\n"
    tete += d["sources"].replace("-# ", "-# ", 1) + f" · 📖 [correctif complet dans #gazette](<{lien}>)\n───────────────"
    corps = list(d["par"][cle]["main"])
    if d["par"][cle]["aussi"]:
        corps.append("\n### 📌 Ailleurs dans le correctif")
        for rub, lignes in d["par"][cle]["aussi"]:
            corps.append(f"**{rub}**")
            corps.extend(lignes)
    return split_msgs(tete + "\n" + "\n".join(corps))


ENVOIS = {}  # clé de salon -> identifiants des messages du correctif en cours


def modifier_salle(cle, mid, contenu):
    if DRY or not HOOKS.get(cle):
        return
    _post(f"{HOOKS[cle]}/messages/{mid}?thread_id={FILS[cle]}",
          {"content": contenu, "allowed_mentions": {"parse": []}}, "PATCH")


def envoyer_salle(cle, contenu, prevenir=False):
    """prevenir=True : le post sonne et le rôle de la classe / du métier est mentionné."""
    url = HOOKS.get(cle)
    role = None
    if prevenir:
        role = ROLES[cle][0] if cle in ROLES else ROLES_METIERS.get(cle)
        if role:
            contenu += f"\n📣 <@&{role}>"
    if DRY or not url:
        print(f"[ESSAI] salon {cle} :\n{contenu}")
        return
    payload = {"content": contenu, "allowed_mentions": {"parse": [], "roles": [role] if role else []},
               "flags": 0 if prevenir and not nuit() else 4096, "username": "Gazette des Veilleurs"}
    for essai in range(3):
        try:
            ENVOIS.setdefault(cle, []).append(
                _post(f"{url}?wait=true&thread_id={FILS[cle]}", payload, "POST")["id"])
            return
        except Exception as e:  # noqa: BLE001
            print(f"salon {cle} : envoi raté ({e}), nouvel essai")
            time.sleep(3 * (essai + 1))


def repartir(msgs, gazette_id=None, prevenir=False):
    """Envoie chaque partie du correctif dans sa salle / son atelier. Renvoie le nombre de salons servis."""
    ping = next((m for m in msgs if m.get("dispatch")), None)
    if not ping:
        return 0
    d = ping["dispatch"]
    lien = f"https://discord.com/channels/{SERVEUR}/{SALON_GAZETTE}" + (f"/{gazette_id}" if gazette_id else "")
    n = 0
    for cle in SALLES:
        if cle not in d["par"] or not (d["par"][cle]["main"] or d["par"][cle]["aussi"]):
            continue
        parts = rendu_salle(cle, d, lien)
        for i, part in enumerate(parts):
            sonne = prevenir and i == len(parts) - 1 and cle not in DEJA_PREVENUS
            if sonne:
                DEJA_PREVENUS.add(cle)
            envoyer_salle(cle, part, sonne)
            time.sleep(1)
        n += 1
    return n


def recent(key):
    """Vrai si le correctif a moins de 3 jours : un vieux correctif rattrapé ne fait sonner personne."""
    j, m = (int(x) for x in key.split("-"))
    auj = datetime.now(PARIS).date()
    an = auj.year - (1 if m > auj.month + 1 else 0)
    return (auj - auj.replace(year=an, month=m, day=j)).days <= 3


FIN = "-# ⬆️ Fin du correctif"


def ameliorer(key, msgs, state):
    """La version française soignée est sortie : elle prend la place de la traduction automatique (silencieux)."""
    auto = state["auto"].pop(key)
    lien = f"https://discord.com/channels/{SERVEUR}/{SALON_GAZETTE}/{auto['gz'][0]}"
    d = next(m["dispatch"] for m in msgs if m.get("dispatch"))
    lots = [(discord_edit, lambda c: discord_send({"content": c, "silent": True}), auto["gz"],
             [m["content"] for m in msgs if not m.get("ping")], lambda c: {"content": c})]
    for cle in SALLES:
        p = d["par"].get(cle)
        textes = rendu_salle(cle, d, lien) if p and (p["main"] or p["aussi"]) else []
        ids = auto["salles"].get(cle, [])
        if dispatch_pret() and (textes or ids):
            lots.append((lambda i, c, k=cle: modifier_salle(k, i, c), lambda c, k=cle: envoyer_salle(k, c),
                         ids, textes, lambda c: c))
    for modifier, ajouter, ids, textes, forme in lots:
        for i in range(max(len(ids), len(textes))):
            try:
                if i < len(ids):
                    modifier(ids[i], forme(textes[i] if i < len(textes) else FIN))
                else:
                    ajouter(textes[i])
            except Exception as e:  # noqa: BLE001
                print("Amélioration impossible :", key, e)
            time.sleep(1)
    print("Traduction remplacée par la version française soignée :", key)


def publier_patch(msgs, key, state, auto=False):
    """Publie le correctif dans #gazette (comme avant), puis le répartit dans les salons."""
    premier, gz = None, []
    ENVOIS.clear()
    for msg in msgs:
        envoi = {k: v for k, v in msg.items() if k != "dispatch"}
        if msg.get("dispatch") and dispatch_pret():  # les posts de classe / métier préviennent déjà : pas de double notification
            envoi.update(roles=[], silent=True)
        mid = discord_send(envoi)
        premier = premier or mid
        if not msg.get("ping"):
            gz.append(mid)
        time.sleep(1)
    if gz:  # pour y poser la carte illustrée de Kami Labs quand l'article sort
        state["patch_gz"] = dict(list({**state.get("patch_gz", {}), key: gz[0]}.items())[-15:])
    if not any(m.get("dispatch") for m in msgs):
        return
    if dispatch_pret():
        n = repartir(msgs, premier if premier and not str(premier).startswith("dry-") else None, prevenir=recent(key))
        state.setdefault("dispatched", []).append(key)
        print(f"Réparti dans {n} salons :", key)
        if auto:
            state.setdefault("auto", {})[key] = {"gz": gz, "salles": {k: list(v) for k, v in ENVOIS.items()}}
    else:  # webhooks pas encore tous en place : on le fera dès qu'ils le seront
        state.setdefault("dispatch_from", []).append({"date": [int(x) for x in key.split("-")], "gz": premier})
        print("Répartition mise de côté (webhooks incomplets) :", key)


def kaivax_pour_date(d):
    for b in sorted(blue_posts(), key=lambda x: x["created"], reverse=True):
        if "hotfix" not in b["title"].lower():
            continue
        try:
            if tuple(post_date(b)) == tuple(d):
                return dict(b, date=list(d))
        except Exception:  # noqa: BLE001
            continue
    return None


def rattrapage(state):
    """Répartit après coup les correctifs listés dans state["dispatch_from"] ({date, gz})."""
    jobs = state.get("dispatch_from", [])
    if not jobs or not dispatch_pret():
        return False
    changed = False
    for job in list(jobs):
        d = tuple(job["date"])
        key = f"{d[0]}-{d[1]}"
        if key in state.get("dispatched", []):
            jobs.remove(job)
            changed = True
            continue
        jh = jh_pour_date(d)
        msgs = None
        if jh:
            try:
                msgs = format_jh(d, jh)
            except Exception as e:  # noqa: BLE001
                print("Rattrapage JudgeHype illisible :", key, e)
        if not msgs:
            it = kaivax_pour_date(d)
            if it:
                msgs, ok = format_patch_blizzard(it)
                if not ok:
                    msgs = None
        if not msgs:
            print("Rattrapage reporté :", key)
            continue
        n = repartir(msgs, job.get("gz"))
        state.setdefault("dispatched", []).append(key)
        jobs.remove(job)
        changed = True
        print(f"Rattrapage : {key} réparti dans {n} salons")
    return changed


def blue_cooked(it):
    j = get(f"{it['base']}/posts/by_number/{it['topic']}/{it['n']}.json", as_json=True)
    return j.get("cooked", "")


def format_patch_blizzard(it):
    """Correctif Kaivax traduit, mis en page sur tout le jeu. Renvoie (messages, ok)."""
    d = tuple(it["date"]) if it.get("date") else hotfix_date(it["title"])
    sections = patch_tree(blue_cooked(it))
    if not sections:
        return [], False
    if not traduire_arbre(sections):
        return [], False
    vf = wowgg_fr(d) if d else None
    titre = f"Correctifs WoW Forever du {d[0]} {MONTHS_FR[d[1] - 1]}" if d else "Correctifs WoW Forever"
    sources = f"-# 🎙️ Kaivax · [message original Blizzard](<{it['url']}>)" + (
        f" · 🇫🇷 [version française wow.gg](<{vf}>)" if vf else "")
    pied = "-# 🌐 Traduction automatique du texte officiel · l'explication de Kami Labs s'ajoutera en tête dès sa sortie"
    return rendu_patch(titre, sources, sections, pied), True


# ---------------------------------------------------------------- ForeverChanges
# Changements lus dans les données du jeu : ce que Blizzard n'annonce pas, et relais si Blizzard est illisible.
FC_FEED = "https://foreverchanges.pro/fr/patch-notes/feed.xml"
FC_COLOR = 0x9B59B6
FC_OFFICIEL = re.compile(r"Blizzard (?:a|avait) (?:publié|annoncé)|(?:annoncée?s?|publiée?s?) par Blizzard|notes? de Blizzard", re.I)
FC_SANS_NOTE = re.compile(r"n[’'](?:a|avait) publié aucune note", re.I)


def fc_items():
    root = ET.fromstring(get(FC_FEED, headers={"User-Agent": JH_UA}).encode("utf-8"))
    out = []
    for i in root.iter("item"):
        guid = (i.findtext("guid") or "").strip()
        desc = strip_html(i.findtext("description") or "")
        if not guid or not desc:
            continue
        m = re.search(r"hotfix-\d{4}-(\d\d)-(\d\d)", guid)
        out.append({"key": "FC:" + guid.replace("foreverchanges-", ""), "title": (i.findtext("title") or "").strip(),
                    "link": (i.findtext("link") or "").strip(), "desc": desc, "pub": email.utils.parsedate_to_datetime(i.findtext("pubDate")).astimezone(timezone.utc),
                    "jour": (int(m.group(2)), int(m.group(1))) if m else None, "ptr": "ptr-" in guid,
                    "sans_note": bool(FC_SANS_NOTE.search(desc)),
                    "officiel": bool(FC_OFFICIEL.search(desc)) and not FC_SANS_NOTE.search(desc)})
    return out


def fc_couvert(k, state):
    """Le changement officiel décrit par ForeverChanges est-il déjà passé (ou en attente) dans #gazette ?"""
    if k["jour"]:
        d = datetime(k["pub"].year, k["jour"][1], k["jour"][0])
        for ecart in (0, -1):
            j = d + timedelta(days=ecart)
            cle = f"{j.day}-{j.month}"
            if cle in state.get("posted_dates", []) or cle in state.get("pending", {}):
                return True
    for v in state["messages"].values():
        if v.get("kind") == "blue":
            c = datetime.fromisoformat(v["created"].replace("Z", "+00:00"))
            if timedelta(hours=-12) <= k["pub"] - c <= timedelta(hours=60):
                return True
    return False


def fc_etiquette(k):
    if k["officiel"]:
        return "🛟 Annonce Blizzard relayée par ForeverChanges"
    return ("🧪 Royaume de test · " if k["ptr"] else "") + (
        "🕵️ Changement non annoncé par Blizzard" if k["sans_note"] else "🕵️ Changement repéré dans les données du jeu")


def format_fc(ks):
    """Jusqu'à 5 cartes par message (Discord limite le total de texte)."""
    out = []
    for n in range(0, len(ks), 5):
        out.append({"content": "🕵️ **Repéré par ForeverChanges** sur WoW Forever 👇" if not n else "",
                    "embeds": [{"color": FC_COLOR, "author": {"name": fc_etiquette(k)}, "title": k["title"][:250],
                                "url": k["link"], "description": court(k["desc"], 950),
                                "footer": {"text": "ForeverChanges · source non officielle"},
                                "timestamp": k["pub"].isoformat()} for k in ks[n:n + 5]],
                    "roles": [], "silent": True})
    return out


def publier_fc(state, seen, now):
    """Renvoie True si la mémoire a changé."""
    items = sorted(fc_items(), key=lambda k: k["pub"])
    if not items:
        return False
    init = not state.get("fc_init")
    attente = state.setdefault("fc_attente", {})
    a_publier, changed = [], False
    for k in items:
        if k["key"] in seen:
            continue
        if now - k["pub"] > timedelta(days=4):  # trop vieux : mémorisé, pas publié
            seen.add(k["key"])
            changed = True
            continue
        if k["officiel"]:
            if fc_couvert(k, state):
                seen.add(k["key"])
                attente.pop(k["key"], None)
                changed = True
                continue
            # Blizzard passe d'abord : on n'utilise le relais que s'il est illisible, ou muet depuis 3 h
            if k["key"] not in attente:
                attente[k["key"]] = now.isoformat()
                changed = True
            if len(LECTURE["echec"]) < len(FORUMS) and now - datetime.fromisoformat(attente[k["key"]]) < timedelta(hours=3):
                continue
        a_publier.append(k)
    for n in range(0, len(a_publier), 5):
        lot = a_publier[n:n + 5]
        mid = discord_send(format_fc(lot)[0])
        for i, k in enumerate(lot):
            seen.add(k["key"])
            attente.pop(k["key"], None)
            state["messages"][f"{mid}-fc{i}"] = {"kind": "fc", "url": k["link"], "title": k["title"],
                                                 "created": k["pub"].isoformat(), "roles": [], "kami": []}
        state["fc_init"] = True
        sauver(state, seen)
        changed = True
        print("Publié (ForeverChanges) :", ", ".join(k["title"] for k in lot))
        time.sleep(1)
    if init:
        state["fc_init"] = True
        changed = True
    return changed


# ---------------------------------------------------------------- « tout est calme »
def message_calme(state, now):
    """Rien chez Blizzard depuis 3 jours : un mot pour dire que le robot veille (rappel tous les 7 jours au plus).
    Jamais si Blizzard était illisible pendant ce passage : silence ne veut pas dire panne."""
    if LECTURE["echec"] or LECTURE.get("actu_ko") or nuit():
        return False
    dates = list(state.get("blue_times", [])) + [v["created"] for v in state["messages"].values()
                                                 if v.get("kind") in ("blue", "blizzfr")]
    if not dates:
        return False
    dernier = max(datetime.fromisoformat(d.replace("Z", "+00:00")) for d in dates)
    if now - dernier < timedelta(days=3):
        return False
    calme = state.get("calme", {})
    if calme.get("dernier") == dernier.isoformat() and now - datetime.fromisoformat(calme["envoye"]) < timedelta(days=7):
        return False
    j = dernier.astimezone(PARIS)
    discord_send({"content": f"😴 **Rien de neuf chez Blizzard** sur WoW Forever depuis le {'1er' if j.day == 1 else j.day} "
                             f"{MONTHS_FR[j.month - 1]}. Le robot veille : dès que ça bouge, c'est ici.",
                  "roles": [], "silent": True})
    state["calme"] = {"dernier": dernier.isoformat(), "envoye": now.isoformat()}
    print("Publié : message de calme")
    return True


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
    return {"content": content, "embeds": [kami_embed(k)], "roles": [rid for _, rid in found], "silent": not found}


def format_kami_groupe(kamis):
    """Plus de 3 articles le même jour : une liste de liens au lieu d'une carte géante par article."""
    roles = {}
    lignes = ["# 🟠 Kami Labs : les articles du jour"]
    for k in kamis:
        for n, rid in classes_in(k["title"]):
            roles[n] = rid
        lignes.append(f"▸ **[{k['title']}](<{k['link']}>)**\n-# {court(k['desc'], 160)}")
    if roles:
        lignes.append(ping_line(list(roles.items())))
    textes = split_msgs("\n".join(lignes))
    return [{"content": t, "embeds": [], "roles": [x for x in roles.values() if x in t],
             "silent": not any(x in t for x in roles.values())} for t in textes]


def repartir_article(titre, lien, source):
    """Article dont le TITRE cite une classe ou un métier : lien déposé aussi dans le post concerné (silencieux)."""
    if not dispatch_pret():
        return
    for cle in [n for n, _ in classes_in(titre)] + metiers_dans(titre):
        envoyer_salle(cle, f"{source}\n**[{titre}]({lien})**")
        time.sleep(1)


def kami_patch(k):
    """« Patch WoW Forever du 18 décembre : … » -> "18-12" ; None pour les autres articles."""
    if not re.match(r"patch wow forever du \d", k["title"].lower()):
        return None
    d = hotfix_date(k["title"])
    return f"{d[0]}-{d[1]}" if d else None


def poser_kami(k, state):
    """Le correctif est déjà dans #gazette : la carte illustrée de Kami Labs s'ajoute dessus, sans second message."""
    key = kami_patch(k)
    mid = state.get("patch_gz", {}).get(key) if key else None
    if not mid:
        return None
    e = kami_embed(k)
    e["author"] = {"name": "📖 À lire en premier : l'explication de Kami Labs"}
    discord_edit(mid, {"embeds": [e]})
    return mid


def is_hotfix_like(title):
    return bool(re.search(r"correctif|hotfix|patch|maintenance|notes de|changement", title.lower()))


# ---------------------------------------------------------------- principal
def sauver(state, seen):
    """Mémoire écrite après chaque publication : une erreur plus loin ne fait jamais republier."""
    if DRY:
        return
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(dict(state, seen=sorted(seen)[-500:]), f, ensure_ascii=False, indent=1)


def main():
    state = {"seen": [], "messages": {}, "kami_times": [], "blue_times": [], "initialized": False}
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            state.update(json.load(f))
    EDITION["active"] = os.environ.get("EDITION") == "1"  # publication au fil de l'eau : pas de message d'ouverture
    PAUSE["fin"] = state.get("pause_traduction", "")
    avant_msgs, avant_dates = set(state["messages"]), set(state.get("posted_dates", []))
    seen = set(state["seen"])
    first_run = not state.get("initialized")
    changed = False
    now = datetime.now(timezone.utc)

    # 0) réécritures demandées à la main (messages déjà publiés à remplacer par leur version française)
    for mid, content in list(state.get("rewrite", {}).items()):
        try:
            discord_edit(mid, {"content": content, "embeds": []})
            del state["rewrite"][mid]
            changed = True
            print("Message réécrit :", mid)
        except Exception as e:  # noqa: BLE001
            print("Réécriture impossible :", mid, e)

    # 0 bis) remplacer des messages publiés par erreur par le bon correctif (traduit)
    for job in list(state.get("rewrite_from", [])):
        it = job["it"]
        src = None
        d = tuple(it["date"]) if it.get("date") else None
        try:
            src = blizz_fr_section(d) if d else None
        except Exception as e:  # noqa: BLE001
            print("Blizzard FR :", e)
        jh = jh_pour_date(d) if (d and not src) else None
        if src:
            msgs = format_blizz_fr(d, src[0], src[1], it["url"])
        elif jh:
            msgs = format_jh(d, jh, it["url"])
        else:
            msgs, ok = format_patch_blizzard(it)
            if not ok:
                print("Remplacement reporté (traduction indisponible) :", it["title"])
                continue
        texts = [m for m in msgs if not m.get("ping")]
        ping = next((m for m in msgs if m.get("ping")), None)
        ids = job["ids"]
        for i, msg in enumerate(texts):
            if i < len(ids):
                discord_edit(ids[i], msg)
            else:
                discord_send(msg)
            time.sleep(1)
        for extra in ids[len(texts):]:
            discord_delete(extra)
        if job.get("ping_id"):
            if ping:
                discord_edit(job["ping_id"], {k: v for k, v in ping.items() if k != "dispatch"})
            else:
                discord_delete(job["ping_id"])
        state["rewrite_from"].remove(job)
        changed = True
        print("Messages remplacés par :", it["title"], it.get("date"))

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
        if it["created"] not in state["blue_times"]:
            state["blue_times"].append(it["created"])
        if first_run:
            continue
        d0 = post_date(it) if "hotfix" in it["title"].lower() else None
        if d0:
            it = dict(it, date=list(d0))
            key = f"{d0[0]}-{d0[1]}"
            old = state.setdefault("pending", {}).get(key)
            # un ancien message du fil (titre du sujet = dernier correctif) ne remplace jamais le bon
            if key not in state.setdefault("posted_dates", []) and (
                    not old or old["it"]["created"] < it["created"]):
                state["pending"][key] = {"url": it["url"], "since": old["since"] if old else now.isoformat(), "it": it}
            print("En attente de la version française :", it["title"])
            continue
        # même annonce sur les forums US et EU : une seule publication
        dup = (it["title"] or "").strip().lower()
        if dup and any((v.get("title") or "").strip().lower() == dup
                       for v in state["messages"].values() if v.get("kind") == "blue"):
            print("Doublon US/EU ignoré :", it["title"])
            continue
        en = blue_full_text(it)
        if re.search(r"(?i)\bposts? (?:was|were) (?:merged|split|moved)\b|topic was automatically closed", en or "") and len(en) < 250:
            print("Message de modération ignoré :", it["title"])
            continue
        fr, ok = translate(en) if en else ("", True)
        tfr, ok_t = translate(it["title"]) if it["title"] else ("", True)
        if not (ok and ok_t):
            # pas de texte anglais dans #gazette : on réessaie à la prochaine édition (8 jours max)
            age = now - datetime.fromisoformat(it["created"].replace("Z", "+00:00"))
            if age < timedelta(days=8):
                seen.discard(it["key"])
                print("Traduction indisponible, nouvel essai plus tard :", it["title"])
            else:
                print("Abandon (traduction impossible depuis 8 jours) :", it["title"])
            continue
        it = dict(it, title_fr=tfr.strip())
        msgs = format_blue(it, fr, True)
        mid = None
        for msg in msgs:
            m = discord_send(msg)
            mid = mid or m
            time.sleep(1)
        state["messages"][mid] = {"kind": "blue", "url": it["url"], "title": it["title"], "title_fr": it["title_fr"],
                                  "created": it["created"], "roles": msgs[0]["roles"], "kami": []}
        sauver(state, seen)
        print("Publié (Blizzard) :", it["title"])
        repartir_article(it["title_fr"], it["url"], "🔵 **Message de Blizzard sur le forum (en anglais, traduit dans #gazette)**")

    # 1 bis-0) version française OFFICIELLE de Blizzard (prioritaire sur tout le reste)
    for key, pend in list(state.get("pending", {}).items()):
        d = tuple(int(x) for x in key.split("-"))
        try:
            src = blizz_fr_section(d)
        except Exception as e:  # noqa: BLE001
            print("Blizzard FR :", e)
            src = None
        if not src:
            continue
        for msg in format_blizz_fr(d, src[0], src[1], pend["url"]):
            discord_send(msg)
            time.sleep(1)
        del state["pending"][key]
        state.setdefault("posted_dates", []).append(key)
        changed = True
        print("Publié (Blizzard FR officiel) :", key)

    # 1 bis) JudgeHype : version française des correctifs
    try:
        arts = jh_articles()
    except Exception as e:  # noqa: BLE001
        print("JudgeHype illisible :", e)
        arts = []
    done = set(state.get("jh_done", []))
    if arts and not state.get("jh_init"):
        done |= {u for _, u in arts}
        state["jh_init"] = True
        changed = True
    for date, url in reversed(arts):
        if url in done:
            continue
        key = f"{date[0]}-{date[1]}"
        if key in state.get("posted_dates", []):
            if key in state.get("auto", {}):
                try:
                    ameliorer(key, format_jh(date, url), state)
                except Exception as e:  # noqa: BLE001
                    print("Version française illisible, nouvel essai plus tard :", key, e)
                    continue
            done.add(url)
            changed = True
            continue
        pend = state.setdefault("pending", {}).pop(key, None)
        try:
            msgs = format_jh(date, url, pend["url"] if pend else None)
        except Exception as e:  # noqa: BLE001
            print("Article JudgeHype illisible :", url, e)
            if pend:
                state["pending"][key] = pend
            continue
        publier_patch(msgs, key, state)
        done.add(url)
        state.setdefault("posted_dates", []).append(key)
        changed = True
        state["jh_done"] = sorted(done)
        sauver(state, seen)
        print("Publié (JudgeHype) :", url)
    state["jh_done"] = sorted(done)[-300:]
    state["posted_dates"] = state.get("posted_dates", [])[-100:]

    # 1 ter) pas encore de version française : traduction automatique tout de suite (améliorée quand JudgeHype sort)
    for key, pend in list(state.get("pending", {}).items()):
        it = pend["it"]
        msgs, ok = format_patch_blizzard(it)
        if not ok:
            print("Secours reporté (traduction indisponible) :", it["title"])
            continue
        publier_patch(msgs, key, state, auto=True)
        del state["pending"][key]
        state.setdefault("posted_dates", []).append(key)
        changed = True
        sauver(state, seen)
        print("Publié (secours, traduction auto) :", it["title"])

    # 1 quater) actualités officielles Blizzard en français (raids, podcasts, nouvelles, BD…)
    try:
        news = blizz_news()
    except Exception as e:  # noqa: BLE001
        print("Blizzard FR (actualités) illisible :", e)
        LECTURE["actu_ko"] = True
        news = []
    init_news = not state.get("blizz_news_init")
    nouveaux = []
    for aid, slug in news:
        if "BLIZZFR:" + aid in seen:
            continue
        try:
            nouveaux.append(blizz_article(aid, slug))
        except Exception as e:  # noqa: BLE001
            print("Article Blizzard illisible :", aid, e)
    for a in sorted(nouveaux, key=lambda x: x["pub"]):
        seen.add(a["key"])
        changed = True
        age = now - datetime.fromisoformat(a["pub"].replace("Z", "+00:00"))
        if first_run or (init_news and age > timedelta(days=6)):
            continue  # premier passage : on ne republie pas tout l'historique
        mid = discord_send(format_blizz_news(a))
        state["messages"][mid] = {"kind": "blizzfr", "url": a["url"], "title": a["title"],
                                  "created": a["pub"], "roles": [], "kami": []}
        sauver(state, seen)
        print("Publié (Blizzard FR) :", a["title"])
        repartir_article(a["title"], a["url"], "🔵 **Nouveau chez Blizzard**")
        time.sleep(1)
    if news:
        state["blizz_news_init"] = True

    # 1 quinquies) répartition après coup dans les salles de classe / ateliers
    if not state.get("dispatch_init"):  # rattrapage des correctifs de décembre déjà publiés
        state.setdefault("dispatch_from", [])[:0] = [
            {"date": [1, 12], "gz": "1578301411005829231"}, {"date": [3, 12], "gz": "1578603648701825127"},
            {"date": [4, 12], "gz": "1578899055122059467"}, {"date": [7, 12], "gz": None}]
        state["dispatch_init"] = True
        changed = True
    try:
        changed = rattrapage(state) or changed
    except Exception as e:  # noqa: BLE001
        print("Rattrapage impossible :", e)

    # 2) Kami Labs
    try:
        kamis = sorted(kami_items(), key=lambda k: kami_dt(k["pub"]))
    except Exception as e:  # noqa: BLE001
        print("Kami Labs illisible :", e)
        kamis = []
    neufs = [k for k in kamis if k["key"] not in seen]
    for k in neufs:
        seen.add(k["key"])
        changed = True
        state["kami_times"].append(kami_dt(k["pub"]).isoformat())
    if neufs and not first_run:
        for k in list(neufs):  # correctifs illustrés : posés sur le correctif déjà publié
            try:
                mid = poser_kami(k, state)
            except Exception as e:  # noqa: BLE001
                print("Carte Kami Labs à part (message d'origine introuvable) :", k["title"], e)
                mid = None
            if not mid:
                continue
            neufs.remove(k)
            state["messages"][f"{mid}-kami"] = {"kind": "kami", "url": k["link"], "title": k["title"],
                                                "created": kami_dt(k["pub"]).isoformat(), "roles": [], "kami": []}
            sauver(state, seen)
            print("Correctif illustré par Kami Labs :", k["title"])
            repartir_article(k["title"], k["link"], "🟠 **La version illustrée de Kami Labs est sortie**")
            time.sleep(1)
        groupe = len(neufs) > 3
        mid = None
        if groupe:
            for msg in format_kami_groupe(neufs):
                m = discord_send(msg)
                mid = mid or m
                time.sleep(1)
        for i, k in enumerate(neufs):
            if not groupe:
                mid = discord_send(format_kami_new(k))
                time.sleep(1)
            state["messages"][f"{mid}-{i}"] = {"kind": "kami", "url": k["link"], "title": k["title"],
                                               "created": kami_dt(k["pub"]).isoformat(), "roles": [], "kami": []}
            sauver(state, seen)
            print("Publié (Kami Labs) :", k["title"])
            repartir_article(k["title"], k["link"], "🟠 **Nouveau chez Kami Labs**")

    # 3) ForeverChanges, puis « tout est calme » : une erreur ici ne bloque jamais Blizzard ni Kami Labs
    try:
        changed = publier_fc(state, seen, now) or changed
    except Exception as e:  # noqa: BLE001
        print("ForeverChanges illisible :", e)
    try:
        if message_calme(state, now):
            changed = True
            sauver(state, seen)
    except Exception as e:  # noqa: BLE001
        print("Message de calme impossible :", e)

    # sommaire de l'édition, ajouté au message d'ouverture
    neuf = [v for k, v in state["messages"].items() if k not in avant_msgs]
    try:
        fermer_edition([
            ("🔵 Blizzard", [v.get("title_fr") or v["title"] for v in neuf if v["kind"] != "kami"]),
            ("🛠️ Correctifs", [f"Correctifs du {k.split('-')[0]} {MONTHS_FR[int(k.split('-')[1]) - 1]}"
                               for k in state.get("posted_dates", []) if k not in avant_dates]),
            ("🟠 Kami Labs", [v["title"] for v in neuf if v["kind"] == "kami"])])
    except Exception as e:  # noqa: BLE001
        print("Sommaire impossible :", e)

    # ménage : 60 jours de messages, 500 clés vues, 200 horaires
    cutoff = now - timedelta(days=60)
    state["messages"] = {k: v for k, v in state["messages"].items()
                         if datetime.fromisoformat(v["created"].replace("Z", "+00:00")) > cutoff}
    state["seen"] = sorted(seen)[-500:]
    state["auto"] = dict(list(state.get("auto", {}).items())[-10:])
    if PAUSE["fin"] != state.get("pause_traduction", ""):
        state["pause_traduction"] = PAUSE["fin"]
        changed = True
    state["kami_times"] = state["kami_times"][-200:]
    state["blue_times"] = state["blue_times"][-200:]
    if first_run:
        state["initialized"] = True
        changed = True
        print("Premier passage : sources mémorisées, rien publié (pas de rafale d'anciens messages).")
    state["noms_fr"] = {k: v for k, v in list(NOMS_FR.items())[-800:]}
    changed = changed or bool(NOMS_FR)
    if changed:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1)
    print("OK", now.isoformat())


def demo():
    """Test grandeur nature (sans toucher à la mémoire) : dernier correctif Kaivax traduit,
    puis l'article Kami Labs du même jour, puis le dernier article Kami Labs hors correctifs.
    Chaque publication est un message distinct."""
    blues = [b for b in sorted(blue_posts(), key=lambda x: x["created"], reverse=True)
             if "hotfix" in b["title"].lower() and b["region"] == "US"]
    kamis = sorted(kami_items(), key=lambda k: kami_dt(k["pub"]), reverse=True)
    arts = jh_articles()
    if arts:
        d, url = arts[0]
        blue = next((b for b in blues if hotfix_date(b["title"]) == d), None)
        for msg in format_jh(d, url, blue["url"] if blue else None):
            discord_send(msg)
            time.sleep(1)
        print("DÉMO publié (JudgeHype) :", url)
        same = sorted([k for k in kamis if d and hotfix_date(k["title"]) == d], key=lambda k: kami_dt(k["pub"]))
        if same:
            discord_send(format_kami_new(same[0]))
            print("DÉMO publié (Kami Labs) :", same[0]["title"])
    other = [k for k in kamis if not is_hotfix_like(k["title"])]
    if other:
        discord_send(format_kami_new(other[0]))
        print("DÉMO publié (Kami Labs) :", other[0]["title"])


if __name__ == "__main__":
    try:
        if DRY and not verifier_webhooks():
            sys.exit("Un webhook est à corriger.")
        demo() if os.environ.get("DEMO") == "1" else main()
    except Exception as e:  # noqa: BLE001
        print("ERREUR :", e)
        sys.exit(1)
