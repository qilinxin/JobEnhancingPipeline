"""Container pipeline entry point with preflight, resumable stages and private run logs."""
import argparse
from datetime import date, datetime, timezone
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4

from workflow.context import check as context_check


def preflight(browser=True):
    context_check()
    for executable in ('codex', 'soffice', 'pdftoppm', 'pdfinfo', 'render_docx'):
        if not shutil.which(executable):
            raise RuntimeError(f'Missing worker executable: {executable}')
    import docx
    from PIL import Image
    from storage.postgres import connect
    with connect() as conn:
        conn.execute('SELECT id FROM public.linkedin_job_captures LIMIT 1').fetchall()
    result = subprocess.run(['codex', 'login', 'status'], capture_output=True, text=True, timeout=20)
    if result.returncode:
        raise RuntimeError('Worker model authentication is missing. Run the dedicated worker login command.')
    if browser:
        from playwright.sync_api import sync_playwright
        from workflow.daily_pipeline import search_tabs
        with sync_playwright() as playwright:
            remote = playwright.chromium.connect_over_cdp(os.environ.get('JOB_CDP_URL', 'http://browser:9223'), timeout=10000)
            tabs = search_tabs(remote)
            if not tabs:
                raise RuntimeError('No supported search tabs in container browser. Open the local browser login UI.')
            print('Browser search tabs: ' + ', '.join(f'{source}={len(pages)}' for source,pages in tabs.items()), flush=True)
    print('Worker preflight passed: private inputs, database, CLI auth, browser and document tools.', flush=True)


def selftest(model=False, documents=False):
    preflight()
    from docx import Document
    with tempfile.TemporaryDirectory(prefix='worker-render-check-') as directory:
        source = Path(directory) / 'runtime-test.docx'
        doc = Document()
        doc.add_heading('Worker document runtime check', 0)
        doc.add_paragraph('Synthetic diagnostic content. No applicant data is used.')
        doc.save(source)
        subprocess.run(['render_docx',str(source),'--output_dir',str(Path(directory)/'rendered')], check=True, timeout=180)
        print('DOCX creation and PDF/page-image rendering passed.', flush=True)
    if model:
        from scoring.delivery_review import codex_json
        schema = {'type':'object','properties':{'ready':{'type':'boolean'}},'required':['ready'],'additionalProperties':False}
        result = codex_json('Return ready=true. This is a minimal structured-output container integration check.',schema)
        if result != {'ready':True}:
            raise RuntimeError('Model structured-output self-test failed.')
        print('Authenticated structured model call passed.', flush=True)
    if documents:
        root = Path(os.environ.get('JOB_RUN_DIR','local/worker_runs'))/'selftest'/uuid4().hex[:8]
        root.mkdir(parents=True,mode=0o700)
        from docx import Document
        from documents.structured import QA_SCHEMA
        from scoring.delivery_review import codex_json
        doc=Document()
        doc.add_heading('Container document check',0)
        doc.add_paragraph('Synthetic diagnostic content. No applicant data is used.')
        source=root/'test.docx'
        doc.save(source)
        subprocess.run(['render_docx',str(source),'--output_dir',str(root/'rendered')],check=True,timeout=180)
        image=root/'rendered/page-1.png'
        report=codex_json('Inspect the attached page image. It must visibly contain the heading "Container document check" and readable diagnostic text without clipping. Return passed and issues. Do not execute tools.',QA_SCHEMA,images=[image])
        (root/'visual-check.json').write_text(json.dumps(report,indent=2))
        if not report['passed']:
            raise RuntimeError('Document image inspection failed.')
        print(f'Application DOCX creation/rendering and authenticated model image inspection passed: {root}',flush=True)


def execute_resume(run_ids, day, min_score):
    from storage.postgres import connect
    from workflow.daily_pipeline import PIPELINE_LOCK
    from scoring.delivery_review import review_run
    from scoring.match_review import score_run
    from documents.generate import prepare_documents
    with connect() as conn:
        if not conn.execute('SELECT pg_try_advisory_lock(%s)', (PIPELINE_LOCK,)).fetchone()[0]:
            raise RuntimeError('A Job Library pipeline is already running.')
        failed = False
        for run_id in run_ids:
            row = conn.execute('SELECT status,error_message FROM linkedin_collection_runs WHERE id=%s', (run_id,)).fetchone()
            if not row or row[0] not in ('succeeded','partial'):
                raise ValueError(f'Run {run_id} is not a completed or partial collection; refusing to resume it.')
            if len(row)>1 and re.search(r'KeyboardInterrupt|CancelledError|user[- ]cancel|cancelled by|canceled by|SIGINT|SIGTERM',row[1] or '',re.I):
                raise ValueError(f'Run {run_id} records an explicit interruption; refusing automatic resume.')
            failed |= bool(review_run(run_id))
            failed |= bool(score_run(run_id))
        failed |= bool(prepare_documents(conn, day, min_score))
        return int(failed)


