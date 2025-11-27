from sqlalchemy import create_engine, Column, Integer, String, Boolean
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

# SQLite: crée un fichier local "toxisafe.db"
DATABASE_URL = "sqlite:///./toxisafe.db"

# Création du moteur SQLAlchemy
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})

# Création de la session
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Base ORM
Base = declarative_base()


# -------------------------
# Tables
# -------------------------
class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, nullable=False)
    email = Column(String, nullable=False, unique=True)
    password = Column(String, nullable=False)
    phone = Column(String)
    role = Column(String)  # 'medecin' ou 'salarie'
    is_approved = Column(Boolean, default=False)


class Salarie(Base):
    __tablename__ = "salaries"

    id = Column(Integer, primary_key=True, index=True)
    nom = Column(String, nullable=False)
    email = Column(String, nullable=False, unique=True)
    password = Column(String, nullable=False)
    numero = Column(String)
    is_approved = Column(Boolean, default=False)


class Medecin(Base):
    __tablename__ = "medecins"

    id = Column(Integer, primary_key=True, index=True)
    nom = Column(String, nullable=False)
    email = Column(String, nullable=False, unique=True)
    password = Column(String, nullable=False)
    numero = Column(String)  # ➜ Ajouté ici
    specialite = Column(String)
    is_approved = Column(Boolean, default=False)


# -------------------------
# Création de la base
# -------------------------
def create_db():
    Base.metadata.create_all(bind=engine)


# -------------------------
# Dépendance pour FastAPI
# -------------------------
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
