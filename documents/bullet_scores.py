"""Score every bullet of the master resume, so a resume is filled with the strongest ones.

    python -m documents.bullet_scores               # every bullet with its score
    python -m documents.bullet_scores --capture 3531  # scored for that posting

A bullet's score has three parts, each written out so the number can be traced:

- skills (up to 60): the weights of the skills the bullet shows. Weights are set under
  [documents.skill_weights] in config/workflow.toml, because skills do not count the same.
- substance (up to 40): what the applicant did and what came of it: an ownership verb, a stated
  purpose or result, a named scope such as production or end to end, and enough detail.
- posting (up to 40): the weights again for each of the bullet's skills that the posting names.
  Without a posting this part is 0 and the score is the bullet's general value.
"""
import argparse
import re

from core.settings import SETTINGS

DOCUMENTS = SETTINGS.get("documents", {})
WEIGHTS = {name.casefold(): int(weight) for name, weight in DOCUMENTS.get("skill_weights", {}).items()}
# How a skill is recognised in a bullet or a posting. A weighted skill that is not listed here is matched by its own name.
PATTERNS = {
    "java": r"\bjava\b(?!\s*script)",
    "spring boot": r"\bspring(?:\s+boot|\s+mvc)?\b",
    "microservices": r"\bmicro-?services?\b",
    "api integration": r"\b(?:rest(?:ful)?|soap|apis?|api contracts?|integrations?)\b",
    "sql": r"\bsql\b(?!\s+injection)|\bquer(?:y|ies)\b|\bexecution plans?\b|\bindex(?:es|ing)?\b",
    "postgresql": r"\bpostgres(?:ql)?\b",
    "oracle": r"\boracle\b",
    "mysql": r"\bmysql\b",
    "stored procedures": r"\bstored procedures?\b",
    "data access": r"\bmybatis(?:\s*plus)?\b|\bhibernate\b|\bjpa\b",
    "aws": r"\baws\b|\bamazon web services\b",
    "cloud platforms": r"\bgcp\b|\bgoogle cloud\b|\bgke\b|\bazure\b",
    "kubernetes": r"\bkubernetes\b|\bk8s\b|\bautoscal\w+",
    "docker": r"\bdocker\b|\bcontainers?\b",
    "ci/cd": r"\bci/cd\b|\bjenkins\b|\brelease automation\b|\bpipelines?\b|\bdeployments?\b|\brelease(?:s|d)?\b",
    "testing": r"\bjunit\b|\bunit tests?\b|\bregression\b|\bcoverage\b|\btest automation\b|\buser acceptance testing\b|\buat\b|\bload tests?\b",
    "production support": r"\bproduction (?:support|incidents?|access failures)\b|\bincidents?\b|\broot causes?\b|\btroubleshoot\w*",
    "observability": r"\bprometheus\b|\bgrafana\b|\belk\b|\bmonitor\w*|\bdashboards?\b|\bmetrics\b|\blogs?\b",
    "security": r"\boauth\b|\bjwt\b|\bopenid\b|\bauthenticat\w+|\bauthoris\w+|\bauthoriz\w+|\baccess[- ]controls?\b|\bvulnerabilit\w+|\bsecurity\b|\bsql injection\b|\bcross-site\b|\bpermissions?\b|\baccess rules\b|\baudit\w*",
    "batch processing": r"\bbatch\b|\basynchronous\b|\bxxl-job\b",
    "caching": r"\bredis\b|\bcach\w+",
    "workflow": r"\bworkflows?\b|\bactiviti\b|\bapproval\b",
    "financial systems": r"\btreasury\b|\babs\b|\basset-backed\b|\bfinanc\w+|\bpayments?\b|\brepayments?\b|\bcredit\b|\bbank\w*|\bcash-flow\b|\binterest\b",
    "refactoring": r"\btechnical debt\b|\brefactor\w+|\breusable\b",
    "architecture": r"\bservice boundaries\b|\bservice layer\b|\barchitecture\b|\bdesign\b|\bdata ownership\b|\bmonolith\b",
    "mentoring": r"\bmentor\w*|\bcode reviews?\b|\breviewed code\b|\bonboarding\b",
    "react": r"\breact\b",
    "angular": r"\bangular\b(?!js)",
    "angularjs": r"\bangularjs\b",
    "javascript": r"\bjavascript\b|\btypescript\b",
    "legacy frontend": r"\bjsp\b|\bjquery\b|\bbootstrap\b|\bhtml\b|\bcss\b",
    "linux": r"\blinux\b|\bunix\b|\bshell scripts?\b",
    "build tools": r"\bmaven\b|\bgradle\b|\bgit\b|\bsvn\b|\bversion control\b",
    "documentation": r"\bdocumentation\b|\brunbooks?\b",
    "legacy java": r"\bstruts\b|\bssh\b",
    "tracking tools": r"\bjira\b|\bconfluence\b",
}
# What the applicant did, by the first word of the bullet: drove or built something, carried out work, or took part.
OWNED = {"drove", "built", "implemented", "designed", "defined", "reduced", "led", "mentored", "extended", "created",
         "delivered", "developed", "expanded", "fixed", "tuned"}
CARRIED_OUT = {"adapted", "moved", "ran", "analysed", "investigated", "traced", "managed", "took", "wrote",
               "recommended", "combined", "clarified", "supported", "operated"}
PURPOSE = re.compile(r"\b(?:reducing|(?:to|and) (?:reduce|tune|trace|simplify|balance|support|keep|build|verify|control|evaluate|identify|suggest|expose|monitor|help)"
                     r"|so (?:that|the)|supporting|handling|replacing)\b", re.I)
