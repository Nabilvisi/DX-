import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Bot,
  ChevronDown,
  ChevronUp,
  Send,
  ShieldCheck,
  Sparkles,
  Square,
  User,
  X,
} from "lucide-react";
import { api } from "../api/client";
import type { ChatCitation, ChatMessageItem, ViewModeType } from "../types/planie";

interface Props {
  projectId: string;
  activeMode: ViewModeType;
  open: boolean;
  onClose: () => void;
}

const PROVIDER_LABELS: Record<string, string> = {
  azure_openai: "Enterprise Azure OpenAI",
  local_llm: "Local Open-Source LLM",
  rule_engine: "Local Rule Engine",
};

function renderFormattedText(content: string): React.ReactNode {
  const lines = content.split("\n");
  return (
    <div className="space-y-1.5 text-xs leading-relaxed">
      {lines.map((line, idx) => {
        const trimmed = line.trim();
        if (!trimmed) return <div key={idx} className="h-1" />;
        if (trimmed.startsWith("### ")) {
          return (
            <h4 key={idx} className="text-xs font-extrabold text-slate-900 pt-1">
              {formatInline(trimmed.slice(4))}
            </h4>
          );
        }
        if (trimmed.startsWith("#### ")) {
          return (
            <h5 key={idx} className="text-[11px] font-bold uppercase tracking-wider text-teal-700 pt-1">
              {formatInline(trimmed.slice(5))}
            </h5>
          );
        }
        if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
          return (
            <div key={idx} className="flex items-start gap-1.5 pl-1">
              <span className="text-teal-600 font-bold">•</span>
              <span>{formatInline(trimmed.slice(2))}</span>
            </div>
          );
        }
        if (/^\d+\.\s/.test(trimmed)) {
          const dotIdx = trimmed.indexOf(".");
          return (
            <div key={idx} className="flex items-start gap-1.5 pl-1">
              <span className="font-bold text-navy-800 tabular-nums">
                {trimmed.slice(0, dotIdx + 1)}
              </span>
              <span>{formatInline(trimmed.slice(dotIdx + 2))}</span>
            </div>
          );
        }
        return <p key={idx}>{formatInline(trimmed)}</p>;
      })}
    </div>
  );
}

