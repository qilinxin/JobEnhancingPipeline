"""Keyword rules for community-board posts: which ones are technology roles and which are not job ads.

The boards carry every kind of work, so a post is captured only when its title or
its board category names a technology role. Posts from job seekers, training and
placement advertisements, likely scams and adult-entertainment ads are left out.
The rules use keywords only and make no model call.
"""

import re

# Python's \b treats Chinese characters as word characters, so "招聘java开发" would not
# match \bjava\b. English keywords use a boundary of "no ASCII letter on that side".
ASCII_BOUNDARY = r"(?:(?<![A-Za-z])(?=[A-Za-z])|(?<=[A-Za-z])(?![A-Za-z]))"


def keywords(pattern):
    return re.compile(pattern.replace(r"\b", ASCII_BOUNDARY), re.I)


SOFTWARE = keywords(
    r"程序员|程序猿|码农|软件工程|软件开发|开发工程师|开发人员|前端|后端|全栈|架构师|"
    r"(网站|小程序|系统|应用|app|web)\s*开发|"
    r"\b(developer|programmer)s?\b|"
    r"\b(software|backend|back[- ]end|frontend|front[- ]end|full[- ]?stack)\s*engineers?\b|"
    r"\bjava\b|\bspring\s?boot\b|\bdevops\b|\bSRE\b"
)
TECHNOLOGY = keywords(
    r"软件|算法|运维|测试工程师|数据(分析|工程|科学|库)|机器学习|人工智能|网络工程|网络安全|系统管理员|"
    r"信息技术|计算机|云计算|爬虫|技术支持|技术总监|"
    r"\b(data\s*(analyst|engineer|scientist)|machine\s*learning|system\s*administrator|sysadmin|"
    r"network\s*engineer|cyber\s*security|qa\s*engineer|test\s*engineer|tester|help\s?desk|"
    r"it\s*support|tech(nical)?\s*support|cloud\s*engineer|aws|azure|kubernetes|sql|python|"
    r"javascript|typescript|golang|kotlin|flutter|php)\b"
)
# IT and ICT count only in capitals, so the English word "it" does not match.
TECHNOLOGY_CAPITALS = re.compile(r"(?<![A-Za-z])(IT|ICT)(?![A-Za-z])")
# Internet cafe attendants are often filed under IT support.
NOT_TECHNOLOGY = re.compile(r"网吧|网管|网咖")

JOB_SEEKER = re.compile(r"求职|找工作|求一份|求兼职|求全职|寻.{0,6}工作|^找.{0,14}工作|本人.{0,12}(求|找)")
TRAINING_AD = keywords(
    r"证书|速拿|短期课程|课程报名|学费|求职辅导|保offer|背景提升|实习项目|简历修改|面试辅导|职业规划|"
    r"提前提高英文|名企内推|内推名额|成功案例|签约同学|安排.{0,6}(全职|工作|实习)|\bcareer\s+coach"
)
# Career-service firms advertise unnamed "multinational" openings to sell placement programs.
PLACEMENT_FIRM = keywords(r"\bcareers?\b|求职|职业规划|背景提升|内推")
LIKELY_SCAM = re.compile(
    r"线上\s*(运营|事务|客服|兼职|助理)|跨境\s*(电商客服|电商运营助理|对接)|电商\s*(运营代理|订单|客服)|订单处理|"
    r"居家|足不出户|无门槛|时间地点无限制|刷单|代理人员|网络兼职|手机兼职|在线销售支持|处理客户定单|商品上架"
)
ADULT_AD = re.compile(r"伴游|陪玩|私人公关|夜场|陪酒|陪侍|商务模特|小仙女|佳丽|KTV")
PR_ONLY = keywords(
    r"(仅限|只招|必须|需要?|要求|持有?)\s*(澳洲)?\s*(PR|公民|永居|绿卡)|PR\s*(或|/|and|or)\s*(公民|citizens?)|"
    r"citizens?\s*(or|/)\s*(permanent|PR)|permanent\s+residen(t|cy)\s*(or|/)\s*citizen|"
    r"must\s+be\s+(an?\s+)?australian\s+citizen"
)
# The sentence the database's citizenship rule recognises; added when only Chinese text states it.
PR_NOTE = "Must be an Australian citizen or permanent resident."

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
PHONE = re.compile(r"(?<!\d)(?:\+?61[\s-]?|0)[2-478](?:[\s-]?\d){8}(?!\d)")
WECHAT = re.compile(
    r"(?:微信号?|微\s*信|wechat(?:\s*id)?|weixin|vx|v信|加v|威信|薇信)\s*(?:号|id)?\s*[:：;；是为=\-\s]\s*"
    r"([A-Za-z0-9][A-Za-z0-9_-]{4,19})",
    re.I,
)
# A number some posters enter to get past a required field.
PLACEHOLDER_PHONES = {"0400000000"}


class Rejected(Exception):
    """The post is not a job advertisement worth capturing; the message says why."""


def is_technology_role(title, position=""):
    """Judge from the title and the board's position name; both are visible on a list page."""
    head = f"{title} {position}"
    if SOFTWARE.search(head):
        return True
    if TECHNOLOGY.search(head) or TECHNOLOGY_CAPITALS.search(head):
        return not NOT_TECHNOLOGY.search(title or "")
    return False


def rejection_reason(title, body="", company=""):
    """Why a post is left out, or None for a job advertisement."""
    text = f"{title}\n{body}"
    if JOB_SEEKER.search(title or ""):
        return "job seeker's post"
    if TRAINING_AD.search(text) or PLACEMENT_FIRM.search(company or ""):
        return "training or placement advertisement"
    if LIKELY_SCAM.search(title or "") or len(LIKELY_SCAM.findall(body or "")) >= 2:
        return "likely scam"
    if ADULT_AD.search(text):
        return "adult entertainment advertisement"
    return None


def requires_permanent_residency(visa="", text=""):
    """True when the text demands PR or citizenship, or the board's visa field accepts nothing else."""
    if PR_ONLY.search(text or ""):
        return True
    accepted = [part for part in re.split(r"[,，、/;；\s]+", visa or "") if part]
    return bool(accepted) and all(re.search(r"PR|公民|永居|绿卡", part, re.I) for part in accepted)


def unique(values):
    seen = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return seen


def normalize_phone(raw):
    digits = re.sub(r"\D", "", str(raw or ""))
    if digits.startswith("61") and len(digits) == 11:
        digits = "0" + digits[2:]
    elif len(digits) == 9 and digits[0] in "23478":
        # Some boards store the number as an integer and lose the leading zero.
        digits = "0" + digits
    return "" if digits in PLACEHOLDER_PHONES else digits


def contacts_in(text):
    text = text or ""
    return {
        "emails": unique(match.group(0).rstrip(".") for match in EMAIL.finditer(text)),
        "phones": unique(normalize_phone(match.group(0)) for match in PHONE.finditer(text)),
        "wechats": unique(match.group(1) for match in WECHAT.finditer(text)),
    }


def description_with_details(body, details=(), *, pr_required=False):
    """Append the listing's own fields to the post body, so the Job Library shows how to apply.

    `details` holds (label, value) pairs. Labels are English; values keep the board's wording.
    """
    lines = [f"{label}: {value}" for label, value in details if value]
    if pr_required and PR_NOTE not in (body or ""):
        lines.append(f"Work rights: {PR_NOTE}")
    if not lines:
        return (body or "").strip()
    return (body or "").strip() + "\n\nListing details\n" + "\n".join(lines)
