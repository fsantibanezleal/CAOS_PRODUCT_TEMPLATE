// Catalog row api: the types generated from docs/contracts/api.openapi.json carry exactly the document types the
// rest of the app names (contract.types.ts), and the 503 example conforms to the descriptor. The type assertions are
// checked by `tsc --noEmit` (npm run build); the run-time assertion by vitest.
import { readFileSync } from 'node:fs';
import { describe, expect, it, expectTypeOf } from 'vitest';
import type { components, paths } from './contract.gen';
import { conform, UNAVAILABLE, type CaseIndex, type CaseManifest, type NotFoundBody, type Readiness, type Trace, type UnavailableBody } from './contract.types';

type Body<R, S extends number> = R extends { responses: Record<S, { content: { 'application/json': infer B } }> } ? B : never;
type Get<P extends keyof paths> = paths[P]['get'];
type Responses<P extends keyof paths> = Get<P> extends { responses: infer R } ? R : never;
type Json<R, S extends number> = R extends Record<S, { content: { 'application/json': infer B } }> ? B : never;

describe('api: the generated response bodies are the document types', () => {
  it('200 bodies', () => {
    expectTypeOf<Json<Responses<'/api/cases'>, 200>>().toEqualTypeOf<CaseIndex>();
    expectTypeOf<Json<Responses<'/api/cases/{case_id}/manifest'>, 200>>().toEqualTypeOf<CaseManifest>();
    expectTypeOf<Json<Responses<'/api/artifacts/{rel_path}'>, 200>>().toEqualTypeOf<Trace>();
    expectTypeOf<Json<Responses<'/api/readiness'>, 200>>().toEqualTypeOf<Readiness>();
    expectTypeOf<Body<Get<'/api/cases'>, 200>>().toEqualTypeOf<CaseIndex>();
  });
  it('adversarial: every 503 is UnavailableBody and every 404 is NotFoundBody', () => {
    type R503 = { content: { 'application/json': UnavailableBody } };
    type R404 = { content: { 'application/json': NotFoundBody } };
    expectTypeOf<Responses<'/api/cases'>[503 & keyof Responses<'/api/cases'>]>().toMatchTypeOf<R503>();
    expectTypeOf<Responses<'/api/cases/{case_id}/manifest'>[503 & keyof Responses<'/api/cases/{case_id}/manifest'>]>().toMatchTypeOf<R503>();
    expectTypeOf<Responses<'/api/readiness'>[503 & keyof Responses<'/api/readiness'>]>().toMatchTypeOf<R503>();
    expectTypeOf<Responses<'/api/cases/{case_id}/manifest'>[404 & keyof Responses<'/api/cases/{case_id}/manifest'>]>().toMatchTypeOf<R404>();
    expectTypeOf<Responses<'/api/artifacts/{rel_path}'>[404 & keyof Responses<'/api/artifacts/{rel_path}'>]>().toMatchTypeOf<R404>();
  });
  it('the committed 503 example conforms to UNAVAILABLE', () => {
    const url = new URL('../../../docs/contracts/examples/api-unavailable.json', import.meta.url);
    const example = JSON.parse(readFileSync(url, 'utf8')) as unknown;
    expect(conform(example, { object: UNAVAILABLE })).toEqual([]);
  });
});


type StatusJson<P extends keyof paths, S extends PropertyKey> = S extends keyof Responses<P>
  ? Responses<P>[S] extends { content: { 'application/json': infer B } } ? B : never : never;
type EveryPathBody<S extends PropertyKey> = { [P in keyof paths]: StatusJson<P, S> };
type DataPath = Extract<keyof paths, '/api/cases' | '/api/cases/{case_id}/manifest' | '/api/artifacts/{rel_path}' | '/api/readiness'>;
type EveryDataBody<S extends PropertyKey> = { [P in DataPath]: StatusJson<P, S> };

