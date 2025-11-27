# main.py
import os
import re
import unicodedata
import json
from pathlib import Path as FilePath
from io import BytesIO
from typing import List, Optional
from datetime import datetime

from fastapi import FastAPI, UploadFile, File, HTTPException, Request,Form, Depends, APIRouter, Query, Path, Body
from fastapi.responses import JSONResponse, HTMLResponse, RedirectResponse, FileResponse
from fastapi.templating import Jinja2Templates
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr
from PIL import Image
from starlette.concurrency import run_in_threadpool
import smtplib
from sqlalchemy import create_engine, Column, Integer, String, Text, Boolean, DateTime, ForeignKey, text
from sqlalchemy.orm import sessionmaker, declarative_base, Session, relationship
from fpdf import FPDF
from dotenv import load_dotenv
from transformers import T5ForConditionalGeneration, T5Tokenizer, pipeline
from openai import OpenAI
from twilio.rest import Client
from twilio.twiml.messaging_response import MessagingResponse
from email.mime.text import MIMEText
# ─── Config .env ─────────────────────────────────────
BASE_DIR = FilePath(__file__).resolve().parent
DATA_JSON = BASE_DIR / "data/produits.json"
PDF_DIR = BASE_DIR / "fds_pdfs"
PDF_DIR.mkdir(exist_ok=True)
dotenv_path = BASE_DIR / '.env'
if dotenv_path.exists():
    load_dotenv(dotenv_path)
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
client = OpenAI(api_key=OPENAI_API_KEY) if OPENAI_API_KEY else None

# ─── Database (SQLite par défaut) ────────────────────
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./toxisafe.db")
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})
if DATABASE_URL.startswith("sqlite"):
    with engine.connect() as conn:
        conn.execute(text("PRAGMA journal_mode=WAL;"))
        conn.execute(text("PRAGMA foreign_keys=ON;"))  # si tu as des relations

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()

# ─── Models SQLAlchemy ──────────────────────────────
class Admin(Base):
    __tablename__ = "admins"
    id = Column(Integer, primary_key=True, index=True)
    nom = Column(String)
    email = Column(String, unique=True)
    password = Column(String)

class Salarie(Base):
    __tablename__ = "salaries"
    id = Column(Integer, primary_key=True, index=True)
    nom = Column(String)
    email = Column(String, unique=True)
    password = Column(String)
    numero = Column(String)
    address = Column(String) 
    is_approved = Column(Boolean, default=False)
    is_active = Column(Boolean, default=False)    # activé par l’email
    validation_token = Column(String, nullable=True, unique=True)


class Medecin(Base):
    __tablename__ = "medecins"
    id = Column(Integer, primary_key=True, index=True)
    nom = Column(String)
    email = Column(String, unique=True)
    password = Column(String)
    numero = Column(String)
    address = Column(String) 
    specialite = Column(String)  
    cin = Column(String, unique=True)  
    is_approved = Column(Boolean, default=False)
    is_active = Column(Boolean, default=False)
    validation_token = Column(String, nullable=True, unique=True)

class MessageDB(Base):
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True, index=True)
    utilisateur = Column(String)
    pictogramme = Column(String)
    contenu = Column(Text)
    date = Column(String)
    etat = Column(String)
    numero = Column(String)
    reponse = Column(Text, default="")
    titre = Column(String, nullable=True)
    medecin = Column(String, nullable=True)  # <- corrigé

class ProduitChimique(Base):
    __tablename__ = "produits_chimiques"
    id = Column(Integer, primary_key=True, index=True)
    nom = Column(String(150), nullable=False)
    reference = Column(String(100), unique=True, nullable=True)
    pictogrammes = Column(String(255), nullable=True)
    niveau_danger = Column(String(50), nullable=True)
    risques = Column(Text, nullable=True)
    conseils = Column(Text, nullable=True)
    fds_path = Column(String(255), nullable=True)
    fds_hist = relationship("FDS", back_populates="produit", cascade="all, delete-orphan")

class FDS(Base):
    __tablename__ = "fds"
    id = Column(Integer, primary_key=True, index=True)
    produit_id = Column(Integer, ForeignKey("produits_chimiques.id"))
    date_creation = Column(DateTime, default=datetime.utcnow)
    fichier_pdf = Column(String(255), nullable=True)
    risques = Column(Text, nullable=True)
    conseils = Column(Text, nullable=True)
    niveau_danger = Column(String(50), nullable=True)

    produit = relationship("ProduitChimique", back_populates="fds_hist")

Base.metadata.create_all(bind=engine)

# ─── DB Dependency ──────────────────────────────────
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# ─── FastAPI app ────────────────────────────────────
app = FastAPI(title="API ToxiSafe")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"]
)
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

# ─── T5 / NLP pipeline ──────────────────────────────
MODEL_DIR = BASE_DIR / "finetuned_model"
_tokenizer: Optional[T5Tokenizer] = None
_model: Optional[T5ForConditionalGeneration] = None
_pipe = None

def init_pipeline():
    global _tokenizer, _model, _pipe
    if _pipe is None and MODEL_DIR.exists():
        _tokenizer = T5Tokenizer.from_pretrained(str(MODEL_DIR), local_files_only=True)
        _model = T5ForConditionalGeneration.from_pretrained(str(MODEL_DIR), local_files_only=True)
        device = 0 if os.getenv("CUDA_VISIBLE_DEVICES") else -1
        _pipe = pipeline("text2text-generation", model=_model, tokenizer=_tokenizer, device=device)

@app.on_event("startup")
def startup_event():
    init_pipeline()
    try:
        generate_all_fds_from_json()
    except Exception as e:
        print("Erreur lors de la génération FDS:", e)
import smtplib
from email.mime.text import MIMEText

import random

def generate_otp():
    return str(random.randint(100000, 999999))
def normalize_role(role: str) -> str:
    """Uniformise le rôle"""
    r = role.strip().lower()
    if r in ["salarie", "salarié"]:
        return "salarie"
    elif r in ["medecin", "médecin", "docteur"]:
        return "medecin"
    else:
        raise HTTPException(status_code=400, detail="Rôle invalide")



import smtplib
from email.mime.text import MIMEText
from email.utils import formataddr