def write_status(path, manifest):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as staged:
        json.dump(manifest, staged, indent=2)
        staged.flush()
        os.fsync(staged.fileno())
        temporary = Path(staged.name)
    temporary.replace(path)


def logged_run(command, metadata):
    root = Path(os.environ.get('JOB_RUN_DIR','local/worker_runs'))
    root.mkdir(parents=True,exist_ok=True)
    run = root / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid4().hex[:8])
    run.mkdir(mode=0o700)
    manifest = {'status':'running','started_at':datetime.now(timezone.utc).isoformat(),**metadata}
    path = run/'status.json'
    write_status(path, manifest)
    print(f'Worker run status: {path}',flush=True)
    result = None
    try:
        with (run/'pipeline.log').open('x') as log:
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=False)
        manifest.update(status='succeeded' if result.returncode==0 else 'partial_or_failed',exit_code=result.returncode)
    except BaseException:
        manifest.update(status='interrupted_or_failed')
        raise
    finally:
        manifest['finished_at']=datetime.now(timezone.utc).isoformat()
        write_status(path, manifest)
    # Raw model logs can contain private inputs. Keep them in the private run folder.
    prefixes = ('Saved ', 'PostgreSQL run_id=', 'Resume matching for run ', 'Company review:', 'No new application ', 'Application documents:', 'Job Library:', 'Skipped capture ', 'Pipeline stopped:', 'linkedin collection stopped:', 'seek collection stopped:', 'indeed collection stopped:')
    for line in (run/'pipeline.log').read_text(errors='replace').splitlines():
        if line.startswith(prefixes):
            print(line,flush=True)
    print(f'Worker finished: {manifest["status"]}. Private log: {run / "pipeline.log"}',flush=True)
    return result.returncode


def main(argv=None):
    os.umask(0o077)
    Path(os.environ.get("HOME", "/tmp/worker-home")).mkdir(parents=True, exist_ok=True)
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='action',required=True)
    sub.add_parser('check')
    sub.add_parser('codex-login')
    doc=sub.add_parser('document-check');doc.add_argument('--capture-id',type=int,required=True)
    test=sub.add_parser('selftest');test.add_argument('--model',action='store_true');test.add_argument('--documents',action='store_true')
    sub.add_parser('run',add_help=False)
    for name in ('resume','execute-resume'):
        item=sub.add_parser(name)
        item.add_argument('--run-id',type=int,action='append',required=True)
        item.add_argument('--date',type=date.fromisoformat,required=True)
        item.add_argument('--min-score',type=int,choices=range(101),default=75)
    args,rest=parser.parse_known_args(argv)
    try:
        if args.action=='codex-login':
            return subprocess.call(['codex','login','--device-auth'])
        if args.action=='run':
            if '--help' in rest or '-h' in rest:
                return subprocess.call([sys.executable,'-m','workflow.daily_pipeline',*rest])
            preflight()
            return logged_run([sys.executable,'-u','-m','workflow.daily_pipeline','--cdp',os.environ.get('JOB_CDP_URL','http://browser:9223'),*rest],{'action':'run','arguments':rest})
        if rest:
            parser.error('Unrecognized arguments: '+' '.join(rest))
        if args.action=='check':
            preflight()
        elif args.action=='document-check':
            preflight(browser=False)
            from storage.postgres import connect
            from psycopg.rows import dict_row
            from documents.structured import generate_set
            from storage.metadata import posting_fields
            from storage.visibility import SYDNEY
            with connect() as conn,conn.cursor(row_factory=dict_row) as cursor:
                cursor.execute('SELECT * FROM linkedin_job_captures WHERE id=%s',(args.capture_id,))
                job=cursor.fetchone()
            if not job:
                raise ValueError('Unknown capture ID.')
            job['company'],job['location'],_=posting_fields(job)
            output=Path(os.environ.get('JOB_RUN_DIR','local/worker_runs'))/'document-check'/uuid4().hex[:8]
            output.mkdir(parents=True,mode=0o700)
            paths,reason=generate_set(job,datetime.now(SYDNEY).date(),75,output)
            if reason:
                raise RuntimeError(reason)
            print(f'Full structured document generation passed: {output}',flush=True)
        elif args.action=='selftest':
            selftest(args.model, args.documents)
        elif args.action=='execute-resume':
            return execute_resume(args.run_id,args.date,args.min_score)
        else:
            preflight()
            command=[sys.executable,'-u','-m','workflow.worker','execute-resume','--date',str(args.date),'--min-score',str(args.min_score)]
            for run_id in args.run_id:
                command += ['--run-id',str(run_id)]
            return logged_run(command,{'action':'resume','run_ids':args.run_id,'date':str(args.date),'min_score':args.min_score})
        return 0
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as error:
        print(f'Worker stopped: {type(error).__name__}: {str(error).splitlines()[0]}',file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
