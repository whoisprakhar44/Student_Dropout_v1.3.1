import React, { useRef, useEffect, useLayoutEffect } from 'react';
import { Loader2 } from 'lucide-react';
import { useChatbot } from '../hooks/useChatbot';
import { ROLES } from '../constants/chatbotConstants';
import ChatHeader from './ChatHeader';
import ChatMessage from './ChatMessage';
import ChatInput from './ChatInput';
import LoadingAnimation from './LoadingAnimation';
import WelcomeScreen from './WelcomeScreen';

export const MiniChatWindow = ({ suggestionLayout }) => {
  const {
    messages,
    sendMessage,
    isLoading,
    suggestionLayout: contextLayout,
    suggestionsDisabled,
    hasMoreMessages,
    isLoadingOlder,
    loadOlderMessages,
    activeSessionId,
  } = useChatbot();

  const bodyRef = useRef(null);
  const messagesEndRef = useRef(null);
  const isPrependingRef = useRef(false);
  const prevScrollHeightRef = useRef(0);

  const isWelcomeState = !messages.some(msg => msg.role === ROLES.USER);

  // Auto-scroll to latest message only when new messages are appended, not when older are prepended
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
    if (isPrependingRef.current && bodyRef.current) {
      const newHeight = bodyRef.current.scrollHeight;
      const diff = newHeight - prevScrollHeightRef.current;
      bodyRef.current.scrollTop = diff;
      isPrependingRef.current = false;
    }
  }, [messages]);

  useEffect(() => {
    if (!isPrependingRef.current) {
      scrollToBottom();
    }
  }, [messages, isLoading]);

  return (
    <div className="cb-mini-window" role="dialog" aria-label="Mini Chat Window">
      <ChatHeader isFullscreen={false} />

      <div
        ref={bodyRef}
        onScroll={handleScroll}
        className={`cb-mini-body ${isWelcomeState ? 'welcome-mode' : ''}`}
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

      <div className="cb-mini-input-wrap">
        <ChatInput
          onSend={sendMessage}
          disabled={isLoading}
          suggestionLayout={suggestionLayout || contextLayout}
          suggestionsDisabled={suggestionsDisabled}
        />
      </div>
    </div>
  );
};

export default MiniChatWindow;