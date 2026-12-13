import { SceneCallouts, type SceneCalloutDef, useShellLang } from '@fasl-work/caos-app-shell';
import { useLayoutEffect, useRef, useState, type ReactNode } from 'react';

export type SubjectCallout = Omit<SceneCalloutDef, 'anchor'> & { subject: string };

/** Reserve the shell's measured band and project actual visible subjects into its stage. */
export function StoryStage({ items, children, onBand }: {
  items: SubjectCallout[]; children: ReactNode; onBand?: (band: number) => void;
}) {
  const lang = useShellLang();
  const host = useRef<HTMLDivElement>(null);
  const drawing = useRef<HTMLDivElement>(null);
  const bandValue = useRef(0);
  const [band, setBand] = useState(0);
  const [placed, setPlaced] = useState<SceneCalloutDef[] | null>(null);
  const [settled, setSettled] = useState(false);
  const itemSignature = JSON.stringify(items);
  useLayoutEffect(() => {
    const stage = host.current, scene = drawing.current;
    if (!stage || !scene) return;
    let queued = false, stopped = false;
    let unavailableTimer: number | undefined;
    const observed = new Set<Element>();
    const animatedStage = stage.closest('.caos-story-stage');
    const transitioning = () => animatedStage && [...animatedStage.getAnimations({ subtree: true })].some(animation => animation.playState === 'running');
    const visible = (node: Element, box: DOMRect) => {
      if (!(box.width > 0 && box.height > 0)) return false;
      for (let ancestor: Element | null = node; ancestor; ancestor = ancestor.parentElement) {
        const css = getComputedStyle(ancestor), bounds = ancestor.getBoundingClientRect();
        if (css.display === 'none' || css.visibility === 'hidden' || Number(css.opacity) === 0) return false;
        if (/(hidden|clip|auto|scroll)/.test(css.overflowX) && (box.left < bounds.left - 1 || box.right > bounds.right + 1)) return false;
        if (/(hidden|clip|auto|scroll)/.test(css.overflowY) && (box.top < bounds.top - 1 || box.bottom > bounds.bottom + 1)) return false;
        if (ancestor === stage) break;
      }
      return true;
    };
    const schedule = () => {
      if (stopped || queued || transitioning()) return;
      queued = true;
      queueMicrotask(measure);
    };
    const onStageMotionEnd = () => schedule();
    const resize = new ResizeObserver(schedule);
    const mutations = new MutationObserver(schedule);
    mutations.observe(scene, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-bar', 'data-story-subject', 'x', 'y', 'width', 'height', 'class', 'style'] });
    const measure = () => {
      queued = false;
      if (stopped) return;
      const stageBox = stage.getBoundingClientRect();
      const subjects = new Set<Element>();
      const next: SceneCalloutDef[] = [];
      if (stageBox.width > 0 && stageBox.height > 0 && items.length === 3 && new Set(items.map(item => item.id)).size === 3) {
        for (const { subject, ...item } of items) {
          const matches = scene.querySelectorAll(subject);
          if (matches.length !== 1) break;
          const node = matches[0]!, box = node.getBoundingClientRect();
          subjects.add(node);
          if (!visible(node, box)) break;
          const x = (box.left + box.width / 2 - stageBox.left) / stageBox.width;
          const y = (box.top + box.height / 2 - stageBox.top) / stageBox.height;
          if (!(x >= 0 && x <= 1 && y >= 0 && y <= 1)) break;
          next.push({ ...item, anchor: { x, y } });
        }
      }
      for (const node of observed) if (!subjects.has(node)) { resize.unobserve(node); observed.delete(node); }
      for (const node of subjects) if (!observed.has(node)) { resize.observe(node); observed.add(node); }
      const complete = next.length === items.length && items.length === 3 ? next : null;
      if (!complete && transitioning()) return;
      // A declared story step always has three live subjects. Filling charts may mount their SVG
      // rows after the stage's first layout, so wait rather than briefly reporting it unavailable.
      if (!complete) {
        setSettled(false);
        setPlaced(null);
        if (unavailableTimer === undefined) unavailableTimer = window.setTimeout(() => {
          unavailableTimer = undefined;
          if (!stopped) setSettled(true);
        }, 3000);
        return;
      }
      if (unavailableTimer !== undefined) window.clearTimeout(unavailableTimer);
      unavailableTimer = undefined;
      setSettled(true);
      setPlaced(previous => JSON.stringify(previous) === JSON.stringify(complete) ? previous : complete);
    };
    resize.observe(stage); resize.observe(scene);
    document.fonts.addEventListener('loadingdone', schedule);
    void document.fonts.ready.then(schedule);
    stage.addEventListener('transitionend', schedule);
    animatedStage?.addEventListener('transitionend', onStageMotionEnd);
    animatedStage?.addEventListener('transitioncancel', onStageMotionEnd);
    animatedStage?.addEventListener('animationend', onStageMotionEnd);
    animatedStage?.addEventListener('animationcancel', onStageMotionEnd);
    measure();
    return () => {
      stopped = true; resize.disconnect(); mutations.disconnect();
      if (unavailableTimer !== undefined) window.clearTimeout(unavailableTimer);
      document.fonts.removeEventListener('loadingdone', schedule);
      stage.removeEventListener('transitionend', schedule);
      animatedStage?.removeEventListener('transitionend', onStageMotionEnd);
      animatedStage?.removeEventListener('transitioncancel', onStageMotionEnd);
      animatedStage?.removeEventListener('animationend', onStageMotionEnd);
      animatedStage?.removeEventListener('animationcancel', onStageMotionEnd);
    };
  }, [itemSignature, lang]);
  return <div ref={host} className="template-story-stage" data-story-annotations={settled ? placed ? 'ready' : 'unavailable' : 'loading'} data-state={settled ? undefined : 'loading'}>
    <SceneCallouts items={placed ?? []} placement="header" className="template-story-callouts"
      onLayout={({ bandHeight }) => {
        if (bandHeight > 0 && Math.abs(bandValue.current - bandHeight) >= 0.5) {
          bandValue.current = bandHeight;
          setBand(bandHeight);
          onBand?.(bandHeight);
        }
      }}/>
    {!placed && <p className="template-story-annotation-state" role="status">{!settled ? (lang === 'es' ? 'Preparando las anotaciones de esta vista.' : 'Preparing annotations for this view.') : (lang === 'es' ? 'Las anotaciones no están disponibles para esta vista.' : 'Annotations are unavailable for this view.')}</p>}
    <div ref={drawing} className="template-story-drawing" style={band > 0 ? { paddingTop: band } : undefined}>{children}</div>
  </div>;
}
