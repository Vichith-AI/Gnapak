import React from "react";

const INLINE = /(`[^`\n]+`|\*\*[^*\n]+\*\*|https?:\/\/[^\s)<>"']+)/g;

function inline(text: string): React.ReactNode[] {
  return text.split(INLINE).map((part, i) => {
    if (i % 2 === 0) return part;
    if (part.startsWith("`")) return <code key={i}>{part.slice(1, -1)}</code>;
    if (part.startsWith("**")) return <strong key={i}>{part.slice(2, -2)}</strong>;
    const url = part.replace(/[.,;:]+$/, "");
    return (
      <React.Fragment key={i}>
        <a href={url} target="_blank" rel="noopener noreferrer">{url}</a>
        {part.slice(url.length)}
      </React.Fragment>
    );
  });
}

/** Agents often save one long line. Break it every few sentences so a person can read it. */
function breathe(line: string): string[] {
  if (line.length < 420) return [line];
  const sentences = line.split(/(?<=[a-z0-9)"'”][.!?])\s+(?=[A-Z"'“(])/);
  const out: string[] = [];
  let current = "";
  for (const sentence of sentences) {
    if (current && current.length + sentence.length > 340) {
      out.push(current);
      current = "";
    }
    current += (current ? " " : "") + sentence;
  }
  return current ? [...out, current] : out;
}

/** Headings, lists, code and links. Everything is rendered as text, never as HTML. */
export function RichText({ text }: { text: string }) {
  const blocks: React.ReactNode[] = [];
  const lines = text.replace(/\r/g, "").split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const key = i;
    if (line.trim().startsWith("```")) {
      const code: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith("```")) code.push(lines[i++]);
      i++;
      blocks.push(<pre key={key} tabIndex={0}>{code.join("\n")}</pre>);
      continue;
    }
    const bullet = /^\s*([-*•]|\d+[.)])\s+/;
    if (bullet.test(line)) {
      const ordered = /^\s*\d/.test(line);
      const items: string[] = [];
      while (i < lines.length && bullet.test(lines[i])) items.push(lines[i++].replace(bullet, ""));
      const children = items.map((item, n) => <li key={n}>{inline(item)}</li>);
      blocks.push(ordered ? <ol key={key} start={parseInt(line, 10)}>{children}</ol> : <ul key={key}>{children}</ul>);
      continue;
    }
    const heading = /^(#{1,6})\s+(.*)$/.exec(line);
    if (heading) blocks.push(<h3 key={key}>{inline(heading[2])}</h3>);
    else if (line.trim()) breathe(line.trim()).forEach((p, n) => blocks.push(<p key={`${key}-${n}`}>{inline(p)}</p>));
    i++;
  }
  return <div className="reading">{blocks}</div>;
}
