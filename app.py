import os
import re
import json
import time
import hashlib
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import requests
import streamlit as st
from gtts import gTTS

try:
    from openai import OpenAI
except Exception:
    OpenAI = None

st.set_page_config(page_title="GenAI Radio", page_icon="🎙️", layout="wide")

# -------------------- STYLE --------------------
st.markdown("""
<style>
.stApp {background: linear-gradient(135deg,#100d24 0%,#17112f 55%,#21133b 100%); color:#f7f4ff;}
[data-testid="stSidebar"] {background:#100d24;}
h1,h2,h3 {color:#ffffff !important;}
p, label, li {color:#e8e2f5;}
.hero {padding:26px 28px;border:1px solid #514078;border-radius:20px;
background:linear-gradient(120deg,#33205c,#1a1736);margin-bottom:18px;}
.hero-title {font-size:38px;font-weight:800;color:white;letter-spacing:-1px;}
.hero-sub {font-size:16px;color:#d8ccef;}
.story {padding:16px;border:1px solid #493965;border-radius:14px;background:#1c1731;margin:10px 0;}
.pill {display:inline-block;padding:4px 10px;border-radius:30px;background:#39265c;color:#e8d9ff;font-size:12px;margin-right:6px;}
.small-muted {color:#b9adcf;font-size:13px;}
div[data-testid="stMetric"] {background:#211a39;padding:12px;border:1px solid #45345f;border-radius:12px;}
.stButton>button {border-radius:12px;font-weight:700;}
</style>
""", unsafe_allow_html=True)

TOPICS = {
    "National Affairs": "India government parliament policy national affairs",
    "International Affairs": "international relations diplomacy global affairs",
    "Economy & Banking": "India economy banking RBI finance business",
    "Science & Technology": "science technology artificial intelligence space research",
    "Environment": "climate environment biodiversity energy",
    "Sports & Awards": "sports tournaments awards achievements",
    "Current Affairs": "India latest current affairs important news",
    "Entertainment": "entertainment cinema culture",
    "History & Culture": "history culture heritage"
}
USER_TOPICS = ["Current Affairs", "Sports & Awards", "Entertainment",
               "Science & Technology", "Economy & Banking", "Environment",
               "International Affairs", "National Affairs", "History & Culture"]
LANGUAGES = {"English": "en", "Hindi": "hi", "Telugu": "te"}
DURATION_OPTIONS = [1, 3, 5, 10, 15]

if "articles" not in st.session_state: st.session_state.articles = []
if "selected" not in st.session_state: st.session_state.selected = []
if "segments" not in st.session_state: st.session_state.segments = []
if "script" not in st.session_state: st.session_state.script = ""
if "audio_bytes" not in st.session_state: st.session_state.audio_bytes = None
if "quiz" not in st.session_state: st.session_state.quiz = []
if "answers" not in st.session_state: st.session_state.answers = {}
if "score" not in st.session_state: st.session_state.score = None
if "generated_at" not in st.session_state: st.session_state.generated_at = None

# -------------------- HELPERS --------------------
def clean_text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()

def parse_date(value):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception:
        return None

def fetch_gnews(api_key, query, hours=72, max_results=10):
    # First diagnose the API without a date range. Some GNews plans restrict
    # historical/date filtering, so we avoid a date parameter here.
    params = {
        "q": query,
        "lang": "en",
        "max": min(max_results, 10),
        "sortby": "publishedAt",
        "apikey": api_key
    }
    response = requests.get(
        "https://gnews.io/api/v4/search",
        params=params,
        timeout=25
    )
    if response.status_code != 200:
        try:
            payload = response.json()
            detail = payload.get("errors") or payload.get("message") or response.text
        except Exception:
            detail = response.text
        raise RuntimeError(f"GNews error {response.status_code}: {detail}")

    payload = response.json()
    articles = payload.get("articles", [])
    # Apply the selected time window locally, based on the returned publication date.
    # GNews Free may still omit the most recent 12 hours because of its plan delay.
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    filtered = []
    for article in articles:
        published = parse_date(article.get("publishedAt", ""))
        if published is None or published >= cutoff:
            filtered.append(article)
    # If the selected window yields no matches, return the actual API results
    # rather than falsely reporting that the API returned no articles.
    return filtered if filtered else articles

