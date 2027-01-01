"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { clsx } from "clsx";
import { ArrowDown, ArrowUpRight, Check } from "lucide-react";
import { createField, type Field } from "@/components/landing/field";
import s from "@/components/landing/landing.module.css";

const REPO = "https://github.com/Vichith-AI/Gnapak";
const MCP = "https://gnapak.vichith.in/mcp";

// An invented project, so nothing here comes from a real one
const QUESTIONS = [
  { q: "Why do we host in Oslo?", record: 0, title: "Hosted in Oslo", meta: "Decision, 2 October. Approved", text: "The server sits close to the ferries and costs half as much as the old one. Mira made the call." },
  { q: "Who can cancel a tour?", record: 2, title: "Who can cancel", meta: "Note, 14 October. Approved", text: "Only the captain of the boat. Guests get their money back within three days." },
  { q: "Is the double booking fixed?", record: 4, title: "Double booking", meta: "Problem, 3 November. Waiting for review", text: "Not yet. Two people can still buy the last seat if they pay in the same second." },
  { q: "What do we pay the captains?", record: -1, title: "No clear answer", meta: "Nothing saved matches", text: "This project does not hold that. Gnapak says so, and your agent does not have to guess." },
];

const CALLS = [
  ["get_project_context", "It reads what the project is, its rules, and what is being worked on."],
  ["resume_task", "It picks up the task another agent left, at the exact next step."],
  ["check_before", "It holds its plan against your decisions, and learns if someone else is in the same file."],
  ["search_context", "It asks a plain question and gets the best match, or an honest no."],
  ["update_task", "It ticks each step as it goes, and can attach the proof."],
  ["record_memory", "It saves what will still matter next week. Keys and passwords it recognises are refused."],
];

const WAITING = [
  { title: "Ticket prices now include the harbour fee", by: "Claude Code" },
  { title: "Tours stop when the wind passes force 6", by: "Cursor" },
  { title: "Refunds are paid by hand on Fridays", by: "ChatGPT" },
];

const CLIENTS = [
  { key: "Claude Code", note: "Run this in a terminal, with a key from Settings.", code: `claude mcp add --transport http gnapak ${MCP} --header "Authorization: Bearer YOUR_KEY"` },
  { key: "Cursor and others", note: "Put this in the agent's MCP settings.", code: JSON.stringify({ mcpServers: { gnapak: { type: "http", url: MCP, headers: { Authorization: "Bearer YOUR_KEY" } } } }, null, 2) },
  { key: "ChatGPT and Claude on the web", note: "Add a custom connector with this address, then sign in. No key needed.", code: MCP },
];

const between = (v: number, a: number, b: number) => Math.max(0, Math.min(1, (v - a) / (b - a)));

function Lost({ word }: { word: string }) {
  return (
    <>
      <span className="sr-only">{word}</span>
      <span aria-hidden>
        {[...word].map((letter, i) => (
          <span key={i} className={s.lost} style={{ animationDelay: `${3 + ((i * 7) % word.length) * 0.45}s` }}>
            {letter}
          </span>
        ))}
      </span>
    </>
  );
}

function Ask({ onAsk }: { onAsk: (record: number) => void }) {
  const [at, setAt] = useState(0);
  const a = QUESTIONS[at];
  return (
    <div>
      <div className="flex flex-col items-start" role="group" aria-label="Example questions">
        {QUESTIONS.map((item, i) => (
          <button
            key={item.q}
            aria-pressed={i === at}
            onClick={() => {
              setAt(i);
              onAsk(item.record);
            }}
            className={clsx(
              "min-h-11 cursor-pointer text-left text-lg transition-colors sm:text-2xl",
              i === at ? "text-accent" : "text-faint hover:text-ink"
            )}
          >
            {item.q}
          </button>
        ))}
      </div>
      <div key={at} aria-live="polite" className="rise mt-6 max-w-md border-t border-line pt-5 lg:mt-8">
        <p className="font-semibold">{a.title}</p>
        <p className="mt-1 text-[13px] text-muted">{a.meta}</p>
        <p className="mt-3 leading-relaxed text-soft">{a.text}</p>
      </div>
    </div>
  );
}

