import streamlit as st
import requests
import pandas as pd
import textstat
from datetime import datetime
import os
import re

# পেজ কনফিগারেশন
st.set_page_config(page_title="Assimilation-Optimized Smart IR System", layout="wide")

LOG_FILE = "experiment_logs.csv"

# ১. OpenAlex ইনভার্টেড ইনডেক্স থেকে সাধারণ অ্যাবস্ট্রাক্ট তৈরির ফাংশন
def reconstruct_abstract(inverted_index):
    if not inverted_index:
        return "No abstract available for this document."
    word_index = {}
    for word, positions in inverted_index.items():
        for pos in positions:
            word_index[pos] = word
    return " ".join([word_index[i] for i in sorted(word_index.keys())])

# ২. টেক্সটের জটিলতা (Readability) পরিমাপের ফাংশন
def calculate_complexity(text):
    if not text or text == "No abstract available for this document.":
        return "Moderate", 12.0
    grade = textstat.flesch_kincaid_grade(text)
    if grade <= 11:
        return "Beginner-Friendly", round(grade, 1)
    elif grade <= 15:
        return "Intermediate", round(grade, 1)
    else:
        return "Advanced / Technical", round(grade, 1)

# ৩. সহজ সারসংক্ষেপ (Beginner Summary) ও মূল পয়েন্ট তৈরির ফাংশন
def generate_assimilation_aids(abstract):
    sentences = re.split(r'(?<=[.!?]) +', abstract)
    simple_summary = " ".join(sentences[:2]) if len(sentences) >= 2 else abstract
    key_points = [s.strip() for s in sentences[:3] if len(s.strip()) > 20]
    return simple_summary, key_points

# ৪. OpenAlex API থেকে লাইভ ডকুমেন্ট সংগ্রহের ফাংশন
@st.cache_data(ttl=600)
def fetch_openalex_papers(query, limit=15):
    # ১. প্রথম চেষ্টা: OpenAlex API
    oa_endpoint = "https://" + "api.openalex.org/works"
    params = {
        "search": query,
        "filter": "is_oa:true",
        "per-page": limit
    }
    headers = {
        "User-Agent": "SmartIRResearch/1.0 (mailto:researcher@university.edu)",
        "Accept": "application/json"
    }
    
    try:
        response = requests.get(oa_endpoint, params=params, headers=headers, timeout=12)
        if response.status_code == 200 and response.text.strip():
            data = response.json()
            results = []
            for item in data.get("results", []):
                abstract = reconstruct_abstract(item.get("abstract_inverted_index"))
                level_label, grade_score = calculate_complexity(abstract)
                authors = ", ".join([a["author"]["display_name"] for a in item.get("authorships", [])[:3]])
                oa_url = item.get("open_access", {}).get("oa_url") or item.get("doi") or "#"
                
                results.append({
                    "id": item.get("id", ""),
                    "title": item.get("title", "Untitled Document"),
                    "authors": authors if authors else "Unknown Author",
                    "year": item.get("publication_year", "N/A"),
                    "citations": item.get("cited_by_count", 0),
                    "type": item.get("type", "article"),
                    "abstract": abstract,
                    "complexity_label": level_label,
                    "grade_score": grade_score,
                    "url": oa_url
                })
            if results:
                return pd.DataFrame(results)
    except Exception:
        pass

    # ২. ব্যাকআপ সিস্টেম: OpenAlex কাজ না করলে Semantic Scholar API থেকে ডেটা আনবে
    try:
        s2_endpoint = "https://" + "api.semanticscholar.org/graph/v1/paper/search"
        s2_params = {
            "query": query,
            "limit": limit,
            "fields": "title,authors,year,citationCount,abstract,openAccessPdf,publicationTypes"
        }
        s2_res = requests.get(s2_endpoint, params=s2_params, timeout=12)
        s2_res.raise_for_status()
        s2_data = s2_res.json()
        
        results = []
        for item in s2_data.get("data", []):
            abstract = item.get("abstract") or "No abstract available for this document."
            level_label, grade_score = calculate_complexity(abstract)
            authors = ", ".join([a["name"] for a in item.get("authors", [])[:3]])
            pdf_info = item.get("openAccessPdf") or {}
            oa_url = pdf_info.get("url") or "#"
            pub_types = item.get("publicationTypes") or ["article"]
            
            results.append({
                "id": item.get("paperId", ""),
                "title": item.get("title", "Untitled Document"),
                "authors": authors if authors else "Unknown Author",
                "year": item.get("year", "N/A"),
                "citations": item.get("citationCount", 0),
                "type": pub_types[0].lower(),
                "abstract": abstract,
                "complexity_label": level_label,
                "grade_score": grade_score,
                "url": oa_url
            })
        return pd.DataFrame(results)
    except Exception as e:
        st.error(f"API সংযোগে সমস্যা হয়েছে। অনুগ্রহ করে ইন্টারনেট চেক করুন বা কিছুক্ষণ পর আবার চেষ্টা করুন। ({e})")
        return pd.DataFrame()


