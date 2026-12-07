
from app.database import engine, Base
from app.models import UserMemory, Resume

# Create all registered database tables
Base.metadata.create_all(bind=engine)

print("VEYRO AI memory tables created successfully!")