def send_validation_email(user_email: str, user_name: str, role: str, otp: str):
    sender_email = "cyrinemessaoud1010@gmail.com"      # Ton Gmail
    sender_password = "fwtqnxpajbsvwoka"               # Mot de passe d’application Gmail
    sender_name = "ToxiSafe"

    subject = "Bienvenue sur ToxiSafe - Activation de votre compte"
    
    html_content = f"""
    <html>
    <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
        <div style="max-width: 600px; margin: auto; padding: 20px; border: 1px solid #eee; border-radius: 10px;">
            
            <h2 style="text-align: center; color: #2c3e50;">Bienvenue sur <span style="color:#28a745;">ToxiSafe</span> !</h2>
            <hr style="border: none; border-top: 2px solid #28a745; width: 80%; margin: 20px auto;" />
            
            <p>Bonjour <b>{user_name}</b>,</p>
            <p>
                Merci pour votre inscription sur <b>ToxiSafe</b>. Nous sommes ravis de vous compter parmi nous et de vous offrir une plateforme intelligente pour la gestion des risques chimiques au travail.
            </p>
            
            <p><b>Voici vos informations d’inscription :</b></p>
            <ul>
                <li><b>Email :</b> {user_email}</li>
                <li><b>Rôle :</b> {role}</li>
            </ul>
            
            <p><b>Votre code OTP d’activation :</b></p>
            <h1 style="background:#f4f4f4; padding: 10px; border-radius: 5px; text-align:center; letter-spacing: 3px; color:#28a745;">
                {otp}
            </h1>
            
            <p style="text-align: center; margin-top: 30px;">
                <a href="http://localhost:8000/activate/{otp}" 
                   style="padding: 12px 24px; background: #28a745; color: white; text-decoration: none; 
                          border-radius: 5px; font-size: 16px;">
                   Activer mon compte
                </a>
            </p>
            
            <p style="font-size: 12px; text-align: center; color: #888; margin-top: 40px;">
                Si vous n’êtes pas à l’origine de cette inscription ou si vous avez des questions, 
                contactez-nous à <a href="mailto:support@toxisafe.com">support@toxisafe.com</a>.
            </p>
        </div>
    </body>
    </html>
    """

    msg = MIMEText(html_content, "html")
    msg["Subject"] = subject
    msg["From"] = formataddr((sender_name, sender_email))
    msg["To"] = user_email

    try:
        with smtplib.SMTP("smtp.gmail.com", 587) as server:
            server.starttls()
            server.login(sender_email, sender_password)
            server.sendmail(sender_email, user_email, msg.as_string())
        print("✅ Email d’activation envoyé avec succès !")
    except Exception as e:
        print("❌ Erreur SMTP:", e)



import smtplib
from email.mime.text import MIMEText
from email.utils import formataddr

def send_admin_pending_email(user_email: str, user_name: str):
    sender_email = "cyrinemessaoud1010@gmail.com"      # Ton Gmail
    sender_password = "fwtqnxpajbsvwoka"               # Mot de passe d’application Gmail
    sender_name = "ToxiSafe"

    subject = "ToxiSafe - Compte en attente d’approbation"

    html_content = f"""
    <html>
    <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
        <div style="max-width: 600px; margin: auto; padding: 20px; border: 1px solid #eee; border-radius: 10px;">
            
            <h2 style="text-align: center; color: #2c3e50;">
                Compte en attente de validation
            </h2>
            <hr style="border: none; border-top: 2px solid #28a745; width: 80%; margin: 20px auto;" />

            <p>Bonjour <b>{user_name}</b>,</p>
            <p>
                Merci pour votre inscription sur <b>ToxiSafe</b>.<br>
                Votre compte de médecin est actuellement <b>en attente d’approbation</b> par un administrateur.
            </p>

            <p>
                Vous recevrez un email dès que votre compte aura été validé.
            </p>

            <p style="font-size: 12px; text-align: center; color: #888; margin-top: 40px;">
                Si vous avez des questions, contactez-nous à 
                <a href="mailto:support@toxisafe.com">support@toxisafe.com</a>.
            </p>
        </div>
    </body>
    </html>
    """

    msg = MIMEText(html_content, "html")
    msg["Subject"] = subject
    msg["From"] = formataddr((sender_name, sender_email))
    msg["To"] = user_email

    try:
        with smtplib.SMTP("smtp.gmail.com", 587) as server:
            server.starttls()
            server.login(sender_email, sender_password)
            server.sendmail(sender_email, user_email, msg.as_string())
        print("✅ Email d’attente d’approbation envoyé avec succès !")
    except Exception as e:
        print("❌ Erreur SMTP:", e)

def send_account_approved_email(email: str, name: str, role: str):
    sender_email = "cyrinemessaoud1010@gmail.com"
    sender_password = "fwtqnxpajbsvwoka"
    sender_name = "ToxiSafe"

    subject = "ToxiSafe - Votre compte a été approuvé ✅"

    html_content = f"""
    <html>
    <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
        <div style="max-width: 600px; margin: auto; padding: 20px; border: 1px solid #eee; border-radius: 10px;">
            <h2 style="color:#28a745;">Bonjour {name},</h2>
            <p>
                Félicitations 🎉 ! Votre compte <b>{role}</b> sur <b>ToxiSafe</b> vient d’être approuvé par l’administrateur.
            </p>
            <p>
                Vous pouvez maintenant vous connecter à votre espace personnel et profiter pleinement des fonctionnalités de la plateforme.
            </p>
            <p style="text-align:center; margin-top: 20px;">
                <a href="http://localhost:3000/login" 
                   style="background:#28a745; color:white; padding:10px 20px; text-decoration:none; border-radius:5px;">
                   Se connecter à ToxiSafe
                </a>
            </p>
            <p style="font-size: 12px; color:#888; margin-top: 30px;">
                Merci de votre confiance,<br>
                L’équipe ToxiSafe
            </p>
        </div>
    </body>
    </html>
    """

    msg = MIMEText(html_content, "html")
    msg["Subject"] = subject
    msg["From"] = formataddr((sender_name, sender_email))
    msg["To"] = email

    try:
        with smtplib.SMTP("smtp.gmail.com", 587) as server:
            server.starttls()
            server.login(sender_email, sender_password)
            server.sendmail(sender_email, email, msg.as_string())
        print(f"✅ Email d’approbation envoyé à {email}")
    except Exception as e:
        print(f"❌ Erreur SMTP lors de l’envoi de l’email d’approbation : {e}")

# ─── Pydantic Schemas ──────────────────────────────
class AskRequest(BaseModel):
    pictogram: str
    question: str

class MessageSchema(BaseModel):
    utilisateur: str
    pictogramme: str
    contenu: str
    date: str
    etat: str
    numero: str
    reponse: Optional[str] = ""
    medecin: str

class UpdateEtatRequest(BaseModel):
    date: str
    etat: str
    reponse: str = ""

class RegisterRequest(BaseModel):
    nom: str
    email: str
    password: str
    role: str
    numero: Optional[str] = None
    address: str | None = None        # 🏠 Pour salarié
    specialite: str | None = None     # 🧬 Pour médecin
    cin: Optional[str] = None  

class ProduitRequest(BaseModel):
    nom: str
    reference: Optional[str] = None
    pictogrammes: Optional[str] = None
    risques: Optional[str] = None
    conseils: Optional[str] = None
    fds_path: Optional[str] = None

class FDSRequest(BaseModel):
    produit_id: int
    fabricant: Optional[str] = None
    fichier_pdf: Optional[str] = None
    informations_supplementaires: Optional[str] = None

class LoginRequest(BaseModel):
    email: str
    password: str
    telephone: Optional[str] = None

