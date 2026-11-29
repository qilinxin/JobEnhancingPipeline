# Adds the sanitised guest sample documents to a web image.
# Build with local/public_samples as the context; see docs/CONTAINERS_AND_CLOUD.md.
ARG BASE
FROM ${BASE}
COPY resume.docx cover-letter.docx /app/local/public_samples/
