/** Page motion that is not tied to one component: scrolling, and how things enter. */

export const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Scroll the page to a height: smoothly, or at once for people who asked for less motion. */
export const scrollPage = (top: number) => window.scrollTo({ top, behavior: calm() ? "auto" : "smooth" });

/** The chapter passing under a height of the window (the top bar unless told otherwise), and whether that is its title or its text. */
export function underBar(y = 50): { tone: string; calm: boolean } | null {
  let at: { tone: string; calm: boolean } | null = null;
  for (const el of document.querySelectorAll<HTMLElement>("[data-scene],[data-calm]")) {
    if (el.getBoundingClientRect().top > y) break;
    if (el.dataset.scene) at = { tone: el.dataset.scene, calm: false };
    else if (at) at.calm = true;
  }
  return at;
}

/** What slides in from the left the first time it is seen, a column at a time. */
const ENTER = ".w-head2 > *, .ob-form .onboard-head > div > *, .ob-steps li, .ob-tf dl > div, .d-kpi, .ins-card, .oc, .prog-card, .prog > h3, .checks li, .w-src, .sc-part, .tf-card, .mine-row";

/** Marks those elements as they are added to the page and lets each in once it is on screen. The
 *  mark is removed afterwards, so an element's own transitions are its own again. */
export function watchEntrances(root: HTMLElement): () => void {
  if (calm()) return () => {};
  const seen = new IntersectionObserver(
    (entries) => {
      const col = new Map<number, number>(); // how many have entered so far on each line
      for (const e of entries) {
        if (!e.isIntersecting) continue;
        const el = e.target as HTMLElement;
        const line = Math.round(e.boundingClientRect.top / 8);
        const i = col.get(line) ?? 0;
        col.set(line, i + 1);
        seen.unobserve(el);
        el.style.setProperty("--i", String(Math.min(i, 5)));
        el.dataset.rv = "in";
        setTimeout(() => { delete el.dataset.rv; el.style.removeProperty("--i"); }, 1100 + Math.min(i, 5) * 100);
      }
    },
    { rootMargin: "0px 0px -6% 0px" },
  );
  const take = (n: Element) => {
    if (n.closest(".sheet-backdrop")) return;
    const add = (el: Element) => { (el as HTMLElement).dataset.rv = "wait"; seen.observe(el); };
    if (n.matches(ENTER)) add(n);
    n.querySelectorAll(ENTER).forEach(add);
  };
  take(root);
  const added = new MutationObserver((list) => { for (const m of list) m.addedNodes.forEach((n) => n instanceof Element && take(n)); });
  added.observe(root, { childList: true, subtree: true });
  return () => {
    added.disconnect();
    seen.disconnect();
    root.querySelectorAll<HTMLElement>("[data-rv]").forEach((el) => delete el.dataset.rv);
  };
}
