import React, { useEffect, useMemo, useState } from "react";
import { motion, useReducedMotion, useScroll, useTransform } from "motion/react";
import { ArrowRight, Building2, CalendarRange, Check, GraduationCap, MapPin, Sparkles, Users } from "lucide-react";
import { useShallow } from "zustand/react/shallow";
import { useStore } from "../lib/store";
import { SOURCE_LABEL } from "../lib/format";
import { useMine } from "../lib/mine";
import { CalendarConnect } from "./GoogleCalendar";
import { PillNav } from "./Shell";
import { Button, Kbd, Segmented, TagInput, Scrub } from "./ui";

const INTEREST_SUGGESTIONS = ["AI and machine learning", "Web", "Web3", "Security", "Design", "Hardware and IoT", "FinTech", "HealthTech", "Mobile", "Cloud"];
const SKILL_SUGGESTIONS = ["Python", "React", "JavaScript", "Machine learning", "Java", "Node", "Flutter", "SQL", "Figma", "C++"];
const REQUIRED_PLATFORMS = ["devfolio", "unstop", "luma"];
const SOURCE_NOTE: Record<string, string> = {
  unstop: "Public JSON feed, free Fetch. Includes the hiring-challenge feed.",
  devfolio: "JavaScript listing, read by TinyAgent. Event pages by free Fetch.",
  luma: "Found by TinySearch, pages read by free Fetch.",
  devpost: "Community. Public JSON listing, free Fetch.",
  mlh: "Community. Season page, free Fetch.",
  reskilll: "Community. Indian listing, free Fetch.",
  hackerearth: "Hackathons and company hiring challenges. Public JSON feed, free Fetch.",
  hack2skill: "Indian hackathon platform. First page of its listing, free Fetch.",
  college: "College sites found live by TinySearch, read by free Fetch.",
};

const STEPS: [string, string][] = [
  ["Profile first", "Institution, year, team size, interests and the time window. Nothing runs before this."],
  ["TinyFish reads the live web", "Fetch reads what it can for free; an Agent clicks only where a page needs it. You watch it happen."],
  ["Every claim is checked", "Eligibility labelled for you, links re-opened live, hiring promises quoted or not shown. Sorted by facts, never a score."],
  ["Prepare to win", "A prep brief for each hackathon: problem statements, judging criteria, rounds and what to submit, in the organiser's words, plus what won before."],
];
const TINYFISH: [string, string, string][] = [
  ["TinySearch", "finds", "Luma events, college hackathons, sponsors' careers boards and companies hiring interns."],
  ["TinyFetch", "reads", "Every listing and event page, and re-opens each registration link to check it is still open."],
  ["TinyAgent", "clicks", "Devfolio's listing is an app, not a page. An agent browses it while you watch."],
  ["TinyBrowser", "proves", "A screenshot of an event page when you ask for one."],
  ["TinyMonitor", "watches", "On request, checks Unstop's hiring challenges every morning."],
];