# ─── Utilitaires ───────────────────────────────────
def extraire_risques(text: str, language: str = "Français") -> str:
    if language.lower() == "english":
        parts = re.split(r"\bAdvice\b", text, flags=re.IGNORECASE)
        risques_bruts = re.sub(r'(?mi)^(?:#+\s*)?(?:Risk|Danger)?:?', "", parts[0]).strip()
    else:
        parts = re.split(r"\bConseils?:", text, flags=re.IGNORECASE)
        risques_bruts = re.sub(r'(?mi)^(?:#+\s*)?(?:Risque|Danger)?:?', "", parts[0]).strip()

    # reste identique
    def extraire_phrases(s: str):
        return [p.strip().rstrip(".;") for p in re.split(r'(?<=[.!?;])\s+', s) if p.strip()]

    def nettoyer_et_dedoubler(phs: List[str]):
        uniques, vues = [], []
        for phr in phs:
            norm = unicodedata.normalize("NFKD", phr)
            norm = re.sub(r"[^\w\s]", "", norm).lower()
            tokens = set(t.rstrip("s") if len(t) > 3 else t for t in norm.split())
            if tokens and not any(tokens.issubset(v) for v in vues):
                uniques.append(phr)
                vues.append(tokens)
        return uniques

    phrases = extraire_phrases(risques_bruts)
    risques = nettoyer_et_dedoubler(phrases)
    if risques:
        return "Attention :\n" + "\n".join(risques) if language.lower() != "english" else "Warning:\n" + "\n".join(risques)
    return "Aucun risque détecté." if language.lower() != "english" else "No risks detected."


def normalize_role(role: str) -> str:
    role = role.lower()
    role = ''.join(c for c in unicodedata.normalize('NFD', role) if unicodedata.category(c) != 'Mn')
    return role

def generer_risques_conseils(pictogrammes: str, language: str = "Français"):
    global _pipe
    if _pipe is None:
        raise RuntimeError("Pipeline NLP non initialisé. Vérifie que le modèle est chargé.")
    
    if language.lower() == "english":
        # Prompt très explicite pour l'anglais
        question = (
            f"Answer in English. Pictogram: {pictogrammes}. "
            "Provide the risks and advice clearly and concisely."
        )
    else:
        # Prompt très explicite pour le français
        question = (
            f"Répondre en français. Pictogramme: {pictogrammes}. "
            "Donner clairement les risques et conseils."
        )

    result = _pipe(question, max_length=512)[0]['generated_text']
    # Séparer risques et conseils selon la langue
    split_word = "Conseils:" if language.lower() != "english" else "Advice:"
    if split_word in result:
        return result.split(split_word)
    return (result, "")

def calcul_niveau_danger(pictogrammes: str) -> str:
    mapping = {
        "Explosif": "Élevé",
        "Inflammable": "Moyen",
        "Corrosif": "Élevé",
        "Toxique": "Élevé",
        "Irritant": "Faible",
        "Santé": "Moyen"
    }
    for key, val in mapping.items():
        if key.lower() in pictogrammes.lower():
            return val
    return "Indéterminé"

def creer_pdf(nom: str, risques: str, conseils: str) -> str:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Arial", size=12)
    pdf.multi_cell(0, 10, f"Nom: {nom}\n\nRisques:\n{risques}\n\nConseils:\n{conseils}")
    filename = f"{PDF_DIR}/{nom.replace(' ', '_')}_{int(datetime.utcnow().timestamp())}.pdf"
    pdf.output(filename)
    return str(filename)

# ─── Génération FDS depuis JSON ────────────────────
def generate_all_fds_from_json():
    db = SessionLocal()
    try:
        if not DATA_JSON.exists():
            print(f"⚠️ Fichier JSON non trouvé : {DATA_JSON}")
            return
        with open(DATA_JSON, "r", encoding="utf-8") as f:
            produits_json = json.load(f)
        for prod in produits_json:
            nom = prod.get("nom")
            reference = prod.get("reference")
            pictogrammes = prod.get("pictogrammes", "")
            try:
                risques, conseils = generer_risques_conseils(pictogrammes)
            except RuntimeError:
                risques, conseils = "Aucun risque détecté", "Aucun conseil disponible"
            niveau = calcul_niveau_danger(pictogrammes)
            pdf_path = creer_pdf(nom, risques, conseils)
            existing = db.query(ProduitChimique).filter_by(reference=reference).first()
            if existing:
                existing.nom = nom
                existing.pictogrammes = pictogrammes
                existing.risques = risques
                existing.conseils = conseils
                existing.niveau_danger = niveau
                existing.fds_path = pdf_path
            else:
                existing = ProduitChimique(
                    nom=nom,
                    reference=reference,
                    pictogrammes=pictogrammes,
                    risques=risques,
                    conseils=conseils,
                    niveau_danger=niveau,
                    fds_path=pdf_path
                )
                db.add(existing)
            db.commit()
            db.refresh(existing)
            fds_entry = FDS(
                produit_id=existing.id,
                fichier_pdf=pdf_path,
                risques=risques,
                conseils=conseils,
                niveau_danger=niveau
            )
            db.add(fds_entry)
            db.commit()
            print(f"✅ FDS générée pour {nom}")
    finally:
        db.close()


# ─── Login / Register ──────────────────────────────

import bcrypt
from fastapi import HTTPException

@app.post("/login")
def login(data: LoginRequest, db: Session = Depends(get_db)):
    # --- ADMIN (non haché, fixe) ---
    if data.email == "admin@toxisafe.com" and data.password == "admin123":
        return {"role": "admin", "name": "Admin"}

    # --- SALARIÉ ---
    user = db.query(Salarie).filter(Salarie.email == data.email).first()
    if user and bcrypt.checkpw(data.password.encode("utf-8"), user.password.encode("utf-8")):
        if data.telephone and user.numero != data.telephone:
            raise HTTPException(status_code=401, detail="Téléphone incorrect")

        if not getattr(user, "is_active", False):
            raise HTTPException(status_code=403, detail="Veuillez valider votre email avant de vous connecter")

        if not getattr(user, "is_approved", False):
            raise HTTPException(status_code=403, detail="Compte en attente de validation")

        return {"role": "salarié", "name": user.nom, "email": user.email}

    # --- MÉDECIN ---
    user = db.query(Medecin).filter(Medecin.email == data.email).first()
    if user and bcrypt.checkpw(data.password.encode("utf-8"), user.password.encode("utf-8")):
        if not getattr(user, "is_active", False):
            raise HTTPException(status_code=403, detail="Veuillez valider votre email avant de vous connecter")

        if not getattr(user, "is_approved", False):
            raise HTTPException(status_code=403, detail="Compte en attente de validation")

        return {"role": "médecin", "name": user.nom, "email": user.email}

    # --- ÉCHEC ---
    raise HTTPException(status_code=401, detail="Identifiants incorrects")

import uuid
import re
from fastapi import HTTPException

import bcrypt

