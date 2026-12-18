#!/usr/bin/env node
/* Anchor-count helper for anchor-based patching.
   Usage: node tests/anchor_count.cjs <file> <anchor> [anchor...]
   Prints "<count>\t<anchor>" per anchor; exits 1 if any count !== 1. */
'use strict';
const fs = require('fs');
const [file, ...anchors] = process.argv.slice(2);
if (!file || !anchors.length) {
  console.error('usage: node tests/anchor_count.cjs <file> <anchor> [anchor...]');
  process.exit(2);
}
const text = fs.readFileSync(file, 'utf8');
let bad = 0;
for (const a of anchors) {
  const n = text.split(a).length - 1;
  if (n !== 1) bad++;
  console.log(n + '\t' + a);
}
process.exit(bad ? 1 : 0);
