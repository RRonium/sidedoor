import { useEffect, useLayoutEffect, useRef } from "react";
import { createScene, type Scene } from "../scene/engine";
import { underBar } from "../lib/motion";
import { PLACES, type Tone } from "../scene/worlds";

/** The scene behind the whole page (see src/scene). Decoration only: without WebGL 2 the page keeps
 *  the chapter's plain colour. `covered` means something
 *  lies over the page: the picture holds still beneath it. */
export function Backdrop({ tone, theme, covered, shift }: { tone: Tone; theme: "dark" | "light"; covered: boolean; shift: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const scene = useRef<Scene | null>(null);
  const light = theme === "light";
  const now = useRef({ light, shift });
  now.current = { light, shift };

  useEffect(() => {
    const s = (scene.current = createScene(ref.current!, now.current.light));
    if (!s) ref.current!.hidden = true;
    document.documentElement.classList.toggle("no-scene", !s);
    s?.setShift(now.current.shift);
    return () => {
      s?.dispose();
      scene.current = null;
    };
  }, []);
  // Bars, panels and the drawer are tinted with the chapter's own deep colour.
  useLayoutEffect(() => {
    const tint = (t: Tone) => document.documentElement.style.setProperty("--deep", light ? PLACES[t].pale : PLACES[t].deep);
    tint(tone);
    scene.current?.setTheme(light);
    scene.current?.jump(tone);
    if (tone !== "welcome") return;
    let last: Tone = tone; // the front page passes through several places
    const onScroll = () => {
      const t = (underBar()?.tone ?? tone) as Tone;
      if (t !== last) tint((last = t));
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, [tone, light]);
  useEffect(() => scene.current?.setShift(shift), [shift]);
  useEffect(() => {
    // The cover comes in first; the picture may stop once it has arrived.
    const t = setTimeout(() => scene.current?.setCovered(covered), covered ? 420 : 0);
    return () => clearTimeout(t);
  }, [covered]);

  return <canvas ref={ref} className="backdrop" aria-hidden />;
}
