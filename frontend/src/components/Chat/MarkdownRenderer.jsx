import React, { useState } from 'react';
import katex from 'katex';
import { Copy, Check } from 'lucide-react';
import { normalizeTextContent } from '../../services/api';

function CodeBlock({ language, code }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API unavailable
    }
  };

  return (
    <div className="md-code-block">
      <div className="md-code-header">
        <span>{language || 'code'}</span>
        <button type="button" className="md-copy-btn" onClick={handleCopy} title="Copy code">
          {copied ? <Check size={13} /> : <Copy size={13} />}
          <span>{copied ? 'Copied' : 'Copy'}</span>
        </button>
      </div>
      <pre className="md-pre">
        <code>{code}</code>
      </pre>
    </div>
  );
}

function renderKatex(expr, displayMode, key) {
  try {
    const html = katex.renderToString(expr.trim(), { displayMode, throwOnError: false });
    if (displayMode) {
      return <div key={key} className="md-math-block" dangerouslySetInnerHTML={{ __html: html }} />;
    }
    return <span key={key} dangerouslySetInnerHTML={{ __html: html }} />;
  } catch {
    return <code key={key} className="md-inline-code">{expr}</code>;
  }
}

function renderInline(text, keyPrefix = 'in') {
  if (!text) return null;

  // Tokenize inline math, inline code, links, bold+italic, bold, italic, strikethrough
  const tokenRegex = /(\\\([\s\S]*?\\\)|\$[^\s$][^$\n]*?\$|`[^`\n]+`|\[[^\]]+\]\(https?:\/\/[^\s)]+\)|\*\*\*[^*]+\*\*\*|\*\*[^*\n]+\*\*|\*[^*\n]+\*|~~[^~\n]+~~)/g;
  const tokens = String(text).split(tokenRegex);

  return tokens.map((tok, i) => {
    const key = `${keyPrefix}-${i}`;
    if (!tok) return null;

    if (tok.startsWith('\\(') && tok.endsWith('\\)')) {
      return renderKatex(tok.slice(2, -2), false, key);
    }
    if (tok.startsWith('$') && tok.endsWith('$') && tok.length > 2) {
      return renderKatex(tok.slice(1, -1), false, key);
    }
    if (tok.startsWith('`') && tok.endsWith('`') && tok.length >= 2) {
      return <code key={key} className="md-inline-code">{tok.slice(1, -1)}</code>;
    }
    if (tok.startsWith('[')) {
      const m = tok.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/);
      if (m) {
        return (
          <a key={key} href={m[2]} target="_blank" rel="noopener noreferrer" className="md-link">
            {m[1]}
          </a>
        );
      }
    }
    if (tok.startsWith('***') && tok.endsWith('***') && tok.length > 6) {
      return <strong key={key}><em>{renderInline(tok.slice(3, -3), key)}</em></strong>;
    }
    if (tok.startsWith('**') && tok.endsWith('**') && tok.length > 4) {
      return <strong key={key}>{renderInline(tok.slice(2, -2), key)}</strong>;
    }
    if (tok.startsWith('*') && tok.endsWith('*') && tok.length > 2) {
      return <em key={key}>{renderInline(tok.slice(1, -1), key)}</em>;
    }
    if (tok.startsWith('~~') && tok.endsWith('~~') && tok.length > 4) {
      return <del key={key}>{renderInline(tok.slice(2, -2), key)}</del>;
    }
    return <React.Fragment key={key}>{tok}</React.Fragment>;
  });
}

function splitTableCells(line) {
  return line
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map(c => c.trim());
}

function isTableSeparator(line) {
  const trimmed = line.trim();
  return /^\|?(\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?$/.test(trimmed);
}

function renderMarkdownTextBlock(text, blockKey) {
  const lines = text.split('\n');
  const elements = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    // Horizontal rule
    if (/^(---|\*\*\*|___)$/.test(trimmed)) {
      elements.push(<hr key={`${blockKey}-hr-${i}`} className="md-hr" />);
      i++;
      continue;
    }

    // Headings (# to ####)
    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const content = renderInline(headingMatch[2], `${blockKey}-h-${i}`);
      const Tag = `h${level}`;
      elements.push(<Tag key={`${blockKey}-h-${i}`} className={`md-h${level}`}>{content}</Tag>);
      i++;
      continue;
    }

    // Table block
    if (trimmed.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      const headers = splitTableCells(trimmed);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim().includes('|') && lines[i].trim() !== '') {
        rows.push(splitTableCells(lines[i]));
        i++;
      }
      elements.push(
        <div key={`${blockKey}-tbl-${i}`} className="md-table-wrap">
          <table className="md-table">
            <thead>
              <tr>
                {headers.map((h, hIdx) => (
                  <th key={hIdx}>{renderInline(h, `${blockKey}-th-${i}-${hIdx}`)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, rIdx) => (
                <tr key={rIdx}>
                  {headers.map((_, cIdx) => (
                    <td key={cIdx}>{renderInline(row[cIdx] ?? '', `${blockKey}-td-${i}-${rIdx}-${cIdx}`)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Blockquote
    if (trimmed.startsWith('>')) {
      const quoteLines = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''));
        i++;
      }
      elements.push(
        <blockquote key={`${blockKey}-bq-${i}`} className="md-blockquote">
          {quoteLines.map((ql, qIdx) => (
            <p key={qIdx}>{renderInline(ql, `${blockKey}-bql-${i}-${qIdx}`)}</p>
          ))}
        </blockquote>
      );
      continue;
    }

    // Unordered list (-, *, •)
    if (/^\s*[-*•]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
        const indent = lines[i].search(/\S/);
        const itemText = lines[i].replace(/^\s*[-*•]\s+/, '');
        items.push({ text: itemText, nested: indent >= 2 });
        i++;
      }
      elements.push(
        <ul key={`${blockKey}-ul-${i}`} className="md-ul">
          {items.map((item, idx) => (
            <li key={idx} style={item.nested ? { marginLeft: '1.1rem' } : undefined}>
              {renderInline(item.text, `${blockKey}-uli-${i}-${idx}`)}
            </li>
          ))}
        </ul>
      );
      continue;
    }

    // Ordered list (1. , 2. )
    if (/^\s*\d+[.)]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+[.)]\s+/, ''));
        i++;
      }
      elements.push(
        <ol key={`${blockKey}-ol-${i}`} className="md-ol">
          {items.map((itemText, idx) => (
            <li key={idx}>{renderInline(itemText, `${blockKey}-oli-${i}-${idx}`)}</li>
          ))}
        </ol>
      );
      continue;
    }

    // Paragraph (collect contiguous plain lines)
    const paraLines = [];
    while (
      i < lines.length &&
      lines[i].trim() !== '' &&
      !/^(#{1,4})\s+/.test(lines[i].trim()) &&
      !/^(---|\*\*\*|___)$/.test(lines[i].trim()) &&
      !lines[i].trim().startsWith('>') &&
      !/^\s*[-*•]\s+/.test(lines[i]) &&
      !/^\s*\d+[.)]\s+/.test(lines[i]) &&
      !(lines[i].trim().includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1]))
    ) {
      paraLines.push(lines[i]);
      i++;
    }
    elements.push(
      <p key={`${blockKey}-p-${i}`} className="md-p">
        {paraLines.map((pl, pIdx) => (
          <React.Fragment key={pIdx}>
            {renderInline(pl, `${blockKey}-pl-${i}-${pIdx}`)}
            {pIdx < paraLines.length - 1 ? <br /> : null}
          </React.Fragment>
        ))}
      </p>
    );
  }

  return elements;
}

export default function MarkdownRenderer({ content }) {
  const safeContent = normalizeTextContent(content);
  if (!safeContent) return null;

  // 1. Extract fenced code blocks first so inner markdown/math is left literal
  const segments = safeContent.split(/(```[\w-]*\n[\s\S]*?```)/g);

  return (
    <div className="markdown-body">
      {segments.map((seg, segIdx) => {
        if (!seg) return null;

        if (seg.startsWith('```') && seg.endsWith('```')) {
          const match = seg.match(/^```([\w-]*)\n([\s\S]*?)```$/);
          const lang = match ? match[1] : '';
          const code = match ? match[2].replace(/\n$/, '') : seg.slice(3, -3);
          return <CodeBlock key={`code-${segIdx}`} language={lang} code={code} />;
        }

        // 2. Split display math blocks ($$...$$ or \[...\])
        const mathSegments = seg.split(/(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\])/g);
        return mathSegments.map((mSeg, mIdx) => {
          if (!mSeg) return null;
          const bKey = `b-${segIdx}-${mIdx}`;
          if (mSeg.startsWith('$$') && mSeg.endsWith('$$')) {
            return renderKatex(mSeg.slice(2, -2), true, bKey);
          }
          if (mSeg.startsWith('\\[') && mSeg.endsWith('\\]')) {
            return renderKatex(mSeg.slice(2, -2), true, bKey);
          }
          return <React.Fragment key={bKey}>{renderMarkdownTextBlock(mSeg, bKey)}</React.Fragment>;
        });
      })}
    </div>
  );
}
