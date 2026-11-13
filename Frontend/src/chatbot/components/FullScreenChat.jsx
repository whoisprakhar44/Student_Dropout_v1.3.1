import React, { useRef, useEffect, useLayoutEffect } from 'react';
import { Loader2 } from 'lucide-react';
import { useChatbot } from '../hooks/useChatbot';
import { VIEW_MODES, ROLES } from '../constants/chatbotConstants';
import ChatHeader from './ChatHeader';
import ChatHistorySidebar from './ChatHistorySidebar';
import ChatMessage from './ChatMessage';
import ChatInput from './ChatInput';
import LoadingAnimation from './LoadingAnimation';
import WelcomeScreen from './WelcomeScreen';
import AboutSchemaView from './AboutSchemaView';

export const FullScreenChat = ({ suggestionLayout }) => {
  const {
    messages,
    sendMessage,
    isLoading,
    openChat,
    suggestionLayout: contextLayout,
    suggestionsDisabled,
    setSuggestionsDisabled,
    activeRightView,
    canShowAboutSection,
    hasMoreMessages,
    isLoadingOlder,
    loadOlderMessages,
    activeSessionId,
  } = useChatbot();

  const messagesContainerRef = useRef(null);
  const messagesEndRef = useRef(null);
  const isPrependingRef = useRef(false);
  const prevScrollHeightRef = useRef(0);

  const isWelcomeState = !messages.some(msg => msg.role === ROLES.USER);

  // Read fullscreen gap percentage from env variable (default: 3%)
  const gapPercent = Number(import.meta.env?.VITE_FULLSCREEN_GAP_PERCENT ?? 3);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  const handleScroll = (e) => {
    const el = e.target;
    if (el.scrollTop <= 30 && hasMoreMessages && !isLoadingOlder) {
      isPrependingRef.current = true;
      prevScrollHeightRef.current = el.scrollHeight;
      loadOlderMessages(activeSessionId);
    }
  };

  useLayoutEffect(() => {
    if (isPrependingRef.current && messagesContainerRef.current) {
      const newHeight = messagesContainerRef.current.scrollHeight;
      const diff = newHeight - prevScrollHeightRef.current;
      messagesContainerRef.current.scrollTop = diff;
      isPrependingRef.current = false;
    }
  }, [messages]);

  useEffect(() => {
    if (activeRightView !== 'about' && !isPrependingRef.current) {
      scrollToBottom();
    }
  }, [messages, isLoading, activeRightView]);

  // Apply gap padding ONLY to cb-fullscreen-backdrop inside cb-root (does not affect parent application root)
  const backdropStyle = React.useMemo(() => {
    if (!gapPercent || gapPercent <= 0) return {};
    return {
      padding: `${gapPercent}%`,
      boxSizing: 'border-box'
    };
  }, [gapPercent]);

  return (
    <div
      className="cb-fullscreen-backdrop"
      style={backdropStyle}
      onClick={() => openChat(VIEW_MODES.MINI)}
      aria-label="Close fullscreen view backdrop"
    >
      <div
        className="cb-fullscreen-overlay"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-label="Full Screen Chatbot"
      >
        <ChatHeader isFullscreen={true} />

        <div className="cb-fullscreen-body">
          <ChatHistorySidebar />

          <main className="cb-fullscreen-main">
            {activeRightView === 'about' && (canShowAboutSection ?? true) && <AboutSchemaView />}

            <div
              className="cb-fullscreen-chat-flow"
              style={{ display: activeRightView === 'about' ? 'none' : 'flex' }}
            >
              <div
                ref={messagesContainerRef}
                onScroll={handleScroll}
                className={`cb-fullscreen-messages ${isWelcomeState ? 'welcome-mode' : ''}`}
              >
                {isLoadingOlder && (
                  <div className="cb-messages-top-loader">
                    <Loader2 size={16} className="cb-spin" />
                    <span>Loading earlier messages...</span>
                  </div>
                )}
                {isWelcomeState ? (
                  <WelcomeScreen onSend={sendMessage} />
                ) : (
                  messages.map(msg => (
                    <ChatMessage key={msg.id} message={msg} />
                  ))
                )}
                {isLoading && <LoadingAnimation />}
                <div ref={messagesEndRef} />
              </div>

              <div className="cb-fullscreen-input-wrap">
                <ChatInput
                  onSend={sendMessage}
                  disabled={isLoading}
                  suggestionLayout={suggestionLayout || contextLayout}
                  suggestionsDisabled={suggestionsDisabled}
                />
              </div>
            </div>
          </main>
        </div>
      </div>
    </div>
  );
};

export default FullScreenChat;