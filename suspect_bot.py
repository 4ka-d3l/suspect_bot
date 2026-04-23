"""
=======================================================
  ROBOT DETECTEUR DE MATCHS SUSPECTS + TELEGRAM
  Source : The Odds API
  Alertes : Telegram instantané
  By KNJ
=======================================================
"""

import urllib.request
import urllib.parse
import json
import time
import os
from datetime import datetime, timezone

# ─── CONFIG ───────────────────────────────────────────
API_KEY       = "e923ae119aa8105fc773f84ee310be00"
TG_TOKEN      = "8797360677:AAHW2WHQs8pduFQe2bX7kVSexcuiYwroNC8"
TG_CHAT_ID    = "7025336408"
BASE_URL      = "https://api.the-odds-api.com/v4"
TG_URL        = f"https://api.telegram.org/bot{TG_TOKEN}"

SEUIL_ALERTE  = 55
INTERVALLE    = 1800   # secondes entre chaque scan (30 min)

# IDs déjà alertés pour ne pas spammer
deja_alertes  = set()

# ─── LIGUES ───────────────────────────────────────────
LIGUES = {
    "soccer_russia_premier_league":   {"nom": "🇷🇺 Premier League Russie",  "risque": 35},
    "soccer_saudi_arabia_pro_league": {"nom": "🇸🇦 Saudi Pro League",        "risque": 30},
    "soccer_greece_super_league":     {"nom": "🇬🇷 Super League Grece",      "risque": 25},
    "soccer_turkey_super_league":     {"nom": "🇹🇷 Turkey Super League",     "risque": 20},
    "soccer_china_superleague":       {"nom": "🇨🇳 Super League Chine",      "risque": 25},
    "soccer_poland_ekstraklasa":      {"nom": "🇵🇱 Ekstraklasa Pologne",     "risque": 15},
    "soccer_norway_eliteserien":      {"nom": "🇳🇴 Eliteserien Norvege",     "risque": 10},
    "soccer_finland_veikkausliiga":   {"nom": "🇫🇮 Veikkausliiga Finlande",  "risque": 10},
    "soccer_france_ligue_one":        {"nom": "🇫🇷 Ligue 1",                 "risque": 0},
    "soccer_epl":                     {"nom": "🏴󠁧󠁢󠁥󠁮󠁧󠁿 Premier League",          "risque": 0},
    "soccer_spain_la_liga":           {"nom": "🇪🇸 La Liga",                 "risque": 0},
    "soccer_germany_bundesliga":      {"nom": "🇩🇪 Bundesliga",              "risque": 0},
    "soccer_italy_serie_a":           {"nom": "🇮🇹 Serie A",                 "risque": 0},
    "soccer_uefa_champs_league":      {"nom": "🏆 Champions League",         "risque": 0},
    "soccer_uefa_europa_league":      {"nom": "🌍 Europa League",            "risque": 0},
}

SPORTS_CIBLES = [
    "soccer_russia_premier_league",
    "soccer_saudi_arabia_pro_league",
    "soccer_greece_super_league",
    "soccer_turkey_super_league",
    "soccer_china_superleague",
    "soccer_france_ligue_one",
    "soccer_epl",
]

# ─── COULEURS TERMINAL ────────────────────────────────
class C:
    RED    = "\033[91m"
    YELLOW = "\033[93m"
    GREEN  = "\033[92m"
    BLUE   = "\033[94m"
    CYAN   = "\033[96m"
    BOLD   = "\033[1m"
    RESET  = "\033[0m"
    DIM    = "\033[2m"

