#!/usr/bin/env python3
"""
The Brief — your daily AI research digest
Run manually or schedule via cron / GitHub Actions.

Setup (one time):
  pip install anthropic feedparser requests

Then set environment variables:
  ANTHROPIC_API_KEY   — from console.anthropic.com
  GMAIL_SENDER        — your Gmail address (e.g. you@gmail.com)
  GMAIL_RECIPIENT     — where to send (can be same address)
  GMAIL_APP_PASSWORD  — 16-char app password from myaccount.google.com/apppasswords
"""

import os
import json
import datetime
import argparse
import textwrap
import feedparser
import requests
from anthropic import Anthropic

# ── Day → topic rotation ──────────────────────────────────────────────────────

SCHEDULE = {
    0: {  # Monday
        "topic": "Neuro / BCI / Bioelectronics",
        "emoji": "🧠",
        "keywords": ["brain computer interface", "BCI", "bioelectronics", "neuroprosthesis",
                     "neural decoding", "electrocorticography", "deep brain stimulation",
                     "transcranial", "neurostimulation", "neural implant"],
        "substack_queries": ["neurotech BCI bioelectronics", "brain computer interface research"],
    },
    1: {  # Tuesday
        "topic": "AI × Biology / Biomarkers / Biocomputing",
        "emoji": "🧬",
        "keywords": ["AI drug discovery", "protein structure", "biomarker", "single cell",
                     "foundation model biology", "AlphaFold", "genomics AI", "biocomputing",
                     "computational biology", "digital biomarker"],
        "substack_queries": ["AI biology drug discovery", "computational biology biomarkers"],
    },
    2: {  # Wednesday
        "topic": "Deep Tech — Semis / Energy / Robotics / Physics",
        "emoji": "⚡",
        "keywords": ["semiconductor", "TSMC", "chip shortage", "data center power",
                     "humanoid robot", "advanced packaging", "HBM memory",
                     "nuclear energy AI", "fusion energy", "quantum computing"],
        "substack_queries": ["semiconductor deep tech 2026", "robotics energy AI infrastructure"],
    },
    3: {  # Thursday
        "topic": "General Tech — Industry Pulse",
        "emoji": "📡",
        "keywords": ["agentic AI", "large language model", "AI startup funding",
                     "enterprise AI", "open source model", "AI regulation",
                     "foundation model release", "AI infrastructure"],
        "substack_queries": ["AI industry news 2026", "tech startup AI funding"],
    },
    4: {  # Friday
        "topic": "Wildcard — Cross-cutting Themes",
        "emoji": "🔀",
        "keywords": ["longevity", "synthetic biology", "climate tech", "space tech",
                     "AI safety", "emerging technology", "biotech funding",
                     "frontier science", "convergence technology"],
        "substack_queries": ["emerging tech frontier science", "longevity biotech AI convergence"],
    },
    5: {  # Saturday
        "topic": "Weekend Reads — Best of the Week",
        "emoji": "📖",
        "keywords": ["research breakthrough", "science discovery", "technology innovation",
                     "startup funding", "AI biology neuroscience"],
        "substack_queries": ["science tech weekly digest"],
    },
    6: {  # Sunday
        "topic": "Sunday Long Read — Big Picture",
        "emoji": "🌅",
        "keywords": ["future technology", "science philosophy", "AI society",
                     "biology future", "deep tech vision"],
        "substack_queries": ["technology future essay long read"],
    },
}

# ── RSS feeds ─────────────────────────────────────────────────────────────────

RSS_FEEDS = [
    # Science
    ("Nature News", "https://www.nature.com/nature.rss"),
    ("Nature Neuroscience", "https://www.nature.com/neuro.rss"),
    ("Nature Biotechnology", "https://www.nature.com/nbt.rss"),
    ("Science AAAS", "https://www.science.org/rss/news_current.xml"),
    # Tech/news
    ("STAT News", "https://www.statnews.com/feed/"),
    ("TechCrunch", "https://techcrunch.com/feed/"),
    ("IEEE Spectrum", "https://spectrum.ieee.org/feeds/feed.rss"),
    ("MIT Tech Review", "https://www.technologyreview.com/feed/"),
    # VC / industry
    ("Bessemer VP Atlas", "https://www.bvp.com/atlas/rss.xml"),
    ("a16z Bio", "https://a16z.com/tag/bio/feed/"),
]

