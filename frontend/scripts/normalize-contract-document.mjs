// Bounded schema-aware code-generation view. Source JSON and provenance remain untouched.
// Static source resources are explicit opt-in; no network or dynamic evaluation.
import { posix } from 'node:path';

const MAPS = new Set(['properties', 'patternProperties', 'dependentSchemas', '$defs']);
const SINGLES = new Set(['not', 'if', 'then', 'else', 'items', 'contains', 'additionalProperties',
  'unevaluatedProperties', 'unevaluatedItems', 'propertyNames', 'contentSchema']);
const ARRAYS = new Set(['allOf', 'anyOf', 'oneOf', 'prefixItems']);
const DOLLARS = new Set(['$ref', '$defs', '$id', '$schema', '$comment']);
const UNSUPPORTED = new Set(['definitions', 'dependencies', 'additionalItems', 'id', 'discriminator']);
const ANNOTATIONS = new Set(['$ref', '$defs', '$id', '$comment', '$schema', 'title', 'description', 'default', 'examples',
  'deprecated', 'readOnly', 'writeOnly', 'externalDocs', 'xml']);
const DIALECTS = new Set(['https://json-schema.org/draft/2020-12/schema',
  'https://spec.openapis.org/oas/3.1/dialect/base']);
const key = (tokens) => JSON.stringify(tokens);
const pointer = (tokens) => tokens.map((token) => {
  const escaped = token.replaceAll('~', '~0').replaceAll('/', '~1');
  try { return encodeURI(escaped).replaceAll('#', '%23'); }
  catch { fail('unencodable output URI fragment token'); }
}).join('/');
const reference = (name, tail = []) => '#/components/schemas/' + pointer([name, ...tail]);
const object = (value) => value !== null && typeof value === 'object' && !Array.isArray(value);
const record = (value) => object(value) && [Object.prototype, null].includes(Object.getPrototypeOf(value));
const fail = (message) => { throw new Error('Contract normalization: ' + message); };
const named = (identity) => '__caos_inline_def__' + Buffer.from(JSON.stringify(identity), 'utf8').toString('hex');
const SOURCE_BASE = 'https://codegen.invalid/contracts/';
const stable = (value) => JSON.stringify(value, (_name, child) => object(child)
  ? Object.fromEntries(Object.keys(child).sort().map((name) => [name, child[name]])) : child);

function decodeFragment(ref) {
  if (typeof ref !== 'string' || !ref.startsWith('#')) fail('only local schema fragments are supported');
  let fragment;
  try { fragment = decodeURIComponent(ref.slice(1)); } catch { fail('malformed fragment encoding'); }
  if (fragment === '') return [];
  if (!fragment.startsWith('/')) fail('anchors are unsupported');
  return fragment.slice(1).split('/').map((token) => {
    if (/~(?![01])/u.test(token)) fail('malformed JSON Pointer escape');
    return token.replaceAll('~1', '/').replaceAll('~0', '~');
  });
}