function formatInline(text: string): React.ReactNode[] {
  const tokens = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return tokens.map((tok, i) => {
    if (tok.startsWith("**") && tok.endsWith("**")) {
      return (
        <strong key={i} className="font-bold text-slate-900">
          {tok.slice(2, -2)}
        </strong>
      );
    }
    if (tok.startsWith("`") && tok.endsWith("`")) {
      return (
        <code
          key={i}
          className="px-1 py-0.5 rounded bg-slate-100 text-navy-900 font-semibold text-[11px] tabular-nums"
        >
          {tok.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={i}>{tok}</React.Fragment>;
  });
}

export const AiChatDrawer: React.FC<Props> = ({ projectId, activeMode, open, onClose }) => {
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  const [suggestedPrompts, setSuggestedPrompts] = useState<string[]>([]);
  const [provider, setProvider] = useState<string>("rule_engine");
  const [fallbackNotice, setFallbackNotice] = useState<string | null>(null);
  const [stageMessage, setStageMessage] = useState<string | null>(null);
  const [streamingContent, setStreamingContent] = useState<string>("");
  const [streamingCitations, setStreamingCitations] = useState<ChatCitation[]>([]);
  const [input, setInput] = useState<string>("");
  const [sending, setSending] = useState<boolean>(false);
  const [showSuggestions, setShowSuggestions] = useState<boolean>(true);
  const abortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) {
      abortRef.current?.abort();
      abortRef.current = null;
      return;
    }
    setFallbackNotice(null);
    api
      .getChatHistory(projectId)
      .then((res) => {
        setMessages(res.messages);
        setSuggestedPrompts(res.suggested_prompts);
        setProvider(res.active_provider);
        setShowSuggestions(res.messages.length <= 1);
      })
      .catch(() => {});
  }, [projectId, open]);

  useEffect(() => {
    if (open) {
      endRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, streamingContent, open]);

  if (!open) return null;

  const stopGeneration = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setSending(false);
    setStageMessage(null);
    if (streamingContent.trim()) {
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: "assistant",
          content: streamingContent + "\n\n*(Generation stopped by user.)*",
          provider_used: provider,
          citations: streamingCitations,
          created_at: new Date().toISOString(),
        },
      ]);
    }
    setStreamingContent("");
    setStreamingCitations([]);
  };

  const sendQuery = async (queryText: string) => {
    const trimmed = queryText.trim();
    if (!trimmed || sending) return;

    const controller = new AbortController();
    abortRef.current = controller;

    const optimisticUser: ChatMessageItem = {
      id: -Date.now(),
      sender: "user",
      content: trimmed,
      provider_used: "human",
      citations: [],
      created_at: new Date().toISOString(),
    };

    setSending(true);
    setShowSuggestions(false);
    setInput("");
    setStageMessage("Connecting to PLANIE Genie...");
    setStreamingContent("");
    setStreamingCitations([]);
    setMessages((prev) => [...prev, optimisticUser]);

    let completed = false;
    try {
      await api.streamChatMessage(
        projectId,
        trimmed,
        activeMode,
        {
          onStage: (_stage, label) => {
            setStageMessage(label);
          },
          onCitation: (cit) => {
            setStreamingCitations((prev) =>
              prev.some((existing) => existing.id === cit.id) ? prev : [...prev, cit]
            );
          },
          onToken: (delta) => {
            setStageMessage(null);
            setStreamingContent((prev) => prev + delta);
          },
          onDone: (res) => {
            completed = true;
            setMessages((prev) => {
              const withoutOptimistic = prev.filter((m) => m.id !== optimisticUser.id);
              return [...withoutOptimistic, res.user_message, res.assistant_message];
            });
            setProvider(res.provider_used);
            setStreamingContent("");
            setStreamingCitations([]);
            setStageMessage(null);
            if (res.fallback_used || res.fallback_notice) {
              setFallbackNotice(
                res.fallback_notice ||
                  "Local AI provider unavailable — answered via deterministic Local Rule Engine."
              );
            } else {
              setFallbackNotice(null);
            }
          },
        },
        controller.signal
      );

      if (!completed && !controller.signal.aborted) {
        const res = await api.sendChatMessage(projectId, trimmed, activeMode);
        setMessages((prev) => {
          const withoutOptimistic = prev.filter((m) => m.id !== optimisticUser.id);
          return [...withoutOptimistic, res.user_message, res.assistant_message];
        });
        setProvider(res.provider_used);
      }
    } catch (err) {
      if (controller.signal.aborted) {
        return;
      }
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: "assistant",
          content: err instanceof Error ? err.message : "Unable to reach AI Review Assistant.",
          provider_used: "error",
          created_at: new Date().toISOString(),
        },
      ]);
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
      setSending(false);
      setStageMessage(null);
    }
  };

  return (
    <aside className="fixed inset-y-0 right-0 z-40 w-full sm:w-[440px] h-dvh max-h-dvh bg-white shadow-2xl border-l border-slate-200 flex flex-col overflow-hidden">
      {/* Header */}
      <div className="px-3.5 py-2.5 sm:px-4 sm:py-3.5 bg-[#0B1B3A] text-white flex items-center justify-between shrink-0">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-cyan-400 to-teal-600 flex items-center justify-center shrink-0">
            <Sparkles className="w-4 h-4 text-white" />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-1.5">
              <h3 className="text-sm font-bold">PLANIE Genie Assistant</h3>
              <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-white/10 text-cyan-200">
                {PROVIDER_LABELS[provider] || "Local Rule Engine"}
              </span>
              <span className="text-[10px] font-bold uppercase px-1.5 py-0.5 rounded bg-teal-500/20 text-teal-200 border border-teal-400/30">
                {activeMode}
              </span>
            </div>
            <p className="text-[11px] text-slate-300 hidden sm:block">
              RBAC-isolated engineering &amp; SharePoint benchmark review
            </p>
          </div>
        </div>
        <button
          onClick={onClose}
          className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 hover:text-white"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      {/* Explicit AI Advisory Disclaimer Badge */}
      <div className="px-3.5 py-1.5 bg-slate-100 border-b border-slate-200 text-[10px] font-semibold text-slate-600 flex items-center gap-1.5 shrink-0">
        <ShieldCheck className="w-3.5 h-3.5 text-teal-700 shrink-0" />
        <span className="truncate sm:whitespace-normal">
          AI Advisory Only — Python owns all deterministic schedule, resource &amp; cost calculations.
        </span>
      </div>

      {/* Fallback Notice */}
      {fallbackNotice && (
        <div className="px-3.5 py-1.5 bg-amber-50 border-b border-amber-200 text-[11px] text-amber-900 flex items-start justify-between gap-2 shrink-0">
          <div className="flex items-start gap-1.5">
            <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0 mt-0.5" />
            <span>{fallbackNotice}</span>
          </div>
          <button
            type="button"
            onClick={() => setFallbackNotice(null)}
            className="text-amber-700 hover:text-amber-950 shrink-0"
            aria-label="Dismiss fallback notice"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Messages */}
      <div className="flex-1 min-h-[140px] overflow-y-auto p-3.5 sm:p-4 space-y-3 bg-[#F4F7FA]">
        {messages.map((msg) => {
          const isUser = msg.sender === "user";
          return (
            <div
              key={msg.id}
              className={`flex items-start gap-2.5 ${isUser ? "justify-end" : "justify-start"}`}
            >
              {!isUser && (
                <div className="w-7 h-7 rounded-full bg-[#0B1B3A] text-cyan-300 flex items-center justify-center shrink-0 mt-0.5">
                  <Bot className="w-4 h-4" />
                </div>
              )}
              <div
                className={`max-w-[85%] rounded-2xl px-3.5 py-2.5 shadow-sm ${
                  isUser
                    ? "bg-[#132B5E] text-white text-xs"
                    : "bg-white border border-slate-200 text-slate-700"
                }`}
              >
                {!isUser && (
                  <div className="flex flex-wrap items-center gap-1.5 mb-1.5 pb-1 border-b border-slate-100">
                    <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-slate-100 text-slate-700">
                      {PROVIDER_LABELS[msg.provider_used] || msg.provider_used}
                    </span>
                    {msg.latency_ms !== undefined && msg.latency_ms !== null && (
                      <span className="text-[10px] text-slate-400 tabular-nums">
                        {msg.latency_ms} ms
                      </span>
                    )}
                  </div>
                )}

                {isUser ? <p className="leading-relaxed">{msg.content}</p> : renderFormattedText(msg.content)}

                {!isUser && msg.citations && msg.citations.length > 0 && (
                  <div className="mt-2 pt-1.5 border-t border-slate-100 flex flex-wrap gap-1">
                    {msg.citations.slice(0, 6).map((cit) => (
                      <span
                        key={cit.id}
                        title={`${cit.label}: ${cit.detail}`}
                        className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-teal-50 text-teal-800 border border-teal-200/80 cursor-help"
                      >
                        [{cit.id}] {cit.label}
                      </span>
                    ))}
                  </div>
                )}
              </div>
              {isUser && (
                <div className="w-7 h-7 rounded-full bg-teal-600 text-white flex items-center justify-center shrink-0 mt-0.5">
                  <User className="w-3.5 h-3.5" />
                </div>
              )}
            </div>
          );
        })}

        {/* Live SSE Streaming Bubble */}
        {sending && (streamingContent || stageMessage) && (
          <div className="flex items-start gap-2.5 justify-start">
            <div className="w-7 h-7 rounded-full bg-[#0B1B3A] text-cyan-300 flex items-center justify-center shrink-0 mt-0.5">
              <Bot className="w-4 h-4" />
            </div>
            <div className="max-w-[85%] rounded-2xl px-3.5 py-2.5 shadow-sm bg-white border border-teal-200 text-slate-700 space-y-2">
              {stageMessage && (
                <div className="flex items-center gap-2 text-[11px] font-semibold text-teal-700">
                  <span className="w-2 h-2 rounded-full bg-teal-500 animate-ping" />
                  <span>{stageMessage}</span>
                </div>
              )}
              {streamingContent && renderFormattedText(streamingContent)}
              {streamingCitations.length > 0 && (
                <div className="pt-1 border-t border-slate-100 flex flex-wrap gap-1">
                  {streamingCitations.slice(0, 6).map((cit) => (
                    <span
                      key={cit.id}
                      className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-teal-50 text-teal-800 border border-teal-200/80"
                    >
                      [{cit.id}] {cit.label}
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
        <div ref={endRef} />
      </div>

      {/* Quick Prompt Chips */}
      {suggestedPrompts.length > 0 && (
        <div className="px-3.5 py-2 bg-white border-t border-slate-200 shrink-0 space-y-1.5">
          <button
            type="button"
            onClick={() => setShowSuggestions((v) => !v)}
            className="w-full flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-slate-500 hover:text-slate-700"
          >
            <span>Suggested Engineering Queries ({suggestedPrompts.length})</span>
            {showSuggestions ? (
              <ChevronDown className="w-3.5 h-3.5" />
            ) : (
              <ChevronUp className="w-3.5 h-3.5" />
            )}
          </button>
          {showSuggestions && (
            <div className="flex flex-nowrap sm:flex-wrap gap-1.5 overflow-x-auto sm:overflow-y-auto sm:max-h-20 pb-0.5">
              {suggestedPrompts.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  disabled={sending}
                  onClick={() => sendQuery(prompt)}
                  className="shrink-0 sm:shrink text-left text-[11px] font-medium px-2.5 py-1 rounded-full bg-slate-100 hover:bg-teal-50 hover:text-teal-800 text-slate-700 border border-slate-200 transition truncate max-w-[260px] sm:max-w-full"
                  title={prompt}
                >
                  {prompt}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Input Composer */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          sendQuery(input);
        }}
        className="p-3 bg-white border-t border-slate-200 flex items-center gap-2 shrink-0"
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about Tower Cranes, compression, risks..."
          className="flex-1 rounded-xl border border-slate-300 px-3.5 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-teal-500"
        />
        {sending ? (
          <button
            type="button"
            onClick={stopGeneration}
            className="inline-flex items-center gap-1 px-3 py-2.5 rounded-xl bg-red-600 hover:bg-red-700 text-white text-xs font-bold transition"
            title="Stop Generation"
          >
            <Square className="w-3.5 h-3.5 fill-current" />
            <span>Stop</span>
          </button>
        ) : (
          <button
            type="submit"
            disabled={!input.trim()}
            className="p-2.5 rounded-xl bg-teal-600 hover:bg-teal-700 text-white disabled:opacity-40 transition"
          >
            <Send className="w-4 h-4" />
          </button>
        )}
      </form>
    </aside>
  );
};
