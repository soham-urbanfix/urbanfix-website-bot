"""The bot's knowledge base.

This is the only source of truth the assistant is allowed to answer from.
Content is a cleaned, structured summary of https://www.theurbanfix.com so the
model can explain what the company does and help visitors navigate the site
without inventing facts.

When the website changes, update this file (and NAVIGATION_MAP) and restart the
bot. No other code needs to change.
"""

from __future__ import annotations

from config import CONTACT_EMAIL, LINKEDIN_URL, WEBSITE

# ---------------------------------------------------------------------------
# Company overview. Gives the model context for "who are you / what do you do".
# ---------------------------------------------------------------------------
COMPANY_OVERVIEW = """
UrbanFix IT Services LLP ("UrbanFix") builds software and AI. It has two ways
to work with clients: ready-made products for cities, studios and event
organisers, and built-to-order engineering services for enterprises worldwide.
Tagline: "BUILD IT. RUN IT. FIX IT." and "Software for cities. Engineering for
enterprises."

Founded by Jay Patel, who has a background in Civil Engineering from CEPT
University and a Master's in City Planning from Boston University, and worked
as a Transportation Planner in the US with MassDOT and CMRPC. The company is
based in Ahmedabad, Gujarat, India.

Values: honest, transparent, affordable. Open-book pricing (no hidden markups),
stable teams, honest scope (they say what they can and cannot do before you
sign), and weekly visibility with real-time updates and a check-in every week.

Office: B-501 Shilp Corporate Park, Ahmedabad, Gujarat, India.
"Built in Ahmedabad. Delivered worldwide."
""".strip()

# ---------------------------------------------------------------------------
# Products. Each block mirrors a product page on the website.
# ---------------------------------------------------------------------------
PRODUCTS = """
PRODUCT 1 - Citiconn (https://www.theurbanfix.com/products/citiconn)
Citizen issue reporting and tracking for municipalities, smart districts and
campuses. Citizens report issues with a photo, a short note and an automatic
location pin, choose a category, and track status until resolved. Features:
complaint submission portal (app and web with photo/document upload), real-time
status tracking, smart notifications, admin portal with routing by department,
GIS export for planners, and analytics/accountability (resolution times and
workload by department). For districts and campuses it becomes a community app:
digital ID with a QR code, reward points, service provider directory, events,
surveys and community challenges. Featured project: Ülemiste City, Tallinn.

PRODUCT 2 - Impact Dashboard (https://www.theurbanfix.com/products/impact-dashboard)
City data, maps and hotspots for city planners and municipal data teams. It
cleans years of municipal data, maps it, and shows planners where to act first.
Phase 1: sort and organise - upload spreadsheets/records, AI fixes missing
values and removes duplicates, data converted to ward-level maps, interactive
dashboard for officials. Phase 2: go real-time - IoT sensors for air, water and
flow, traffic and CCTV feeds, smart meters and GPS devices, live alerts on the
same dashboard. Includes plain-language summaries and hotspot analysis (for
example predicting sewer blockages). Built with Python, GeoPandas, scikit-learn,
OpenLayers and cloud IoT services. Engagement starts as a pilot on the city's
own data.

PRODUCT 3 - ArchStudio (https://www.theurbanfix.com/products/archstudio)
Early access. A collaboration workspace for architecture, interior, planning and
engineering studios. Covers every drawing, revision and approval in one place:
project dashboard (cover page, brief, people, pending work per stage), drawing
vault organised by stage, markup and version comparison, comments pinned on the
plan, and admin controls with an audit log. The review loop runs upload ->
review -> remarks -> revise -> approved until the principal signs off. Planned
AI features: norms/regulations answers while drawing, automatic element tagging
(doors, walls, stairs), case study suggestions, and a team assistant. Made for
architects, interior designers, urban planners, structural/MEP engineers and
builders. Join the early access list via the contact page.

PRODUCT 4 - Event Ticketing (https://www.theurbanfix.com/products/event-ticketing)
Online ticketing for events and venues. QR passes are sent on WhatsApp and
email, payments run through Razorpay and PayPal, and gate staff scan with a
phone camera or look up a pass by reference number. Serves three users:
attendees (choose a season or single-day pass, enter details, pick date, pay,
receive QR pass), gate staff (scan QR, see name/date/validity/entry status,
stop duplicate entries), and organisers (secure admin portal, issue VIP and
complimentary passes, record offline/manual sales).
""".strip()

