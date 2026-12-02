from copy import deepcopy
from tempfile import TemporaryDirectory
from pathlib import Path
from datetime import date
import unittest
from docx import Document
from docx.shared import Pt
from documents.structured import employer_inputs, inventory, role_evidence, validate_plan, build_resume, build_letter


class DocumentPlanTests(unittest.TestCase):
    def fixture(self):
        document=Document()
        for text in ('Applicant','contact','Summary','Unchanged summary','Work Experience','Engineer','Example Company | Jan 2020 – May 2023','Description','• Old bullet','Skills','Backend: Java','Education','Degree'):
            document.add_paragraph(text)
        master='## Work Experience\n### Engineer — Example Company\nBuilt Java APIs.\n## Skills\nJava\n'
        roles,skills=inventory(document)
        point={'heading':'Delivery','body':'Built Java APIs.','evidence_quotes':['Built Java APIs.']}
        plan={'skip_reason':'','resume_roles':[{'role_index':6,'bullets':[{'text':'**Built Java APIs.**','master_quote':'Built Java APIs.'}]}],
              'skills':[{'paragraph_index':10,'text':'Backend: Java','master_quote':'Java'}],
              'cover_letter':{'opening':'Opening','closing':'Closing','points':[deepcopy(point) for _ in range(5)]},'diagnostics':''}
        return document,master,roles,skills,plan

    def test_unverified_or_wrong_role_evidence_cannot_be_published(self):
        _,master,roles,skills,plan=self.fixture()
        plan['resume_roles'][0]['bullets'][0]['master_quote']='Invented Kafka ownership'
        with self.assertRaises(ValueError):
            validate_plan(plan,roles,skills,master,'')

    def test_builder_preserves_summary_identity_and_education(self):
        doc,master,roles,skills,plan=self.fixture()
        validate_plan(plan,roles,skills,master,'')
        with TemporaryDirectory() as directory:
            template=Path(directory)/'template.docx';output=Path(directory)/'resume.docx'
            doc.save(template);build_resume(template,plan,output)
            text=[p.text for p in Document(output).paragraphs]
            self.assertEqual(text[:4],['Applicant','contact','Summary','Unchanged summary'])
            self.assertEqual(text[-2:],['Education','Degree'])
            self.assertIn('• Built Java APIs.',text)
            self.assertNotIn('• Old bullet',text)

    def test_skill_group_labels_are_not_silently_replaced(self):
        _,master,roles,skills,plan=self.fixture()
        plan['skills'][0]['text']='Frontend: Java'
        with self.assertRaises(ValueError):
            validate_plan(plan,roles,skills,master,'')

    def test_letter_keeps_template_font_and_removes_previous_employer(self):
        resume,_,_,_,plan=self.fixture()
        letter=Document()
        letter.styles['Normal'].font.name='Cambria'
        letter.styles['Normal'].font.size=Pt(11.5)
        letter.add_paragraph('Previous employer must not leak')
        with TemporaryDirectory() as directory:
            root=Path(directory)
            resume.save(root/'resume.docx');letter.save(root/'style.docx')
            build_letter(root/'style.docx',root/'resume.docx',plan,date(2026,11,24),root/'letter.docx')
            output=Document(root/'letter.docx')
            self.assertEqual(output.styles['Normal'].font.name,'Cambria')
            self.assertEqual(output.styles['Normal'].font.size.pt,11.5)
            self.assertNotIn('Previous employer','\n'.join(p.text for p in output.paragraphs))

    def two_roles(self, directory):
        document=Document()
        for text in ('Applicant','contact','Summary','Unchanged summary','Work Experience',
                     'Intern','Example Lab | Jan 2026 – Apr 2026','Description','• Lab bullet','',
                     'Engineer','Example Company | Jan 2020 – May 2023','Description','• Old bullet',
                     'Skills','Backend: Java','Education','Degree'):
            document.add_paragraph(text)
        template=Path(directory)/'template.docx'
        document.save(template)
        master=('# Applicant\n\n## Work Experience\n\n### Intern — Example Lab\n\n**Omit for employers:** Big Bank, Other Group\n\n'
                '- Ran load tests.\n\n### Engineer — Example Company\n\n- Built Java APIs.\n\n## Skills\n\n- Java\n')
        return master,template

    def test_role_marked_for_an_employer_is_left_out_of_master_and_template(self):
        with TemporaryDirectory() as directory:
            master,template=self.two_roles(directory)
            output=Path(directory)/'run';output.mkdir()
            trimmed_master,trimmed=employer_inputs(master,template,'Big Bank Limited',output)
            self.assertNotIn('Example Lab',trimmed_master)
            self.assertIn('### Engineer — Example Company',trimmed_master)
            self.assertTrue(trimmed_master.endswith('## Skills\n\n- Java\n'))
            text=[p.text for p in Document(trimmed).paragraphs]
            self.assertEqual(text[4:7],['Work Experience','Engineer','Example Company | Jan 2020 – May 2023'])
            roles,_=inventory(Document(trimmed))
            self.assertEqual(len(role_evidence(trimmed_master,roles)),1)
            self.assertEqual(len(Document(template).paragraphs),18)  # The approved template is untouched.

    def test_other_employers_keep_every_role(self):
        with TemporaryDirectory() as directory:
            master,template=self.two_roles(directory)
            for company in ('Big Technology Bank','Example Company',None):
                self.assertEqual(employer_inputs(master,template,company,directory),(master,template))