@app.post("/register")
def register_user(data: RegisterRequest, db: Session = Depends(get_db)):
    # Vérifier si email déjà pris
    existing_user = (
        db.query(Salarie).filter(Salarie.email == data.email).first()
        or db.query(Medecin).filter(Medecin.email == data.email).first()
    )
    if existing_user:
        raise HTTPException(status_code=400, detail="Cet email est déjà utilisé")

    role = normalize_role(data.role)
    otp = generate_otp()  # OTP à 6 chiffres

    # --- HASH DU MOT DE PASSE ---
    password_bytes = data.password.encode("utf-8")[:72]  # bcrypt limite à 72 bytes
    hashed_password = bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("utf-8")

    # 🧑‍🏭 Cas SALARIÉ
    if role == "salarie":
        if not data.numero or data.numero.strip() == "":
            raise HTTPException(status_code=400, detail="Le numéro est obligatoire pour les salariés")
        if not data.address or data.address.strip() == "":
            raise HTTPException(status_code=400, detail="L’adresse est obligatoire pour les salariés")

        user = Salarie(
            nom=data.nom,
            email=data.email,
            password=hashed_password,  # <-- ICI changement
            numero=data.numero,
            address=data.address,
            is_active=False,
            is_approved=True,
            validation_token=otp
        )
        db.add(user)

        try:
            send_validation_email(user.email, user.nom, role, otp)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Erreur envoi email : {e}")

        message = "Inscription réussie. Un mail de validation vous a été envoyé pour activer votre compte."

    # 👨‍⚕️ Cas MÉDECIN
    elif role == "medecin":
        if not data.specialite or data.specialite.strip() == "":
            raise HTTPException(status_code=400, detail="La spécialité est obligatoire pour les médecins")
        if not data.address or data.address.strip() == "":
            raise HTTPException(status_code=400, detail="L’adresse est obligatoire pour les médecins")
        if not data.cin or data.cin.strip() == "":
            raise HTTPException(status_code=400, detail="Le CIN est obligatoire pour les médecins")

        user = Medecin(
            nom=data.nom,
            email=data.email,
            password=hashed_password,  # <-- ICI changement
            numero=data.numero,
            cin=data.cin,
            specialite=data.specialite,
            address=data.address,
            is_active=False,
            is_approved=False,
            validation_token=None
        )
        db.add(user)

        try:
            send_admin_pending_email(user.email, user.nom)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Erreur envoi email : {e}")

        message = "Inscription réussie. Votre compte est en attente de validation par un administrateur."

    else:
        raise HTTPException(status_code=400, detail="Rôle invalide")

    db.commit()
    db.refresh(user)

    return {"status": "ok", "message": message}

from fastapi.responses import HTMLResponse

@app.get("/activate/{token}", response_class=HTMLResponse)
def activate_account(token: str, db: Session = Depends(get_db)):
    user = db.query(Salarie).filter(Salarie.validation_token == token).first() \
        or db.query(Medecin).filter(Medecin.validation_token == token).first()

    if not user:
        return HTMLResponse(
            "<h2 style='color:red; text-align:center;'>❌ Lien d’activation invalide ou expiré.</h2>",
            status_code=400
        )

    user.is_active = True
    user.validation_token = None
    db.commit()

    # ✅ HTML avec message et fermeture automatique
    html = """
    <html>
      <head>
        <meta charset="UTF-8">
        <title>Activation réussie</title>
      </head>
      <body style="text-align:center; font-family:Arial; margin-top:50px;">
        <h2 style="color:green;">✅ Votre compte a été activé avec succès !</h2>
        <p>Vous pouvez fermer cette page.</p>

        <script>
          // 🟢 Envoie un message à la fenêtre Flutter ouverte
          if (window.opener) {
            window.opener.postMessage("activation_success", "*");
            window.close(); // 🔒 ferme la page d’activation
          } else {
            // Si la page a été ouverte dans le même onglet
            setTimeout(() => {
              window.location.href = "http://172.20.10.2:8080/#/login";
            }, 1500);
          }
        </script>
      </body>
    </html>
    """
    return HTMLResponse(content=html, status_code=200)


from pydantic import BaseModel

class OTPRequest(BaseModel):
    otp: str

@app.post("/verify-otp")
def verify_otp(request: OTPRequest, db: Session = Depends(get_db)):
    otp = request.otp
    user = db.query(Salarie).filter(Salarie.validation_token == otp).first() \
        or db.query(Medecin).filter(Medecin.validation_token == otp).first()
    
    if not user:
        return {"success": False, "message": "Code OTP invalide ❌"}
    
    user.is_active = True
    user.validation_token = None
    db.commit()
    
    return {"success": True, "message": "✅ Compte activé avec succès"}



# --- stockage temporaire des codes de réinitialisation
RESET_CODES = {}
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

def send_email(to_email: str, code: str):
    # Configuration
    smtp_server = "smtp.gmail.com"
    smtp_port = 587
    sender_email = "ton.email@gmail.com"  # Remplace par ton email
    sender_password = "ton_mot_de_passe_app"  # Mot de passe application Gmail

    # Création du message
    msg = MIMEMultipart()
    msg['From'] = sender_email
    msg['To'] = to_email
    msg['Subject'] = "Code de réinitialisation de mot de passe"

    body = f"Votre code de réinitialisation est : {code}"
    msg.attach(MIMEText(body, 'plain'))

    # Envoi de l'email
    try:
        server = smtplib.SMTP(smtp_server, smtp_port)
        server.starttls()
        server.login(sender_email, sender_password)
        server.send_message(msg)
        server.quit()
        print(f"Email envoyé à {to_email}")
    except Exception as e:
        print(f"Erreur lors de l'envoi de l'email : {e}")

# --- Schémas Pydantic
class ForgotPasswordRequest(BaseModel):
    input: str  # email ou téléphone

class VerifyCodeRequest(BaseModel):
    input: str
    code: str

class ResetPasswordRequest(BaseModel):
    input: str
    new_password: str

def send_reset_password_email(user_email: str, user_name: str, otp: str):
    sender_email = "cyrinemessaoud1010@gmail.com"
    sender_password = "fwtqnxpajbsvwoka"
    sender_name = "ToxiSafe"

    subject = "Réinitialisation de votre mot de passe ToxiSafe"

    html_content = f"""
    <html>
    <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
        <div style="max-width: 600px; margin: auto; padding: 20px; border: 1px solid #eee; border-radius: 10px;">
            <h2 style="text-align: center; color: #2c3e50;">Réinitialisation du mot de passe</h2>
            <hr style="border: none; border-top: 2px solid #28a745; width: 80%; margin: 20px auto;" />
            <p>Bonjour <b>{user_name}</b>,</p>
            <p>Vous avez demandé la réinitialisation de votre mot de passe sur <b>ToxiSafe</b>.</p>
            <p><b>Voici votre code de vérification :</b></p>
            <h1 style="background:#f4f4f4; padding: 10px; border-radius: 5px; text-align:center; letter-spacing: 3px; color:#28a745;">
                {otp}
            </h1>
            <p style="font-size: 12px; text-align: center; color: #888; margin-top: 30px;">
                Si vous n’êtes pas à l’origine de cette demande, ignorez simplement cet email.
            </p>
        </div>
    </body>
    </html>
    """

    msg = MIMEText(html_content, "html")
    msg["Subject"] = subject
    msg["From"] = formataddr((sender_name, sender_email))
    msg["To"] = user_email

    try:
        with smtplib.SMTP("smtp.gmail.com", 587) as server:
            server.starttls()
            server.login(sender_email, sender_password)
            server.sendmail(sender_email, user_email, msg.as_string())
        print("✅ Email de réinitialisation envoyé avec succès !")
    except Exception as e:
        print("❌ Erreur SMTP:", e)


