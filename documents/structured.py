"""Application-controlled Word generation; model calls return content and visual QA only."""
from copy import deepcopy
from datetime import date
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

from docx import Document
from docx.shared import Pt

from core.model import model_json
from core.context import ROOT, private_input, stage_prompt
from documents import guidance
from documents.runtime import document_renderer
from scoring.requirements import normalized

PLAN_SCHEMA = json.loads((ROOT/'prompts/schemas/document_plan.json').read_text())
QA_SCHEMA = {'type':'object','additionalProperties':False,
             'properties':{'passed':{'type':'boolean'},'issues':{'type':'array','items':{'type':'string'}}},
             'required':['passed','issues']}


def inventory(document):
    paragraphs=document.paragraphs
    work=next(i for i,p in enumerate(paragraphs) if p.text.strip()=='Work Experience')
    skills=next(i for i,p in enumerate(paragraphs) if p.text.strip()=='Skills')
    education=next(i for i,p in enumerate(paragraphs) if p.text.strip().startswith('Education'))
    companies=[i for i in range(work+1,skills) if '|' in paragraphs[i].text and re.search(r'\b20\d{2}\b',paragraphs[i].text)]
    roles=[]
    for pos,index in enumerate(companies):
        end=companies[pos+1]-1 if pos+1<len(companies) else skills
        bullets=[i for i in range(index+1,end) if paragraphs[i].text.lstrip().startswith('•')]
        if not bullets:
            raise ValueError('Resume template contains a role without bullet slots.')
        roles.append({'role_index':index,'title':paragraphs[index-1].text,'company':paragraphs[index].text,
                      'bullet_indices':bullets})
    return roles,[{'paragraph_index':i,'text':paragraphs[i].text} for i in range(skills+1,education) if paragraphs[i].text.strip()]


def role_evidence(master, roles):
    experience=master.split('## Work Experience',1)[1].split('\n## ',1)[0]
    sections=[section for section in re.split(r'(?m)^### ',experience)[1:]]
    if len(sections)!=len(roles):
        raise ValueError('Master and template role counts differ; explicit template reconciliation required.')
    sources={}
    compact=lambda text:re.sub(r'[^a-z0-9]','',text.lower())
    for role,section in zip(roles,sections):
        company=role['company'].split('|')[0].split(',')[0].strip()
        if compact(company) not in compact(section.splitlines()[0]):
            raise ValueError('Master/template employer attribution mismatch.')
        sources[role['role_index']]=section
    return sources


def employer_inputs(master, template, company, directory):
    """Drop the roles the master marks "**Omit for employers:** A, B" when the posting is from A or B."""
    head,rest=master.split('## Work Experience',1)
    experience,mark,tail=rest.partition('\n## ')
    intro,*sections=re.split(r'(?m)^### ',experience)
    def omitted(section):
        names=re.search(r'(?m)^\*\*Omit for employers:\*\*(.*)$',section)
        return any(name.strip() and re.search(r'(?<!\w)'+re.escape(name.strip())+r'(?!\w)',company or '',re.I)
                   for name in (names[1].split(',') if names else ()))
    dropped=[index for index,section in enumerate(sections) if omitted(section)]
    if not dropped:
        return master,template
    document=Document(template)
    roles,_=inventory(document)
    if len(roles)!=len(sections) or len(dropped)==len(sections):
        raise ValueError('Master and template role counts differ; explicit template reconciliation required.')
    paragraphs=document.paragraphs
    skills=next(i for i,p in enumerate(paragraphs) if p.text.strip()=='Skills')
    for index in dropped:
        end=roles[index+1]['role_index']-1 if index+1<len(roles) else skills
        for paragraph in paragraphs[roles[index]['role_index']-1:end]:
            paragraph._p.getparent().remove(paragraph._p)
    trimmed=Path(directory)/'resume_template.docx'
    document.save(trimmed)
    kept=''.join('### '+section for index,section in enumerate(sections) if index not in dropped)
    return head+'## Work Experience'+intro+kept+mark+tail,trimmed