ARXIV_API = "https://export.arxiv.org/api/query"
ARXIV_CATS = ["cs.NE", "cs.LG", "q-bio", "eess.SP", "cond-mat"]


# ── Fetchers ──────────────────────────────────────────────────────────────────

def fetch_rss(max_per_feed: int = 8) -> list[dict]:
    items = []
    for source_name, url in RSS_FEEDS:
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:max_per_feed]:
                items.append({
                    "source": source_name,
                    "title": entry.get("title", ""),
                    "summary": entry.get("summary", entry.get("description", ""))[:600],
                    "url": entry.get("link", ""),
                    "published": entry.get("published", ""),
                })
        except Exception as e:
            print(f"  [rss] {source_name} failed: {e}")
    return items


def fetch_arxiv(keywords: list[str], max_results: int = 15) -> list[dict]:
    query = " OR ".join(f'ti:"{kw}"' for kw in keywords[:5])
    params = {
        "search_query": query,
        "start": 0,
        "max_results": max_results,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    try:
        r = requests.get(ARXIV_API, params=params, timeout=15)
        import xml.etree.ElementTree as ET
        root = ET.fromstring(r.text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        papers = []
        for entry in root.findall("atom:entry", ns):
            title = entry.find("atom:title", ns).text.strip().replace("\n", " ")
            abstract = entry.find("atom:summary", ns).text.strip()[:500]
            link = entry.find("atom:id", ns).text.strip()
            published = entry.find("atom:published", ns).text[:10]
            authors = [a.find("atom:name", ns).text for a in entry.findall("atom:author", ns)[:3]]
            papers.append({
                "source": "arXiv",
                "title": title,
                "summary": abstract,
                "url": link,
                "published": published,
                "authors": ", ".join(authors),
            })
        return papers
    except Exception as e:
        print(f"  [arxiv] failed: {e}")
        return []


# ── Claude summarizer ─────────────────────────────────────────────────────────

def summarize_with_claude(raw_items: list[dict], topic_config: dict, today: str) -> dict:
    client = Anthropic()

    topic = topic_config["topic"]
    keywords = topic_config["keywords"]

    # Format raw items for the prompt
    items_text = ""
    for i, item in enumerate(raw_items):
        items_text += f"\n[{i+1}] SOURCE: {item['source']}\nTITLE: {item['title']}\nSUMMARY: {item['summary']}\nURL: {item['url']}\nDATE: {item.get('published','')}\n"

    system = textwrap.dedent("""
        You are the editor of "The Brief" — a daily research digest for a VC investor and aspiring founder
        who is deeply interested in science and deep tech. Your job is to curate and synthesize a morning
        digest that can be read in 5 minutes but links to deeper reading.

        The reader is intellectually curious, technically literate, and has a VC/founder lens.
        They want to know: what's new, what does it mean, and what's the market/investment signal.

        Output format — respond ONLY with valid JSON, no markdown fences, exactly this structure:
        {
          "lede": "2-3 sentence synthesis of the most important theme or trend this week across all items",
          "research": [
            {
              "title": "...",
              "source": "...",
              "url": "...",
              "summary": "2 sentence plain-english summary of the finding",
              "why_it_matters": "1 sentence on scientific significance"
            }
          ],
          "commentary": [
            {
              "title": "...",
              "source": "...",
              "url": "...",
              "summary": "2 sentence summary of the take or argument",
              "vc_take": "1 sentence investor/founder angle"
            }
          ],
          "market": [
            {
              "title": "...",
              "source": "...",
              "url": "...",
              "summary": "2 sentence summary of the news",
              "signal": "1 sentence on what this means for the market or investment landscape"
            }
          ]
        }

        Rules:
        - Select 3-4 items per section (research / commentary / market). Total ~9-10 items.
        - Only include items clearly relevant to today's topic. Drop irrelevant ones entirely.
        - research = new papers, preprints, academic findings
        - commentary = Substack posts, op-eds, analysis pieces, blog posts
        - market = funding rounds, acquisitions, partnerships, regulatory news, product launches
        - If a section has fewer than 2 relevant items, include the best 1 and note scarcity honestly.
        - The lede should connect dots across all three sections — what does it all add up to?
        - Be direct and specific. No filler phrases like "in an exciting development".
    """)

    user = f"""Today is {today}. Today's topic: {topic}
Relevant keywords to prioritize: {', '.join(keywords[:8])}

Here are {len(raw_items)} raw items fetched from RSS feeds and arXiv. Select the best ones and organize them:

{items_text}
"""

    print("  [claude] Summarizing with Claude...")
    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=3000,
        system=system,
        messages=[{"role": "user", "content": user}],
    )

    raw = response.content[0].text.strip()
    # Strip any accidental markdown fences
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    return json.loads(raw)


# ── Email builder ─────────────────────────────────────────────────────────────

def build_html_email(digest: dict, topic_config: dict, today_str: str) -> tuple[str, str]:
    """Returns (subject, html_body)"""
    topic = topic_config["topic"]
    emoji = topic_config["emoji"]
    lede = digest.get("lede", "")
    research = digest.get("research", [])
    commentary = digest.get("commentary", [])
    market = digest.get("market", [])

    subject = f"{emoji} The Brief — {topic} | {today_str}"

    def section_html(items: list[dict], section_type: str) -> str:
        if not items:
            return ""
        icons = {"research": "🔬", "commentary": "💬", "market": "📈"}
        headers = {"research": "New Research", "commentary": "What People Are Saying", "market": "Market Signal"}
        take_key = {"research": "why_it_matters", "commentary": "vc_take", "market": "signal"}

        icon = icons[section_type]
        header = headers[section_type]
        key = take_key[section_type]

        html = f"""
        <tr><td style="padding: 28px 0 12px;">
          <p style="margin:0; font-size:11px; font-weight:600; letter-spacing:0.08em;
             text-transform:uppercase; color:#7F77DD;">{icon} {header}</p>
        </td></tr>"""

        for item in items:
            take = item.get(key, "")
            html += f"""
        <tr><td style="padding: 0 0 20px;">
          <table width="100%" cellpadding="0" cellspacing="0">
            <tr><td style="padding:16px; background:#f9f9fb; border-radius:8px;
               border-left:3px solid #7F77DD;">
              <p style="margin:0 0 6px; font-size:13px; color:#666;">
                {item.get('source','')}</p>
              <p style="margin:0 0 8px;">
                <a href="{item.get('url','#')}" style="font-size:15px; font-weight:600;
                   color:#1a1a2e; text-decoration:none; line-height:1.4;">
                  {item.get('title','')}</a></p>
              <p style="margin:0 0 8px; font-size:14px; color:#444; line-height:1.6;">
                {item.get('summary','')}</p>
              <p style="margin:0; font-size:13px; color:#534AB7; font-style:italic;">
                {take}</p>
            </td></tr>
          </table>
        </td></tr>"""
        return html

    html = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
</head>
<body style="margin:0; padding:0; background:#f0f0f5; font-family:-apple-system,BlinkMacSystemFont,
  'Segoe UI',Helvetica,Arial,sans-serif;">
<table width="100%" cellpadding="0" cellspacing="0" bgcolor="#f0f0f5">
<tr><td align="center" style="padding:32px 16px;">
<table width="600" cellpadding="0" cellspacing="0"
  style="background:#ffffff; border-radius:12px; overflow:hidden;
  box-shadow:0 2px 8px rgba(0,0,0,0.08);">

  <!-- Header -->
  <tr><td style="background:linear-gradient(135deg,#1a1a2e,#2d2b55);
    padding:28px 32px;">
    <p style="margin:0 0 4px; font-size:22px; font-weight:700; color:#ffffff;
      letter-spacing:-0.5px;">The <span style="color:#a89fee;">Brief</span></p>
    <p style="margin:0; font-size:13px; color:#a89fee;">
      {emoji} {topic} &nbsp;·&nbsp; {today_str}</p>
  </td></tr>

  <!-- Lede -->
  <tr><td style="padding:24px 32px 0;">
    <p style="margin:0 0 6px; font-size:11px; font-weight:600; letter-spacing:0.08em;
      text-transform:uppercase; color:#999;">This week in brief</p>
    <p style="margin:0; font-size:16px; line-height:1.7; color:#1a1a2e;
      font-weight:400; border-bottom:1px solid #eee; padding-bottom:20px;">
      {lede}</p>
  </td></tr>

  <!-- Sections -->
  <tr><td style="padding:4px 32px 24px;">
    <table width="100%" cellpadding="0" cellspacing="0">
      {section_html(research, 'research')}
      {section_html(commentary, 'commentary')}
      {section_html(market, 'market')}
    </table>
  </td></tr>

  <!-- Footer -->
  <tr><td style="background:#f9f9fb; padding:20px 32px;
    border-top:1px solid #eee;">
    <p style="margin:0; font-size:12px; color:#999; line-height:1.6;">
      The Brief · your daily deep-tech research digest<br>
      Generated {today_str} · 
      <a href="#" style="color:#7F77DD; text-decoration:none;">unsubscribe</a>
    </p>
  </td></tr>

</table>
</td></tr>
</table>
</body></html>"""

    return subject, html


# ── Email sender (Resend) ─────────────────────────────────────────────────────

def send_gmail(subject: str, html_body: str, sender: str, recipient: str):
    """Send via Resend API. Sign up free at resend.com and set RESEND_API_KEY.
    Until you verify a domain, set GMAIL_SENDER=onboarding@resend.dev
    (can only send to your own verified email address in test mode).
    """
    import resend

    resend.api_key = os.environ.get("RESEND_API_KEY")
    if not resend.api_key:
        raise ValueError("RESEND_API_KEY env var not set. Get one free at resend.com")

    resend.Emails.send({
        "from": f"The Brief <{sender}>",
        "to": [recipient],
        "subject": subject,
        "html": html_body,
    })

    print(f"  [resend] Sent: {subject}")


# ── JSON output for web app ───────────────────────────────────────────────────

def save_digest_json(digest: dict, topic_config: dict, today_str: str, path: str = "digest.json"):
    output = {
        "generated": today_str,
        "topic": topic_config["topic"],
        "emoji": topic_config["emoji"],
        **digest,
    }
    with open(path, "w") as f:
        json.dump(output, f, indent=2)
    print(f"  [json] Saved to {path}")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="The Brief — daily digest runner")
    parser.add_argument("--day", type=int, default=None,
                        help="Override day of week (0=Mon … 6=Sun)")
    parser.add_argument("--no-email", action="store_true", help="Skip sending email")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print digest to console, skip email + JSON")
    args = parser.parse_args()

    today = datetime.date.today()
    today_str = today.strftime("%A, %b %-d %Y")
    day_idx = args.day if args.day is not None else today.weekday()
    topic_config = SCHEDULE[day_idx]

    print(f"\n📰 The Brief — {topic_config['emoji']} {topic_config['topic']} | {today_str}")
    print("─" * 60)

    # 1. Fetch
    print("\n[1/3] Fetching sources...")
    rss_items = fetch_rss(max_per_feed=6)
    arxiv_items = fetch_arxiv(topic_config["keywords"], max_results=12)
    all_items = rss_items + arxiv_items
    print(f"  Fetched {len(rss_items)} RSS + {len(arxiv_items)} arXiv = {len(all_items)} total")

    # 2. Summarize
    print("\n[2/3] Summarizing with Claude...")
    digest = summarize_with_claude(all_items, topic_config, today_str)
    n = (len(digest.get("research",[])) +
         len(digest.get("commentary",[])) +
         len(digest.get("market",[])))
    print(f"  → {n} items selected across 3 sections")

    if args.dry_run:
        print("\n── DIGEST PREVIEW ──────────────────────────────────────")
        print(f"\nLEDE: {digest['lede']}\n")
        for section in ["research", "commentary", "market"]:
            print(f"\n{'🔬' if section=='research' else '💬' if section=='commentary' else '📈'} {section.upper()}")
            for item in digest.get(section, []):
                print(f"  • {item['title']} [{item['source']}]")
                print(f"    {item['summary'][:120]}...")
        return

    # 3. Save JSON
    save_digest_json(digest, topic_config, today_str)

    # 4. Send email
    if not args.no_email:
        sender = os.environ.get("GMAIL_SENDER")
        recipient = os.environ.get("GMAIL_RECIPIENT", sender)
        if not sender:
            print("  [gmail] GMAIL_SENDER not set — skipping email")
        else:
            print("\n[3/3] Sending email...")
            subject, html = build_html_email(digest, topic_config, today_str)
            send_gmail(subject, html, sender, recipient)

    print("\n✅ Done.\n")


if __name__ == "__main__":
    main()
