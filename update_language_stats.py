import requests
import os
import re
from collections import defaultdict

USERNAME = "KalGookSoo"
TOKEN = os.getenv("GH_TOKEN")  # 환경변수에서 GitHub Token 읽기

headers = {
    "Authorization": f"token {TOKEN}"
}

def get_repos():
    repos = []
    page = 1
    while True:
        url = f"https://api.github.com/user/repos?per_page=100&page={page}&affiliation=owner"
        res = requests.get(url, headers=headers)
        data = res.json()
        if not data:
            break
        repos.extend(data)
        page += 1
    return repos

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

def generate_markdown(lang_total):
    total = sum(lang_total.values())
    lines = ["📊 **언어 비율 (private 포함)**"]
    for lang, count in sorted(lang_total.items(), key=lambda x: x[1], reverse=True):
        percent = round(count / total * 100, 2)
        lines.append(f"- **{lang}**: {percent}%")
    return "\n".join(lines)

def update_readme(new_stats):
    with open("README.md", "r", encoding="utf-8") as f:
        readme = f.read()
    new_readme = re.sub(
        r"(<!--START_LANGUAGE_STATS-->).*?(<!--END_LANGUAGE_STATS-->)",
        f"\\1\n{new_stats}\n\\2",
        readme,
        flags=re.DOTALL
    )
    with open("README.md", "w", encoding="utf-8") as f:
        f.write(new_readme)

if __name__ == "__main__":
    repos = get_repos()
    lang_total = get_language_stats(repos)
    markdown = generate_markdown(lang_total)
    update_readme(markdown)
