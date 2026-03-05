import requests
import streamlit as st
from git import Repo
from unidiff import PatchSet

st.set_page_config(page_title="Diff2Delight", layout="wide")
st.title("Diff2Delight 🚀")
st.caption("Turn git diffs into useful human-ready artifacts (local-only)")

# -------------------------
# Helpers
# -------------------------
def ollama_generate(prompt: str, model: str) -> str:
    r = requests.post(
        "http://localhost:11434/api/generate",
        json={"model": model, "prompt": prompt, "stream": False},
        timeout=240,
    )
    r.raise_for_status()
    return r.json()["response"].strip()

def get_diff(repo_path: str, n_commits: int) -> tuple[str, str]:
    repo = Repo(repo_path)
    commits = list(repo.iter_commits("HEAD", max_count=n_commits + 1))
    if len(commits) < 2:
        return "", ""

    older = commits[-1].hexsha
    newer = commits[0].hexsha
    diff_text = repo.git.diff(older, newer)

    return diff_text, f"{older[:7]}..{newer[:7]}"

def diff_stats(diff_text: str) -> dict:
    if not diff_text.strip():
        return {"files": 0, "added": 0, "removed": 0, "file_list": []}

    ps = PatchSet(diff_text.splitlines(True))
    files = []
    added = 0
    removed = 0
    for f in ps:
        files.append(f.path)
        for h in f:
            added += len([l for l in h if l.is_added])
            removed += len([l for l in h if l.is_removed])

    return {"files": len(files), "added": added, "removed": removed, "file_list": files}

def build_master_prompt(product_context: str, audience: str, task: str, stats: dict, diff_text: str) -> str:
    # Keep prompt focused + diff truncated to avoid blowing context
    diff_excerpt = diff_text[:9000]

    return f"""
You are an AI Design Engineer-minded assistant.
Your job: turn raw code diffs into useful, human-facing artifacts.

Product context (1-2 sentences):
{product_context}

Audience:
{audience}

Diff stats:
- Files changed: {stats["files"]}
- Lines added: {stats["added"]}
- Lines removed: {stats["removed"]}
- Files: {", ".join(stats["file_list"][:30])}

Rules:
- Be specific. Avoid vague filler.
- If you assume something, label it clearly as an assumption.
- Prefer bullets and clear headings.
- Do not invent features not supported by the diff.
- End with a short "Questions to confirm" section if anything is unclear.

Task:
{task}

Git diff excerpt:
{diff_excerpt}
""".strip()

# -------------------------
# Sidebar controls
# -------------------------
st.sidebar.header("Inputs")
repo_path = st.sidebar.text_input("Local repo path", value=".")
commit_range = st.sidebar.number_input("Commits to analyze", 1, 50, 3)
model = st.sidebar.text_input("Ollama model", value="llama3.2")

st.sidebar.divider()
st.sidebar.header("Context (makes outputs 10x better)")
product_context = st.sidebar.text_area(
    "What is this repo/product? (1–2 sentences)",
    value="A personal portfolio website/app.",
    height=90
)

tone = st.sidebar.selectbox("Tone", ["Crisp", "Friendly", "Formal"], index=0)

# -------------------------
# Load diff
# -------------------------
st.header("1️⃣ Load changes")
colA, colB = st.columns([1, 3])

with colA:
    if st.button("Load Diff", type="primary"):
        diff_text, rev_range = get_diff(repo_path, commit_range)
        stats = diff_stats(diff_text)

        st.session_state["diff"] = diff_text
        st.session_state["rev_range"] = rev_range
        st.session_state["stats"] = stats

with colB:
    stats = st.session_state.get("stats")
    rev_range = st.session_state.get("rev_range")
    if stats:
        st.success(f"Loaded diff for {rev_range} • {stats['files']} files • +{stats['added']} / -{stats['removed']}")
    else:
        st.info("Set repo path and commits, then click **Load Diff**.")

diff_text = st.session_state.get("diff", "")
if diff_text:
    with st.expander("Diff preview (first ~2500 chars)"):
        st.code(diff_text[:2500])

# -------------------------
# Generate artifacts
# -------------------------
st.header("2️⃣ Generate artifacts")
if not diff_text:
    st.warning("Load a diff first.")
    st.stop()

stats = st.session_state["stats"]

artifact_tab1, artifact_tab2, artifact_tab3, artifact_tab4 = st.tabs([
    "Engineer Summary",
    "Release Notes (Non-technical)",
    "Risks + Tests",
    "Demo Script",
])

# A tiny “style” layer
tone_hint = {
    "Crisp": "Keep it concise and high-signal.",
    "Friendly": "Keep it approachable and encouraging.",
    "Formal": "Keep it professional and structured."
}[tone]

audience_engineer = f"Software engineers. {tone_hint}"
audience_nontech = f"Non-technical stakeholders. {tone_hint}"
audience_qa = f"Engineers/QA who will test this. {tone_hint}"
audience_demo = f"Someone demoing this change live. {tone_hint}"

