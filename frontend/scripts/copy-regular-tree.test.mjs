// Real ordinary filesystem fixtures plus explicitly authored I/O failure ports.
import assert from 'node:assert/strict';
import * as fs from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { after, test } from 'node:test';
import { dirname, isAbsolute, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { COPY_LIMITS, copyRegularTree } from './copy-regular-tree.mjs';

const repo = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const configured = process.env.CAOS_TEMP_ROOT;
assert.ok(configured && isAbsolute(configured), 'CAOS_TEMP_ROOT must name an external absolute fixture root');
const external = await fs.realpath(resolve(configured));
const below = (parent, path) => { const rel = relative(parent, path); return rel === '' || (!isAbsolute(rel) && rel !== '..' && !rel.startsWith('..' + sep)); };
assert.ok(!below(repo, external) && !below(external, repo), 'Fixture root must be outside the checkout and its ancestors');
const base = await fs.mkdtemp(join(external, 'regular-copy-'));
after(async () => {
  const owned = await fs.realpath(base);
  assert.ok(owned === resolve(base) && below(external, owned) && owned !== external);
  await fs.rm(owned, { recursive: true, force: false });
});
const sha = (raw) => createHash('sha256').update(raw).digest('hex');
async function fixture(count = 1) {
  const root = await fs.mkdtemp(join(base, 'case-')), source = join(root, 'source'), destination = join(root, 'destination');
  await fs.mkdir(source);
  for (let index = 0; index < count; index++) await fs.writeFile(join(source, 'f' + index), Buffer.alloc(4097 + index, index + 1));
  return { root, source, destination };
}
function messages(error) { return String(error.message) + (error.errors?.map(messages).join(' ') ?? ''); }
function track(overrides = {}) {
  const rows = [], buffers = new Set();
  let live = 0, maximum = 0;
  const io = { ...fs, ...overrides };
  io.open = async (path, flags, mode) => {
    const handle = await fs.open(path, flags, mode);
    const row = { path, flags, closeAttempts: 0 }; rows.push(row); live++; maximum = Math.max(maximum, live);
    const port = {
      stat: handle.stat.bind(handle), chmod: handle.chmod.bind(handle),
      read: async (buffer, ...args) => { buffers.add(buffer); return handle.read(buffer, ...args); }, write: handle.write.bind(handle),
      close: async () => { row.closeAttempts++; await handle.close(); live--; },
    };
    return overrides.decorate ? overrides.decorate(port, row) : port;
  };
  return { io, rows, buffers, get live() { return live; }, get maximum() { return maximum; } };
}
function assertClosed(observation) {
  assert.equal(observation.live, 0);
  assert.ok(observation.rows.length > 0);
  assert.ok(observation.rows.every(row => row.closeAttempts === 1), 'each exact acquired handle has one close attempt');
}
function authoredInfo(directory, size = 1n, ino = 1n) {
  return { dev: 1n, ino, size: directory ? 0n : size, mtimeNs: 1n, ctimeNs: 1n,
    mode: directory ? 0o40755n : 0o100644n, nlink: 1n,
    isSymbolicLink: () => false, isFile: () => !directory, isDirectory: () => directory };
}

test('complete nested empty and binary tree copies raw bytes with bounded active handles', async () => {
  const item = await fixture(12);
  await fs.mkdir(join(item.source, 'nested'));
  await fs.mkdir(join(item.source, 'empty'));
  const raw = Buffer.from(Array.from({ length: 131091 }, (_, index) => index % 256));
  await fs.writeFile(join(item.source, 'nested', 'binary'), raw);
  await fs.writeFile(join(item.source, 'zero'), '');
  const observation = track();
  const result = await copyRegularTree(item.source, item.destination, { io: observation.io });
  assert.equal(result.files, 14); assert.equal(result.directories, 3);
  assert.equal(sha(await fs.readFile(join(item.destination, 'nested', 'binary'))), sha(raw));
  for (let index = 0; index < 12; index++) assert.deepEqual(await fs.readFile(join(item.destination, 'f' + index)), await fs.readFile(join(item.source, 'f' + index)));
  assert.equal((await fs.stat(join(item.destination, 'zero'))).size, 0);
  assert.deepEqual(await fs.readdir(join(item.destination, 'empty')), []);
  assert.equal(observation.maximum, result.maximumOpenFiles);
  assert.ok(observation.maximum <= 8 && result.allocatedPayloadBytes <= 262144);
  assert.ok(observation.buffers.size <= 4 && [...observation.buffers].every(buffer => buffer.length === 65536));
  assert.ok([...observation.buffers].reduce((sum, buffer) => sum + buffer.length, 0) <= 262144);
  assertClosed(observation);
});

test('short writes are completed without losing bytes or overlapping writes on one handle', async () => {
  const item = await fixture();
  const raw = Buffer.alloc(150003, 171); await fs.writeFile(join(item.source, 'f0'), raw);
  let writes = 0, busy = false;
  const observation = track({ decorate(port, row) {
    if (row.flags !== 'wx') return port;
    const write = port.write;
    port.write = async (buffer, offset, length, position) => {
      assert.equal(busy, false); busy = true; writes++;
      try { return await write(buffer, offset, Math.min(length, 7777), position); }
      finally { busy = false; }
    };
    return port;
  } });
  await copyRegularTree(item.source, item.destination, { io: observation.io });
  assert.ok(writes > 3); assert.deepEqual(await fs.readFile(join(item.destination, 'f0')), raw);
  assertClosed(observation);
});

test('zero-progress write refuses and drains both acquired handles', async () => {
  const item = await fixture();
  const observation = track({ decorate(port, row) { if (row.flags === 'wx') port.write = async () => ({ bytesWritten: 0 }); return port; } });
  await assert.rejects(copyRegularTree(item.source, item.destination, { io: observation.io }), error => /nonprogress write/.test(messages(error)));
  assertClosed(observation);
});

test('premature EOF refuses incomplete bytes and drains both handles', async () => {
  const item = await fixture();
  const observation = track({ decorate(port, row) { if (row.flags === 'r') port.read = async () => ({ bytesRead: 0 }); return port; } });
  await assert.rejects(copyRegularTree(item.source, item.destination, { io: observation.io }), error => /incomplete source read/.test(messages(error)));
  assertClosed(observation);
});

test('real source change during copying refuses without accepting the partial output', async () => {
  const item = await fixture();
  let changed = false;
  const observation = track({ decorate(port, row) {
    if (row.flags !== 'r') return port;
    const read = port.read;
    port.read = async (...args) => {
      const result = await read(...args);
      if (!changed && result.bytesRead) {
        changed = true;
        await fs.writeFile(row.path, Buffer.alloc(4097, 99));
        await fs.utimes(row.path, new Date(), new Date(Date.now() + 10000));
      }
      return result;
    };
    return port;
  } });
  await assert.rejects(copyRegularTree(item.source, item.destination, { io: observation.io }), error => /source changed during read/.test(messages(error)));
  assert.equal(changed, true); assertClosed(observation);
});

test('shared real hardlinked source refuses before file copy', async () => {
  const item = await fixture();
  await fs.link(join(item.source, 'f0'), join(item.source, 'alias'));
  let opens = 0;
  await assert.rejects(copyRegularTree(item.source, item.destination, { io: { ...fs, open: async () => { opens++; throw new Error('not reached'); } } }), /shared file/);
  assert.equal(opens, 0);
});

test('authored redirected metadata refuses before opening payload', async () => {
  const item = await fixture(); let opens = 0;
  const io = { ...fs, lstat: async (path, options) => {
    const info = await fs.lstat(path, options);
    if (path !== item.source) return Object.assign(Object.create(info), { isSymbolicLink: () => true });
    return info;
  }, open: async () => { opens++; throw new Error('not reached'); } };
  await assert.rejects(copyRegularTree(item.source, item.destination, { io }), /redirected\/nonregular/);
  assert.equal(opens, 0);
});

test('repeated directory entry aliases refuse and close the exact directory handle', async () => {
  const item = await fixture(); let reads = 0, closes = 0;
  const actual = await fs.opendir(item.source), entry = await actual.read();
  const io = { ...fs, opendir: async () => ({ read: async () => ++reads <= 2 ? entry : null, close: async () => { closes++; await actual.close(); } }) };
  await assert.rejects(copyRegularTree(item.source, item.destination, { io }), /aliased\/overlong name/);
  assert.equal(closes, 1);
});

test('preexisting output and overlapping roots refuse without overwriting content', async () => {
  const item = await fixture(); await fs.mkdir(item.destination); await fs.writeFile(join(item.destination, 'sentinel'), 'keep');
  await assert.rejects(copyRegularTree(item.source, item.destination), error => error.code === 'EEXIST');
  assert.equal(await fs.readFile(join(item.destination, 'sentinel'), 'utf8'), 'keep');
  await assert.rejects(copyRegularTree(item.source, join(item.source, 'nested-output')), /overlapping trees/);
  assert.deepEqual(await fs.readdir(item.source), ['f0']);
});

test('destination acquisition failure still closes its exact acquired source', async () => {
  const item = await fixture(), marker = new Error('authored destination-open failure');
  const observation = track();
  const originalOpen = observation.io.open;
  observation.io.open = async (path, flags, mode) => { if (flags === 'wx') throw marker; return originalOpen(path, flags, mode); };
  await assert.rejects(copyRegularTree(item.source, item.destination, { io: observation.io }), error => messages(error).includes(marker.message));
  assert.equal(observation.rows.length, 1); assertClosed(observation);
});

test('failed close result stays failed and retained while the other handle closes once', async () => {
  const item = await fixture(), marker = new Error('authored close result unavailable');
  let uncertain;
  const observation = track({ decorate(port, row) {
    if (row.flags !== 'wx') return port;
    const close = port.close;
    port.close = async () => { await close(); throw marker; };
    uncertain = port;
    return port;
  } });
  await assert.rejects(copyRegularTree(item.source, item.destination, { io: observation.io }), error => {
    assert.ok(messages(error).includes(marker.message));
    assert.equal(error.copyState.openFiles, 1, 'unavailable close result is not relabelled healthy');
    assert.equal(error.errors[0].unsettledHandles[0], uncertain);
    return true;
  });
  assertClosed(observation);
});

test('directory read failure closes the acquired directory before any file is opened', async () => {
  const item = await fixture(), marker = new Error('authored directory read failed');
  let closes = 0, opens = 0;
  const io = { ...fs, opendir: async (path) => {
    const actual = await fs.opendir(path);
    return { read: async () => { throw marker; }, close: async () => { closes++; await actual.close(); } };
  }, open: async () => { opens++; throw new Error('not reached'); } };
  await assert.rejects(copyRegularTree(item.source, item.destination, { io }), error => error === marker);
  assert.equal(closes, 1); assert.equal(opens, 0);
});

test('oversized authored source metadata refuses before payload acquisition', async () => {
  const item = await fixture(); let opens = 0;
  const io = { ...fs, lstat: async (path, options) => {
    const info = await fs.lstat(path, options);
    return path === item.source ? info : Object.assign(Object.create(info), { size: BigInt(COPY_LIMITS.totalBytes) + 1n });
  }, open: async () => { opens++; throw new Error('not reached'); } };
  await assert.rejects(copyRegularTree(item.source, item.destination, { io }), /total bytes exceed bound/);
  assert.equal(opens, 0);
});

for (const kind of ['files', 'directories', 'characters', 'depth']) test('authored ' + kind + ' inventory overflow refuses before copying', async () => {
  const item = await fixture(0); let opens = 0, directoryCloses = 0;
  const directory = kind === 'directories' || kind === 'depth';
  const count = kind === 'files' ? COPY_LIMITS.files + 1 : kind === 'directories' ? COPY_LIMITS.directories : kind === 'characters' ? COPY_LIMITS.files : 1;
  const io = { ...fs,
    realpath: async path => resolve(path),
    lstat: async path => authoredInfo(path === item.source || directory),
    opendir: async () => {
      let next = 0;
      return { read: async () => next < count ? { name: kind === 'characters' ? 'x'.repeat(160) + next++ : 'n' + next++ } : null,
        close: async () => { directoryCloses++; } };
    },
    open: async () => { opens++; throw new Error('not reached'); },
  };
  const expected = kind === 'files' ? /file count/ : kind === 'directories' ? /directory count/ : kind === 'characters' ? /name inventory/ : /directory depth/;
  await assert.rejects(copyRegularTree(item.source, item.destination, { io }), expected);
  assert.equal(opens, 0); assert.ok(directoryCloses > 0);
});

test('entirely empty ordinary tree copies without opening payload handles', async () => {
  const item = await fixture(0), observation = track();
  const result = await copyRegularTree(item.source, item.destination, { io: observation.io });
  assert.equal(result.files, 0); assert.equal(result.directories, 1);
  assert.equal(result.allocatedPayloadBytes, 0); assert.equal(observation.rows.length, 0);
  assert.deepEqual(await fs.readdir(item.destination), []);
});

test('adversarial: same-size source replacement refuses before output acquisition', async () => {
  const item = await fixture();
  const source = join(item.source, 'f0'), replacement = join(item.root, 'replacement'), retained = join(item.root, 'retained-original');
  const originalBytes = await fs.readFile(source), originalInfo = await fs.stat(source, { bigint: true });
  await fs.writeFile(replacement, originalBytes);
  const observation = track(), open = observation.io.open;
  let replaced = false;
  observation.io.open = async (path, flags, mode) => {
    if (!replaced && path === source && flags === 'r') {
      await fs.rename(source, retained);
      await fs.rename(replacement, source);
      replaced = true;
    }
    return open(path, flags, mode);
  };
  await assert.rejects(copyRegularTree(item.source, item.destination, { io: observation.io }),
    error => /source changed before open/.test(messages(error)));
  assert.equal(replaced, true);
  assert.notEqual((await fs.stat(source, { bigint: true })).ino, originalInfo.ino);
  assert.equal((await fs.stat(source)).size, originalBytes.length);
  assert.deepEqual(await fs.readFile(source), originalBytes);
  assert.deepEqual(await fs.readFile(retained), originalBytes);
  assert.equal(observation.rows.length, 1);
  assert.equal(observation.rows[0].flags, 'r');
  assertClosed(observation);
});