SCOPE = re.compile(r"\bend-to-end\b|\bproduction\b|\broot causes?\b|\bhigh-concurrency\b|\bacross\b|\breal time\b", re.I)
SKILLS_SHARE, SUBSTANCE_SHARE, POSTING_SHARE = 60, 40, 40
# The three strongest skills of a bullet count; a fourth adds nothing, so a bullet is not rewarded for listing tools.
COUNTED_SKILLS = 3
DETAILED = 110
SKILL_PATTERNS = {name: re.compile(PATTERNS.get(name, r"(?<!\w)" + re.escape(name) + r"(?!\w)"), re.I) for name in WEIGHTS}


def skills_in(text):
    """The weighted skills a text shows, strongest first."""
    found = [name for name, pattern in SKILL_PATTERNS.items() if pattern.search(text or "")]
    return sorted(found, key=lambda name: (-WEIGHTS[name], name))


def substance(text):
    """Points for ownership, a stated purpose or result, a named scope and enough detail."""
    plain = text.replace("**", "")
    first = re.match(r"[A-Za-z]+", plain)
    verb = first[0].casefold() if first else ""
    points = 16 if verb in OWNED else 9 if verb in CARRIED_OUT else 0
    points += 10 if PURPOSE.search(plain) else 0
    points += 8 if SCOPE.search(plain) else 0
    points += 6 if len(plain) >= DETAILED else 0
    return min(SUBSTANCE_SHARE, points)


def score(text, posting=""):
    """A bullet's score and the parts it is made of: {'score', 'skills', 'substance', 'posting', 'shown', 'wanted'}."""
    shown = skills_in(text)
    counted = shown[:COUNTED_SKILLS]
    top = max(WEIGHTS.values(), default=1)
    skills = round(SKILLS_SHARE * sum(WEIGHTS[name] for name in counted) / (COUNTED_SKILLS * top)) if counted else 0
    wanted = [name for name in shown if posting and SKILL_PATTERNS[name].search(posting)]
    named = min(POSTING_SHARE, round(POSTING_SHARE * sum(WEIGHTS[name] for name in wanted[:COUNTED_SKILLS]) / (COUNTED_SKILLS * top)))
    body = substance(text)
    return {"score": skills + body + named, "skills": skills, "substance": body, "posting": named, "shown": shown, "wanted": wanted}


def master_roles(master):
    """The Work Experience roles of the master, in order: (heading, [bullet text])."""
    experience = master.split("## Work Experience", 1)[1].split("\n## ", 1)[0]
    return [(section.splitlines()[0].strip(), bullets_of(section)) for section in re.split(r"(?m)^### ", experience)[1:]]


def bullets_of(section):
    """A role's bullets. Notes for the writer are paragraphs and numbered lists, never bullets."""
    return [line[2:].strip() for line in section.splitlines() if line.startswith("- ")]


def table(master, posting=""):
    """Every bullet with its score, as Markdown, strongest first within each role."""
    lines = []
    for heading, bullets in master_roles(master):
        lines += ["", f"### {heading}", "", "| Score | Skills | Substance | Posting | Skills shown | Bullet |", "|---:|---:|---:|---:|---|---|"]
        for parts, bullet in sorted(((score(bullet, posting), bullet) for bullet in bullets), key=lambda item: -item[0]["score"]):
            shown = ", ".join(f"**{name}**" if name in parts["wanted"] else name for name in parts["shown"]) or "–"
            lines.append(f"| {parts['score']} | {parts['skills']} | {parts['substance']} | {parts['posting']} | {shown} | {bullet.replace('|', '/')} |")
    return "\n".join(lines).strip()


def weights_table():
    return "\n".join(["| Skill | Weight |", "|---|---:|", *(f"| {name} | {weight} |" for name, weight in sorted(WEIGHTS.items(), key=lambda item: (-item[1], item[0])))])


def main(argv=None):
    from core.context import private_input

    parser = argparse.ArgumentParser(description="Score every bullet of the master resume.")
    parser.add_argument("--capture", type=int, help="Score for this capture's posting; skills it names are shown in bold.")
    parser.add_argument("--output", help="Write the Markdown here instead of printing it.")
    args = parser.parse_args(argv)
    posting, title = "", "Bullet scores"
    if args.capture:
        from storage.postgres import connect

        with connect() as conn:
            row = conn.execute("SELECT title, company, description FROM public.linkedin_job_captures WHERE id = %s", (args.capture,)).fetchone()
        if row is None:
            raise SystemExit(f"Capture {args.capture} does not exist.")
        posting, title = f"{row[0]}\n{row[2]}", f"Bullet scores for capture {args.capture}: {row[0]}, {row[1] or 'company not stated'}"
    text = (f"# {title}\n\nScore = skills (up to {SKILLS_SHARE}) + substance (up to {SUBSTANCE_SHARE}) + posting (up to {POSTING_SHARE}). "
            "Change a weight under `[documents.skill_weights]` in `config/workflow.toml` and run this again.\n\n"
            f"## Skill weights\n\n{weights_table()}\n\n## Bullets\n\n{table(private_input('resume_master.md').read_text(encoding='utf-8'), posting)}\n")
    if args.output:
        from pathlib import Path

        Path(args.output).write_text(text, encoding="utf-8")
        print(f"Wrote {args.output}")
    else:
        print(text)


if __name__ == "__main__":
    main()
