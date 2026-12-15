// Actual existing CLI in a disposable local copy. No installed source/type output
// is modified; authored inputs are structural codegen fixtures, not domain data.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { appendFileSync, cpSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, realpathSync, writeFileSync } from 'node:fs';
import { open } from 'node:fs/promises';
import { copyRegularTree } from './copy-regular-tree.mjs';
import { dirname, isAbsolute, join, relative, resolve, sep } from 'node:path';
import { spawnSync } from 'node:child_process';
import { after, before, test } from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const repo = resolve(frontend, '..');
const contracts = join(repo, 'docs', 'contracts');
const readJSON = (path) => JSON.parse(readFileSync(path, 'utf8'));
const digest = (raw) => createHash('sha256').update(raw.toString('utf8').replace(/\r\n/g, '\n')).digest('hex');
let base, stage, target, input, preload, vendorBefore;
const started = performance.now();
function progress(name, details = {}) {
  const row = { stage: name, elapsedMs: Math.round(performance.now() - started), pid: process.pid, ...details };
  process.stderr.write(`${JSON.stringify(row)}\n`);
  if (base) appendFileSync(join(base, 'stages.jsonl'), `${JSON.stringify(row)}\n`);
}

async function vendorSnapshot() {
  progress('vendor-snapshot-start');
  const pending = [], files = [], directories = [], names = new Set();
  function admit(path, name) {
    const identity = name.replace(/[\\/]/g, '/').toLowerCase();
    assert.ok(!names.has(identity), `aliased vendor entry: ${name}`);
    names.add(identity);
    const info = lstatSync(path, { bigint: true });
    assert.ok(!info.isSymbolicLink(), `redirected vendor entry: ${name}`);
    assert.ok(info.isFile() || info.isDirectory(), `unknown nonregular vendor entry: ${name}`);
    assert.equal(realpathSync.native(path), resolve(path), `redirected vendor path: ${name}`);
    if (info.isFile()) {
      assert.equal(info.nlink, 1n, `shared hardlinked vendor entry: ${name}`);
      pending.push({ path, name, info });
    } else directories.push(name);
    return info;
  }
  function visit(folder) {
    for (const entry of readdirSync(folder, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      const path = join(folder, entry.name), name = relative(stage, path);
      const info = admit(path, name);
      if (info.isDirectory()) visit(path);
    }
  }
  const modules = join(stage, 'frontend', 'node_modules');
  assert.ok(!lstatSync(modules).isSymbolicLink() && realpathSync.native(modules) === resolve(modules), 'redirected vendor root');
  visit(modules);
  for (const name of ['package.json', 'scripts/gen-contract-types.mjs', 'scripts/normalize-contract-document.mjs', 'scripts/codegen-compatibility.mjs']) {
    assert.ok(admit(join(stage, 'frontend', name), name).isFile(), `nonregular copied source: ${name}`);
  }
  let next = 0;
  async function worker() {
    // Four workers own exactly one64KiB payload buffer each. No whole-file read.
    const buffer = Buffer.alloc(64 * 1024);
    while (next < pending.length) {
      const { path, name, info } = pending[next++];
      const handle = await open(path, 'r');
      try {
        const before = await handle.stat({ bigint: true });
        assert.ok(before.isFile() && before.nlink === 1n, `nonregular/shared open vendor entry: ${name}`);
        const identity = ({ dev, ino, size, mtimeNs }) => [dev, ino, size, mtimeNs];
        assert.deepEqual(identity(before), identity(info), `vendor entry changed before open: ${name}`);
        const hash = createHash('sha256');
        let bytes = 0n;
        while (true) {
          const { bytesRead } = await handle.read(buffer, 0, buffer.length, null);
          if (!bytesRead) break;
          hash.update(buffer.subarray(0, bytesRead));
          bytes += BigInt(bytesRead);
        }
        assert.deepEqual(identity(await handle.stat({ bigint: true })), identity(before), `vendor entry changed during read: ${name}`);
        assert.equal(bytes, before.size, `incomplete vendor entry: ${name}`);
        files.push([name, hash.digest('hex')]);
      } finally { await handle.close(); }
    }
  }
  // Drain every acquired handle even if another worker refuses its entry.
  const outcomes = await Promise.allSettled(Array.from({ length: 4 }, worker));
  const failure = outcomes.find((outcome) => outcome.status === 'rejected');
  if (failure) throw failure.reason;
  files.sort((a, b) => a[0].localeCompare(b[0]));
  directories.sort((a, b) => a.localeCompare(b));
  progress('vendor-snapshot-end', { files: files.length, directories: directories.length,
    maximumConcurrentFiles: 4, maximumPayloadBuffers: 4 * 64 * 1024 });
  return { directories, files };
}

before(async () => {
  const configured = process.env.CAOS_TEMP_ROOT;
  assert.ok(configured && isAbsolute(configured), 'CAOS_TEMP_ROOT must explicitly name an external absolute test root');
  const temporary = resolve(configured);
  const inside = (parent, child) => { const value = relative(parent, child); return !value || (!isAbsolute(value) && value !== '..' && !value.startsWith(`..${sep}`)); };
  assert.ok(!inside(repo, temporary) && !inside(temporary, repo), 'CAOS_TEMP_ROOT must be outside the checkout and its ancestors');
  mkdirSync(temporary, { recursive: true });
  base = mkdtempSync(join(temporary, 'type-projection-'));
  progress('setup-start');
  stage = join(base, 'stage');
  for (const relative of ['package.json', 'scripts/gen-contract-types.mjs', 'scripts/normalize-contract-document.mjs', 'scripts/codegen-compatibility.mjs']) {
    const destination = join(stage, 'frontend', relative);
    mkdirSync(dirname(destination), { recursive: true });
    cpSync(join(frontend, relative), destination);
  }
  const modules = join(stage, 'frontend', 'node_modules');
  progress('vendor-copy-start');
  await copyRegularTree(join(frontend, 'node_modules'), modules);
  progress('vendor-copy-end');
  target = join(stage, 'frontend', 'src', 'lib', 'contract.gen.ts');
  input = join(stage, 'docs', 'contracts', 'api.openapi.json');
  mkdirSync(dirname(target), { recursive: true });
  mkdirSync(dirname(input), { recursive: true });
  preload = join(base, 'deny-network.mjs');
  writeFileSync(preload, `import fs from 'node:fs';import http from 'node:http';import https from 'node:https';
import net from 'node:net';import tls from 'node:tls';import {syncBuiltinESMExports} from 'node:module';
const event=(kind)=>fs.appendFileSync(process.env.PROCESS_RECEIPT,JSON.stringify({kind,pid:process.pid,ppid:process.ppid,at:new Date().toISOString(),argv:process.argv})+'\\n');event('acquired');process.on('exit',()=>event('exited'));
const attempts=[];const deny=(kind)=>(...args)=>{attempts.push({kind,target:String(args[0])});throw new Error('NETWORK_DENIED:'+kind);};
globalThis.fetch=deny('fetch');for(const [label,mod,keys] of [['http',http,['get','request']],['https',https,['get','request']],['net',net,['connect','createConnection']],['tls',tls,['connect']]])for(const key of keys)mod[key]=deny(label+'.'+key);
syncBuiltinESMExports();process.on('exit',()=>fs.writeFileSync(process.env.NETWORK_RECEIPT,JSON.stringify({attempts})));
`);
  // Prepare once before sealing the disposable vendor graph. Later generator
  // invocations must not change any dependency/source byte, even on failure.
  progress('compatibility-import-start');
  const compatibility = await import(pathToFileURL(join(stage, 'frontend', 'scripts', 'codegen-compatibility.mjs')).href);
  progress('compatibility-import-end');
  compatibility.prepareCodegenCompatibility(join(stage, 'frontend'));
  progress('compatibility-prepare-end');
  vendorBefore = await vendorSnapshot();
  progress('setup-end');
});

after(async () => {
  if (vendorBefore) {
    const vendorAfter = await vendorSnapshot();
    writeFileSync(join(base, 'vendor-guard.json'), JSON.stringify({ unchanged: JSON.stringify(vendorBefore) === JSON.stringify(vendorAfter), before: vendorBefore, after: vendorAfter }));
    assert.deepEqual(vendorAfter, vendorBefore, 'disposable vendor/source graph changed during codegen tests');
  }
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
  progress('cli-start', { label });
  const result = spawnSync(process.execPath, args, { cwd: join(stage, 'frontend'), encoding: 'utf8', timeout: 60000,
    env: { ...process.env, CAOS_TEMP_ROOT: base, NETWORK_RECEIPT: network, PROCESS_RECEIPT: join(base, 'processes.jsonl') } });
  progress('cli-end', { label, childPid: result.pid, status: result.status, signal: result.signal, error: result.error?.code });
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

function authoredIndex(document, schema) {
  const row = document['x-caos-source-schemas'].find((entry) => entry.role === 'index');
  const source = join(dirname(input), row.path);
  writeFileSync(source, JSON.stringify(schema));
  row.sha256 = digest(readFileSync(source));
  document.components.schemas[row.component] = { ...structuredClone(schema), $id: document.components.schemas[row.component].$id };
  writeFileSync(input, JSON.stringify(document));
}

function compileProbe(label, code, expected = 0) {
  const path = join(stage, 'frontend', `${label}.ts`);
  writeFileSync(path, code);
  const network = join(base, `${label}.tsc.network.json`);
  progress('tsc-start', { label });
  const result = spawnSync(process.execPath, ['--import', pathToFileURL(preload).href, join(stage, 'frontend', 'node_modules', 'typescript', 'bin', 'tsc'),
    '--noEmit', '--strict', '--skipLibCheck', '--moduleResolution', 'bundler', '--module', 'ESNext', '--target', 'ES2022', path],
  { cwd: join(stage, 'frontend'), encoding: 'utf8', timeout: 60000,
    env: { ...process.env, NETWORK_RECEIPT: network, PROCESS_RECEIPT: join(base, 'processes.jsonl') } });
  progress('tsc-end', { label, childPid: result.pid, status: result.status, signal: result.signal, error: result.error?.code });
  writeFileSync(join(base, `${label}.tsc.log`), `${result.stdout || ''}${result.stderr || ''}`);
  assert.equal(result.error, undefined);
  assert.equal(result.status, expected, `${result.stdout}\n${result.stderr}`);
  assert.deepEqual(readJSON(network).attempts, []);
}

test('nested resource anchors, escaped pointers, cross-resource refs and literal data compile', () => {
  const document = fixture();
  const literal = { $id: 'literal', $ref: 'literal', $dynamicRef: 'literal', $defs: { type: 'integer' } };
  authoredIndex(document, { $schema: 'https://json-schema.org/draft/2020-12/schema', $id: 'case-index.schema.json',
    type: 'object', additionalProperties: false, required: ['named', 'pointed', 'cross', 'literal'],
    $defs: { child: { $id: 'child.schema.json', $anchor: 'named', type: 'object', required: ['count'],
      properties: { count: { type: 'number' } } }, 'escaped/key': { type: 'integer' } },
    properties: { named: { $ref: 'child.schema.json#named' }, pointed: { $ref: '#/$defs/escaped~1key' },
      cross: { $ref: 'trace.schema.json#/properties/summary/properties/peak_I' }, literal: { const: literal } } });
  const result = run('nested-static');
  assert.equal(result.status, 0, result.stderr);
  assert.deepEqual(result.network, []);
  compileProbe('nested-static', `import type {components} from './src/lib/contract.gen';
type Index=components['schemas']['CaseIndex'];
type HasArtificialDefs='$defs' extends keyof Index ? true : false;const noArtificialDefs:HasArtificialDefs=false;
const good:Index={named:{count:3},pointed:4,cross:1.25,literal:${JSON.stringify(literal)}};
// @ts-expect-error an actual schema number cannot be boolean
const wrongNumber:Index={...good,pointed:true};
// @ts-expect-error literal instance $ref must not become a relocated schema ref
const wrongLiteral:Index={...good,literal:{...good.literal,$ref:'changed'}};
void wrongNumber;void wrongLiteral;
`);
});

test('conflicting nested resource aliases refuse before retrieval and output', () => {
  const document = fixture();
  authoredIndex(document, { $id: 'case-index.schema.json', $defs: {
    a: { $id: 'shared.schema.json', type: 'number' }, b: { $id: 'shared.schema.json', type: 'string' } } });
  const before = readFileSync(target);
  const result = run('resource-collision');
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /conflicting resource alias/);
  assert.deepEqual(result.network, []);
  assert.deepEqual(readFileSync(target), before);
});

test('one hoisted definition name cannot silently overwrite a different definition', () => {
  const document = fixture();
  authoredIndex(document, { $id: 'case-index.schema.json', $defs: { text: { type: 'string' } }, $ref: '#/$defs/text' });
  const before = readFileSync(target);
  const result = run('definition-collision');
  assert.notEqual(result.status, 0);
  assert.equal(result.stderr, 'Contract normalization: incompatible shared definition: text\n');
  assert.deepEqual(result.network, []);
  assert.deepEqual(readFileSync(target), before);
});

test('unregistered resources and non-schema instance targets never become retrieved types', () => {
  for (const [label, ref, message] of [
    ['unregistered', 'https://unregistered.invalid/forbidden', /unregistered resource reference/],
    ['instance-target', '#/properties/literal/const', /does not select a registered schema node/],
  ]) {
    const document = fixture();
    authoredIndex(document, { $id: 'case-index.schema.json', type: 'object', properties: {
      value: { $ref: ref }, literal: { const: { type: 'number' } } } });
    const before = readFileSync(target);
    const result = run(label);
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, message);
    assert.deepEqual(result.network, []);
    assert.deepEqual(readFileSync(target), before);
  }
});

test('manifest aliases, extra rows and wrong success joins refuse explicitly', () => {
  for (const [label, mutate, message] of [
    ['alias-row', (doc) => doc['x-caos-source-schemas'].push(structuredClone(doc['x-caos-source-schemas'][0])), /aliased source bindings/],
    ['extra-row', (doc) => doc['x-caos-source-schemas'].push({ ...doc['x-caos-source-schemas'][0], role: 'extra', component: 'Extra', path: 'schemas/extra.schema.json' }), /extra source binding/],
    ['wrong-join', (doc) => { doc['x-caos-source-schemas'].find((row) => row.role === 'index').role = 'incorrect'; }, /role\/success component mismatch/],
  ]) {
    const document = fixture();
    mutate(document);
    writeFileSync(input, JSON.stringify(document));
    const before = readFileSync(target);
    const result = run(label);
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, message);
    assert.deepEqual(result.network, []);
    assert.deepEqual(readFileSync(target), before);
  }
});