def run_artifact(tab, audience, task, key):
    with tab:
        if st.button("Generate", key=f"gen_{key}"):
            prompt = build_master_prompt(product_context, audience, task, stats, diff_text)
            with st.spinner("Thinking..."):
                out = ollama_generate(prompt, model)
            st.session_state[f"out_{key}"] = out

        out = st.session_state.get(f"out_{key}", "")
        if out:
            st.text_area("Output", value=out, height=420)
            st.download_button(
                "Download as .md",
                data=out,
                file_name=f"diff2delight_{key}.md",
                mime="text/markdown",
            )

def generate_all_artifacts():
    outputs = {}

    prompts = {
        "engineer_summary": build_master_prompt(
            product_context,
            audience_engineer,
            "Write an engineer-facing summary:\n"
            "- What changed (by area/file)\n"
            "- Why it likely changed (infer carefully)\n"
            "- Any migration notes\n"
            "- What to review closely",
            stats,
            diff_text,
        ),
        "release_notes": build_master_prompt(
            product_context,
            audience_nontech,
            "Write release notes for non-technical readers:\n"
            "- 3–6 bullet highlights\n"
            "- Impact/benefit framing\n"
            "- Any user-visible changes\n"
            "- Keep jargon minimal",
            stats,
            diff_text,
        ),
        "risks_tests": build_master_prompt(
            product_context,
            audience_qa,
            "Create a risk assessment + test checklist:\n"
            "- Top 5 risks (with reasoning)\n"
            "- Suggested test cases (unit/integration/e2e)\n"
            "- Edge cases to verify\n"
            "- Rollback/mitigation suggestions",
            stats,
            diff_text,
        ),
        "demo_script": build_master_prompt(
            product_context,
            audience_demo,
            "Create a short demo script:\n"
            "- 60–90 second walkthrough\n"
            "- Step-by-step actions\n"
            "- What to say while clicking\n"
            "- A short 'what's next' close",
            stats,
            diff_text,
        ),
    }

    with st.spinner("Generating all artifacts..."):
        for k, p in prompts.items():
            outputs[k] = ollama_generate(p, model)

    return outputs

def build_report(rev_range: str, stats: dict, outputs: dict) -> str:
    files = "\n".join([f"- {x}" for x in stats["file_list"][:60]])
    return f"""# Diff2Delight Report

**Commit range:** {rev_range}  
**Files changed:** {stats["files"]}  •  **+{stats["added"]} / -{stats["removed"]}**

## Sources (changed files)
{files}

---

## Engineer Summary
{outputs.get("engineer_summary","")}

---

## Release Notes (Non-technical)
{outputs.get("release_notes","")}

---

## Risks + Tests
{outputs.get("risks_tests","")}

---

## Demo Script
{outputs.get("demo_script","")}
"""

st.subheader("⚡ One-click report")

col1, col2 = st.columns([1, 2])

with col1:
    if st.button("Generate ALL (wow)", type="primary"):
        outs = generate_all_artifacts()
        st.session_state["outs_all"] = outs
        st.session_state["report_md"] = build_report(
            st.session_state["rev_range"],
            stats,
            outs,
        )

with col2:
    report_md = st.session_state.get("report_md", "")
    if report_md:
        st.success("Report generated ✅")
        st.download_button(
            "Download full report (.md)",
            data=report_md,
            file_name="diff2delight_report.md",
            mime="text/markdown",
        )

run_artifact(
    artifact_tab1,
    audience_engineer,
    task=(
        "Write an engineer-facing summary:\n"
        "- What changed (by area/file)\n"
        "- Why it likely changed (infer carefully)\n"
        "- Any migration notes\n"
        "- What to review closely"
    ),
    key="engineer_summary"
)

run_artifact(
    artifact_tab2,
    audience_nontech,
    task=(
        "Write release notes for non-technical readers:\n"
        "- 3–6 bullet highlights\n"
        "- Impact/benefit framing\n"
        "- Any user-visible changes\n"
        "- Keep jargon minimal"
    ),
    key="release_notes"
)

run_artifact(
    artifact_tab3,
    audience_qa,
    task=(
        "Create a risk assessment + test checklist:\n"
        "- Top 5 risks (with reasoning)\n"
        "- Suggested test cases (unit/integration/e2e)\n"
        "- Edge cases to verify\n"
        "- Rollback/mitigation suggestions"
    ),
    key="risks_tests"
)

run_artifact(
    artifact_tab4,
    audience_demo,
    task=(
        "Create a short demo script:\n"
        "- 60–90 second walkthrough\n"
        "- Step-by-step actions\n"
        "- What to say while clicking\n"
        "- A short 'what's next' close"
    ),
    key="demo_script"
)

report_md = st.session_state.get("report_md", "")
if report_md:
    with st.expander("Preview full report"):
        st.markdown(report_md)

st.divider()
st.caption("Privacy note: everything runs locally on your machine (Streamlit + Ollama).")