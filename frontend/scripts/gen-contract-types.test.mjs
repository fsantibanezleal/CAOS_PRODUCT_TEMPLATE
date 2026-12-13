// Actual existing CLI in a disposable local copy. No installed source/type output
// is modified; authored inputs are structural codegen fixtures, not domain data.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { cpSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve, toNamespacedPath } from 'node:path';
import { spawnSync } from 'node:child_process';
import { before, test } from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const repo = resolve(frontend, '..');
const contracts = join(repo, 'docs', 'contracts');
const readJSON = (path) => JSON.parse(readFileSync(path, 'utf8'));
const digest = (raw) => createHash('sha256').update(raw.toString('utf8').replace(/\r\n/g, '\n')).digest('hex');
let base, stage, target, input, preload;

before(() => {
  const temporary = resolve(process.env.CAOS_TEMP_ROOT || tmpdir());
  mkdirSync(temporary, { recursive: true });
  base = mkdtempSync(join(temporary, 'type-projection-'));
  stage = join(base, 'stage');
  for (const relative of ['package.json', 'scripts/gen-contract-types.mjs', 'scripts/codegen-compatibility.mjs']) {
    const destination = join(stage, 'frontend', relative);
    mkdirSync(dirname(destination), { recursive: true });
    cpSync(join(frontend, relative), destination);
  }
  const modules = join(stage, 'frontend', 'node_modules');
  cpSync(toNamespacedPath(join(frontend, 'node_modules')), toNamespacedPath(modules), { recursive: true });
  target = join(stage, 'frontend', 'src', 'lib', 'contract.gen.ts');
  input = join(stage, 'docs', 'contracts', 'api.openapi.json');
  mkdirSync(dirname(target), { recursive: true });
  mkdirSync(dirname(input), { recursive: true });
  preload = join(base, 'deny-network.mjs');
  writeFileSync(preload, `import fs from 'node:fs';import http from 'node:http';import https from 'node:https';
import net from 'node:net';import tls from 'node:tls';import {syncBuiltinESMExports} from 'node:module';
const attempts=[];const deny=(kind)=>(...args)=>{attempts.push({kind,target:String(args[0])});throw new Error('NETWORK_DENIED:'+kind);};
globalThis.fetch=deny('fetch');for(const [label,mod,keys] of [['http',http,['get','request']],['https',https,['get','request']],['net',net,['connect','createConnection']],['tls',tls,['connect']]])for(const key of keys)mod[key]=deny(label+'.'+key);
syncBuiltinESMExports();process.on('exit',()=>fs.writeFileSync(process.env.NETWORK_RECEIPT,JSON.stringify({attempts})));
`);
});

function fixture() {
  cpSync(join(contracts, 'schemas'), join(stage, 'docs', 'contracts', 'schemas'), { recursive: true });
  const document = readJSON(join(contracts, 'api.openapi.json'));
  writeFileSync(input, JSON.stringify(document));
  writeFileSync(target, '// output sentinel\n');
  return document;
}

function run(label, { check = false } = {}) {
  const network = join(base, `${label}.network.json`);
  // Old CLI ignores new flags, so their values deliberately equal this D copy's
  // existing default paths. Even its negative behavior cannot touch the checkout.
  const args = ['--import', pathToFileURL(preload).href, join(stage, 'frontend', 'scripts', 'gen-contract-types.mjs'),
    '--input', input, '--output', target, ...(check ? ['--check'] : [])];
  const result = spawnSync(process.execPath, args, { cwd: join(stage, 'frontend'), encoding: 'utf8', timeout: 60000,
    env: { ...process.env, CAOS_TEMP_ROOT: base, NETWORK_RECEIPT: network } });
  writeFileSync(join(base, `${label}.stdout`), result.stdout || '');
  writeFileSync(join(base, `${label}.stderr`), result.stderr || '');
  assert.equal(result.error, undefined, `tool invocation failed: ${result.error}`);
  return { ...result, network: readJSON(network).attempts };
}

test('legacy local schema refs still generate with the actual pinned tool', () => {
  const document = fixture();
  for (const row of document['x-caos-source-schemas']) {
    document.components.schemas[row.component] = { $ref: row.path };
  }
  delete document['x-caos-source-schemas'];
  writeFileSync(input, JSON.stringify(document));
  const result = run('legacy-positive');
  assert.equal(result.status, 0, result.stderr);
  assert.deepEqual(result.network, []);
  assert.match(readFileSync(target, 'utf8'), /interface components/);
});

test('current source-verified embedded resources generate without retrieval', () => {
  fixture();
  const result = run('actual-embedded');
  assert.equal(result.status, 0, result.stderr);
  assert.deepEqual(result.network, []);
  assert.match(readFileSync(target, 'utf8'), /interface components/);
});

test('raw source drift gives the actual currency refusal before retrieval or output', () => {
  const document = fixture();
  const row = document['x-caos-source-schemas'].find((entry) => entry.role === 'artifact');
  const source = join(dirname(input), row.path);
  const schema = readJSON(source);
  schema.properties.authored_field = { type: 'number' };
  writeFileSync(source, JSON.stringify(schema));
  const before = readFileSync(target);
  const result = run('source-drift', { check: true });
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /contract\.gen\.ts is not current.*source/i);
  assert.deepEqual(result.network, []);
  assert.deepEqual(readFileSync(target), before);
});

test('embedded resources require the complete source-binding manifest', () => {
  const document = fixture();
  delete document['x-caos-source-schemas'];
  writeFileSync(input, JSON.stringify(document));
  const before = readFileSync(target);
  const result = run('missing-bindings');
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /codegen:.*source binding/i);
  assert.deepEqual(result.network, []);
  assert.deepEqual(readFileSync(target), before);
});

test('actual dynamic references explicitly refuse static type projection before output', () => {
  const document = fixture();
  const row = document['x-caos-source-schemas'].find((entry) => entry.role === 'index');
  const source = join(dirname(input), row.path);
  const schema = readJSON(source);
  schema.$dynamicAnchor = 'node';
  schema.properties.authored_child = { $dynamicRef: '#node' };
  writeFileSync(source, JSON.stringify(schema));
  row.sha256 = digest(readFileSync(source));
  const embedded = document.components.schemas[row.component];
  embedded.$dynamicAnchor = 'node';
  embedded.properties.authored_child = { $dynamicRef: `${embedded.$id}#node` };
  writeFileSync(input, JSON.stringify(document));
  const before = readFileSync(target);
  const result = run('dynamic-refusal');
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /Unsupported type projection: \$dynamicRef/);
  assert.deepEqual(result.network, []);
  assert.deepEqual(readFileSync(target), before);
});
