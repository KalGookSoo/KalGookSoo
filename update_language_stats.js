const axios = require('axios');
const fs = require('fs');
const path = require('path');

const USERNAME = "KalGookSoo";
const TOKEN = process.env.GH_TOKEN;  // GitHub 토큰 (repo scope 필요)

const headers = {
    "Authorization": `Bearer ${TOKEN}`
};

// 📦 사용자 저장소 조회
async function getRepos() {
    let repos = [];
    let page = 1;

    console.log(`저장소 조회 시작 (토큰 유효성: ${TOKEN ? '토큰 있음' : '토큰 없음'})`);

    while (true) {
        try {
            const url = `https://api.github.com/user/repos?per_page=100&page=${page}&affiliation=owner`;
            console.log(`API 요청: ${url} (페이지 ${page})`);

            const res = await axios.get(url, { headers });

            if (res.status !== 200) {
                console.log(`GitHub API 오류: ${res.status}`);
                if (res.data) {
                    console.log(`응답 데이터: ${JSON.stringify(res.data)}`);
                }
                break;
            }

            const data = res.data;
            if (!data || data.length === 0) {
                console.log(`페이지 ${page}에서 저장소를 찾을 수 없음`);
                break;
            }

            const privateCount = data.filter(repo => repo.private).length;
            const publicCount = data.length - privateCount;
            console.log(`페이지 ${page}에서 ${data.length}개 저장소 발견 (공개: ${publicCount}, 비공개: ${privateCount})`);

            repos = repos.concat(data);
            page++;
        } catch (error) {
            console.error(`Error fetching repos: ${error.message}`);
            if (error.response) {
                console.error(`응답 상태: ${error.response.status}`);
                console.error(`응답 데이터: ${JSON.stringify(error.response.data)}`);
            }
            break;
        }
    }

    const privateRepos = repos.filter(repo => repo.private);
    console.log(`총 ${repos.length}개 저장소 조회 완료 (공개: ${repos.length - privateRepos.length}, 비공개: ${privateRepos.length})`);

    return repos;
}

// 🧠 언어 사용량 집계
async function getLanguageStats(repos) {
    const langTotal = {};
    console.log(`총 ${repos.length}개의 저장소에서 언어 통계를 수집합니다...`);
    console.log(`비공개 저장소 수: ${repos.filter(repo => repo.private).length}`);

    for (const repo of repos) {
        if (repo.fork) {
            console.log(`${repo.name}: 포크된 저장소이므로 건너뜁니다.`);
            continue;
        }

        try {
            const langUrl = repo.languages_url;
            const isPrivate = repo.private ? '(비공개)' : '(공개)';
            console.log(`${repo.name} ${isPrivate} 저장소의 언어 정보를 가져오는 중... (${langUrl})`);

            const res = await axios.get(langUrl, { headers });

            if (res.status === 200) {
                const repoLangs = Object.keys(res.data);
                console.log(`${repo.name}: ${repoLangs.length}개 언어 발견 - ${repoLangs.join(', ')}`);

                for (const [lang, count] of Object.entries(res.data)) {
                    langTotal[lang] = (langTotal[lang] || 0) + count;
                }
            } else {
                console.log(`${repo.name}: API 응답 오류 (${res.status})`);
                if (res.data) {
                    console.log(`응답 데이터: ${JSON.stringify(res.data)}`);
                }
            }
        } catch (error) {
            console.error(`Error fetching language stats for ${repo.name}: ${error.message}`);
            if (error.response) {
                console.error(`응답 상태: ${error.response.status}`);
                console.error(`응답 데이터: ${JSON.stringify(error.response.data)}`);
            }
        }
    }

    console.log(`최종 언어 통계: ${Object.keys(langTotal).length}개 언어 발견`);
    console.log(Object.keys(langTotal).join(', '));

    return langTotal;
}

// 📝 마크다운 문자열 생성
function generateLanguageMarkdown(langTotal) {
    const total = Object.values(langTotal).reduce((sum, count) => sum + count, 0);
    const lines = ["📊 **언어 비율 (private 포함)**"];

    Object.entries(langTotal)
        .sort((a, b) => b[1] - a[1])
        .forEach(([lang, count]) => {
            const percent = (count / total * 100).toFixed(2);
            lines.push(`- **${lang}**: ${percent}%`);
        });

    return lines.join('\n');
}

// 🧾 커밋/요약 통계
async function getCommitStats() {
    try {
        // 사용자 정보 가져오기
        const userUrl = `https://api.github.com/users/${USERNAME}`;
        const userRes = await axios.get(userUrl, { headers });

        // 비공개 저장소 수 계산 (전체 저장소 - 공개 저장소)
        let privateRepos = 0;
        if (userRes.status === 200) {
            const repos = await getRepos();
            privateRepos = repos.filter(repo => repo.private).length;
        }

        if (userRes.status === 200) {
            const data = userRes.data;
            return {
                publicRepos: data.public_repos || 0,
                privateRepos: privateRepos,
                totalRepos: (data.public_repos || 0) + privateRepos,
                followers: data.followers || 0,
                publicGists: data.public_gists || 0
            };
        }
    } catch (error) {
        console.error(`Error fetching commit stats: ${error.message}`);
    }

    return { publicRepos: 0, privateRepos: 0, totalRepos: 0, followers: 0, publicGists: 0 };
}

function generateCommitMarkdown(stats) {
    return (
        `📈 **요약 통계**\n` +
        `- 📦 공개 저장소: **${stats.publicRepos}개**\n` +
        `- 🔒 비공개 저장소: **${stats.privateRepos}개**\n` +
        `- 📊 전체 저장소: **${stats.totalRepos}개**\n` +
        `- 🧑‍💻 공개 Gist: **${stats.publicGists}개**\n` +
        `- 🤝 팔로워: **${stats.followers}명**`
    );
}


// 📘 README 업데이트
function updateReadme(langMd, commitMd) {
    try {
        let readme = fs.readFileSync('README.md', 'utf-8');

        readme = readme.replace(
            /(<!--START_LANGUAGE_STATS-->)[\s\S]*?(<!--END_LANGUAGE_STATS-->)/,
            `$1\n${langMd}\n$2`
        );

        readme = readme.replace(
            /(<!--START_COMMIT_STATS-->)[\s\S]*?(<!--END_COMMIT_STATS-->)/,
            `$1\n${commitMd}\n$2`
        );

        fs.writeFileSync('README.md', readme, 'utf-8');
        console.log('README.md updated successfully');
    } catch (error) {
        console.error(`Error updating README: ${error.message}`);
    }
}

// 🏁 메인 실행부
async function main() {
    try {
        const repos = await getRepos();
        const langTotal = await getLanguageStats(repos);

        const langMd = generateLanguageMarkdown(langTotal);
        const stats = await getCommitStats();
        const commitMd = generateCommitMarkdown(stats);

        updateReadme(langMd, commitMd);
    } catch (error) {
        console.error(`Error in main execution: ${error.message}`);
    }
}

main();
