import type { BiText } from '@fasl-work/caos-app-shell';
import type { Selection } from './model';

type Narrative = { kind: 'unseeded' | 'declining' | 'growing' | 'turning'; summary: BiText; description: BiText };

/** Explain what the finite live trajectory actually shows, separately from its analytic nullcline. */
export function phaseNarrative(sel: Selection): Narrative {
  const peak = sel.run.I.reduce((best, value, index) => value > sel.run.I[best]! ? index : best, 0);
  if (!(sel.run.peakI > 0)) return { kind: 'unseeded',
    summary: { en: 'No infected people are present; there is no outbreak turning point.', es: 'No hay personas contagiadas; no existe un punto de giro del brote.' },
    description: { en: 'I remains zero throughout this run. The growth threshold is a model condition, not an observed crossing or an outbreak peak.', es: 'I permanece en cero durante toda la corrida. El umbral de crecimiento es una condición del modelo, no un cruce observado ni un pico del brote.' } };
  if (peak === 0) return { kind: 'declining',
    summary: { en: 'The maximum is the initial sample; no interior turning point is observed.', es: 'El máximo es la muestra inicial; no se observa un punto de giro interior.' },
    description: sel.gamma / sel.beta > 1
      ? { en: 'The threshold exceeds the admissible 0–100% susceptible fraction. Infections do not initially grow; the maximum is the first sample, with no interior crossing.', es: 'El umbral supera la fracción susceptible admisible de 0–100%. Los contagios no crecen al inicio; el máximo es la primera muestra, sin cruce interior.' }
      : { en: 'The initial susceptible fraction is already at or below the growth threshold. The maximum is the first sample; no interior turning point is observed.', es: 'La fracción susceptible inicial ya está en el umbral de crecimiento o por debajo. El máximo es la primera muestra; no se observa un punto de giro interior.' } };
  if (peak === sel.run.I.length - 1) return { kind: 'growing',
    summary: { en: 'The largest infection count is at the displayed horizon; no interior turning point is observed.', es: 'El mayor número de contagios está al final del horizonte mostrado; no se observa un punto de giro interior.' },
    description: { en: 'The displayed horizon ends at its largest infection count. The analytic threshold does not establish that this run has already crossed it.', es: 'El horizonte mostrado termina en su mayor número de contagios. El umbral analítico no demuestra que esta corrida ya lo haya cruzado.' } };
  return { kind: 'turning',
    summary: { en: 'The displayed trajectory has an interior maximum near the growth nullcline.', es: 'La trayectoria mostrada tiene un máximo interior cerca de la nulclina de crecimiento.' },
    description: { en: 'Growth changes sign near S/N = γ/β. The interior maximum is sampled on a quarter-day Euler grid, so its time is a discrete approximation to the continuous turning point.', es: 'El crecimiento cambia de signo cerca de S/N = γ/β. El máximo interior se muestrea en una malla Euler de un cuarto de día; su instante aproxima de forma discreta el punto de giro continuo.' } };
}