function localFile(ref) {
  if (typeof ref !== 'string' || !ref || /[\\:#?]/u.test(ref) || posix.isAbsolute(ref)) {
    fail('external components require a local whole-document file');
  }
  const result = posix.normalize(ref);
  if (result === '..' || result.startsWith('../') || result === '.') fail('external document leaves contracts');
  return result;
}

export function normalizeContractDocument(document, loadExternal, options = {}) {
  if (!object(document) || !object(document.components) || !object(document.components.schemas)) {
    fail('components.schemas must be an object');
  }
  if ('$defs' in document) fail('document-level OpenAPI definitions are unsupported');
  if (document.jsonSchemaDialect && !DIALECTS.has(document.jsonSchemaDialect)) fail('unsupported document dialect');
  const original = document.components.schemas;
  if (!record(options) || Reflect.ownKeys(options).some((name) => name !== 'sourceResources')) fail('options must be a closed object');
  const sourceResources = new Map();
  if (Object.hasOwn(options, 'sourceResources')) {
    if (!Array.isArray(options.sourceResources) || !options.sourceResources.length) fail('sourceResources must be a nonempty array');
    const paths = new Set(), aliases = new Set();
    for (const descriptor of options.sourceResources) {
      if (!record(descriptor) || Reflect.ownKeys(descriptor).length !== 4
          || Reflect.ownKeys(descriptor).some((name) => !['aliases', 'component', 'schema', 'sourcePath'].includes(name))
          || typeof descriptor.component !== 'string' || !Object.hasOwn(original, descriptor.component)
          || sourceResources.has(descriptor.component)
          || !(typeof descriptor.schema === 'boolean' || record(descriptor.schema))) fail('sourceResources descriptor shape/component/schema is invalid');
      const { component, sourcePath, schema, aliases: declared } = descriptor;
      if (typeof sourcePath !== 'string' || !/^[A-Za-z0-9_.-]+(?:\/[A-Za-z0-9_.-]+)*\.schema\.json$/u.test(sourcePath)
          || sourcePath.split('/').some((part) => part === '.' || part === '..')
          || paths.has(sourcePath.toLowerCase())) fail('sourceResources sourcePath is invalid or aliased');
      if (!object(original[component]) || typeof original[component].$id !== 'string'
          || !Array.isArray(declared) || !declared.length || !declared.includes(original[component].$id)) fail('sourceResources aliases must include the declared transport identity');
      for (const alias of declared) {
        if (typeof alias !== 'string' || !alias || alias.trim() !== alias || aliases.has(alias)) fail('sourceResources aliases are invalid or shared');
        let uri;
        try { uri = new URL(alias); } catch { fail('sourceResources aliases must be absolute URI identities'); }
        if (uri.hash) fail('sourceResources aliases cannot contain a nonempty fragment');
        uri.hash = '';
        if (aliases.has(uri.href)) fail('sourceResources aliases are canonically shared');
        aliases.add(uri.href);
      }
      paths.add(sourcePath.toLowerCase());
      sourceResources.set(component, { component, sourcePath, schema, aliases: [...declared] });
    }
    const identified = Object.entries(original).filter(([, schema]) => object(schema) && typeof schema.$id === 'string');
    if (identified.length !== sourceResources.size || identified.some(([name]) => !sourceResources.has(name))) fail('sourceResources must match the complete identified component inventory');
  }
  const reserved = new Set(Object.keys(original));
  const contexts = new Map();
  const owners = new Map();
  const definitions = [];
  const globalNames = new Set();
  const resources = new Map(), anchors = new Map();
  const composite = { kind: 'inline', identity: 'document', nodes: new Map(), definitions: new Map() };
  contexts.set('document', composite);

  // Establish every component and external context before indexing references.
  for (const [name, schema] of Object.entries(original)) {
    if (sourceResources.has(name)) {
      const source = sourceResources.get(name);
      const context = { kind: 'external', identity: source.sourcePath, root: source.schema,
        sourceResource: source, nodes: new Map(), definitions: new Map(), owners: [name] };
      contexts.set('source:' + name, context);
      owners.set(name, { context, path: [] });
    } else if (object(schema) && typeof schema.$ref === 'string' && !schema.$ref.startsWith('#')) {
      if (Object.keys(schema).some((name) => name !== '$ref')) fail('external component siblings are unsupported');
      const file = localFile(schema.$ref);
      let context = contexts.get('external:' + file);
      if (!context) {
        if (typeof loadExternal !== 'function') fail('external document loader is required');
        context = { kind: 'external', identity: file, root: loadExternal(file),
          nodes: new Map(), definitions: new Map(), owners: [] };
        contexts.set('external:' + file, context);
      }
      context.owners.push(name);
      owners.set(name, { context, path: [] });
    } else owners.set(name, { context: composite, path: ['components', 'schemas', name], root: schema });
  }
  for (const context of contexts.values()) {
    if (context.kind === 'external') context.owner = [...context.owners].sort()[0];
  }

  function definitionName(context, path) {
    if (context.kind === 'external' && path.length === 2 && path[0] === '$defs') {
      globalNames.add(path[1]);
      return path[1];
    }
    if (context.kind === 'inline') return named(['inline', path[2], ...path.slice(3)]);
    if (path[0] === '$defs') return named(['legacy-definition', path[1], ...path.slice(2)]);
    return named(['external-body', context.identity, ...path]);
  }

  function identity(value, base) {
    if (typeof value !== 'string') fail('invalid source resource identity');
    let uri;
    try { uri = new URL(value, base); } catch { fail('invalid source resource identity'); }
    if (uri.hash) fail('source resource identity contains a nonempty fragment');
    uri.hash = '';
    return uri.href;
  }

  function registerResource(uri, record) {
    const prior = resources.get(uri);
    if (prior && stable(prior.node) !== stable(record.node)) fail('conflicting resource alias');
    if (!prior) resources.set(uri, record);
  }

  function walk(context, node, path, inheritedBase) {
    if (typeof node !== 'boolean' && !object(node)) fail('a schema position must contain an object or boolean');
    const existing = context.nodes.get(key(path));
    if (existing) return;
    let base = inheritedBase;
    if (context.sourceResource) {
      const file = new URL(context.identity, SOURCE_BASE).href;
      base ??= file;
      if (object(node) && node.$schema !== undefined
          && !['https://json-schema.org/draft/2020-12/schema', 'https://json-schema.org/draft/2020-12/schema#'].includes(node.$schema)) fail('unsupported source schema dialect');
      if (object(node) && Object.hasOwn(node, '$id')) base = identity(node.$id, base);
      const record = { context, node, path, base };
      if (!path.length || (object(node) && Object.hasOwn(node, '$id'))) registerResource(base, record);
      if (!path.length) {
        registerResource(file, record);
        for (const alias of context.sourceResource.aliases) registerResource(identity(alias), record);
      }
      if (object(node)) for (const directive of ['$anchor', '$dynamicAnchor']) if (Object.hasOwn(node, directive)) {
        const anchor = node[directive];
        if (typeof anchor !== 'string' || !/^[A-Za-z_][-A-Za-z0-9._]*$/u.test(anchor)) fail('invalid source anchor');
        const uri = base + '#' + anchor, prior = anchors.get(uri);
        if (prior && stable(prior.node) !== stable(node)) fail('conflicting anchor alias');
        if (!prior) anchors.set(uri, record);
      }
    }
    context.nodes.set(key(path), { node, path, base });
    if (typeof node === 'boolean') return;
    for (const [name, value] of Object.entries(node)) {
      if (context.sourceResource && name === '$dynamicRef') fail('Unsupported type projection: $dynamicRef');
      if (name.startsWith('$') && !DOLLARS.has(name)
          && !(context.sourceResource && ['$anchor', '$dynamicAnchor'].includes(name))) fail('unsupported schema directive ' + name);
      if (UNSUPPORTED.has(name)) fail('unsupported schema keyword ' + name);
      if (name === '$id' && !context.sourceResource && !(context.kind === 'external' && path.length === 0)) fail('nested or inline resource IDs are unsupported');
      if (name === '$schema' && !context.sourceResource && !(context.kind === 'external' && path.length === 0) && !DIALECTS.has(value)) {
        fail('unsupported schema dialect');
      }
      if (name === '$ref' && typeof value !== 'string') fail('$ref must be a string');
      if (MAPS.has(name)) {
        if (!object(value)) fail(name + ' must be a schema map');
        for (const [childName, child] of Object.entries(value)) {
          const childPath = [...path, name, childName];
          if (name === '$defs') {
            const target = definitionName(context, childPath);
            context.definitions.set(key(childPath), target);
            definitions.push({ context, path: childPath, target });
          }
          walk(context, child, childPath, base);
        }
      } else if (SINGLES.has(name)) walk(context, value, [...path, name], base);
      else if (ARRAYS.has(name)) {
        if (!Array.isArray(value)) fail(name + ' must be a schema array');
        value.forEach((child, index) => walk(context, child, [...path, name, String(index)], base));
      }
    }
  }
  const indexed = new Set();
  for (const owner of owners.values()) {
    if (owner.context.kind === 'external') {
      if (!indexed.has(owner.context)) walk(owner.context, owner.context.root, []);
      indexed.add(owner.context);
    } else walk(composite, owner.root, owner.path);
  }
  for (const definition of definitions) {
    if (reserved.has(definition.target)) fail('definition collides with a component: ' + definition.target);
  }
  // Global direct-definition names are reserved before any generated names are admitted.
  for (const definition of definitions) {
    const direct = definition.context.kind === 'external' && definition.path.length === 2 && definition.path[0] === '$defs';
    if (!direct && globalNames.has(definition.target)) fail('generated definition collides with a legacy name');
  }

  function resolve(ref, context, origin = []) {
    if (context.sourceResource) {
      if (typeof ref !== 'string') fail('$ref must be a string');
      let uri;
      try { uri = new URL(ref, context.nodes.get(key(origin)).base); } catch { fail('invalid source reference'); }
      const fragment = uri.hash;
      uri.hash = '';
      let decoded;
      try { decoded = decodeURIComponent(fragment.slice(1)); } catch { fail('malformed fragment encoding'); }
      if (decoded && !decoded.startsWith('/')) {
        const target = anchors.get(uri.href + '#' + decoded);
        if (!target) fail('unregistered named reference');
        if (target.node.$dynamicAnchor === decoded) fail('unsupported dynamic anchor reference');
        return { context: target.context, path: target.path };
      }
      const resource = resources.get(uri.href);
      if (!resource) fail('unregistered resource reference');
      const path = [...resource.path, ...decodeFragment(fragment || '#')];
      if (!resource.context.nodes.has(key(path))) fail('reference does not select a registered schema node');
      return { context: resource.context, path };
    }
    let path = decodeFragment(ref);
    let target = context;
    if (context === composite) {
      if (path.length < 3 || path[0] !== 'components' || path[1] !== 'schemas' || !owners.has(path[2])) {
        fail('dangling or non-schema document reference');
      }
      const owner = owners.get(path[2]);
      if (owner.context.kind === 'external') { target = owner.context; path = path.slice(3); }
    }
    if (!target.nodes.has(key(path))) fail('dangling or non-schema reference');
    return { context: target, path };
  }

  function redirected(ref, context, path) {
    const target = resolve(ref, context, path);
    for (let length = target.path.length; length >= 0; length--) {
      const name = target.context.definitions.get(key(target.path.slice(0, length)));
      if (name !== undefined) return reference(name, target.path.slice(length));
    }
    if (target.context.kind === 'external') return reference(target.context.owner, target.path);
    return reference(target.path[2], target.path.slice(3));
  }

  // Refuse only the known unproductive alias case; structural recursion stays named.
  const colors = new Map();
  function aliases(context, path) {
    if (!colors.has(context)) colors.set(context, new Map());
    const scoped = colors.get(context);
    const id = key(path);
    if (scoped.get(id) === 1) fail('unproductive reference-only alias cycle');
    if (scoped.get(id) === 2) return;
    scoped.set(id, 1);
    const node = context.nodes.get(key(path)).node;
    if (object(node) && typeof node.$ref === 'string' && Object.keys(node).every((name) => ANNOTATIONS.has(name)
        || name.startsWith('x-') || (context.sourceResource && ['$anchor', '$dynamicAnchor'].includes(name)))) {
      const target = resolve(node.$ref, context, path);
      aliases(target.context, target.path);
    }
    scoped.set(id, 2);
  }
  for (const context of contexts.values()) for (const { path } of context.nodes.values()) aliases(context, path);

  function transform(context, node, path) {
    if (typeof node === 'boolean') return node;
    const entries = [];
    for (const [name, value] of Object.entries(node)) {
      if (name === '$defs' || (context.kind === 'external' && path.length === 0 && ['$schema', '$id'].includes(name))) continue;
      if (context.sourceResource && ['$schema', '$id', '$anchor', '$dynamicAnchor'].includes(name)) continue;
      if (name === '$ref') entries.push([name, redirected(value, context, path)]);
      else if (MAPS.has(name)) entries.push([name, Object.fromEntries(Object.entries(value).map(([childName, child]) =>
        [childName, transform(context, child, [...path, name, childName])]))]);
      else if (SINGLES.has(name)) entries.push([name, transform(context, value, [...path, name])]);
      else if (ARRAYS.has(name)) entries.push([name, value.map((child, index) => transform(context, child, [...path, name, String(index)]))]);
      else entries.push([name, structuredClone(value)]);
    }
    return Object.fromEntries(entries);
  }
  const schemas = new Map();
  for (const [name, owner] of owners) {
    const root = owner.context.kind === 'external' ? owner.context.root : owner.root;
    schemas.set(name, transform(owner.context, root, owner.path));
  }
  for (const definition of definitions) {
    const normalized = transform(definition.context, definition.context.nodes.get(key(definition.path)).node, definition.path);
    if (schemas.has(definition.target) && JSON.stringify(schemas.get(definition.target)) !== JSON.stringify(normalized)) {
      fail('incompatible shared definition: ' + definition.target);
    }
    schemas.set(definition.target, normalized);
  }
  const result = structuredClone(document);
  result.components.schemas = Object.fromEntries(schemas);
  return result;
}
