'use client';

import { useState, useRef, useEffect } from 'react';
import { motion } from 'framer-motion';
import { sendChat } from '@/lib/api';
import GlassCard from '@/components/ui/GlassCard';
import PageHeader from '@/components/ui/PageHeader';
import { Button } from '@/components/ui/Button';

/**
 * Render chat text safely: React escapes everything, and only **bold** is
 * turned into <strong>. (The old version injected model output as raw HTML
 * with dangerouslySetInnerHTML — an XSS risk.)
 */
function SafeText({ text }) {
  const parts = String(text).split(/(\*\*[^*]+\*\*)/g);
  return (
    <span className="whitespace-pre-wrap">
      {parts.map((part, i) =>
        part.startsWith('**') && part.endsWith('**') && part.length > 4
          ? <strong key={i}>{part.slice(2, -2)}</strong>
          : <span key={i}>{part}</span>,
      )}
    </span>
  );
}

export default function EngineerPage() {
  const [messages, setMessages] = useState([
    { text: "Welcome! I'm an **AI race engineer** persona. I can explain F1 concepts and how to use this site. I don't have live data, and my answers are AI-generated — check the data pages for verified numbers.", isUser: false },
  ]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [ttsEnabled, setTtsEnabled] = useState(false);
  const messagesRef = useRef(null);

  const scrollToBottom = () => {
    if (messagesRef.current) messagesRef.current.scrollTop = messagesRef.current.scrollHeight;
  };

  useEffect(scrollToBottom, [messages]);

  const speak = (text) => {
    if (!ttsEnabled) return;
    const u = new SpeechSynthesisUtterance(String(text).replace(/\*\*/g, ''));
    u.rate = 1.1; u.pitch = 0.9;
    speechSynthesis.speak(u);
  };

  const send = async () => {
    const msg = input.trim();
    if (!msg || sending) return;
    setInput('');
    setMessages((prev) => [...prev, { text: msg, isUser: true }]);
    setSending(true);
    try {
      const res = await sendChat(msg);
      setMessages((prev) => [...prev, { text: res.reply, isUser: false, unverified: res.source === 'llm', source: res.source }]);
      speak(res.reply);
    } catch (err) {
      setMessages((prev) => [...prev, { text: `⚠️ ${err.message}`, isUser: false }]);
    } finally {
      setSending(false);
    }
  };

  const startVoice = () => {
    if (!('webkitSpeechRecognition' in window || 'SpeechRecognition' in window)) return;
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    const recognition = new SR();
    recognition.continuous = false; recognition.interimResults = false; recognition.lang = 'en-US';
    recognition.onresult = (e) => { setInput(e.results[0][0].transcript); };
    recognition.start();
  };

  return (
    <div className="max-w-4xl mx-auto px-5 pb-16">
      <PageHeader title="Part 5 —" gradient="AI Race Engineer" subtitle="Explore race concepts and historical podiums. AI-generated answers are unverified." />
      <div className="flex flex-wrap gap-2 mb-4">
        {['Who won 2023 round 1?', 'What is an undercut?', 'How do I read telemetry?'].map((question) => (
          <button key={question} onClick={() => setInput(question)} className="rounded-md border border-white/20 px-3 py-2 text-xs hover:border-cyan-300">{question}</button>
        ))}
      </div>
      <GlassCard hover={false} className="flex flex-col h-[520px]">
        {/* Messages */}
        <div role="log" aria-label="Race engineer messages" ref={messagesRef} className="flex-1 overflow-y-auto pr-2 mb-4 space-y-4">
          {messages.map((m, i) => (
            <motion.div key={i} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}
              className={`flex gap-3 ${m.isUser ? 'flex-row-reverse' : ''}`}>
              <div className={`w-9 h-9 rounded-md flex items-center justify-center text-lg shrink-0 border border-white/[0.08] ${m.isUser ? 'bg-[#e10600]' : 'bg-[#12121e]'}`}>
                {m.isUser ? '👤' : '🤖'}
              </div>
              <div className={`max-w-[75%] px-4 py-3 rounded-[14px] text-sm leading-relaxed ${m.isUser ? 'bg-[rgba(225,6,0,0.1)] border border-[rgba(225,6,0,0.5)]' : 'bg-[#12121e] border border-white/[0.08]'}`}
              >
                <SafeText text={m.text} />
                {m.source && !['fallback', 'llm', 'error'].includes(m.source) &&
                  <div className="mt-2 text-xs text-cyan-300">{m.source}</div>}
                {m.unverified && (
                  <div className="mt-2 text-[10px] uppercase tracking-wide text-[#8c8ca3]">AI-generated · not verified data</div>
                )}
              </div>
            </motion.div>
          ))}
          {sending && (
            <div className="flex gap-3">
              <div className="w-9 h-9 rounded-md flex items-center justify-center text-lg shrink-0 bg-[#12121e] border border-white/[0.08]">🤖</div>
              <div className="bg-[#12121e] border border-white/[0.08] rounded-[14px] px-4 py-3">
                <div className="flex gap-1">
                  <span className="w-2 h-2 bg-[#e10600] rounded-full animate-bounce" style={{ animationDelay: '0ms' }} />
                  <span className="w-2 h-2 bg-[#e10600] rounded-full animate-bounce" style={{ animationDelay: '150ms' }} />
                  <span className="w-2 h-2 bg-[#e10600] rounded-full animate-bounce" style={{ animationDelay: '300ms' }} />
                </div>
              </div>
            </div>
          )}
        </div>
        {/* Input */}
        <div className="flex gap-2">
          <button onClick={startVoice} className="w-10 h-10 rounded-md bg-[#12121e] border border-white/[0.08] flex items-center justify-center text-lg hover:border-[#e10600] transition-colors shrink-0" title="Voice Input">🎙️</button>
          <input value={input} maxLength={500} aria-label="Message" onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && send()}
            className="flex-1 bg-[#12121e] border border-white/[0.08] rounded-md px-4 py-2.5 text-sm text-white outline-none focus:border-[#e10600] focus:shadow-[0_0_10px_rgba(225,6,0,0.35)] transition-all"
            placeholder="Ask about F1 data... e.g. Who won round 1 in 2023?" />
          <Button onClick={send} disabled={sending}>Send</Button>
          <button onClick={() => setTtsEnabled(!ttsEnabled)}
            className={`w-10 h-10 rounded-md bg-[#12121e] border border-white/[0.08] flex items-center justify-center text-lg hover:border-[#e10600] transition-colors shrink-0 ${ttsEnabled ? 'opacity-100' : 'opacity-40'}`}
            title={ttsEnabled ? 'Voice ON' : 'Voice OFF'}>🔊</button>
        </div>
      </GlassCard>
    </div>
  );
}