def validate_plan(plan, roles, skills, master, profile):
    if plan['skip_reason']:
        return
    if sorted(item['role_index'] for item in plan['resume_roles'])!=sorted(role['role_index'] for role in roles):
        raise ValueError('The content plan must include each original role exactly once.')
    sources=role_evidence(master, roles)
    for role in plan['resume_roles']:
        if not 1<=len(role['bullets'])<=12:
            raise ValueError('Invalid resume role bullet count.')
        for bullet in role['bullets']:
            quote=normalized(bullet['master_quote'])
            if not quote or quote not in normalized(sources[role['role_index']]):
                raise ValueError('Resume bullet evidence does not belong to the original employer.')
            if not bullet['text'].strip():
                raise ValueError('Empty resume bullet.')
    if sorted(item['paragraph_index'] for item in plan['skills'])!=sorted(item['paragraph_index'] for item in skills):
        raise ValueError('Skills group inventory changed.')
    original={item['paragraph_index']:item['text'].split(':',1)[0] for item in skills}
    for skill in plan['skills']:
        if skill['text'].split(':',1)[0]!=original[skill['paragraph_index']]:
            raise ValueError('Skill group labels must remain unchanged.')
        quote=normalized(skill['master_quote'])
        if not quote or quote not in normalized(master):
            raise ValueError('Skills evidence is not in the verified master.')
    points=plan['cover_letter']['points']
    if not 4<=len(points)<=6:
        raise ValueError('Cover letter requires four to six supported evidence points.')
    for point in points:
        quotes=point['evidence_quotes']
        if not quotes or any(not normalized(q) or normalized(q) not in normalized(master+'\n'+profile) for q in quotes):
            raise ValueError('Cover letter evidence is not in verified inputs.')


def set_text(paragraph, text, prefix=''):
    # Preserve paragraph and first-run typography; apply only explicit inline emphasis.
    first=deepcopy(paragraph.runs[0]._r.rPr) if paragraph.runs and paragraph.runs[0]._r.rPr is not None else None
    for run in list(paragraph.runs):
        paragraph._p.remove(run._r)
    for index,part in enumerate(re.split(r'\*\*(.*?)\*\*',prefix+text)):
        if not part:
            continue
        run=paragraph.add_run(part)
        if first is not None:
            run._r.insert(0,deepcopy(first))
        run.bold=bool(index%2)


def build_resume(template, plan, destination):
    doc=Document(template)
    roles,_=inventory(doc)
    originals=list(doc.paragraphs)
    for paragraph in originals:
        if not paragraph.runs:
            continue
        first = paragraph.runs[0]
        if re.match(r"^-[A-Za-z]", first.text):
            first.text = "- " + first.text[1:]
        if first.text.startswith("Description:") and not first.bold:
            label, body = first.text.split(":", 1)
            label_run = deepcopy(first._r)
            first._r.addprevious(label_run)
            from docx.text.run import Run
            prefix = Run(label_run, paragraph)
            prefix.text = label + ":"
            prefix.bold = True
            first.text = body
    # The approved five-role layout groups the two latest roles on page one.
    if len(roles)==5:
        originals[roles[2]['role_index']-1].paragraph_format.page_break_before=True
    # Work from fixed original element references, never shifting paragraph indexes.
    by_role={item['role_index']:item for item in plan['resume_roles']}
    for role in roles:
        slots=[originals[i] for i in role['bullet_indices']]
        parent=slots[0]._p.getparent()
        anchor=slots[0]._p
        for bullet in by_role[role['role_index']]['bullets']:
            element=deepcopy(slots[0]._p)
            parent.insert(parent.index(anchor),element)
            from docx.text.paragraph import Paragraph
            paragraph=Paragraph(element,doc._body)
            set_text(paragraph,bullet['text'].lstrip('• '),prefix='• ')
            paragraph.paragraph_format.keep_with_next = len(by_role[role['role_index']]['bullets']) <= 5
        if len(by_role[role['role_index']]['bullets']) <= 5:
            paragraph.paragraph_format.keep_with_next = False
        for index in (role['role_index']-1,role['role_index'],role['role_index']+1):
            originals[index].paragraph_format.keep_with_next=True
        for slot in slots:
            parent.remove(slot._p)
    for skill in plan['skills']:
        set_text(originals[skill['paragraph_index']],skill['text'])
    # Blank spacer paragraphs provide no evidence and can create orphan pages.
    for paragraph in list(doc.paragraphs):
        if not paragraph.text.strip():
            paragraph._p.getparent().remove(paragraph._p)
    doc.save(destination)


