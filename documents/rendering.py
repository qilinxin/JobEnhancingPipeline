"""Independent rendering gate for container-generated application documents."""
import os
from pathlib import Path
import re
import shutil
import subprocess
from uuid import uuid4


def verify_rendered(paths, capture):
    if os.environ.get('JOB_REQUIRE_RENDER') != '1':
        return
    executable = shutil.which('render_docx')
    if not executable:
        raise RuntimeError('Worker requires the render_docx tool before installing documents.')
    root = Path(os.environ['JOB_RUN_DIR'])/'document_qa'/f'{capture}-{uuid4().hex[:8]}'
    for kind, source in paths.items():
        folder = root/kind
        subprocess.run([executable,str(source),'--output_dir',str(folder)],
                       check=True, timeout=180, capture_output=True)
        pdf = folder/(source.stem+'.pdf')
        info = subprocess.run(['pdfinfo',str(pdf)],check=True,capture_output=True,text=True,timeout=20).stdout
        match = re.search(r'^Pages:\s+(\d+)',info,re.MULTILINE)
        pages = int(match[1]) if match else 0
        if not pages or (kind=='cover-letter' and pages!=1) or (kind=='resume' and pages>2):
            raise RuntimeError(f'Capture {capture}: unexpected {kind} page count {pages}; inspect {folder}.')
        if len(list(folder.glob('page-*.png')))!=pages:
            raise RuntimeError(f'Capture {capture}: missing rendered QA pages.')
