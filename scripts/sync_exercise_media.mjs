// Sync exercise media (exgif/exthumb) from web/ into the Android assets.
// Source of truth: web/assets/exgif/*.webp and web/assets/exthumb/*.webp
// (animated WebP is what the app loads: assets/exgif/<id>.webp and
// assets/exthumb/<id>.webp, guarded by the BUNDLED_EXGIF / BUNDLED_EXTHUMB
// sets in index.html). Run by CI before the APK build, this script:
// 1. copies web/assets/exgif and web/assets/exthumb into
//    android/app/src/main/assets/www/assets/ (creating the folders);
// 2. rewrites the BUNDLED_EXGIF / BUNDLED_EXTHUMB sets in BOTH index.html
//    copies (web/ and www/) to exactly the ids present on disk, so the
//    catalog/preview actually request the bundled files;
// 3. updates exgifCount/exthumbCount in both asset-manifest.json copies;
// 4. prints the counts, exports EXGIF_COUNT/EXTHUMB_COUNT to GITHUB_ENV
//    when available, and warns (without failing) when a folder is empty
//    or missing, so a build never silently ships 0 GIFs unnoticed.
// It never invents media: with no files in web/assets, counts stay 0 and
// the warning says exactly what is missing.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const web = path.join(root, "web");
const www = path.join(root, "android", "app", "src", "main", "assets", "www");
const media = [["exgif", "BUNDLED_EXGIF"], ["exthumb", "BUNDLED_EXTHUMB"]];
function idsIn(folder) {
if (!fs.existsSync(folder)) return [];
return fs.readdirSync(folder).filter((f) => f.endsWith(".webp")).map((f) => f.slice(0, -5)).sort();
}
function syncFolder(name) {
let src = path.join(web, "assets", name);
let dst = path.join(www, "assets", name);
let ids = idsIn(src);
if (ids.length === 0 && idsIn(dst).length > 0) {
const tmp = src;
src = dst;
dst = tmp;
ids = idsIn(src);
}
if (ids.length > 0) {
fs.mkdirSync(dst, { recursive: true });
for (const id of ids) {
fs.copyFileSync(path.join(src, id + ".webp"), path.join(dst, id + ".webp"));
}
}
const webFolder = path.join(web, "assets", name);
const stray = fs.existsSync(webFolder) ? fs.readdirSync(webFolder).filter((f) => f.endsWith(".gif")) : [];
if (stray.length > 0) {
console.log("::warning::" + stray.length + " .gif file(s) in web/assets/" + name + "/ are ignored: the app loads animated .webp (assets/" + name + "/<id>.webp). Convert them to .webp.");
}
return ids;
}
function patchIndex(file, sets) {
if (!fs.existsSync(file)) {
console.log("::warning::" + file + " not found; skipping guard update");
return;
}
let html = fs.readFileSync(file, "utf8");
for (const entry of Object.entries(sets)) {
const constName = entry[0];
const ids = entry[1];
const pattern = new RegExp("const " + constName + " = new Set\\(\\[.*?\\]\\);", "s");
if (!pattern.test(html)) {
console.log("::warning::" + constName + " guard not found in " + file);
}
html = html.replace(pattern, "const " + constName + " = new Set(" + JSON.stringify(ids) + ");");
}
fs.writeFileSync(file, html);
}
function patchManifest(file, counts) {
if (!fs.existsSync(file)) return;
let data;
try {
data = JSON.parse(fs.readFileSync(file, "utf8"));
} catch (err) {
return;
}
data.exgifCount = counts.exgif;
data.exthumbCount = counts.exthumb;
fs.writeFileSync(file, JSON.stringify(data, null, 2) + "\n");
}
const sets = {};
const counts = {};
for (const pair of media) {
const name = pair[0];
const ids = syncFolder(name);
sets[pair[1]] = ids;
counts[name] = ids.length;
console.log(name + ": " + ids.length + " file(s) -> assets/www/assets/" + name + "/");
if (ids.length === 0) {
console.log("::warning::web/assets/" + name + "/ is missing or has no .webp files; the APK will ship 0 " + name + " files. Upload the exercise media as animated .webp named by exercise id into web/assets/" + name + "/.");
}
}
patchIndex(path.join(web, "index.html"), sets);
patchIndex(path.join(www, "index.html"), sets);
patchManifest(path.join(web, "asset-manifest.json"), counts);
patchManifest(path.join(www, "asset-manifest.json"), counts);
if (process.env.GITHUB_ENV) {
fs.appendFileSync(process.env.GITHUB_ENV, "EXGIF_COUNT=" + counts.exgif + "\nEXTHUMB_COUNT=" + counts.exthumb + "\n");
}
if (process.env.GITHUB_STEP_SUMMARY) {
fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, "- exgif no APK: **" + counts.exgif + "**\n- exthumb no APK: **" + counts.exthumb + "**\n");
}
