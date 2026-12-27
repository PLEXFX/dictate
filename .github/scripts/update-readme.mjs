// Rewrites the text between the release markers in README.md from the newest GitHub release.
// Run by .github/workflows/update-readme.yml. By hand: node .github/scripts/update-readme.mjs
import { readFileSync, writeFileSync } from "node:fs";

const APP = "Dictate";
const REPO = "PLEXFX/dictate";
const START = "<!-- release:start -->";
const END = "<!-- release:end -->";

const headers = { Accept: "application/vnd.github+json", "User-Agent": "update-readme" };
if (process.env.GITHUB_TOKEN) headers.Authorization = `Bearer ${process.env.GITHUB_TOKEN}`;

const response = await fetch(`https://api.github.com/repos/${REPO}/releases?per_page=30`, { headers });
if (!response.ok) throw new Error(`GitHub answered ${response.status}`);

// Betas count. A release without an installer is skipped so the link always works.
const installer = (release) => release.assets.find((a) => a.name.endsWith(".exe") && a.state === "uploaded");
const newest = (await response.json())
  .filter((release) => !release.draft && installer(release))
  .sort((a, b) => b.published_at.localeCompare(a.published_at))[0];
if (!newest) throw new Error("No published release has an installer");

const file = installer(newest);
const version = newest.tag_name.replace(/^v/, "").replace(/-beta\.?(\d+)$/, " beta $1");
const date = new Date(newest.published_at).toLocaleDateString("en-US", {
  year: "numeric", month: "long", day: "numeric", timeZone: "America/Los_Angeles",
});
const block = [
  START,
  "",
  "| System | Version | File | Size |",
  "| --- | --- | --- | --- |",
  `| Windows 11, 64-bit | ${version} | [${file.name}](${file.browser_download_url}) | ${Math.round(file.size / 1e6)} MB |`,
  "",
  `Released ${date}. [See what's new in ${APP} ${version}](${newest.html_url}) or browse [all releases](https://github.com/${REPO}/releases).`,
  "",
  END,
].join("\n");

const readme = readFileSync("README.md", "utf8");
const eol = readme.includes("\r\n") ? "\r\n" : "\n";
const start = readme.indexOf(START);
const end = readme.indexOf(END);
if (start < 0 || end < start) throw new Error("README.md is missing its release markers");
writeFileSync("README.md", readme.slice(0, start) + block.replaceAll("\n", eol) + readme.slice(end + END.length));
console.log(`README shows ${newest.tag_name}`);