# --- Étape 1 : envoi du code (par email ou téléphone)
@app.post("/forgot-password")
async def forgot_password(data: ForgotPasswordRequest, db: Session = Depends(get_db)):
    # Recherche utilisateur par email ou téléphone dans les deux tables
    user = db.query(Salarie).filter(
        (Salarie.email == data.input) | (Salarie.numero == data.input)
    ).first()

    user_type = "salarie"

    if not user:
        user = db.query(Medecin).filter(
            (Medecin.email == data.input) | (Medecin.numero == data.input)
        ).first()
        user_type = "medecin"

    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable")

    # Générer un code aléatoire
    code = ''.join(random.choices(string.digits, k=6))
    RESET_CODES[user.email] = code

    # 🔹 (Ici tu pourrais envoyer le code par email ou SMS)
    send_reset_password_email(user.email, user.nom, code)  # ici user.nom ou user.name selon ton modèle

    return {"message": "Code envoyé avec succès"}

# --- Étape 2 : vérification du code reçu
@app.post("/verify-code")
async def verify_code(data: VerifyCodeRequest, db: Session = Depends(get_db)):
    # Trouver utilisateur (salarié ou médecin)
    user = db.query(Salarie).filter(
        (Salarie.email == data.input) | (Salarie.numero == data.input)
    ).first()

    if not user:
        user = db.query(Medecin).filter(
            (Medecin.email == data.input) | (Medecin.numero == data.input)
        ).first()

    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable")

    # Vérifier le code
    if RESET_CODES.get(user.email) != data.code:
        raise HTTPException(status_code=400, detail="Code invalide")

    return {"message": "Code vérifié avec succès"}

# --- Étape 3 : création du nouveau mot de passe
@app.post("/reset-password")
async def reset_password(data: ResetPasswordRequest, db: Session = Depends(get_db)):
    # Trouver utilisateur (salarié ou médecin)
    user = db.query(Salarie).filter(
        (Salarie.email == data.input) | (Salarie.numero == data.input)
    ).first()

    if not user:
        user = db.query(Medecin).filter(
            (Medecin.email == data.input) | (Medecin.numero == data.input)
        ).first()

    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable")

    # Vérifier si un code a été généré
    if user.email not in RESET_CODES:
        raise HTTPException(status_code=400, detail="Aucun code actif pour cet utilisateur")

    # Mettre à jour le mot de passe
    user.password = data.new_password
    db.commit()

    # Supprimer le code utilisé
    RESET_CODES.pop(user.email, None)

    return {"message": "Mot de passe réinitialisé avec succès"}

# ─── Pages HTML (scan / chatbot) ────────────────────
@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/scan")

@app.get("/scan", response_class=HTMLResponse)
async def scan_page(request: Request):
    return templates.TemplateResponse("safety/scan.html", {"request": request})

@app.get("/chatbot", response_class=HTMLResponse)
async def chatbot_page(request: Request):
    return templates.TemplateResponse("safety/chatbot.html", {"request": request})

from fastapi import Query
@app.post("/scan")
async def scan(
    image: UploadFile = File(...),
    language: str = Query("Français")
):
    content = await image.read()
    try:
        pil_img = Image.open(BytesIO(content)).convert("RGB")
    except:
        raise HTTPException(status_code=400, detail="Fichier image invalide")

    from fastapi_model.safety.detector import detect_pictogram
    pictos = await run_in_threadpool(detect_pictogram, pil_img)

    # ✅ Vérifier si la détection retourne une liste
    if not pictos or not isinstance(pictos, list):
        raise HTTPException(status_code=400, detail="Aucun pictogramme détecté")

    from fastapi_model.nlp import ask_model

    results = []
    noms_vus = set()  # pour éviter les doublons

    for picto in pictos:
        if "name" not in picto:
            continue

        nom = picto["name"]

        # ✅ Ne pas répéter si déjà vu
        if nom in noms_vus:
            continue
        noms_vus.add(nom)

        # Construire la question selon la langue
        if language == "English":
            question = f"What are the risks and advice for {nom}?"
        else:
            question = f"Quels sont les risques et les conseils de {nom} ?"

        texte = ask_model(nom, question, language=language)
        risques = extraire_risques(texte, language)

        results.append({
            "pictogramme": nom,
            "confiance": picto.get("confidence", None),
            "risques": risques
        })

    if not results:
        raise HTTPException(status_code=400, detail="Aucun pictogramme valide détecté")

    return JSONResponse(content={"resultats": results})


# ─── Chat / ask endpoint (utilise ton modèle fine-tuné ou OpenAI) ─

from fastapi_model.nlp import ask_model



current_pictograms: List[str] = []
chat_history: List[dict] = []


@app.post("/ask")
async def ask(req: AskRequest):
    global current_pictograms, chat_history
    # Normaliser pictogram (string "a,b" ou liste)
    if isinstance(req.pictogram, str):
        pictograms = [p.strip() for p in req.pictogram.split(",") if p.strip()]
    elif isinstance(req.pictogram, list):
        pictograms = req.pictogram
    else:
        pictograms = []

    if not pictograms:
        raise HTTPException(status_code=400, detail="Aucun pictogramme spécifié")

    # Si pictogrammes changent => nouvelle conversation
    if pictograms != current_pictograms or not chat_history:
        current_pictograms = pictograms

        # Construire contexte système
        chat_history = [
            {"role": "system", "content": f"Pictogrammes: {', '.join(current_pictograms)}"},
            {"role": "system", "content": "Réponds toujours de manière complète et détaillée, sans interrompre ta réponse."},
        ]

        # --- PREMIÈRE QUESTION: utiliser le modèle fine-tuné ask_model ---
        # Pour chaque pictogramme on récupère la réponse du modèle fine-tuné
        all_answers = []
        for picto in pictograms:
            raw_answer = ask_model(picto, req.question)
            all_answers.append(f"**{picto}** : {raw_answer}")

        combined_answer = "\n\n".join(all_answers)

        # On ajoute user + assistant (fine-tuned) au chat_history pour servir de base à GPT ensuite
        chat_history.append({"role": "user", "content": req.question})
        chat_history.append({"role": "assistant", "content": combined_answer})

        return JSONResponse(content={"answer": combined_answer})

    # --- QUESTIONS SUIVANTES: passer par GPT en conservant chat_history ---
    # Ajouter la question courante de l'utilisateur au contexte
    chat_history.append({"role": "user", "content": req.question})

    # Si client OpenAI configuré, on appelle GPT avec le contexte
    if client:
        try:
            res = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=chat_history,
                temperature=0.2,
                max_tokens=1000
            )
            llm_answer = res.choices[0].message.content.strip()
        except Exception as e:
            # En cas d'erreur OpenAI, fallback vers ask_model (par pictogramme)
            all_answers = []
            for picto in pictograms:
                raw_answer = ask_model(picto, req.question)
                all_answers.append(f"**{picto}** : {raw_answer}")
            llm_answer = "\n\n".join(all_answers)
    else:
        # Pas de client OpenAI : fallback vers ask_model (par pictogramme)
        all_answers = []
        for picto in pictograms:
            raw_answer = ask_model(picto, req.question)
            all_answers.append(f"**{picto}** : {raw_answer}")
        llm_answer = "\n\n".join(all_answers)

    # Ajouter la réponse LLM au chat_history et renvoyer
    chat_history.append({"role": "assistant", "content": llm_answer})
    return JSONResponse(content={"answer": llm_answer})

