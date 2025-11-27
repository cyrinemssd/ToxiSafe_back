from sqlalchemy import Column, Integer, String, DateTime, Enum, Text, Boolean, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime
import enum
from fastapi_model.db import Base  


# =========================
# Enum pour les rôles utilisateurs
# =========================
class RoleEnum(str, enum.Enum):
    salarié = "salarié"
    médecin = "médecin"


# =========================
# Table des utilisateurs
# =========================
class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    nom = Column(String(100), nullable=False)
    email = Column(String(150), unique=True, index=True, nullable=False)
    mot_de_passe = Column(String(200), nullable=False)
    role = Column(Enum(RoleEnum), nullable=False)
    numero = Column(String(20), nullable=True)

    messages = relationship("Message", back_populates="user")


# =========================
# Table des salariés
# =========================
class Salarie(Base):
    __tablename__ = "salaries"

    id = Column(Integer, primary_key=True, index=True)
    nom = Column(String(100), nullable=False)
    email = Column(String(150), unique=True, nullable=False)
    mot_de_passe = Column(String(200), nullable=False)
    numero = Column(String(20), nullable=True)
    is_approved = Column(Boolean, default=False)


# =========================
# Table des messages
# =========================
class Message(Base):
    __tablename__ = "messages"

    id = Column(Integer, primary_key=True, index=True)
    utilisateur_id = Column(Integer, ForeignKey("users.id"))  # 🔗 FK vers User
    pictogramme = Column(String(100), nullable=True)
    contenu = Column(Text, nullable=False)
    date = Column(DateTime, default=datetime.utcnow)
    etat = Column(String(50), default="en attente")
    numero = Column(String(20), nullable=True)
    reponse = Column(Text, default="")

    user = relationship("User", back_populates="messages")


# =========================
# Table des informations sur pictogrammes
# =========================
class PictogramInfo(Base):
    __tablename__ = "pictogram_info"
    
    id = Column(Integer, primary_key=True, index=True)
    pictogramme = Column(String(100), nullable=False)
    type_info = Column(String(50))   # hazard_description, safety_advice, full_hazard_info
    langue = Column(String(10))      # fr / en
    code = Column(String(10))        # H290, H314...
    contenu = Column(Text)
