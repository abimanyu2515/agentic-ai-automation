import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';

// Assistant text as Markdown (spec 0005, AC-23; spec 0014, *Decision*). Raw
// HTML is not rendered, so markup in a reply is shown as text and never runs.
// Images are dropped: an injected image address would send data to another
// server without a click.
const DROPPED = ['img', 'input', 'button', 'form', 'textarea', 'select'];

const components: Components = {
  a: ({ node: _node, ...props }) => <a {...props} target="_blank" rel="noopener noreferrer" />,
};

export function Markdown({ text }: { text: string }) {
  return (
    <div
      className={[
        'flex flex-col gap-2 break-words',
        '[&_a]:text-primary [&_a]:underline [&_a]:underline-offset-2',
        '[&_code]:rounded [&_code]:bg-muted [&_code]:px-1 [&_code]:font-mono [&_code]:text-[0.85em]',
        '[&_pre]:overflow-x-auto [&_pre]:rounded-lg [&_pre]:bg-muted [&_pre]:p-2 [&_pre_code]:bg-transparent [&_pre_code]:p-0',
        '[&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5',
        '[&_h1]:font-semibold [&_h2]:font-semibold [&_h3]:font-semibold',
        '[&_table]:block [&_table]:overflow-x-auto [&_td]:border [&_td]:border-border [&_td]:px-2 [&_th]:border [&_th]:border-border [&_th]:px-2',
        '[&_blockquote]:border-l-2 [&_blockquote]:border-border [&_blockquote]:pl-3 [&_blockquote]:text-muted-foreground',
      ].join(' ')}
    >
      <ReactMarkdown remarkPlugins={[remarkGfm]} disallowedElements={DROPPED} unwrapDisallowed={false} components={components}>
        {text}
      </ReactMarkdown>
    </div>
  );
}
