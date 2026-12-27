import React, { useState, useRef, useEffect } from 'react';
import {
  ArrowRight,
  Sparkles,
  Volume2,
  VolumeX,
  X,
  Plus,
  Mic,
  MicOff,
  User,
  Bot,
  FileText,
  BookOpen,
  Copy,
  Check,
  Loader2
} from 'lucide-react';
import { askBackendRAG, uploadDocument, normalizeTextContent } from '../../services/api';
import MarkdownRenderer from './MarkdownRenderer';

export default function ChatView({
  activeDoc,
  currentDocKey = 'all',
  messages = [],
  isHistoryLoading = false,
  onAddMessage,
  onClearActiveDoc,
  pendingQuickPrompt,
  onClearQuickPrompt,
  onFileUploadSuccess
}) {
  const [inputQuery, setInputQuery] = useState('');
  const [loadingSessions, setLoadingSessions] = useState({});
  const isLoading = !!loadingSessions[currentDocKey];
  const [isUploading, setIsUploading] = useState(false);
  const [uploadStatus, setUploadStatus] = useState('');
  const [activeSnippetModal, setActiveSnippetModal] = useState(null);
  const [speakingMsgId, setSpeakingMsgId] = useState(null);
  const [isListening, setIsListening] = useState(false);
  const [copiedMsgId, setCopiedMsgId] = useState(null);
  const [resolvedConsentIds, setResolvedConsentIds] = useState({});

  const messagesEndRef = useRef(null);
  const scrollContainerRef = useRef(null);
  const fileInputRef = useRef(null);

  const handleVoiceInput = () => {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      alert("Voice Speech Recognition is not supported in this browser environment. Please use Chrome, Edge, or Safari.");
      return;
    }

    if (isListening) {
      setIsListening(false);
      return;
    }

    try {
      const recognition = new SpeechRecognition();
      recognition.continuous = false;
      recognition.interimResults = false;
      recognition.lang = 'en-US';

      recognition.onstart = () => setIsListening(true);
      recognition.onend = () => setIsListening(false);
      recognition.onerror = () => setIsListening(false);

      recognition.onresult = (event) => {
        const transcript = event.results[0][0].transcript;
        if (transcript) {
          setInputQuery(prev => (prev ? `${prev} ${transcript}` : transcript));
        }
      };

      recognition.start();
    } catch (err) {
      console.error(err);
      setIsListening(false);
    }
  };

  const scrollToBottom = (smooth = true) => {
    if (scrollContainerRef.current) {
      scrollContainerRef.current.scrollTop = scrollContainerRef.current.scrollHeight;
    }
    if (messagesEndRef.current) {
      messagesEndRef.current.scrollIntoView({ behavior: smooth ? 'smooth' : 'auto' });
    }
  };

  useEffect(() => {
    scrollToBottom(false);
    const t1 = setTimeout(() => scrollToBottom(true), 60);
    const t2 = setTimeout(() => scrollToBottom(false), 200);
    return () => {
      clearTimeout(t1);
      clearTimeout(t2);
    };
  }, [messages, isLoading, currentDocKey, activeDoc]);

  useEffect(() => {
    if (pendingQuickPrompt) {
      handleSend(pendingQuickPrompt);
      if (onClearQuickPrompt) onClearQuickPrompt();
    }
  }, [pendingQuickPrompt]);

  const handleSend = async (queryText = inputQuery, allowGeneral = false) => {
    const textToSend = queryText.trim();
    const docKeyToSend = currentDocKey || (activeDoc ? (activeDoc.title || activeDoc.doc_id) : 'all');
    if (!textToSend || loadingSessions[docKeyToSend]) return;

    if (!allowGeneral && onAddMessage) {
      const userMsg = {
        id: `user_${Date.now()}`,
        sender: 'user',
        text: textToSend,
        timestamp: new Date()
      };
      onAddMessage(userMsg, docKeyToSend);
    }

    setInputQuery('');
    setLoadingSessions(prev => ({ ...prev, [docKeyToSend]: true }));

    const chatHistoryPayload = (messages || []).map(m => ({
      sender: m.sender,
      text: m.text
    }));

    try {
      const response = await askBackendRAG({
        query: textToSend,
        subjectFilter: 'all',
        filenameFilter: activeDoc ? (activeDoc.title || activeDoc.doc_id) : null,
        allowGeneral: allowGeneral,
        chatHistory: chatHistoryPayload
      });

      const botMsg = {
        id: `bot_${Date.now()}`,
        sender: 'assistant',
        text: normalizeTextContent(response.answerText || response.answer) || "No response received.",
        sources: response.sources || [],
        consentRequired: response.consentRequired || false,
        notFoundInDoc: response.notFoundInDoc || false,
        originalQuery: textToSend,
        timestamp: new Date()
      };

      if (onAddMessage) onAddMessage(botMsg, docKeyToSend);
    } catch (err) {
      console.error(err);
      if (onAddMessage) onAddMessage({
        id: `err_${Date.now()}`,
        sender: 'assistant',
        text: `❌ ${err.message || 'Could not reach the backend server. Please wait a few seconds if the server is waking up and try again.'}`,
        sources: []
      }, docKeyToSend);
    } finally {
      setLoadingSessions(prev => ({ ...prev, [docKeyToSend]: false }));
    }
  };

  const handleAcceptConsent = (msg, msgIndex) => {
    if (resolvedConsentIds[msg.id]) return;
    setResolvedConsentIds(prev => ({ ...prev, [msg.id]: 'accepted' }));
    const fallbackQuery = msgIndex > 0 && messages[msgIndex - 1]?.sender === 'user' ? messages[msgIndex - 1].text : '';
    handleSend(msg.originalQuery || fallbackQuery || inputQuery, true);
  };

  const handleDeclineConsent = (msgId) => {
    if (resolvedConsentIds[msgId]) return;
    setResolvedConsentIds(prev => ({ ...prev, [msgId]: 'declined' }));
    const docKeyToSend = currentDocKey || (activeDoc ? (activeDoc.title || activeDoc.doc_id) : 'all');
    if (onAddMessage) {
      onAddMessage({
        id: `declined_${Date.now()}`,
        sender: 'assistant',
        text: `Understood! I will keep focusing strictly on **\`${activeDoc ? (activeDoc.title || activeDoc.doc_id) : 'this document'}\`**. Let me know if you have other questions about it!`,
        sources: [],
        timestamp: new Date()
      }, docKeyToSend);
    }
  };

  useEffect(() => {
    return () => {
      if ('speechSynthesis' in window) {
        window.speechSynthesis.cancel();
      }
      setSpeakingMsgId(null);
    };
  }, [currentDocKey]);

  const handleSpeech = (msgId, text) => {
    if (!('speechSynthesis' in window)) return;
    window.speechSynthesis.cancel();

    // Clicking Stop on the currently playing message stops playback
    if (speakingMsgId === msgId) {
      setSpeakingMsgId(null);
      return;
    }

    const cleanText = normalizeTextContent(text).replace(/[#*$`]/g, '');
    const utterance = new SpeechSynthesisUtterance(cleanText);
    utterance.onend = () => setSpeakingMsgId(prev => (prev === msgId ? null : prev));
    utterance.onerror = () => setSpeakingMsgId(prev => (prev === msgId ? null : prev));
    setSpeakingMsgId(msgId);
    window.speechSynthesis.speak(utterance);
  };

  const handleCopyMessage = async (msgId, text) => {
    try {
      await navigator.clipboard.writeText(normalizeTextContent(text));
      setCopiedMsgId(msgId);
      setTimeout(() => setCopiedMsgId(null), 1800);
    } catch {
      // Clipboard API unavailable
    }
  };

  const handleFileUpload = async (event) => {
    const files = Array.from(event.target.files);
    if (files.length === 0) return;

    setIsUploading(true);
    for (const file of files) {
      setUploadStatus(`Indexing ${file.name}...`);
      try {
        const res = await uploadDocument(file, 'General');
        if (res && res.status === 'success') {
          const docObj = {
            doc_id: file.name,
            title: file.name,
            subject: 'General',
            totalPages: res.total_pages || 1,
            chunks_count: res.chunks_created || 1
          };
          const sysMsg = {
            id: `sys_${Date.now()}`,
            sender: 'assistant',
            type: 'doc_indexed',
            fileData: {
              name: file.name,
              chunks: res.chunks_created || 1,
              pages: res.total_pages || 1
            },
            text: `📄 **Document indexed:** \`${file.name}\``,
            sources: []
          };
          if (onAddMessage) onAddMessage(sysMsg, file.name);
          if (onFileUploadSuccess) onFileUploadSuccess(docObj);
        }
      } catch (err) {
        console.error("Upload error:", err);
      }
    }
    setIsUploading(false);
    setUploadStatus('');
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const renderInputBar = () => (
    <div style={{
      width: '100%',
      maxWidth: '680px',
      margin: '0 auto'
    }}>
      {isUploading && (
        <div
          title={uploadStatus || 'Indexing document...'}
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '0.5rem',
            fontSize: '0.82rem',
            color: 'var(--accent-primary)',
            marginBottom: '0.4rem',
            justifyContent: 'center',
            maxWidth: '100%',
            padding: '0 0.5rem'
          }}
        >
          <Loader2 style={{ width: 14, height: 14, flexShrink: 0, animation: 'spin 0.9s linear infinite' }} />
          <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
            {uploadStatus || 'Indexing document...'}
          </span>
        </div>
      )}

      {/* Pill Input Bar with text input, mic icon, -> send button */}
      <div style={{
        display: 'flex',
        alignItems: 'center',
        gap: '0.65rem',
        background: 'var(--bg-secondary)',
        border: '2px solid var(--accent-primary)',
        borderRadius: '36px',
        padding: '0.45rem 0.65rem 0.45rem 0.85rem',
        boxShadow: '0 8px 25px rgba(99, 102, 241, 0.35), 0 0 20px rgba(99, 102, 241, 0.25)',
        transition: 'all 0.2s ease-in-out'
      }}>
        {/* Hidden File Input for uploading attachments */}
        <input
          type="file"
          ref={fileInputRef}
          onChange={handleFileUpload}
          style={{ display: 'none' }}
          accept=".pdf,.docx,.txt"
        />
        <button
          onClick={() => fileInputRef.current && fileInputRef.current.click()}
          title={isUploading ? (uploadStatus || 'Indexing document...') : 'Upload Document (.pdf, .docx, .txt)'}
          disabled={isUploading}
          style={{
            background: 'transparent',
            border: 'none',
            color: 'var(--accent-primary)',
            cursor: isUploading ? 'wait' : 'pointer',
            padding: '4px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            borderRadius: '50%',
            opacity: isUploading ? 0.75 : 1,
            transition: 'transform 0.15s ease'
          }}
          onMouseEnter={(e) => e.currentTarget.style.transform = 'scale(1.1)'}
          onMouseLeave={(e) => e.currentTarget.style.transform = 'scale(1)'}
        >
          {isUploading ? (
            <Loader2 style={{ width: 18, height: 18, animation: 'spin 0.9s linear infinite' }} />
          ) : (
            <Plus style={{ width: 18, height: 18 }} />
          )}
        </button>

        <input
          type="text"
          placeholder={activeDoc ? "Ask any question related to document..." : "Ask any question..."}
          value={inputQuery}
          onChange={(e) => setInputQuery(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && handleSend()}
          style={{
            flex: 1,
            background: 'transparent',
            border: 'none',
            outline: 'none',
            color: 'var(--text-primary)',
            fontSize: '0.95rem',
            fontFamily: 'var(--font-family)',
            padding: '0.4rem 0.2rem'
          }}
        />

        {/* Animated Sound Wave Indicator during Recording */}
        {isListening && (
          <div style={{
            display: 'flex',
            alignItems: 'center',
            gap: '3px',
            height: '18px',
            padding: '0 4px',
            flexShrink: 0
          }} title="Recording audio...">
            <div className="sound-wave-bar" />
            <div className="sound-wave-bar" />
            <div className="sound-wave-bar" />
            <div className="sound-wave-bar" />
          </div>
        )}

        {/* Voice Input Button */}
        <button
          type="button"
          onClick={handleVoiceInput}
          className={isListening ? 'mic-recording-active' : ''}
          style={{
            width: '36px',
            height: '36px',
            borderRadius: '50%',
            background: 'transparent',
            border: 'none',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            cursor: 'pointer',
            color: isListening ? 'var(--danger)' : 'var(--text-secondary)',
            transition: 'all 0.2s ease',
            flexShrink: 0
          }}
          title={isListening ? "Listening... Click to stop" : "Voice Input"}
        >
          {isListening ? (
            <MicOff style={{ width: 18, height: 18, color: 'var(--danger)' }} />
          ) : (
            <Mic style={{ width: 18, height: 18 }} />
          )}
        </button>

        {/* Send Arrow Button on Right */}
        <button
          onClick={() => handleSend()}
          disabled={isLoading || !inputQuery.trim()}
          style={{
            width: '38px',
            height: '38px',
            borderRadius: '50%',
            background: inputQuery.trim() && !isLoading
              ? 'var(--accent-gradient)'
              : 'rgba(99, 102, 241, 0.08)',
            border: inputQuery.trim() && !isLoading
              ? 'none'
              : '1px solid rgba(99, 102, 241, 0.25)',
            boxShadow: inputQuery.trim() && !isLoading
              ? '0 4px 14px rgba(79, 70, 229, 0.45)'
              : 'none',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            cursor: inputQuery.trim() && !isLoading ? 'pointer' : 'not-allowed',
            opacity: inputQuery.trim() && !isLoading ? 1 : 0.45,
            transition: 'all 0.2s ease',
            flexShrink: 0
          }}
          title={inputQuery.trim() && !isLoading ? "Send Question" : "Type a message to send"}
        >
          <ArrowRight style={{
            width: 20,
            height: 20,
            color: inputQuery.trim() && !isLoading ? '#ffffff' : 'var(--text-muted)',
            strokeWidth: 2.5
          }} />
        </button>
      </div>
    </div>
  );

  return (
    <div style={{
      display: 'flex',
      flexDirection: 'column',
      height: '100%',
      width: '100%',
      overflow: 'hidden',
      overscrollBehavior: 'none',
      background: 'var(--bg-primary)'
    }}>
      {/* Active Document/Chat Header */}
      {activeDoc && (
        <div style={{
          background: 'rgba(99, 102, 241, 0.12)',
          borderBottom: '1px solid rgba(99, 102, 241, 0.25)',
          padding: '0.95rem 1.5rem',
          minHeight: '56px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          fontSize: '0.85rem',
          flexShrink: 0
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.55rem' }}>
            <FileText style={{ width: 17, height: 17, color: 'var(--accent-primary)' }} />
            <strong style={{ color: 'var(--text-primary)', fontSize: '0.92rem' }}>{activeDoc.title}</strong>
            <span className="badge badge-success" style={{ fontSize: '0.7rem', marginLeft: '0.25rem' }}>
              {activeDoc.totalPages || 1} Pages • {activeDoc.chunks_count || 4} Chunks
            </span>
          </div>
          {onClearActiveDoc && (
            <button
              onClick={onClearActiveDoc}
              title="Close document chat"
              style={{
                background: 'transparent',
                border: 'none',
                cursor: 'pointer',
                color: 'var(--text-muted)',
                display: 'flex',
                alignItems: 'center',
                padding: '4px',
                borderRadius: '4px',
                transition: 'color 0.2s'
              }}
              onMouseEnter={(e) => e.currentTarget.style.color = 'var(--text-primary)'}
              onMouseLeave={(e) => e.currentTarget.style.color = 'var(--text-muted)'}
            >
              <X style={{ width: 16, height: 16 }} />
            </button>
          )}
        </div>
      )}

      {/* Messages / Welcome Container */}
      <div
        ref={scrollContainerRef}
        style={{
          flex: 1,
          padding: '1.5rem 2rem',
          overflowY: messages.length === 0 ? 'hidden' : 'auto',
          overscrollBehavior: 'contain',
          display: 'flex',
          flexDirection: 'column',
          gap: '1.2rem',
          justifyContent: messages.length === 0 ? 'center' : 'flex-start',
          alignItems: messages.length === 0 ? 'center' : 'stretch'
        }}
      >
        {messages.length === 0 && isHistoryLoading ? (
          <div style={{
            flex: 1,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '0.75rem',
            color: 'var(--text-muted)',
            fontSize: '0.9rem'
          }}>
            <div style={{
              width: 28,
              height: 28,
              borderRadius: '50%',
              border: '3px solid var(--border-color)',
              borderTopColor: 'var(--accent-primary)',
              animation: 'spin 0.8s linear infinite'
            }} />
            <span>Loading chats...</span>
          </div>
        ) : messages.length === 0 && !isLoading ? (
          <div style={{
            textAlign: 'center',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '2.5rem',
            width: '100%',
            maxWidth: '720px',
            padding: '1rem',
            margin: '0 auto'
          }}>
            {/* Wireframe Centered Title */}
            <h1 style={{
              fontSize: '1.75rem',
              fontWeight: 800,
              letterSpacing: '-0.3px',
              color: 'var(--text-primary)',
              fontFamily: "'Outfit', sans-serif"
            }}>
              What would you like to Study?
            </h1>

            {/* Input Bar Centered Directly Under Title */}
            {renderInputBar()}
          </div>
        ) : (
          <>
            {messages.map((msg, idx) => {
              const isConsentResolved = Boolean(resolvedConsentIds[msg.id] || idx < messages.length - 1);
              return (
              <div
                key={msg.id}
                style={{
                  display: 'flex',
                  gap: '0.85rem',
                  alignSelf: msg.sender === 'user' ? 'flex-end' : 'flex-start',
                  maxWidth: msg.sender === 'user' ? '80%' : '90%'
                }}
              >
                <div style={{
                  width: 34,
                  height: 34,
                  borderRadius: '50%',
                  background: msg.sender === 'user' ? 'var(--accent-gradient)' : 'var(--bg-secondary)',
                  border: msg.sender === 'user' ? 'none' : '1px solid var(--border-color)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  flexShrink: 0
                }}>
                  {msg.sender === 'user' ? <User style={{ width: 18, height: 18, color: '#fff' }} /> : <Bot style={{ width: 18, height: 18, color: 'var(--accent-primary)' }} />}
                </div>

                <div style={{
                  background: msg.type === 'doc_indexed' ? 'linear-gradient(135deg, rgba(99, 102, 241, 0.12) 0%, rgba(139, 92, 246, 0.08) 100%)' : (msg.sender === 'user' ? 'rgba(99, 102, 241, 0.18)' : 'var(--bg-card)'),
                  border: '1px solid ' + (msg.type === 'doc_indexed' ? 'rgba(99, 102, 241, 0.35)' : (msg.sender === 'user' ? 'rgba(99, 102, 241, 0.4)' : 'var(--border-color)')),
                  padding: msg.type === 'doc_indexed' ? '0.9rem 1.15rem' : '1rem 1.25rem',
                  borderRadius: 'var(--radius-md)',
                  fontSize: '0.92rem',
                  lineHeight: 1.6,
                  maxWidth: msg.sender === 'user' ? '560px' : '720px',
                  width: msg.sender === 'user' ? 'auto' : '100%'
                }}>
                  {/* Not found in document badge matching Image 2 */}
                  {(msg.notFoundInDoc || msg.consentRequired) && (
                    <div style={{ marginBottom: '0.6rem' }}>
                      <span
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '0.35rem',
                          padding: '0.22rem 0.65rem',
                          fontSize: '0.73rem',
                          fontWeight: 700,
                          borderRadius: '9999px',
                          background: 'rgba(249, 115, 22, 0.16)',
                          color: '#fb923c',
                          border: '1px solid rgba(249, 115, 22, 0.35)'
                        }}
                      >
                        Not found in document
                      </span>
                    </div>
                  )}

                  {msg.type === 'doc_indexed' && msg.fileData ? (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem' }}>
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.75rem' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', overflow: 'hidden' }}>
                          <div style={{
                            width: 34,
                            height: 34,
                            borderRadius: '8px',
                            background: 'var(--accent-gradient)',
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            color: '#ffffff',
                            flexShrink: 0,
                            boxShadow: '0 4px 12px rgba(99, 102, 241, 0.3)'
                          }}>
                            <FileText style={{ width: 18, height: 18 }} />
                          </div>
                          <div style={{ overflow: 'hidden' }}>
                            <div style={{ fontWeight: 800, fontSize: '0.92rem', color: 'var(--text-primary)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                              {msg.fileData.name}
                            </div>
                          </div>
                        </div>
                      </div>

                      <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.2rem' }}>
                        <button
                          className="btn-primary"
                          style={{ padding: '0.35rem 0.85rem', fontSize: '0.78rem' }}
                          onClick={() => handleSend(`Summarize the main concepts in ${msg.fileData.name}`)}
                        >
                          <Sparkles style={{ width: 13, height: 13 }} />
                          <span>Summarize Document</span>
                        </button>
                      </div>
                    </div>
                  ) : (
                    <MarkdownRenderer content={msg.text} />
                  )}

                  {/* Consent Action Buttons matching Image 2 */}
                  {msg.consentRequired && (
                    <div style={{
                      marginTop: '0.85rem',
                      display: 'flex',
                      gap: '0.6rem',
                      alignItems: 'center',
                      flexWrap: 'wrap'
                    }}>
                      <button
                        className="btn-primary"
                        disabled={isConsentResolved}
                        style={{ padding: '0.45rem 1rem', fontSize: '0.82rem', borderRadius: '8px' }}
                        onClick={() => handleAcceptConsent(msg, idx)}
                      >
                        Yes, continue
                      </button>
                      <button
                        className="btn-secondary"
                        disabled={isConsentResolved}
                        style={{ padding: '0.45rem 1rem', fontSize: '0.82rem', borderRadius: '8px' }}
                        onClick={() => handleDeclineConsent(msg.id)}
                      >
                        No, thanks
                      </button>
                    </div>
                  )}

                  {/* Citations Footer */}
                  {msg.sources && msg.sources.length > 0 && (
                    <div style={{ marginTop: '0.85rem', paddingTop: '0.65rem', borderTop: '1px dashed var(--border-color)' }}>
                      <div style={{ fontSize: '0.75rem', fontWeight: 700, color: 'var(--text-muted)', marginBottom: '0.35rem' }}>
                        📚 Citations:
                      </div>
                      <div>
                        {msg.sources.map((src, i) => (
                          <span
                            key={i}
                            className="citation-pill"
                            onClick={() => setActiveSnippetModal(src)}
                          >
                            <BookOpen style={{ width: 12, height: 12 }} />
                            <span>{src.title} (Pg {src.page})</span>
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Action Buttons (Copy & Speech) */}
                  {msg.sender === 'assistant' && (
                    <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: '0.35rem', marginTop: '0.5rem' }}>
                      <button
                        className="btn-icon"
                        onClick={() => handleCopyMessage(msg.id, msg.text)}
                        title="Copy answer"
                        style={{ padding: '0.2rem 0.45rem', display: 'inline-flex', alignItems: 'center', gap: '4px', fontSize: '0.75rem' }}
                      >
                        {copiedMsgId === msg.id ? <Check style={{ width: 14, height: 14, color: 'var(--success)' }} /> : <Copy style={{ width: 14, height: 14 }} />}
                      </button>
                      <button
                        className="btn-icon"
                        onClick={() => handleSpeech(msg.id, msg.text)}
                        title={speakingMsgId === msg.id ? 'Stop reading' : 'Read answer aloud'}
                        style={{ padding: '0.2rem 0.45rem', display: 'inline-flex', alignItems: 'center', gap: '4px' }}
                      >
                        {speakingMsgId === msg.id ? (
                          <VolumeX style={{ width: 15, height: 15, color: 'var(--danger)' }} />
                        ) : (
                          <Volume2 style={{ width: 15, height: 15 }} />
                        )}
                      </button>
                    </div>
                  )}
                </div>
              </div>
              );
            })}

            {isLoading && (
              <div style={{ display: 'flex', gap: '0.85rem', alignSelf: 'flex-start' }}>
                <div style={{
                  width: 34,
                  height: 34,
                  borderRadius: '50%',
                  background: 'var(--bg-secondary)',
                  border: '1px solid var(--border-color)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  flexShrink: 0
                }}>
                  <Bot style={{ width: 18, height: 18, color: 'var(--accent-primary)' }} />
                </div>

                <div className="simple-loader-card">
                  <div className="simple-pulse-dot"></div>
                  <div className="simple-pulse-dot"></div>
                  <div className="simple-pulse-dot"></div>
                </div>
              </div>
            )}

            <div ref={messagesEndRef} />
          </>
        )}
      </div>

      {/* Render bottom input bar when active messages exist */}
      {messages.length > 0 && (
        <div style={{ padding: '0.6rem 1.5rem 1.25rem', width: '100%', flexShrink: 0, overscrollBehavior: 'none' }}>
          {renderInputBar()}
        </div>
      )}

      {/* Source Citation Modal */}
      {activeSnippetModal && (
        <div className="modal-overlay" onClick={() => setActiveSnippetModal(null)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                <BookOpen style={{ color: 'var(--accent-primary)', width: 20, height: 20 }} />
                <h3 style={{ fontSize: '1rem', fontWeight: 700 }}>Source Excerpt: {activeSnippetModal.title}</h3>
              </div>
              <button className="btn-icon" onClick={() => setActiveSnippetModal(null)}>
                <X style={{ width: 18, height: 18 }} />
              </button>
            </div>
            <div className="modal-body">
              <div style={{ display: 'flex', gap: '1rem', marginBottom: '1rem' }}>
                <span className="badge badge-success">Page {activeSnippetModal.page}</span>
                {(() => {
                  const score = activeSnippetModal.relevanceScore ?? activeSnippetModal.confidenceScore ?? 0.8;
                  let label = activeSnippetModal.relevanceLabel;
                  if (!label) {
                    if (score >= 0.65) label = 'High Relevance';
                    else if (score >= 0.35) label = 'Medium Relevance';
                    else label = 'Low Relevance';
                  }
                  const badgeClass = label.startsWith('High')
                    ? 'badge badge-success'
                    : (label.startsWith('Medium') ? 'badge badge-warning' : 'badge');
                  return <span className={badgeClass}>{label}</span>;
                })()}
              </div>
              <div style={{
                background: 'var(--bg-primary)',
                color: 'var(--text-primary)',
                border: '1px solid var(--border-color)',
                padding: '1.1rem',
                borderRadius: 'var(--radius-sm)',
                fontFamily: 'monospace',
                fontSize: '0.88rem',
                lineHeight: 1.55,
                whiteSpace: 'pre-wrap'
              }}>
                {activeSnippetModal.fullText || activeSnippetModal.snippet}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
