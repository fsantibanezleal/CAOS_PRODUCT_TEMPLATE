import { formatNumber } from '@fasl-work/caos-app-shell';

type Lang = 'en' | 'es';
type Compartment = 'S' | 'I' | 'R';

/** Native viewport coordinates keep scientific text at its declared CSS size. */
export function MobileSystem({ width, height, lang, S, I, R, N, beta, gamma, infections, recoveries,
  index, lastIndex, lastDay, selected, onSelect }: {
  width: number; height: number; lang: Lang; S: number; I: number; R: number; N: number;
  beta: number; gamma: number; infections: number; recoveries: number;
  index: number; lastIndex: number; lastDay: number; selected: string | null;
  onSelect: (id: Compartment) => void;
}) {
  const t = (en: string, es: string) => lang === 'es' ? es : en;
  const f = (value: number, decimals = 1) => formatNumber(value, lang, { decimals });
  const nodeHeight = Math.max(48, Math.min(90, (height - 80 - 52) / 3));
  const gap = Math.max(26, (height - 80 - 3 * nodeHeight) / 2);
  const states = [
    { id: 'S', name: t('Susceptible', 'Susceptibles'), value: S, tone: 'var(--color-accent)' },
    { id: 'I', name: t('Infectious', 'Contagiados'), value: I, tone: 'var(--color-bad)' },
    { id: 'R', name: t('Recovered', 'Recuperados'), value: R, tone: 'var(--color-good)' },
  ] as const;
  return <svg viewBox={`0 0 ${width} ${height}`} width={width} height={height} role="group"
    aria-label={t('Vertical SIR process map and live flows', 'Mapa vertical del proceso SIR y flujos en vivo')}
    data-system-diagram="" data-layout="mobile">
    <defs><marker id="sir-mobile-arrow" markerUnits="userSpaceOnUse" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto"><path d="M0 0L9 4.5L0 9Z" fill="var(--color-fg-subtle)"/></marker></defs>
    {states.map((state, row) => {
      const y = 6 + row * (nodeHeight + gap), chosen = (selected ?? 'I') === state.id;
      return <g key={state.id}>
        <g role="button" tabIndex={0} aria-label={`${state.name} ${f(state.value, 0)}`} aria-pressed={chosen}
          data-linked-id={state.id} data-linked-view="scene" data-linked-selected={chosen ? 'true' : 'false'}
          onClick={() => onSelect(state.id)} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); onSelect(state.id); } }} style={{ cursor: 'pointer' }}>
          <rect x="8" y={y} width={width - 16} height={nodeHeight} rx="10" fill={chosen ? 'var(--color-accent-soft)' : 'var(--color-surface)'} stroke={chosen ? state.tone : 'var(--color-border)'} strokeWidth={chosen ? 2.5 : 1.5}/>
          <rect x="8" y={y} width="6" height={nodeHeight} rx="3" fill={state.tone}/>
          <text x="22" y={y + 20} fill="var(--color-fg)" fontSize="14" fontWeight="650">{state.id} · {state.name}</text>
          <text x="22" y={y + 41} fill="var(--color-fg-subtle)" fontSize="14">{f(state.value / N * 100, 2)}% {t('of N', 'de N')}</text>
          <text x={width - 22} y={y + nodeHeight / 2 + 7} textAnchor="end" fill="var(--color-fg)" fontSize="18" fontFamily="var(--font-mono)">{f(state.value, 0)}</text>
        </g>
        {row < 2 && <g>
          <line x1={width - 24} y1={y + nodeHeight + 2} x2={width - 24} y2={y + nodeHeight + gap - 2} stroke="var(--color-fg-subtle)" strokeWidth="2" markerEnd="url(#sir-mobile-arrow)"/>
          <text x="16" y={y + nodeHeight + gap / 2 + 5} fill={row === 0 ? 'var(--color-accent)' : 'var(--color-good)'} fontSize="14">
            {row === 0 ? `S → I · βSI/N = ${f(infections)}/d` : `I → R · γI = ${f(recoveries)}/d`}
          </text>
        </g>}
      </g>;
    })}
    <text x="16" y={height - 53} fill="var(--color-fg-subtle)" fontSize="14" data-story-subject="population">N = {f(N, 0)}</text>
    <text x={width - 16} y={height - 53} textAnchor="end" fill="var(--color-fg-subtle)" fontSize="14" data-story-subject="r0">R₀ = {f(beta / gamma, 2)}</text>
    <line x1="16" x2={width - 16} y1={height - 27} y2={height - 27} stroke="var(--color-border)" strokeWidth="2"/>
    <circle cx={16 + index / Math.max(1, lastIndex) * (width - 32)} cy={height - 27} r="5" fill="var(--color-accent)" data-story-subject="day" data-linked-cursor-marker="" data-linked-cursor-position={index}/>
    <text x="16" y={height - 6} fill="var(--color-fg-subtle)" fontSize="14">0 d</text>
    <text x={width - 16} y={height - 6} textAnchor="end" fill="var(--color-fg-subtle)" fontSize="14">{f(lastDay, 0)} d</text>
  </svg>;
}