def normalize_article(raw, category):
    source = raw.get("source") or {}
    return {
        "title": clean_text(raw.get("title")),
        "description": clean_text(raw.get("description")),
        "content": clean_text(raw.get("content")),
        "url": raw.get("url", ""),
        "image": raw.get("image", ""),
        "publishedAt": raw.get("publishedAt", ""),
        "source": clean_text(source.get("name") or urlparse(raw.get("url","")).netloc),
        "category": category
    }

def deduplicate(items):
    seen, result = set(), []
    for a in items:
        key = re.sub(r"[^a-z0-9]", "", a["title"].lower())
        if key and key not in seen:
            seen.add(key)
            result.append(a)
    return result

def importance_score(article):
    text = (article["title"] + " " + article["description"]).lower()
    high_terms = ["supreme court", "parliament", "bill", "act", "budget", "rbi",
                  "reserve bank", "election", "cabinet", "ministry", "treaty",
                  "summit", "climate", "isro", " nasa ", "missile", "report",
                  "scheme", "policy", " gdp", "inflation", "un", "world bank"]
    score = 0
    for term in high_terms:
        if term in text: score += 2
    if article["category"] in ["National Affairs", "International Affairs", "Economy & Banking",
                               "Science & Technology", "Environment"]:
        score += 2
    if len(article["description"]) > 100: score += 1
    return score

def rank_with_ai(articles, openai_key):
    if not openai_key or OpenAI is None:
        return sorted(articles, key=importance_score, reverse=True)
    try:
        client = OpenAI(api_key=openai_key)
        compact = [{"id": i, "title": a["title"], "description": a["description"],
                    "category": a["category"], "source": a["source"]} for i, a in enumerate(articles)]
        prompt = """Rank these real supplied news articles for competitive-exam current affairs.
Return ONLY JSON: {"ranking":[{"id":0,"priority":"High","reason":"short reason"}]}.
Choose the most consequential, factual, policy/science/economy/international/public-interest stories.
Avoid celebrity gossip, routine local incidents, duplicates and trivial stories. Balance categories.
Do not invent facts. Only use the supplied IDs.
Articles: """ + json.dumps(compact, ensure_ascii=False)
        result = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role":"system","content":"You are a careful current-affairs editor."},
                      {"role":"user","content":prompt}],
            response_format={"type":"json_object"},
            temperature=0.2
        )
        data = json.loads(result.choices[0].message.content)
        mapping = {int(x["id"]): x for x in data.get("ranking", [])}
        ordered = []
        for i, a in enumerate(articles):
            if i in mapping:
                b = dict(a)
                b["priority"] = mapping[i].get("priority", "Medium")
                b["reason"] = mapping[i].get("reason", "")
                b["_rank"] = len(ordered)
                ordered.append(b)
        if ordered:
            return ordered
    except Exception:
        pass
    return sorted(articles, key=importance_score, reverse=True)

def select_balanced(ranked, limit=8):
    chosen, categories = [], set()
    for a in ranked:
        if a["category"] not in categories and len(chosen) < limit:
            chosen.append(a); categories.add(a["category"])
    for a in ranked:
        if a not in chosen and len(chosen) < limit:
            chosen.append(a)
    for a in chosen:
        if "priority" not in a:
            a["priority"] = "High" if importance_score(a) >= 5 else ("Medium" if importance_score(a) >= 2 else "Low")
            a["reason"] = "Selected using topic relevance and public-interest signals."
    return chosen