# ─── Messages endpoints ────────────────────────────


@app.post("/save_message")
def save_message(message: MessageSchema, db: Session = Depends(get_db)):
    """
    Enregistre ou met à jour un message de conversation complet
    pour un utilisateur donné et un pictogramme.
    Évite les doublons pour le pictogramme et pour les messages.
    """
    existing = (
        db.query(MessageDB)
        .filter(
            MessageDB.utilisateur == message.utilisateur,
            MessageDB.pictogramme == message.pictogramme,
            MessageDB.etat == "en attente"
        )
        .order_by(MessageDB.date.desc())
        .first()
    )

    contenu_new = message.contenu.strip()

    # 🔹 Titre dynamique pour le médecin
    titre = f"Consultation de pictogramme : {message.pictogramme} par {message.utilisateur}"

    # ✅ Si le contenu est juste le pictogramme → éviter doublons
    if contenu_new.lower() == message.pictogramme.strip().lower():
        if existing:
            return {"status": "ok", "message": "Message déjà présent (pictogramme existant)"}
        else:
            msg = MessageDB(**message.dict(), titre=titre)
            db.add(msg)
            db.commit()
            return {
                "status": "ok",
                "message": "Nouveau pictogramme ajouté à la liste d’attente",
                "titre": titre,
            }

    # ✅ Pour les vrais messages : on ajoute seulement si pas déjà présent
    if existing:
        if contenu_new not in existing.contenu:
            existing.contenu += "\n\n" + contenu_new
            existing.date = datetime.now()
            db.commit()
            db.refresh(existing)
            return {
                "status": "ok",
                "message": "Conversation mise à jour",
                "titre": existing.titre or titre,
            }
        else:
            return {"status": "ok", "message": "Message déjà présent dans la conversation"}
    else:
        # Nouvelle conversation complète
        msg = MessageDB(**message.dict(), titre=titre)
        db.add(msg)
        db.commit()
        return {"status": "ok", "message": "Nouvelle conversation enregistrée", "titre": titre}


from fastapi import Query

@app.get("/messages")
def get_messages(medecin: str = None, db: Session = Depends(get_db)):
    query = db.query(MessageDB)
    if medecin:
        query = query.filter(MessageDB.medecin == medecin)
    msgs = query.all()
    return [
        {
            "id": m.id,
            "utilisateur": m.utilisateur,
            "pictogramme": m.pictogramme,
            "titre": m.titre or f"Consultation de pictogramme : {m.pictogramme} par {m.utilisateur}",
            "contenu": m.contenu,
            "date": m.date,
            "etat": m.etat,
            "numero": m.numero,
            "reponse": m.reponse,
            "medecin": m.medecin
        }
        for m in msgs
    ]

@app.post("/update_message")
def update_message(req: UpdateEtatRequest, db: Session = Depends(get_db)):
    msg = db.query(MessageDB).filter(MessageDB.date == req.date).first()
    if not msg:
        raise HTTPException(status_code=404, detail="Message non trouvé")
    msg.etat = req.etat
    msg.reponse = req.reponse
    db.commit()
    return {"status": "ok", "message": "Mis à jour"}

@app.delete("/delete_message/{message_id}")
def delete_message(message_id: int, db: Session = Depends(get_db)):
    msg = db.query(MessageDB).filter(MessageDB.id == message_id).first()
    if not msg:
        raise HTTPException(status_code=404, detail="Message non trouvé")
    
    db.delete(msg)
    db.commit()
    
    return {"status": "ok", "message": "Message supprimé avec succès"}

from fastapi import FastAPI, Request, HTTPException, Depends
from sqlalchemy.orm import Session
from datetime import datetime
from twilio.twiml.messaging_response import MessagingResponse
from .db import get_db

@app.post("/mark_whatsapp_replied")
def mark_whatsapp_replied(numero: str, db: Session = Depends(get_db)):
    msg = (
        db.query(MessageDB)
        .filter(MessageDB.numero == numero, MessageDB.etat == "en attente")
        .order_by(MessageDB.date.desc())
        .first()
    )
    if not msg:
        raise HTTPException(status_code=404, detail="Message non trouvé")
    msg.etat = "traité"
    db.commit()
    return {"status": "ok", "message": "Message marqué comme traité"}

@app.post("/webhook/whatsapp")
async def whatsapp_webhook(request: Request, db: Session = Depends(get_db)):
    """
    Réception des réponses WhatsApp via Twilio.
    Met à jour le message correspondant comme 'traité'.
    """
    # Récupérer les données du formulaire Twilio
    form = await request.form()
    from_number = form.get("From")
    reponse = form.get("Body")

    if not from_number or not reponse:
        raise HTTPException(status_code=400, detail="Requête WhatsApp invalide")

    # Nettoyer le numéro Twilio ("whatsapp:+216XXXXXXXX" → "+216XXXXXXXX")
    from_number = from_number.replace("whatsapp:", "").strip()
    reponse = reponse.strip()

    # Chercher le dernier message "en attente" pour ce numéro
    msg = (
        db.query(MessageDB)
        .filter(MessageDB.numero == from_number, MessageDB.etat == "en attente")
        .order_by(MessageDB.date.desc())
        .first()
    )

    if not msg:
        # Aucun message en attente pour ce numéro
        resp = MessagingResponse()
        resp.message("⚠️ Aucun message en attente à traiter pour ce numéro.")
        return str(resp)

    # Mettre à jour le message
    msg.reponse = reponse
    msg.etat = "traité"
    msg.date = datetime.now()
    db.commit()

    # Réponse automatique au médecin
    resp = MessagingResponse()
    resp.message("✅ Merci docteur, votre réponse a été enregistrée.")
    return str(resp)

# ─── Admin endpoints ───────────────────────────────

router = APIRouter()

