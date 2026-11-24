#!/usr/local/bin/python
"""Render a DOCX to a PDF and page PNGs using the container toolchain."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def render(source, output):
    source, output = Path(source).resolve(), Path(output).resolve()
    if not source.is_file() or source.suffix.lower() != '.docx':
        raise ValueError('An existing DOCX input is required.')
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='lo-profile-') as profile:
        subprocess.run(['soffice', f'-env:UserInstallation={Path(profile).as_uri()}', '--headless',
                        '--convert-to', 'pdf', '--outdir', str(output), str(source)],
                       check=True, timeout=120, capture_output=True)
    pdf = output / (source.stem + '.pdf')
    if not pdf.is_file() or not pdf.stat().st_size:
        raise RuntimeError('LibreOffice did not produce a PDF.')
    subprocess.run(['pdftoppm', '-r', '120', '-png', str(pdf), str(output / 'page')],
                   check=True, timeout=120, capture_output=True)
    pages = sorted(output.glob('page-*.png'))
    if not pages:
        raise RuntimeError('No rendered page images were produced.')
    return pages


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('--output_dir', required=True)
    args = parser.parse_args()
    for page in render(args.source, args.output_dir):
        print(page)