# ৫. ইউজার প্রোফাইল অনুযায়ী পার্সোনালাইজড র‍্যাঙ্কিং লজিক
def personalize_results(df, knowledge_level, info_need):
    if df.empty:
        return df
    df = df.copy()
    scores = []
    for _, row in df.iterrows():
        score = 0
        # জ্ঞান স্তর অনুযায়ী স্কোরিং
        if knowledge_level == "Beginner":
            if row["grade_score"] <= 12:
                score += 50
            if row["type"] in ["review", "book-chapter", "book"]:
                score += 20
        elif knowledge_level == "Intermediate":
            if 11 <= row["grade_score"] <= 16:
                score += 40
            score += min(row["citations"] * 0.1, 20)
        elif knowledge_level == "Expert":
            if row["grade_score"] > 14:
                score += 40
            score += min(row["citations"] * 0.2, 40)

        # তথ্যের প্রয়োজন (Information Need) অনুযায়ী স্কোরিং
        if info_need == "Learning (Basic Understanding)" and row["grade_score"] <= 13:
            score += 20
        elif info_need == "Research (In-depth Analysis)" and row["citations"] > 10:
            score += 25
        elif info_need == "Practical Application" and "application" in row["abstract"].lower():
            score += 25

        scores.append(score)
    df["personalization_score"] = scores
    return df.sort_values(by="personalization_score", ascending=False)

# ৬. গবেষণার ডেটা লগ সেভ করার ফাংশন
def save_experiment_log(log_data):
    df_new = pd.DataFrame([log_data])
    if os.path.exists(LOG_FILE):
        df_new.to_csv(LOG_FILE, mode="a", header=False, index=False)
    else:
        df_new.to_csv(LOG_FILE, mode="w", header=True, index=False)

# ================= UI লেআউট =================
st.title("Smart Information Retrieval & Assimilation Prototype")
st.markdown("ইউজার মডেলিং এবং পার্সোনালাইজেশনের মাধ্যমে তথ্য আত্মীকরণ (Information Assimilation) সহায়ক সিস্টেম")

# সাইডবার: ইউজার প্রোফাইলিং ও এক্সপেরিমেন্টাল গ্রুপ সেটিংস
with st.sidebar:
    st.header("১. ইউজার প্রোফাইল (User Model)")
    participant_id = st.text_input("Participant ID (যেমন: P01)", value="P01")
    
    # গবেষণার জন্য গ্রুপ নির্বাচন (A = Traditional, B = Personalized)
    exp_group = st.radio(
        "Experiment Mode (গবেষকের জন্য):",
        ["Group B: Personalized IR (Adaptive)", "Group A: Traditional IR (Control)"]
    )
    
    education = st.selectbox("শিক্ষাগত যোগ্যতা:", ["Undergraduate", "Postgraduate", "Research Scholar", "Faculty / Professional"])
    knowledge_level = st.select_slider("বিষয়ভিত্তিক জ্ঞানের স্তর:", options=["Beginner", "Intermediate", "Expert"])
    info_need = st.selectbox("তথ্য খোঁজার উদ্দেশ্য:", [
        "Learning (Basic Understanding)",
        "Research (In-depth Analysis)",
        "Practical Application"
    ])
    pref_format = st.radio("পছন্দের উপস্থাপনা:", ["Simple Summary + Key Points", "Full Technical Abstract"])

    # গবেষকের জন্য ডেটা ডাউনলোড সেকশন (Admin Panel)
    st.markdown("---")
    st.subheader("Researcher Admin Panel")
    admin_pass = st.text_input("Admin Password (ডেটা ডাউনলোডের জন্য):", type="password")
    if admin_pass == "phd2026":  # আপনার পছন্দমতো পাসওয়ার্ড পরিবর্তন করতে পারেন
        if os.path.exists(LOG_FILE):
            with open(LOG_FILE, "rb") as f:
                st.download_button(
                    label="Download Experiment Data (CSV)",
                    data=f,
                    file_name="research_assimilation_data.csv",
                    mime="text/csv"
                )
        else:
            st.info("এখনো কোনো ডেটা জমা পড়েনি।")

# মেইন সার্চ বার
query = st.text_input("আপনার গবেষণার বিষয় বা প্রশ্ন লিখুন (ইংরেজিতে লিখলে ভালো ফলাফল পাবেন):", placeholder="যেমন: Impact of Artificial Intelligence on Library Services")