# ─── Médecins en attente ───────────────────────────────
@app.get("/admin/medecins")
def all_medecins(db: Session = Depends(get_db)):
    medecins = db.query(Medecin).all()
    return {
        "medecins": [
            {
                "id": m.id,
                "nom": m.nom,
                "email": m.email,
                "numero": m.numero,
                "address": m.address,
                "specialite": m.specialite,
                "cin": m.cin,
                "active": m.is_active
            } for m in medecins
        ]
    }

@app.get("/admin/salaries")
def all_salaries(db: Session = Depends(get_db)):
    salaries = db.query(Salarie).all()
    return {
        "salaries": [
            {
                "id": s.id,
                "nom": s.nom,
                "email": s.email,
                "numero": s.numero,
                "address": s.address,
                "active": s.is_active
            } for s in salaries
        ]
    }


@app.get("/admin/pending")
def get_pending_users(db: Session = Depends(get_db)):
    medecins = db.query(Medecin).filter(Medecin.is_approved == False).all()
    return {
        "medecins": [
            {
                "id": m.id,
                "nom": m.nom,
                "email": m.email,
                "numero": m.numero,
                "address": m.address,
                "specialite": m.specialite,
                "cin": m.cin,  # 👈 AJOUT ICI
                "date_inscription": m.date_inscription.strftime("%Y-%m-%d") if hasattr(m, "date_inscription") else None,
                "active": m.is_active
            }
            for m in medecins
        ]
    }

# ─── Derniers inscrits ───────────────────────────────
@app.get("/admin/recent_users")
def recent_users(db: Session = Depends(get_db)):
    recent_salaries = db.query(Salarie).order_by(Salarie.id.desc()).limit(5).all()
    recent_medecins = db.query(Medecin).order_by(Medecin.id.desc()).limit(5).all()

    return {
        "salaries": [
            {
                "id": s.id,
                "nom": s.nom,
                "email": s.email,
                "numero": s.numero,
                "address": s.address,
            }
            for s in recent_salaries
        ],
        "medecins": [
            {
                "id": m.id,
                "nom": m.nom,
                "email": m.email,
                "numero": m.numero,
                "address": m.address,
                "specialite": m.specialite,
                "cin": m.cin,
            }
            for m in recent_medecins
        ]
    }

# ─── Supprimer un utilisateur ───────────────────────────────
@app.delete("/admin/delete/{role}/{id}")
def delete_user(role: str, id: int, db: Session = Depends(get_db)):
    if role == "salarie":
        user = db.query(Salarie).filter(Salarie.id == id).first()
    elif role == "medecin":
        user = db.query(Medecin).filter(Medecin.id == id).first()
    else:
        raise HTTPException(status_code=400, detail="Rôle invalide")

    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable")

    db.delete(user)
    db.commit()
    return {"status": "ok", "message": f"{role.capitalize()} supprimé avec succès"}

# ─── Statistiques ───────────────────────────────
@app.get("/admin/stats")
def get_admin_stats(db: Session = Depends(get_db)):
    total_salaries = db.query(Salarie).count()
    total_medecins = db.query(Medecin).count()
    pending_salaries = db.query(Salarie).filter(Salarie.is_approved == False).count()
    pending_medecins = db.query(Medecin).filter(Medecin.is_approved == False).count()
    active_salaries = db.query(Salarie).filter(Salarie.is_active == True).count()
    active_medecins = db.query(Medecin).filter(Medecin.is_active == True).count()

    return {
        "salaries": {
            "total": total_salaries,
            "pending": pending_salaries,
            "active": active_salaries
        },
        "medecins": {
            "total": total_medecins,
            "pending": pending_medecins,
            "active": active_medecins
        }
    }

@app.post("/admin/approve/{role}/{id}")
def approve_user(role: str, id: int, db: Session = Depends(get_db)):
    # 🔹 Récupération de l’utilisateur selon le rôle
    if role == "salarie":
        user = db.query(Salarie).filter(Salarie.id == id).first()
    elif role == "medecin":
        user = db.query(Medecin).filter(Medecin.id == id).first()
    else:
        raise HTTPException(status_code=400, detail="Rôle invalide")

    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable")

    # 🔹 Marquer l’utilisateur comme approuvé
    user.is_approved = True
    user.is_active = True 
    db.commit()

    # 🔹 Si c’est un médecin → lui envoyer un mail d’approbation
    if role == "medecin":
        try:
            send_validation_email(
                user_email=user.email,
                user_name=user.nom,
                role="Médecin approuvé",
                otp="Votre compte ToxiSafe a été validé ✅"
            )
            print(f"📧 Email de validation envoyé à {user.email}")
        except Exception as e:
            print(f"❌ Erreur d’envoi de mail : {e}")

    return {"status": "ok", "message": f"{role.capitalize()} approuvé avec succès"}

import bcrypt

@app.post("/admin/add_user")
def add_user(
    data: dict = Body(...),
    db: Session = Depends(get_db)
):
    role = data.get("role")
    if role not in ["salarie", "medecin"]:
        raise HTTPException(status_code=400, detail="Rôle invalide")

    required_fields = ["nom", "email", "password"]
    for field in required_fields:
        if field not in data or not data[field]:
            raise HTTPException(status_code=400, detail=f"Champ {field} manquant")

    existing = (
        db.query(Salarie if role == "salarie" else Medecin)
        .filter_by(email=data["email"])
        .first()
    )
    if existing:
        raise HTTPException(status_code=400, detail="Email déjà utilisé")

    # --- Hash du mot de passe ---
    password_bytes = data["password"].encode("utf-8")[:72]  # tronquer à 72 bytes
    hashed_password = bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("utf-8")

    if role == "salarie":
        user = Salarie(
            nom=data.get("nom"),
            email=data.get("email"),
            numero=data.get("numero"),
            address=data.get("address"),
            password=hashed_password,
            is_approved=True,
            is_active=True
        )
    else:
        user = Medecin(
            nom=data.get("nom"),
            email=data.get("email"),
            numero=data.get("numero"),
            address=data.get("address"),
            specialite=data.get("specialite"),
            cin=data.get("cin"),
            password=hashed_password,
            is_approved=True,
            is_active=True
        )

    db.add(user)
    db.commit()
    db.refresh(user)

    return {"status": "ok", "message": f"{role.capitalize()} créé avec succès", "id": user.id}

@app.put("/admin/edit/{role}/{user_id}")
def edit_user(role: str, user_id: int, data: dict = Body(...), db: Session = Depends(get_db)):
    if role == "salarie":
        user = db.query(Salarie).filter(Salarie.id == user_id).first()
    elif role == "medecin":
        user = db.query(Medecin).filter(Medecin.id == user_id).first()
    else:
        raise HTTPException(status_code=400, detail="Rôle invalide")

    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable")

    # 🟢 On garde l'ancien mot de passe haché
    old_password = user.password

    # Met à jour les autres champs SANS toucher au mot de passe
    for key, value in data.items():
        if key != "password" and hasattr(user, key):
            setattr(user, key, value)

    # 🟢 On remet l'ancien mot de passe inchangé
    user.password = old_password

    db.commit()
    db.refresh(user)
    return {"message": f"{role.capitalize()} mis à jour avec succès"}