export function MobileEuler({ width, height, lang, index, lastIndex, time, nextTime, dt, rows,
  infections, recoveries, residual }: {
  width: number; height: number; lang: Lang; index: number; lastIndex: number; time: number;
  nextTime: number; dt: number; infections: number; recoveries: number; residual: number;
  rows: { key: string; label: string; value: number; after: number; tone: string }[];
}) {
  const f = (value: number, decimals = 1) => formatNumber(value, lang, { decimals });
  const people = lang === 'es' ? 'personas' : 'people';
  const rowHeight = Math.max(46, Math.min(70, (height - 156) / 3));
  const afterRows = 46 + 3 * rowHeight + 20;
  const equations = ['Sₖ₊₁ = Sₖ − βSₖIₖΔt/N', 'Iₖ₊₁ = Iₖ + (βSₖIₖ/N − γIₖ)Δt', 'Rₖ₊₁ = Rₖ + γIₖΔt'];
  return <svg viewBox={`0 0 ${width} ${height}`} width={width} height={height} role="group"
    aria-label={lang === 'es' ? 'Actualización vertical de Euler explícito para el paso seleccionado' : 'Vertical forward-Euler update for the selected model step'} data-euler-step="" data-layout="mobile">
    <text x={width / 2} y="17" textAnchor="middle" fill="var(--color-fg)" fontSize="14" fontWeight="700">t = {f(time, 2)} d → {f(nextTime, 2)} d</text>
    <text x={width / 2} y="36" textAnchor="middle" fill="var(--color-fg-subtle)" fontSize="14">Δt = {f(dt, 2)} d</text>
    {rows.map((row, position) => {
      const y = 46 + position * (rowHeight + 10);
      return <g key={row.key}>
        <rect x="8" y={y} width={width - 16} height={rowHeight} rx="8" fill="var(--color-surface)" stroke={row.tone} strokeWidth="1.5"/>
        <text x="18" y={y + 18} fill="var(--color-fg)" fontSize="14" fontWeight="650">{row.key} · {row.label}</text>
        <text x={width - 18} y={y + 18} textAnchor="end" fill="var(--color-fg)" fontSize="14" fontFamily="var(--font-mono)">{f(row.value)} → {f(row.after)}</text>
        <text x="18" y={y + rowHeight - 8} fill="var(--color-fg-subtle)" fontSize="14" fontFamily="var(--font-mono)">{equations[position]}</text>
      </g>;
    })}
    <text x="16" y={afterRows + 20} fill="var(--color-accent)" fontSize="14" data-story-subject="infections">S → I · βSIΔt/N = {f(infections)} {people}</text>
    <text x="16" y={afterRows + 40} fill="var(--color-good)" fontSize="14">I → R · γIΔt = {f(recoveries)} {people}</text>
    <text x="16" y={afterRows + 64} fill="var(--color-fg-subtle)" fontSize="14" data-story-subject="balance">ΔN = {f(residual, 6)} {people}</text>
    <line x1="16" x2={width - 16} y1={height - 10} y2={height - 10} stroke="var(--color-border)" strokeWidth="2"/>
    <circle cx={16 + index / Math.max(1, lastIndex) * (width - 32)} cy={height - 10} r="5" fill="var(--color-accent)" data-story-subject="step" data-linked-cursor-marker="" data-linked-cursor-position={index}/>
  </svg>;
}
