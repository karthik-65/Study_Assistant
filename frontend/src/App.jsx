import React, { useState, useEffect } from 'react';
import Navbar from './components/Navbar';
import LeftSidebar from './components/Sidebar/LeftSidebar';
import ChatView from './components/Chat/ChatView';
import DocumentSidebar from './components/Documents/DocumentSidebar';
import QuizView from './components/Quiz/QuizView';
import AuthModal from './components/Auth/AuthModal';
import LandingPage from './components/Landing/LandingPage';
import {
  fetchChatHistory,
  saveChatMessage,
  fetchOpenChatSessions,
  saveOpenChatSession,
  deleteOpenChatSession,
  fetchDocuments,
  getStoredUser,
  fetchCurrentUser,
  clearAuth
} from './services/api';
import './styles/index.css';

export default function App() {
  const [theme, setTheme] = useState(() => localStorage.getItem('study_assistant_theme') || 'dark');
  const [activeView, setActiveView] = useState('chat'); // 'chat' | 'quiz'
  const [activeDoc, setActiveDoc] = useState(null);
  const [activeOpenChatId, setActiveOpenChatId] = useState(() => `open_${Date.now()}`);
  const [openChatSessions, setOpenChatSessions] = useState([]);
  const [fileChats, setFileChats] = useState({});
  const [pendingQuickPrompt, setPendingQuickPrompt] = useState(null);
  const [uploadedDocs, setUploadedDocs] = useState([]);

  // Auth States
  const [currentUser, setCurrentUser] = useState(() => getStoredUser());
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState('login'); // 'login' | 'register'
  const [isHistoryLoading, setIsHistoryLoading] = useState(false);

  const readUserCache = (user, key, fallback) => {
    if (!user?.id) return fallback;
    try {
      const raw = localStorage.getItem(`sa_cache_${user.id}_${key}`);
      return raw ? JSON.parse(raw) : fallback;
    } catch {
      return fallback;
    }
  };

  const writeUserCache = (user, key, value) => {
    if (!user?.id) return;
    try {
      localStorage.setItem(`sa_cache_${user.id}_${key}`, JSON.stringify(value));
    } catch {
      // Ignore storage quota errors
    }
  };

  // Hydrate cached lists immediately on initial render for instant UI paint
  useEffect(() => {
    if (currentUser?.id) {
      setOpenChatSessions(prev => (prev.length ? prev : readUserCache(currentUser, 'sessions', [])));
      setUploadedDocs(prev => (prev.length ? prev : readUserCache(currentUser, 'docs', [])));
      setFileChats(prev => (Object.keys(prev).length ? prev : readUserCache(currentUser, 'chats', {})));
    }
  }, [currentUser?.id]);

  const handleOpenAuthModal = (mode = 'login') => {
    setAuthModalMode(mode);
    setIsAuthModalOpen(true);
  };

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem('study_assistant_theme', theme);
  }, [theme]);

  // Handle session expiration across the application
  useEffect(() => {
    const handleSessionExpired = () => {
      clearAuth();
      setCurrentUser(null);
      setActiveDoc(null);
      setFileChats({});
      setOpenChatSessions([]);
      setUploadedDocs([]);
      // Open login modal so user is immediately prompted to log back in
      handleOpenAuthModal('login');
    };

    window.addEventListener('study_assistant_session_expired', handleSessionExpired);
    return () => {
      window.removeEventListener('study_assistant_session_expired', handleSessionExpired);
    };
  }, []);

  // Verify authentication on mount
  useEffect(() => {
    async function verifyAuth() {
      const user = await fetchCurrentUser();
      if (user) {
        setCurrentUser(user);
        setActiveView('chat');
      } else {
        setCurrentUser(null);
      }
    }
    verifyAuth();
  }, []);

  // Load Open Chat sessions & documents list (only when logged in)
  const loadOpenChatSessions = async (userOverride = null) => {
    const activeUser = userOverride || getStoredUser();
    if (!activeUser) return;
    const sessions = await fetchOpenChatSessions();
    setOpenChatSessions(sessions);
    writeUserCache(activeUser, 'sessions', sessions);
  };

  const loadDocuments = async (userOverride = null) => {
    const activeUser = userOverride || getStoredUser();
    if (!activeUser) return;
    const docs = await fetchDocuments();
    setUploadedDocs(docs);
    writeUserCache(activeUser, 'docs', docs);
  };

  useEffect(() => {
    if (currentUser) {
      Promise.all([loadOpenChatSessions(currentUser), loadDocuments(currentUser)]);
    } else {
      setOpenChatSessions([]);
      setUploadedDocs([]);
      setFileChats({});
    }
  }, [currentUser]);

  const currentDocKey = activeDoc ? (activeDoc.title || activeDoc.doc_id) : activeOpenChatId;

  // Load chat history from Database when currentDocKey changes (only when logged in)
  useEffect(() => {
    let cancelled = false;
    async function loadHistory() {
      if (!currentUser) return;
      const savedSession = !activeDoc
        ? openChatSessions.find(s => s.session_id === currentDocKey)
        : null;
      const hasSavedOpenHistory = Boolean(
        savedSession && savedSession.title && savedSession.title !== 'New Chat' && !savedSession.title.startsWith('Open Chat')
      );
      if (!activeDoc && !savedSession) {
        setIsHistoryLoading(false);
        return;
      }

      const hasCached = Array.isArray(fileChats[currentDocKey]) && fileChats[currentDocKey].length > 0;
      if (!hasCached && (Boolean(activeDoc) || hasSavedOpenHistory)) {
        setIsHistoryLoading(true);
      } else {
        setIsHistoryLoading(false);
      }
      try {
        const history = await fetchChatHistory(currentDocKey);
        if (cancelled) return;
        setFileChats(prev => {
          const updated = { ...prev, [currentDocKey]: history };
          writeUserCache(currentUser, 'chats', updated);
          return updated;
        });
      } finally {
        if (!cancelled) {
          setIsHistoryLoading(false);
        }
      }
    }
    loadHistory();
    return () => {
      cancelled = true;
    };
  }, [currentDocKey, currentUser, activeDoc]);

  const handleAddMessage = async (msg, docKey) => {
    const isFirstUserMsg = !fileChats[docKey] || fileChats[docKey].filter(m => m.sender === 'user').length === 0;

    setFileChats(prev => {
      const updated = {
        ...prev,
        [docKey]: [...(prev[docKey] || []), msg]
      };
      writeUserCache(currentUser, 'chats', updated);
      return updated;
    });
    await saveChatMessage(docKey, msg);

    // If it's an Open Chat message, ensure session title is updated according to the user's chat topic
    if (!activeDoc && msg.sender === 'user') {
      const existingSession = openChatSessions.find(s => s.session_id === docKey);
      const isGenericTitle = !existingSession ||
                             existingSession.title === 'New Chat' ||
                             existingSession.title.startsWith('Open Chat');

      if (isFirstUserMsg || isGenericTitle) {
        const title = msg.text.trim().length > 35 ? msg.text.trim().slice(0, 35) + '...' : msg.text.trim();
        await saveOpenChatSession(docKey, title);
        setOpenChatSessions(prev => {
          const exists = prev.some(s => s.session_id === docKey);
          if (exists) {
            return prev.map(s => s.session_id === docKey ? { ...s, title } : s);
          } else {
            return [{ session_id: docKey, title, created_at: new Date().toISOString() }, ...prev];
          }
        });
        loadOpenChatSessions();
      }
    }
  };

  const currentMessages = fileChats[currentDocKey] || [];

  const handleQuickAction = (doc, promptText) => {
    setActiveDoc(doc);
    setPendingQuickPrompt(promptText);
    setActiveView('chat');
  };

  const handleClearActiveDoc = () => {
    setIsHistoryLoading(false);
    setActiveDoc(null);
    setActiveOpenChatId((prevId) => {
      const hasMessages = prevId && Array.isArray(fileChats[prevId]) && fileChats[prevId].length > 0;
      const isSavedSession = prevId && openChatSessions.some(s => s.session_id === prevId);
      return !prevId || hasMessages || isSavedSession ? `open_${Date.now()}` : prevId;
    });
    setActiveView('chat');
  };

  const handleCreateOpenChat = async () => {
    setIsHistoryLoading(false);
    if (!activeDoc && activeOpenChatId) {
      const currentMsgs = fileChats[activeOpenChatId] || [];
      const hasUserMsg = currentMsgs.some(m => m.sender === 'user');
      if (!hasUserMsg) {
        setActiveDoc(null);
        setActiveView('chat');
        return;
      }
    }

    if (openChatSessions.length === 0) {
      setActiveDoc(null);
      const currentMsgs = activeOpenChatId ? (fileChats[activeOpenChatId] || []) : [];
      if (!activeOpenChatId || currentMsgs.some(m => m.sender === 'user')) {
        setActiveOpenChatId(`open_${Date.now()}`);
      }
      setActiveView('chat');
      return;
    }

    const existingEmptySession = openChatSessions.find(s => {
      const isGenericTitle = !s.title || s.title === 'New Chat' || s.title.startsWith('Open Chat');
      if (!isGenericTitle) return false;
      const msgs = fileChats[s.session_id];
      if (msgs && msgs.some(m => m.sender === 'user')) return false;
      return true;
    });

    if (existingEmptySession) {
      setActiveDoc(null);
      setActiveOpenChatId(existingEmptySession.session_id);
      setActiveView('chat');
      return;
    }

    setActiveDoc(null);
    const newSessionId = `open_${Date.now()}`;
    const newTitle = `New Chat`;
    setActiveOpenChatId(newSessionId);
    setActiveView('chat');
    await saveOpenChatSession(newSessionId, newTitle);
    await loadOpenChatSessions();
  };

  const handleSelectOpenChat = (sessionId) => {
    setActiveDoc(null);
    setActiveOpenChatId(sessionId);
    setActiveView('chat');
  };

  const handleDeleteOpenChat = async (sessionId) => {
    // 1. Optimistically update session list immediately
    const remainingSessions = openChatSessions.filter(s => s.session_id !== sessionId);
    setOpenChatSessions(remainingSessions);
    writeUserCache(currentUser, 'sessions', remainingSessions);

    // 2. Clear cached messages for this deleted chat from local state
    setFileChats(prev => {
      const updated = { ...prev };
      delete updated[sessionId];
      writeUserCache(currentUser, 'chats', updated);
      return updated;
    });

    // 3. If the chat that was just deleted is currently active, transition smoothly
    if (activeOpenChatId === sessionId) {
      setActiveDoc(null);
      if (remainingSessions.length > 0) {
        setActiveOpenChatId(remainingSessions[0].session_id);
      } else {
        setActiveOpenChatId(`open_${Date.now()}`);
      }
    }

    // 4. Delete from backend database and synchronize
    try {
      await deleteOpenChatSession(sessionId);
    } catch (err) {
      console.error("Delete open chat error:", err);
    }
    await loadOpenChatSessions();
  };

  const handleFileUploadSuccess = (docObj) => {
    if (docObj) {
      setUploadedDocs(prev => {
        const docKey = docObj.title || docObj.doc_id;
        const next = [docObj, ...prev.filter(d => (d.title || d.doc_id) !== docKey)];
        writeUserCache(currentUser, 'docs', next);
        return next;
      });
      setActiveDoc(docObj);
    }
    loadDocuments();
  };

  const handleRemoveDocumentLocal = (docTitle) => {
    setUploadedDocs(prev => {
      const next = prev.filter(d => (d.title || d.doc_id) !== docTitle);
      writeUserCache(currentUser, 'docs', next);
      return next;
    });
    setFileChats(prev => {
      const updated = { ...prev };
      delete updated[docTitle];
      writeUserCache(currentUser, 'chats', updated);
      return updated;
    });
  };

  const handleLogout = () => {
    clearAuth();
    setCurrentUser(null);
    setActiveView('chat');
    setActiveDoc(null);
    setFileChats({});
    setOpenChatSessions([]);
    setUploadedDocs([]);
  };

  const handleAuthSuccess = (user) => {
    setCurrentUser(user);
    setActiveView('chat');
    setActiveDoc(null);
    setIsAuthModalOpen(false);
  };

  return (
    <div style={{
      display: 'flex',
      flexDirection: 'column',
      height: '100dvh',
      width: '100vw',
      overflow: 'hidden',
      overscrollBehavior: 'none',
      position: 'fixed',
      top: 0,
      left: 0
    }}>
      {/* 1. Header Bar spanning top with Auth */}
      <Navbar
        theme={theme}
        setTheme={setTheme}
        activeView={activeView}
        setActiveView={setActiveView}
        currentUser={currentUser}
        onOpenAuthModal={handleOpenAuthModal}
        onLogout={handleLogout}
      />

      {/* 2. Main Body View: Welcome Landing Page if not logged in, or Study Workspace if logged in */}
      {!currentUser ? (
        <LandingPage
          onOpenAuthModal={handleOpenAuthModal}
        />
      ) : activeView === 'quiz' ? (
        <div style={{ flex: 1, width: '100%', overflow: 'hidden' }}>
          <QuizView
            documents={uploadedDocs}
            onReturnToChat={() => setActiveView('chat')}
          />
        </div>
      ) : (
        <div style={{ flex: 1, display: 'flex', width: '100%', overflow: 'hidden', overscrollBehavior: 'none' }}>
          {/* Left Column: New Chat & Your Chats */}
          <LeftSidebar
            activeDoc={activeDoc}
            activeOpenChatId={activeOpenChatId}
            openChatSessions={openChatSessions}
            onOpenChat={handleCreateOpenChat}
            onSelectOpenChat={handleSelectOpenChat}
            onDeleteOpenChat={handleDeleteOpenChat}
          />

          {/* Center Column: Question & Interactive Chat View */}
          <div style={{ flex: 1, height: '100%', overflow: 'hidden', overscrollBehavior: 'none' }}>
            <ChatView
              activeDoc={activeDoc}
              currentDocKey={currentDocKey}
              messages={currentMessages}
              isHistoryLoading={isHistoryLoading && (
                Boolean(activeDoc) ||
                openChatSessions.some(
                  s => s.session_id === currentDocKey && s.title && s.title !== 'New Chat' && !s.title.startsWith('Open Chat')
                )
              )}
              onAddMessage={handleAddMessage}
              onClearActiveDoc={handleClearActiveDoc}
              pendingQuickPrompt={pendingQuickPrompt}
              onClearQuickPrompt={() => setPendingQuickPrompt(null)}
              onFileUploadSuccess={handleFileUploadSuccess}
            />
          </div>

          {/* Right Column: Upload Document, Search Documents & Document Chat */}
          <DocumentSidebar
            documents={uploadedDocs}
            activeDoc={activeDoc}
            onSelectDoc={(doc) => {
              setActiveDoc(doc);
              setActiveView('chat');
            }}
            onQuickAction={handleQuickAction}
            onFileUploadSuccess={handleFileUploadSuccess}
            onDocumentsUpdated={() => loadDocuments()}
            onDocumentDeleted={handleRemoveDocumentLocal}
          />
        </div>
      )}

      {/* 3. Auth Modal (Log In / Create Account) */}
      <AuthModal
        isOpen={isAuthModalOpen}
        initialMode={authModalMode}
        onClose={() => setIsAuthModalOpen(false)}
        onAuthSuccess={handleAuthSuccess}
      />
    </div>
  );
}
