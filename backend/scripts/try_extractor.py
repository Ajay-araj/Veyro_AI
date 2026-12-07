
from app.services.ai_provider import get_ai_service

client = get_ai_service()
from app.services.memory_extractor import extract_memories

message = "I know Python and Java. I am interested in becoming an AI engineer."

result = extract_memories(client, message)

print("\nExtracted Memories:")
print(result)
