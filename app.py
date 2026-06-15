import os
import imaplib
import email
import json
import time
import telebot
import google.generativeai as genai
from flask import Flask

app = Flask(__name__)

# --- CONFIGURATION (Récupérée de manière sécurisée sur Render) ---
TOKEN_TELEGRAM = os.environ.get("TOKEN_TELEGRAM")
CHAT_ID_TELEGRAM = os.environ.get("CHAT_ID_TELEGRAM")
CLE_GEMINI = os.environ.get("CLE_GEMINI")
EMAIL_GMAIL = os.environ.get("EMAIL_GMAIL")
MDP_APPLICATION = os.environ.get("MDP_APPLICATION")

# Constantes financières
TAUX_CREDIT = 0.038
DUREE_ANNEES = 20
FRAIS_NOTAIRE = 0.08

def calculer_mensualite(capital, taux_annuel, annees):
    taux_mensuel = taux_annuel / 12
    nb_mois = annees * 12
    if taux_mensuel == 0: return capital / nb_mois
    return (capital * taux_mensuel) / (1 - (1 + taux_mensuel) ** -nb_mois)

def estimer_loyer_marche(code_postal, surface):
    base_loyers_m2 = {"25000": 13.5, "75000": 30.0, "69000": 16.0}
    loyer_m2 = base_loyers_m2.get(code_postal, 12.0)
    return round(loyer_m2 * surface, 2)

def extraire_texte_email(msg):
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                return part.get_payload(decode=True).decode("utf-8", errors="ignore")
    else:
        return msg.get_payload(decode=True).decode("utf-8", errors="ignore")
    return ""

@app.route('/')
def home():
    return "Le robot immo fonctionne et attend le prochain ping !", 200

@app.route('/check')
def verifier_alertes():
    try:
        # 1. Connexion sécurisée à Gmail
        mail = imaplib.IMAP4_SSL("imap.gmail.com")
        mail.login(EMAIL_GMAIL, MDP_APPLICATION)
        mail.select("inbox")

        # Recherche des mails non lus
        status, messages = mail.search(None, "UNSEEN")
        liste_mails = messages[0].split()

        if not liste_mails:
            mail.logout()
            return "Zéro nouvelle alerte à analyser.", 200

        # Initialisation de l'IA et du Bot Telegram
        genai.configure(api_key=CLE_GEMINI)
        modele = genai.GenerativeModel('gemini-2.5-flash')
        bot = telebot.TeleBot(TOKEN_TELEGRAM)

# --- NOUVELLE MÉCANIQUE : TRAITEMENT À LA CHAÎNE ---
        alertes_traitees = 0
        
        for email_id in liste_mails:
            status, data = mail.fetch(email_id, "(RFC822)")
            raw_email = data[0][1]
            msg = email.message_from_bytes(raw_email)
            corps_texte = extraire_texte_email(msg)

            # 2. Analyse par Gemini
            prompt = f"""
            Extrais les infos de cette alerte immo en JSON strict. Si donnée manquante, mets 0 ou "".
            Format : {{"prix": nombre, "surface": nombre, "code_postal": "texte", "dpe": "texte"}}
            Texte : {corps_texte}
            """
            try:
                reponse_ia = modele.generate_content(prompt)
                texte_nettoye = reponse_ia.text.replace('```json', '').replace('```', '').strip()
                donnees = json.loads(texte_nettoye)

                prix = float(donnees.get("prix", 0))
                surface = float(donnees.get("surface", 0))
                cp = donnees.get("code_postal", "Inconnu")
                dpe = donnees.get("dpe", "Non précisé")

                if prix > 0 and surface > 0:
                    # 3. Calculs financiers
                    cout_total = prix * (1 + FRAIS_NOTAIRE)
                    mensualite = round(calculer_mensualite(cout_total, TAUX_CREDIT, DUREE_ANNEES), 2)
                    loyer_estime = estimer_loyer_marche(cp, surface)
                    cash_flow = round((loyer_estime * 0.8) - mensualite, 2)
                    renta_brute = round(((loyer_estime * 12) / cout_total) * 100, 2)

                    # 4. Envoi du rapport sur Telegram
                    rapport = f"🚨 **NOUVELLE OFFRE ({alertes_traitees + 1})** 🚨\n📍 CP : {cp} | 📏 {surface}m² | 🏷️ DPE : {dpe}\n\n"
                    rapport += f"💰 Prix FAI : {prix:,.0f}€\n"
                    rapport += f"💳 Crédit : {mensualite}€/mois\n🏠 Loyer estimé : {loyer_estime}€/mois\n"
                    rapport += f"📈 Renta brute : {renta_brute}%\n💸 **CASH-FLOW NET : {cash_flow}€/mois**"
                    
                    # RAPPEL : Le bot répond ici par défaut. Si tu veux qu'il t'envoie un message direct,
                    # il faudra utiliser bot.send_message(TON_ID_TELEGRAM, rapport)
                    bot.send_message(CHAT_ID_TELEGRAM, rapport, parse_mode="Markdown")
                    
                    alertes_traitees += 1
                    
            except Exception as e:
                print(f"Erreur sur une annonce : {e}")
                pass # S'il y a une erreur sur un mail, on l'ignore et on passe au suivant

            # Sécurité thermique : on attend 3 secondes avant d'usiner la pièce suivante
            time.sleep(3) 

        mail.logout()
        return f"Usinage terminé ! {alertes_traitees} alertes traitées.", 200

    except Exception as e:
        return f"Erreur dans la machine : {e}", 500

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