def call_openai(prompt, key, temperature=0.4):
    if not key or OpenAI is None:
        return None
    client = OpenAI(api_key=key)
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role":"system","content":"You create accurate, clear educational current-affairs content. Never invent news facts."},
                  {"role":"user","content":prompt}],
        temperature=temperature
    )
    return response.choices[0].message.content

def make_segments(articles, key, language, duration, depth):
    names = {"English":"English", "Hindi":"Hindi", "Telugu":"Telugu"}
    target_words = max(100, duration * 125)
    compact = [{"id":i+1,"title":a["title"],"description":a["description"],
                "source":a["source"],"date":a["publishedAt"],"category":a["category"]}
               for i,a in enumerate(articles)]
    prompt = f"""Write a spoken current-affairs podcast in {names[language]}.
Target length about {target_words} words for a {duration}-minute podcast.
Detail level: {depth}.
Use ONLY these supplied stories. Do not add external facts, dates, numbers or claims.
Explain what happened, why it matters, relevant background and exam relevance when supported.
Keep proper names recognizable. Avoid repeating the same points.
Return ONLY JSON: {{"intro":"...","stories":[{{"id":1,"spoken":"..."}}],"outro":"..."}}.
Include every story ID exactly once. All spoken text must be in {names[language]}.
Stories: {json.dumps(compact, ensure_ascii=False)}"""
    text = call_openai(prompt, key, 0.35)
    if text:
        try:
            data = json.loads(text)
            by_id = {int(x["id"]): clean_text(x["spoken"]) for x in data.get("stories", [])}
            segments = []
            for i,a in enumerate(articles,1):
                segments.append({"article":a, "spoken":by_id.get(i, a["title"] + ". " + a["description"])})
            return clean_text(data.get("intro")), segments, clean_text(data.get("outro"))
        except Exception:
            pass
    # Honest fallback: source facts only; no generated background.
    intro = {"English":"Welcome to GenAI Radio. Here are your selected current-affairs stories.",
             "Hindi":"GenAI Radio में आपका स्वागत है। आज की महत्वपूर्ण खबरें सुनिए।",
             "Telugu":"GenAI Radioకు స్వాగతం. ఈరోజు ముఖ్యమైన వార్తలను తెలుసుకుందాం."}[language]
    segments = []
    for a in articles:
        spoken = a["title"] + ". " + (a["description"] or a["content"] or "")
        segments.append({"article":a, "spoken":spoken})
    outro = {"English":"That is your briefing. Read the linked original reports for more detail.",
             "Hindi":"यह आपका समाचार सारांश था। अधिक जानकारी के लिए दिए गए स्रोत पढ़ें।",
             "Telugu":"ఇది మీ వార్తల సంక్షిప్త వివరణ. మరింత సమాచారం కోసం మూల కథనాలను చదవండి."}[language]
    return intro, segments, outro

def make_quiz(articles, key, language):
    compact = [{"id":i+1,"title":a["title"],"description":a["description"],"url":a["url"]}
               for i,a in enumerate(articles)]
    prompt = f"""Create 5 multiple-choice competitive-exam questions in {language} using ONLY the supplied news.
Return JSON: {{"questions":[{{"question":"...","options":["A","B","C","D"],"answer":0,"explanation":"...","story_id":1}}]}}.
Each answer is zero-based. Ensure every answer is supported by supplied text. If information is insufficient, ask about the headline/topic rather than inventing facts.
Stories: {json.dumps(compact, ensure_ascii=False)}"""
    raw = call_openai(prompt, key, 0.2)
    if raw:
        try:
            qs = json.loads(raw).get("questions", [])
            for q in qs:
                sid = int(q.get("story_id",1))-1
                q["source_url"] = articles[sid]["url"] if 0 <= sid < len(articles) else articles[0]["url"]
            return qs[:5]
        except Exception:
            pass
    # Simple fallback questions, clearly tied to supplied headlines.
    qs = []
    for i,a in enumerate(articles[:5]):
        qs.append({"question": f"Which topic is covered by this report: {a['title']}?",
                   "options":[a["category"],"Personal finance tips","Cooking","Travel planning"],
                   "answer":0,
                   "explanation":"This question checks recognition of the category assigned to the selected report.",
                   "source_url":a["url"]})
    return qs

