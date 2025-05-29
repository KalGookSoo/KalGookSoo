import requests
import os
import re
from collections import defaultdict
import matplotlib.pyplot as plt

USERNAME = "KalGookSoo"
TOKEN = os.getenv("GH_TOKEN")  # GitHub 토큰 (repo scope 필요)

headers = {
    "Authorization": f"token {TOKEN}"
}

# 📦 사용자 저장소 조회
def get_repos():
    repos = []
    page = 1
    while True:
        url = f"https://api.github.com/user/repos?per_page=100&page={page}&affiliation=owner"
        res = requests.get(url, headers=headers)
        if res.status_code != 200:
            print(f"GitHub API 오류: {res.status_code}")
            break
        data = res.json()
        if not data:
            break
        repos.extend(data)
        page += 1
    return repos

# 🧠 언어 사용량 집계
def get_language_stats(repos):
    lang_total = defaultdict(int)
    for repo in repos:
        if repo["fork"]:
            continue
        lang_url = repo["languages_url"]
        res = requests.get(lang_url, headers=headers)
        if res.status_code == 200:
            for lang, count in res.json().items():
                lang_total[lang] += count
    return lang_total

# 📝 마크다운 문자열 생성
def generate_language_markdown(lang_total):
    total = sum(lang_total.values())
    lines = ["📊 **언어 비율 (private 포함)**"]
    for lang, count in sorted(lang_total.items(), key=lambda x: x[1], reverse=True):
        percent = round(count / total * 100, 2)
        lines.append(f"- **{lang}**: {percent}%")
    return "\n".join(lines)

# 🧾 커밋/요약 통계
def get_commit_stats():
    url = f"https://api.github.com/users/{USERNAME}"
    res = requests.get(url, headers=headers)
    if res.status_code == 200:
        data = res.json()
        return data.get("public_repos", 0), data.get("followers", 0), data.get("public_gists", 0)
    return 0, 0, 0

def generate_commit_markdown():
    public_repos, followers, gists = get_commit_stats()
    return (
        f"📈 **요약 통계**\n"
        f"- 📦 공개 저장소: **{public_repos}개**\n"
        f"- 🧑‍💻 공개 Gist: **{gists}개**\n"
        f"- 🤝 팔로워: **{followers}명**"
    )

# 📊 Pie Chart SVG 생성
def generate_pie_chart(lang_total):
    if not lang_total:
        return
    labels = list(lang_total.keys())
    sizes = list(lang_total.values())

    plt.figure(figsize=(6, 6))
    plt.pie(sizes, labels=labels, autopct="%1.1f%%", startangle=140)
    plt.axis("equal")
    plt.title("언어 비율 (Private 포함)")
    plt.savefig("language-pie.svg", format="svg")
    plt.close()

# 📘 README 업데이트
def update_readme(lang_md, commit_md):
    with open("README.md", "r", encoding="utf-8") as f:
        readme = f.read()

    readme = re.sub(
        r"(<!--START_LANGUAGE_STATS-->).*?(<!--END_LANGUAGE_STATS-->)",
        f"\\1\n{lang_md}\n\\2",
        readme,
        flags=re.DOTALL
    )
    readme = re.sub(
        r"(<!--START_COMMIT_STATS-->).*?(<!--END_COMMIT_STATS-->)",
        f"\\1\n{commit_md}\n\\2",
        readme,
        flags=re.DOTALL
    )

    with open("README.md", "w", encoding="utf-8") as f:
        f.write(readme)

# 🏁 메인 실행부
if __name__ == "__main__":
    repos = get_repos()
    lang_total = get_language_stats(repos)

    lang_md = generate_language_markdown(lang_total)
    commit_md = generate_commit_markdown()
    generate_pie_chart(lang_total)
    update_readme(lang_md, commit_md)
