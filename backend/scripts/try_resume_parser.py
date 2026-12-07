
from app.services.resume_parser import extract_text_from_pdf

file_path = "sample_resume.pdf"

result = extract_text_from_pdf(file_path)

print("\nExtracted Resume Text:")
print("----------------------")
print(result)
