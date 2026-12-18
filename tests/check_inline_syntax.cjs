/* node --check on every inline <script> block in index.html */
const fs = require('fs'), cp = require('child_process');
const src = fs.readFileSync(__dirname + '/../index.html', 'utf8');
const re = /<script\b[^>]*>([\s\S]*?)<\/script>/gi;
let m, i = 0, blocks = 0;
while ((m = re.exec(src)) !== null) {
  if (m[1].trim()) {
    try { cp.execFileSync('node', ['--check'], {input: m[1]}); blocks++; }
    catch (e) { console.log('BLOCK', i, String(e.stderr).slice(0, 500)); process.exit(1); }
  }
  i++;
}
console.log('syntax OK', blocks, 'script blocks');
