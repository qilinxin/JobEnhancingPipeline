"""Original composite roles inspired by capture themes, with public evidence summaries."""
from scoring.requirements import calculate_requirements

# Each requirement records the rubric dimension, required and evidenced depth,
# original requirement wording, and a sanitised summary of the supporting work.
SAMPLES = {
    "java-payments": (
        "Senior Java Engineer · Payments Platform", "P",
        "Build a service that reconciles incoming payments and exposes their status to operations. "
        "Own the release from API design to production support and work with analysts to resolve exceptions.",
        (
            ("Java / Spring Boot", "technical", 3, 3, "Build Spring Boot services for payment processing.", "Delivered Spring Boot services for financial workflows."),
            ("PostgreSQL", "technical", 3, 3, "Design PostgreSQL queries for reconciliation.", "Migrated relational workloads to PostgreSQL and worked with SQL."),
            ("Kafka", "technical", 3, 0, "Develop Kafka consumers for transaction events.", ""),
            ("Delivery ownership", "experience", 3, 3, "Coordinate testing and release of service changes.", "Coordinated interface delivery, UAT, releases and production support."),
            ("Financial workflows", "domain", 3, 3, "Understand financial processing and reconciliation.", "Developed treasury, payment and approval workflows."),
            ("Cloud operations", "preferred", 3, 2, "Support workloads running in a cloud environment.", "Built load testing and observability tools in a Kubernetes internship."),
        ),
    ),
    "full-stack-workflow": (
        "Full Stack Engineer · Operations Portal", "W",
        "Build an internal portal that helps operations staff review requests and resolve exceptions. "
        "Deliver accessible forms, auditable workflow transitions and backend services for the portal.",
        (
            ("Angular", "technical", 3, 3, "Build Angular forms and integrate them with APIs.", "Developed Angular frontend features backed by APIs."),
            ("Spring Boot", "technical", 3, 3, "Build Spring Boot APIs for request processing.", "Implemented Java and Spring Boot APIs for business applications."),
            ("TypeScript", "technical", 3, 0, "Maintain a typed TypeScript UI component library.", ""),
            ("Feature delivery", "experience", 3, 3, "Take portal changes from requirements through UAT.", "Delivered frontend and backend changes and coordinated UAT."),
            ("Approval workflows", "domain", 3, 3, "Design auditable approval steps and exception states.", "Implemented approval steps and workflow controls for finance applications."),
            ("Git", "preferred", 2, 2, "Use Git to review changes and track revisions.", "Used Git for version control and delivery."),
        ),
    ),
    "enterprise-integration": (
        "Software Engineer · Enterprise Integration", "I",
        "Connect a customer platform to internal account and billing services. "
        "Design reliable interfaces, document data flows and help operations trace failed transfers.",
        (
            ("Java REST APIs", "technical", 3, 3, "Design Java REST integrations between enterprise applications.", "Built Java APIs across systems and integrated frontend clients."),
            ("SQL", "technical", 3, 3, "Use SQL to reconcile transferred records.", "Used SQL for database work and resolving production issues."),
            ("Salesforce", "technical", 3, 0, "Build and maintain Salesforce integrations.", ""),
            ("Production support", "experience", 3, 3, "Own investigation and release of integration fixes.", "Supported releases and investigated production defects."),
            ("Enterprise workflows", "domain", 3, 3, "Map interfaces across operational approval processes.", "Integrated services involved in financial approvals."),
            ("OAuth 2.0", "preferred", 3, 3, "Secure API access using OAuth 2.0 and JWT.", "Implemented OAuth 2.0 and JWT access controls."),
        ),
    ),
    "cloud-reliability": (
        "Software Engineer · Cloud Reliability", "C",
        "Improve the reliability of application services by measuring behaviour under load, tuning deployment "
        "settings and giving engineers useful dashboards. Work with application teams on repeatable releases.",
        (
            ("Kubernetes", "technical", 3, 3, "Run and tune containerised workloads in Kubernetes.", "Tested Kubernetes workloads and analysed autoscaling behaviour during an internship."),
            ("Prometheus / Grafana", "technical", 3, 3, "Instrument workloads and build operational dashboards.", "Built Prometheus and Grafana dashboards for application metrics."),
            ("Terraform", "technical", 3, 0, "Maintain infrastructure using Terraform.", ""),
            ("Production platform ownership", "experience", 4, 2, "Lead production platform operations and on-call.", "Supported application production issues and tested platforms during an internship."),
            ("Performance diagnosis", "domain", 3, 3, "Use load tests and metrics to investigate bottlenecks.", "Ran load tests and evaluated application performance and scaling."),
            ("AWS", "preferred", 3, 2, "Operate AWS workloads in production.", "AWS architecture knowledge and certification support partial credit."),
        ),
    ),
    "secure-api": (
        "Senior Backend Engineer · Identity and APIs", "S",
        "Build APIs that provide access to customer services and centralise authorisation decisions. "
        "Add consistent error handling and diagnostics so support teams can investigate failures.",
        (
            ("Spring Boot / REST", "technical", 3, 3, "Implement REST services using Spring Boot.", "Implemented Java and Spring Boot backend services."),
            ("OAuth 2.0 / JWT", "technical", 3, 3, "Implement OAuth 2.0 and JWT access controls.", "Implemented OAuth 2.0, JWT and OpenID Connect for service access."),
            ("GraphQL", "technical", 2, 0, "Develop and operate GraphQL endpoints.", ""),
            ("Release and support", "experience", 3, 3, "Review changes, release them and troubleshoot production incidents.", "Reviewed changes, supported releases and investigated application incidents."),
            ("Application security", "domain", 3, 3, "Work with access control and application security requirements.", "Delivered access control and worked on a web application firewall."),
            ("CI/CD", "preferred", 3, 3, "Automate build and deployment checks.", "Used CI/CD in software delivery and release workflows."),
        ),
    ),
}


# Representative source links for the composite themes, not the sample roles.
SAMPLE_REFERENCES = {
    "java-payments": ("SEEK", "https://www.seek.com.au/job/96055342"),
    "full-stack-workflow": ("LinkedIn", "https://www.linkedin.com/jobs/view/4493611695/"),
    "enterprise-integration": ("LinkedIn", "https://www.linkedin.com/jobs/view/4493553389/"),
    "cloud-reliability": ("SEEK", "https://www.seek.com.au/job/96044267"),
    "secure-api": ("LinkedIn", "https://www.linkedin.com/jobs/view/4493603667/"),
}


def sample_job(slug):
    title, company, summary, requirements = SAMPLES[slug]
    items = [
        dict(name=name, category=category, required_level=required, evidence_level=evidence,
             jd_quote=requirement, resume_quote=proof,
             explanation="No verified evidence for this requirement." if not evidence else "")
        for name, category, required, evidence, requirement, proof in requirements
    ]
    description = summary + "\n\n" + "\n".join(item["jd_quote"] for item in items)
    score, ledger, _ = calculate_requirements(
        items, description, "\n".join(item["resume_quote"] for item in items)
    )
    source_label, source_url = SAMPLE_REFERENCES[slug]
    return dict(source_label=source_label, source_url=source_url, sample_slug=slug, title=title, company=company, location="Sydney · Hybrid",
                city="Sydney", display_score=score, description=description, summary=summary,
                key_technologies=[item["name"] for item in items if item["category"] == "technical"],
                delivery_reviewed_at=True, reviewed_delivery_model="In-house", ledger=ledger)


def sample_rows():
    return sorted((sample_job(slug) for slug in SAMPLES),
                  key=lambda row: row["display_score"], reverse=True)
