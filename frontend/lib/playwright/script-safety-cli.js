// Command line entry for script-safety.js, used by backend/services/script_safety.py.
// Reads a JSON array of scripts from stdin and writes one result per script.

const { checkScript } = require('./script-safety');

const chunks = [];
process.stdin.on('data', (chunk) => chunks.push(chunk));
process.stdin.on('end', () => {
  const scripts = JSON.parse(Buffer.concat(chunks).toString('utf8'));
  process.stdout.write(JSON.stringify(scripts.map((script) => checkScript(script))));
});
