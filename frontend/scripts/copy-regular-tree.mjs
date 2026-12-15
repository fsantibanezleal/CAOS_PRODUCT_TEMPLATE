// Disposable test graph copying. This does not attest execution or replace raw-byte guards.
import * as filesystem from 'node:fs/promises';
import { isAbsolute, join, relative, resolve, sep } from 'node:path';

export const COPY_LIMITS = Object.freeze({
  workers: 4, bufferBytes: 64 * 1024, files: 16384, directories: 2048,
  totalBytes: 1024 ** 3, nameCharacters: 2 * 1024 ** 2, nameLength: 4096, depth: 64,
});
const requireCopy = (condition, message) => {
  if (!condition) throw new Error('COPY_REFUSED: ' + message);
};
const identity = (info) => [info.dev, info.ino, info.size, info.mtimeNs, info.ctimeNs];
const same = (left, right) => left.length === right.length && left.every((value, index) => value === right[index]);
const inside = (root, path) => {
  const value = relative(root, path);
  return value === '' || (!isAbsolute(value) && value !== '..' && !value.startsWith('..' + sep));
};

// io is a trusted local-test port. Normal callers use the actual Node filesystem.
// It is never loaded from input JSON, an environment string or a product request.
export async function copyRegularTree(source, destination, { io = filesystem } = {}) {
  requireCopy(typeof source === 'string' && isAbsolute(source), 'absolute source required');
  requireCopy(typeof destination === 'string' && isAbsolute(destination), 'absolute destination required');
  source = resolve(source);
  destination = resolve(destination);
  requireCopy(!inside(source, destination) && !inside(destination, source), 'overlapping trees');
  const state = { acquiredFiles: 0, closeAttempts: 0, successfulCloses: 0, openFiles: 0,
    maximumOpenFiles: 0, allocatedPayloadBytes: 0, copiedFiles: 0, copiedBytes: 0 };
  const failures = [];
  let stopped = false;
  async function checked(path, expected) {
    const info = await io.lstat(path, { bigint: true });
    requireCopy(!info.isSymbolicLink() && (info.isFile() || info.isDirectory()), 'redirected/nonregular entry: ' + path);
    requireCopy(await io.realpath(path) === resolve(path), 'redirected path: ' + path);
    if (info.isFile()) requireCopy(info.nlink === 1n, 'shared file: ' + path);
    if (expected) requireCopy(same(identity(info), identity(expected)), 'source changed: ' + path);
    return info;
  }
  const sourceInfo = await checked(source);
  requireCopy(sourceInfo.isDirectory(), 'source is not a directory');
  requireCopy(await io.realpath(resolve(destination, '..')) === resolve(destination, '..'), 'redirected destination parent');
  const directories = [{ source, destination, info: sourceInfo, depth: 0 }];
  const files = [], names = new Set();
  let nameCharacters = 0, totalBytes = 0n;
  // One directory is read incrementally at a time. No unbounded readdir array.
  for (let cursor = 0; cursor < directories.length; cursor++) {
    const directory = directories[cursor];
    await checked(directory.source, directory.info);
    const handle = await io.opendir(directory.source);
    let primary;
    try {
      while (true) {
        const entry = await handle.read();
        if (entry === null) break;
        requireCopy(entry.name !== '.' && entry.name !== '..' && !entry.name.includes('/') && !entry.name.includes('\\'), 'invalid entry name');
        const path = join(directory.source, entry.name), target = join(directory.destination, entry.name);
        const name = relative(source, path), key = name.toLowerCase();
        requireCopy(name.length <= COPY_LIMITS.nameLength && !names.has(key), 'aliased/overlong name');
        names.add(key);
        nameCharacters += name.length;
        requireCopy(nameCharacters <= COPY_LIMITS.nameCharacters, 'name inventory exceeds bound');
        const info = await checked(path);
        if (info.isDirectory()) {
          requireCopy(directory.depth < COPY_LIMITS.depth, 'directory depth exceeds bound');
          requireCopy(directories.length < COPY_LIMITS.directories, 'directory count exceeds bound');
          directories.push({ source: path, destination: target, info, depth: directory.depth + 1 });
        } else {
          requireCopy(info.size >= 0n && files.length < COPY_LIMITS.files, 'file count/size exceeds bound');
          totalBytes += info.size;
          requireCopy(totalBytes <= BigInt(COPY_LIMITS.totalBytes), 'total bytes exceed bound');
          files.push({ source: path, destination: target, info });
        }
      }
    } catch (error) { primary = error; }
    try { await handle.close(); } catch (error) {
      const failure = new AggregateError(primary ? [primary, error] : [error], 'Directory close failed; no file copy admitted');
      failure.unsettledDirectoryHandle = handle;
      throw failure;
    }
    if (primary) throw primary;
  }
  // Existing output is never overwritten or recursively removed.
  await io.mkdir(destination);
  for (const directory of directories.slice(1)) await io.mkdir(directory.destination);
  const workers = Math.min(COPY_LIMITS.workers, files.length);
  const buffers = Array.from({ length: workers }, () => Buffer.alloc(COPY_LIMITS.bufferBytes));
  state.allocatedPayloadBytes = workers * COPY_LIMITS.bufferBytes;
  let next = 0;
  async function copyFile(entry, buffer) {
    const handles = [null, null], closeErrors = [null, null];
    let acquired = 0, primary;
    const acquire = async (path, flags) => {
      const handle = await io.open(path, flags, Number(entry.info.mode & 0o777n));
      handles[acquired++] = handle;
      state.acquiredFiles++;
      state.openFiles++;
      state.maximumOpenFiles = Math.max(state.maximumOpenFiles, state.openFiles);
      return handle;
    };
    try {
      const input = await acquire(entry.source, 'r');
      const opened = await input.stat({ bigint: true });
      requireCopy(opened.isFile() && opened.nlink === 1n && same(identity(opened), identity(entry.info)), 'source changed before open');
      const output = await acquire(entry.destination, 'wx');
      const outputIdentity = await output.stat({ bigint: true });
      requireCopy(outputIdentity.isFile() && outputIdentity.nlink === 1n && outputIdentity.size === 0n, 'destination is not exclusive regular output');
      let copied = 0;
      while (true) {
        const { bytesRead } = await input.read(buffer, 0, buffer.length, null);
        requireCopy(Number.isSafeInteger(bytesRead) && bytesRead >= 0 && bytesRead <= buffer.length, 'invalid read progress');
        if (bytesRead === 0) break;
        requireCopy(BigInt(copied + bytesRead) <= opened.size, 'source grew during read');
        let offset = 0;
        while (offset < bytesRead) {
          const { bytesWritten } = await output.write(buffer, offset, bytesRead - offset, null);
          requireCopy(Number.isSafeInteger(bytesWritten) && bytesWritten > 0 && bytesWritten <= bytesRead - offset, 'invalid/nonprogress write');
          offset += bytesWritten;
        }
        copied += bytesRead;
      }
      requireCopy(BigInt(copied) === opened.size, 'incomplete source read');
      requireCopy(same(identity(await input.stat({ bigint: true })), identity(opened)), 'source changed during read');
      await checked(entry.source, entry.info);
      await output.chmod(Number(entry.info.mode & 0o777n));
      const written = await output.stat({ bigint: true });
      const visible = await checked(entry.destination);
      requireCopy(written.dev === outputIdentity.dev && written.ino === outputIdentity.ino &&
        written.size === BigInt(copied) && visible.dev === written.dev && visible.ino === written.ino &&
        visible.size === written.size, 'destination identity/size changed');
      state.copiedFiles++;
      state.copiedBytes += copied;
    } catch (error) { stopped = true; primary = error; }
    finally {
      // Cleanup uses the fixed ownership slots even if a peer operation fails.
      for (let index = acquired - 1; index >= 0; index--) {
        state.closeAttempts++;
        try { await handles[index].close(); state.successfulCloses++; state.openFiles--; }
        catch (error) { stopped = true; closeErrors[index] = error; }
      }
    }
    const errors = [primary, ...closeErrors].filter(error => error !== null && error !== undefined);
    if (errors.length) {
      const error = new AggregateError(errors, 'File copy failed; partial output retained');
      error.unsettledHandles = handles.filter((handle, index) => handle !== null && closeErrors[index] !== null);
      throw error;
    }
  }
  const outcomes = await Promise.allSettled(buffers.map(async (buffer) => {
    while (!stopped && next < files.length) {
      const entry = files[next++];
      try { await copyFile(entry, buffer); }
      catch (error) { stopped = true; failures.push(error); }
    }
  }));
  for (const result of outcomes) if (result.status === 'rejected') failures.push(result.reason);
  if (failures.length) {
    const error = new AggregateError(failures, 'Tree copy failed; partial output retained');
    error.copyState = { ...state };
    throw error;
  }
  requireCopy(state.copiedFiles === files.length && BigInt(state.copiedBytes) === totalBytes && state.openFiles === 0, 'incomplete tree copy');
  for (const directory of directories) await checked(directory.source, directory.info);
  // Apply directory permissions only after copying, so readonly source modes do not block construction.
  for (const directory of directories.toReversed()) await io.chmod(directory.destination, Number(directory.info.mode & 0o777n));
  return Object.freeze({ ...state, directories: directories.length, files: files.length,
    declaredPayloadLimit: COPY_LIMITS.workers * COPY_LIMITS.bufferBytes, declaredFileHandleLimit: COPY_LIMITS.workers * 2 });
}
