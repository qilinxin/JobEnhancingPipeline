"""Compatibility adapter: authoring rules live in versioned prompt files."""
from workflow.context import ROOT, private_input, read_prompt

DIRECT_MIN_SCORE = 75
# Displayed scores already include the client-delivery penalty.
OUTSOURCED_MIN_SCORE = 75
COVER_LETTER_TEMPLATE = str(ROOT / "documents/templates/cover_letter.md")
RESUME_MASTER = str(private_input("resume_master.md"))
APPLICANT_PROFILE = str(private_input("applicant_profile.md"))
# Identity and eligibility are private inputs, not public prompt constants.
APPLICANT_NAME = "See applicant_profile.md"
WORK_RIGHTS = "See applicant_profile.md"
ELIGIBILITY_GUIDE = read_prompt("eligibility")
RESUME_GUIDE = read_prompt("resume")
COVER_LETTER_GUIDE = read_prompt("cover_letter")
DELIVERY_GUIDE = read_prompt("document_delivery") + "\n\n" + read_prompt("document_qa")