def render_story(a, show_reason=True):
    date = parse_date(a.get("publishedAt",""))
    date_text = date.strftime("%d %b %Y, %H:%M UTC") if date else "Date unavailable"
    st.markdown('<div class="story">', unsafe_allow_html=True)
    st.markdown(f"**{a['title']}**")
    st.markdown(f'<span class="pill">{a.get("priority","Medium")} priority</span><span class="pill">{a["category"]}</span>', unsafe_allow_html=True)
    if a.get("description"): st.write(a["description"])
    st.markdown(f'<div class="small-muted">Source: {a["source"]} · Published: {date_text}</div>', unsafe_allow_html=True)
    if show_reason and a.get("reason"): st.caption("Why selected: " + a["reason"])
    if a.get("url"): st.markdown(f"[Read original article ↗]({a['url']})")
    st.markdown('</div>', unsafe_allow_html=True)

# -------------------- SIDEBAR --------------------
st.sidebar.markdown("## 🎙️ GenAI Radio")
st.sidebar.caption("Your personalized current-affairs briefing")
gnews_key = st.sidebar.text_input("GNews API key", type="password", help="Your key stays in this local app session. Never share it in chat.")
openai_key = st.sidebar.text_input("OpenAI API key (optional)", type="password", help="Needed for AI ranking, full language translation, detailed scripts and stronger quizzes.")
st.sidebar.divider()
mode = st.sidebar.radio("Choose your news mode", ["Exam Focus Mode", "My Interests Mode"])
hours = st.sidebar.selectbox("News time window", [24, 48, 72], index=2, format_func=lambda x: f"Last {x} hours")
language = st.sidebar.selectbox("Podcast language", list(LANGUAGES.keys()))
duration = st.sidebar.select_slider("Podcast duration", options=DURATION_OPTIONS, value=3, format_func=lambda x: f"{x} min")
depth = st.sidebar.selectbox("Explanation style", ["Quick summary", "Detailed explanation", "Exam-focused with background"])
if mode == "My Interests Mode":
    chosen_topics = st.sidebar.multiselect("Choose up to 3 interests", USER_TOPICS, default=["Current Affairs","Science & Technology","Economy & Banking"], max_selections=3)
else:
    chosen_topics = []

# -------------------- HEADER --------------------
st.markdown("""
<div class="hero">
<div class="hero-title">🎙️ GenAI Radio</div>
<div class="hero-sub">Your world. Your briefing. Your learning — powered by AI.</div>
<p>Listen · Learn · Level up</p>
</div>
""", unsafe_allow_html=True)

tab_create, tab_news, tab_podcast, tab_quiz, tab_results = st.tabs(
    ["✨ Create your radio", "📰 News desk", "🎧 Podcast", "🧠 Quiz", "📊 Results"])

