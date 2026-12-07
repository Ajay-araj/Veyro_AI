
import os
from dotenv import load_dotenv
from google import genai

load_dotenv()

api_key = os.getenv("GEMINI_API_KEY")

if not api_key:
    raise ValueError("Gemini API key not found in .env")

client = genai.Client(api_key=api_key)

try:
    interaction = client.interactions.create(
        model="gemini-3.5-flash-lite",
        input="Say hello in one simple sentence."
    )

    print("\nSUCCESS!")
    print(interaction.output_text)

except Exception as error:
    print("\nGEMINI TEST FAILED")
    print("Error type:", type(error).__name__)
    print("Full error:", repr(error))
