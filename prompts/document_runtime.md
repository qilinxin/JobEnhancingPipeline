# Provisioned container document tools

The worker includes Python `python-docx`, `lxml`, Pillow, LibreOffice Writer, Poppler and fonts compatible with Arial/Calibri. Use the supplied Word template as design authority. There is no host skill package to discover.

Render each document with `render_docx output/<id>/resume.docx --output_dir qa/<id>/resume` and the equivalent cover-letter command. The command writes a PDF and page-N.png files. Open every page image using the model executor's image-viewing tool, fix clipping, excessive whitespace and pagination, then render again. Report a blocker if image viewing fails. A successful renderer invocation does not mean visual inspection passed.

Keep builders and QA images within the temporary working directory. The application independently renders final worker outputs and checks page counts before installation. Do not bypass that gate. Production credentials and database access are not needed for document authoring.