def build_letter(template, resume_template, plan, day, destination):
    doc=Document(template)
    baseline=Document(resume_template)
    # Retain section geometry/styles from the approved style, remove old employer content.
    for child in list(doc._element.body):
        if child.tag.endswith('}sectPr'):
            continue
        doc._element.body.remove(child)
    normal=doc.styles['Normal']
    normal.paragraph_format.space_after=Pt(5)
    p=doc.add_paragraph();run=p.add_run(baseline.paragraphs[0].text);run.bold=True;run.font.size=Pt(15)
    contact='\n'.join(part.strip() for part in baseline.paragraphs[1].text.split('|')[:2])
    doc.add_paragraph(contact)
    doc.add_paragraph(day.strftime('%d %B %Y'))
    doc.add_paragraph('Dear Hiring Manager,')
    letter=plan['cover_letter']
    doc.add_paragraph(letter['opening'])
    for point in letter['points']:
        p=doc.add_paragraph(style='List Bullet')
        p.paragraph_format.space_after=Pt(5)
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        spacing=OxmlElement('w:contextualSpacing');spacing.set(qn('w:val'),'0')
        p._p.get_or_add_pPr().append(spacing)
        p.add_run(point['heading'].rstrip('.')+'. ').bold=True
        p.add_run(point['body'])
    closing=doc.add_paragraph(letter['closing'])
    closing.paragraph_format.space_before=Pt(3)
    doc.add_paragraph('Yours sincerely,\n'+baseline.paragraphs[0].text)
    for paragraph in doc.paragraphs[:4]:
        paragraph.paragraph_format.space_after=Pt(2)
    doc.save(destination)


def fit_resume(plan, roles, sources, job, template, destination, directory, render):
    """Build the resume, then add or remove scored bullets until its rendered pages are full. Records what changed."""
    from documents import fitting
    posting=f"{job.get('title') or ''}\n{job.get('description') or ''}"
    scores,pools=fitting.scored_plan(plan,sources,posting)
    renders=[0]
    def measure():
        build_resume(template,plan,destination)
        renders[0]+=1
        out=Path(directory)/f'render-{renders[0]}'
        render(destination,out)
        return [fitting.blank_share(page) for page in sorted(out.glob('page-*.png'))]
    changes,pages=fitting.fit(plan,roles,scores,pools,measure)
    Path(directory).mkdir(parents=True,exist_ok=True)
    (Path(directory)/'changes.json').write_text(json.dumps({'changes':changes,'page_blank_shares':pages},indent=2,ensure_ascii=False))
    counts={kind:sum(1 for change in changes if change['change']==kind) for kind in ('added','removed')}
    print(f"Capture {job.get('id')} resume fitted: {counts['added']} bullets added, {counts['removed']} removed; "
          f"pages {', '.join(f'{round(100*page)}%' for page in pages)} empty.",flush=True)
    return changes


def render_images(paths, directory, render):
    images=[]
    for kind,path in paths.items():
        out=directory/kind
        render(path, out)
        pages=sorted(out.glob('page-*.png'))
        if (kind=='resume' and not 1<=len(pages)<=2) or (kind=='cover-letter' and len(pages)!=1):
            raise ValueError(f'{kind} does not fit its page budget; revise the content without shrinking typography.')
        images.extend(pages)
    return images