it('adversarial: complete status bodies remain generated types', () => {
  type GeneratedError = components['schemas']['ErrorBody'];
  type GeneratedHealth = components['schemas']['Health'];
  expectTypeOf<StatusJson<'/health', 200>>().toEqualTypeOf<GeneratedHealth>();
  expectTypeOf<StatusJson<'/healthz', 200>>().toEqualTypeOf<GeneratedHealth>();
  expectTypeOf<StatusJson<'/api/cases', 200>>().toEqualTypeOf<CaseIndex>();
  expectTypeOf<StatusJson<'/api/cases/{case_id}/manifest', 200>>().toEqualTypeOf<CaseManifest>();
  expectTypeOf<StatusJson<'/api/artifacts/{rel_path}', 200>>().toEqualTypeOf<Trace>();
  expectTypeOf<StatusJson<'/api/readiness', 200>>().toEqualTypeOf<Readiness>();
  expectTypeOf<EveryPathBody<405>>().toEqualTypeOf<Record<keyof paths, GeneratedError>>();
  expectTypeOf<EveryPathBody<422>>().toEqualTypeOf<Record<keyof paths, GeneratedError>>();
  expectTypeOf<EveryPathBody<'default'>>().toEqualTypeOf<Record<keyof paths, GeneratedError>>();
  expectTypeOf<EveryDataBody<404>>().toEqualTypeOf<Record<DataPath, NotFoundBody>>();
  expectTypeOf<EveryDataBody<503>>().toEqualTypeOf<Record<DataPath, UnavailableBody>>();

  const index: CaseIndex = { schema: 'example.index/v2', engine_version: 'authored-types-only', n_cases: 1,
    default_case: 'AUTHORED', cases: [{ case_id: 'AUTHORED', title: { en: 'Authored', es: 'Caso creado' },
      category: { en: 'Structural fixture', es: 'Ejemplo estructural' }, manifest_path: 'manifests/AUTHORED.json' }] };
  const health: GeneratedHealth = { status: 'ok' };
  const error: GeneratedError = { detail: 'Method Not Allowed' };
  const missing: NotFoundBody = { detail: 'unknown case' };
  const unavailable: UnavailableBody = { detail: { state: 'missing', reason: {
    en: 'The requested document is absent from this build.', es: 'El documento solicitado no existe en esta versión.' } } };
  expect(index.n_cases).toBe(index.cases.length);
  expect(health.status).toBe('ok');
  expect(error.detail).toBe('Method Not Allowed');
  expect(missing.detail).toBe('unknown case');
  expect(unavailable.detail.reason.en).toBeTruthy();
  expect(unavailable.detail.reason.es).toBeTruthy();

  // @ts-expect-error generated CaseIndex requires a numeric count
  const wrongCount: CaseIndex = { ...index, n_cases: 'one' };
  // @ts-expect-error generated Health has the literal ok state
  const wrongHealth: GeneratedHealth = { status: 'ready' };
  // @ts-expect-error current ErrorBody requires scalar detail, not a bilingual object
  const wrongError: GeneratedError = { detail: { en: 'Missing', es: 'Ausente' } };
  // @ts-expect-error generated ErrorBody requires detail
  const absentDetail: GeneratedError = {};
  // @ts-expect-error current ErrorBody is closed and has no reason field
  const extraError: GeneratedError = { detail: 'request failed', reason: 'unregistered' };
  // @ts-expect-error generated NotFoundBody requires string detail
  const wrongNotFound: NotFoundBody = { detail: 404 };
  // @ts-expect-error generated UnavailableBody requires both reason languages
  const missingSpanish: UnavailableBody = { detail: { state: 'missing', reason: { en: 'Missing' } } };
  // @ts-expect-error generated UnavailableBody reason values are strings
  const wrongReason: UnavailableBody = { detail: { state: 'missing', reason: { en: 1, es: 'Ausente' } } };
  // @ts-expect-error the missing-state literal is part of the generated 503 contract
  const promotedState: UnavailableBody = { detail: { state: 'available', reason: { en: 'Ready', es: 'Listo' } } };
  expect([wrongCount, wrongHealth, wrongError, absentDetail, extraError, wrongNotFound,
    missingSpanish, wrongReason, promotedState]).toHaveLength(9);
});
