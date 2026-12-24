import { build, type Tone } from "./worlds";

/** Works out a place's points off the main thread, so that scrolling into it does not stutter. */
self.onmessage = (e: MessageEvent<{ tone: Tone; budget: number }>) => {
  const data = build(e.data.tone, e.data.budget);
  (self as unknown as { postMessage(m: unknown, t: Transferable[]): void }).postMessage({ tone: e.data.tone, data }, [data]);
};
