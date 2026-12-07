
from app.database import SessionLocal
from app.services.memory_service import (
    save_memory,
    get_memories,
    delete_memory
)

db = SessionLocal()

try:
    # Save sample memories
    save_memory(db, "skill", "Python")
    save_memory(db, "skill", "Java")
    save_memory(db, "career_goal", "AI Engineer")

    print("\nSAVED MEMORIES:")

    memories = get_memories(db)

    for item in memories:
        print(item.id, item.category, item.memory)

    # Delete the sample records
    for item in memories:
        delete_memory(db, item.id)

    print("\nTest completed. Sample records deleted.")

finally:
    db.close()