# ─── TELEGRAM ─────────────────────────────────────────
def telegram_send(texte):
    """Envoie un message Telegram en Markdown."""
    try:
        payload = json.dumps({
            "chat_id": TG_CHAT_ID,
            "text": texte,
            "parse_mode": "Markdown"
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{TG_URL}/sendMessage",
            data=payload,
            headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            resp = json.loads(r.read())
            if resp.get("ok"):
                print(f"  {C.GREEN}✓ Telegram envoyé{C.RESET}")
            else:
                print(f"  {C.RED}✗ Telegram erreur : {resp}{C.RESET}")
    except Exception as e:
        print(f"  {C.RED}✗ Telegram exception : {e}{C.RESET}")

def telegram_test():
    """Message de démarrage."""
    now = datetime.now().strftime("%d/%m/%Y %H:%M")
    telegram_send(
        f"🤖 *Bot Suspect Match démarré*\n"
        f"📅 {now}\n"
        f"⚙️ Seuil alerte : {SEUIL_ALERTE}/100\n"
        f"🔄 Scan toutes les {INTERVALLE//60} min\n"
        f"✅ En attente de matchs suspects..."
    )

# ─── ODDS API ─────────────────────────────────────────
def fetch(url):
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            remaining = r.headers.get("x-requests-remaining", "?")
            return json.loads(r.read()), remaining
    except Exception as e:
        print(f"  {C.RED}Erreur fetch : {e}{C.RESET}")
        return None, "?"

# Bookmakers asiatiques ciblés : Pinnacle est le référence mondial
# C'est là que les syndicats misent en premier sur les matchs truqués
BOOKMAKERS_ASIATIQUES = "pinnacle,sport888,betfair_ex_eu,matchbook"
BOOKMAKERS_EU         = "bet365,williamhill,unibet,bwin,betclic"

def get_odds(sport_key):
    """Scan Pinnacle + bookmakers asiatiques en priorité."""
    url = (f"{BASE_URL}/sports/{sport_key}/odds"
           f"?apiKey={API_KEY}"
           f"&regions=us,eu"
           f"&markets=h2h,totals"
           f"&oddsFormat=decimal")
    return fetch(url)

def get_odds_pinnacle(sport_key):
    """Récupère uniquement Pinnacle pour détecter les mouvements sharps."""
    url = (f"{BASE_URL}/sports/{sport_key}/odds"
           f"?apiKey={API_KEY}"
           f"&regions=us"
           f"&markets=h2h,totals"
           f"&oddsFormat=decimal"
           f"&bookmakers=pinnacle")
    return fetch(url)

# ─── SCORE DE SUSPICION ───────────────────────────────
def extraire_cotes(bookmakers, nom_bk=None):
    """Extrait cotes h2h et totals d'un ou plusieurs bookmakers."""
    fav_list, over_list, under_list = [], [], []
    for bk in bookmakers:
        if nom_bk and bk.get("key", "") != nom_bk:
            continue
        for mkt in bk.get("markets", []):
            if mkt["key"] == "h2h":
                vals = sorted([o["price"] for o in mkt["outcomes"]])
                if vals:
                    fav_list.append(vals[0])
            elif mkt["key"] == "totals":
                for o in mkt["outcomes"]:
                    if o["name"] == "Over":
                        over_list.append(o["price"])
                    elif o["name"] == "Under":
                        under_list.append(o["price"])
    return fav_list, over_list, under_list

def calculer_score(match, sport_key):
    score   = 0
    raisons = []
    info    = LIGUES.get(sport_key, {"nom": sport_key, "risque": 0})

    # 1. Bonus ligue à risque
    if info["risque"] > 0:
        score += info["risque"]
        raisons.append(f"Ligue a risque +{info['risque']}pts")

    bookmakers = match.get("bookmakers", [])
    if not bookmakers:
        score += 10
        raisons.append("Aucun bookmaker +10pts")
        return score, raisons

    # 2. Cotes Pinnacle spécifiquement
    pinnacle = [bk for bk in bookmakers if bk.get("key") == "pinnacle"]
    autres   = [bk for bk in bookmakers if bk.get("key") != "pinnacle"]

    fav_pin, over_pin, under_pin = extraire_cotes(pinnacle) if pinnacle else ([], [], [])
    fav_all, over_all, under_all = extraire_cotes(bookmakers)
    fav_eu,  over_eu,  under_eu  = extraire_cotes(autres)

    # 3. Pinnacle présent = signal fort (bookmaker sharp)
    if pinnacle:
        raisons.append("Pinnacle present (bookmaker sharp detecte)")

    # 4. Favori très bas sur Pinnacle = argent sharp sur ce favori
    cote_ref = None
    if fav_pin:
        cote_ref = sum(fav_pin) / len(fav_pin)
        if cote_ref < 1.15:
            score += 30
            raisons.append(f"Pinnacle favori ecrasant {cote_ref:.2f} +30pts (SIGNAL SHARP)")
        elif cote_ref < 1.25:
            score += 18
            raisons.append(f"Pinnacle favori tres bas {cote_ref:.2f} +18pts")
        elif cote_ref < 1.35 and info["risque"] > 0:
            score += 10
            raisons.append(f"Pinnacle favori bas {cote_ref:.2f} sur ligue risquee +10pts")
    elif fav_all:
        cote_ref = sum(fav_all) / len(fav_all)
        if cote_ref < 1.15:
            score += 20
            raisons.append(f"Favori ecrasant {cote_ref:.2f} (sans Pinnacle) +20pts")
        elif cote_ref < 1.25:
            score += 10
            raisons.append(f"Favori bas {cote_ref:.2f} +10pts")

    # 5. Ecart Pinnacle vs bookmakers EU = mouvement suspect
    if fav_pin and fav_eu:
        moy_pin = sum(fav_pin) / len(fav_pin)
        moy_eu  = sum(fav_eu)  / len(fav_eu)
        ecart   = abs(moy_pin - moy_eu)
        if ecart >= 0.15:
            score += 30
            raisons.append(f"ECART Pinnacle/EU = {ecart:.2f} +30pts (ARGENT SMART DETECTE)")
        elif ecart >= 0.08:
            score += 15
            raisons.append(f"Ecart Pinnacle/EU = {ecart:.2f} +15pts (mouvement suspect)")
        elif ecart >= 0.04:
            score += 8
            raisons.append(f"Ecart Pinnacle/EU = {ecart:.2f} +8pts (leger mouvement)")

    # 6. Déséquilibre Over/Under sur Pinnacle
    o_ref = over_pin  if over_pin  else over_all
    u_ref = under_pin if under_pin else under_all
    if o_ref and u_ref:
        moy_o = sum(o_ref) / len(o_ref)
        moy_u = sum(u_ref) / len(u_ref)
        ratio = min(moy_o, moy_u) / max(moy_o, moy_u)
        if ratio < 0.30:
            score += 25
            raisons.append(f"Desequilibre O/U extreme ratio={ratio:.2f} +25pts")
        elif ratio < 0.50:
            score += 12
            raisons.append(f"Desequilibre O/U notable ratio={ratio:.2f} +12pts")

    # 7. Peu de bookmakers
    nb = len(bookmakers)
    if nb <= 2:
        score += 10
        raisons.append(f"Seulement {nb} bookmaker(s) +10pts")

    # 8. Malus ligue propre
    if info["risque"] == 0:
        score = max(0, score - 15)

    return min(score, 100), raisons

# ─── RECOMMANDATIONS ──────────────────────────────────
def recommander_pari(match, sport_key):
    bookmakers = match.get("bookmakers", [])
    if not bookmakers:
        return []

    cotes_h2h = {}
    all_over, all_under = [], []
    total_line = 2.5

    for bk in bookmakers:
        for mkt in bk.get("markets", []):
            if mkt["key"] == "h2h":
                for o in mkt["outcomes"]:
                    cotes_h2h.setdefault(o["name"], []).append(o["price"])
            elif mkt["key"] == "totals":
                for o in mkt["outcomes"]:
                    if o["name"] == "Over":
                        all_over.append(o["price"])
                        total_line = o.get("point", 2.5)
                    elif o["name"] == "Under":
                        all_under.append(o["price"])

    moy_h2h   = {k: round(sum(v)/len(v), 2) for k, v in cotes_h2h.items()}
    moy_over  = round(sum(all_over)/len(all_over),   2) if all_over  else None
    moy_under = round(sum(all_under)/len(all_under), 2) if all_under else None
    recos = []

    if moy_over and moy_under:
        if moy_over < 1.40 and moy_under > 2.50:
            recos.append({"mise": f"OVER {total_line}", "cote": moy_over, "confiance": "🔥 HAUTE",
                          "raison": f"Marche penche buts (Over {moy_over} vs Under {moy_under})"})
        elif moy_under < 1.40 and moy_over > 2.50:
            recos.append({"mise": f"UNDER {total_line}", "cote": moy_under, "confiance": "🔥 HAUTE",
                          "raison": f"Marche penche peu de buts (Under {moy_under} vs Over {moy_over})"})
        elif moy_over < 1.70:
            recos.append({"mise": f"OVER {total_line}", "cote": moy_over, "confiance": "⚡ MOYENNE",
                          "raison": f"Preference buts (Over {moy_over})"})
        elif moy_under < 1.70:
            recos.append({"mise": f"UNDER {total_line}", "cote": moy_under, "confiance": "⚡ MOYENNE",
                          "raison": f"Preference peu de buts (Under {moy_under})"})

    if moy_h2h:
        fav_nom, fav_cote = sorted(moy_h2h.items(), key=lambda x: x[1])[0]
        if fav_cote < 1.30:
            recos.append({"mise": f"Victoire {fav_nom}", "cote": fav_cote,
                          "confiance": "🔥 HAUTE" if fav_cote < 1.20 else "⚡ MOYENNE",
                          "raison": f"Favori tres marque a {fav_cote}"})

    info = LIGUES.get(sport_key, {"risque": 0})
    if info["risque"] >= 25 and moy_h2h:
        fav_nom, fav_cote = sorted(moy_h2h.items(), key=lambda x: x[1])[0]
        if 1.30 <= fav_cote <= 1.80:
            recos.append({"mise": "Double chance", "cote": round(fav_cote*0.65, 2),
                          "confiance": "🛡 SECURITE",
                          "raison": "Ligue risquee + match serre"})

    return recos

# ─── MESSAGE TELEGRAM FORMATÉ ─────────────────────────
def construire_message_tg(match, sport_key, score, raisons):
    home  = match.get("home_team", "?")
    away  = match.get("away_team", "?")
    heure = match.get("commence_time", "")[:16].replace("T", " ")
    nom   = LIGUES.get(sport_key, {}).get("nom", sport_key)

    # Badge niveau
    if score >= 75:
        badge = "🚨 *HIGH RISK*"
    elif score >= 55:
        badge = "⚠️ *SUSPECT*"
    else:
        badge = "👀 *A SURVEILLER*"

    msg = (
        f"{badge}\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"⚽ *{home} vs {away}*\n"
        f"🏆 {nom}\n"
        f"🕐 {heure} UTC\n"
        f"📊 Score suspicion : *{score}/100*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔍 *Signaux détectés :*\n"
    )
    for r in raisons:
        msg += f"  • {r}\n"

    # Cotes
    bks = match.get("bookmakers", [])
    if bks:
        for mkt in bks[0].get("markets", []):
            if mkt["key"] == "h2h":
                cotes = " | ".join(f"{o['name']} `{o['price']}`" for o in mkt["outcomes"])
                msg += f"\n💰 Cotes : {cotes}\n"

    # Recos
    recos = recommander_pari(match, sport_key)
    if recos:
        msg += f"\n━━━━━━━━━━━━━━━━━━━━━\n"
        msg += f"🎯 *RECOMMANDATIONS :*\n"
        for r in recos:
            msg += f"  {r['confiance']} → *{r['mise']}* @ `{r['cote']}`\n"
            msg += f"  _{r['raison']}_\n"
    else:
        msg += f"\n_Pas de reco claire sur ce match._\n"

    msg += f"\n_by KNJ Suspect Bot_"
    return msg

# ─── AFFICHAGE TERMINAL ───────────────────────────────
def afficher_terminal(match, sport_key, score, raisons):
    home  = match.get("home_team", "?")
    away  = match.get("away_team", "?")
    heure = match.get("commence_time", "")[:16].replace("T", " ")
    nom   = LIGUES.get(sport_key, {}).get("nom", sport_key)

    col = C.RED if score >= 70 else C.YELLOW
    print(f"\n  {'─'*46}")
    print(f"  {C.BOLD}{home} vs {away}{C.RESET}")
    print(f"  {C.DIM}{nom} — {heure} UTC{C.RESET}")
    print(f"  {col}{C.BOLD}Score : {score}/100{C.RESET}")
    for r in raisons:
        print(f"    • {r}")

    recos = recommander_pari(match, sport_key)
    if recos:
        print(f"  {C.GREEN}{C.BOLD}RECOS :{C.RESET}")
        for r in recos:
            print(f"    → {r['mise']} @{r['cote']}  [{r['confiance']}]")

def print_header():
    os.system("cls" if os.name == "nt" else "clear")
    print(f"\n{C.BLUE}{C.BOLD}  🤖 SUSPECT MATCH BOT — by KNJ{C.RESET}")
    print(f"  {C.DIM}The Odds API + Telegram{C.RESET}\n")

# ─── SCAN PRINCIPAL ───────────────────────────────────
def scan(tour):
    maintenant_utc = datetime.now(timezone.utc)
    now_str = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    print(f"  Scan #{tour} — {C.BOLD}{now_str}{C.RESET}\n")

    alertes = []
    total   = 0
    credits = "?"

    for sport_key in SPORTS_CIBLES:
        info = LIGUES.get(sport_key, {"nom": sport_key, "risque": 0})
        data, remaining = get_odds(sport_key)
        credits = remaining

        if not data:
            print(f"  {C.DIM}[{info['nom']}] pas de donnees{C.RESET}")
            continue

        matchs_futurs = []
        for m in data:
            commence = m.get("commence_time", "")
            if commence:
                try:
                    mt = datetime.fromisoformat(commence.replace("Z", "+00:00"))
                    if mt > maintenant_utc:
                        matchs_futurs.append(m)
                except:
                    matchs_futurs.append(m)
            else:
                matchs_futurs.append(m)

        total += len(matchs_futurs)
        flag = f"{C.RED}[RISQUE]{C.RESET}" if info["risque"] > 0 else f"{C.GREEN}[OK]{C.RESET}"
        print(f"  {C.CYAN}▶ {info['nom']}{C.RESET} {flag}  {len(matchs_futurs)} matchs à venir")

        for match in matchs_futurs:
            match_id = match.get("id", "")
            score, raisons = calculer_score(match, sport_key)

            if score >= SEUIL_ALERTE:
                alertes.append((match, sport_key, score, raisons))
                afficher_terminal(match, sport_key, score, raisons)

                # Envoyer Telegram seulement si pas déjà alerté
                if match_id not in deja_alertes:
                    deja_alertes.add(match_id)
                    msg = construire_message_tg(match, sport_key, score, raisons)
                    telegram_send(msg)
                else:
                    print(f"  {C.DIM}  (déjà alerté sur Telegram){C.RESET}")

        time.sleep(0.5)

    # Résumé terminal
    print(f"\n  {'='*46}")
    print(f"  Matchs futurs analysés : {C.BOLD}{total}{C.RESET}")
    nb_high = len([a for a in alertes if a[2] >= 70])
    nb_sus  = len([a for a in alertes if SEUIL_ALERTE <= a[2] < 70])
    print(f"  HIGH RISK (70+)        : {C.RED}{C.BOLD}{nb_high}{C.RESET}")
    print(f"  Suspects ({SEUIL_ALERTE}+)       : {C.YELLOW}{C.BOLD}{nb_sus}{C.RESET}")
    print(f"  Credits API restants   : {C.YELLOW}{credits}{C.RESET}")
    print(f"  {'='*46}\n")

    if not alertes:
        print(f"  {C.GREEN}Aucun match suspect détecté.{C.RESET}\n")

    # Résumé Telegram si alertes
    if alertes:
        resume = f"📋 *Résumé scan #{tour}*\n"
        resume += f"📊 {total} matchs analysés\n"
        resume += f"🚨 {nb_high} HIGH RISK | ⚠️ {nb_sus} suspects\n"
        resume += f"💳 Crédits API restants : {credits}"
        telegram_send(resume)

# ─── MAIN ─────────────────────────────────────────────
def main():
    print_header()
    print(f"  Seuil alerte  : {SEUIL_ALERTE}/100")
    print(f"  Intervalle    : {INTERVALLE//60} min")
    print(f"  Ligues        : {len(SPORTS_CIBLES)}")
    print(f"  {C.DIM}Ctrl+C pour arrêter{C.RESET}\n")

    print(f"  {C.CYAN}Envoi message de démarrage Telegram...{C.RESET}")
    telegram_test()
    time.sleep(2)

    tour = 1
    while True:
        print_header()
        print(f"  {C.BOLD}TOUR #{tour}{C.RESET}\n")
        scan(tour)
        tour += 1
        print(f"  ⏳ Prochain scan dans {INTERVALLE//60} min  {C.DIM}(Ctrl+C pour arrêter){C.RESET}")
        time.sleep(INTERVALLE)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n  {C.YELLOW}Robot arrêté.{C.RESET}\n")
        telegram_send("🛑 *Bot arrêté manuellement.*")
