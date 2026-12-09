import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

// Headings are shown as bold text and rules are dropped, so replies read like
// a message, not a document.
const components = {
  h1: ({ children }) => <p className="mt-2 font-semibold text-ink">{children}</p>,
  h2: ({ children }) => <p className="mt-2 font-semibold text-ink">{children}</p>,
  h3: ({ children }) => <p className="mt-2 font-semibold text-ink">{children}</p>,
  h4: ({ children }) => <p className="mt-2 font-semibold text-ink">{children}</p>,
  hr: () => null,
  p: ({ children }) => <p className="my-1.5 max-w-prose text-pretty">{children}</p>,
  ul: ({ children }) => <ul className="my-1.5 list-disc space-y-1 pl-5">{children}</ul>,
  ol: ({ children }) => <ol className="my-1.5 list-decimal space-y-1 pl-5">{children}</ol>,
  li: ({ children }) => <li className="leading-6">{children}</li>,
  strong: ({ children }) => <strong className="font-semibold text-ink">{children}</strong>,
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer" className="text-primary underline underline-offset-2 hover:text-primary-hover">
      {children}
    </a>
  ),
  code: ({ children }) => (
    <code className="rounded bg-surface-subtle px-1 py-0.5 font-mono text-[0.85em]">{children}</code>
  ),
  table: ({ children }) => (
    <div className="my-2 overflow-x-auto">
      <table className="w-full text-left text-small">{children}</table>
    </div>
  ),
  th: ({ children }) => <th className="border-b border-hairline px-2 py-1 font-semibold">{children}</th>,
  td: ({ children }) => <td className="border-b border-hairline px-2 py-1">{children}</td>,
};

export default function Markdown({ children }) {
  return (
    <div className="text-ink">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {children || ""}
      </ReactMarkdown>
    </div>
  );
}