if st.button("Search Documents") and query:
    st.session_state["search_start_time"] = datetime.now()
    with st.spinner("ওপেন-অ্যাক্সেস ডিজিটাল লাইব্রেরি (OpenAlex) থেকে তথ্য খোঁজা হচ্ছে..."):
        raw_df = fetch_openalex_papers(query)
        
        if not raw_df.empty:
            if "Group B" in exp_group:
                st.session_state["results_df"] = personalize_results(raw_df, knowledge_level, info_need)
                st.success(f"আপনার '{knowledge_level}' প্রোফাইল অনুযায়ী {len(raw_df)}টি ওপেন-অ্যাক্সেস ডকুমেন্ট পার্সোনালাইজ করে সাজানো হয়েছে।")
            else:
                st.session_state["results_df"] = raw_df  # ডিফল্ট র‍্যাঙ্কিং
                st.info(f"স্ট্যান্ডার্ড সার্চ অনুযায়ী {len(raw_df)}টি ডকুমেন্ট পাওয়া গেছে।")
        else:
            st.warning("কোনো ডকুমেন্ট পাওয়া যায়নি। অন্য কী-ওয়ার্ড দিয়ে চেষ্টা করুন।")

# সার্চ রেজাল্ট প্রদর্শন
if "results_df" in st.session_state and not st.session_state["results_df"].empty:
    df_display = st.session_state["results_df"]
    
    for idx, row in df_display.head(7).iterrows():
        with st.container(border=True):
            col1, col2 = st.columns([4, 1])
            with col1:
                st.subheader(f"{row['title']}")
                st.caption(f"Authors: {row['authors']} | Year: {row['year']} | Citations: {row['citations']}")
            with col2:
                if "Group B" in exp_group:
                    st.badge(f"Level: {row['complexity_label']}")
                st.link_button("Read Full Paper (OA)", row["url"])

            # Group B হলে পার্সোনালাইজড অ্যাসিমিলেশন সাপোর্ট দেখাবে
            if "Group B" in exp_group:
                simple_sum, bullets = generate_assimilation_aids(row["abstract"])
                
                if pref_format == "Simple Summary + Key Points" or knowledge_level == "Beginner":
                    st.markdown("**সহজ সারসংক্ষেপ (Beginner-Friendly Summary):**")
                    st.write(simple_sum)
                    with st.expander("মূল শিক্ষণীয় পয়েন্ট (Key Takeaways) ও সম্পূর্ণ অ্যাবস্ট্রাক্ট দেখুন"):
                        for b in bullets:
                            st.markdown(f"- {b}")
                        st.markdown("---")
                        st.markdown(f"**Original Abstract:** {row['abstract']}")
                else:
                    st.markdown(f"**Technical Abstract (Readability Grade: {row['grade_score']}):**")
                    st.write(row["abstract"])
            else:
                # Group A (Traditional IR) শুধুমাত্র সাধারণ অ্যাবস্ট্রাক্ট দেখাবে
                st.write(row["abstract"])

    # ================= ধাপ ৩: Information Assimilation মূল্যায়ন ফর্ম =================
    st.markdown("---")
    st.header("২. তথ্য আত্মীকরণ মূল্যায়ন (Information Assimilation Assessment)")
    st.write("ডকুমেন্টগুলো পড়ার পর নিচের প্রশ্নগুলোর উত্তর দিন (এই ডেটা সরাসরি গবেষণার জন্য সেভ হবে):")

    with st.form("assimilation_form"):
        understanding_ans = st.text_area("১. Understanding (বোধগম্যতা): আপনি পঠিত ডকুমেন্টগুলো থেকে মূল কী ধারণা পেলেন তা নিজের ভাষায় লিখুন:")
        application_ans = st.text_area("২. Application (প্রয়োগ): একটি বাস্তব লাইব্রেরি বা কর্মক্ষেত্রে এই তথ্য কীভাবে প্রয়োগ করা যেতে পারে?")
        
        col_s1, col_s2 = st.columns(2)
        with col_s1:
            ease_score = st.slider("৩. তথ্যগুলো বোঝা কতটা সহজ ছিল? (1 = খুব কঠিন, 5 = খুব সহজ)", 1, 5, 4)
        with col_s2:
            match_score = st.slider("৪. ফলাফলগুলো আপনার জ্ঞানের স্তরের সাথে কতটা সামঞ্জস্যপূর্ণ ছিল?", 1, 5, 4)

        submitted = st.form_submit_button("Submit & Save Research Data")
        if submitted:
            time_spent = (datetime.now() - st.session_state.get("search_start_time", datetime.now())).seconds
            log_entry = {
                "Timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "Participant_ID": participant_id,
                "Group": "Personalized (B)" if "Group B" in exp_group else "Traditional (A)",
                "Education": education,
                "Knowledge_Level": knowledge_level,
                "Info_Need": info_need,
                "Search_Query": query,
                "Time_Spent_Sec": time_spent,
                "Understanding_Response": understanding_ans,
                "Application_Response": application_ans,
                "Ease_of_Understanding_Likert": ease_score,
                "Relevance_Match_Likert": match_score
            }
            save_experiment_log(log_entry)
            st.success("ধন্যবাদ! আপনার উত্তর এবং সিস্টেম লগ সফলভাবে 'experiment_logs.csv' ফাইলে সংরক্ষিত হয়েছে।")
