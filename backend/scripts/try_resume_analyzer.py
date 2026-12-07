
from app.services.ai_provider import get_ai_service

client = get_ai_service()
from app.services.resume_parser import extract_text_from_pdf
from app.services.resume_analyzer import analyze_resume

# Step 1: Extract text from PDF
resume_text = extract_text_from_pdf("sample_resume.pdf")

if not resume_text:
    print("No text found in the PDF.")
else:
    # Step 2: Analyze resume using Gemini
    result = analyze_resume(client, resume_text)

    print("\nStructured Resume Information:")
    print("--------------------------------")

    if result:
        print(result)
    else:
        print("Resume analysis failed.")
