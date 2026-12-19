// Vercel static build script: injects API_URL (or NEXT_PUBLIC_API_URL / VITE_API_URL / RENDER_API_URL)
// into dist/config.js and copies index.html into dist/ for deployment.
const fs = require("fs");
const path = require("path");

const rawUrl =
  process.env.API_URL ||
  process.env.RENDER_API_URL ||
  process.env.NEXT_PUBLIC_API_URL ||
  process.env.VITE_API_URL ||
  "";

const cleanUrl = String(rawUrl).trim().replace(/\/+$/, "");
const distDir = path.join(__dirname, "dist");

fs.mkdirSync(distDir, { recursive: true });
fs.copyFileSync(path.join(__dirname, "index.html"), path.join(distDir, "index.html"));
fs.writeFileSync(
  path.join(distDir, "config.js"),
  `window.FLIPPER_API_URL = ${JSON.stringify(cleanUrl)};\n`,
  "utf8"
);

console.log(
  `Built frontend/dist (FLIPPER_API_URL=${cleanUrl ? cleanUrl : "<same-origin>"})`
);
