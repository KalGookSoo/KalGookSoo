const axios = require('axios');
const fs = require('fs');
const path = require('path');
const { createCanvas } = require('canvas');

const USERNAME = "KalGookSoo";
const TOKEN = process.env.GH_TOKEN;  // GitHub 토큰 (repo scope 필요)

const headers = {
    "Authorization": `token ${TOKEN}`
};

// 📦 사용자 저장소 조회
async function getRepos() {
    let repos = [];
    let page = 1;
    
    while (true) {
        try {
            const url = `https://api.github.com/user/repos?per_page=100&page=${page}&affiliation=owner`;
            const res = await axios.get(url, { headers });
            
            if (res.status !== 200) {
                console.log(`GitHub API 오류: ${res.status}`);
                break;
            }
            
            const data = res.data;
            if (!data || data.length === 0) {
                break;
            }
            
            repos = repos.concat(data);
            page++;
        } catch (error) {
            console.error(`Error fetching repos: ${error.message}`);
            break;
        }
    }
    
    return repos;
}

// 🧠 언어 사용량 집계
async function getLanguageStats(repos) {
    const langTotal = {};
    
    for (const repo of repos) {
        if (repo.fork) {
            continue;
        }
        
        try {
            const langUrl = repo.languages_url;
            const res = await axios.get(langUrl, { headers });
            
            if (res.status === 200) {
                for (const [lang, count] of Object.entries(res.data)) {
                    langTotal[lang] = (langTotal[lang] || 0) + count;
                }
            }
        } catch (error) {
            console.error(`Error fetching language stats for ${repo.name}: ${error.message}`);
        }
    }
    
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
        const url = `https://api.github.com/users/${USERNAME}`;
        const res = await axios.get(url, { headers });
        
        if (res.status === 200) {
            const data = res.data;
            return {
                publicRepos: data.public_repos || 0,
                followers: data.followers || 0,
                publicGists: data.public_gists || 0
            };
        }
    } catch (error) {
        console.error(`Error fetching commit stats: ${error.message}`);
    }
    
    return { publicRepos: 0, followers: 0, publicGists: 0 };
}

function generateCommitMarkdown(stats) {
    return (
        `📈 **요약 통계**\n` +
        `- 📦 공개 저장소: **${stats.publicRepos}개**\n` +
        `- 🧑‍💻 공개 Gist: **${stats.publicGists}개**\n` +
        `- 🤝 팔로워: **${stats.followers}명**`
    );
}

// 📊 Pie Chart SVG 생성
function generatePieChart(langTotal) {
    if (!Object.keys(langTotal).length) return;

    const canvas = createCanvas(600, 600);
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    const labels = Object.keys(langTotal);
    const sizes = Object.values(langTotal);
    const total = sizes.reduce((a, b) => a + b, 0);

    // ✅ GitHub 스타일 색상
    const githubColors = {
        'JavaScript': '#f1e05a',
        'Python': '#3572A5',
        'TypeScript': '#3178c6',
        'HTML': '#e34c26',
        'CSS': '#563d7c',
        'Shell': '#89e051',
        'Java': '#b07219',
        'C': '#555555',
        'C++': '#f34b7d',
        'Go': '#00ADD8',
        'Rust': '#dea584',
        // fallback 색상
        '_default': '#ccc'
};

    const colors = labels.map(lang => githubColors[lang] || githubColors._default);

    // Draw pie chart
    let startAngle = -0.5 * Math.PI;
    const cx = 300;
    const cy = 300;
    const radius = 200;

    for (let i = 0; i < sizes.length; i++) {
        const sliceAngle = (sizes[i] / total) * 2 * Math.PI;
        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.fillStyle = colors[i];
        ctx.arc(cx, cy, radius, startAngle, startAngle + sliceAngle);
        ctx.closePath();
        ctx.fill();
        startAngle += sliceAngle;
    }

    // Draw labels outside the chart
    startAngle = -0.5 * Math.PI;
    ctx.font = '14px sans-serif';
    ctx.textAlign = 'left';
    ctx.fillStyle = '#333';

    for (let i = 0; i < sizes.length; i++) {
        const sliceAngle = (sizes[i] / total) * 2 * Math.PI;
        const midAngle = startAngle + sliceAngle / 2;

        const labelX = cx + (radius + 30) * Math.cos(midAngle);
        const labelY = cy + (radius + 30) * Math.sin(midAngle);
        const percent = ((sizes[i] / total) * 100).toFixed(1);

        const label = `${labels[i]} (${percent}%)`;
        ctx.fillText(label, labelX, labelY);

        startAngle += sliceAngle;
    }

    const buffer = canvas.toBuffer('image/png');
    fs.writeFileSync('language-pie.png', buffer);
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

        readme = readme.replace(
            /(<!--START_LANGUAGE_CHART-->)[\s\S]*?(<!--END_LANGUAGE_CHART-->)/,
            `$1\n![언어 비율](language-pie.png)\n$2`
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
        
        generatePieChart(langTotal);
        updateReadme(langMd, commitMd);
    } catch (error) {
        console.error(`Error in main execution: ${error.message}`);
    }
}

main();