/** Step one, before anything runs: the Hackathon Radar inputs from the bounty. */
export function Onboarding({ asSheet = false }: { asSheet?: boolean }) {
  const savedCount = useMine((m) => Object.keys(m.saved).length);
  const { profile, health, apiDown } = useStore(useShallow((x) => ({ profile: x.profile, health: x.health, apiDown: x.apiDown })));
  const { setProfile, startSearch, setProfileOpen } = useStore.getState();
  const allSources = health?.sources ?? ["unstop", "devfolio", "luma", "devpost", "hackerearth", "hack2skill", "mlh", "reskilll", "college"];
  const [chosen, setChosen] = useState<string[]>(profile.sources ?? allSources);
  const [touched, setTouched] = useState(false);

  const errors = useMemo(() => {
    const e: Record<string, string> = {};
    if (profile.institution.trim().length < 2) e.institution = "Enter your institution.";
    if (!profile.interests.length) e.interests = "Add at least one interest.";
    const missing = REQUIRED_PLATFORMS.filter((p) => allSources.includes(p) && !chosen.includes(p));
    const extra = chosen.filter((s) => !REQUIRED_PLATFORMS.includes(s));
    if (missing.length) e.sources = `The bounty requires ${missing.map((m) => SOURCE_LABEL[m]).join(", ")}.`;
    else if (extra.length < 3) e.sources = "Keep at least three college or community sources.";
    return e;
  }, [profile, chosen, allSources]);

  const ok = Object.keys(errors).length === 0;
  const submit = () => {
    setTouched(true);
    if (!ok) return;
    setProfile({ sources: chosen.length === allSources.length ? null : chosen });
    startSearch();
  };

  const card = (
      <div className={`onboard-card${asSheet ? " sheet" : ""}`} role={asSheet ? "dialog" : "form"} aria-modal={asSheet || undefined} aria-labelledby="ob-title">
        <header className="onboard-head">
          <div>
            <h2 id="ob-title">{asSheet ? "Edit student profile" : "Start with your student profile"}</h2>
            <p>
              Your profile decides eligibility and ranking. It stays in this browser; the server never stores it.
            </p>
          </div>
        </header>

        <section className="ob-section">
          <div className="ob-label">
            <span>Student profile</span>
            <em>required</em>
          </div>
          <div className="ob-grid">
            <label className="field span-2">
              <span>
                <Building2 size={13} /> Institution
              </span>
              <input value={profile.institution} onChange={(e) => setProfile({ institution: e.target.value })} placeholder="Your college or university" aria-invalid={touched && !!errors.institution} />
              {touched && errors.institution && <small className="err">{errors.institution}</small>}
            </label>
            <div className="field">
              <span>
                <GraduationCap size={13} /> Year of study
              </span>
              <Segmented
                value={String(profile.year_of_study)}
                options={[1, 2, 3, 4, 5].map((y) => ({ value: String(y), label: `${y}` }))}
                onChange={(v) => setProfile({ year_of_study: Number(v) })}
                label="Year of study"
              />
            </div>
            <div className="field">
              <span>
                <Users size={13} /> Team size
              </span>
              <div className="stepper">
                <button onClick={() => setProfile({ team_size: Math.max(1, profile.team_size - 1) })} aria-label="Fewer">−</button>
                <output>{profile.team_size}</output>
                <button onClick={() => setProfile({ team_size: Math.min(10, profile.team_size + 1) })} aria-label="More">+</button>
              </div>
            </div>
          </div>
        </section>

        <section className="ob-section">
          <div className="ob-label">
            <span>Interests</span>
            <em>required</em>
          </div>
          <TagInput value={profile.interests} onChange={(v) => setProfile({ interests: v })} suggestions={INTEREST_SUGGESTIONS} placeholder="Type an interest and press Enter" />
          {touched && errors.interests && <small className="err">{errors.interests}</small>}
        </section>

        <section className="ob-section two">
          <div>
            <div className="ob-label">
              <span>
                <CalendarRange size={13} /> Time window
              </span>
              <em>required · default 60 days</em>
            </div>
            <Scrub
              label="Days ahead"
              min={7}
              max={180}
              ticks={11}
              value={profile.window_days}
              format={(v) => `${v}`}
              onChange={(v) => setProfile({ window_days: v })}
            />
          </div>
          <div>
            <div className="ob-label">
              <span>
                <MapPin size={13} /> Mode and location
              </span>
              <em>optional</em>
            </div>
            <Segmented
              value={profile.mode}
              options={[
                { value: "any", label: "Any" },
                { value: "online", label: "Online" },
                { value: "hybrid", label: "Hybrid" },
                { value: "on-site", label: "On-site" },
              ]}
              onChange={(v) => setProfile({ mode: v })}
              label="Mode"
            />
          </div>
        </section>

        <section className="ob-section">
          <div className="ob-label">
            <span>
              <Sparkles size={13} /> Skills
            </span>
            <em>optional · matched against sponsors' open intern roles</em>
          </div>
          <TagInput value={profile.skills} onChange={(v) => setProfile({ skills: v })} suggestions={SKILL_SUGGESTIONS} placeholder="Python, React…" max={30} />
        </section>

        <section className="ob-section">
          <div className="ob-label">
            <span>Sources</span>
            <em>Devfolio, Unstop and Luma, plus three or more college or community sites</em>
          </div>
          <div className="source-grid">
            {allSources.map((s) => {
              const on = chosen.includes(s);
              const required = REQUIRED_PLATFORMS.includes(s);
              return (
                <button
                  key={s}
                  className={`source-opt ${on ? "on" : ""}`}
                  onClick={() => setChosen(on ? chosen.filter((x) => x !== s) : [...chosen, s])}
                  aria-pressed={on}
                >
                  <span className="check">{on && <Check size={11} />}</span>
                  <span className="source-name">
                    {SOURCE_LABEL[s] ?? s}
                    {required && <i>required</i>}
                  </span>
                  <span className="source-note">{SOURCE_NOTE[s]}</span>
                </button>
              );
            })}
          </div>
          {errors.sources && <small className="err">{errors.sources}</small>}
        </section>

        <CalendarConnect />

        <footer className="onboard-foot">
          {health && !health.tinyfish_configured && !apiDown && (
            <span className="warn-note">TINYFISH_API_KEY is not set on the server. SideDoor only shows live data, so searches will not run.</span>
          )}
          {apiDown && <span className="warn-note">The API is not reachable. Start it with <code>make dev</code>.</span>}
          <span className="grow" />
          {asSheet && (
            <Button variant="ghost" onClick={() => setProfileOpen(false)}>
              Cancel
            </Button>
          )}
          <Button variant="primary" size="lg" onClick={submit} disabled={touched && !ok}>
            Start the radar <ArrowRight size={15} />
            <Kbd>⌘↵</Kbd>
          </Button>
        </footer>
      </div>
  );

  const onKeyDown = (e: React.KeyboardEvent) => (e.metaKey || e.ctrlKey) && e.key === "Enter" && submit();
  if (asSheet) {
    return (
      <div className="sheet-backdrop" onKeyDown={onKeyDown} onMouseDown={(e) => e.target === e.currentTarget && setProfileOpen(false)}>
        <button className="sheet-close" onClick={() => setProfileOpen(false)}>
          Close
        </button>
        {card}
      </div>
    );
  }
  return (
    <div className="onboarding" onKeyDown={onKeyDown}>
      <Welcome savedCount={savedCount}>{card}</Welcome>
    </div>
  );
}