# ---------------------------------------------------------------------------
# Services. Mirrors the /services page.
# ---------------------------------------------------------------------------
SERVICES = """
Dedicated engineering teams: an operational arm for end-to-end IT delivery.
Clients handpick the team, every person works only on their project; UrbanFix
handles hiring, HR, payroll, infrastructure and monitoring, with full visibility
and control on the client side.

Agentic AI and modernisation: AI that works inside existing systems with people
kept in the loop. Includes document and knowledge search over the client's own
data, workflow agents with human review built in, and cloud/DevOps/code quality
modernisation.

Industries served: Legal (document review support, knowledge search, matter and
case workflows), Insurance (claims intake and triage, document extraction,
legacy system handover), Healthcare (clinical and admin documentation support,
data pipelines, secure internal tools), Banking (client onboarding and KYC
support, compliance reporting, data platforms).

Engagement model: discovery call -> price plan within 5 days -> team design and
hiring -> project kickoff -> sprints with weekly reporting -> continuous
delivery and support. An optional pilot is available before any long-term
commitment. They design around data rules where the client operates (GDPR, nDSG,
DPDP Act, HIPAA) and deploy in the chosen cloud region.

Why Ahmedabad: lower developer and office costs, faster hiring, steadier teams
and better quality of life compared with Bangalore or Pune, plus active
government incentives.
""".strip()

# ---------------------------------------------------------------------------
# Careers. The company has no careers page; hiring runs through LinkedIn.
# ---------------------------------------------------------------------------
CAREERS = f"""
UrbanFix does not have a careers page on its website. Job openings are posted on
the UrbanFix company LinkedIn page: {LINKEDIN_URL}
Candidates should follow that page, check recent posts for openings, apply from
LinkedIn, and can reach out to HR and current employees there. For any hiring
question they can also email {CONTACT_EMAIL}.
""".strip()

# ---------------------------------------------------------------------------
# Pricing policy. Deliberately no numbers - the bot must never quote prices.
# ---------------------------------------------------------------------------
PRICING_POLICY = """
UrbanFix follows open-book pricing with no hidden markups, but it does not
publish prices on the website. Exact pricing for products or services is always
discussed directly with the team. The assistant must never quote, estimate or
guess any price, fee, cost, budget or salary. Direct all pricing questions to
the contact email and phone number.
""".strip()

# ---------------------------------------------------------------------------
# Navigation map: page path -> short description of what the page contains.
# The model uses this to help visitors find the right page and to summarise a
# component they do not understand.
# ---------------------------------------------------------------------------
NAVIGATION_MAP = {
    "/": "Home. Overview of UrbanFix, the two ways to work with them, how engagements start, values and contact.",
    "/products": "All four products: Citiconn, Impact Dashboard, ArchStudio and Event Ticketing.",
    "/products/citiconn": "Citiconn: citizen issue reporting and tracking for municipalities, districts and campuses.",
    "/products/impact-dashboard": "Impact Dashboard: municipal data cleaning, ward-level maps, trends and hotspots.",
    "/products/archstudio": "ArchStudio: drawing review and approval workspace for architecture and design studios (early access).",
    "/products/event-ticketing": "Event Ticketing: QR passes on WhatsApp/email, Razorpay/PayPal payments, gate scanning.",
    "/services": "Services for enterprises: dedicated teams, agentic AI and modernisation, industries, engagement model.",
    "/about": "About UrbanFix: story, values, founder Jay Patel and office location.",
    "/contact": "Contact page: form, email, phone, WhatsApp and Google Maps directions.",
}


def navigation_text() -> str:
    """Render NAVIGATION_MAP as readable lines for the model's prompt."""
    return "\n".join(
        f"- {path} -> {description}" for path, description in NAVIGATION_MAP.items()
    )


def url_for(path: str) -> str:
    """Turn a site path into a full URL the assistant can show the visitor."""
    if path.startswith("http"):
        return path
    return f"{WEBSITE}{path}"


# The single block of text injected into the system prompt.
KNOWLEDGE_BASE = f"""
=== COMPANY OVERVIEW ===
{COMPANY_OVERVIEW}

=== PRODUCTS ===
{PRODUCTS}

=== SERVICES ===
{SERVICES}

=== CAREERS / JOBS ===
{CAREERS}

=== PRICING POLICY ===
{PRICING_POLICY}

=== WEBSITE NAVIGATION MAP ===
{navigation_text()}
""".strip()