@app.get("/admin/search")
def search_users(query: str = "", db: Session = Depends(get_db)):
    if not query:
        return {"salaries": [], "medecins": []}

    salaries = (
        db.query(Salarie)
        .filter(Salarie.nom.ilike(f"%{query}%"))
        .all()
    )
    medecins = (
        db.query(Medecin)
        .filter(Medecin.nom.ilike(f"%{query}%"))
        .all()
    )

    return {
        "salaries": [
            {"id": s.id, "nom": s.nom, "email": s.email, "numero": s.numero, "address": s.address}
            for s in salaries
        ],
        "medecins": [
            {"id": m.id, "nom": m.nom, "email": m.email, "numero": m.numero, "specialite": m.specialite}
            for m in medecins
        ],
    }

from fastapi import FastAPI, HTTPException, Depends, Path

@app.put("/admin/edit/{role}/{user_id}")
def edit_user(
    role: str,
    user_id: int = Path(..., description="ID de l'utilisateur à modifier"),
    payload: dict = None,
    db: Session = Depends(get_db)
):
    if payload is None:
        raise HTTPException(status_code=400, detail="Payload requis")
    
    # Choisir le modèle selon le rôle
    if role == "medecin":
        model = Medecin
    elif role == "salarie":
        model = Salarie
    else:
        raise HTTPException(status_code=400, detail="Rôle invalide")

    user = db.query(model).filter(model.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail=f"{role} non trouvé")

    # Mettre à jour les champs existants
    for key, value in payload.items():
        if hasattr(user, key):
            setattr(user, key, value)
    
    db.commit()
    db.refresh(user)
    return {"message": f"{role} mis à jour avec succès", "user": {
        "id": user.id,
        "nom": getattr(user, "nom", ""),
        "email": getattr(user, "email", ""),
        "numero": getattr(user, "numero", ""),
        "address": getattr(user, "address", ""),
        "specialite": getattr(user, "specialite", ""),
        "cin": getattr(user, "cin", ""),
    }}

# ─── Medecins route simple via router ──────────────
router = APIRouter()

@router.get("/medecins")
def get_medecins(db: Session = Depends(get_db)):
    medecins = db.query(Medecin).all()
    return [{"id": m.id, "nom": m.nom, "email": m.email, "numero": m.numero} for m in medecins]

app.include_router(router, prefix="/api")

# ─── Produits & FDS endpoints ──────────────────────
@app.get("/produits")
def get_produits(db: Session = Depends(get_db)):
    produits = db.query(ProduitChimique).all()
    return [
        {
            "id": p.id,
            "nom": p.nom,
            "reference": p.reference,
            "pictogrammes": p.pictogrammes,
            "risques": p.risques,
            "conseils": p.conseils,
            "fds_path": p.fds_path
        } for p in produits
    ]

@app.post("/produits/add")
def add_produit(produit: ProduitRequest, db: Session = Depends(get_db)):
    if produit.reference:
        existing = db.query(ProduitChimique).filter_by(reference=produit.reference).first()
        if existing:
            # Option 1 : retourner un message d'erreur
            return {"status": "error", "message": f"Produit avec référence {produit.reference} existe déjà", "produit_id": existing.id}
            # Option 2 : mettre à jour le produit existant (décommenter si souhaité)
            # existing.nom = produit.nom
            # existing.pictogrammes = produit.pictogrammes
            # existing.risques = produit.risques
            # existing.conseils = produit.conseils
            # existing.fds_path = produit.fds_path
            # db.commit()
            # db.refresh(existing)
            # return {"status": "ok", "produit_id": existing.id}

    new_prod = ProduitChimique(
        nom=produit.nom,
        reference=produit.reference,
        pictogrammes=produit.pictogrammes,
        risques=produit.risques,
        conseils=produit.conseils,
        fds_path=produit.fds_path
    )
    db.add(new_prod)
    db.commit()
    db.refresh(new_prod)
    return {"status": "ok", "produit_id": new_prod.id}


@app.post("/fds/add")
def add_fds(fds: FDSRequest, db: Session = Depends(get_db)):
    produit = db.query(ProduitChimique).filter(ProduitChimique.id == fds.produit_id).first()
    if not produit:
        raise HTTPException(status_code=404, detail="Produit non trouvé")
    nouvelle_fds = FDS(
        produit_id=produit.id,
        fabricant=fds.fabricant,
        fichier_pdf=fds.fichier_pdf,
        informations_supplementaires=fds.informations_supplementaires
    )
    db.add(nouvelle_fds)
    db.commit()
    db.refresh(nouvelle_fds)
    return {"status": "ok", "fds_id": nouvelle_fds.id}

@app.get("/fds/{produit_id}")
def get_fds(produit_id: int, db: Session = Depends(get_db)):
    fds = db.query(FDS).filter(FDS.produit_id == produit_id).first()
    if not fds:
        raise HTTPException(status_code=404, detail="FDS non trouvée")
    return {
        "produit_id": fds.produit_id,
        "fabricant": fds.fabricant,
        "fichier_pdf": fds.fichier_pdf,
        "informations_supplementaires": fds.informations_supplementaires
    }

# Optional: download FDS file by path (if fds_path/fichier_pdf stored and accessible)
@app.get("/fds/download/{produit_id}")
def download_fds(produit_id: int, db: Session = Depends(get_db)):
    fds = db.query(FDS).filter(FDS.produit_id == produit_id).first()
    if not fds or not fds.fichier_pdf:
        raise HTTPException(status_code=404, detail="Fichier FDS non trouvé")
    # assume fichier_pdf is a relative path inside the project
    file_path = BASE_DIR / fds.fichier_pdf
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Fichier introuvable sur le serveur")
    return FileResponse(path=str(file_path), media_type="application/pdf", filename=file_path.name)

# ─── DB seeding helper (si tu as data/produits.json) ─
def seed_products_if_needed():
    data_file = BASE_DIR / "data" / "produits.json"
    db = SessionLocal()
    try:
        if data_file.exists():
            with open(data_file, "r", encoding="utf-8") as f:
                produits = json.load(f)
            for p in produits:
                ref = p.get("reference")
                if ref:
                    prod = db.query(ProduitChimique).filter_by(reference=ref).first()
                    if prod:
                        # Mise à jour si déjà existant
                        prod.nom = p.get("nom")
                        prod.pictogrammes = p.get("pictogrammes")
                        prod.risques = p.get("risques")
                        prod.conseils = p.get("conseils")
                        prod.fds_path = p.get("fds_path")
                    else:
                        # Création si n'existe pas
                        prod = ProduitChimique(
                            nom=p.get("nom"),
                            reference=ref,
                            pictogrammes=p.get("pictogrammes"),
                            risques=p.get("risques"),
                            conseils=p.get("conseils"),
                            fds_path=p.get("fds_path")
                        )
                        db.add(prod)
            db.commit()
            print("✅ Seed produits injectés ou mis à jour depuis data/produits.json")
    finally:
        db.close()



# ─── Fin du fichier main.py ────────────────────────