with tab_create:
    st.subheader("Create your current-affairs briefing")
    c1,c2,c3 = st.columns(3)
    c1.metric("Mode", "Exam Focus" if mode=="Exam Focus Mode" else "My Interests")
    c2.metric("Duration", f"{duration} min")
    c3.metric("Time window", f"{hours} hours")
    if mode == "Exam Focus Mode":
        st.info("Exam Focus searches across national affairs, international affairs, economy, science & technology, environment, and sports & awards — not just one selected interest.")
    else:
        st.info("My Interests searches the three topics you selected in the sidebar.")
    st.caption("The app gathers recent articles, removes duplicate headlines, ranks exam relevance, and selects a balanced set of stories.")
    if st.button("🚀 Generate my radio", type="primary", use_container_width=True):
        if not gnews_key:
            st.error("Add your GNews API key in the sidebar first.")
        elif mode == "My Interests Mode" and not chosen_topics:
            st.error("Choose at least one interest in the sidebar.")
        else:
            categories = (["National Affairs","International Affairs","Economy & Banking",
                           "Science & Technology","Environment","Sports & Awards"]
                          if mode == "Exam Focus Mode" else chosen_topics)
            collected, errors = [], []
            progress = st.progress(0, text="Searching current-affairs sources...")
            for i,cat in enumerate(categories):
                try:
                    raw = fetch_gnews(gnews_key, TOPICS[cat], hours, 10)
                    collected.extend([normalize_article(x,cat) for x in raw])
                except Exception as e:
                    errors.append(f"{cat}: {e}")
                progress.progress((i+1)/len(categories), text=f"Searching {cat}...")
            collected = deduplicate([a for a in collected if a["title"] and a["url"]])
            if not collected:
                st.error("No articles were returned. Check your GNews key, quota and plan. " + (" ".join(errors[:2]) if errors else ""))
            else:
                progress.progress(0.85, text="Ranking stories for exam relevance...")
                ranked = rank_with_ai(collected, openai_key)
                limit = max(5, min(10, duration // 2 + 5))
                selected = select_balanced(ranked, limit)
                st.session_state.articles = collected
                st.session_state.selected = selected
                st.session_state.segments = []
                st.session_state.script = ""
                st.session_state.audio_bytes = None
                st.session_state.quiz = []
                st.session_state.answers = {}
                st.session_state.score = None
                st.session_state.generated_at = datetime.now().strftime("%d %b %Y, %I:%M %p")
                progress.progress(1.0, text="News collection complete.")
                st.success(f"Found {len(collected)} unique articles and selected {len(selected)} stories.")
                if errors:
                    st.warning("Some categories could not be searched: " + " | ".join(errors[:3]))
                st.info("Next, open the Podcast tab and click Generate podcast.")

    if st.session_state.selected:
        st.markdown("### Selected stories")
        st.caption(f"Generated: {st.session_state.generated_at or '—'}")
        for a in st.session_state.selected:
            render_story(a)

with tab_news:
    st.subheader("News desk")
    if not st.session_state.articles:
        st.info("Generate your radio first. Retrieved articles will appear here with their publisher, publication date and original link.")
    else:
        st.write(f"**{len(st.session_state.articles)} articles retrieved** · **{len(st.session_state.selected)} selected for the briefing**")
        filter_cat = st.selectbox("Filter by category", ["All"] + sorted(set(a["category"] for a in st.session_state.articles)))
        for a in st.session_state.articles:
            if filter_cat == "All" or a["category"] == filter_cat:
                render_story(a, show_reason=False)

with tab_podcast:
    st.subheader("Your podcast")
    st.write(f"**{duration} minutes · {language} · {depth}**")
    if not st.session_state.selected:
        st.info("Generate your radio first in the Create your radio tab.")
    else:
        if st.button("🎧 Generate podcast", type="primary"):
            with st.spinner("Writing your briefing and creating audio..."):
                intro, segments, outro = make_segments(st.session_state.selected, openai_key, language, duration, depth)
                spoken_all = " ".join([intro] + [x["spoken"] for x in segments] + [outro])
                st.session_state.segments = segments
                st.session_state.script = spoken_all
                try:
                    tts = gTTS(text=spoken_all, lang=LANGUAGES[language], slow=False)
                    import io
                    audio = io.BytesIO()
                    tts.write_to_fp(audio)
                    st.session_state.audio_bytes = audio.getvalue()
                except Exception as e:
                    st.session_state.audio_bytes = None
                    st.warning(f"Audio could not be created: {e}")
                st.success("Podcast script is ready.")
        if st.session_state.script:
            if st.session_state.audio_bytes:
                st.audio(st.session_state.audio_bytes, format="audio/mp3")
                st.download_button("⬇️ Download podcast audio", st.session_state.audio_bytes,
                                   file_name="genai_radio_briefing.mp3", mime="audio/mpeg")
            st.markdown("### Transcript & original sources")
            st.caption("Each transcript segment is paired with the publisher and original article link returned by GNews.")
            for i,seg in enumerate(st.session_state.segments,1):
                a = seg["article"]
                with st.expander(f"{i}. {a['title']}", expanded=True):
                    st.write(seg["spoken"])
                    d = parse_date(a.get("publishedAt",""))
                    st.caption(f"Source: {a['source']} · Published: {d.strftime('%d %b %Y, %H:%M UTC') if d else 'Date unavailable'}")
                    if a["url"]: st.markdown(f"[Read more from {a['source']} ↗]({a['url']})")
            if not openai_key:
                st.warning("Without an OpenAI API key, the fallback script uses the article headlines and descriptions. Full Telugu/Hindi translation, AI ranking and deeper explanations require an OpenAI API key.")
            st.caption("GNews Free has a delay and plan limits; this app cannot guarantee last-hour news on the free plan.")

with tab_quiz:
    st.subheader("Test what you learned")
    if not st.session_state.selected:
        st.info("Generate your radio first.")
    else:
        if st.button("🧠 Create 5-question quiz", type="primary"):
            with st.spinner("Preparing questions from your selected stories..."):
                st.session_state.quiz = make_quiz(st.session_state.selected, openai_key, language)
                st.session_state.answers = {}
                st.session_state.score = None
        if st.session_state.quiz:
            with st.form("quiz_form"):
                chosen = {}
                for i,q in enumerate(st.session_state.quiz):
                    st.markdown(f"**Q{i+1}. {q['question']}**")
                    chosen[i] = st.radio("Choose one answer", q["options"], key=f"quiz_{i}", index=None, label_visibility="collapsed")
                    st.caption(q.get("explanation",""))
                    if q.get("source_url"): st.markdown(f"[Supporting news source ↗]({q['source_url']})")
                submitted = st.form_submit_button("Submit answers", type="primary")
            if submitted:
                score = 0
                answers = {}
                for i,q in enumerate(st.session_state.quiz):
                    answers[i] = chosen.get(i)
                    if chosen.get(i) == q["options"][q["answer"]]:
                        score += 1
                st.session_state.answers = answers
                st.session_state.score = score
                st.success(f"You scored {score} out of {len(st.session_state.quiz)}.")
                for i,q in enumerate(st.session_state.quiz):
                    correct = q["options"][q["answer"]]
                    st.write(f"Q{i+1}: Correct answer — **{correct}**")
                    st.caption(q.get("explanation",""))

with tab_results:
    st.subheader("Your learning results")
    if st.session_state.score is None:
        st.info("Your quiz score will appear here after you submit the quiz.")
    else:
        score = st.session_state.score
        total = len(st.session_state.quiz)
        st.metric("Quiz score", f"{score}/{total}")
        st.progress(score/total if total else 0)
        if score == total: st.success("Excellent! You got every question right.")
        elif score >= total/2: st.info("Good effort. Review the explanations and source articles.")
        else: st.warning("Keep learning. Listen again and review the linked stories.")
        st.write("**Review your answers**")
        for i,q in enumerate(st.session_state.quiz):
            st.write(f"{i+1}. {q['question']}")
            st.write(f"Your answer: {st.session_state.answers.get(i) or 'Not answered'}")
            st.write(f"Correct answer: **{q['options'][q['answer']]}**")
            if q.get("source_url"): st.markdown(f"[Read supporting article ↗]({q['source_url']})")

st.markdown("---")
st.markdown('<div class="small-muted">GenAI Radio · Learn the world, one briefing at a time. Verify important facts using the linked publisher reports.</div>', unsafe_allow_html=True)
