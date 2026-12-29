import React, { useState } from 'react';
import { ShieldAlert, ShieldCheck } from 'lucide-react';
import type { ShieldBadge } from '../utils/guardrails';
import { shortenRecommendationText } from '../utils/guardrails';

interface AIResponseProps {
  content: string;
  streaming?: boolean;
  statusText?: string;
  badges?: ShieldBadge[];
  compactRecommendation?: boolean;
}

function renderInline(text: string): React.ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      return <strong key={i}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith('`') && part.endsWith('`')) {
      return <code key={i}>{part.slice(1, -1)}</code>;
    }
    return <React.Fragment key={i}>{part}</React.Fragment>;
  });
}

const MarkdownLite: React.FC<{ text: string }> = ({ text }) => {
  const lines = text.split('\n');
  const blocks: React.ReactNode[] = [];
  let listItems: string[] = [];

  const flushList = (key: string) => {
    if (listItems.length > 0) {
      blocks.push(
        <ul key={key}>
          {listItems.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ul>,
      );
      listItems = [];
    }
  };

  lines.forEach((line, idx) => {
    const trimmed = line.trim();
    if (/^[-*•]\s+/.test(trimmed)) {
      listItems.push(trimmed.replace(/^[-*•]\s+/, ''));
    } else if (/^\d+\.\s+/.test(trimmed)) {
      listItems.push(trimmed.replace(/^\d+\.\s+/, ''));
    } else {
      flushList(`list-${idx}`);
      if (trimmed.length > 0) {
        blocks.push(<p key={`p-${idx}`}>{renderInline(trimmed)}</p>);
      }
    }
  });
  flushList('list-end');

  return <div className="msg-content">{blocks}</div>;
};

export const AIResponse: React.FC<AIResponseProps> = ({
  content,
  streaming = false,
  statusText,
  badges = [],
  compactRecommendation = false,
}) => {
  const [expanded, setExpanded] = useState(false);

  // When showing restaurant recommendations underneath, keep the AI bubble
  // ultra concise and conversational — only surface alert badges when relevant.
  const visibleBadges = compactRecommendation
    ? badges.filter((b) => b.tone === 'amber' || b.tone === 'rose' || b.tone === 'lock')
    : badges;

  const { short, wasShortened } =
    compactRecommendation && !streaming && content
      ? shortenRecommendationText(content)
      : { short: content, wasShortened: false };

  const displayedText = expanded || !compactRecommendation ? content : short;

  return (
    <div
      className={`ai-response-bubble ${compactRecommendation ? 'compact' : ''}`}
    >
      {visibleBadges.length > 0 && (
        <div className="shield-row compact">
          {visibleBadges.map((b) => (
            <span key={b.id} className={`shield-badge ${b.tone}`} title={b.detail}>
              {b.tone === 'amber' ? <ShieldAlert size={10} /> : <ShieldCheck size={10} />}
              {b.label}
            </span>
          ))}
        </div>
      )}

      {streaming && !content && (
        <span className="ai-response-status">{statusText || 'Thinking...'}</span>
      )}

      {displayedText && (
        compactRecommendation && !expanded ? (
          <div className="ai-response-short-row">
            <span className="ai-response-short-text">{displayedText}</span>
            {wasShortened && (
              <button
                type="button"
                className="ai-response-more-btn"
                onClick={() => setExpanded(true)}
              >
                More
              </button>
            )}
          </div>
        ) : (
          <>
            <MarkdownLite text={displayedText} />
            {compactRecommendation && expanded && wasShortened && (
              <button
                type="button"
                className="ai-response-more-btn inline"
                onClick={() => setExpanded(false)}
              >
                Less
              </button>
            )}
          </>
        )
      )}
    </div>
  );
};
