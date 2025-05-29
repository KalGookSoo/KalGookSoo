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
    if (!Object.keys(langTotal).length) {
        return;
    }
    
    const { createCanvas } = require('canvas');
    const canvas = createCanvas(600, 600);
    const ctx = canvas.getContext('2d');
    
    const labels = Object.keys(langTotal);
    const sizes = Object.values(langTotal);
    const total = sizes.reduce((sum, size) => sum + size, 0);
    
    // Generate colors
    const colors = labels.map((_, i) => {
        const hue = (i * 137.5) % 360;
        return `hsl(${hue}, 70%, 60%)`;
    });
    
    // Draw pie chart
    let startAngle = 0;
    ctx.font = '14px Arial';
    
    // Title
    ctx.font = 'bold 20px Arial';
    ctx.fillText('언어 비율 (Private 포함)', 200, 30);
    ctx.font = '14px Arial';
    
    // Draw pie slices
    for (let i = 0; i < sizes.length; i++) {
        const sliceAngle = 2 * Math.PI * sizes[i] / total;
        
        ctx.beginPath();
        ctx.fillStyle = colors[i];
        ctx.moveTo(300, 300);
        ctx.arc(300, 300, 250, startAngle, startAngle + sliceAngle);
        ctx.closePath();
        ctx.fill();
        
        // Add percentage labels
        const percent = (sizes[i] / total * 100).toFixed(1);
        const midAngle = startAngle + sliceAngle / 2;
        const labelRadius = 180;
        const labelX = 300 + labelRadius * Math.cos(midAngle);
        const labelY = 300 + labelRadius * Math.sin(midAngle);
        
        ctx.fillStyle = 'black';
        ctx.fillText(`${labels[i]}: ${percent}%`, labelX - 40, labelY);
        
        startAngle += sliceAngle;
    }
    
    // Save to SVG
    const svgOutput = `
    <svg width="600" height="600" xmlns="http://www.w3.org/2000/svg">
      <image href="data:image/png;base64,${canvas.toBuffer().toString('base64')}" width="600" height="600"/>
    </svg>
    `;
    
    fs.writeFileSync('language-pie.svg', svgOutput);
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
        
        generatePieChart(langTotal);
        updateReadme(langMd, commitMd);
    } catch (error) {
        console.error(`Error in main execution: ${error.message}`);
    }
}

main();