const jump = (id: string) => () => {
  const top = (document.getElementById(id)?.getBoundingClientRect().top ?? 0) + window.scrollY - 60;
  window.scrollTo({ top, behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
};

const SECTIONS: [string, string][] = [
  ["profile-card", "Your profile"],
  ["how", "How it works"],
  ["tinyfish", "TinyFish"],
];

/** The front page: a full window of the particle field with the ring, then the profile (the first
 *  step), then how it works, each rising over the field as you scroll. */
function Welcome({ savedCount, children }: { savedCount: number; children: React.ReactNode }) {
  const still = useReducedMotion();
  const { scrollY } = useScroll();
  const ringY = useTransform(scrollY, [0, 700], [0, 220]);
  const ringScale = useTransform(scrollY, [0, 700], [1, 1.35]);
  const fade = useTransform(scrollY, [80, 560], [1, 0]);
  const [at, setAt] = useState<string | null>(null);
  useEffect(() => {
    const onScroll = () => {
      let now: string | null = null;
      for (const [id] of SECTIONS) {
        const el = document.getElementById(id);
        if (el && el.getBoundingClientRect().top < window.innerHeight * 0.55) now = id;
      }
      setAt(now);
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);
  const rise = still ? {} : { initial: { opacity: 0, y: 40 }, whileInView: { opacity: 1, y: 0 }, viewport: { once: true, amount: 0.15 }, transition: { duration: 0.8, ease: [0.16, 1, 0.3, 1] as const } };

  return (
    <>
      <section className="w-hero" aria-label="About SideDoor">
        <motion.div className="w-ring-wrap" style={still ? undefined : { y: ringY, scale: ringScale, opacity: fade }}>
          <Ring word="Hackathons" />
        </motion.div>
        <motion.div className="w-intro" style={still ? undefined : { opacity: fade }}>
          <div className="w-lead">
            <h1>Find hackathons you can enter. Know what it takes to win.</h1>
            <p>A live dashboard for every student. Nine sources read in real time, every link checked.</p>
          </div>
          <nav className="w-links" aria-label="On this page">
            <button onClick={jump("profile-card")}>Fill in your profile</button>
            <button onClick={jump("how")}>How it works</button>
            <button onClick={jump("tinyfish")}>TinyFish</button>
            {savedCount > 0 && (
              <button onClick={() => useStore.getState().setView("mine")}>
                My hackathons <em>{savedCount}</em>
              </button>
            )}
          </nav>
        </motion.div>
      </section>

      <div className="w-sheet">
        <motion.div className="ob-form" id="profile-card" {...rise}>
          {children}
        </motion.div>

        <motion.section className="w-block" id="how" aria-label="How it works" {...rise}>
          <header className="w-head2">
            <h2>Find, prepare, track</h2>
            <p>Hiring challenges, internships and open-source programmes sit alongside the hackathons. No sign-up. Your profile stays in this browser.</p>
          </header>
          <ol className="ob-steps">
            {STEPS.map(([title, text]) => (
              <li key={title}>
                <b>{title}</b>
                <p>{text}</p>
              </li>
            ))}
          </ol>
        </motion.section>

        <motion.section className="w-block ob-tf" id="tinyfish" aria-label="Powered by TinyFish" {...rise}>
          <header className="w-head2">
            <h2>Every web read runs through TinyFish</h2>
            <p>SideDoor has no scraper of its own. A test in this project fails if any other code opens a web connection, except the optional link to your own Google Calendar.</p>
          </header>
          <dl>
            {TINYFISH.map(([name, verb, text]) => (
              <div key={name}>
                <dt>
                  {name} <i>{verb}</i>
                </dt>
                <dd>{text}</dd>
              </div>
            ))}
          </dl>
        </motion.section>
        <footer className="foot">
          <span>No black-box score: every figure is a fact from a page.</span>
          <a href="https://www.tinyfish.ai" target="_blank" rel="noreferrer">
            Powered by TinyFish
          </a>
        </footer>
      </div>
      <PillNav away={at === null} current={SECTIONS.find(([id]) => id === at)?.[1] ?? SECTIONS[0][1]} items={SECTIONS.map(([id, label]) => ({ label, on: id === at, run: jump(id) }))} />
    </>
  );
}

/** One word, three times round a cylinder, turning slowly, with its reflection beneath. */
function Ring({ word }: { word: string }) {
  const text = [...`${word} ${word} ${word} `];
  return (
    <div className="ring" aria-hidden>
      {["ring-top", "ring-echo"].map((cls) => (
        <div className={cls} key={cls}>
          <div className="ring-spin">
            {text.map((c, i) => (
              <span key={i} style={{ transform: `rotateY(${(i * 360) / text.length}deg) translateZ(var(--ring-r))` }}>
                {c}
              </span>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