def generate_set(job, day, min_score, directory, render=None):
    if render is None:
        render = document_renderer()
    job={key:job.get(key) for key in ("id","title","company","location","city","description","display_score")}
    master=private_input('resume_master.md').read_text()
    profile=private_input('applicant_profile.md').read_text()
    master,template=employer_inputs(master,private_input('resume_template.docx'),job['company'],directory)
    roles,skills=inventory(Document(template))
    role_evidence(master,roles)
    prompt=stage_prompt('document_plan')+'\n\n'+guidance.ELIGIBILITY_GUIDE+'\n\n'+guidance.RESUME_GUIDE+'\n\n'+guidance.COVER_LETTER_GUIDE
    payload={'run_date':str(day),'displayed_threshold':min_score,'job':job,'resume_master':master,
             'applicant_profile':profile,'template_roles':roles,'template_skills':skills}
    request=prompt+'\n\n'+json.dumps(payload,ensure_ascii=False,default=float)
    feedback=''
    # A bounded second attempt can repair evidence, layout or visual QA failures.
    for attempt in range(2):
        plan=model_json(request+feedback,PLAN_SCHEMA,task='document_plan')
        (directory/f'plan-{attempt}.json').write_text(json.dumps(plan,indent=2,ensure_ascii=False))
        if plan['skip_reason']:
            return None,plan['skip_reason']
        try:
            validate_plan(plan,roles,skills,master,profile)
            paths={'resume':directory/'resume.docx','cover-letter':directory/'cover-letter.docx'}
            # The plan is written without seeing the page: fill each page with the strongest unused master bullets, or trim it.
            fit_resume(plan,roles,role_evidence(master,roles),job,template,paths['resume'],directory/f'fit-{attempt}',render)
            validate_plan(plan,roles,skills,master,profile)
            build_letter(private_input('cover_letter_style.docx'),template,plan,day,paths['cover-letter'])
            images=render_images(paths, directory/f'qa-{attempt}', render)
            review=model_json('Inspect every attached resume and cover-letter page. Report clipping, overlap, unreadable text, sparse layout, placeholders or excessive blank space. The resume may use two pages and the letter must use one. Compare generated bullets, skills and letter claims against verified inputs and report unsupported scope, technologies, outcomes or wrong-employer attribution. Approved unchanged template Summary, Education, identity and official titles are outside this content-regeneration scope; treat applicant-confirmed master/profile statements as evidence rather than inventing a replacement biography. Return passed=true only if all pages and claims pass. Never execute tools.\n'+json.dumps({'master':master,'profile':profile,'job':job,'plan':plan},ensure_ascii=False,default=float),QA_SCHEMA,task='document_check',images=images)
            (directory/f'qa-{attempt}.json').write_text(json.dumps(review,indent=2))
            if not review['passed']:
                raise ValueError('; '.join(review['issues']))
            return paths,None
        except (ValueError,subprocess.SubprocessError) as error:
            feedback='\nRevise the complete plan to fix this validation failure: '+str(error)
            if attempt:
                raise
    raise RuntimeError('Document planning did not complete.')


def prepare_structured(todo, day, min_score):
    from documents.generate import install_documents, valid_docx
    render = document_renderer()
    failed=False
    root=Path(os.environ.get('JOB_RUN_DIR','local/worker_runs'))/'documents'
    for capture,jobs in todo.items():
        directory=root/f'{capture}-{uuid4().hex[:8]}'
        directory.mkdir(parents=True,mode=0o700)
        try:
            paths,reason=generate_set(jobs[0],day,min_score,directory,render)
            if reason:
                print(f'Skipped capture {capture}: {reason}',flush=True)
            elif all(valid_docx(path) for path in paths.values()):
                install_documents(paths,jobs)
            else:
                raise ValueError('Invalid generated DOCX.')
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as error:
            print(f'Capture {capture} structured document generation failed: {error}',flush=True)
            failed=True
    return failed
