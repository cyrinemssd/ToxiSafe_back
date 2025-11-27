from database import Base, engine
from models import Salarie

Base.metadata.create_all(bind=engine)
print("Tables créées ✅")