function Approve() {
  const [done, setDone] = useState<string[]>([]);
  return (
    <ul className="border-t border-line">
      {WAITING.map((w) => {
        const ok = done.includes(w.title);
        return (
          <li key={w.title} className="flex items-center gap-5 border-b border-line py-6 sm:gap-8 sm:py-8">
            <button
              onClick={() => setDone(ok ? done.filter((d) => d !== w.title) : [...done, w.title])}
              aria-pressed={ok}
              aria-label={`${ok ? "Take back approval" : "Approve"}: ${w.title}`}
              className={clsx(
                "grid h-12 w-12 shrink-0 cursor-pointer place-items-center rounded-full border-2 transition-colors",
                ok ? "border-accent bg-accent text-night" : "border-faint text-transparent hover:border-accent hover:text-accent"
              )}
            >
              <Check className="h-5 w-5" strokeWidth={3} />
            </button>
            <div className="min-w-0">
              <p className={clsx("text-lg leading-snug transition-colors sm:text-2xl", ok ? "text-ink" : "text-muted")}>{w.title}</p>
              <p className="mt-1.5 text-sm text-faint">
                Saved by {w.by}. {ok ? <span className="text-accent">Approved by you</span> : "Waiting for you"}
              </p>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function Connect() {
  const [at, setAt] = useState(0);
  const [copied, setCopied] = useState("");
  const c = CLIENTS[at];
  return (
    <div>
      <div className="flex flex-wrap gap-x-7 gap-y-1" role="group" aria-label="Your agent">
        {CLIENTS.map((item, i) => (
          <button
            key={item.key}
            aria-pressed={i === at}
            onClick={() => {
              setAt(i);
              setCopied("");
            }}
            className={clsx("min-h-11 cursor-pointer border-b-2 transition-colors", i === at ? "border-accent text-ink" : "border-transparent text-faint hover:text-ink")}
          >
            {item.key}
          </button>
        ))}
      </div>
      <p className="mt-6 text-muted">{c.note}</p>
      <pre tabIndex={0} className="mt-4 overflow-x-auto whitespace-pre-wrap break-words rounded-tile bg-surface p-5 font-mono text-[13px] leading-relaxed text-soft sm:p-7 sm:text-[15px]">
        {c.code}
      </pre>
      <button
        onClick={() => navigator.clipboard.writeText(c.code).then(() => setCopied("Copied"), () => setCopied("Select the text to copy it"))}
        className={clsx(s.button, s.quiet, "mt-5")}
      >
        {copied || "Copy"}
      </button>
    </div>
  );
}

export function Landing() {
  const root = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const field = useRef<Field | null>(null);
  const [drawn, setDrawn] = useState(false);

  useEffect(() => {
    if (document.documentElement.classList.contains("signed-in")) return; // on the way to the console
    document.title = "Gnapak: shared memory for AI agents"; // after signing out it still names the project
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const scenes = [...root.current!.querySelectorAll<HTMLElement>("[data-scene]")];
    let stopped = false;
    let queued = 0;

    const read = () => {
      queued = 0;
      const vh = window.innerHeight;
      let progress = 0;
      let visible = false;
      scenes.forEach((el, i) => {
        const box = el.getBoundingClientRect();
        const into = -box.top / vh; // screens scrolled since this part reached the top
        const long = box.height / vh;
        if (box.top < vh && box.bottom > 0) visible = true;
        // The shape starts to change as the next part comes into view
        if (into > 0 || i === 0) progress = i + between(into, long - 1, long - 0.08);
        if (!calm) {
          const first = i === 0;
          const final = i === scenes.length - 1;
          const shown = (first ? 1 : between(into, -0.6, -0.15)) * (final ? 1 : 1 - between(into, long - 0.95, long - 0.5));
          el.style.setProperty("--shown", String(shown));
        }
      });
      field.current?.scroll(progress);
      field.current?.run(visible);
    };
    const onScroll = () => {
      if (!queued) queued = requestAnimationFrame(read);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    read();

    createField(canvas.current!, calm)
      .then((made) => {
        if (stopped) return made?.stop();
        field.current = made;
        setDrawn(Boolean(made));
        read();
      })
      .catch(() => setDrawn(false)); // the page reads the same without it
    return () => {
      stopped = true;
      cancelAnimationFrame(queued);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
      field.current?.stop();
      field.current = null;
    };
  }, []);

  return (
    <div ref={root} className={s.landing}>
      <a href="#story" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:bg-accent focus:p-3 focus:text-night">
        Skip to content
      </a>
      <canvas ref={canvas} aria-hidden className={clsx(s.canvas, drawn && s.drawn)} />

      <header className="absolute inset-x-0 top-0 z-20 flex items-center justify-between px-5 py-5 sm:px-10">
        <span className="flex items-center gap-2.5">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/logo.png" alt="" width={36} height={36} className="h-9 w-9" />
          <span className="display text-xl">gnapak</span>
        </span>
        <nav aria-label="Main" className="flex items-center gap-6 text-[15px]">
          <a href="#connect" className="hidden text-muted hover:text-ink sm:block">Connect</a>
          <a href={REPO} className="hidden text-muted hover:text-ink sm:block">GitHub</a>
          <Link href="/login" className={clsx(s.button, s.quiet)}>Log in</Link>
        </nav>
      </header>

      <main id="story">
        <section data-scene className={s.scene}>
          <div className={clsx(s.hold, s.low)}>
            <h1 className={s.giant}>
              Agents <Lost word="forget" />.<br />
              <span className="stop">Gnapak doesn&rsquo;t</span>
            </h1>
            <div className="mt-7 flex flex-col gap-7 lg:mt-9 lg:flex-row lg:items-end lg:justify-between">
              <p className="max-w-xl text-lg leading-relaxed text-soft sm:text-xl">
                One shared memory for all your AI agents. What one learns, the next one knows. You decide what stays.
              </p>
              <div className="flex items-center gap-6">
                <a href="#connect" className={clsx(s.button, s.loud)}>Connect an agent</a>
                <a href="#session" className="flex min-h-11 items-center gap-2 text-muted hover:text-ink">
                  See it work <ArrowDown className="h-4 w-4" />
                </a>
              </div>
            </div>
          </div>
        </section>

        <section data-scene id="session" className={s.scene}>
          <div className={clsx(s.hold, s.middle)}>
            <h2 className={clsx(s.big, "max-w-5xl")}>The session ends, and everything it learned <span className="stop">goes with it</span></h2>
            <p className="mt-8 max-w-lg text-lg leading-relaxed text-soft">
              The choice you explained twice. The fix that took all night. Tomorrow&rsquo;s agent has heard of none of it.
            </p>
          </div>
        </section>

        <section data-scene className={s.scene}>
          <div className={clsx(s.hold, s.side)}>
            <h2 className={s.big}>Kept whole,<br />with the <span className="stop">reason</span></h2>
            <p className="mt-7 text-lg leading-relaxed text-soft">
              Every record keeps its title, its date, who saved it and why. Your agents read it. So can you.
            </p>
          </div>
        </section>

        <section data-scene className={clsx(s.scene, s.long)}>
          <div className={clsx(s.hold, s.side)}>
            <h2 className={clsx(s.big, "mb-6 lg:mb-10")}>Ask it <span className="stop">anything</span></h2>
            <Ask onAsk={(record) => field.current?.ask(record)} />
            <p className="mt-5 text-[13px] text-faint">Harbour, a boat tour app we made up for this page.</p>
          </div>
        </section>

        <section data-scene className={s.scene}>
          <div className={clsx(s.hold, s.low)}>
            <h2 className={s.big}>One stops.<br />The next one <span className="stop">carries on</span></h2>
            <p className="mt-6 max-w-2xl text-lg leading-relaxed text-soft">
              An agent leaves the plan, the finished steps, the branch and a note saying what comes next. Another agent, even from another company, picks it up there.
            </p>
          </div>
        </section>

        <div className={s.solid}>
          <section className={s.band}>
            <h2 className={clsx(s.big, "max-w-4xl")}>A working day, in <span className="stop">six calls</span></h2>
            <ol className="mt-14 sm:mt-20">
              {CALLS.map(([name, text]) => (
                <li key={name} className={s.call}>
                  <code className="break-words font-mono text-lg text-ink sm:text-3xl">{name}</code>
                  <p className="text-lg leading-relaxed text-muted">{text}</p>
                </li>
              ))}
            </ol>
          </section>

          <section className={clsx(s.band, "grid gap-12 lg:grid-cols-[5fr_6fr] lg:gap-20")}>
            <div>
              <h2 className={s.big}>You have the <span className="stop">last word</span></h2>
              <p className="mt-7 max-w-md text-lg leading-relaxed text-soft">
                Agents can write. Only a person, or an admin key you hand out yourself, can approve. Go on, approve one for Harbour.
              </p>
            </div>
            <Approve />
          </section>

          <section className={s.band}>
            <h2 className="text-lg text-muted">We asked it 56 questions about a real project.</h2>
            <p className={clsx(s.number, "mt-4")}>
              77<span className="text-accent">%</span>
            </p>
            <p className="max-w-xl text-lg leading-relaxed text-soft">
              of the time, the right record now comes first. It was 23% before we rebuilt the search.
            </p>
            <div className="mt-14 grid gap-x-16 gap-y-10 border-t border-line pt-10 sm:grid-cols-3">
              <p className="text-muted"><span className="display mb-2 block text-4xl lining-nums text-ink">About 610 tokens</span>in a typical answer, so memory does not eat your agent&rsquo;s context.</p>
              <p className="text-muted"><span className="display mb-2 block text-4xl lining-nums text-ink">0.2 seconds</span>for a typical search through 30,000 invented records.</p>
              <p className="text-muted"><span className="display mb-2 block text-4xl lining-nums text-ink">6 out of 6</span>times, it said so when the real project did not hold the answer.</p>
            </div>
            <a href={`${REPO}/blob/main/docs/REFINEMENT_PLAN.md`} className="mt-10 inline-flex min-h-11 items-center gap-1.5 text-muted underline decoration-faint underline-offset-4 hover:text-ink">
              Read how we tested, and what it still gets wrong <ArrowUpRight className="h-4 w-4" />
            </a>
          </section>

          <section id="connect" className={clsx(s.band, "grid scroll-mt-10 gap-12 lg:grid-cols-[5fr_6fr] lg:gap-20")}>
            <div>
              <h2 className={s.big}>One line, and it <span className="stop">remembers</span></h2>
              <p className="mt-7 max-w-md text-lg leading-relaxed text-soft">
                Accounts here are by invitation for now. The code is open under the MIT licence, so you can also run your own.
              </p>
              <a href={REPO} className="mt-5 inline-flex min-h-11 items-center gap-1.5 underline decoration-faint underline-offset-4 hover:decoration-accent">
                Get the code on GitHub <ArrowUpRight className="h-4 w-4" />
              </a>
            </div>
            <div className="min-w-0"><Connect /></div>
          </section>
        </div>

        <section data-scene className={clsx(s.scene, s.finale)}>
          <div className={clsx(s.hold, s.low, "items-center text-center")}>
            <h2 className={s.big}>
              <span lang="te" className={drawn ? "sr-only" : "mb-6 block text-7xl"}>జ్ఞాపకం </span>
              Gnapakam<span className="sr-only">:</span>
              <span className="stop mt-2 block text-[0.5em] text-muted">Telugu for memory</span>
            </h2>
            <div className="mt-9 flex flex-wrap items-center justify-center gap-4">
              <a href="#connect" className={clsx(s.button, s.loud)}>Connect an agent</a>
              <Link href="/login" className={clsx(s.button, s.quiet)}>Log in</Link>
            </div>
            <footer className="mt-12 flex w-full flex-wrap items-center justify-center gap-x-7 text-sm text-faint lg:mt-16">
              <span className="py-3">Made by <a className="text-muted hover:text-ink" href="https://vichith.in">Vichith</a></span>
              <a className="py-3 hover:text-ink" href={REPO}>GitHub</a>
              <a className="py-3 hover:text-ink" href={`${REPO}/blob/main/docs/mcp.md`}>Guide for agents</a>
              <a className="py-3 hover:text-ink" href={`${REPO}/blob/main/LICENSE`}>MIT licence</a>
            </footer>
          </div>
        </section>
      </main>
    </div>
  );
}
